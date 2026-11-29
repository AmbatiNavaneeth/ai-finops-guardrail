"""
Provider adapter: forwards an OpenAI-compatible chat completion request
to whatever provider is configured via TARGET_BASE_URL / LLM_API_KEY.

Design notes (why it looks like this):
- One shared `httpx.AsyncClient` per process, created on app startup and
  closed on shutdown, so we reuse connections (pooling) instead of paying
  TCP/TLS handshake cost on every request.
- Timeouts are explicit and configurable — an unresponsive provider must
  not hang a request forever.
- We do NOT retry automatically. A naive retry-on-failure could silently
  multiply provider costs if the first attempt actually succeeded on the
  provider's side but we failed to read the response. Milestone 7 can add
  a carefully scoped, idempotency-aware retry policy if needed.
- We never log the API key, and we only log a truncated/structural view
  of the request body, not full prompt text, to avoid leaking sensitive
  user data into logs by default.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger("app.provider")

settings = get_settings()

# Module-level client, initialized in app startup (see main.py) and closed
# on shutdown. Kept as a simple mutable module attribute rather than a
# class singleton to keep this milestone straightforward; revisit if the
# app grows multiple providers.
_client: httpx.AsyncClient | None = None


def init_client() -> None:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=settings.target_base_url,
            timeout=httpx.Timeout(settings.provider_timeout_seconds),
        )


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def get_client() -> httpx.AsyncClient:
    if _client is None:
        # Defensive fallback (e.g. if called outside the normal app
        # lifecycle, such as in a script). Prefer init_client() at startup.
        init_client()
    assert _client is not None
    return _client


@dataclass
class ProviderResult:
    """
    Uniform result shape regardless of whether the provider call succeeded,
    returned a provider-side error, or failed at the network level.
    This lets the API layer decide the HTTP status/body in one place
    instead of duplicating error handling.
    """
    status_code: int
    body: dict[str, Any]
    is_network_error: bool = False


async def forward_chat_completion(payload: dict[str, Any]) -> ProviderResult:
    """
    Sends the (already-validated) chat completion payload to the provider's
    /chat/completions endpoint and returns a ProviderResult.

    Non-2xx provider responses are passed through with their original
    status code and body where possible, per the spec's requirement to
    preserve provider errors rather than masking them.
    """
    if not settings.llm_api_key:
        logger.error("LLM_API_KEY is not configured; refusing to call provider.")
        return ProviderResult(
            status_code=500,
            body={
                "error": {
                    "message": "Server is not configured with a provider API key.",
                    "type": "configuration_error",
                }
            },
        )

    client = get_client()
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }

    # Log only structural info — model and message count — never the
    # Authorization header or full message content.
    logger.info(
        "Forwarding chat completion: model=%s message_count=%d",
        payload.get("model"),
        len(payload.get("messages", [])),
    )

    try:
        response = await client.post("/chat/completions", json=payload, headers=headers)
    except httpx.TimeoutException:
        logger.error("Provider request timed out after %.1fs", settings.provider_timeout_seconds)
        return ProviderResult(
            status_code=504,
            body={
                "error": {
                    "message": "The upstream provider timed out.",
                    "type": "provider_timeout",
                }
            },
            is_network_error=True,
        )
    except httpx.RequestError as exc:
        logger.error("Provider request failed: %s", exc)
        return ProviderResult(
            status_code=502,
            body={
                "error": {
                    "message": "Could not reach the upstream provider.",
                    "type": "provider_connection_error",
                }
            },
            is_network_error=True,
        )

    try:
        body = response.json()
    except ValueError:
        logger.error("Provider returned a non-JSON response (status %d)", response.status_code)
        return ProviderResult(
            status_code=502,
            body={
                "error": {
                    "message": "The upstream provider returned a malformed response.",
                    "type": "provider_malformed_response",
                }
            },
        )

    return ProviderResult(status_code=response.status_code, body=body)
