# CLAUDE.md — Project Operating Contract

This file is read automatically by Claude Code at the start of every session. It is the shared memory and rulebook for **all** agents/prompts working in this repo. Every agent MUST read this first and obey it. Do not violate these rules even if a prompt seems to invite it.

---

## What this project is

A **time-boxed prototype** built for the TechTorch "AI Full-Stack Data Engineer" prototyping session. The engineer receives a task (PDF) + data (zip), builds a working solution in ~3 hours with AI assistance, then walks through and defends every decision.

**The build is table stakes. The walkthrough is the test.** So the guiding rule of this repo: **nothing lives only in an agent's head or in chat scrollback — every decision, every file's purpose, every tradeoff is written to disk as the build happens.** The human must be able to open a file and answer any question about the system.

---

## Golden rules (all agents, always)

1. **Deterministic-first.** Use plain code, SQL, and business rules for anything that doesn't require genuine reasoning. Use an LLM/ML step **only** where reasoning is actually required. If you use an LLM, it must be observable and explainable (log inputs, outputs, and the reasoning/score), grounded in real data, and it must fail safe (never crash the pipeline; degrade to a logged default).

2. **Validate at the boundary. Fail loud.** Validate data at ingestion against the schema. Bad records are quarantined and logged **with a reason** — never silently dropped, never silently coerced.

3. **Write as you build.** Every file gets a header comment (what it does, why it exists). Every non-trivial decision is appended to `DECISIONS.md` (chose X, rejected Y, because Z). The end-to-end flow is kept current in `FLOW.md`.

4. **Design to the outcome. Do not over-engineer.** Build what the task's success criteria require and no more. Deliberately-not-doing something is a valid, senior choice — record it in `SCOPE.md`.

5. **Walking skeleton first.** The first build step must produce a thin end-to-end slice that RUNS (data in → core transform → core output) before any depth is added. Depth comes after the skeleton works.

6. **Verify before moving on.** After writing code, RUN it and report the result. A broken layer must be caught immediately, not built upon.

7. **Stay in sync via the docs.** The documents below are the shared state. Read the relevant ones as input before you act; write your outputs back to them. Never contradict a decision already recorded without recording the change and why.

---

## Repo structure

```
data/raw/         # input data (the provided zip is unpacked here)
data/processed/   # pipeline outputs
src/ingestion/    # load + validate
src/transform/    # core transforms
src/quality/      # data-quality checks / tests helpers
src/ai/           # AI/ML step (only if the task needs one)
src/serving/      # API / UI / report (only if the task needs one)
docs/             # Category B — production artifacts (see below)
tests/            # pytest
notebooks/        # optional exploration
```

Root-level docs are **Category A** (narration). `docs/` holds **Category B** (production artifacts).

---

## The two document categories (the shared memory)

### Category A — narration (verbose, plain English, for the human to present from)
- `PROBLEM.md` — the task restated: goal, inputs, expected output, constraints.
- `DATA_PROFILE.md` — real profile of the data incl. every quality problem found, with concrete examples.
- `ASSUMPTIONS.md` — every assumption made on ambiguous points, and what would be confirmed with the client.
- `DECISIONS.md` — running decision log: chose / rejected / why. (Appended by every agent.)
- `FLOW.md` — end-to-end flow in plain English, file by file, input → output.
- `SCOPE.md` — what's built, what's cut, why the cut is right for a 3-hour prototype.
- `PRODUCTIONIZE.md` — "would it work in production?" with named sections: What's production-ready today · Security/Threat · Observability & Monitoring · Scaling · Rollout & Rollback · SLO/SLA · What I'd harden next.
- `WALKTHROUGH.md` — the human's presentation script, assembled from the above. Written last.

### Category B — production artifacts (precise, technical, to SHOW). Capped at 5 files.
- `docs/PRD.md` — product requirements: what/who/success criteria/scope. One page.
- `docs/SCHEMA.md` — backend schema / data model: layers (raw→staging→curated/gold) or entities, with fields, types, keys, grain, constraints. Populated from the real data, not a template.
- `docs/TDD.md` — technical design: components, connections, data flow, key choices, failure modes.
- `docs/ADR.md` — architecture decision records: Context / Decision / Alternatives / Consequences.
- `docs/DIAGRAMS.md` — Mermaid only: architecture + data-flow (+ sequence if there's a request/response path).

**Do not create additional Category-B files.** Threat model, observability, SLO, and runbook are **sections inside `PRODUCTIONIZE.md`**, not separate documents — this protects the token/credit budget.

---

## Agent roles and the pipeline

Agents run in a fixed sequence; each reads the docs the previous one produced and writes its own outputs back. The task's specifics flow through the documents, not through re-explanation.

- **Tech Lead** (Opus) — understand + plan; writes `PROBLEM`, `DATA_PROFILE`, `ASSUMPTIONS`, `PLAN`, `SCOPE`; inits `DECISIONS`. No code.
- **Architect** (Opus) — system design; writes all Category-B docs. No application code. **A mandatory human review happens after this step** — do not assume it's skipped.
- **Build agents** (Sonnet) — Skeleton → Data/Transform → AI (if needed) → Serving/Quality. Each reads `docs/TDD.md` + `docs/SCHEMA.md` + `FLOW.md`, builds its layer, updates `FLOW`/`DECISIONS`/headers, and RUNS the result.
- **Productionizer** (Sonnet) — writes `PRODUCTIONIZE.md` and `WALKTHROUGH.md` from everything in the repo.

**Model discipline:** heavy reasoning (Tech Lead, Architect) is authored on Opus and banked into the docs so the Sonnet build agents follow a spec rather than invent one.

---

## Stack defaults (the arsenal)

Installed and verified in `techtorch-venv`. Choose per task; do not add heavy dependencies without recording the reason in `DECISIONS.md`.

- **Data (default):** pandas, DuckDB, polars, pyarrow. **Prefer DuckDB + pandas** at prototype scale.
- **Spark:** PySpark 3.5.3 is available but is **opt-in** — use only if the task is genuinely large-scale, and record the choice. At prototype scale, DuckDB does the same work without the JVM overhead.
- **Validation:** pydantic, pandera.
- **Transform:** dbt-duckdb (available if a SQL-transform layer fits).
- **AI:** openai, anthropic, tiktoken; chromadb for local vector store (only if RAG is needed). Keys come from `.env` (gitignored) — never hardcode secrets.
- **Serving:** FastAPI + uvicorn; httpx/requests.
- **Testing:** pytest. **Dev UX:** rich.

---

## Guardrails

- **Secrets:** never commit `.env` or any key. Read config from environment. `.env` is gitignored.
- **Data:** client data stays in `data/` (gitignored). Do not commit provided data to a public repo.
- **No fabrication:** never invent a data value, metric, or result. If a number isn't derivable from the data, say so — don't guess.
- **Reproducible:** the project must run from a fresh clone following `README.md`. Keep the run command current.
- **Commit hygiene:** small, meaningful commits per build stage.

---

## Definition of done (for the session)

1. A working end-to-end slice that runs on the real data and produces the expected output.
2. Data-quality problems handled explicitly and logged.
3. Category-A and Category-B docs complete and consistent with the code.
4. `WALKTHROUGH.md` written such that the human can present and defend the whole system from the docs.