"""
Shared pytest fixtures.

Key decision: tests use a separate SQLite file (test_finops.db) via an
env var set BEFORE the app's settings/engine are imported, so running
tests never touches whatever database you're using for manual testing.
We also set a dummy LLM_API_KEY and TARGET_BASE_URL so settings
validation doesn't depend on your real .env file, and so no test can
accidentally reach the real Groq API -- every provider call in tests is
mocked (see test_chat_passthrough.py).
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
    """
    Loads the FastEmbed model ONCE for the whole test session, so every
    isolated per-test cache below can reuse it instead of re-loading it
    (slow) for every single test function.
    """
    from fastembed import TextEmbedding

    return TextEmbedding(model_name="sentence-transformers/all-MiniLM-L6-v2")


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch, _shared_test_embedder):
    """
    IMPORTANT: by default, EVERY test gets its own fresh, EMPTY semantic
    cache pointed at a unique temporary folder -- never the real
    production ./qdrant_storage folder.

    Without this, tests would all share one real, persistent, on-disk
    cache. An earlier test asking "Hello" would get cached, and a LATER,
    unrelated test that happens to also send "Hello" (expecting to
    exercise a mocked provider error, say) would silently get the
    earlier test's cached answer instead -- making test results depend
    on execution order and what other tests happened to ask. This
    fixture prevents that by giving every test a clean slate.

    Tests that specifically want to exercise cache hit/miss behavior
    across MULTIPLE calls within one test (see
    test_chat_cache_integration.py) define their own `patched_cache`
    fixture, which overrides this default for those specific tests.
    """
    fresh_cache = SemanticCache(
        storage_path=str(tmp_path / "qdrant_isolated"),
        collection_name="isolated_test_collection",
        embedding_model_name="sentence-transformers/all-MiniLM-L6-v2",
        embedder=_shared_test_embedder,
    )
    monkeypatch.setattr("app.api.chat.get_cache", lambda: fresh_cache)
    yield fresh_cache