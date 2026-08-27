# trace.py — Rich console logger for SpendIQ agent turns (TDD.md §5, C9).
# Call log_turn(question, bundle) after each ask() to print a structured trace.
# Trace entries are flat: one dict per tool call with "tool", "args", "result_summary" keys.

from __future__ import annotations

import json
from typing import Any

from rich.console import Console
from rich.rule import Rule

console = Console(stderr=True)


def log_turn(question: str, bundle: dict[str, Any]) -> None:
    """Print a structured agent-turn trace to stderr."""
    console.print(Rule("[bold cyan]SpendIQ Trace[/bold cyan]"))
    console.print(f"[bold cyan]Q:[/bold cyan] {question}")
    console.print(f"[dim]elapsed: {bundle.get('elapsed_ms', '?')} ms[/dim]")

    for entry in bundle.get("trace", []):
        tool = entry.get("tool")
        i = entry.get("iteration", "?")
        args = entry.get("args", {})
        summary = entry.get("result_summary", {})

        if tool == "sql_query":
            sql_preview = str(args.get("sql", ""))[:80].replace("\n", " ")
            row_count = summary.get("row_count", "?")
            err = summary.get("error")
            if err:
                console.print(f"  [dim]iter {i}:[/dim] [yellow]sql_query[/yellow] → [red]{err}[/red]  sql={sql_preview}…")
            else:
                trunc = " (truncated)" if summary.get("truncated") else ""
                console.print(f"  [dim]iter {i}:[/dim] [yellow]sql_query[/yellow] → {row_count} rows{trunc}  sql={sql_preview}…")
        elif tool == "search_documents":
            q_preview = str(args.get("query", ""))[:60]
            chunk_count = summary.get("chunk_count", "?")
            err = summary.get("error")
            if err:
                console.print(f"  [dim]iter {i}:[/dim] [magenta]search_documents[/magenta] → [red]{err}[/red]  q={q_preview}…")
            else:
                console.print(f"  [dim]iter {i}:[/dim] [magenta]search_documents[/magenta] → {chunk_count} chunks  q={q_preview}…")
        else:
            console.print(f"  [dim]iter {i}:[/dim] [red]{tool}[/red] (unknown)")

    # Citations summary
    citations = bundle.get("citations", [])
    if citations:
        console.print(f"\n[bold]Citations ({len(citations)}):[/bold]")
        seen: set[str] = set()
        for c in citations:
            key = json.dumps(c, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            if c.get("type") == "sql":
                sql_short = str(c.get("sql", ""))[:100].replace("\n", " ")
                console.print(f"  [cyan]SQL[/cyan] ({c.get('row_count', '?')} rows): {sql_short}")
            elif c.get("type") == "document":
                label = c.get("contract_id") or c.get("policy_id") or "doc"
                section = c.get("section_title", "")
                path = c.get("source_path", "")
                console.print(f"  [yellow]{label}[/yellow] § {section} — {path}")

    console.print(Rule())
