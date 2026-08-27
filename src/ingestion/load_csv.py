# Loads the five SpendIQ CSVs into DuckDB raw_* tables with pandera schema validation.
# Bad rows are quarantined to a returned list; ingestion always continues (ADR-007).

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pandera as pa
from pandera import Column, DataFrameSchema

from src.config import DUCKDB_PATH

# ── Pandera schemas (one per table) ──────────────────────────────────────────

_DEPARTMENTS_SCHEMA = DataFrameSchema(
    {
        "department_id": Column(str, nullable=False),
        "name": Column(str, nullable=False),
        "cost_center_code": Column(str, nullable=False),
        "vp_name": Column(str, nullable=False),
    },
    coerce=True,
)

_VENDORS_SCHEMA = DataFrameSchema(
    {
        "vendor_id": Column(str, nullable=False),
        "vendor_name": Column(str, nullable=False),
        "tax_id": Column(str, nullable=False),
        "country": Column(str, nullable=False),
        "category": Column(str, nullable=False),
        "onboarded_date": Column(object, nullable=False),
        "preferred_status": Column(object, nullable=False),
        "risk_rating": Column(str, nullable=False, checks=pa.Check.isin(["Low", "Medium", "High"])),
        "payment_terms_default": Column(int, nullable=False, coerce=True),
        "status": Column(str, nullable=False, checks=pa.Check.isin(["Active", "Suspended", "Inactive"])),
    },
    coerce=True,
)

_CONTRACTS_SCHEMA = DataFrameSchema(
    {
        "contract_id": Column(str, nullable=False),
        "vendor_id": Column(str, nullable=False),
        "contract_name": Column(str, nullable=False),
        "contract_type": Column(str, nullable=False),
        "start_date": Column(object, nullable=False),
        "end_date": Column(object, nullable=False),
        "auto_renew": Column(object, nullable=False),
        "notice_period_days": Column(int, nullable=False, coerce=True),
        "total_value_cap_usd": Column(float, nullable=False, coerce=True),
        "currency": Column(str, nullable=False),
        "payment_terms_days": Column(int, nullable=False, coerce=True),
        "status": Column(str, nullable=False),
        "document_path": Column(str, nullable=True),
    },
    coerce=True,
)

_PURCHASE_ORDERS_SCHEMA = DataFrameSchema(
    {
        "po_id": Column(str, nullable=False),
        "vendor_id": Column(str, nullable=False),
        "contract_id": Column(str, nullable=True),
        "department_id": Column(str, nullable=False),
        "po_date": Column(object, nullable=False),
        "line_description": Column(str, nullable=False),
        "total_amount": Column(float, nullable=False, coerce=True),
        "currency": Column(str, nullable=False),
        "status": Column(str, nullable=False),
        "requestor_name": Column(str, nullable=False),
        "approval_level": Column(str, nullable=False),
    },
    coerce=True,
)

_INVOICES_SCHEMA = DataFrameSchema(
    {
        "invoice_id": Column(str, nullable=False),
        "po_id": Column(str, nullable=True),
        "vendor_id": Column(str, nullable=False),
        "invoice_date": Column(object, nullable=False),
        "due_date": Column(object, nullable=False),
        "amount": Column(float, nullable=False, coerce=True),
        "currency": Column(str, nullable=False),
        "status": Column(str, nullable=False),
        "payment_terms_days": Column(int, nullable=False, coerce=True),
        "paid_date": Column(object, nullable=True),
    },
    coerce=True,
)

SCHEMAS = {
    "departments": _DEPARTMENTS_SCHEMA,
    "vendors": _VENDORS_SCHEMA,
    "contracts": _CONTRACTS_SCHEMA,
    "purchase_orders": _PURCHASE_ORDERS_SCHEMA,
    "invoices": _INVOICES_SCHEMA,
}

# ── DuckDB CREATE TABLE DDL ────────────────────────────────────────────────────

_DDL = {
    "departments": """
        CREATE TABLE IF NOT EXISTS raw_departments (
            department_id VARCHAR PRIMARY KEY,
            name VARCHAR NOT NULL,
            cost_center_code VARCHAR NOT NULL,
            vp_name VARCHAR NOT NULL
        )
    """,
    "vendors": """
        CREATE TABLE IF NOT EXISTS raw_vendors (
            vendor_id VARCHAR PRIMARY KEY,
            vendor_name VARCHAR NOT NULL,
            tax_id VARCHAR NOT NULL,
            country VARCHAR NOT NULL,
            category VARCHAR NOT NULL,
            onboarded_date DATE NOT NULL,
            preferred_status BOOLEAN NOT NULL,
            risk_rating VARCHAR NOT NULL,
            payment_terms_default INTEGER NOT NULL,
            status VARCHAR NOT NULL
        )
    """,
    "contracts": """
        CREATE TABLE IF NOT EXISTS raw_contracts (
            contract_id VARCHAR PRIMARY KEY,
            vendor_id VARCHAR NOT NULL,
            contract_name VARCHAR NOT NULL,
            contract_type VARCHAR NOT NULL,
            start_date DATE NOT NULL,
            end_date DATE NOT NULL,
            auto_renew BOOLEAN NOT NULL,
            notice_period_days INTEGER NOT NULL,
            total_value_cap_usd DECIMAL(18,2) NOT NULL,
            currency VARCHAR NOT NULL,
            payment_terms_days INTEGER NOT NULL,
            status VARCHAR NOT NULL,
            document_path VARCHAR
        )
    """,
    "purchase_orders": """
        CREATE TABLE IF NOT EXISTS raw_purchase_orders (
            po_id VARCHAR PRIMARY KEY,
            vendor_id VARCHAR NOT NULL,
            contract_id VARCHAR,
            department_id VARCHAR NOT NULL,
            po_date DATE NOT NULL,
            line_description VARCHAR NOT NULL,
            total_amount DECIMAL(18,2) NOT NULL,
            currency VARCHAR NOT NULL,
            status VARCHAR NOT NULL,
            requestor_name VARCHAR NOT NULL,
            approval_level VARCHAR NOT NULL
        )
    """,
    "invoices": """
        CREATE TABLE IF NOT EXISTS raw_invoices (
            invoice_id VARCHAR PRIMARY KEY,
            po_id VARCHAR,
            vendor_id VARCHAR NOT NULL,
            invoice_date DATE NOT NULL,
            due_date DATE NOT NULL,
            amount DECIMAL(18,2) NOT NULL,
            currency VARCHAR NOT NULL,
            status VARCHAR NOT NULL,
            payment_terms_days INTEGER NOT NULL,
            paid_date DATE
        )
    """,
}

