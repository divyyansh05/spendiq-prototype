# PLAN.md

**Written by:** Tech Lead (planning phase)
**Audience:** the Architect (next), then the Build agents.
**Purpose:** the ordered build sequence, in dependency order, with a one-line deliverable per stage and a hard budget in minutes. Total budget: **~3 hours** of build after this planning step and the Architect step.

---

## Recommendation: **full build** (data + AI + serving)

The task requires all three:
- **Data** — structured DB + document retrieval store are prerequisites for any answer.
- **AI** — the whole point is natural-language questions with tool use and citations.
- **Serving** — a chat UI is a hard deliverable.

The only place we cut aggressively is *depth per layer*, not *layers*. See `SCOPE.md`.

---

## Stage sequence (Architect → Build → Productionize)

### Stage 0 — Architect (Opus, mandatory human review before Stage 1) — ~20 min
Reads `PROBLEM.md`, `DATA_PROFILE.md`, `ASSUMPTIONS.md`, `SCOPE.md`. Produces the Category-B artifacts under `docs/`:
- `PRD.md`, `SCHEMA.md`, `TDD.md`, `ADR.md`, `DIAGRAMS.md`.

Writes no application code. Locks the DB choice, tool interfaces, chunking policy, LLM+embedding provider, and UI shape.

**Deliverable:** a spec the Build agents follow without invention.

---

### Stage 1 — Walking-skeleton ingestion (Sonnet) — ~30 min
Thin end-to-end slice, no depth yet.
- Add `pypdf` (or `pymupdf`) to `requirements-core.txt` and install.
- Create `data/processed/spendiq.duckdb`.
- Load the 5 CSVs 1:1 into raw tables with pandera schemas at the boundary.
- Detect and log data-quality flags (row counts, null counts, orphan checks, and every anomaly from `DATA_PROFILE.md`) to `data/processed/dq_report.json`.
- Load the 15 contracts (12 MD, 3 PDF, ignore the 3 MD stubs) + 3 policies into ChromaDB with section-level chunking.
- Print a summary table.

**Deliverable:** `python -m src.ingestion.run` builds a queryable DB and a populated vector store from a clean clone. Verified by running it.

---

### Stage 2 — Curated SQL layer + DQ views (Sonnet) — ~20 min
- Create curated views in DuckDB: `curated_vendors`, `curated_contracts`, `curated_pos`, `curated_invoices`, plus derived views:
  - `v_contract_expiry` (contract_id, days_to_expiry, notice_deadline)
  - `v_spend_by_vendor_ytd`, `v_spend_by_vendor_ttm`
  - `v_over_cap_contracts`, `v_terms_mismatch_invoices`, `v_duplicate_invoice_candidates`, `v_split_po_candidates`, `v_no_contract_over_10k_pos`
- Each view has a header comment: what it does, why, and the policy §.

**Deliverable:** `duckdb -c "SELECT * FROM v_over_cap_contracts LIMIT 5"` returns rows without any Python code involved. Verified with 3–4 spot-check queries against numbers in `DATA_PROFILE.md`.

---

