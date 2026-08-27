<!--
docs/ADR.md — Architecture Decision Records for SpendIQ.
Audience: interviewer + build agents. Each ADR is Context / Decision / Alternatives / Consequences.
Referenced from DECISIONS.md D-016+ (one-liners linking here).
-->

# SpendIQ — Architecture Decision Records

## ADR-001. DuckDB for structured storage

**Context.** Prototype budget is ~3 hours; interviewer resets and re-ingests from a clean clone; row volumes are ~4,000 total. The brief recommends Postgres but does not enforce it.
**Decision.** Use DuckDB as an in-process file at `data/processed/spendiq.duckdb`. All raw + curated data lives here.
**Alternatives considered.** Postgres+pgvector (needs a running service / Docker); SQLite (weak analytical SQL).
**Consequences.** No service to manage; single-binary reproducibility; identical SQL surface for anything Claude generates. Loses Postgres-specific semantics and the pgvector option — both are named in `PRODUCTIONIZE.md` as easy production hardenings.

## ADR-002. ChromaDB for vectors, not pgvector

**Context.** We need a persistent, metadata-filterable vector store for ~50–100 chunks. With DuckDB chosen (ADR-001), pgvector would require introducing Postgres solely for embeddings.
**Decision.** ChromaDB local persistent store at `data/processed/chroma/`; single collection `spendiq_docs`.
**Alternatives considered.** pgvector (dragged in Postgres); FAISS + JSON metadata file (more glue).
**Consequences.** Zero-setup, in-process; native metadata filtering (`doc_type`, `contract_id`) that we rely on for citations. No hybrid BM25/vector out of the box — accepted at this chunk count (see SCOPE cut 8).

## ADR-003. PDF-first ingestion with MD-stub detection

**Context.** Three contracts (CTR-0001, CTR-0003, CTR-0013) exist as *both* a markdown stub and a PDF. The stubs are redirects — they contain no contract terms. Naive `.md`-only ingestion silently indexes three empty stubs and misses three of the largest and most-questioned contracts (`DATA_PROFILE.md §2`).
**Decision.** For every `.md` in `task-docs/contracts/`, detect stubs via a heuristic (`file < 500 bytes` AND text contains `"no contract terms"`); skip stubs; parse the sibling `.pdf` via `pypdf` (add to `requirements-core.txt` at Stage 1). For non-stub `.md`, ingest directly. Policies (`task-docs/policies/*.md`) are always markdown, no stub logic.
**Alternatives considered.** Ingest all `.md`; treat PDFs as out-of-scope; require manual mapping.
**Consequences.** Correctness on the three most-cited contracts. Small ingestion complexity. Adds one dependency (`pypdf`). Stub-skip decisions are logged to `dq_report.json` so the walkthrough can show the file that was skipped and why.

## ADR-004. Section-based chunking with size fallback

