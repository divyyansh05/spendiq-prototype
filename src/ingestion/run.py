# Ingestion entry point: CSV → DuckDB raw tables, docs → ChromaDB.
# Writes data/processed/dq_report.json and prints a Rich summary table.
# Run: python -m src.ingestion.run

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
from rich.console import Console
from rich.table import Table

from src.config import DUCKDB_PATH, CHROMA_PATH, REFERENCE_DATE
from src.ingestion.load_csv import load_all_csvs
from src.ingestion.load_docs import load_all_docs
from src.ingestion.create_views import create_views

_REPO_ROOT = Path(__file__).parent.parent.parent
_RAW_DIR = _REPO_ROOT / "data" / "raw"
_TASK_DOCS_DIR = _REPO_ROOT / "task-docs"
_DQ_REPORT_PATH = _REPO_ROOT / "data" / "processed" / "dq_report.json"

console = Console()


def main() -> None:
    console.rule("[bold cyan]SpendIQ — Ingestion Pipeline")

    # ── Step 1: CSV → DuckDB ──────────────────────────────────────────────────
    console.print("\n[bold]Step 1:[/bold] Loading CSVs into DuckDB…")
    con = duckdb.connect(DUCKDB_PATH)
    csv_result = load_all_csvs(_RAW_DIR, con)
    con.close()

    # ── Step 2: Docs → ChromaDB ──────────────────────────────────────────────
    console.print("[bold]Step 2:[/bold] Ingesting documents into ChromaDB…")
    doc_result = load_all_docs(_TASK_DOCS_DIR)

    # ── Step 3: Curated SQL views ─────────────────────────────────────────────
    console.print("[bold]Step 3:[/bold] Creating curated SQL views…")
    create_views()
    console.print("[green]Views created.[/green]")

    # ── Step 4: Write DQ report ───────────────────────────────────────────────
    dq_report = {
        "run_timestamp": datetime.now(timezone.utc).isoformat(),
        "reference_date": REFERENCE_DATE,
        "tables": csv_result["tables"],
        "documents": {
            "processed": doc_result["processed"],
            "skipped": doc_result["skipped"],
            "total_chunks": doc_result["total_chunks"],
        },
        "stub_skips": doc_result["stub_skips"],
        "rejected_rows": csv_result["rejected_rows"],
        "embedder_used": doc_result["embedder_used"],
    }

    _DQ_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    _DQ_REPORT_PATH.write_text(json.dumps(dq_report, indent=2, default=str))
    console.print(f"[dim]DQ report → {_DQ_REPORT_PATH}[/dim]")

    # ── Step 4: Print summary ─────────────────────────────────────────────────
    console.print()
    t = Table(title="CSV Ingestion Summary", show_header=True, header_style="bold magenta")
    t.add_column("Table", style="cyan")
    t.add_column("Loaded", justify="right", style="green")
    t.add_column("Rejected", justify="right", style="red")

    expected = {
        "departments": 20,
        "vendors": 200,
        "contracts": 80,
        "purchase_orders": 1967,
        "invoices": 1610,
    }

    for tname, counts in csv_result["tables"].items():
        loaded = counts["loaded"]
        exp = expected.get(tname, "?")
        match = "✓" if loaded == exp else f"⚠ expected {exp}"
        t.add_row(tname, f"{loaded} {match}", str(counts["rejected"]))

    console.print(t)

    doc_t = Table(title="Document Ingestion Summary", show_header=True, header_style="bold magenta")
    doc_t.add_column("Metric", style="cyan")
    doc_t.add_column("Value", justify="right")
    doc_t.add_row("Files processed", str(doc_result["processed"]))
    doc_t.add_row("Files skipped", str(doc_result["skipped"]))
    doc_t.add_row("Total chunks embedded", str(doc_result["total_chunks"]))
    doc_t.add_row("Stub skips (PDF fallback)", str(len(doc_result["stub_skips"])))
    doc_t.add_row("Embedder used", doc_result["embedder_used"])
    console.print(doc_t)

    if doc_result["stub_skips"]:
        console.print("\n[yellow]Stub skips:[/yellow]")
        for s in doc_result["stub_skips"]:
            console.print(f"  • {s['path']} → {s.get('reason', 'stub')}")

    if csv_result["rejected_rows"]:
        console.print(f"\n[red]Rejected rows: {len(csv_result['rejected_rows'])}[/red]")

    console.print(
        f"\n[bold green]✓ Ingestion complete.[/bold green]  "
        f"DB: {DUCKDB_PATH}  |  Chroma: {CHROMA_PATH}"
    )


if __name__ == "__main__":
    main()
