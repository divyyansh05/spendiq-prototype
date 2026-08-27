<!--
docs/DIAGRAMS.md — Mermaid-only diagrams for SpendIQ.
Audience: walkthrough. Three views: architecture, data-flow, request/response sequence.
Renders in any Mermaid-capable viewer (mermaid.live, GitHub, VS Code preview).
-->

# SpendIQ — Diagrams

## 1. System / architecture

```mermaid
flowchart LR
    subgraph Inputs["Inputs (repo files)"]
        CSVs["data/raw/*.csv<br/>(5 files)"]
        MDs["task-docs/contracts/*.md<br/>(12 real + 3 stubs)"]
        PDFs["task-docs/contracts/*.pdf<br/>(CTR-0001/0003/0013)"]
        Policies["task-docs/policies/*.md<br/>(3 files)"]
    end

    subgraph Ingest["Ingestion pipeline (src/ingestion)"]
        Pandera["pandera schema<br/>validation"]
        StubDetect["stub detector<br/>(&lt;500B + 'no contract terms')"]
        Parser["pypdf / md reader"]
        Chunker["section chunker<br/>(## header + size fallback)"]
        Embedder["embedder<br/>(OpenAI + local fallback)"]
        DQ["DQ reporter<br/>→ dq_report.json"]
    end

    subgraph Stores["Local stores (data/processed)"]
        Duck[("DuckDB<br/>spendiq.duckdb<br/>raw_* + v_*")]
        Chroma[("ChromaDB<br/>chroma/<br/>spendiq_docs")]
    end

    subgraph Agent["Agent runtime (src/ai)"]
        Loop["tool-use loop<br/>(max 5 calls)"]
        SQLTool["Tool: sql_query<br/>(READ_ONLY attach)"]
        DocTool["Tool: search_documents"]
        Trace["trace logger"]
    end

    subgraph External["External APIs"]
        OpenAI["OpenAI API<br/>(gpt-4o-mini + embeddings)"]
        LangSmith["LangSmith<br/>(trace capture)"]
    end

    UI["Streamlit UI<br/>(src/serving/app.py)"]

    CSVs --> Pandera --> Duck
    Pandera --> DQ
    MDs --> StubDetect
    PDFs --> Parser
    Policies --> Parser
    StubDetect -->|non-stub .md| Parser
    StubDetect -->|stub| DQ
    Parser --> Chunker --> Embedder --> Chroma
    Embedder <--> OpenAI

    UI --> Loop
    Loop <--> OpenAI
    Loop -.wrap_openai.-> LangSmith
    Loop --> SQLTool --> Duck
    Loop --> DocTool --> Chroma
    Loop --> Trace --> UI
```

## 2. Data flow

```mermaid
flowchart TD
    subgraph Structured["Structured path"]
        A1["CSV file"] --> A2["pandera validate<br/>(schema-invalid rows → DQ)"]
        A2 --> A3["INSERT raw_* table<br/>(DuckDB)"]
        A3 --> A4["CREATE OR REPLACE VIEW<br/>curated_* + v_* (docs/SCHEMA.md §2)"]
        A4 --> A5["sql_query tool<br/>(read-only, parser-validated)"]
        A5 --> A6["Agent"]
    end

    subgraph Unstructured["Unstructured path"]
        B1["Doc file (.md or .pdf)"] --> B2{Stub?<br/><500B +<br/>'no contract terms'}
        B2 -->|yes| B3["skip → DQ"]
        B2 -->|no| B4["parser<br/>(pypdf for PDF, read for MD)"]
        B4 --> B5["section chunker<br/>(## header, 1500c/100c overlap)"]
        B5 --> B6["embedder<br/>(OpenAI text-embedding-3-small<br/>fallback: MiniLM)"]
        B6 --> B7["Chroma add<br/>(metadata: doc_type, contract_id,<br/>section_title, source_path)"]
        B7 --> B8["search_documents tool"]
        B8 --> A6
    end

    A6 --> Answer["Cited answer<br/>(text + citations[] + trace[])"]
```

## 3. Request / response sequence

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant UI as Streamlit UI
    participant AG as Agent runtime
    participant AN as OpenAI API (gpt-4o-mini)
    participant LS as LangSmith
    participant SQ as sql_query
    participant SD as search_documents
    participant DB as DuckDB
    participant CH as Chroma

    U->>UI: types question
    UI->>AG: run_turn(question, ref_date=2026-04-21)
    AG->>AN: chat.completions.create(model=gpt-4o-mini, tools=[...], system+tools prefix-cached)
    AN-->>LS: run captured (wrap_openai)
    AN-->>AG: message.tool_calls: sql_query{sql: "SELECT ... FROM v_contract_expiry ..."}
    AG->>SQ: validate (parser) + execute
    SQ->>DB: SELECT (READ_ONLY)
    DB-->>SQ: rows
    SQ-->>AG: {columns, rows, elapsed_ms}
    AG->>AN: role=tool result
    AN-->>AG: message.tool_calls: search_documents{query: "renewal notice CTR-0002"}
    AG->>SD: embed(query) + Chroma.query(k=5)
    SD->>CH: nearest neighbors + metadata filter
    CH-->>SD: chunks + metadata
    SD-->>AG: {results:[{text, section_title, source_path, ...}]}
    AG->>AN: role=tool result
    AN-->>AG: finish_reason=stop: answer text
    AG->>UI: AnswerBundle{text, citations[], trace[]}
    UI-->>U: answer + expandable "Sources & Trace" panel
```
