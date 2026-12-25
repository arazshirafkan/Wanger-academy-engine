from pathlib import Path

import pytest

from wanger_academy_engine.economy import EconomyError, EconomyStore


def test_free_plan_is_created_lazily_and_exposes_limits(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    result = store.summary("workspace-a")
    assert result["plan_id"] == "free"
    assert result["limits"]["monthly_ai_credits"] == 100
    assert result["usage"]["ai_credits_remaining"] == 100
    assert (
        result["paid_plan_activation"]
        == "disabled_until_payment_provider_is_configured"
    )


def test_plan_request_does_not_activate_paid_plan(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    request = store.request_plan("workspace-a", "pro", "user-1")
    assert request["status"] == "pending"
    assert store.summary("workspace-a")["plan_id"] == "free"
    with pytest.raises(EconomyError, match="existing plan request"):
        store.request_plan("workspace-a", "team", "user-1")


def test_ai_credit_reservation_settlement_and_release(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    reservation = store.reserve_ai_credits("workspace-a", 1200)
    settled = store.settle_ai_credits(
        reservation, actual_tokens=700, estimated_cost_usd=0.0125
    )
    assert settled["credits_charged"] == 1
    assert store.summary("workspace-a")["usage"]["ai_credits_used"] == 1
    released = store.reserve_ai_credits("workspace-a", 2000)
    store.release_ai_credits(released)
    assert store.summary("workspace-a")["usage"]["ai_credits_used"] == 1


def test_free_plan_credit_limit_is_enforced_transactionally(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    for _ in range(100):
        reservation = store.reserve_ai_credits("workspace-a", 1)
        store.settle_ai_credits(reservation, actual_tokens=1)
    with pytest.raises(EconomyError, match="allowance exceeded"):
        store.reserve_ai_credits("workspace-a", 1)


def test_pro_plan_has_higher_limits_and_financial_report(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    store.set_plan("workspace-a", "pro")
    reservation = store.reserve_ai_credits("workspace-a", 2500)
    store.settle_ai_credits(reservation, actual_tokens=2100, estimated_cost_usd=0.025)
    store.record_processing(
        "workspace-a", category="render", seconds=90, cost_usd=0.004
    )
    summary = store.summary("workspace-a")
    assert summary["plan_id"] == "professional"
    assert summary["limits"]["monthly_ai_credits"] == 1000
    report = store.financial_report("workspace-a")
    assert report["currency"] == "USD"
    assert report["total_estimated_cost_usd"] == 0.029
    assert {item["category"] for item in report["entries"]} == {
        "model_tokens",
        "render",
    }


def test_unpriced_ai_usage_is_not_reported_as_zero_cost(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    reservation = store.reserve_ai_credits("workspace-a", 1000)
    store.settle_ai_credits(reservation, actual_tokens=900)
    report = store.financial_report("workspace-a")
    assert report["cost_complete"] is False
    assert report["unpriced_events"] == 1
    assert report["total_estimated_cost_usd"] == 0


def test_render_minute_reservations_enforce_monthly_plan_limit(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    reservation = store.reserve_render_minutes("workspace-a", 60 * 60)
    summary = store.summary("workspace-a")
    assert summary["usage"]["render_minutes_used"] == 60
    assert summary["usage"]["render_minutes_remaining"] == 0
    with pytest.raises(EconomyError, match="render-minute allowance"):
        store.reserve_render_minutes("workspace-a", 1)
    store.release_render_minutes(reservation)
    assert store.summary("workspace-a")["usage"]["render_minutes_remaining"] == 60

    completed = store.reserve_render_minutes("workspace-a", 30)
    store.complete_render_minutes(completed)
    assert store.summary("workspace-a")["usage"]["render_seconds_used"] == 30


def test_financial_report_validates_month_and_is_workspace_scoped(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    store.record_processing("workspace-a", category="render", seconds=10, cost_usd=0.1)
    store.record_processing("workspace-b", category="render", seconds=20, cost_usd=0.2)
    report = store.financial_report("workspace-a")
    assert report["total_estimated_cost_usd"] == 0.1
    with pytest.raises(EconomyError, match="YYYY-MM"):
        store.financial_report("workspace-a", "2026/12")


def test_invalid_values_are_rejected(tmp_path: Path):
    store = EconomyStore(tmp_path / "economy.sqlite3")
    with pytest.raises(EconomyError):
        store.set_plan("workspace-a", "unknown")
    with pytest.raises(EconomyError):
        store.record_processing("workspace-a", category="render", seconds=-1)
    with pytest.raises(EconomyError):
        store.settle_ai_credits("missing", actual_tokens=1)
