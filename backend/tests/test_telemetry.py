"""
Tests for app/pricing.py (cost math) and app/telemetry.py (the actual
database write), tested directly rather than through the API.
"""

from app.database import SessionLocal
from app.models.telemetry import RequestLog
from app.pricing import compute_cost_breakdown, estimate_cost
from app.telemetry import record_request


def test_estimate_cost_for_a_known_model():
    # openai/gpt-oss-20b: $0.075 / million input, $0.30 / million output
    cost = estimate_cost("openai/gpt-oss-20b", input_tokens=1_000_000, output_tokens=1_000_000)
    assert round(cost, 6) == round(0.075 + 0.30, 6)


def test_estimate_cost_for_an_unknown_model_uses_the_configured_default():
    from app import pricing as pricing_module

    cost = estimate_cost("some-totally-unknown-model", input_tokens=1_000_000, output_tokens=0)
    assert round(cost, 6) == round(pricing_module.settings.default_input_price_per_million, 6)


def test_cost_breakdown_without_routing_or_cache_has_zero_savings():
    baseline, actual, savings = compute_cost_breakdown(
        requested_model="openai/gpt-oss-20b",
        routed_model="openai/gpt-oss-20b",
        used_routing=False,
        input_tokens=1000, output_tokens=500,
        actual_provider_call_made=True,
    )
    assert baseline == actual
    assert savings == 0


def test_cost_breakdown_with_routing_uses_the_complex_model_as_baseline():
    from app import pricing as pricing_module

    baseline, actual, savings = compute_cost_breakdown(
        requested_model="auto",
        routed_model="openai/gpt-oss-20b",  # routed to the CHEAPER model
        used_routing=True,
        input_tokens=1_000_000, output_tokens=0,
        actual_provider_call_made=True,
    )
    expected_baseline = estimate_cost(pricing_module.settings.router_complex_model, 1_000_000, 0)
    expected_actual = estimate_cost("openai/gpt-oss-20b", 1_000_000, 0)
    assert round(baseline, 6) == round(expected_baseline, 6)
    assert round(actual, 6) == round(expected_actual, 6)
    assert savings > 0  # routing to the cheaper model should show real savings


def test_cost_breakdown_for_a_cache_hit_has_zero_actual_cost_and_full_savings():
    baseline, actual, savings = compute_cost_breakdown(
        requested_model="openai/gpt-oss-20b",
        routed_model="openai/gpt-oss-20b",
        used_routing=False,
        input_tokens=1000, output_tokens=500,
        actual_provider_call_made=False,  # this is the cache-hit case
    )
    assert actual == 0.0
    assert savings == baseline  # 100% of the baseline cost was saved


def test_record_request_writes_a_retrievable_row():
    db = SessionLocal()
    try:
        record_request(
            db,
            request_id="test-req-1", session_id="test-session-1",
            requested_model="openai/gpt-oss-20b", routed_model="openai/gpt-oss-20b", used_routing=False,
            cache_status="MISS", guardrail_decision="allowed",
            input_tokens=10, output_tokens=5, total_tokens=15, tokens_source="actual",
            latency_ms=123.4, estimated_provider_cost=0.001,
            estimated_baseline_cost=0.001, estimated_savings=0.0,
            status_code=200, error_category=None,
        )
        row = db.query(RequestLog).filter(RequestLog.request_id == "test-req-1").first()
        assert row is not None
        assert row.session_id == "test-session-1"
        assert row.total_tokens == 15
        assert row.status_code == 200
    finally:
        db.close()