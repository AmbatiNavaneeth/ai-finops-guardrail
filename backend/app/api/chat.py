"""
POST /v1/chat/completions
GET  /v1/models

Milestone 1: pure pass-through proxy.
Milestone 2: session guardrails (repeated-request blocking, token budget).
Milestone 3: semantic cache (checked before the token budget reservation).
Milestone 4: rule-based model routing -- resolved FIRST, before anything
else, so the cache, the token budget, and the provider call all operate
on the REAL resolved model, never the "auto" placeholder.

Streaming is explicitly rejected (not silently ignored) because silently
returning a non-streaming response to a client expecting a stream would
break their application in a confusing way.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from app.cache import get_cache
from app.guardrails import GuardrailBlocked, get_guardrail_manager
from app.provider import forward_chat_completion
from app.router import resolve_model
from app.schemas.chat import ChatCompletionRequest, build_error_response
from app.token_utils import estimate_tokens_for_messages

logger = logging.getLogger("app.api.chat")

router = APIRouter(tags=["chat"])

# Static for now. Includes "auto", the model routing's opt-in trigger
# value (see app/router.py), alongside the two real models it routes
# between.
SUPPORTED_MODELS = [
    "auto",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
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
    # the header shares one guardrail budget and fingerprint history.
    # Always send a real X-Session-ID in practice.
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

    # --- Model routing (milestone 4) ---
    # Resolved FIRST, before fingerprinting, caching, or budget checks, so
    # everything downstream operates on the REAL model, not "auto".
    routing_decision = resolve_model(payload)
    payload["model"] = routing_decision.routed_model
    logger.info(
        "Routing: request_id=%s requested_model=%s routed_model=%s used_routing=%s reason=%s",
        request_id, routing_decision.requested_model, routing_decision.routed_model,
        routing_decision.used_routing, routing_decision.reason,
    )
    response_headers["X-Requested-Model"] = routing_decision.requested_model
    response_headers["X-Routed-Model"] = routing_decision.routed_model

    def _with_routing_info(body_dict: dict) -> dict:
        result = dict(body_dict)
        result["routing"] = {
            "requested_model": routing_decision.requested_model,
            "routed_model": routing_decision.routed_model,
            "used_routing": routing_decision.used_routing,
            "reason": routing_decision.reason,
        }
        return result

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

    # --- Semantic cache lookup (milestone 3) ---
    cache = get_cache()
    cache_hit = cache.lookup(payload)
    if cache_hit is not None:
        logger.info(
            "Cache HIT: session=%s request_id=%s similarity=%.4f",
            session_id, request_id, cache_hit.similarity_score,
        )
        response_body = dict(cache_hit.response_body)
        response_body["cache"] = {
            "hit": True,
            "similarity_score": cache_hit.similarity_score,
            "cached_at": cache_hit.cached_at,
        }
        response_body = _with_routing_info(response_body)
        cache_headers = {**response_headers, "X-Cache-Status": "HIT"}
        return JSONResponse(status_code=200, content=response_body, headers=cache_headers)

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

    # Forward the (routed) payload. Unknown/extra fields the client
    # included are preserved rather than dropped.
    result = await forward_chat_completion(payload)

    # --- Reconcile: prefer the provider's actual usage over our estimate ---
    actual_tokens = None
    if isinstance(result.body, dict):
        usage = result.body.get("usage")
        if isinstance(usage, dict):
            actual_tokens = usage.get("total_tokens")
    await manager.reconcile_tokens(session_id, estimated_tokens, actual_tokens)

    # --- Store a successful, eligible response in the cache for next time ---
    if result.status_code == 200 and isinstance(result.body, dict):
        cache.store(payload, result.body)

    response_body = result.body
    if result.status_code == 200 and isinstance(result.body, dict):
        response_body = _with_routing_info(result.body)

    cache_headers = {**response_headers, "X-Cache-Status": "MISS"}
    return JSONResponse(
        status_code=result.status_code,
        content=response_body,
        headers=cache_headers,
    )