"""
POST /v1/chat/completions
GET  /v1/models

Milestone 1 scope: a pure pass-through proxy. No guardrails, no cache,
no routing yet — those are added in milestones 2-4 as separate modules
that this same handler will call into. Keeping this handler thin now
means later milestones mostly ADD calls here rather than rewriting it.

Streaming is explicitly rejected (not silently ignored) because silently
returning a non-streaming response to a client expecting a stream would
break their application in a confusing way.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from app.guardrails import GuardrailBlocked, get_guardrail_manager
from app.provider import forward_chat_completion
from app.schemas.chat import ChatCompletionRequest, build_error_response
from app.token_utils import estimate_tokens_for_messages

logger = logging.getLogger("app.api.chat")

router = APIRouter(tags=["chat"])

# Static for milestone 1. Will likely become provider-driven or
# configuration-driven once the router/provider abstraction (milestone 4)
# needs to advertise which models it actually routes between.
SUPPORTED_MODELS = [
    "openai/gpt-oss-20b",
    "llama-3.3-70b-versatile",
]


@router.get("/v1/models")
def list_models() -> dict:
    return {
        "object": "list",
        "data": [
            {"id": model_id, "object": "model", "owned_by": "ai-finops-guardrail"}
            for model_id in SUPPORTED_MODELS
        ],
    }


@router.post("/v1/chat/completions")
async def chat_completions(
    request: Request,
    body: ChatCompletionRequest,
    x_session_id: str | None = Header(default=None, alias="X-Session-ID"),
) -> JSONResponse:
    request_id = str(uuid.uuid4())

    # A missing X-Session-ID falls back to a shared "unassigned" bucket.
    # IMPORTANT: this gives NO real isolation -- every client that omits
    # the header shares one guardrail budget and fingerprint history. This
    # is intentional (it never silently fails the request) but worth
    # knowing: always send a real X-Session-ID in practice.
    session_id = x_session_id or "unassigned"

    response_headers = {
        "X-Request-ID": request_id,
        "X-Session-ID": session_id,
    }

    if body.stream:
        return JSONResponse(
            status_code=400,
            content=build_error_response(
                message=(
                    "Streaming responses are not yet supported by this proxy. "
                    "Set stream=False (or omit it) and try again."
                ),
                error_type="streaming_not_supported",
                code="stream_not_implemented",
            ),
            headers=response_headers,
        )

    payload = body.model_dump(exclude_none=True)
    manager = get_guardrail_manager()
    fingerprint = manager.compute_fingerprint(payload)

    # --- Guardrail check 1: repeated-request loop detection ---
    try:
        await manager.check_repeated_request(session_id, fingerprint)
    except GuardrailBlocked as blocked:
        logger.warning(
            "Blocked repeated request: session=%s request_id=%s reason=%s",
            session_id, request_id, blocked.error_type,
        )
        return JSONResponse(
            status_code=429,
            content=build_error_response(
                message=blocked.reason, error_type=blocked.error_type, code="guardrail_blocked"
            ),
            headers=response_headers,
        )

    # --- Guardrail check 2: token budget (reserve BEFORE calling the provider) ---
    estimated_tokens = estimate_tokens_for_messages(
        [m if isinstance(m, dict) else m.model_dump() for m in payload.get("messages", [])]
    )
    try:
        await manager.reserve_tokens(session_id, estimated_tokens)
    except GuardrailBlocked as blocked:
        logger.warning(
            "Blocked over-budget request: session=%s request_id=%s reason=%s",
            session_id, request_id, blocked.error_type,
        )
        return JSONResponse(
            status_code=429,
            content=build_error_response(
                message=blocked.reason, error_type=blocked.error_type, code="guardrail_blocked"
            ),
            headers=response_headers,
        )

    # Forward exactly what the client sent (as a dict), so unknown/extra
    # fields the client included are preserved rather than dropped.
    result = await forward_chat_completion(payload)

    # --- Reconcile: prefer the provider's actual usage over our estimate ---
    actual_tokens = None
    if isinstance(result.body, dict):
        usage = result.body.get("usage")
        if isinstance(usage, dict):
            actual_tokens = usage.get("total_tokens")
    await manager.reconcile_tokens(session_id, estimated_tokens, actual_tokens)

    return JSONResponse(
        status_code=result.status_code,
        content=result.body,
        headers=response_headers,
    )
