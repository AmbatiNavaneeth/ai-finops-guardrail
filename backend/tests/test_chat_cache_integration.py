"""
Integration tests for the semantic cache wired into POST /v1/chat/completions.

The PROVIDER is mocked (per project rules -- never real network calls in
automated tests), but the CACHE itself is real: a real (temporary,
per-test-file) Qdrant storage folder and the real FastEmbed model. This
is the only way to actually prove the cache hit/miss logic works, rather
than just asserting that some mocked function was called.
"""

import uuid
from unittest.mock import AsyncMock, patch

import pytest

from app import cache as cache_module
from app.cache import SemanticCache
from app.guardrails import get_guardrail_manager
from app.provider import ProviderResult


@pytest.fixture(scope="module")
def shared_test_cache(tmp_path_factory):
    storage_path = str(tmp_path_factory.mktemp("qdrant_chat_integration_storage"))
    return SemanticCache(
        storage_path=storage_path,
        collection_name="test_chat_cache",
        embedding_model_name=cache_module.settings.embedding_model_name,
    )


@pytest.fixture()
def patched_cache(shared_test_cache, monkeypatch):
    """Points app.api.chat's cache lookups at our real, temporary test cache instead of the app-wide one."""
    monkeypatch.setattr("app.api.chat.get_cache", lambda: shared_test_cache)
    return shared_test_cache


def _fake_openai_response(content: str) -> dict:
    return {
        "id": "chatcmpl-cache-test",
        "object": "chat.completion",
        "model": "openai/gpt-oss-20b",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def test_first_request_is_a_cache_miss_and_gets_stored(client, patched_cache):
    session_id = f"itest-cache-miss-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response("Paris is the capital of France."))
    payload = {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "What is the capital of France?"}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)) as mock_forward:
        response = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)

    assert response.status_code == 200
    assert response.headers["X-Cache-Status"] == "MISS"
    mock_forward.assert_called_once()


def test_similar_follow_up_is_a_cache_hit_and_skips_the_provider(client, patched_cache):
    session_id_first = f"itest-cache-hit-a-{uuid.uuid4()}"
    session_id_second = f"itest-cache-hit-b-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response("Tokyo is the capital of Japan."))

    original_payload = {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "What is the capital city of Japan?"}],
    }
    similar_payload = {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "What's the capital of Japan?"}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)) as mock_forward:
        first = client.post(
            "/v1/chat/completions", headers={"X-Session-ID": session_id_first}, json=original_payload
        )
        # A DIFFERENT session asks a near-identical question -- the cache is
        # shared across sessions (it's about the request content, not who asked).
        second = client.post(
            "/v1/chat/completions", headers={"X-Session-ID": session_id_second}, json=similar_payload
        )

    assert first.headers["X-Cache-Status"] == "MISS"
    assert second.headers["X-Cache-Status"] == "HIT"
    assert second.json()["choices"][0]["message"]["content"] == "Tokyo is the capital of Japan."
    assert second.json()["cache"]["hit"] is True
    mock_forward.assert_called_once()  # the provider was only ever called for the FIRST request


def test_tool_calling_requests_are_never_cached(client, patched_cache):
    session_id = f"itest-cache-tools-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response("some tool-driven reply"))
    payload = {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "What's the weather like?"}],
        "tools": [{"type": "function", "function": {"name": "get_weather", "parameters": {}}}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)) as mock_forward:
        first = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)
        second = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)

    assert first.headers["X-Cache-Status"] == "MISS"
    assert second.headers["X-Cache-Status"] == "MISS"  # never a hit, even on an identical repeat
    assert mock_forward.call_count == 2  # the provider was called BOTH times


def test_cache_hit_consumes_zero_token_budget(client, patched_cache):
    session_id = f"itest-cache-budget-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response("Some real answer here."))
    payload = {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "A unique question for the token budget test."}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)):
        client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)  # MISS: real spend
        hit_response = client.post(
            "/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload
        )  # exact repeat: cache HIT

    assert hit_response.headers["X-Cache-Status"] == "HIT"

    manager = get_guardrail_manager()
    snapshot = manager.get_session_snapshot(session_id)
    # Only the FIRST (miss) request should have consumed any tokens; the
    # second (hit) request must have added nothing further.
    assert snapshot["consumed_tokens"] == 15  # exactly the mocked provider's total_tokens from the miss