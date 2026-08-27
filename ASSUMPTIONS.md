# ASSUMPTIONS.md

**Written by:** Tech Lead (planning phase)
**Purpose:** Every place the task is ambiguous and how we chose to interpret it, plus what we would ask the client to confirm. If any of these are wrong the build changes — recording them here means the walkthrough can defend them explicitly.

Each entry: **Assumption → Rationale → What we'd confirm with the client.**

---

## Business-logic assumptions

### A1. "Today" is 2026-04-21 across the entire system
- **Assumption:** All date reasoning (contracts expiring, YTD spend, overdue detection, "last 6 months") is computed against a fixed reference date of **2026-04-21**, not the wall-clock date. This is passed into the app as a config value, not read from `datetime.now()`.
- **Rationale:** The brief anchors it explicitly. The wall-clock is later (2026-08-27), which would silently change every answer if we used it.
- **Confirm:** Should the reference date be configurable at query time (for "as-of" queries) or fixed at ingestion time? We chose fixed-at-config with the option to override — this matters for auditability.

### A2. "YTD" means the 2026 calendar year (Jan 1 → today)
- **Assumption:** Year-to-date means calendar year 2026 (2026-01-01 through 2026-04-21).
- **Rationale:** No fiscal-year signal in the data. Vendor `onboarded_date` and contract dates align to calendar years.
- **Confirm:** Does Nimbus operate on a fiscal year (e.g., Feb–Jan)? If so, YTD windows shift.

### A3. "Last 12 months" is a rolling window ending on the reference date
- **Assumption:** 2025-04-22 through 2026-04-21, inclusive.
- **Rationale:** Standard interpretation; the brief's sample question uses exact same phrasing.
- **Confirm:** Any preference for calendar-aligned vs rolling? We chose rolling.

### A4. "Spend" means invoice amount (not PO amount)
- **Assumption:** All spend aggregations (top vendors by YTD spend, cumulative contract spend, etc.) sum `invoices.amount`, filtered to statuses that represent actual money out the door.
- **Rationale:** Invoices are the truthful record; POs are commitments. AP three-way matching means invoice = paid or payable.
- **Follow-up choice:** for "spend" we count `Paid` + `Pending` + `Overdue` (money owed / paid). We **exclude** `Disputed` from spend but flag them separately.
- **Confirm:** Should `Disputed` count as spend? Some finance teams treat disputed invoices as booked until resolved.

### A5. Currency: `total_value_cap_usd` is already normalized to USD
- **Assumption:** Despite 8 contracts having `currency` = GBP or EUR, `total_value_cap_usd` is authoritative USD (the column name says so). All POs and invoices are in USD anyway (100% of them). No FX conversion is applied.
- **Rationale:** Column name suffix `_usd` is the strongest signal. And every downstream invoice against these contracts is already denominated in USD.
- **Confirm:** Was the invoice data pre-converted at some rate? For a real deployment we would need the FX table used and the conversion date.

### A6. `Active` contract status is authoritative except when contradicted by dates
- **Assumption:** Filter for "active contracts" uses `status = 'Active'` AND `end_date >= today` (belt-and-suspenders). Rows with `status = 'Active'` but past `end_date` (only CTR-0016) are surfaced as a data-quality flag, not silently used.
- **Rationale:** The `status` column disagrees with the derived state in one row; using both filters catches the drift.
- **Confirm:** Do they want us to trust `status` or derive it? We chose "trust `status` for user-facing counts but log discrepancies."

### A7. A missing `contract_id` on a PO means "no contract on file," not "contract unknown"
- **Assumption:** For any policy check like "PO > $10K without a contract," we treat NaN and empty string the same as "no contract."
- **Rationale:** Data dict says both are used for "not linked"; in the data all misses are NaN.
- **Confirm:** Is there ever a case where the contract exists but the PO simply didn't record its ID? For the prototype we assume no.

### A8. "Auto-renewing" means `auto_renew = True` on the contract row
- **Assumption:** No re-derivation from the contract document text. The CSV boolean is source of truth for structured queries; document text is the source for *terms* (notice period, renewal length) when the user asks about specifics.
- **Rationale:** Structured column exists and is unambiguous; document text is prose.
- **Confirm:** Do they want us to cross-validate the boolean against the document text? Nice-to-have, not required for T3.

