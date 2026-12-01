"""
Cost calculation using configurable per-model pricing.

IMPORTANT, READ BEFORE TRUSTING THESE NUMBERS FOR REAL BUDGETING:
The default prices below are Groq's published rates as of the day this
was written, for the two specific models this project uses. Provider
pricing changes over time. Always verify current rates at
https://console.groq.com/docs/models (or wherever your TARGET_BASE_URL
points) before relying on this for anything beyond rough estimates in
this learning project. Prices are configurable via settings, not
hardcoded assumptions baked into logic.

BASELINE COST, AN EXPLICIT DESIGN CHOICE (not a hidden assumption):
To report "estimated savings", we need something to compare the actual
cost against. Two different things can produce savings here (caching,
and routing to a cheaper model), and they need one consistent baseline:

- If model ROUTING was used (the client sent "auto"), the baseline
  assumes the client would otherwise have defaulted to the configured
  STRONG model (router_complex_model) -- a conservative "what if you'd
  just played it safe" assumption, since "auto" itself was never a real,
  priced model to compare against.
- If routing was NOT used (the client named a real model explicitly),
  the baseline is simply that same model's price -- so in that case,
  ONLY caching (not routing) can show up as savings, which is correct:
  no routing happened, so routing could not have saved anything.
"""

from __future__ import annotations

from app.config import get_settings

settings = get_settings()


def _price_for_model(model: str) -> tuple[float, float]:
    """Returns (input_price_per_million, output_price_per_million) for a model, falling back to configured defaults for unknown models."""
    pricing = settings.model_pricing.get(model)
    if pricing:
        return (
            pricing.get("input_per_million", settings.default_input_price_per_million),
            pricing.get("output_per_million", settings.default_output_price_per_million),
        )
    return settings.default_input_price_per_million, settings.default_output_price_per_million


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    input_price, output_price = _price_for_model(model)
    return (input_tokens / 1_000_000) * input_price + (output_tokens / 1_000_000) * output_price


def compute_cost_breakdown(
    requested_model: str,
    routed_model: str,
    used_routing: bool,
    input_tokens: int,
    output_tokens: int,
    actual_provider_call_made: bool,
) -> tuple[float, float, float]:
    """
    Returns (estimated_baseline_cost, estimated_provider_cost, estimated_savings).

    `actual_provider_call_made` should be False for a cache hit (zero
    real spend) and True for a real provider call.
    """
    baseline_model = settings.router_complex_model if used_routing else requested_model
    baseline_cost = estimate_cost(baseline_model, input_tokens, output_tokens)
    actual_cost = estimate_cost(routed_model, input_tokens, output_tokens) if actual_provider_call_made else 0.0
    savings = baseline_cost - actual_cost
    return baseline_cost, actual_cost, savings