"""
Rule-based model router.

HONESTY, UP FRONT: this is NOT an intelligent classifier. It is a small
set of superficial heuristics -- message length and the presence of a few
code-like patterns. It will misclassify plenty of real prompts (a short
but genuinely hard question looks "simple" to it; a long but easy
question looks "complex"). It exists to make an obvious, cheap trade-off
(short/plain prompts don't need the strongest model) transparent and
testable, not to replace real judgment about model selection.

POLICY FOR WHEN ROUTING APPLIES (documented, not just implemented):
Routing is OPT-IN per request. It only activates when the client sends
`"model": "auto"` (configurable via router_auto_trigger_model). Any other
explicit model name the client sends is ALWAYS honored exactly as given --
routing never silently overrides a client's explicit choice. This is a
deliberate design choice: a client who named a specific model presumably
has a reason, and silently second-guessing that would be surprising and
hard to debug.

The resolved model (not "auto") is what actually gets used for
everything downstream: the cache, the token-budget estimate, and the
real provider call. Both requested_model and routed_model are reported
back in the response for transparency.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import get_settings

settings = get_settings()

# A handful of superficial signals that a prompt is "code-like". This is
# intentionally simple string/regex matching, not language parsing --
# it will have both false positives (a sentence that happens to contain
# "class") and false negatives (code with none of these specific markers).
_CODE_INDICATOR_PATTERNS = (
    re.compile(r"```"),  # a markdown code fence
    re.compile(r"\bdef\s+\w+\s*\("),  # Python function definition
    re.compile(r"\bclass\s+\w+"),  # class definition (Python/Java/C#/etc.)
    re.compile(r"\bfunction\s*\("),  # JS-style function
    re.compile(r"\bimport\s+\w+"),  # import statements
    re.compile(r"\bSELECT\s+.+\bFROM\b", re.IGNORECASE),  # SQL
    re.compile(r"[{};]\s*$", re.MULTILINE),  # lines ending in brace/semicolon
)


@dataclass
class RoutingDecision:
    requested_model: str
    routed_model: str
    used_routing: bool
    reason: str


def _combined_message_text(payload: dict) -> str:
    return "\n".join(str(m.get("content") or "") for m in payload.get("messages", []))


def classify_complexity(payload: dict) -> tuple[str, str]:
    """
    Returns ("simple" | "complex", human-readable reason). Called ONLY
    when routing is actually being applied (see resolve_model below).
    """
    text = _combined_message_text(payload)

    for pattern in _CODE_INDICATOR_PATTERNS:
        if pattern.search(text):
            return "complex", f"matched a code-like pattern ({pattern.pattern!r})"

    if len(text) > settings.router_complexity_char_threshold:
        return "complex", f"combined message length ({len(text)} chars) exceeds the {settings.router_complexity_char_threshold}-char threshold"

    return "simple", f"short ({len(text)} chars) with no code-like patterns detected"


def resolve_model(payload: dict) -> RoutingDecision:
    """
    Decides the real model to use for this request. Routing only applies
    when the client explicitly opted in by sending the trigger model name
    (default "auto") AND routing is enabled in settings; otherwise the
    client's requested model is always returned unchanged.
    """
    requested_model = payload.get("model", "")

    if not settings.router_enabled:
        return RoutingDecision(
            requested_model=requested_model,
            routed_model=requested_model,
            used_routing=False,
            reason="routing is disabled (ROUTER_ENABLED=false)",
        )

    if requested_model != settings.router_auto_trigger_model:
        return RoutingDecision(
            requested_model=requested_model,
            routed_model=requested_model,
            used_routing=False,
            reason=f"client explicitly requested '{requested_model}'; routing never overrides an explicit model choice",
        )

    complexity, reason = classify_complexity(payload)
    routed_model = settings.router_complex_model if complexity == "complex" else settings.router_simple_model

    return RoutingDecision(
        requested_model=requested_model,
        routed_model=routed_model,
        used_routing=True,
        reason=f"classified as '{complexity}': {reason}",
    )