### A9. Notice period in the CSV is the authoritative number for date arithmetic
- **Assumption:** `contracts.notice_period_days` drives "when must we decide by" calculations; document text is used to *explain* the terms, not to override them.
- **Rationale:** Same principle as A8 — structured wins for math, unstructured wins for prose.
- **Confirm:** Same as A8.

### A10. Non-USD `contracts.currency` is display metadata only
- **Assumption:** We show it in the answer ("this GBP-denominated contract") but do not use it for arithmetic.
- **Rationale:** All POs/invoices are USD; no FX table provided.
- **Confirm:** Is there an FX table anywhere we should be honoring? If yes, everything about spend/cap math needs a rate join.

## Data-modeling assumptions

### A11. Flat schema in DuckDB, one table per CSV
- **Assumption:** We load the CSVs 1:1 into DuckDB as `raw_*` tables and expose a curated view layer with typed columns, `today` filters, and derived fields (e.g., `days_to_expiry`). No dbt project.
- **Rationale:** Prototype scale. Adding dbt is overkill for 80 contracts and 1,600 invoices; a handful of SQL views ships faster and is just as auditable.
- **Confirm:** Does the interviewer want to see a dbt-style layered warehouse? If yes we'd add it in scope-plus.

### A12. Contract documents chunked at the section/clause level
- **Assumption:** Chunk by markdown `##` header (contracts and policies both use section headings) with a byte-length fallback for oversized sections. Attach metadata: `contract_id`, `contract_name`, `vendor_id`, `section_title`, `source_path`.
- **Rationale:** Both contract docs and policy docs are well-structured, and section-level chunks give clean citations ("§4 Fees and Payment Terms").
- **Confirm:** Preferred chunk size for their downstream? We chose 500–1,500 chars per chunk with overlap 100.

### A13. PDF text extraction is sufficient; no OCR
- **Assumption:** The 3 PDFs were generated from text, not scanned. Direct text extraction via `pypdf` or `pymupdf` will work; no OCR pipeline.
- **Rationale:** They are hand-authored contract PDFs, not scans.
- **Confirm:** Are any real-world contracts scanned images? For production we'd add Tesseract/OCR fallback.
- **Blocker:** neither `pypdf` nor `pymupdf` is currently installed in the venv (`pip list` shows only DuckDB/chromadb/fastapi/pandera/dbt-duckdb). **Action:** the Build agent adds `pypdf` (or `pymupdf`, faster and more reliable) to `requirements-core.txt` in the first task of ingestion. Recorded in DECISIONS.md.

### A14. Embeddings: local Chroma; provider = OpenAI `text-embedding-3-small`
- **Assumption:** ChromaDB (already installed) as the vector store; OpenAI embeddings via BYO API key. If OpenAI is unavailable at demo time we fall back to Anthropic or a local `sentence-transformers` model.
- **Rationale:** Chroma is in-process, no external dependency. `text-embedding-3-small` is cheap, fast, and well-covered. Local fallback removes demo-day risk.
- **Confirm:** Preferred provider? Client said BYO, so this is our call; be ready to justify.

### A15. LLM: default Anthropic Claude, model TBD by Architect
- **Assumption:** Anthropic SDK with Claude for the reasoning step. Sonnet 4.6 or Haiku 4.5 (Architect picks per latency vs quality). Prompt caching enabled (schema + tool definitions cached).
- **Rationale:** Sonnet is the default sweet spot for agentic tool use; Haiku is the fast alternative for the demo. Prompt caching is free wins on repeated schema tokens.
- **Confirm:** Any provider preference from Nimbus? They said BYO.

## Tool / agent design assumptions

### A16. Two-tool minimum (SQL + document retrieval), plus safe utilities
- **Assumption:** The agent exposes at minimum:
  1. `sql_query` — runs read-only SQL against DuckDB against a curated schema view.
  2. `search_documents` — semantic search over the vector store, returns chunks + citations.
  Plus, if time permits: `list_schema` (agent introspects tables/columns), `today()` (returns 2026-04-21).
