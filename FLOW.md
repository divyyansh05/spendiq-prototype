# FLOW.md — End-to-end data flow for SpendIQ

**Last updated:** Stage 4 + 5 — Streamlit UI + Integration tests (2026-08-27)

---

## Stage 1: Ingestion (`python -m src.ingestion.run`)

**Input:** `data/raw/` (five CSVs) + `task-docs/` (contracts/ and policies/ directories)

**Step 1 — CSV → DuckDB raw tables** (`src/ingestion/load_csv.py`):
Five CSVs are read in dependency order (departments → vendors → contracts → purchase_orders → invoices). Each is preprocessed (blank strings converted to NULL on FK columns; boolean strings coerced), then validated against a pandera DataFrameSchema. Rows that fail validation are quarantined with the reason to a rejected_rows accumulator — never silently dropped. Accepted rows are inserted into `raw_*` tables in `data/processed/spendiq.duckdb` via DuckDB's pandas integration.

**Step 2 — Docs → ChromaDB** (`src/ingestion/load_docs.py`):
All `.md` files in `task-docs/contracts/` are checked against the stub heuristic (`size < 500 bytes AND contains "no contract terms"`). Stub files (CTR-0001, CTR-0003, CTR-0013) are skipped; their sibling `.pdf` files are parsed instead via `pypdf`. Non-stub `.md` files are read directly. All three `.md` policy files are read directly. Each document is chunked at `##` markdown headers; sections exceeding 1,500 characters are split further at sentence boundaries with 100-character overlap. Chunks are embedded in batch via OpenAI `text-embedding-3-small` (with 3-retry backoff and local `sentence-transformers/all-MiniLM-L6-v2` fallback). Each chunk is upserted into ChromaDB collection `spendiq_docs` with full citation metadata (doc_type, contract_id, vendor_id, section_title, source_path, chunk offsets).

**Step 3 — DQ report** (`src/ingestion/run.py`):
On completion, `data/processed/dq_report.json` is written with: run timestamp, reference date, per-table row counts, document stats, stub skip log, rejected rows, and embedder used. A Rich summary table is printed to stdout.

**Output:** `data/processed/spendiq.duckdb` (5 raw tables, ~5,677 rows total) + `data/processed/chroma/` (collection `spendiq_docs`, 148 chunks) + `data/processed/dq_report.json`

---

## Stage 1: Query path (`python -m src.ai.ask "<question>"`)

**Input:** user question string

**Config** (`src/config.py`): loads `.env`, exposes REFERENCE_DATE, paths, OpenAI/LangSmith keys, model IDs, MAX_TOOL_CALLS.

**Agent** (`src/ai/agent.py`): creates `wrap_openai(OpenAI())` client (LangSmith tracing; no-op when key absent). Builds a byte-identical system prompt with REFERENCE_DATE, table schema, and key SQL patterns. Calls `gpt-4o-mini` with two tools in a loop (max 5 iterations):

- **`sql_query` tool** (`src/ai/tools/sql_query.py`): receives SQL from the model → checks for semicolons (multi-statement rejection) → checks first token is SELECT → validates via `EXPLAIN {sql}` on a read-only DuckDB connection → executes with row cap in a thread with 5s timeout → returns columns/rows/metadata. On any failure, returns a typed error dict so the model can retry.

- **`search_documents` tool** (`src/ai/tools/search_documents.py`): embeds the query string via OpenAI (same retry + fallback) → queries ChromaDB `spendiq_docs` with optional `where` filter for doc_type/contract_id → returns ranked chunks with citation metadata (source_path, section_title, contract_id, policy_id, score).

After each tool result, the agent appends a citation entry (SQL used + row count, or document + section). Loop ends on `finish_reason=stop` or iteration cap. If cap hit, a final forced-answer call produces a "(partial)" prefixed response.

**Output:** `AnswerBundle` — `{text: str, citations: list, trace: list}` — printed to stdout with Rich formatting.

---

---

## Stage 2: Curated SQL views (`src/ingestion/create_views.py`)

**Triggered by:** Step 3 of `python -m src.ingestion.run` (after CSV load and doc ingestion).

**Input:** five populated `raw_*` tables in `data/processed/spendiq.duckdb`.