### Stage 3 — Agent skeleton + two tools (Sonnet) — ~35 min
- `src/ai/tools/sql_query.py` — read-only SQL over the curated views. Validates the statement (uses DuckDB's parser, rejects non-SELECT).
- `src/ai/tools/search_documents.py` — semantic search over Chroma; returns chunks with `contract_id` / `policy_id`, `section`, `source_path`, `snippet`.
- `src/ai/agent.py` — Claude (Anthropic SDK) with tool-use loop, schema-in-system-prompt (prompt cached), max 5 tool calls per turn, structured trace logging.
- `src/ai/answer.py` — assembles the final answer: text + list of citations + tool trace.

**Deliverable:** a CLI (`python -m src.ai.ask "top 10 vendors by YTD spend"`) that returns a cited answer. Verified against 3 sample questions (one per tier).

---

### Stage 4 — Chat UI (Sonnet) — ~25 min
- Streamlit chat page: input, streaming response, expandable "Sources & Trace" panel showing SQL run + doc chunks retrieved.
- Show today's reference date at the top so the interviewer sees the anchor.
- One command to launch: `streamlit run src/serving/app.py`.

**Deliverable:** the interviewer types a question and sees the answer with sources. Verified by driving the app in a browser through 5 questions from the four tiers.

---

### Stage 5 — Quality: representative-question integration tests + honest limits (Sonnet) — ~15 min
- `tests/test_questions.py` — parametrized pytest of 8–10 representative questions with expected substrings / expected tool used / expected minimum citation count. Fails the build if any of them regresses.
- `docs/KNOWN_LIMITS.md` (short, honest) — every category of question the agent may struggle with, so the walkthrough can pre-empt them.

**Deliverable:** `pytest -q` passes; unknown/broken questions are listed.

---

### Stage 6 — Productionize + Walkthrough (Sonnet) — ~15 min
- `PRODUCTIONIZE.md` — the required sections (production-ready today, security/threat, observability, scaling, rollout/rollback, SLO/SLA, harden-next).
- `WALKTHROUGH.md` — the presenter's script assembled from every doc: 5-min architecture overview, 15-min live demo script (which question shows which capability), 20-min deep-dive with prepared answers, retro talking points.

**Deliverable:** the human can present the whole system from the docs without re-reading source code.

---

## Dependency graph

```
Stage 0 (Architect)
   │
   ▼
Stage 1 (Skeleton ingestion) ─┐
   │                          │
   ▼                          ▼
Stage 2 (Curated SQL views)   (unblocks Stage 3.sql tool)
   │
   ▼
Stage 3 (Agent + tools) ─────► Stage 4 (Chat UI)
   │                            │
   └───────► Stage 5 (Tests) ◄──┘
                    │
                    ▼
             Stage 6 (Productionize + Walkthrough)
```

Stage 1 → 2 → 3 is a hard chain. Stage 4 can start once Stage 3 has a working CLI. Stage 5 runs against whatever exists.

## Time budget check

| Stage | Est. minutes | Cumulative |
|-------|-------------|-----------|
| 0. Architect | 20 | 20 |
| 1. Skeleton ingestion | 30 | 50 |
| 2. Curated SQL | 20 | 70 |
| 3. Agent + 2 tools | 35 | 105 |
| 4. Chat UI | 25 | 130 |
| 5. Tests + limits | 15 | 145 |
| 6. Productionize + Walkthrough | 15 | 160 |
| **Buffer** | 20 | **180** |

3-hour budget met with 20 minutes of buffer for the inevitable "one library doesn't install" moment.

## Verification checklist at each stage

Non-negotiable: at the end of every stage the agent runs the code and reports the actual result. Broken layers are caught immediately.

| Stage | Verify command |
|-------|---------------|
| 1 | `python -m src.ingestion.run && duckdb data/processed/spendiq.duckdb -c "SELECT COUNT(*) FROM raw_invoices"` |
| 2 | `duckdb ... -c "SELECT * FROM v_over_cap_contracts"` (expect ~11 rows) |
| 3 | `python -m src.ai.ask "top 10 vendors by 2026 YTD spend"` shows cited answer |
| 4 | Streamlit page loads; a question returns with visible sources panel |
| 5 | `pytest -q` green |
| 6 | Docs render as markdown; script is copy-pasteable into the demo |

## Non-goals for this task (do not build)

- dbt project, medallion architecture, ELT scheduler.
- Postgres + pgvector (DuckDB replaces both; the choice is defended in ADR).
- Authentication, user management, multi-tenancy.
- Fine-tuned model, custom embeddings, RAG re-ranker.
- CI/CD, Docker, IaC.
- OCR (PDFs are text-based).
- Non-English handling.

Each of these is called out with reasoning in `SCOPE.md`.
