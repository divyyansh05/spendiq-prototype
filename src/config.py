# Central config for SpendIQ. Reads .env via python-dotenv; exposes typed constants.
# Raises at import time if OPENAI_API_KEY is missing so misconfigured runs fail early.

import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from repo root (parent of src/)
_repo_root = Path(__file__).parent.parent
load_dotenv(_repo_root / ".env", override=False)

# ── Date anchor (ADR-010: never use datetime.now()) ──────────────────────────
REFERENCE_DATE: str = os.getenv("REFERENCE_DATE", "2026-04-21")

# ── Storage paths ─────────────────────────────────────────────────────────────
DUCKDB_PATH: str = os.getenv("DUCKDB_PATH", str(_repo_root / "data" / "processed" / "spendiq.duckdb"))
CHROMA_PATH: str = os.getenv("CHROMA_PATH", str(_repo_root / "data" / "processed" / "chroma"))

# ── OpenAI (required) ─────────────────────────────────────────────────────────
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
if not OPENAI_API_KEY:
    raise EnvironmentError(
        "OPENAI_API_KEY is not set. Copy .env.example to .env and add your key."
    )

OPENAI_MODEL_ID: str = os.getenv("OPENAI_MODEL_ID", "gpt-4o-mini")
EMBED_MODEL_ID: str = os.getenv("EMBED_MODEL_ID", "text-embedding-3-small")

# ── LangSmith tracing (optional; wrap_openai is a no-op when unset) ───────────
# Supports both LANGSMITH_* (new) and LANGCHAIN_* (legacy) naming conventions.
LANGSMITH_API_KEY: str = (
    os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY", "")
)
LANGSMITH_TRACING: str = (
    os.getenv("LANGSMITH_TRACING") or os.getenv("LANGCHAIN_TRACING_V2", "")
)
LANGSMITH_PROJECT: str = (
    os.getenv("LANGSMITH_PROJECT") or os.getenv("LANGCHAIN_PROJECT", "spendiq")
)

# Ensure langsmith SDK can find the keys under both naming conventions.
# wrap_openai reads os.environ directly; set canonical names if not already present.
if LANGSMITH_API_KEY and "LANGCHAIN_API_KEY" not in os.environ:
    os.environ["LANGCHAIN_API_KEY"] = LANGSMITH_API_KEY
if LANGSMITH_TRACING and "LANGCHAIN_TRACING_V2" not in os.environ:
    os.environ["LANGCHAIN_TRACING_V2"] = LANGSMITH_TRACING

# ── Agent safety ──────────────────────────────────────────────────────────────
MAX_TOOL_CALLS: int = int(os.getenv("MAX_TOOL_CALLS", "5"))
