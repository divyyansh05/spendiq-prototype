# search_documents tool: semantic search over ChromaDB spendiq_docs collection.
# Returns chunks with full citation metadata (source_path, section_title, contract_id, etc.).

from __future__ import annotations

import time
from typing import Any

import chromadb
from openai import OpenAI

from src.config import CHROMA_PATH, OPENAI_API_KEY, EMBED_MODEL_ID

# OpenAI function schema for the agent's tools= list
SCHEMA = {
    "type": "function",
    "function": {
        "name": "search_documents",
        "description": (
            "Semantic search over contract and policy documents. "
            "Filter by doc_type or contract_id when known. "
            "Returns up to k chunks with metadata for citations."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                "doc_type": {"type": "string", "enum": ["contract", "policy"]},
                "contract_id": {
                    "type": "string",
                    "pattern": r"^CTR-\d{4}$",
                },
            },
            "required": ["query"],
        },
    },
}

_openai_client: OpenAI | None = None
_chroma_collection: Any = None


def _get_client() -> OpenAI:
    global _openai_client
    if _openai_client is None:
        _openai_client = OpenAI(api_key=OPENAI_API_KEY)
    return _openai_client


def _get_collection():
    global _chroma_collection
    if _chroma_collection is None:
        client = chromadb.PersistentClient(path=CHROMA_PATH)
        _chroma_collection = client.get_or_create_collection(
            name="spendiq_docs",
            metadata={"hnsw:space": "cosine"},
        )
    return _chroma_collection


def _embed_query(query: str) -> list[float]:
    """Embed the query string; retry 3x on failure, then fall back to local model."""
    client = _get_client()
    for attempt in range(3):
        try:
            response = client.embeddings.create(model=EMBED_MODEL_ID, input=[query])
            return response.data[0].embedding
        except Exception:
            if attempt == 2:
                break
            time.sleep(2 ** attempt)

    # Local fallback
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    return model.encode([query])[0].tolist()


def execute(
    query: str,
    k: int = 5,
    doc_type: str | None = None,
    contract_id: str | None = None,
) -> dict[str, Any]:
    """Semantic search; returns {"results": [...]} or {"error": ...}."""
    try:
        embedding = _embed_query(query)
    except Exception as exc:
        return {"error": "embed_failed", "message": str(exc)}

    try:
        collection = _get_collection()

        where: dict | None = None
        if doc_type and contract_id:
            where = {"$and": [{"doc_type": {"$eq": doc_type}}, {"contract_id": {"$eq": contract_id}}]}
        elif doc_type:
            where = {"doc_type": {"$eq": doc_type}}
        elif contract_id:
            where = {"contract_id": {"$eq": contract_id}}

        query_kwargs: dict[str, Any] = {
            "query_embeddings": [embedding],
            "n_results": min(k, collection.count() or 1),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            query_kwargs["where"] = where

        raw = collection.query(**query_kwargs)
    except Exception as exc:
        return {"error": "store_failed", "message": str(exc)}

    if not raw["ids"] or not raw["ids"][0]:
        return {"results": []}

    results = []
    for doc, meta, dist in zip(raw["documents"][0], raw["metadatas"][0], raw["distances"][0]):
        score = round(1.0 - float(dist), 4)  # cosine distance → similarity
        results.append(
            {
                "text": doc,
                "score": score,
                "doc_type": meta.get("doc_type", ""),
                "contract_id": meta.get("contract_id") or None,
                "contract_name": meta.get("contract_name") or None,
                "policy_id": meta.get("policy_id") or None,
                "section_title": meta.get("section_title", ""),
                "source_path": meta.get("source_path", ""),
                "chunk_index": meta.get("chunk_index", 0),
            }
        )

    return {"results": results}
