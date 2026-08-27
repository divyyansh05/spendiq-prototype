# Ingests contract and policy documents into ChromaDB spendiq_docs collection.
# Detects MD stubs (ADR-003), falls back to sibling PDF via pypdf.
# Embeds with OpenAI text-embedding-3-small; retries 3x then falls back to local ST model.

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import duckdb
import chromadb
from openai import OpenAI

from src.config import DUCKDB_PATH, CHROMA_PATH, OPENAI_API_KEY, EMBED_MODEL_ID

# Stub heuristic thresholds (ADR-003)
_STUB_MAX_BYTES = 500
_STUB_MARKER = "no contract terms"

# Chunking constants (ADR-004)
_CHUNK_MAX_CHARS = 1500
_CHUNK_OVERLAP = 100


# ── Stub detection ─────────────────────────────────────────────────────────────

def _is_stub(path: Path) -> bool:
    if path.stat().st_size >= _STUB_MAX_BYTES:
        return False
    return _STUB_MARKER in path.read_text(encoding="utf-8").lower()


# ── Text extraction ────────────────────────────────────────────────────────────

def _read_md(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _read_pdf(path: Path) -> str:
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(pages)


# ── Chunking ──────────────────────────────────────────────────────────────────

def _split_sentences(text: str) -> list[str]:
    """Rough sentence split on punctuation + newlines."""
    parts = re.split(r'(?<=[.!?])\s+|\n\n+', text)
    return [p.strip() for p in parts if p.strip()]


def _chunk_text(text: str) -> list[tuple[str, int, int]]:
    """Split text at ## headers; oversized sections split further at sentence boundaries.

    Returns list of (chunk_text, char_start, char_end).
    """
    # Split on ## headers (keep the header line with the chunk)
    header_re = re.compile(r'(?m)^(?=## )')
    raw_sections = header_re.split(text)

    chunks: list[tuple[str, int, int]] = []
    cursor = 0

    for section in raw_sections:
        if not section.strip():
            cursor += len(section)
            continue

        if len(section) <= _CHUNK_MAX_CHARS:
            start = text.find(section, cursor)
            end = start + len(section)
            chunks.append((section.strip(), start, end))
            cursor = end
        else:
            # Split oversized section at sentence boundaries with overlap
            sentences = _split_sentences(section)
            buf = ""
            buf_start = text.find(section, cursor)
            local_cursor = buf_start

            for sent in sentences:
                if buf and len(buf) + len(sent) + 1 > _CHUNK_MAX_CHARS:
                    end = local_cursor
                    chunks.append((buf.strip(), buf_start, end))
                    # Overlap: keep last _CHUNK_OVERLAP chars of buf
                    overlap = buf[-_CHUNK_OVERLAP:] if len(buf) > _CHUNK_OVERLAP else buf
                    buf = overlap + " " + sent
                    buf_start = max(buf_start, end - _CHUNK_OVERLAP)
                else:
                    buf = (buf + " " + sent).strip() if buf else sent

            if buf.strip():
                end = local_cursor + len(section)
                chunks.append((buf.strip(), buf_start, end))
            cursor = text.find(section, cursor) + len(section)

    return chunks


# ── Embedding ─────────────────────────────────────────────────────────────────

def _embed_openai(texts: list[str], client: OpenAI, model: str) -> list[list[float]]:
    """Embed a list of texts via OpenAI with 3 retries + exponential backoff."""
    for attempt in range(3):
        try:
            response = client.embeddings.create(model=model, input=texts)
            return [item.embedding for item in response.data]
        except Exception as exc:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("unreachable")


def _embed_local(texts: list[str]) -> list[list[float]]:
    """Fallback embedder using sentence-transformers (no API key needed)."""
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    return model.encode(texts, convert_to_numpy=True).tolist()


# ── Metadata helpers ──────────────────────────────────────────────────────────

def _extract_contract_id(path: Path) -> str | None:
    m = re.search(r'(CTR-\d{4})', path.stem)
    return m.group(1) if m else None


def _extract_policy_id(text: str) -> str | None:
    m = re.search(r'\*\*Policy ID:\*\*\s*(POL-[A-Z]+-\d{4}-\d{2})', text)
    return m.group(1) if m else None


def _extract_section_title(chunk_text: str) -> str:
    """Pull first ## header line as section title, else first 60 chars."""
    m = re.match(r'^##\s+(.+)', chunk_text.strip())
    if m:
        return m.group(1).strip()
    return chunk_text.strip()[:60]


def _get_vendor_id(contract_id: str, con: duckdb.DuckDBPyConnection) -> str | None:
    row = con.execute(
        "SELECT vendor_id FROM raw_contracts WHERE contract_id = ?", [contract_id]
    ).fetchone()
    return row[0] if row else None


def _get_contract_name(contract_id: str, con: duckdb.DuckDBPyConnection) -> str | None:
    row = con.execute(
        "SELECT contract_name FROM raw_contracts WHERE contract_id = ?", [contract_id]
    ).fetchone()
    return row[0] if row else None


# ── Main ingestion function ────────────────────────────────────────────────────

def load_all_docs(
    task_docs_dir: str | Path,
) -> dict[str, Any]:
    """Parse, chunk, embed, and upsert all contracts + policies into ChromaDB.

    Returns stats: {"processed": int, "skipped": int, "total_chunks": int,
                    "stub_skips": list, "embedder_used": str}.
    """
    task_docs_dir = Path(task_docs_dir)
    contracts_dir = task_docs_dir / "contracts"
    policies_dir = task_docs_dir / "policies"

    # Read-only DuckDB for vendor/contract lookups
    db_con = duckdb.connect(DUCKDB_PATH, read_only=True)

    # ChromaDB collection
    chroma = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = chroma.get_or_create_collection(
        name="spendiq_docs",
        metadata={"hnsw:space": "cosine"},
    )

    # OpenAI embedding client
    openai_client = OpenAI(api_key=OPENAI_API_KEY)

    stub_skips: list[dict] = []
    processed = 0
    skipped = 0
    total_chunks = 0
    embedder_used = "openai"
    embedder_fallback_triggered = False

    def _embed(texts: list[str]) -> tuple[list[list[float]], bool]:
        """Returns (embeddings, used_fallback)."""
        nonlocal embedder_fallback_triggered
        try:
            return _embed_openai(texts, openai_client, EMBED_MODEL_ID), False
        except Exception:
            embedder_fallback_triggered = True
            return _embed_local(texts), True

    def _upsert_chunks(
        chunks: list[tuple[str, int, int]],
        metadata_base: dict,
        source_path: str,
    ) -> int:
        """Embed and upsert chunks. Returns count of chunks added."""
        if not chunks:
            return 0
        texts = [c[0] for c in chunks]
        embeddings, _ = _embed(texts)

        ids, docs, metas, embeds = [], [], [], []
        for i, (text, char_start, char_end) in enumerate(chunks):
            doc_id = f"{Path(source_path).stem}_{i}"
            meta = {
                **metadata_base,
                "section_title": _extract_section_title(text),
                "source_path": source_path,
                "chunk_index": i,
                "chunk_char_start": char_start,
                "chunk_char_end": char_end,
            }
            # ChromaDB metadata values must be str/int/float/bool — normalise None
            meta = {k: (v if v is not None else "") for k, v in meta.items()}
            ids.append(doc_id)
            docs.append(text)
            metas.append(meta)
            embeds.append(embeddings[i])

        collection.upsert(ids=ids, documents=docs, metadatas=metas, embeddings=embeds)
        return len(ids)

    # ── Process contracts ──────────────────────────────────────────────────────
    for md_path in sorted(contracts_dir.glob("*.md")):
        contract_id = _extract_contract_id(md_path)

        if _is_stub(md_path):
            # Look for sibling PDF
            pdf_path = md_path.with_suffix(".pdf")
            stub_skips.append({"path": str(md_path), "reason": "stub"})
            if not pdf_path.exists():
                skipped += 1
                continue
            try:
                text = _read_pdf(pdf_path)
                source_path = str(pdf_path.relative_to(task_docs_dir.parent))
            except Exception as exc:
                stub_skips[-1]["pdf_error"] = str(exc)
                skipped += 1
                continue
        else:
            try:
                text = _read_md(md_path)
                source_path = str(md_path.relative_to(task_docs_dir.parent))
            except Exception as exc:
                skipped += 1
                continue

        if not text.strip():
            skipped += 1
            continue

        vendor_id = _get_vendor_id(contract_id, db_con) if contract_id else None
        contract_name = _get_contract_name(contract_id, db_con) if contract_id else None

        meta_base = {
            "doc_type": "contract",
            "contract_id": contract_id or "",
            "vendor_id": vendor_id or "",
            "contract_name": contract_name or "",
            "policy_id": "",
        }

        chunks = _chunk_text(text)
        n = _upsert_chunks(chunks, meta_base, source_path)
        total_chunks += n
        processed += 1

    # ── Process policies ───────────────────────────────────────────────────────
    for md_path in sorted(policies_dir.glob("*.md")):
        try:
            text = _read_md(md_path)
        except Exception:
            skipped += 1
            continue

        policy_id = _extract_policy_id(text) or md_path.stem
        source_path = str(md_path.relative_to(task_docs_dir.parent))

        meta_base = {
            "doc_type": "policy",
            "contract_id": "",
            "vendor_id": "",
            "contract_name": "",
            "policy_id": policy_id,
        }

        chunks = _chunk_text(text)
        n = _upsert_chunks(chunks, meta_base, source_path)
        total_chunks += n
        processed += 1

    db_con.close()

    if embedder_fallback_triggered:
        embedder_used = "sentence-transformers"

    return {
        "processed": processed,
        "skipped": skipped,
        "total_chunks": total_chunks,
        "stub_skips": stub_skips,
        "embedder_used": embedder_used,
    }
