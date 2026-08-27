# conftest.py — Auto-skip @pytest.mark.integration tests when OPENAI_API_KEY is absent.
# This lets `pytest -q` (unit tests only) run cleanly in CI without an API key.

import os
import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "integration: marks tests that call the OpenAI API (skipped when OPENAI_API_KEY is unset)",
    )


def pytest_collection_modifyitems(config, items):
    if not os.getenv("OPENAI_API_KEY"):
        skip = pytest.mark.skip(reason="OPENAI_API_KEY not set — skipping integration tests")
        for item in items:
            if "integration" in item.keywords:
                item.add_marker(skip)
