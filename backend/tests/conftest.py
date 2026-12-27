"""
Shared pytest fixtures.
"""

import os

os.environ.setdefault("LLM_API_KEY", "test-dummy-key")
os.environ.setdefault("TARGET_BASE_URL", "https://example-provider.invalid/openai/v1")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_finops.db")

import pytest
from fastapi.testclient import TestClient

from app.cache import SemanticCache
from app.main import app


@pytest.fixture()
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def _shared_test_embedder():
    from fastembed import TextEmbedding

    return TextEmbedding(model_name="sentence-transformers/all-MiniLM-L6-v2")


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch, _shared_test_embedder):
    """Every test gets its own fresh, EMPTY semantic cache (see milestone 3's bug-fix notes)."""
    fresh_cache = SemanticCache(
        storage_path=str(tmp_path / "qdrant_isolated"),
        collection_name="isolated_test_collection",
        embedding_model_name="sentence-transformers/all-MiniLM-L6-v2",
        embedder=_shared_test_embedder,
    )
    monkeypatch.setattr("app.api.chat.get_cache", lambda: fresh_cache)
    yield fresh_cache


@pytest.fixture(autouse=True)
def disable_rate_limiting_by_default(monkeypatch):
    """
    By default, every test disables the milestone 7 rate limiter.

    WHY: Starlette's TestClient makes every request look like it comes
    from the same fake client ("testclient"), so the rate limiter's
    per-IP bucket is SHARED across every single test in the whole suite.
    With the default 60-requests-per-60-seconds limit, a full test run
    making more than 60 chat requests total (easily possible across all
    our test files) would start failing LATER tests with a false 429 --
    not because anything is broken, but because the limiter can't tell
    "60 tests each making 1 request" apart from "1 client making 60
    requests". test_rate_limit.py explicitly re-enables this (with a
    tiny limit) for its own tests only.
    """
    monkeypatch.setattr("app.rate_limit.settings.rate_limit_enabled", False)