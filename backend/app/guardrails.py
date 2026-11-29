"""
Session-based guardrails: protect against runaway agents by (1) blocking a
request fingerprint that repeats too many times in a row, and (2) enforcing
a per-session token budget.

DESIGN DECISIONS (read before modifying this file):

1. State is IN-MEMORY (a plain Python dict), not in the database. This is
   simple and fast, but it means: session state resets on server restart,
   and it only works correctly with a single server process/worker. This
   is a known, documented limitation for this milestone -- moving session
   state to a shared store (e.g. Redis) would be a sensible milestone 7
   production-hardening task if this is ever run with multiple workers.

2. Every session has its own asyncio.Lock. All budget-affecting checks
   happen while holding that lock, which is what actually prevents two
   concurrent requests in the same session from both reading "budget not
   yet exceeded" and both proceeding -- a classic check-then-act race
   condition. Without this lock, two requests arriving at nearly the same
   moment could each see "9,900 of 10,000 used" and both proceed, blowing
   the budget. The lock forces them through one at a time for the
   check-and-reserve step (the actual provider call still happens outside
   the lock, so slow provider calls don't block other requests).

3. This module FAILS CLOSED: if a budget check can't be satisfied, we
   block the request. This is deliberately different from the semantic
   cache (milestone 3), which fails OPEN (bypasses the cache and continues
   to the provider on error). The reasoning: the cache is purely an
   optimization -- failing open just means a cache miss, costing a bit
   more money. The token budget is a configured SECURITY control meant to
   cap worst-case spend -- failing open there would silently defeat the
   whole point of having it.

4. We explicitly do NOT claim that identical repeated prompts alone PROVE
   an agent is stuck in a harmful loop. A user legitimately asking the same
   question twice in a row looks identical to this heuristic. We block
   anyway, as a precautionary circuit breaker, and say so plainly in the
   error message rather than overstating what we actually know. Tracking
   tool-call patterns (not just message content) is included in the
   fingerprint, since repeated identical tool calls are a stronger signal.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass, field

from app.config import get_settings

settings = get_settings()


class GuardrailBlocked(Exception):
    """Raised when a request should be rejected. Carries a user-facing reason."""

    def __init__(self, reason: str, error_type: str):
        self.reason = reason
        self.error_type = error_type
        super().__init__(reason)


@dataclass
class _FingerprintRecord:
    fingerprint: str
    timestamp: float


@dataclass
class _SessionState:
    session_id: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    recent_fingerprints: list[_FingerprintRecord] = field(default_factory=list)
    reserved_tokens: int = 0
    consumed_tokens: int = 0
    last_seen: float = field(default_factory=time.time)


class SessionGuardrailManager:
    def __init__(self) -> None:
        self._sessions: dict[str, _SessionState] = {}
        self._manager_lock = asyncio.Lock()

    async def _get_or_create_session(self, session_id: str) -> _SessionState:
        async with self._manager_lock:
            state = self._sessions.get(session_id)
            if state is None:
                state = _SessionState(session_id=session_id)
                self._sessions[session_id] = state
            state.last_seen = time.time()
            return state

    @staticmethod
    def compute_fingerprint(payload: dict) -> str:
        """
        Normalizes the parts of a request that determine "is this the same
        request as before": the model, the messages, and any tool-calling
        configuration. Volatile fields (temperature jitter, request IDs,
        etc. -- none of which exist in our schema currently, but future
        additions should be excluded here deliberately) are left out.
        """
        relevant = {
            "model": payload.get("model"),
            "messages": payload.get("messages"),
            "tools": payload.get("tools"),
            "tool_choice": payload.get("tool_choice"),
        }
        normalized = json.dumps(relevant, sort_keys=True, default=str)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    async def check_repeated_request(self, session_id: str, fingerprint: str) -> None:
        """
        Raises GuardrailBlocked if this fingerprint has now occurred
        `repeated_request_block_threshold` times IN A ROW within the
        configured time window for this session.
        """
        state = await self._get_or_create_session(session_id)
        async with state.lock:
            now = time.time()
            window = settings.repeated_request_window_seconds
            threshold = settings.repeated_request_block_threshold

            state.recent_fingerprints = [
                record for record in state.recent_fingerprints if now - record.timestamp <= window
            ]
            state.recent_fingerprints.append(_FingerprintRecord(fingerprint=fingerprint, timestamp=now))

            recent = state.recent_fingerprints[-threshold:]
            if len(recent) == threshold and all(r.fingerprint == fingerprint for r in recent):
                raise GuardrailBlocked(
                    reason=(
                        f"The identical request was sent {threshold} times in a row "
                        f"for this session within {window:.0f} seconds. This has been "
                        "blocked as a precaution against a possible runaway agent loop. "
                        "Note: an identical repeated request does not, by itself, prove "
                        "a harmful loop is occurring -- if this was intentional, wait "
                        "briefly and retry, or use a different X-Session-ID."
                    ),
                    error_type="repeated_request_blocked",
                )

    async def reserve_tokens(self, session_id: str, estimated_tokens: int) -> None:
        """
        Atomically checks the session's token budget and reserves
        `estimated_tokens` if there's room. Raises GuardrailBlocked
        (fail CLOSED) otherwise. This must be awaited and completed BEFORE
        the provider call begins, so two concurrent requests can't both
        pass the check before either reserves.
        """
        state = await self._get_or_create_session(session_id)
        async with state.lock:
            budget = settings.session_token_budget
            already_committed = state.consumed_tokens + state.reserved_tokens
            if already_committed + estimated_tokens > budget:
                raise GuardrailBlocked(
                    reason=(
                        f"This session has consumed or reserved {already_committed} of its "
                        f"{budget}-token budget. This request's estimated {estimated_tokens} "
                        "tokens would exceed that budget. Start a new session (new "
                        "X-Session-ID) or wait for the session to expire to get a fresh budget."
                    ),
                    error_type="token_budget_exceeded",
                )
            state.reserved_tokens += estimated_tokens

    async def reconcile_tokens(
        self, session_id: str, estimated_tokens: int, actual_tokens: int | None
    ) -> None:
        """
        Called after the provider call finishes (success OR failure).
        Releases the earlier reservation and records real consumption,
        preferring the provider's actual reported usage over our
        pre-call estimate whenever it's available.
        """
        state = await self._get_or_create_session(session_id)
        async with state.lock:
            state.reserved_tokens = max(0, state.reserved_tokens - estimated_tokens)
            state.consumed_tokens += actual_tokens if actual_tokens is not None else estimated_tokens

    async def cleanup_expired_sessions(self) -> int:
        """Removes sessions inactive past session_expiry_seconds. Returns the count removed."""
        async with self._manager_lock:
            now = time.time()
            expired = [
                sid for sid, state in self._sessions.items()
                if now - state.last_seen > settings.session_expiry_seconds
            ]
            for sid in expired:
                del self._sessions[sid]
            return len(expired)

    def get_session_snapshot(self, session_id: str) -> dict | None:
        """Read-only debug/inspection helper, not currently exposed via any API endpoint."""
        state = self._sessions.get(session_id)
        if state is None:
            return None
        return {
            "session_id": session_id,
            "consumed_tokens": state.consumed_tokens,
            "reserved_tokens": state.reserved_tokens,
            "budget": settings.session_token_budget,
            "last_seen": state.last_seen,
        }


_manager: SessionGuardrailManager | None = None


def get_guardrail_manager() -> SessionGuardrailManager:
    """
    Returns the single, process-wide SessionGuardrailManager instance.
    A module-level singleton (rather than a fresh instance per request) is
    essential here -- the whole point is that state persists ACROSS
    requests for the same session.
    """
    global _manager
    if _manager is None:
        _manager = SessionGuardrailManager()
    return _manager
