"""
Integration tests for /api/metrics and /api/logs.

IMPORTANT: these tests override the app's database dependency with a
fresh, temporary SQLite file PER TEST, exactly like app/cache.py's
isolation fixture in conftest.py. Without this, every test in the whole
suite writes into the same shared test_finops.db file, and these tests'
counting assertions ("total_requests == 1") would be corrupted by
whatever other tests happened to run first -- the same class of bug we
found and fixed for the semantic cache in milestone 3.
"""

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.provider import ProviderResult


@pytest.fixture()
def isolated_metrics_db(tmp_path):
    db_path = tmp_path / "metrics_test.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    TestSessionLocal = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def _fake_openai_response() -> dict:
    return {
        "id": "chatcmpl-metrics-test",
        "object": "chat.completion",
        "model": "openai/gpt-oss-20b",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
    }


def test_metrics_reflects_one_successful_request(client, isolated_metrics_db):
    session_id = f"itest-metrics-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())
    payload = {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "a unique question for metrics test one"}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        response = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)
    assert response.status_code == 200

    metrics = client.get("/api/metrics").json()
    assert metrics["total_requests"] == 1
    assert metrics["tokens"]["total"] == 30
    assert metrics["cost"]["estimated_provider_cost"] > 0
    assert metrics["guardrails"]["blocked_repeated_requests"] == 0


def test_metrics_counts_a_blocked_repeated_request(client, isolated_metrics_db):
    session_id = f"itest-metrics-blocked-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())
    payload = {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "repeat this exact message for metrics test"}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        for _ in range(3):  # 2 succeed, 3rd is blocked (default threshold)
            client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)

    metrics = client.get("/api/metrics").json()
    assert metrics["total_requests"] == 3
    assert metrics["guardrails"]["blocked_repeated_requests"] == 1


def test_logs_endpoint_paginates_results(client, isolated_metrics_db):
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())
    session_id = f"itest-logs-page-{uuid.uuid4()}"

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        for i in range(2):
            client.post(
                "/v1/chat/completions",
                headers={"X-Session-ID": session_id},
                json={"model": "openai/gpt-oss-20b", "messages": [{"role": "user", "content": f"log entry {i}"}]},
            )

    logs = client.get("/api/logs?limit=1").json()
    assert logs["total"] == 2
    assert len(logs["items"]) == 1


def test_logs_endpoint_filters_by_session_id(client, isolated_metrics_db):
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())
    session_a = f"itest-logs-filter-a-{uuid.uuid4()}"
    session_b = f"itest-logs-filter-b-{uuid.uuid4()}"

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        client.post(
            "/v1/chat/completions",
            headers={"X-Session-ID": session_a},
            json={"model": "openai/gpt-oss-20b", "messages": [{"role": "user", "content": "from session a"}]},
        )
        client.post(
            "/v1/chat/completions",
            headers={"X-Session-ID": session_b},
            json={"model": "openai/gpt-oss-20b", "messages": [{"role": "user", "content": "from session b"}]},
        )

    logs = client.get(f"/api/logs?session_id={session_a}").json()
    assert logs["total"] == 1
    assert logs["items"][0]["session_id"] == session_a