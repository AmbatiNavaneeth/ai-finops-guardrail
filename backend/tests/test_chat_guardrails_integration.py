"""
Integration tests: hit POST /v1/chat/completions through the real FastAPI
app (provider still mocked, per project rules) and confirm the guardrails
from app/guardrails.py are actually wired in correctly.

Each test uses a UNIQUE session ID (via uuid4) so tests never see leftover
state from each other, even though the guardrail manager is a shared
module-level singleton across the whole test run.
"""

import uuid
from unittest.mock import AsyncMock, patch

import app.guardrails as guardrails_module
from app.provider import ProviderResult


def _fake_openai_response() -> dict:
    return {
        "id": "chatcmpl-fake456",
        "object": "chat.completion",
        "model": "openai/gpt-oss-20b",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "mocked reply"}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
    }


def test_identical_request_blocked_with_429_on_third_attempt(client):
    session_id = f"itest-repeat-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())
    payload = {"model": "openai/gpt-oss-20b", "messages": [{"role": "user", "content": "Same question every time"}]}

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        r1 = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)
        r2 = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)
        r3 = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429
    assert r3.json()["error"]["type"] == "repeated_request_blocked"


def test_varied_requests_in_same_session_are_never_blocked(client):
    session_id = f"itest-vary-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        for i in range(4):
            payload = {"model": "openai/gpt-oss-20b", "messages": [{"role": "user", "content": f"question {i}"}]}
            response = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)
            assert response.status_code == 200, f"Request {i} should not have been blocked"


def test_over_budget_session_gets_429_token_budget_exceeded(client, monkeypatch):
    monkeypatch.setattr(guardrails_module.settings, "session_token_budget", 5)
    session_id = f"itest-budget-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())
    payload = {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "This message clearly has well more than five tokens in it."}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        response = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)

    assert response.status_code == 429
    assert response.json()["error"]["type"] == "token_budget_exceeded"


def test_different_sessions_have_independent_budgets_and_history(client):
    """
    Confirms sessions don't leak into each other: the same identical
    request sent from two DIFFERENT session IDs should never trigger the
    repeated-request block, since each session tracks its own history.
    """
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())
    payload = {"model": "openai/gpt-oss-20b", "messages": [{"role": "user", "content": "isolated question"}]}

    session_a = f"itest-iso-a-{uuid.uuid4()}"
    session_b = f"itest-iso-b-{uuid.uuid4()}"

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        for session_id in (session_a, session_b, session_a, session_b):
            response = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)
            assert response.status_code == 200
