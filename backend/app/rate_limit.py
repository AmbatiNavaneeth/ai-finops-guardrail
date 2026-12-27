"""
Simple in-memory, per-client-IP rate limiter (fixed time window).

DIFFERENT PURPOSE from app/guardrails.py's token budget: that protects
one SESSION from overspending (keyed by a client-supplied header this
limiter is independent of). This protects the SERVER ITSELF from raw
HTTP request-volume abuse, keyed by network IP, regardless of session.
FAILS CLOSED: hitting the limit rejects the request.
"""

from __future__ import annotations

import asyncio
import time

from fastapi import HTTPException, Request

from app.config import get_settings
from app.schemas.chat import build_error_response

settings = get_settings()


class _RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> bool:
        async with self._lock:
            now = time.time()
            window = settings.rate_limit_window_seconds
            recent = [t for t in self._hits.get(key, []) if now - t <= window]

            if len(recent) >= settings.rate_limit_requests_per_minute:
                self._hits[key] = recent
                return False

            recent.append(now)
            self._hits[key] = recent
            return True


_limiter = _RateLimiter()


async def enforce_rate_limit(request: Request) -> None:
    if not settings.rate_limit_enabled:
        return

    client_key = request.client.host if request.client else "unknown"
    allowed = await _limiter.check(client_key)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=build_error_response(
                message=(
                    f"Rate limit exceeded: more than {settings.rate_limit_requests_per_minute} "
                    f"requests in {settings.rate_limit_window_seconds:.0f} seconds from this IP."
                ),
                error_type="rate_limited",
            ),
        )