# SCOPE.md

**Written by:** Tech Lead (planning phase)
**Purpose:** first cut of what is IN and what is DELIBERATELY OUT for the 3-hour prototype. Every cut has a reason. Being able to defend the cuts is as important as delivering the build.

---

## In scope (what we ship)

### 1. Reproducible ingestion
- All 5 CSVs → DuckDB tables with schema-validated boundary (`pandera`).
- All 12 real contract MD files + 3 contract PDFs + 3 policy MDs → ChromaDB with section-level chunks and rich metadata (`contract_id`, `vendor_id`, `section`, `source_path`).
- MD stubs redirecting to PDFs are detected and skipped.
- A `dq_report.json` written at ingestion time with row counts, orphans, and every anomaly bucket from `DATA_PROFILE.md`.

### 2. Curated SQL layer + DQ views
Named views over the raw tables so the SQL tool can answer T1–T4 questions without the LLM re-deriving joins. Every question in the brief maps to at most one view:
- `v_contract_expiry`, `v_spend_by_vendor_ytd`, `v_spend_by_vendor_ttm`
- `v_over_cap_contracts`, `v_terms_mismatch_invoices`
- `v_duplicate_invoice_candidates`, `v_split_po_candidates`
- `v_no_contract_over_10k_pos`, `v_no_active_contract_over_50k_ytd_vendors`

### 3. Agent with two tools (T2 minimum met, T3/T4 supported)
- `sql_query` — read-only SQL over curated views + raw tables.
- `search_documents` — semantic search over Chroma with citation-ready output.
- Tool-use loop with structured trace.
- Prompt-cached schema in system prompt.
- Max tool calls per turn capped.

### 4. Chat UI with visible source attribution
- Streamlit chat page.
- Shows the reference date at the top.
- Every answer has an expandable "Sources & Trace" panel showing the SQL run + doc chunks used.

### 5. Representative integration tests
- 8–10 questions across T1–T4 with expected tool + expected minimum citation count.

### 6. Full narration + production docs
- Category A (root): `PROBLEM.md`, `DATA_PROFILE.md`, `ASSUMPTIONS.md`, `DECISIONS.md`, `FLOW.md`, `SCOPE.md`, `PRODUCTIONIZE.md`, `WALKTHROUGH.md`.
- Category B (`docs/`): `PRD.md`, `SCHEMA.md`, `TDD.md`, `ADR.md`, `DIAGRAMS.md`.

---

## Deliberately out of scope

### Cut 1 — Postgres + pgvector; using DuckDB instead
- **Why:** DuckDB is in-process, zero-setup, and interviewer-restartable in seconds. Postgres adds Docker or brew install and buys nothing at prototype scale. Both support SQL that Claude generates the same way.
- **Right call because:** the brief said "not enforced" and "we can provide a short-lived key" — this signals a *lightweight demo*, not a warehouse. Documented in ADR.
- **What we lose:** production Postgres semantics, pgvector's hybrid search. Both are noted in `PRODUCTIONIZE.md`.

### Cut 2 — dbt project / medallion (raw → staging → curated → gold)
- **Why:** Only 4,000 rows total; 4 layers is dogma without benefit here. A `curated_*` view layer over `raw_*` tables is enough.
- **Right call because:** the brief scores *judgment*, not adherence to a house style we made up.
- **What we lose:** dbt tests, docs, and lineage. `PRODUCTIONIZE.md` describes the migration path.

### Cut 3 — Custom UI / Next.js
- **Why:** Streamlit ships a working chat with source attribution in ~25 minutes. Next.js would eat all of Stages 4 + part of 3.
- **Right call because:** the brief says "chat is fine" and "simple UI." Sources & trace visibility is scored higher than framework choice.
- **What we lose:** production-grade UX. Two-minute PRODUCTIONIZE note covers the swap.

### Cut 4 — Authentication, multi-tenancy, rate limiting, RBAC
- **Why:** Single-machine demo, one user.
- **Right call because:** prototype. Covered in the Security section of `PRODUCTIONIZE.md`.

### Cut 5 — OCR for PDFs
- **Why:** The 3 PDFs are text-native (they were generated from source, not scanned). Direct text extraction works.
- **Right call because:** confirmed by inspection. `ASSUMPTIONS.md` A13 records the risk if real-world PDFs turn out to be scanned.

### Cut 6 — Currency normalization / FX table
- **Why:** All POs and invoices are USD in the source data; the cap column is `_usd`-suffixed. No FX table provided.
- **Right call because:** re-implementing FX without a rate table would be guessing. `ASSUMPTIONS.md` A5 + A10 record the interpretation; the biggest-risk flag in the summary section of this file marks it for the walkthrough.

### Cut 7 — Fine-tuning / custom embeddings training
- **Why:** Off-the-shelf embeddings + LLM handle this domain trivially; 15 contracts is far below any training threshold that would matter.
- **Right call because:** correct engineering discipline, not because we can't do it.

### Cut 8 — Re-ranker / hybrid search
- **Why:** With ~50–100 total chunks in the vector store, top-5 semantic hits are already precise. Adding BM25 + re-rank buys ~nothing measurable.
- **Right call because:** measured chunk count is small.
- **What we lose:** hybrid retrieval scales better in production. `PRODUCTIONIZE.md` names it as an easy hardening step.

### Cut 9 — Observability stack (OpenTelemetry, Prometheus, error tracker)
- **Why:** Prototype. Rich structured logs + tool-call trace are enough.
- **Right call because:** demo, not prod. `PRODUCTIONIZE.md` covers the plan.

### Cut 10 — Docker / IaC / CI/CD
- **Why:** Interviewer runs on the presenter's laptop.
- **Right call because:** `python -m src.ingestion.run` + `streamlit run …` is the deliverable, and both are called out in the README.

### Cut 11 — Question rewriting / follow-up memory beyond a single conversation
- **Why:** Streamlit session-scoped conversation is enough. No cross-session memory.
- **Right call because:** the demo is one live session.

### Cut 12 — Data-cleaning at ingestion
- **Why:** The mess *is* the point. Cleaning contract-terms mismatches or over-cap invoices would silently hide the exact anomalies the agent is supposed to surface.
- **Right call because:** brief explicitly says these inconsistencies are expected. Covered by `ASSUMPTIONS.md` A23.

### Cut 13 — Guardrails / PII scrubbing
- **Why:** No PII in the data (synthetic tax IDs, no personal data beyond employee names on POs which are non-sensitive).
- **Right call because:** verified by inspection.

### Cut 14 — Non-English handling, i18n
- **Why:** all data and docs are English.
- **Right call because:** confirmed by inspection.

### Cut 15 — Load / stress testing, autoscaling
- **Why:** Prototype scale.
- **Right call because:** demo. Covered in Scaling section of `PRODUCTIONIZE.md`.

---

## The rule for adding scope during the build

If a new question or feature comes up during the build, we ask three questions:
1. Is it required to answer the sample-question set correctly with citations?
2. Can we build it inside the remaining budget?
3. Does the walkthrough get *better* if we build it, or *worse* because it steals depth from a decision we can't defend?

If any answer is no, we cut it and record the cut in `DECISIONS.md`. Under-scoping is the mode, not the exception.
