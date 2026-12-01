"""
Application entrypoint. Run with:
    uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

Responsibilities of this file, and only this file:
- Create the FastAPI app instance
- Wire up startup/shutdown lifecycle (provider HTTP client, DB tables)
- Register CORS
- Mount the API routers defined in app/api/

Business logic (guardrails, caching, routing, provider calls) lives in
dedicated modules so this file stays easy to scan.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import chat, health, metrics
from app.config import get_settings
from app.database import Base, engine
from app.guardrails import get_guardrail_manager
from app.provider import close_client, init_client

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("app.main")

settings = get_settings()


async def _session_cleanup_loop() -> None:
    """
    Background task: periodically removes session state that's been
    inactive past session_expiry_seconds. Runs for the lifetime of the
    app process and is cancelled cleanly on shutdown (see lifespan below).
    """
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
    # Startup
    Base.metadata.create_all(bind=engine)
    init_client()
    cleanup_task = asyncio.create_task(_session_cleanup_loop())
    logger.info("AI FinOps & Agent Guardrail Proxy starting up.")
    logger.info("Forwarding provider requests to: %s", settings.target_base_url)
    yield
    # Shutdown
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
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(chat.router)
app.include_router(metrics.router)
