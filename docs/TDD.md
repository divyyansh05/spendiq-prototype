<!--
docs/TDD.md — Technical design for SpendIQ.
Audience: Build agents (Stages 3–5) and the walkthrough.
Complements docs/SCHEMA.md (data) and docs/ADR.md (why).
-->

# SpendIQ — Technical Design

## 1. Components

| # | Component | Role | Path |
|---|-----------|------|------|
| C1 | Ingestion | CSV → pandera → DuckDB raw; docs → parser → chunker → embedder → Chroma. | `src/ingestion/` |
| C2 | DQ reporter | Writes `data/processed/dq_report.json`; anomaly counts, orphans, stub skips. | `src/quality/` |
| C3 | DuckDB store | Single file `data/processed/spendiq.duckdb`; raw + curated views. | file-only |
| C4 | Chroma store | Persistent client at `data/processed/chroma/`, collection `spendiq_docs`. | file-only |
| C5 | Agent runtime | OpenAI SDK (`gpt-4o-mini`), tool-use loop, structured trace, LangSmith wrap for observability. | `src/ai/agent.py` |
| C6 | Tool: `sql_query` | Read-only DuckDB attach; single-SELECT validation via DuckDB parser. | `src/ai/tools/sql_query.py` |
| C7 | Tool: `search_documents` | Chroma semantic search with metadata pass-through. | `src/ai/tools/search_documents.py` |
| C8 | UI (Streamlit) | Chat page + Sources & Trace panel; shows `REFERENCE_DATE` in header. | `src/serving/app.py` |
| C9 | Trace logger | Rich structured log per turn: user msg, tool calls, tool results, final answer, elapsed. | `src/ai/trace.py` |
| C10 | Config | `src/config.py` reads `.env`; exposes `REFERENCE_DATE`, `DUCKDB_PATH`, `CHROMA_PATH`, provider keys, model IDs, `MAX_TOOL_CALLS`. | `src/config.py` |

## 2. Wiring

- C1 imports C10; writes to C3, C4, C2.
- C6 opens C3 read-only (`ATTACH … (READ_ONLY)`); C7 opens C4 read-only.
- C5 imports C6, C7, C9, C10; the OpenAI client is instantiated once at agent init and wrapped with `langsmith.wrappers.wrap_openai(...)` so every call is captured as a LangSmith run (project = `spendiq`). Wrapping is a no-op when `LANGSMITH_TRACING` is unset, so local runs without a LangSmith key still work.
- C8 imports C5 and renders whatever the agent returns (answer text + trace object).
- No component reaches around another. UI never touches DuckDB or Chroma directly.

```
CSVs ─┐                                  ┌─► DuckDB (C3) ◄──── sql_query (C6) ─┐
      ├─► Ingestion (C1) ─► DQ (C2)      │                                     │
Docs ─┘                                  └─► Chroma (C4) ◄── search_documents (C7)
                                                                                │
                     Streamlit UI (C8) ─► Agent runtime (C5) ─► OpenAI API ─────┤
                                              │                                 │
                                              └── wrap_openai() ─► LangSmith ──►│
                              ▲                    │                            │
                              └─── trace (C9) ─────┴────────────────────────────┘
```

## 3. Data flow

**Ingestion path.**
CSV files → pandera schema validation (row-level; failures quarantined to `dq_report.json`) → `INSERT` into `raw_*` DuckDB tables → `CREATE OR REPLACE VIEW` for curated + question-anchored views (see `docs/SCHEMA.md §2`) → done.

Docs path: for each file under `task-docs/contracts/` and `task-docs/policies/`, detect stubs (see ADR-003), route MD → text as-is, PDF → `pypdf`/`pymupdf` text extract → section chunker (`##` header, size fallback 1,500 chars / 100 overlap, see ADR-004) → embedder (OpenAI, ADR-012 fallback) → Chroma `add` with the metadata schema in `docs/SCHEMA.md §3`.