**What it creates:** 13 `CREATE OR REPLACE VIEW` statements — all date math pinned to `REFERENCE_DATE = 2026-04-21` (ADR-010). Views are cheap to recreate and re-derivable from raw data at any time.

**4 base curated views** (typed passthroughs + derived columns):
- `curated_vendors` — `raw_vendors` + `is_active := status = 'Active'`. Uniform vendor lookup for the agent.
- `curated_contracts` — `raw_contracts` + `days_to_expiry` (integer, negative if expired) + `is_active_by_date` (end_date >= reference). Lets the agent compare contract status vs derived state (CTR-0016 anomaly surfaces here).
- `curated_pos` — `raw_purchase_orders` passthrough under a consistent prefix.
- `curated_invoices` — `raw_invoices` + `is_overdue := due_date < reference AND status ≠ 'Paid'`. Exposes the 238 truly overdue invoices including the 6 still marked Pending.

**9 question-anchored views** (pre-computed joins and aggregates for the agent's tools):
- `v_contract_expiry` — 12 Active contracts expiring within 90 days, with `notice_deadline` pre-computed. Agent uses for T3 renewal-window questions. (9 auto-renew = TRUE.)
- `v_spend_by_vendor_ytd` — YTD 2026 invoice spend per vendor (non-Disputed), ordered by spend desc. Agent uses for T1 top-vendor questions.
- `v_spend_by_vendor_ttm` — trailing-12-month spend per vendor. Agent uses for rolling-12-month comparisons.
- `v_over_cap_contracts` — 11 contracts where cumulative invoice spend (via invoice→PO→contract join) exceeds `total_value_cap_usd`. Agent uses for T4 cap-breach questions.
- `v_terms_mismatch_invoices` — 6 invoices billed on payment terms differing from the underlying contract (4 shorter = AP §2 violation). Agent uses for AP-compliance questions.
- `v_duplicate_invoice_candidates` — 13 suspicious invoice pairs (same vendor + amount, within 30 days). Agent uses for T4 AP §5 duplicate-detection questions.
- `v_split_po_candidates` — 10 PO pairs from same vendor+dept within 7 days, individually under $10K but combined over $10K. Agent uses for T3 split-PO questions.
- `v_no_contract_over_10k_pos` — 670 POs over $10K with no contract (each requires CFO exception per Procurement §4). Agent uses for T3/T4 governance questions.
- `v_no_active_contract_over_50k_ytd_vendors` — 20 vendors with 2026 YTD spend > $50K but no Active contract. Agent uses for T3 cross-source policy questions.

**Output:** 13 views registered in `data/processed/spendiq.duckdb`; console prints "Views created."

---

## Stage 3: Agent hardening (`src/ai/`)

**Hardened components** (all verified against T1–T4 question tiers):

**`src/ai/agent.py`** — full production loop per TDD §5:
- `client = wrap_openai(OpenAI())` — LangSmith tracing; no-op when key absent.
- System prompt byte-identical: exact role + REFERENCE_DATE=2026-04-21 + curated-view list with column detail + 5 rules (including Rule 5: CONTRACT TERMS RULE — forces search_documents call on renewal/notice/termination questions).
- `chat.completions.create(model=gpt-4o-mini, tools=[sql_query, search_documents], tool_choice="auto", max_tokens=2048, temperature=0)`.
- Tool dispatch loop (max `MAX_TOOL_CALLS=5`): each result appended as `role="tool"` message; trace entry records `result_summary` (row_count or chunk_count + error).
- Citation assembly: sql_query → sql text + row_count + up to 5 row IDs (first column); search_documents → source_path + section_title + contract_id + score per result.
- Cap hit: forced final answer prefixed "(partial — tool-call limit reached)".
- OpenAI 5xx: retry once after 2s; on second failure return `AnswerBundle(text="LLM temporarily unavailable")`.
- Returns `AnswerBundle(text, citations, trace, elapsed_ms)`.

**`src/ai/tools/sql_query.py`** — validation order per TDD §4.1 + D-032:
1. Reject semicolons (multi-statement).
2. Open DuckDB `read_only=True`.
3. `EXPLAIN {sql}` — catches syntax errors; any exception → `{error: "validation_failed"}`.
4. First-token check: must be `SELECT`; banned-keyword scan on all lowercase tokens (INSERT/UPDATE/DELETE/CREATE/DROP/ATTACH/COPY/PRAGMA).
5. Execute in thread with 5s wall-clock timeout; row cap enforced.
6. Return `{columns, rows, row_count, truncated, elapsed_ms}` or typed error dict.

**`src/ai/tools/search_documents.py`** — unchanged from Stage 1 (was correct):
- `doc_type` and/or `contract_id` applied as ChromaDB `where` filter.
- Returns all 9 metadata fields from SCHEMA.md §3 per result chunk.
- Empty result → `{"results": []}` — never an error.

**`src/ai/trace.py`** — new (C9 per TDD §5):
- Rich console logger to stderr.
- After each turn: prints question, each tool call (name + args preview + row/chunk count), citations, elapsed_ms.

**`src/ai/ask.py`** — hardened CLI:
- Calls `log_turn(question, bundle)` after each `ask()` for trace output.
- Displays answer + elapsed_ms + deduplicated citations (SQL row IDs, document contract_id + section_title + score).

**Verification results (T1–T4 all PASS):**
- T1: `v_spend_by_vendor_ytd`, 10 vendors + USD amounts, SQL cited. ✓
- T2: `search_documents`, CTR-0013 (PDF), 120-day notice, section cited. ✓
- T3: `v_contract_expiry` (9 auto-renewing rows), search_documents for renewal clauses (CTR-0001/0002/0007/0011/0014), contract_ids + §Renewal section titles cited. ✓
- T4: `v_over_cap_contracts` (11 rows), CTR-0002/CTR-0008/CTR-0014 all present with over-by amounts. ✓

---

## Stage 4: Streamlit chat UI (`src/serving/app.py`)

**Launch:** `streamlit run src/serving/app.py` → http://localhost:8501

**Header:** "SpendIQ — Nimbus Retail Co. | Reference date: 2026-04-21" (static; from `src/config.py`).

**Sidebar:** DuckDB path, Chroma path, reference date, model ID (read from config, no secrets shown). "Clear conversation" button resets `st.session_state.messages`.

**Chat loop:**
- `st.chat_input` captures user message → appended to `st.session_state.messages`.
- `ask(question)` called → returns `AnswerBundle(text, citations, trace, elapsed_ms)`.
- `st.chat_message("assistant")` renders answer text.
- Error banners: `st.error` if text starts with "LLM temporarily unavailable"; `st.warning` if text starts with "(partial —".
- `st.expander("Sources & Trace", expanded=False)` per answer contains:
  - Citations: SQL code block + row count + row IDs, or doc contract_id + section + path + score.
  - Tool trace table: tool name | args preview | result (rows/chunks/error) per call.
  - Total elapsed ms.
- Full conversation persisted in `st.session_state.messages` (role + content + bundle).

**Wiring:** UI → `src.ai.agent.ask` only. Never imports DuckDB or ChromaDB directly (TDD §2).

---

## Stage 5: Integration test suite (`tests/`)

**Files:** `tests/conftest.py` (skip integration marker), `tests/test_questions.py` (10 parametrized tests).

**Conftest:** `pytest_collection_modifyitems` auto-skips `@pytest.mark.integration` tests when `OPENAI_API_KEY` is absent — `pytest -q` runs clean with no key.

**Test design:** Each test calls `ask(question)` directly; asserts:
1. `bundle["text"]` non-empty and not "LLM temporarily unavailable".
2. `len(bundle["citations"]) >= min_citations`.
3. `expected_tool in {c["tool"] for c in bundle["trace"]}` — flat trace with "tool" key.
4. At least one of `expected_substrings` in `bundle["text"].lower()`.

**10 questions cover:** T1 (top vendors YTD, active contracts breakdown, Stratos TTM); T2 (split-PO policy, Aperture notice, Orion renewal); T3 (auto-renew 90d, terms mismatch, split PO); T4 (over-cap contracts).

**Verification:** `pytest tests/test_questions.py -v -m integration` → **10 passed** in 91s.
