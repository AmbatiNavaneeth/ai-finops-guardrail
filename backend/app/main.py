"""
Application entrypoint. Run with:
    uvicorn app.main:app --host 0.0.0.0 --port 8000

Milestone 7 additions: tightened CORS (explicit methods/headers instead
of wildcards), a consistent error-body shape for any HTTPException
(admin auth, rate limiting), optional structured JSON logging, and a
startup warning when admin auth is left open.
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException as FastAPIHTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import chat, health, metrics
from app.config import get_settings
from app.database import Base, engine
from app.guardrails import get_guardrail_manager
from app.provider import close_client, init_client

settings = get_settings()


class _JsonFormatter(logging.Formatter):
    """Machine-parseable log output for real log-aggregation tools."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


_handler = logging.StreamHandler()
if settings.log_format == "json":
    _handler.setFormatter(_JsonFormatter())
else:
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_handler])
logger = logging.getLogger("app.main")


async def _session_cleanup_loop() -> None:
    manager = get_guardrail_manager()
    while True:
        await asyncio.sleep(settings.session_cleanup_interval_seconds)
        try:
            removed = await manager.cleanup_expired_sessions()
            if removed:
                logger.info("Session cleanup: removed %d expired session(s).", removed)
        except Exception:
            logger.exception("Session cleanup pass failed; will retry on the next interval.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    init_client()
    cleanup_task = asyncio.create_task(_session_cleanup_loop())
    logger.info("AI FinOps & Agent Guardrail Proxy starting up.")
    logger.info("Forwarding provider requests to: %s", settings.target_base_url)
    if not settings.admin_api_key:
        logger.warning(
            "ADMIN_API_KEY is not set -- /api/metrics and /api/logs are OPEN to anyone who can "
            "reach this server. Set ADMIN_API_KEY before exposing this to any untrusted network."
        )
    yield
    cleanup_task.cancel()
    try:
        await cleanup_task
    except asyncio.CancelledError:
        pass
    await close_client()
    logger.info("Shutting down cleanly.")


app = FastAPI(
    title="AI FinOps & Agent Guardrail Proxy",
    description=(
        "OpenAI-compatible middleware gateway with semantic caching, "
        "model routing, and agent guardrails."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Session-ID", "X-Admin-API-Key"],
)


@app.exception_handler(FastAPIHTTPException)
async def http_exception_handler(request: Request, exc: FastAPIHTTPException) -> JSONResponse:
    """
    Keeps every error response in the same {"error": {...}} shape, whether
    it came from our own build_error_response() calls (passed as `detail`)
    or from FastAPI's own default HTTPException usage elsewhere.
    """
    detail = exc.detail
    body = detail if isinstance(detail, dict) and "error" in detail else {
        "error": {"message": str(detail), "type": "http_error"}
    }
    return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers or {})


app.include_router(health.router)
app.include_router(chat.router)
app.include_router(metrics.router)