**Query path.**
UI (C8) captures user turn → passes to Agent (C5) → OpenAI `chat.completions.create(model="gpt-4o-mini", tools=[...])` receives the byte-identical system prompt (schema + tool defs, sized to engage OpenAI server-side prefix caching) + user question + `REFERENCE_DATE` as an injected fact → model returns `choices[0].message.tool_calls` → C5 dispatches each `tool_call` to C6/C7 → tool result appended as a `role="tool"` message → loop until `finish_reason = stop` or `MAX_TOOL_CALLS` reached → C5 assembles `AnswerBundle` = `{text, citations[], trace[]}` → UI renders answer + Sources & Trace panel. LangSmith captures every call in the wrapped client.

## 4. Tool interfaces

Both tools use the Anthropic `tool_use` protocol; their JSON schemas are declared in the agent's `tools=` list at each `messages.create` call. The safety contract for each is enforced inside the tool implementation, never trusted from the model.

### 4.1 `sql_query`

```json
{
  "name": "sql_query",
  "description": "Run a single read-only SELECT against the SpendIQ DuckDB. Prefer curated views (v_*, curated_*) named in docs/SCHEMA.md §2. Reference date is 2026-04-21.",
  "input_schema": {
    "type": "object",
    "properties": {
      "sql":       {"type": "string", "description": "One SELECT statement. No semicolon-chaining, no DDL/DML."},
      "row_limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100}
    },
    "required": ["sql"]
  }
}
```

Response:

```json
{
  "columns": ["col_a", "col_b"],
  "rows":    [["...","..."]],
  "row_count": 42,
  "truncated": false,
  "elapsed_ms": 12
}
```

Error shape (returned as tool result, model sees it and can retry):

```json
{ "error": "validation_failed | execution_failed | timeout", "message": "..." }
```

Safety contract:
- DuckDB attached with `READ_ONLY`. No write permission at the OS/DB level.
- Validation: parse via `duckdb.sql(f"EXPLAIN {sql}")` inside a try/except; then inspect the logical plan / statement type — accept only if statement type is `SELECT` (no `INSERT`/`UPDATE`/`DELETE`/`ATTACH`/`COPY`/`PRAGMA`/`CREATE`/`DROP`). No regex allowlisting (see ADR-006).
- Multi-statement rejected (parser returns >1 statement).
- Row cap: enforce `row_limit`; truncate + set `truncated=true`.
- Timeout: 5 s wall-clock; on exceed → `{error: "timeout"}`.

### 4.2 `search_documents`

```json
{
  "name": "search_documents",
  "description": "Semantic search over contract and policy documents. Filter by doc_type or contract_id when known. Returns up to k chunks with metadata for citations.",
  "input_schema": {
    "type": "object",
    "properties": {
      "query":       {"type": "string"},
      "k":           {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
      "doc_type":    {"type": "string", "enum": ["contract", "policy"]},
      "contract_id": {"type": "string", "pattern": "^CTR-\\d{4}$"}
    },
    "required": ["query"]
  }
}
```

Response:

```json
{
  "results": [
    {
      "text": "…snippet…",
      "score": 0.83,
      "doc_type": "contract",
      "contract_id": "CTR-0002",
      "contract_name": "Keystone Analytics — Annual Subscription",
      "policy_id": null,
      "section_title": "§3 Renewal",
      "source_path": "task-docs/contracts/CTR-0002_keystone_analytics_subscription.md",
      "chunk_index": 2
    }
  ]
}
```

Error shape: `{ "error": "embed_failed | store_failed", "message": "..." }`. Empty retrieval returns `{"results": []}` — never an error.

## 5. Agent loop

- System prompt = static role + tool-use rules + `docs/SCHEMA.md §2` view list + `REFERENCE_DATE`. Kept **byte-identical across turns** so OpenAI's server-side prefix cache engages automatically (fires on `gpt-4o-mini` for prompts ≥1024 tokens — our schema block clears that comfortably).
- `client.chat.completions.create(model=OPENAI_MODEL_ID, tools=[sql_query, search_documents], tool_choice="auto", max_tokens=1024, temperature=0)` per iteration. Client is `wrap_openai(OpenAI())` so LangSmith captures the run.
- Loop until `finish_reason = "stop"` OR iteration count = `MAX_TOOL_CALLS = 5`. On cap, agent forces a final answer from whatever it has, prefixed with "(partial — tool-call limit reached)".
- Tool dispatch: for each item in `message.tool_calls`, look up by `function.name`, JSON-parse `function.arguments`, execute, append the result as `{"role": "tool", "tool_call_id": id, "content": json.dumps(result)}`.
- Citation assembly: after each tool result, the runtime extracts either the SQL text + returned IDs (for `sql_query`) or the `source_path + section_title` list (for `search_documents`) and appends to a `citations[]` array. The runtime — not the model — is authoritative for citations, so the UI's Sources panel is never model-fabricated.
- `REFERENCE_DATE` is injected once as a user-visible system fact ("Today is 2026-04-21"), not read from `datetime.now()` (ADR-010).

