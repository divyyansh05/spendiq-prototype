# Creates all 13 curated DuckDB views (4 base + 9 question-anchored) over the raw_* tables.
# All date math is pinned to REFERENCE_DATE = 2026-04-21 (ADR-010, D-006 — never datetime.now()).
# Views are CREATE OR REPLACE so re-running ingestion is idempotent.

import duckdb
from src.config import DUCKDB_PATH, REFERENCE_DATE

# ── SQL for each view ─────────────────────────────────────────────────────────

_VIEWS: list[tuple[str, str]] = [

    # ── Base curated views ─────────────────────────────────────────────────────

    ("curated_vendors", f"""
        -- Passthrough of raw_vendors + is_active flag.
        -- Used by agents as the canonical vendor lookup.
        SELECT
            vendor_id,
            vendor_name,
            tax_id,
            country,
            category,
            onboarded_date,
            preferred_status,
            risk_rating,
            payment_terms_default,
            status,
            (status = 'Active') AS is_active
        FROM raw_vendors
    """),

    ("curated_contracts", f"""
        -- Passthrough of raw_contracts + days_to_expiry and is_active_by_date.
        -- days_to_expiry is negative for already-expired contracts.
        -- REFERENCE_DATE = {REFERENCE_DATE} (ADR-010).
        SELECT
            contract_id,
            vendor_id,
            contract_name,
            contract_type,
            start_date,
            end_date,
            auto_renew,
            notice_period_days,
            total_value_cap_usd,
            currency,
            payment_terms_days,
            status,
            document_path,
            CAST(end_date AS DATE) - DATE '{REFERENCE_DATE}' AS days_to_expiry,
            (CAST(end_date AS DATE) >= DATE '{REFERENCE_DATE}') AS is_active_by_date
        FROM raw_contracts
    """),

    ("curated_pos", """
        -- Passthrough of raw_purchase_orders under a uniform curated_ name.
        SELECT * FROM raw_purchase_orders
    """),

    ("curated_invoices", f"""
        -- Passthrough of raw_invoices + is_overdue flag.
        -- is_overdue: due_date already past AND not yet paid.
        -- REFERENCE_DATE = {REFERENCE_DATE} (ADR-010).
        SELECT
            invoice_id,
            po_id,
            vendor_id,
            invoice_date,
            due_date,
            amount,
            currency,
            status,
            payment_terms_days,
            paid_date,
            (CAST(due_date AS DATE) < DATE '{REFERENCE_DATE}' AND status <> 'Paid') AS is_overdue
        FROM raw_invoices
    """),

    # ── Question-anchored views ────────────────────────────────────────────────

    ("v_contract_expiry", f"""
        -- Contracts expiring within the next 90 days from REFERENCE_DATE.
        -- Supports T3 auto-renewal + notice-window questions.
        -- Procurement §7, AP §6.
        -- notice_deadline: last calendar day to deliver notice to avoid auto-renewal.
        SELECT
            cc.contract_id,
            cc.vendor_id,
            v.vendor_name,
            cc.contract_name,
            cc.end_date,
            cc.days_to_expiry,
            cc.auto_renew,
            cc.notice_period_days,
            CAST(cc.end_date AS DATE) - cc.notice_period_days AS notice_deadline
        FROM curated_contracts cc
        JOIN raw_vendors v ON cc.vendor_id = v.vendor_id
        WHERE cc.status = 'Active'
          AND cc.days_to_expiry BETWEEN 0 AND 90
    """),

    ("v_spend_by_vendor_ytd", f"""
        -- YTD 2026 invoice spend per vendor (2026-01-01 to {REFERENCE_DATE}), excluding Disputed.
        -- Supports T1 "top vendors by 2026 YTD spend" questions.
        SELECT
            i.vendor_id,
            v.vendor_name,
            SUM(i.amount) AS ytd_spend_usd,
            COUNT(*) AS invoice_count
        FROM raw_invoices i
        JOIN raw_vendors v ON i.vendor_id = v.vendor_id
        WHERE i.invoice_date >= DATE '2026-01-01'
          AND i.invoice_date <= DATE '{REFERENCE_DATE}'
          AND i.status <> 'Disputed'
        GROUP BY i.vendor_id, v.vendor_name
        ORDER BY ytd_spend_usd DESC
    """),

    ("v_spend_by_vendor_ttm", f"""
        -- Trailing-12-month invoice spend per vendor (2025-04-21 to {REFERENCE_DATE}), excluding Disputed.
        -- Supports T1 "12-month rolling spend" questions.
        SELECT
            i.vendor_id,
            v.vendor_name,
            SUM(i.amount) AS ttm_spend_usd,
            COUNT(*) AS invoice_count
        FROM raw_invoices i
        JOIN raw_vendors v ON i.vendor_id = v.vendor_id
        WHERE i.invoice_date >= DATE '{REFERENCE_DATE}' - INTERVAL 365 DAYS
          AND i.invoice_date <= DATE '{REFERENCE_DATE}'
          AND i.status <> 'Disputed'
        GROUP BY i.vendor_id, v.vendor_name
        ORDER BY ttm_spend_usd DESC
    """),

    ("v_over_cap_contracts", f"""
        -- Contracts where cumulative linked invoice spend exceeds total_value_cap_usd. AP §6.
        -- Join path: raw_invoices → raw_purchase_orders (po_id) → raw_contracts (contract_id).
        -- Expected: 11 rows (DATA_PROFILE.md §9). All amounts USD (ADR-009, D-005).
        SELECT
            c.contract_id,
            c.vendor_id,
            c.contract_name,
            c.total_value_cap_usd,
            SUM(i.amount) AS cumulative_invoice_usd,
            SUM(i.amount) - c.total_value_cap_usd AS over_by_usd,
            ROUND(
                (SUM(i.amount) - c.total_value_cap_usd) / c.total_value_cap_usd * 100,
                2
            ) AS over_pct
        FROM raw_invoices i
        JOIN raw_purchase_orders po ON i.po_id = po.po_id
        JOIN raw_contracts c ON po.contract_id = c.contract_id
        GROUP BY c.contract_id, c.vendor_id, c.contract_name, c.total_value_cap_usd
        HAVING SUM(i.amount) > c.total_value_cap_usd
    """),

    ("v_terms_mismatch_invoices", """
        -- Invoices billed on payment terms that differ from the underlying contract. AP §2.
        -- Join path: raw_invoices → raw_purchase_orders (po_id) → raw_contracts (contract_id).
        -- Expected: 6 rows; 4 with direction = 'shorter' (policy violation).
        SELECT
            i.invoice_id,
            po.contract_id,
            c.payment_terms_days AS contract_terms,
            i.payment_terms_days AS invoice_terms,
            i.payment_terms_days - c.payment_terms_days AS delta_days,
            CASE
                WHEN i.payment_terms_days - c.payment_terms_days < 0 THEN 'shorter'
                ELSE 'longer'
            END AS direction
        FROM raw_invoices i
        JOIN raw_purchase_orders po
            ON i.po_id = po.po_id
           AND po.contract_id IS NOT NULL
        JOIN raw_contracts c
            ON po.contract_id = c.contract_id
        WHERE i.payment_terms_days IS NOT NULL
          AND c.payment_terms_days IS NOT NULL
          AND i.payment_terms_days <> c.payment_terms_days
    """),

    ("v_duplicate_invoice_candidates", """
        -- Pairs of invoices from the same vendor with the same amount within 30 days. AP §5.
        -- Self-join; a.invoice_id < b.invoice_id avoids duplicate mirror pairs.
        -- Scans full invoice history (not limited to 2026). Expected: 13 pairs.
        SELECT
            a.invoice_id AS invoice_a,
            b.invoice_id AS invoice_b,
            a.vendor_id,
            a.amount,
            ABS(DATEDIFF('day', a.invoice_date, b.invoice_date)) AS date_delta_days
        FROM raw_invoices a
        JOIN raw_invoices b
            ON  a.vendor_id = b.vendor_id
            AND a.amount    = b.amount
            AND a.invoice_id < b.invoice_id
            AND ABS(DATEDIFF('day', a.invoice_date, b.invoice_date)) <= 30
    """),

    ("v_split_po_candidates", """
        -- PO pairs from the same vendor + department within 7 days that individually < $10K
        -- but combined >= $10K — potential split-PO to stay under approval thresholds. Procurement §3.
        -- a.po_id < b.po_id avoids mirror pairs. Expected: 10 pairs.
        SELECT
            a.po_id AS po_a,
            b.po_id AS po_b,
            a.vendor_id,
            a.department_id,
            a.po_date AS po_date_a,
            b.po_date AS po_date_b,
            a.total_amount + b.total_amount AS combined_amount
        FROM raw_purchase_orders a
        JOIN raw_purchase_orders b
            ON  a.vendor_id     = b.vendor_id
            AND a.department_id = b.department_id
            AND a.po_id < b.po_id
            AND ABS(DATEDIFF('day', a.po_date, b.po_date)) <= 7
            AND CAST(a.total_amount AS DOUBLE) < 10000
            AND CAST(b.total_amount AS DOUBLE) < 10000
            AND CAST(a.total_amount AS DOUBLE) + CAST(b.total_amount AS DOUBLE) >= 10000
    """),

    ("v_no_contract_over_10k_pos", """
        -- POs with no contract_id and total_amount > $10,000.
        -- Each requires CFO exception per Procurement §4. Expected: 670 rows.
        SELECT
            po_id,
            vendor_id,
            department_id,
            po_date,
            total_amount
        FROM raw_purchase_orders
        WHERE contract_id IS NULL
          AND CAST(total_amount AS DOUBLE) > 10000
    """),

    ("v_no_active_contract_over_50k_ytd_vendors", f"""
        -- Vendors with 2026 YTD spend > $50K but no Active contract. Procurement §4 + T3 cross-source.
        -- Expected: 20 rows (DATA_PROFILE.md §6). Top offender: VEND-00017 $243K.
        WITH ytd AS (
            SELECT
                vendor_id,
                SUM(amount) AS ytd_spend_usd,
                COUNT(*) AS invoice_count
            FROM raw_invoices
            WHERE invoice_date >= DATE '2026-01-01'
              AND invoice_date <= DATE '{REFERENCE_DATE}'
              AND status <> 'Disputed'
            GROUP BY vendor_id
        ),
        active_contract_vendors AS (
            SELECT DISTINCT vendor_id
            FROM raw_contracts
            WHERE status = 'Active'
        )
        SELECT
            y.vendor_id,
            v.vendor_name,
            y.ytd_spend_usd
        FROM ytd y
        JOIN raw_vendors v ON y.vendor_id = v.vendor_id
        LEFT JOIN active_contract_vendors ac ON y.vendor_id = ac.vendor_id
        WHERE ac.vendor_id IS NULL
          AND y.ytd_spend_usd > 50000
        ORDER BY y.ytd_spend_usd DESC
    """),
]


# ── Public entry point ─────────────────────────────────────────────────────────

def create_views(con: duckdb.DuckDBPyConnection | None = None) -> None:
    """Create (or replace) all 13 curated views in the DuckDB file.

    Accepts an existing open connection or opens its own (and closes it after).
    """
    owns_con = con is None
    if owns_con:
        con = duckdb.connect(DUCKDB_PATH)

    try:
        for view_name, sql in _VIEWS:
            con.execute(f"CREATE OR REPLACE VIEW {view_name} AS {sql}")
    finally:
        if owns_con:
            con.close()
