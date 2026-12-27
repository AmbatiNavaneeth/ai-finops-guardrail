"""
Tests for app/rate_limit.py, applied to POST /v1/chat/completions.

IMPORTANT: rate limiting is DISABLED by default for every test (see
conftest.py's disable_rate_limiting_by_default fixture), since
TestClient makes every request look like it's from the same IP. These
tests explicitly re-enable it with a tiny, test-specific limit, and
reset the limiter's internal state first so leftover hits from other
tests (or earlier tests in this same file) can't cause a false block.
"""

import uuid
from unittest.mock import AsyncMock, patch

import app.rate_limit as rate_limit_module
from app.provider import ProviderResult


def _fake_openai_response() -> dict:
    return {
        "id": "chatcmpl-ratelimit-test",
        "object": "chat.completion",
        "model": "openai/gpt-oss-20b",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
    }


def _enable_rate_limiting_with_fresh_state(monkeypatch, requests_per_window: int, window_seconds: float = 60.0):
    monkeypatch.setattr(rate_limit_module.settings, "rate_limit_enabled", True)
    monkeypatch.setattr(rate_limit_module.settings, "rate_limit_requests_per_minute", requests_per_window)
    monkeypatch.setattr(rate_limit_module.settings, "rate_limit_window_seconds", window_seconds)
    # Fresh limiter instance so hits from other tests can't leak in here.
    monkeypatch.setattr(rate_limit_module, "_limiter", rate_limit_module._RateLimiter())


def test_requests_within_the_limit_all_succeed(client, monkeypatch):
    _enable_rate_limiting_with_fresh_state(monkeypatch, requests_per_window=5)
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        for i in range(3):
            payload = {
                "model": "openai/gpt-oss-20b",
                "messages": [{"role": "user", "content": f"unique rate limit question {i}"}],
            }
            response = client.post(
                "/v1/chat/completions", headers={"X-Session-ID": f"rl-{uuid.uuid4()}"}, json=payload
            )
            assert response.status_code == 200


def test_exceeding_the_limit_returns_429(client, monkeypatch):
    _enable_rate_limiting_with_fresh_state(monkeypatch, requests_per_window=2)
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        responses = []
        for i in range(3):  # limit is 2, so the 3rd should be blocked
            payload = {
                "model": "openai/gpt-oss-20b",
                "messages": [{"role": "user", "content": f"distinct rate limit message {i}"}],
            }
            responses.append(
                client.post(
                    "/v1/chat/completions", headers={"X-Session-ID": f"rl-{uuid.uuid4()}"}, json=payload
                )
            )

    assert [r.status_code for r in responses] == [200, 200, 429]
    assert responses[2].json()["error"]["type"] == "rate_limited"