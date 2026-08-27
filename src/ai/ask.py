# CLI entry point for the SpendIQ agent.
# Usage: python -m src.ai.ask "<question>"

import sys
import json

from rich.console import Console
from rich.panel import Panel

from src.ai.agent import ask
from src.ai.trace import log_turn

console = Console()


def main() -> None:
    if len(sys.argv) < 2:
        console.print("[red]Usage: python -m src.ai.ask \"<question>\"[/red]")
        sys.exit(1)

    question = " ".join(sys.argv[1:])
    console.print(f"\n[bold cyan]Question:[/bold cyan] {question}\n")

    with console.status("[bold green]Thinking…[/bold green]"):
        bundle = ask(question)

    # Structured trace to stderr
    log_turn(question, bundle)

    # Answer
    console.print(Panel(bundle["text"], title="[bold]Answer[/bold]", border_style="green"))
    console.print(f"[dim]elapsed: {bundle.get('elapsed_ms', '?')} ms[/dim]")

    # Citations
    if bundle["citations"]:
        console.print("\n[bold magenta]Citations:[/bold magenta]")
        seen: set[str] = set()
        for c in bundle["citations"]:
            key = json.dumps(c, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            if c["type"] == "sql":
                ids = c.get("row_ids") or []
                id_str = f"  ids={ids}" if ids else ""
                console.print(f"  • [cyan]SQL[/cyan] ({c.get('row_count', '?')} rows){id_str}: {str(c['sql'])[:120]}")
            elif c["type"] == "document":
                label = c.get("contract_id") or c.get("policy_id") or "doc"
                score = f" score={c['score']:.2f}" if c.get("score") else ""
                console.print(f"  • [yellow]{label}[/yellow]{score} § {c['section_title']} — {c['source_path']}")

    # Tool trace (compact) — flat: one entry per tool call
    if bundle["trace"]:
        console.print("\n[dim]Tool trace:[/dim]")
        for entry in bundle["trace"]:
            tool = entry.get("tool", "?")
            i = entry.get("iteration", "?")
            summary = entry.get("result_summary", {})
            result_str = (
                f"{summary.get('row_count', '?')} rows"
                if tool == "sql_query"
                else f"{summary.get('chunk_count', '?')} chunks"
            )
            if summary.get("error"):
                result_str = f"error={summary['error']}"
            console.print(f"  [dim]iter {i}: tool={tool}  result={result_str}[/dim]")


if __name__ == "__main__":
    main()