## 6. Failure modes

Boundary-by-boundary. Fail loud at boundaries, quarantine bad rows with reasons, never silently drop (CLAUDE.md rule 2).

| Where | Detection | What we do | What the user sees |
|-------|-----------|-----------|--------------------|
| Ingestion: bad CSV row | pandera raises on schema violation. | Row appended to `dq_report.json` with reason + row payload; ingestion continues. | Ingestion summary prints rejected count per table. |
| Ingestion: PDF parse failure | `pypdf` raises / returns empty text. | Log the file + error to DQ report; skip; do not embed empties. | Summary lists skipped files with reason. |
| Ingestion: embed provider outage | OpenAI 5xx or timeout on embeddings endpoint. | Retry with backoff (3 tries). On persistent failure, switch to local `sentence-transformers/all-MiniLM-L6-v2` for the run and log the switch. | Console shows "embedder=fallback" banner; DQ report records provider used. |
| Query: LLM API 5xx | OpenAI SDK raises on `chat.completions.create`. | Retry once with backoff. On second failure, return `AnswerBundle` with `text="LLM temporarily unavailable"` and full trace of attempts (also captured in LangSmith). | Red banner in chat; retry button; trace shows both attempts. |
| Runtime: LangSmith unreachable | `wrap_openai` swallows tracing errors by design. | Log locally; agent continues. | No UI impact; local trace still shown. |
| Query: invalid SQL from agent | Parser rejects in validation step (see §4.1). | Tool returns `{error: "validation_failed"}`; agent sees it and retries with a corrected query. | Sources & Trace shows the rejected SQL + validator message; final answer usually still lands. |
| Query: SQL execution error | DuckDB raises at run time. | Return `{error: "execution_failed"}` with the DB message; agent may retry. | Same as above — visible in trace. |
| Query: empty retrieval result | Chroma returns 0 chunks. | Tool returns `{"results": []}` (not an error). | Agent typically re-queries or falls back to SQL; trace shows the empty result. |
| Query: tool timeout | 5 s wall-clock exceeded. | Return `{error: "timeout"}`; agent may retry with a tighter query. | Trace shows the timeout and any retry. |
| Runtime: `MAX_TOOL_CALLS` hit | Loop counter. | Agent produces best-effort final answer prefixed "(partial…)". | Warning banner on the answer. |

## 7. Config & secrets

`src/config.py` reads env vars (via `python-dotenv`, `.env` at repo root, gitignored per CLAUDE.md § Guardrails).

| Variable | Default | Purpose |
|----------|---------|---------|
| `REFERENCE_DATE` | `2026-04-21` | Injected everywhere date math happens (ADR-010). |
| `DUCKDB_PATH` | `data/processed/spendiq.duckdb` | DB file. |
| `CHROMA_PATH` | `data/processed/chroma` | Vector store dir. |
| `OPENAI_API_KEY` | **required** | OpenAI reasoning + embeddings (single provider — see ADR-012). |
| `OPENAI_MODEL_ID` | `gpt-4o-mini` | Reasoning model. Cheap normal tier, supports function calling; picked so demo + test runs stay on one small bill. |
| `EMBED_MODEL_ID` | `text-embedding-3-small` | Embeddings model. |
| `LANGSMITH_API_KEY` | optional | LangSmith tracing key. If unset, `wrap_openai` is a no-op. |
| `LANGSMITH_TRACING` | `true` | Toggles LangSmith capture at runtime. |
| `LANGSMITH_PROJECT` | `spendiq` | LangSmith project name for this run. |
| `MAX_TOOL_CALLS` | `5` | Per-turn tool cap. |

`.env` is in `.gitignore` (verified). No key is ever hardcoded. `README.md` documents the required env vars for reproducibility.
