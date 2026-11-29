"""
Tests for POST /v1/chat/completions.

Every test here mocks `app.provider.forward_chat_completion` (or the
underlying httpx client) instead of calling a real LLM provider. This
satisfies the project rule: "Never make uncontrolled real API calls in
automated tests; mock the provider." It also means these tests run
instantly and deterministically, with no API key required.
"""

from unittest.mock import AsyncMock, patch

from app.provider import ProviderResult


def _fake_openai_response(model: str = "llama-3.1-8b-instant") -> dict:
    return {
        "id": "chatcmpl-fake123",
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Hello! This is a mocked reply."},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
    }


def test_chat_completion_success_is_passed_through(client):
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        response = client.post(
            "/v1/chat/completions",
            headers={"X-Session-ID": "session-abc"},
            json={
                "model": "llama-3.1-8b-instant",
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["choices"][0]["message"]["content"] == "Hello! This is a mocked reply."
    assert response.headers["X-Session-ID"] == "session-abc"
    assert "X-Request-ID" in response.headers


def test_chat_completion_defaults_session_id_when_header_missing(client):
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response())

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "llama-3.1-8b-instant",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )

    assert response.status_code == 200
    assert response.headers["X-Session-ID"] == "unassigned"


def test_streaming_requests_are_explicitly_rejected(client):
    response = client.post(
        "/v1/chat/completions",
        headers={"X-Session-ID": "session-abc"},
        json={
            "model": "llama-3.1-8b-instant",
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True,
        },
    )

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["type"] == "streaming_not_supported"


def test_provider_error_status_and_body_are_preserved(client):
    fake_result = ProviderResult(
        status_code=401,
        body={"error": {"message": "Invalid API key", "type": "invalid_request_error"}},
    )

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        response = client.post(
            "/v1/chat/completions",
            headers={"X-Session-ID": "session-abc"},
            json={
                "model": "llama-3.1-8b-instant",
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )

    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Invalid API key"


def test_malformed_request_returns_422_not_a_crash(client):
    # Missing required "messages" field entirely.
    response = client.post(
        "/v1/chat/completions",
        headers={"X-Session-ID": "session-abc"},
        json={"model": "llama-3.1-8b-instant"},
    )
    assert response.status_code == 422


def test_models_endpoint_lists_configured_models(client):
    response = client.get("/v1/models")
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "list"
    assert len(body["data"]) > 0
