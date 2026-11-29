"""
POST /v1/chat/completions
GET  /v1/models

Milestone 1: pure pass-through proxy.
Milestone 2: session guardrails (repeated-request blocking, token budget).
Milestone 3: semantic cache -- checked AFTER the repeated-request check but
BEFORE the token budget reservation, so a cache hit never touches the
session's token budget (it has zero real provider cost).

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
from app.schemas.chat import ChatCompletionRequest, build_error_response
from app.token_utils import estimate_tokens_for_messages

logger = logging.getLogger("app.api.chat")

router = APIRouter(tags=["chat"])

# Static for now. Will likely become provider-driven or configuration-driven
# once the router/provider abstraction (milestone 4) needs to advertise
# which models it actually routes between.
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
    manager = get_guardrail_manager()
    fingerprint = manager.compute_fingerprint(payload)

    # --- Guardrail check 1: repeated-request loop detection ---
    # Runs regardless of caching -- an agent stuck re-sending the same
    # request should be stopped even if every repeat would be a cheap
    # cache hit; the loop itself is the problem, not just its cost.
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
    # Checked BEFORE the token budget reservation: a cache hit has zero
    # real provider cost, so it should never consume any of the session's
    # token budget. Cache failures are handled inside app/cache.py and
    # always come back as a plain "miss" (fail open) -- never an exception.
    cache = get_cache()
    cache_hit = cache.lookup(payload)
    if cache_hit is not None:
        logger.info(
            "Cache HIT: session=%s request_id=%s similarity=%.4f",
            session_id, request_id, cache_hit.similarity_score,
        )
        response_body = dict(cache_hit.response_body)
        # Distinguishes this from a real provider call for anything reading
        # the response (and later, telemetry in milestone 5) -- the
        # original 'usage' field is left untouched for informational
        # purposes (what the answer would have cost), but this extra
        # 'cache' object makes clear NO new provider tokens were spent.
        response_body["cache"] = {
            "hit": True,
            "similarity_score": cache_hit.similarity_score,
            "cached_at": cache_hit.cached_at,
        }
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

    # --- Store a successful, eligible response in the cache for next time ---
    if result.status_code == 200 and isinstance(result.body, dict):
        cache.store(payload, result.body)

    cache_headers = {**response_headers, "X-Cache-Status": "MISS"}
    return JSONResponse(
        status_code=result.status_code,
        content=result.body,
        headers=cache_headers,
    )