- **Rationale:** Meets brief's minimum (2 tools) with headroom.
- **Confirm:** N/A — this is our design.

### A17. SQL tool is read-only and schema-scoped
- **Assumption:** Executed against a dedicated read-only DuckDB attach. No `INSERT`/`UPDATE`/`DELETE`/`ATTACH`/`COPY` allowed. Validated by SQL parsing (not regex) before execution.
- **Rationale:** Standard agentic-SQL safety. Also useful walkthrough talking point.
- **Confirm:** N/A.

### A18. Cited answers must name the specific rows / chunks
- **Assumption:** Every answer surfaces (a) which tool was used, (b) the SQL run (for structured questions) or the source path + section (for document questions), and (c) the concrete IDs the answer relies on.
- **Rationale:** Required by brief §3 ("Explains itself"). Also the fastest way to gain interviewer trust in the walkthrough.
- **Confirm:** N/A.

## Scope assumptions

### A19. Minimal chat UI, single conversation, no persistence
- **Assumption:** One user, one session. Streamlit or a minimal FastAPI + vanilla HTML/JS chat page. No login, no history, no multi-user. Message trace in-memory only.
- **Rationale:** Brief allows any UI ("chat is fine"). Streamlit is fastest to ship a chat that visibly shows source attribution.
- **Confirm:** Do they specifically want to see a React/Next.js front-end (recommended stack)? If yes, we still deliver the same chat semantics but the Architect swaps UI framework.

### A20. Local single-machine deployment for the demo
- **Assumption:** Everything runs on the presenter's laptop. Postgres is NOT required (DuckDB replaces it for prototype). No Docker required.
- **Rationale:** Fastest reproducible boot from a clean clone; interviewer said they will re-ingest.
- **Confirm:** They mentioned Postgres/pgvector as recommended. Be ready to explain why DuckDB is the right prototype call.

### A21. No auth, no rate limiting, no observability stack
- **Assumption:** Prototype has structured logs (rich console), a trace of every tool call, and nothing else. No Prometheus, no OpenTelemetry, no auth.
- **Rationale:** Prototype scope. Documented as an explicit cut in `SCOPE.md` and covered in `PRODUCTIONIZE.md`.
- **Confirm:** N/A — expected cut.

### A22. Test coverage is happy-path integration, not exhaustive unit tests
- **Assumption:** A pytest suite that runs ingestion end-to-end, asserts row counts, and runs 5–10 representative questions through the agent asserting the tool used and a substring in the answer.
- **Rationale:** With 3 hours, blanket unit tests trade off against a working system. Integration tests defend correctness of the seams that matter.
- **Confirm:** N/A.

## Things that are ambiguous and where we chose "flag, don't hide"

### A23. Data-quality issues from §5–§15 of DATA_PROFILE are features, not bugs
- **Assumption:** Every anomaly (POs on expired contracts, over-cap invoicing, split-PO candidates, duplicate invoices) is treated as **something the agent surfaces on request**, not something we clean or drop at ingestion.
- **Rationale:** The brief explicitly says these inconsistencies are "expected and are part of what a well-designed agent should be able to surface." Cleaning them would defeat the point.
- **Confirm:** N/A — this is the design intent.

### A24. Vendors with `Suspended`/`Inactive` status may still have historical spend
- **Assumption:** Historical spend and past contracts on `Suspended` / `Inactive` vendors are surfaced normally. New (2026+) activity to those vendors is flagged.
- **Rationale:** Analysts ask about "top vendors by lifetime spend" — a suspended vendor with a huge past footprint should show up.
- **Confirm:** Preferred behavior for the "active vendors only" filter? We default to including all statuses and let the user narrow.

---

## The single biggest ambiguity to flag to the client

**Currency and FX.** The `_usd` suffix on the cap column implies USD-normalized values, and every downstream invoice is USD-denominated, but the fact that 8 contracts show native GBP/EUR currency without a stored FX rate is the exact kind of data quirk that quietly breaks financial reporting in production. If Nimbus really operates multi-currency, we would need the FX table, the conversion date policy, and confirmation of whether `total_value_cap_usd` is set at contract signing or refreshed at reporting time. For the prototype we assume the column name and answer accordingly.