**Context.** Both contract and policy docs are cleanly structured with `##`-level headers ("§3 Renewal", "§4 Non-PO Invoices"). Users will ask questions like "what does §3 say" and expect a §-level citation.
**Decision.** Chunk by markdown `##` header (or the PDF's equivalent section boundary after extraction). Fallback: any section over 1,500 chars is split into 1,500-char pieces with 100-char overlap. Attach `section_title` metadata verbatim.
**Alternatives considered.** Fixed-size chunking (loses citation quality); per-paragraph (over-fragments); token-boundary chunking (over-engineered for prose this short).
**Consequences.** Citations name a real section number (e.g. `procurement_policy.md §3`), which is what the walkthrough demonstrates. A handful of very long sections trigger the size fallback; overlap prevents mid-clause cuts.

## ADR-005. Two-tool agent, general-purpose, not question-specific

**Context.** Brief requires ≥2 tools; the sample-question tiers T1–T4 span structured, unstructured, and cross-source. We can either expose two general tools or a bag of narrow ones (`list_vendors`, `get_contract`, `over_cap_contracts`, …).
**Decision.** Ship exactly two tools: `sql_query` (curated views) and `search_documents` (Chroma). Optional `today()` and `list_schema` if time permits.
**Alternatives considered.** Narrow purpose-built tools per T-question; a single super-tool with a `mode` flag.
**Consequences.** The tool surface stays small and testable. New questions do not need new tools — they need new SQL or a new query string. The curated view layer (see SCHEMA §2) does the heavy lifting deterministically; the agent only routes and synthesizes.

## ADR-006. SQL tool safety — read-only attach + parser-based validation

**Context.** The agent must not mutate the DB, escape into the OS, or issue multi-statement payloads. Regex allowlists on SQL are famously brittle.
**Decision.** (a) Attach DuckDB with `READ_ONLY`. (b) Validate every incoming `sql` by asking the DuckDB parser: `EXPLAIN {sql}` inside a try/except and inspect the statement type; accept only when the parser reports a single `SELECT`. Reject `INSERT`/`UPDATE`/`DELETE`/`ATTACH`/`COPY`/`PRAGMA`/`CREATE`/`DROP` and any multi-statement.
**Alternatives considered.** Regex allowlist (fragile); permission-only guard via file-mode (leaks other exploits via `ATTACH`).
**Consequences.** Two independent layers of safety (DB-level + parser-level). Bypass requires breaking DuckDB's own parser, not a regex. Rejects are returned as `{error: "validation_failed"}` and visible in the trace.

## ADR-007. Data-quality issues surfaced by the agent, not cleaned at ingestion

**Context.** The brief explicitly states that inconsistencies (POs on expired contracts, terms mismatches, over-cap invoicing, duplicate-looking invoices, split POs) are **expected** — they are the exact things a well-designed agent should surface. This is a required design principle of the exercise, not a preference.
**Decision.** Ingestion validates schema at the boundary (pandera), quarantines *schema-invalid* rows to `dq_report.json`, and otherwise loads everything else as-is. All *semantic* anomalies flow through to raw tables and are exposed via named curated views (`v_over_cap_contracts`, `v_terms_mismatch_invoices`, `v_duplicate_invoice_candidates`, `v_split_po_candidates`, `v_no_contract_over_10k_pos`, `v_no_active_contract_over_50k_ytd_vendors`).
**Alternatives considered.** Silent normalization / deduplication at ingestion; a "cleaned" curated schema that hides anomalies.
**Consequences.** The agent can answer questions like "which contracts are over their cap?" with a direct `SELECT * FROM v_over_cap_contracts` — the anomaly is the answer, not something to hide. This is the single most important design principle; it drives what we do NOT build.

## ADR-008. Deterministic-vs-LLM boundary

**Context.** LLMs are non-deterministic and slow; SQL is fast, exact, and auditable. Where should each be used?
**Decision.** The LLM does exactly three things: (a) route natural-language questions to tools with correct arguments, (b) read contract / policy prose returned by `search_documents`, (c) synthesize the final answer text with citations. **All arithmetic** — spend sums, YTD windows, days-to-expiry, cap-breach math, split-PO detection, duplicate-invoice heuristic, terms mismatch — is done in deterministic SQL inside curated views (see SCHEMA §2). The LLM never adds up numbers.
**Alternatives considered.** LLM-driven aggregation ("here are the raw rows, compute the totals"); LLM-generated SQL for everything with no pre-baked views.
**Consequences.** Answers are reproducible and defensible. The walkthrough can point at the SQL text in the Sources panel and say "this is what produced the number." Adding a new question is usually adding a view, not adjusting a prompt.

## ADR-009. Currency handling — `total_value_cap_usd` is USD-authoritative

**Context.** 8 contracts show native `currency` = GBP or EUR, but every PO and every invoice against them is USD (100%). No FX table is provided. The cap column is named `total_value_cap_usd`.
**Decision.** Treat `total_value_cap_usd` as USD, authoritative for cap-breach math. Display `contracts.currency` in answers as metadata ("this GBP-denominated contract"), but never use it for arithmetic. No FX conversion is performed anywhere in the pipeline.
**Alternatives considered.** Guess an FX rate (fabricates data); reject non-USD contracts (drops rows); build a mini FX table.
**Consequences.** All cap math is trivially correct if the cap column is truly USD-normalized. This is the single largest ambiguity in the dataset and is called out in `ASSUMPTIONS.md` A5 / A10 and again in the walkthrough. If the client says "the cap is native-currency," a small `v_over_cap_contracts` rewrite plus an FX join is the fix.

## ADR-010. Reference date fixed at 2026-04-21 via config

**Context.** Wall-clock date is 2026-08-27, but the brief anchors "today" to 2026-04-21. Using `datetime.now()` would silently change every expiring/YTD/overdue answer.
**Decision.** All date arithmetic reads `REFERENCE_DATE` from `src/config.py` (default `2026-04-21`, overridable via env). Curated views SUBSTITUTE this at view-creation time. The UI shows the reference date in the header.
**Alternatives considered.** `datetime.now()` (silently wrong); per-query override (breaks reproducibility).
**Consequences.** All numbers in `DATA_PROFILE.md` are reproducible from the code. Walkthrough can override the date to simulate "what does this look like on day X" without touching code.

## ADR-011. Streamlit for the chat UI, with a required Sources & Trace panel

**Context.** Brief accepts any UI ("a simple chat interface is fine") and scores source visibility above framework choice. Budget for UI is ~25 minutes.
**Decision.** Streamlit chat app (`src/serving/app.py`). Every answer renders an expandable "Sources & Trace" panel showing tool name, SQL text (verbatim), retrieved chunks with `source_path + section_title`, and elapsed time per tool call. Reference date shown in the app header.
**Alternatives considered.** Next.js + FastAPI (eats the whole UI budget); pure CLI (fails the "chat UI" deliverable).
**Consequences.** UI ships fast; source attribution is a first-class UI feature, not a footnote. Loses production UX polish — noted in SCOPE cut 3.

## ADR-012. LLM + embedding provider — OpenAI-only with LangSmith tracing

**Context.** Client confirmed at the architect checkpoint that OpenAI is the *only* provider available (single API key), and that LangSmith will be used for tracing. This supersedes the earlier plan (`DECISIONS.md` D-010 / D-027) that had Claude for reasoning + OpenAI for embeddings. Cost is a real constraint — the same key runs the demo *and* the test suite, so the model must be tool-use-capable but on the cheap tier.
**Decision.**
- **Reasoning LLM:** OpenAI `gpt-4o-mini` (cheap "normal tier", supports function calling, ~10× cheaper than `gpt-4o` — fits the "demo + testing on one key" constraint). Model ID lives in `src/config.py` as `OPENAI_MODEL_ID`, overridable via env.
- **Embeddings:** OpenAI `text-embedding-3-small` (unchanged from prior plan; same key).
- **Tool-use protocol:** OpenAI Chat Completions `tools=` with `type: "function"`; the two tools from `docs/TDD.md §4` are declared verbatim, JSON schemas unchanged. The agent loop consumes `choices[0].message.tool_calls` instead of Anthropic's `tool_use` blocks; everything else in `docs/TDD.md §5` is provider-agnostic.
- **Tracing:** LangSmith. Wrap the OpenAI client at construction: `from langsmith.wrappers import wrap_openai; client = wrap_openai(OpenAI())`. Every LLM call, tool call, and answer synthesis is captured as a run under project `spendiq`. Env vars: `LANGSMITH_API_KEY`, `LANGSMITH_TRACING=true`, `LANGSMITH_PROJECT=spendiq`. When `LANGSMITH_TRACING` is unset the wrapper is a no-op, so local runs without a LangSmith key still work.
- **Fallback:** if the OpenAI key is missing at ingestion time, the embedder falls back to local `sentence-transformers/all-MiniLM-L6-v2` and the DQ report records which embedder was used. There is no LLM fallback — if OpenAI is unreachable at query time, the agent surfaces the error in the trace and the UI shows the retry banner (see `docs/TDD.md §6`).
- **Prompt caching:** OpenAI does not offer explicit ephemeral cache_control like Anthropic; instead we keep the system-prompt + tool-definitions block byte-identical across turns so OpenAI's server-side prefix caching engages automatically (applies to `gpt-4o-mini` for prompts ≥1024 tokens — our schema description + tool defs comfortably exceed this).
**Alternatives considered.** Anthropic Claude (rejected: user has no Anthropic key); `gpt-4o` full (rejected: unnecessary cost for well-scoped tool use over ~4k rows); local `sentence-transformers`-only + no LLM (rejected: fails the "conversational copilot" deliverable).
**Consequences.** One key, one bill; simpler config. Loses Claude's tool-use quality — mitigated by the fact that our tools are narrow (`sql_query` over pre-baked views + `search_documents` over ~50–100 chunks) so `gpt-4o-mini` has plenty of headroom. Test runs against LangSmith are visible after the demo for auditability. This ADR **overturns** `DECISIONS.md` D-010 and D-027; see `DECISIONS.md` D-028 for the overturn entry.
