# Integration test suite — SpendIQ agent (Stage 5, TDD §6 / PRD §6).
# Each test calls agent.ask() directly (no HTTP, no Streamlit).
# Run: pytest tests/test_questions.py -v -m integration
# Skipped automatically when OPENAI_API_KEY is not set (see conftest.py).

from __future__ import annotations

import pytest
from src.ai.agent import ask

# ---------------------------------------------------------------------------
# Test-case parametrize table
# (id, question, expected_tool, min_citations, expected_substrings)
# expected_substrings: at least ONE must appear in answer.text.lower()
# ---------------------------------------------------------------------------

TEST_CASES = [
    (
        "top5_vendors_ytd",
        "Who are our top 5 vendors by 2026 year-to-date spend?",
        "sql_query",
        1,
        ["vend-"],
    ),
    (
        "active_contracts_by_category",
        "How many active contracts do we have, broken down by category?",
        "sql_query",
        1,
        ["msa", "subscription", "retainer", "sow", "blanket"],
    ),
    (
        "stratos_ttm_spend",
        "What is our total spend with Stratos Cloud Services over the last 12 months?",
        "sql_query",
        1,
        ["stratos"],
    ),
    (
        "split_po_policy",
        "What does our procurement policy say about splitting purchase orders?",
        "search_documents",
        1,
        ["split"],
    ),
    (
        "aperture_notice_period",
        "What notice period is required to exit the Aperture SaaS subscription?",
        "search_documents",
        1,
        ["day", "notice", "90"],
    ),
    (
        "orion_renewal_terms",
        "Summarize the auto-renewal terms for our Orion Logistics contract.",
        "search_documents",
        1,
        ["orion"],
    ),
    (
        "autorenew_90d_notice",
        "Which contracts auto-renew in the next 90 days and what is the notice window for each?",
        "sql_query",
        1,  # 1 SQL citation guaranteed; search_documents may add more (Rule 5) but is non-deterministic at temp=0
        ["ctr-", "days", "notice"],
    ),
    (
        "terms_mismatch_shorter",
        "Find invoices whose billed payment terms are shorter than the terms stated in the underlying contract.",
        "sql_query",
        1,
        ["inv-", "shorter", "term"],
    ),
    (
        "over_cap_contracts",
        "Which contracts have had cumulative invoice spend exceeding their total value cap?",
        "sql_query",
        1,
        ["ctr-0002", "ctr-0008", "ctr-0014"],
    ),
    (
        "split_po_threshold",
        "Identify purchase orders that appear to have been split to stay under approval thresholds.",
        "sql_query",
        1,
        ["po-", "split", "threshold"],
    ),
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _tools_used(bundle: dict) -> set[str]:
    """Extract tool names from the flat trace."""
    return {entry["tool"] for entry in bundle.get("trace", []) if entry.get("tool")}


def _any_substring(text: str, substrings: list[str]) -> bool:
    """Return True if any of the substrings appear in text (case-insensitive)."""
    lower = text.lower()
    return any(s in lower for s in substrings)


# ---------------------------------------------------------------------------
# Parametrized integration tests
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.parametrize(
    "question,expected_tool,min_citations,expected_substrings",
    [pytest.param(q, t, mc, es, id=tid) for tid, q, t, mc, es in TEST_CASES],
)
def test_agent_question(
    question: str,
    expected_tool: str,
    min_citations: int,
    expected_substrings: list[str],
) -> None:
    bundle = ask(question)

    # 1. Answer must be non-empty
    assert bundle["text"], f"Empty answer for: {question!r}"

    # 2. Must not be a hard failure (LLM unavailable is a legitimate soft failure to surface)
    assert not bundle["text"].startswith("LLM temporarily unavailable"), (
        f"LLM unavailable for: {question!r}"
    )

    # 3. Minimum citation count
    assert len(bundle["citations"]) >= min_citations, (
        f"Expected ≥{min_citations} citations, got {len(bundle['citations'])} for: {question!r}"
    )

    # 4. Expected tool must appear in the trace
    tools = _tools_used(bundle)
    assert expected_tool in tools, (
        f"Expected tool '{expected_tool}' not in trace {tools} for: {question!r}"
    )

    # 5. At least one expected substring must appear in the answer
    assert _any_substring(bundle["text"], expected_substrings), (
        f"None of {expected_substrings} found in answer for: {question!r}\n"
        f"Answer: {bundle['text'][:300]}"
    )
