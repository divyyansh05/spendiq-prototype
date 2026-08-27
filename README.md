# SpendIQ — a Grounded Copilot for Procurement & Finance

**SpendIQ** is a conversational AI agent that answers natural-language questions across procurement, AP, and contract data for a mid-size retailer (Nimbus Retail Co., ~1,500 employees, ~USD 220M revenue). Every answer is grounded with citations to the exact SQL query executed and/or the specific contract clause retrieved.

Built as a time-boxed prototype for the **TechTorch AI & Data Engineer challenge**: 5 CSVs, 15 contract documents (3 PDF, 12 markdown), 3 policy documents. Reference date anchored to **2026-04-21** for reproducible answers.

```
User question  ─►  Agent (gpt-4o-mini)  ─►  sql_query  ─►  DuckDB (curated views)  ─┐
                                        └─►  search_documents  ─►  ChromaDB          │
                                                                                     │
                                         ◄──  cited answer + Sources & Trace panel  ◄┘
```

## What it can answer

Grouped by the four evaluation tiers from the brief:

| Tier | Example | Tool(s) | Grounded citation |
|------|---------|---------|-------------------|
| **T1 Structured** | *"Top 10 vendors by 2026 YTD spend"* | `sql_query` | SQL text + vendor IDs |
| **T2 Document** | *"What notice period is required to exit the Aperture SaaS subscription?"* | `search_documents` | `CTR-0013 §7 Termination` |
| **T3 Cross-source** | *"Which auto-renewing contracts expire in the next 90 days and what is the notice window for each?"* | both | contract IDs + `§3 Renewal` |
| **T4 Stretch** | *"Contracts where cumulative invoice spend has exceeded the total value cap"* | `sql_query` | 11 contracts, e.g. `CTR-0002` (17.7% over), `CTR-0008` (3.8× over) |

The agent also surfaces the data-quality issues that were deliberately baked into the dataset:
- 670 POs > USD 10K with no contract (procurement policy §4 exception candidates)
- 4 invoices billed on shorter payment terms than the underlying contract allows (AP policy §2 violation)
- 13 duplicate-invoice candidate pairs, 10 split-PO candidate pairs
- 20 vendors > USD 50K YTD spend with no active contract

Full profile: [`DATA_PROFILE.md`](DATA_PROFILE.md).

## Architecture in one page

```
CSVs ─► pandera validation ─► DuckDB (raw_* tables + 13 curated views)
Docs ─► stub-detect + PDF/MD parse ─► section chunker ─► OpenAI embeddings ─► ChromaDB

Streamlit UI ─► Agent runtime (OpenAI SDK wrapped with LangSmith)
                    │
                    ├── sql_query          (read-only DuckDB attach; parser-validated SELECT-only)
                    └── search_documents   (Chroma semantic search with metadata filter)
                    │
              AnswerBundle { text, citations[], trace[], elapsed_ms }
```

Full technical design: [`docs/TDD.md`](docs/TDD.md) · Architecture decisions: [`docs/ADR.md`](docs/ADR.md) · Diagrams: [`docs/DIAGRAMS.md`](docs/DIAGRAMS.md) · Data model: [`docs/SCHEMA.md`](docs/SCHEMA.md) · PRD: [`docs/PRD.md`](docs/PRD.md).

## Key design decisions (short list)

Full decision log: [`DECISIONS.md`](DECISIONS.md) (D-001 through D-030+).

- **DuckDB, not Postgres** — 4,000 rows total; single-file reproducibility from clean clone; identical SQL surface for anything the LLM generates. `ADR-001`.
- **ChromaDB, not pgvector** — kept the vector store in-process with the rest of the stack; native metadata filter for citations. `ADR-002`.
- **PDF-first for 3 contracts** — CTR-0001, CTR-0003, CTR-0013 exist as markdown *stubs* that redirect to PDFs. Naive `.md`-only ingestion silently misses three of the most-questioned contracts. Stub detection heuristic + `pypdf` fallback. `ADR-003`.
- **Two general tools, not question-specific tools** — `sql_query` + `search_documents` compose to answer all four tiers; hard-coded per-question tools bloat the surface without covering unseen questions. `ADR-005`.
- **Deterministic-first, LLM only where reasoning is required** — all arithmetic (spend sums, expiry math, cap breaches, split-PO detection, duplicate detection) is deterministic SQL in curated views. The LLM only routes questions to tools, reads contract prose, and synthesizes answers. `ADR-008`.
- **Data-quality issues surfaced by the agent, not cleaned at ingestion** — the mess in the data is the point; cleaning it defeats the exercise. Anomalies flow through to views the agent can query. `ADR-007`.
- **OpenAI-only stack (`gpt-4o-mini` + `text-embedding-3-small`) with LangSmith tracing** — single provider, cheap tier, function-calling; `wrap_openai()` is a no-op when the LangSmith key is unset. `ADR-012`.
- **Reference date fixed at 2026-04-21 via config, never `datetime.now()`** — dataset is anchored, so system time would silently drift every "expiring in 90 days" / "YTD" answer. `ADR-010`.

## Run it

**Prerequisites:** Python 3.11, an OpenAI API key.

```bash
# 1. Environment
python -m venv techtorch-venv
source techtorch-venv/bin/activate       # macOS / Linux
# techtorch-venv\Scripts\activate        # Windows PowerShell
pip install -r requirements-core.txt

# 2. Configure
cp .env.example .env
# Edit .env and set OPENAI_API_KEY (required).
# Optional: LANGSMITH_API_KEY + LANGSMITH_TRACING=true for run traces.

# 3. Ingest — REQUIRED before first run (rebuilds DuckDB + Chroma from CSVs; ~30-60s)
python -m src.ingestion.run
# → DuckDB at data/processed/spendiq.duckdb
# → Chroma at data/processed/chroma/
# → DQ report at data/processed/dq_report.json
# data/processed/ is gitignored — it's a build artifact, regenerated from data/raw/ + task-docs/.

# 4. Chat UI
streamlit run src/serving/app.py
# → http://localhost:8501 — every answer has a Sources & Trace panel.

# 5. CLI (quick testing)
python -m src.ai.ask "Which contracts auto-renew in the next 90 days?"

# 6. Tests
pytest -q                                # unit
pytest -q -m integration                 # 10 representative questions (needs OPENAI_API_KEY)
```

## Repository layout

```
data/raw/           input CSVs (5 files, ~4K rows total)
data/processed/     spendiq.duckdb + chroma/ + dq_report.json (regenerated by ingestion)
task-docs/          contracts (12 MD + 3 PDF) and 3 policy documents
src/config.py       env + reference date + paths
src/ingestion/      load_csv, load_docs, create_views, run
src/ai/             agent, tools (sql_query, search_documents), trace, ask CLI
src/serving/app.py  Streamlit chat with Sources & Trace panel
tests/              parametrized pytest suite (10 questions)
docs/               PRD, SCHEMA, TDD, ADR, DIAGRAMS (production artifacts)
```

Narration docs at the repo root: `DATA_PROFILE.md`, `ASSUMPTIONS.md`, `DECISIONS.md`, `FLOW.md`, `SCOPE.md`, `PRODUCTIONIZE.md`.

## Production readiness

Honest assessment in [`PRODUCTIONIZE.md`](PRODUCTIONIZE.md): what's production-ready today, security/threat, observability, scaling, rollout/rollback, SLO/SLA, and the prioritized "what I'd harden next" list.

## Credits

Built as a TechTorch AI & Data Engineer challenge prototype (2026-04). Dataset and policies from the TechTorch SpendIQ candidate package.

## License

MIT — see [`LICENSE`](LICENSE).
