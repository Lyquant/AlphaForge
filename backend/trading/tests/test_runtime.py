"""Scheduled paper runtime: instance plans and schedule calculation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from backend.strategies import instances
from backend.strategies import service as strategy_service
from backend.strategies.spec import StrategySpec
from backend.trading import runtime, service


def test_next_schedule_skips_the_weekend():
    friday_evening = datetime(2026, 1, 9, 19, 0, tzinfo=UTC)
    result = instances.next_schedule_at("18:30", after=friday_evening)
    assert result.weekday() == 0
    assert (result.hour, result.minute) == (18, 30)
    assert result > friday_evening


def test_next_schedule_uses_the_same_day_before_the_time():
    friday_morning = datetime(2026, 1, 9, 10, 0, tzinfo=UTC)
    result = instances.next_schedule_at("18:30", after=friday_morning)
    assert result.date() == friday_morning.date()
    assert result.hour == 18


def _setup(status: str = "running") -> tuple[dict, dict, dict]:
    source = strategy_service.create_strategy(
        StrategySpec.from_dict(
            {
                "name": f"rt_src_{uuid.uuid4().hex[:8]}",
                "expression": "Mean($close, 5)",
                "market": "cn_a",
                "universe": "stocks",
                "rebalance": "daily",
                "selection": {"mode": "top_n", "top_n": 2},
                "constraints": {"max_weight": 0.4, "max_holdings": 2},
            }
        )
    )
    instance = instances.create(
        source["strategy_id"],
        f"rt_inst_{uuid.uuid4().hex[:8]}",
        execution_mode="paper",
        status="stopped" if status == "running" else status,
        config={"schedule_time": "18:30"},
    )
    account = service.create_account(
        name=f"rt_acc_{uuid.uuid4().hex[:8]}",
        initial_cash=200_000.0,
        instance_id=instance["instance_id"],
    )
    if status == "running":
        instance = instances.set_status(instance["instance_id"], "running")
    return source, instance, account


def _teardown(source: dict, instance: dict, account: dict) -> None:
    service.delete_account(account["account_id"])
    instances.delete(instance["instance_id"])
    strategy_service.delete_strategy(source["strategy_id"])


def test_claim_due_leases_an_instance_once():
    from backend.core.db import execute

    source, instance, account = _setup()
    try:
        execute(
            "UPDATE strategy_instances SET next_run_at=NOW() WHERE instance_id=%s",
            (instance["instance_id"],),
        )
        first = instances.claim_due(10)
        assert instance["instance_id"] in [row["instance_id"] for row in first]
        second = instances.claim_due(10)
        assert instance["instance_id"] not in [row["instance_id"] for row in second]
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_running_instance_generates_a_pending_plan():
    source, instance, account = _setup()
    try:
        result = runtime.run_instance_plan(instance["instance_id"])
        assert result["plan_id"]
        assert result["result"]["submitted"] is not None
        refreshed = instances.get(instance["instance_id"])
        assert refreshed["last_run_at"] is not None
        assert refreshed["next_run_at"] is not None
        pending = [
            order
            for order in service.list_orders(account["account_id"])
            if order["status"] == "pending"
        ]
        assert pending
    finally:
        _teardown(source, instance, account)


def test_runtime_rejects_a_stopped_instance():
    source, instance, account = _setup(status="stopped")
    try:
        try:
            runtime.run_instance_plan(instance["instance_id"])
        except runtime.RuntimeError_:
            pass
        else:
            raise AssertionError("expected RuntimeError_")
    finally:
        _teardown(source, instance, account)


def test_runtime_skips_a_paused_account():
    source, instance, account = _setup()
    try:
        service.update_account(account["account_id"], status="paused")
        result = runtime.run_instance_plan(instance["instance_id"])
        assert result["skipped"]
        assert "paused" in result["skipped"]
        assert service.list_orders(account["account_id"]) == []
        assert instances.get(instance["instance_id"])["last_run_at"] is not None
    finally:
        _teardown(source, instance, account)


def test_tick_matches_then_plans_due_instances():
    source, instance, account = _setup()
    try:
        instances.update(
            instance["instance_id"],
            config={"schedule_time": "18:30"},
            status="running",
        )
        # Force the instance to be due without waiting for the schedule.
        from backend.core.db import execute

        execute(
            "UPDATE strategy_instances SET next_run_at=NOW() - INTERVAL '1 minute' "
            "WHERE instance_id=%s",
            (instance["instance_id"],),
        )
        result = runtime.tick()
        assert "matched" in result
        assert any(item.get("instance_id") == instance["instance_id"] for item in result["plans"])
    finally:
        _teardown(source, instance, account)
