"""
GET /api/metrics -- aggregate totals across all recorded requests.
GET /api/logs    -- paginated, filterable raw request log.

Both read from the request_logs table (app/models/telemetry.py),
populated by app/telemetry.py as every request in app/api/chat.py is
handled. These are the only two places this data is actually surfaced --
the dashboard (milestone 6) will consume these same endpoints.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.telemetry import RequestLog

router = APIRouter(prefix="/api", tags=["metrics"])


def _serialize_log(row: RequestLog) -> dict:
    return {
        "id": row.id,
        "request_id": row.request_id,
        "session_id": row.session_id,
        "timestamp": row.timestamp.isoformat() if row.timestamp else None,
        "requested_model": row.requested_model,
        "routed_model": row.routed_model,
        "used_routing": row.used_routing,
        "cache_status": row.cache_status,
        "guardrail_decision": row.guardrail_decision,
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "total_tokens": row.total_tokens,
        "tokens_source": row.tokens_source,
        "latency_ms": row.latency_ms,
        "estimated_provider_cost": row.estimated_provider_cost,
        "estimated_baseline_cost": row.estimated_baseline_cost,
        "estimated_savings": row.estimated_savings,
        "status_code": row.status_code,
        "error_category": row.error_category,
    }


@router.get("/metrics")
def get_metrics(db: Session = Depends(get_db)) -> dict:
    total_requests = db.query(func.count(RequestLog.id)).scalar() or 0

    cache_eligible = db.query(func.count(RequestLog.id)).filter(
        RequestLog.cache_status.in_(["HIT", "MISS"])
    ).scalar() or 0
    cache_hits = db.query(func.count(RequestLog.id)).filter(RequestLog.cache_status == "HIT").scalar() or 0
    cache_hit_rate = (cache_hits / cache_eligible) if cache_eligible else 0.0
    
    
    # Tokens "saved" = tokens that a cache hit returned WITHOUT a new
    # provider call generating them again. Summed from the (real,
    # previously-recorded) usage of each cache-hit row.
    tokens_saved = db.query(func.coalesce(func.sum(RequestLog.total_tokens), 0)).filter(
        RequestLog.cache_status == "HIT"
    ).scalar() or 0

    blocked_repeated = db.query(func.count(RequestLog.id)).filter(
        RequestLog.guardrail_decision == "blocked_repeated"
    ).scalar() or 0
    blocked_budget = db.query(func.count(RequestLog.id)).filter(
        RequestLog.guardrail_decision == "blocked_budget"
    ).scalar() or 0

    total_input_tokens = db.query(func.coalesce(func.sum(RequestLog.input_tokens), 0)).scalar() or 0
    total_output_tokens = db.query(func.coalesce(func.sum(RequestLog.output_tokens), 0)).scalar() or 0
    total_tokens = db.query(func.coalesce(func.sum(RequestLog.total_tokens), 0)).scalar() or 0

    total_estimated_cost = db.query(func.coalesce(func.sum(RequestLog.estimated_provider_cost), 0.0)).scalar() or 0.0
    total_estimated_baseline_cost = db.query(
        func.coalesce(func.sum(RequestLog.estimated_baseline_cost), 0.0)
    ).scalar() or 0.0
    total_estimated_savings = db.query(func.coalesce(func.sum(RequestLog.estimated_savings), 0.0)).scalar() or 0.0

    routed_requests = db.query(func.count(RequestLog.id)).filter(RequestLog.used_routing.is_(True)).scalar() or 0

    return {
        "total_requests": total_requests,
                "cache": {
            "hit_rate": round(cache_hit_rate, 4),
            "hits": cache_hits,
            "eligible_requests": cache_eligible,
            "tokens_saved": tokens_saved,
        },
        "guardrails": {
            "blocked_repeated_requests": blocked_repeated,
            "blocked_over_budget_requests": blocked_budget,
        },
        "routing": {
            "requests_routed": routed_requests,
        },
        "tokens": {
            "input": total_input_tokens,
            "output": total_output_tokens,
            "total": total_tokens,
        },
        "cost": {
            "estimated_provider_cost": round(total_estimated_cost, 6),
            "estimated_baseline_cost": round(total_estimated_baseline_cost, 6),
            "estimated_savings": round(total_estimated_savings, 6),
        },
    }


@router.get("/logs")
def get_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session_id: str | None = Query(default=None),
    cache_status: str | None = Query(default=None),
    status_code: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    query = db.query(RequestLog)
    if session_id is not None:
        query = query.filter(RequestLog.session_id == session_id)
    if cache_status is not None:
        query = query.filter(RequestLog.cache_status == cache_status)
    if status_code is not None:
        query = query.filter(RequestLog.status_code == status_code)

    total = query.count()
    rows = query.order_by(RequestLog.timestamp.desc()).offset(offset).limit(limit).all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_serialize_log(row) for row in rows],
    }