<!--
docs/PRD.md — Product Requirements Document for SpendIQ.
Audience: senior engineer / interviewer during the walkthrough. Kept to ~one page.
Authored by the Architect, based on PROBLEM.md / ASSUMPTIONS.md / SCOPE.md.
-->

# SpendIQ — Product Requirements

## 1. Product statement

SpendIQ is a conversational copilot over Nimbus Retail Co.'s procurement, AP, and contract data. Users ask questions in English; the agent answers with grounded citations to the specific rows and document sections it used.

## 2. Users and pain

| User | Today's pain | What SpendIQ replaces |
|------|--------------|-----------------------|
| **Finance analyst** | Pivots ERP + shared drive + Excel to answer routine questions (YTD spend, terms mismatches, over-cap contracts, overdue invoices). | One chat surface with cited numbers. |
| **Procurement lead** | Tracks contract expirations and renewals across a folder of 15 documents + a spreadsheet; manually reconciles POs against contract caps. | Cited answers over both structured contract fields and clause-level document text. |

## 3. Success criteria (question-tier → tool → citation)

The prototype is successful when it correctly answers questions from all four tiers in `CANDIDATE_BRIEF.md §5` with visible citations. Reference date is fixed at **2026-04-21** (see `DECISIONS.md` D-006 / `docs/ADR.md` ADR-010).

| Tier | Illustrative question | Tool(s) invoked | Citation shape |
|------|-----------------------|-----------------|----------------|
| **T1 Structured only** | "Top 10 vendors by 2026 YTD spend." | `sql_query` (over `v_spend_by_vendor_ytd`) | SQL statement executed + list of `vendor_id`s and amounts. |
| **T2 Document only** | "What does the procurement policy say about splitting POs?" | `search_documents` (policy collection) | `source_path` + `section_title` (e.g., `procurement_policy.md §3`) + verbatim snippet. |
| **T3 Cross-source** | "Which auto-renewing contracts expire in the next 90 days and what is the notice window for each?" | `sql_query` (`v_contract_expiry`) → `search_documents` for renewal clause per hit. | Row IDs (`contract_id`) + document section (`§3 Renewal`) per contract. |
| **T4 Stretch** | "Contracts where cumulative invoices have exceeded the total value cap." | `sql_query` (`v_over_cap_contracts`) with optional per-hit `search_documents` for the cap clause. | `contract_id` + cap USD + cumulative USD + optional contract §4 quote. |

Each answer must render a **Sources & Trace** panel exposing tool name, SQL text (if any), retrieved chunks (if any), and elapsed time.

## 4. In / out of scope

- **In:** reproducible ingestion, curated SQL layer, two-tool agent, Streamlit chat UI with citations, integration test suite, docs. See `SCOPE.md`.
- **Out:** auth, multi-tenancy, Postgres/pgvector, dbt medallion, OCR, custom embeddings, hybrid re-ranker, observability stack, Docker/CI. See `SCOPE.md` cuts 1–15.

## 5. Explicit non-goals

- Not a data warehouse. Not a production system. Not fine-tuned. Not multi-user. Not multi-currency (all math is USD-authoritative; see `docs/ADR.md` ADR-009).

## 6. Acceptance

- `python -m src.ingestion.run` builds DuckDB + Chroma from a clean clone; DQ report written to `data/processed/dq_report.json`.
- `streamlit run src/serving/app.py` launches the chat; one question per tier returns a cited answer.
- `pytest -q` green on 8–10 representative questions with expected tool + minimum citation count.
