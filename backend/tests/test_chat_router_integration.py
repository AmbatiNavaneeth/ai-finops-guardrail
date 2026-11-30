"""
Integration tests for model routing wired into POST /v1/chat/completions.
The provider is mocked (per project rules), and we inspect exactly what
model it was actually called with -- proving routing changed the real
outgoing request, not just that some internal function returned the
right value in isolation.
"""

import uuid
from unittest.mock import AsyncMock, patch

from app import router as router_module
from app.provider import ProviderResult


def _fake_openai_response(model: str) -> dict:
    return {
        "id": "chatcmpl-router-test",
        "object": "chat.completion",
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
    }


def test_auto_with_simple_prompt_routes_to_the_simple_model(client):
    session_id = f"itest-router-simple-{uuid.uuid4()}"
    simple_model = router_module.settings.router_simple_model
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response(simple_model))
    payload = {"model": "auto", "messages": [{"role": "user", "content": "hi there"}]}

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)) as mock_forward:
        response = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)

    assert response.status_code == 200
    assert response.headers["X-Requested-Model"] == "auto"
    assert response.headers["X-Routed-Model"] == simple_model

    sent_payload = mock_forward.call_args[0][0]
    assert sent_payload["model"] == simple_model  # the PROVIDER actually received the resolved model

    body = response.json()
    assert body["routing"]["used_routing"] is True
    assert body["routing"]["routed_model"] == simple_model


def test_auto_with_code_heavy_prompt_routes_to_the_complex_model(client):
    session_id = f"itest-router-complex-{uuid.uuid4()}"
    complex_model = router_module.settings.router_complex_model
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response(complex_model))
    payload = {
        "model": "auto",
        "messages": [{"role": "user", "content": "```python\ndef broken():\n    pass\n```\nfix this"}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)) as mock_forward:
        response = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)

    assert response.headers["X-Routed-Model"] == complex_model
    sent_payload = mock_forward.call_args[0][0]
    assert sent_payload["model"] == complex_model


def test_explicit_model_is_sent_unchanged_to_the_provider(client):
    session_id = f"itest-router-explicit-{uuid.uuid4()}"
    fake_result = ProviderResult(status_code=200, body=_fake_openai_response("llama-3.3-70b-versatile"))
    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [{"role": "user", "content": "hi there"}],
    }

    with patch("app.api.chat.forward_chat_completion", new=AsyncMock(return_value=fake_result)) as mock_forward:
        response = client.post("/v1/chat/completions", headers={"X-Session-ID": session_id}, json=payload)

    assert response.headers["X-Requested-Model"] == "llama-3.3-70b-versatile"
    assert response.headers["X-Routed-Model"] == "llama-3.3-70b-versatile"

    sent_payload = mock_forward.call_args[0][0]
    assert sent_payload["model"] == "llama-3.3-70b-versatile"

    body = response.json()
    assert body["routing"]["used_routing"] is False
    