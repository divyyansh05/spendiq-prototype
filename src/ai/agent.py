# SpendIQ agent runtime: OpenAI tool-use loop wrapped with LangSmith tracing.
# System prompt is byte-identical across turns to engage server-side prefix caching.

from __future__ import annotations

import json
import time
from typing import Any

import openai
from langsmith.wrappers import wrap_openai
from openai import OpenAI

from src.config import OPENAI_API_KEY, OPENAI_MODEL_ID, MAX_TOOL_CALLS, REFERENCE_DATE
from src.ai.tools import sql_query as _sql
from src.ai.tools import search_documents as _search

# ── System prompt (byte-identical every call for prefix cache) ────────────────
# Must match TDD.md §5 exactly. REFERENCE_DATE is always 2026-04-21 per D-006/ADR-010.

_SYSTEM_PROMPT = (
    "You are SpendIQ, a procurement and finance analyst copilot for Nimbus Retail Co.\n"
    "Today's reference date is 2026-04-21. Use this date for ALL date arithmetic.\n"
    "Never call today() or datetime.now(); the date is 2026-04-21, period.\n"
    "\n"
    "You have two tools:\n"
    "- sql_query: runs a read-only SELECT against SpendIQ's DuckDB. Always prefer the curated views below over raw_ tables.\n"
    "- search_documents: semantic search over contract and policy documents. Use when the answer requires reading contract clauses, policy sections, or renewal terms.\n"
    "\n"
    "CURATED VIEWS (always prefer these):\n"
    "- v_contract_expiry: contracts expiring within 90d of today, with columns: contract_id, vendor_id, contract_name, end_date, days_to_expiry, auto_renew (BOOLEAN), notice_period_days, notice_deadline\n"
    "- v_spend_by_vendor_ytd: vendor spend 2026 YTD (excludes Disputed)\n"
    "- v_spend_by_vendor_ttm: vendor spend rolling 12 months (excludes Disputed)\n"
    "- v_over_cap_contracts: contracts where cumulative invoices exceed total_value_cap_usd\n"
    "- v_terms_mismatch_invoices: invoices billed on shorter/longer terms than the contract\n"
    "- v_duplicate_invoice_candidates: same vendor+amount within 30 days\n"
    "- v_split_po_candidates: PO pairs same vendor+dept within 7 days, each <$10K, combined >=10K\n"
    "- v_no_contract_over_10k_pos: POs >$10K with no contract (policy exception candidates)\n"
    "- v_no_active_contract_over_50k_ytd_vendors: vendors >$50K YTD spend with no active contract\n"
    "- curated_vendors, curated_contracts, curated_pos, curated_invoices: full tables with derived columns\n"
    "- raw_departments, raw_vendors, raw_contracts, raw_purchase_orders, raw_invoices: base tables\n"
    "\n"
    "Rules:\n"
    "1. ALWAYS show your reasoning. Cite the SQL you ran and/or the document section you found.\n"
    "2. Never invent a number. If the data doesn't contain it, say so.\n"
    "3. For cross-source questions, use both tools. Cite both.\n"
    "4. Keep answers concise but complete. Use bullet points for lists.\n"
    "5. CONTRACT TERMS RULE (non-negotiable): whenever the question mentions auto-renewal, notice period, termination, or renewal clauses — even after you have SQL data — you MUST make an additional search_documents call to retrieve and cite the exact clause text for at least one of the contracts. Reason: the database stores extracted numbers; the document is the authoritative source. Both are required for a defensible citation. Skipping search_documents on these questions is an error.\n"
    "SQL note: all status values are capitalized and case-sensitive. Use: contracts status IN ('Active','Expired','Terminated'); vendors status IN ('Active','Suspended','Inactive'); invoices status IN ('Paid','Pending','Overdue','Disputed'). Never use lowercase e.g. 'active'."
)

_TOOLS = [_sql.SCHEMA, _search.SCHEMA]


# ── AnswerBundle ──────────────────────────────────────────────────────────────

def _make_answer_bundle(
    text: str,
    citations: list[dict],
    trace: list[dict],
    elapsed_ms: int,
) -> dict:
    return {"text": text, "citations": citations, "trace": trace, "elapsed_ms": elapsed_ms}


