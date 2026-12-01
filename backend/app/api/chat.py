"""
POST /v1/chat/completions
GET  /v1/models

Milestone 1: pure pass-through proxy.
Milestone 2: session guardrails (repeated-request blocking, token budget).
Milestone 3: semantic cache.
Milestone 4: rule-based model routing.
Milestone 5: every outcome (success, cache hit, guardrail block, streaming
rejection) is recorded as a RequestLog row via app/telemetry.py, so
/api/metrics and /api/logs have a complete, accurate picture -- not just
the happy path.

Streaming is explicitly rejected (not silently ignored) because silently
returning a non-streaming response to a client expecting a stream would
break their application in a confusing way.
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.cache import get_cache
from app.database import get_db
from app.guardrails import GuardrailBlocked, get_guardrail_manager
from app.pricing import compute_cost_breakdown
from app.provider import forward_chat_completion
from app.router import resolve_model
from app.schemas.chat import ChatCompletionRequest, build_error_response
from app.telemetry import record_request
from app.token_utils import estimate_tokens_for_messages

logger = logging.getLogger("app.api.chat")

router = APIRouter(tags=["chat"])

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
    db: Session = Depends(get_db),
) -> JSONResponse:
    start_time = time.perf_counter()
    request_id = str(uuid.uuid4())
    session_id = x_session_id or "unassigned"

    response_headers = {
        "X-Request-ID": request_id,
        "X-Session-ID": session_id,
    }

    def _elapsed_ms() -> float:
        return (time.perf_counter() - start_time) * 1000

    if body.stream:
        record_request(
            db, request_id=request_id, session_id=session_id,
            requested_model=body.model, routed_model=None, used_routing=False,
            cache_status="n/a", guardrail_decision="n/a",
            input_tokens=0, output_tokens=0, total_tokens=0, tokens_source="n/a",
            latency_ms=_elapsed_ms(), estimated_provider_cost=0.0,
            estimated_baseline_cost=0.0, estimated_savings=0.0,
            status_code=400, error_category="streaming_not_supported",
        )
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
    routing_decision = resolve_model(payload)
    payload["model"] = routing_decision.routed_model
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
        record_request(
            db, request_id=request_id, session_id=session_id,
            requested_model=routing_decision.requested_model, routed_model=routing_decision.routed_model,
            used_routing=routing_decision.used_routing,
            cache_status="n/a", guardrail_decision="blocked_repeated",
            input_tokens=0, output_tokens=0, total_tokens=0, tokens_source="n/a",
            latency_ms=_elapsed_ms(), estimated_provider_cost=0.0,
            estimated_baseline_cost=0.0, estimated_savings=0.0,
            status_code=429, error_category=blocked.error_type,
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
        cached_usage = cache_hit.response_body.get("usage") or {}
        input_tokens = int(cached_usage.get("prompt_tokens") or 0)
        output_tokens = int(cached_usage.get("completion_tokens") or 0)
        total_tokens = int(cached_usage.get("total_tokens") or (input_tokens + output_tokens))

        baseline_cost, actual_cost, savings = compute_cost_breakdown(
            requested_model=routing_decision.requested_model,
            routed_model=routing_decision.routed_model,
            used_routing=routing_decision.used_routing,
            input_tokens=input_tokens, output_tokens=output_tokens,
            actual_provider_call_made=False,
        )
        record_request(
            db, request_id=request_id, session_id=session_id,
            requested_model=routing_decision.requested_model, routed_model=routing_decision.routed_model,
            used_routing=routing_decision.used_routing,
            cache_status="HIT", guardrail_decision="allowed",
            input_tokens=input_tokens, output_tokens=output_tokens, total_tokens=total_tokens,
            tokens_source="actual",
            latency_ms=_elapsed_ms(), estimated_provider_cost=actual_cost,
            estimated_baseline_cost=baseline_cost, estimated_savings=savings,
            status_code=200, error_category=None,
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
        record_request(
            db, request_id=request_id, session_id=session_id,
            requested_model=routing_decision.requested_model, routed_model=routing_decision.routed_model,
            used_routing=routing_decision.used_routing,
            cache_status="MISS", guardrail_decision="blocked_budget",
            input_tokens=0, output_tokens=0, total_tokens=0, tokens_source="n/a",
            latency_ms=_elapsed_ms(), estimated_provider_cost=0.0,
            estimated_baseline_cost=0.0, estimated_savings=0.0,
            status_code=429, error_category=blocked.error_type,
        )
        return JSONResponse(
            status_code=429,
            content=build_error_response(
                message=blocked.reason, error_type=blocked.error_type, code="guardrail_blocked"
            ),
            headers=response_headers,
        )

    result = await forward_chat_completion(payload)

    actual_tokens = None
    input_tokens = 0
    output_tokens = 0
    tokens_source = "estimate"
    if isinstance(result.body, dict):
        usage = result.body.get("usage")
        if isinstance(usage, dict):
            actual_tokens = usage.get("total_tokens")
            input_tokens = int(usage.get("prompt_tokens") or 0)
            output_tokens = int(usage.get("completion_tokens") or 0)
            tokens_source = "actual"
    if tokens_source == "estimate":
        input_tokens = estimated_tokens
        output_tokens = 0  # unknown without a real provider response; documented limitation
    total_tokens = input_tokens + output_tokens

    await manager.reconcile_tokens(session_id, estimated_tokens, actual_tokens)

    if result.status_code == 200 and isinstance(result.body, dict):
        cache.store(payload, result.body)

    baseline_cost, actual_cost, savings = compute_cost_breakdown(
        requested_model=routing_decision.requested_model,
        routed_model=routing_decision.routed_model,
        used_routing=routing_decision.used_routing,
        input_tokens=input_tokens, output_tokens=output_tokens,
        actual_provider_call_made=True,
    )
    record_request(
        db, request_id=request_id, session_id=session_id,
        requested_model=routing_decision.requested_model, routed_model=routing_decision.routed_model,
        used_routing=routing_decision.used_routing,
        cache_status="MISS", guardrail_decision="allowed",
        input_tokens=input_tokens, output_tokens=output_tokens, total_tokens=total_tokens,
        tokens_source=tokens_source,
        latency_ms=_elapsed_ms(), estimated_provider_cost=actual_cost,
        estimated_baseline_cost=baseline_cost, estimated_savings=savings,
        status_code=result.status_code,
        error_category=None if result.status_code == 200 else "provider_error",
    )

    response_body = result.body
    if result.status_code == 200 and isinstance(result.body, dict):
        response_body = _with_routing_info(result.body)

    cache_headers = {**response_headers, "X-Cache-Status": "MISS"}
    return JSONResponse(
        status_code=result.status_code,
        content=response_body,
        headers=cache_headers,
    )