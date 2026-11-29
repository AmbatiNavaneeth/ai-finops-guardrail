"""
Shared pytest fixtures.

Key decision: tests use a separate SQLite file (test_finops.db) via an
env var set BEFORE the app's settings/engine are imported, so running
tests never touches whatever database you're using for manual testing.
We also set a dummy LLM_API_KEY and TARGET_BASE_URL so settings
validation doesn't depend on your real .env file, and so no test can
accidentally reach the real Groq API — every provider call in tests is
mocked (see test_chat_passthrough.py).
"""

import os

os.environ.setdefault("LLM_API_KEY", "test-dummy-key")
os.environ.setdefault("TARGET_BASE_URL", "https://example-provider.invalid/openai/v1")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_finops.db")

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client
