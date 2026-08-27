# SpendIQ Streamlit chat UI — C8 per TDD.md §1.
# Launch: streamlit run src/serving/app.py
# Imports only src.ai.agent; never touches DuckDB or Chroma directly (TDD §2).

from __future__ import annotations

import json
import sys
from pathlib import Path

# Ensure repo root is on sys.path so `src.*` imports resolve regardless of
# which directory Streamlit is invoked from.
_repo_root = Path(__file__).parent.parent.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

import streamlit as st

from src.ai.agent import ask
from src.config import (
    DUCKDB_PATH,
    CHROMA_PATH,
    REFERENCE_DATE,
    OPENAI_MODEL_ID,
)

# ── Page config ───────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="SpendIQ — Nimbus Retail Co.",
    page_icon="💼",
    layout="wide",
)

# ── Sources & Trace panel (defined before use) ────────────────────────────────

def _render_sources_panel(bundle: dict) -> None:
    """Render the Sources & Trace expander for an assistant answer."""
    with st.expander("Sources & Trace", expanded=False):
        text = bundle.get("text", "")
        if text.startswith("LLM temporarily unavailable"):
            st.error("⚠️ LLM temporarily unavailable — please try again.")
        elif text.startswith("(partial —"):
            st.warning("⚠️ Tool-call limit reached; answer may be incomplete.")

        elapsed = bundle.get("elapsed_ms", "?")
        st.caption(f"Total elapsed: {elapsed} ms")

        # Citations
        citations = bundle.get("citations", [])
        if citations:
            st.subheader("Citations")
            seen: set[str] = set()
            for c in citations:
                key = json.dumps(c, sort_keys=True)
                if key in seen:
                    continue
                seen.add(key)
                if c.get("type") == "sql":
                    row_count = c.get("row_count", "?")
                    row_ids = c.get("row_ids") or []
                    ids_str = f" — IDs: `{', '.join(str(x) for x in row_ids)}`" if row_ids else ""
                    st.markdown(f"**SQL** ({row_count} rows){ids_str}")
                    st.code(c.get("sql", ""), language="sql")
                elif c.get("type") == "document":
                    label = c.get("contract_id") or c.get("policy_id") or "doc"
                    section = c.get("section_title", "")
                    path = c.get("source_path", "")
                    score = c.get("score")
                    score_str = f" (score: {score:.2f})" if score is not None else ""
                    st.markdown(f"**{label}**{score_str} § {section}  \n`{path}`")
        else:
            st.caption("No citations recorded.")

        # Tool trace
        trace = bundle.get("trace", [])
        if trace:
            st.subheader("Tool trace")
            rows = []
            for entry in trace:
                tool = entry.get("tool", "?")
                i = entry.get("iteration", "?")
                summary = entry.get("result_summary", {})
                args = entry.get("args", {})
                if tool == "sql_query":
                    detail = str(args.get("sql", ""))[:60].replace("\n", " ") + "…"
                    result_str = (
                        f"{summary.get('row_count', '?')} rows"
                        + (" (trunc)" if summary.get("truncated") else "")
                        if not summary.get("error")
                        else f"error: {summary.get('error')}"
                    )
                elif tool == "search_documents":
                    detail = str(args.get("query", ""))[:60] + "…"
                    result_str = (
                        f"{summary.get('chunk_count', '?')} chunks"
                        if not summary.get("error")
                        else f"error: {summary.get('error')}"
                    )
                else:
                    detail = ""
                    result_str = str(summary.get("error", ""))
                rows.append({"iter": i, "tool": tool, "args": detail, "result": result_str})
            st.table(rows)


# ── Header ────────────────────────────────────────────────────────────────────

st.markdown(
    f"### SpendIQ — Nimbus Retail Co. &nbsp;&nbsp;|&nbsp;&nbsp; Reference date: {REFERENCE_DATE}",
    unsafe_allow_html=True,
)
st.divider()

# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    st.header("Configuration")
    st.text_input("DuckDB path", value=DUCKDB_PATH, disabled=True)
    st.text_input("Chroma path", value=CHROMA_PATH, disabled=True)
    st.text_input("Reference date", value=REFERENCE_DATE, disabled=True)
    st.text_input("Model", value=OPENAI_MODEL_ID, disabled=True)
    st.divider()
    if st.button("Clear conversation", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# ── Session state ─────────────────────────────────────────────────────────────

if "messages" not in st.session_state:
    st.session_state.messages = []

# ── Render conversation history ───────────────────────────────────────────────

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant" and "bundle" in msg:
            _render_sources_panel(msg["bundle"])

# ── Chat input ────────────────────────────────────────────────────────────────

if prompt := st.chat_input("Ask a question about vendors, contracts, spend, or policy…"):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Thinking…"):
            bundle = ask(prompt)

        text = bundle.get("text", "")

        if text.startswith("LLM temporarily unavailable"):
            st.error("⚠️ LLM temporarily unavailable — please try again.")
        elif text.startswith("(partial —"):
            st.warning("⚠️ Tool-call limit reached; answer may be incomplete.")

        st.markdown(text)
        _render_sources_panel(bundle)

    st.session_state.messages.append({
        "role": "assistant",
        "content": text,
        "bundle": bundle,
    })
