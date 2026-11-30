"""
Unit tests for app/router.py -- the classifier and routing decision logic,
tested directly (not through the API).
"""

import pytest

from app import router as router_module
from app.router import classify_complexity, resolve_model


def _payload(content: str, model: str = "auto") -> dict:
    return {"model": model, "messages": [{"role": "user", "content": content}]}


# --- classify_complexity ---

def test_short_plain_text_is_classified_simple():
    complexity, _ = classify_complexity(_payload("What's the weather like today?"))
    assert complexity == "simple"


def test_long_text_is_classified_complex(monkeypatch):
    monkeypatch.setattr(router_module.settings, "router_complexity_char_threshold", 50)
    long_text = "This is a long message. " * 10  # well over 50 chars
    complexity, reason = classify_complexity(_payload(long_text))
    assert complexity == "complex"
    assert "exceeds" in reason


def test_code_fence_is_classified_complex():
    content = "Can you fix this?\n```python\nprint('hi')\n```"
    complexity, reason = classify_complexity(_payload(content))
    assert complexity == "complex"
    assert "code-like pattern" in reason


def test_python_function_definition_is_classified_complex():
    content = "def add(a, b):\n    return a + b"
    complexity, _ = classify_complexity(_payload(content))
    assert complexity == "complex"


def test_sql_query_is_classified_complex():
    content = "Why does this fail: SELECT name FROM users WHERE id = 1"
    complexity, _ = classify_complexity(_payload(content))
    assert complexity == "complex"


# --- resolve_model: the opt-in policy ---

def test_explicit_model_is_never_overridden_by_routing():
    decision = resolve_model(_payload("some short message", model="llama-3.3-70b-versatile"))
    assert decision.used_routing is False
    assert decision.routed_model == "llama-3.3-70b-versatile"
    assert decision.requested_model == "llama-3.3-70b-versatile"


def test_auto_model_with_simple_prompt_routes_to_the_simple_model():
    decision = resolve_model(_payload("hi there", model="auto"))
    assert decision.used_routing is True
    assert decision.requested_model == "auto"
    assert decision.routed_model == router_module.settings.router_simple_model


def test_auto_model_with_code_routes_to_the_complex_model():
    content = "```python\ndef broken():\n    pass\n```\nwhy does this not work?"
    decision = resolve_model(_payload(content, model="auto"))
    assert decision.used_routing is True
    assert decision.routed_model == router_module.settings.router_complex_model


def test_routing_disabled_leaves_auto_unresolved(monkeypatch):
    monkeypatch.setattr(router_module.settings, "router_enabled", False)
    decision = resolve_model(_payload("hi", model="auto"))
    assert decision.used_routing is False
    assert decision.routed_model == "auto"  # NOT resolved to a real model -- see README limitation


def test_custom_trigger_value_is_respected(monkeypatch):
    monkeypatch.setattr(router_module.settings, "router_auto_trigger_model", "route-me")
    decision = resolve_model(_payload("hi", model="route-me"))
    assert decision.used_routing is True