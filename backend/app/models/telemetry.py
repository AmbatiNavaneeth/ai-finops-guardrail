"""
The RequestLog table: one row per request handled by the proxy
(milestone 5). Every outcome gets a row -- successes, cache hits,
guardrail blocks, and streaming rejections -- so /api/metrics and
/api/logs can report an accurate, complete picture rather than only
counting the "happy path".
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String

from app.database import Base


def _new_id() -> str:
    return str(uuid.uuid4())


class RequestLog(Base):
    __tablename__ = "request_logs"

    id = Column(String, primary_key=True, default=_new_id)
    request_id = Column(String, index=True, nullable=False)
    session_id = Column(String, index=True, nullable=False)
    timestamp = Column(DateTime, default=datetime.datetime.utcnow, index=True, nullable=False)

    requested_model = Column(String, nullable=True)
    routed_model = Column(String, nullable=True)
    used_routing = Column(Boolean, default=False)

    # "HIT" | "MISS" | "n/a" (n/a = the request never reached the cache
    # check, e.g. it was blocked by a guardrail first)
    cache_status = Column(String, nullable=False, default="n/a")

    # "allowed" | "blocked_repeated" | "blocked_budget" | "n/a" (n/a =
    # rejected before guardrails ran, e.g. a streaming request)
    guardrail_decision = Column(String, nullable=False, default="n/a")

    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)

    # "actual" (from the provider's own usage field) | "estimate" (our
    # tiktoken-based fallback) | "n/a" (no tokens involved at all)
    tokens_source = Column(String, nullable=False, default="n/a")

    latency_ms = Column(Float, default=0.0)

    estimated_provider_cost = Column(Float, default=0.0)
    estimated_baseline_cost = Column(Float, default=0.0)
    estimated_savings = Column(Float, default=0.0)

    status_code = Column(Integer, nullable=False)
    error_category = Column(String, nullable=True)