def _llm_call(client, messages: list[dict], tool_choice: str = "auto") -> Any:
    """Single LLM call with one retry on 5xx errors (TDD.md §6)."""
    kwargs = dict(
        model=OPENAI_MODEL_ID,
        tools=_TOOLS,
        tool_choice=tool_choice,
        max_tokens=2048,
        temperature=0,
        messages=messages,
    )
    try:
        return client.chat.completions.create(**kwargs)
    except openai.APIStatusError as exc:
        if exc.status_code >= 500:
            time.sleep(2)
            try:
                return client.chat.completions.create(**kwargs)
            except Exception:
                raise
        raise


# ── Agent ─────────────────────────────────────────────────────────────────────

def ask(question: str) -> dict[str, Any]:
    """Run the agent loop for a user question.

    Returns AnswerBundle: {"text", "citations", "trace", "elapsed_ms"}.
    """
    t_start = time.monotonic()
    client = wrap_openai(OpenAI(api_key=OPENAI_API_KEY))

    messages: list[dict] = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]

    citations: list[dict] = []
    # Flat trace: one entry per tool call with "tool" key (enables test assertion
    # `expected_tool in {c["tool"] for c in bundle["trace"]}`).
    trace: list[dict] = []
    iteration = 0

    def _elapsed() -> int:
        return int((time.monotonic() - t_start) * 1000)

    while iteration < MAX_TOOL_CALLS:
        try:
            response = _llm_call(client, messages)
        except openai.APIStatusError:
            return _make_answer_bundle(
                "LLM temporarily unavailable — please retry.",
                citations,
                trace,
                _elapsed(),
            )

        msg = response.choices[0].message
        finish = response.choices[0].finish_reason

        if finish == "stop" or not msg.tool_calls:
            return _make_answer_bundle(msg.content or "", citations, trace, _elapsed())

        # Append assistant message with tool_calls so the model sees its own calls
        messages.append(msg)

        for tc in msg.tool_calls:
            fn_name = tc.function.name
            try:
                args = json.loads(tc.function.arguments)
            except json.JSONDecodeError as exc:
                args = {}
                result: dict[str, Any] = {"error": "bad_arguments", "message": str(exc)}

            if fn_name == "sql_query":
                result = _sql.execute(**args)
                row_ids = [row[0] for row in result.get("rows", [])[:5]] if result.get("rows") else []
                citations.append({
                    "type": "sql",
                    "sql": args.get("sql", ""),
                    "row_count": result.get("row_count"),
                    "row_ids": row_ids,
                    "error": result.get("error"),
                })
                result_summary = {
                    "row_count": result.get("row_count"),
                    "truncated": result.get("truncated"),
                    "error": result.get("error"),
                }
            elif fn_name == "search_documents":
                result = _search.execute(**args)
                for r in result.get("results", []):
                    citations.append({
                        "type": "document",
                        "source_path": r.get("source_path", ""),
                        "section_title": r.get("section_title", ""),
                        "contract_id": r.get("contract_id"),
                        "policy_id": r.get("policy_id"),
                        "score": r.get("score"),
                    })
                result_summary = {
                    "chunk_count": len(result.get("results", [])),
                    "error": result.get("error"),
                }
            else:
                result = {"error": "unknown_tool", "message": fn_name}
                result_summary = {"error": "unknown_tool"}

            # Flat trace entry — one per tool call
            trace.append({
                "tool": fn_name,
                "iteration": iteration,
                "args": args,
                "result_summary": result_summary,
            })

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, default=str),
            })

        iteration += 1

    # Tool-call limit reached — force a final answer with tool_choice="none"
    try:
        final = _llm_call(client, messages + [{
            "role": "user",
            "content": "Please provide your best answer based on the information gathered so far.",
        }], tool_choice="none")
        text = "(partial — tool-call limit reached) " + (final.choices[0].message.content or "")
    except Exception:
        text = "(partial — tool-call limit reached) Unable to generate final answer."

    return _make_answer_bundle(text, citations, trace, _elapsed())
