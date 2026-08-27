# sql_query tool: read-only SELECT against SpendIQ DuckDB (ADR-006).
# Safety: READ_ONLY attach + EXPLAIN validation + first-token SELECT check + 5s timeout + row cap.
# Order per TDD.md §4.1 + D-032: EXPLAIN first (catches syntax), then first-token keyword gate.

from __future__ import annotations

import queue
import threading
import time
from typing import Any

import duckdb

from src.config import DUCKDB_PATH

SCHEMA = {
    "type": "function",
    "function": {
        "name": "sql_query",
        "description": (
            "Run a single read-only SELECT against the SpendIQ DuckDB. "
            "Prefer curated views (v_*, curated_*) when available. "
            "Reference date is 2026-04-21."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "One SELECT statement. No semicolons, no DDL/DML.",
                },
                "row_limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 100,
                },
            },
            "required": ["sql"],
        },
    },
}

_TIMEOUT_SEC = 5.0
_BANNED_KEYWORDS = {"insert", "update", "delete", "create", "drop", "attach", "copy", "pragma"}


def execute(sql: str, row_limit: int = 100) -> dict[str, Any]:
    """Validate and execute sql; return columns/rows/metadata or error dict."""
    # Reject multi-statement (semicolons outside string literals — sufficient for prototype)
    if ";" in sql:
        return {"error": "validation_failed", "message": "Multi-statement SQL is not permitted."}

    # Open read-only; any write attempt at OS/DB level is rejected by DuckDB
    try:
        con = duckdb.connect(DUCKDB_PATH, read_only=True)
    except Exception as exc:
        return {"error": "execution_failed", "message": f"Cannot open DB: {exc}"}

    # Step 1: EXPLAIN — catches syntax errors before execution (TDD §4.1)
    try:
        con.execute(f"EXPLAIN {sql}")
    except Exception as exc:
        con.close()
        return {"error": "validation_failed", "message": str(exc)}

    # Step 2: first-token must be SELECT; check banned keywords (D-032, TDD §4.1)
    tokens = sql.strip().lower().split()
    if not tokens or tokens[0] != "select":
        con.close()
        first = tokens[0] if tokens else "(empty)"
        return {
            "error": "validation_failed",
            "message": f"Only SELECT statements are permitted; got: {first}",
        }
    if any(kw in _BANNED_KEYWORDS for kw in tokens):
        con.close()
        bad = next(kw for kw in tokens if kw in _BANNED_KEYWORDS)
        return {
            "error": "validation_failed",
            "message": f"Only SELECT allowed; banned keyword detected: {bad}",
        }

    # Execute with row cap in a thread so we can enforce wall-clock timeout
    result_q: queue.Queue = queue.Queue()

    def _run() -> None:
        try:
            limited_sql = f"SELECT * FROM ({sql}) __q LIMIT {row_limit}"
            t0 = time.monotonic()
            rows = con.execute(limited_sql).fetchall()
            cols = [d[0] for d in con.description]
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            result_q.put(("ok", cols, rows, elapsed_ms))
        except Exception as exc:
            result_q.put(("error", str(exc)))

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    thread.join(timeout=_TIMEOUT_SEC)

    con.close()

    if thread.is_alive():
        return {"error": "timeout", "message": f"Query exceeded {_TIMEOUT_SEC}s limit."}

    outcome = result_q.get()
    if outcome[0] == "error":
        return {"error": "execution_failed", "message": outcome[1]}

    _, cols, rows, elapsed_ms = outcome
    truncated = len(rows) >= row_limit

    # Serialise rows (handle date/Decimal/other non-JSON types)
    safe_rows = [
        [str(v) if not isinstance(v, (int, float, bool, type(None))) else v for v in row]
        for row in rows
    ]

    return {
        "columns": cols,
        "rows": safe_rows,
        "row_count": len(safe_rows),
        "truncated": truncated,
        "elapsed_ms": elapsed_ms,
    }
