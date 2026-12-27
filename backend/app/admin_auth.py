"""
Authentication for admin-only endpoints (/api/metrics, /api/logs).

DOCUMENTED INSECURE DEFAULT: if ADMIN_API_KEY is unset/empty in
settings, these endpoints are OPEN to anyone who can reach them -- this
is intentional for local development convenience, NOT a bug, but it is
genuinely insecure. main.py logs a clear warning at startup when this is
the case. Set ADMIN_API_KEY before exposing this server to any network
you don't fully trust.
"""

from __future__ import annotations

from fastapi import Header, HTTPException

from app.config import get_settings
from app.schemas.chat import build_error_response

settings = get_settings()


async def require_admin_auth(
    x_admin_api_key: str | None = Header(default=None, alias="X-Admin-API-Key"),
) -> None:
    if not settings.admin_api_key:
        return
    if x_admin_api_key != settings.admin_api_key:
        raise HTTPException(
            status_code=401,
            detail=build_error_response(
                message="Missing or invalid X-Admin-API-Key header.",
                error_type="unauthorized",
            ),
        )