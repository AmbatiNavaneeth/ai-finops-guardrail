"""
Unit tests for app/guardrails.py, testing the SessionGuardrailManager
directly (not through the HTTP API). This lets us test edge cases -- like
concurrent token reservations racing each other -- precisely and quickly.

Each test creates its OWN SessionGuardrailManager instance rather than
using the shared singleton, so tests never interfere with each other's
session state.
"""

import asyncio

import pytest

from app import guardrails as guardrails_module
from app.guardrails import GuardrailBlocked, SessionGuardrailManager

pytestmark = pytest.mark.asyncio


async def test_repeated_identical_request_is_blocked_on_third_attempt():
    manager = SessionGuardrailManager()
    session_id = "session-repeat"
    fingerprint = "same-fingerprint-abc"

    await manager.check_repeated_request(session_id, fingerprint)  # 1st: fine
    await manager.check_repeated_request(session_id, fingerprint)  # 2nd: fine

    with pytest.raises(GuardrailBlocked) as exc_info:
        await manager.check_repeated_request(session_id, fingerprint)  # 3rd: blocked

    assert exc_info.value.error_type == "repeated_request_blocked"


async def test_different_fingerprints_never_trigger_repeat_block():
    manager = SessionGuardrailManager()
    session_id = "session-different"

    # Five DIFFERENT fingerprints in a row should never block, no matter
    # how many there are -- the guardrail only cares about repeats of the
    # SAME fingerprint.
    for i in range(5):
        await manager.check_repeated_request(session_id, f"fingerprint-{i}")


async def test_token_budget_blocks_when_exceeded(monkeypatch):
    monkeypatch.setattr(guardrails_module.settings, "session_token_budget", 100)
    manager = SessionGuardrailManager()
    session_id = "session-budget"

    await manager.reserve_tokens(session_id, 60)  # 60/100: fine

    with pytest.raises(GuardrailBlocked) as exc_info:
        await manager.reserve_tokens(session_id, 50)  # 60+50=110 > 100: blocked

    assert exc_info.value.error_type == "token_budget_exceeded"


async def test_reconcile_prefers_actual_usage_over_the_pre_call_estimate(monkeypatch):
    monkeypatch.setattr(guardrails_module.settings, "session_token_budget", 1000)
    manager = SessionGuardrailManager()
    session_id = "session-reconcile"

    await manager.reserve_tokens(session_id, 100)  # we estimated 100 tokens beforehand
    await manager.reconcile_tokens(session_id, estimated_tokens=100, actual_tokens=40)  # provider says 40 really

    snapshot = manager.get_session_snapshot(session_id)
    assert snapshot["reserved_tokens"] == 0
    assert snapshot["consumed_tokens"] == 40  # the ACTUAL number, not the estimate


async def test_reconcile_falls_back_to_estimate_when_provider_gave_no_usage(monkeypatch):
    monkeypatch.setattr(guardrails_module.settings, "session_token_budget", 1000)
    manager = SessionGuardrailManager()
    session_id = "session-reconcile-fallback"

    await manager.reserve_tokens(session_id, 75)
    await manager.reconcile_tokens(session_id, estimated_tokens=75, actual_tokens=None)  # e.g. the call failed

    snapshot = manager.get_session_snapshot(session_id)
    assert snapshot["consumed_tokens"] == 75  # falls back to our estimate


async def test_concurrent_reservations_cannot_both_bypass_the_budget(monkeypatch):
    """
    The critical race-condition test: two requests each asking to reserve
    60 tokens against a 100-token budget. 60+60=120 exceeds 100, so AT
    MOST ONE of them may succeed. Without the per-session lock in
    reserve_tokens(), both could read "0 committed so far" at nearly the
    same instant and both proceed, silently blowing the budget.
    """
    monkeypatch.setattr(guardrails_module.settings, "session_token_budget", 100)
    manager = SessionGuardrailManager()
    session_id = "session-concurrency"

    async def try_reserve() -> bool:
        try:
            await manager.reserve_tokens(session_id, 60)
            return True
        except GuardrailBlocked:
            return False

    results = await asyncio.gather(try_reserve(), try_reserve())
    assert sum(results) == 1, "Exactly one of the two concurrent reservations must succeed, not zero or two."


async def test_cleanup_removes_sessions_inactive_past_expiry(monkeypatch):
    monkeypatch.setattr(guardrails_module.settings, "session_expiry_seconds", 0.01)
    manager = SessionGuardrailManager()
    session_id = "session-expiring"

    await manager.check_repeated_request(session_id, "fp-1")
    assert manager.get_session_snapshot(session_id) is not None

    await asyncio.sleep(0.05)  # let it go past the 0.01s expiry

    removed_count = await manager.cleanup_expired_sessions()
    assert removed_count == 1
    assert manager.get_session_snapshot(session_id) is None