# ── Helpers ────────────────────────────────────────────────────────────────────

def _preprocess(df: pd.DataFrame, table_name: str) -> pd.DataFrame:
    """Coerce types and normalise sentinel values before pandera validation."""
    df = df.copy()

    # Blank strings → None for nullable FK columns (ADR-007: treat blank as NULL)
    if table_name == "purchase_orders":
        df["contract_id"] = df["contract_id"].replace("", None)
    if table_name == "invoices":
        df["po_id"] = df["po_id"].replace("", None)
        df["paid_date"] = df["paid_date"].replace("", None)

    # Boolean columns stored as "True"/"False" strings in CSV
    if table_name == "vendors":
        df["preferred_status"] = df["preferred_status"].map(
            {"True": True, "False": False, True: True, False: False}
        )
    if table_name == "contracts":
        df["auto_renew"] = df["auto_renew"].map(
            {"True": True, "False": False, True: True, False: False}
        )
        # document_path: blank → None
        df["document_path"] = df["document_path"].replace("", None)

    return df


def _validate_and_split(
    df: pd.DataFrame, schema: DataFrameSchema, table_name: str
) -> tuple[pd.DataFrame, list[dict]]:
    """Run pandera validation; return (good_df, rejected_rows).

    Uses lazy=True to collect all row-level failures before splitting.
    """
    try:
        schema.validate(df, lazy=True)
        return df.copy(), []
    except pa.errors.SchemaErrors as exc:
        fc = exc.failure_cases
        failing_idx = set(fc["index"].dropna().astype(int).tolist())
        if not failing_idx:
            # Schema-level failure with no specific row index — keep all rows
            return df.copy(), []

        good_df = df[~df.index.isin(failing_idx)].copy()
        bad_df = df[df.index.isin(failing_idx)].copy()

        rejected: list[dict[str, Any]] = []
        for idx, row in bad_df.iterrows():
            reasons = (
                fc[fc["index"] == idx][["column", "check", "failure_case"]]
                .to_dict("records")
            )
            rejected.append(
                {
                    "table": table_name,
                    "reason": reasons,
                    "row": {k: str(v) for k, v in row.items()},
                }
            )
        return good_df, rejected


# ── Public API ─────────────────────────────────────────────────────────────────

def load_table(
    table_name: str,
    csv_path: str | Path,
    con: duckdb.DuckDBPyConnection,
) -> dict:
    """Validate CSV and insert accepted rows into raw_<table_name>.

    Returns {"total": int, "accepted": int, "rejected": int, "rejected_rows": list}.
    """
    df = pd.read_csv(csv_path, dtype=str)
    df = _preprocess(df, table_name)

    schema = SCHEMAS[table_name]
    good_df, rejected_rows = _validate_and_split(df, schema, table_name)

    # Ensure table exists; truncate so re-running ingestion is idempotent
    con.execute(_DDL[table_name])
    con.execute(f"DELETE FROM raw_{table_name}")

    if not good_df.empty:
        con.register("_csv_batch", good_df)
        con.execute(f"INSERT INTO raw_{table_name} SELECT * FROM _csv_batch")
        con.unregister("_csv_batch")

    return {
        "total": len(df),
        "accepted": len(good_df),
        "rejected": len(rejected_rows),
        "rejected_rows": rejected_rows,
    }


def load_all_csvs(raw_dir: str | Path, con: duckdb.DuckDBPyConnection) -> dict:
    """Load all five CSVs in dependency order. Returns per-table stats + all rejected rows."""
    raw_dir = Path(raw_dir)
    order = ["departments", "vendors", "contracts", "purchase_orders", "invoices"]
    csv_names = {
        "departments": "departments.csv",
        "vendors": "vendors.csv",
        "contracts": "contracts.csv",
        "purchase_orders": "purchase_orders.csv",
        "invoices": "invoices.csv",
    }

    tables: dict[str, dict] = {}
    all_rejected: list[dict] = []

    for tname in order:
        result = load_table(tname, raw_dir / csv_names[tname], con)
        tables[tname] = {
            "loaded": result["accepted"],
            "rejected": result["rejected"],
        }
        all_rejected.extend(result["rejected_rows"])

    return {"tables": tables, "rejected_rows": all_rejected}
