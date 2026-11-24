"""Rebalance plans, reservations and equity snapshots."""

from __future__ import annotations

import uuid

import pytest

from backend.strategies import service as strategy_service
from backend.strategies.spec import StrategySpec
from backend.trading import plans, reservations, service, snapshots


def _account() -> dict:
    name = f"plan_acc_{uuid.uuid4().hex[:8]}"
    return service.create_account(
        name=name,
        market="cn_a",
        initial_cash=1_000_000.0,
        max_order_value=200_000.0,
        max_positions=10,
    )


def _strategy(account: dict) -> dict:
    name = f"plan_str_{uuid.uuid4().hex[:8]}"
    spec = StrategySpec.from_dict(
        {"name": name, "expression": "Mean($close, 5)", "market": "cn_a", "universe": "stocks"}
    )
    row = strategy_service.create_strategy(spec)
    service.update_account(account["account_id"], strategy_id=row["strategy_id"])
    return row


def test_plan_create_approve_execute_notify_only():
    account = _account()
    strategy = _strategy(account)
    try:
        plan = plans.create(
            account["account_id"], note="test", execution_mode="notify_only"
        )
        assert plan["status"] == "planned"
        assert plan["strategy_id"] == strategy["strategy_id"]
        assert isinstance(plan["orders"], list)

        approved = plans.approve(plan["plan_id"])
        assert approved["status"] == "approved"

        result = plans.execute_plan(plan["plan_id"])
        assert result["executed"] is False
        assert plans.get(plan["plan_id"])["status"] == "executed"

        with pytest.raises(plans.PlanError):
            plans.cancel(plan["plan_id"])
    finally:
        service.delete_account(account["account_id"])
        strategy_service.delete_strategy(strategy["strategy_id"])


def test_plan_requires_approval():
    account = _account()
    strategy = _strategy(account)
    try:
        plan = plans.create(account["account_id"])
        with pytest.raises(plans.PlanError, match="approve"):
            plans.execute_plan(plan["plan_id"])
    finally:
        service.delete_account(account["account_id"])
        strategy_service.delete_strategy(strategy["strategy_id"])


def test_duplicate_plan_for_the_same_day_and_mode_is_rejected():
    account = _account()
    strategy = _strategy(account)
    try:
        plans.create(account["account_id"], execution_mode="notify_only")
        with pytest.raises(plans.PlanExists):
            plans.create(account["account_id"], execution_mode="notify_only")
    finally:
        service.delete_account(account["account_id"])
        strategy_service.delete_strategy(strategy["strategy_id"])


def test_plan_rejects_a_paused_account():
    account = _account()
    strategy = _strategy(account)
    try:
        service.update_account(account["account_id"], status="paused")
        with pytest.raises(plans.PlanError, match="paused"):
            plans.create(account["account_id"])
    finally:
        service.delete_account(account["account_id"])
        strategy_service.delete_strategy(strategy["strategy_id"])


def test_plan_list_reports_order_counts():
    account = _account()
    strategy = _strategy(account)
    try:
        plan = plans.create(account["account_id"], execution_mode="notify_only")
        row = plans.list_plans(account["account_id"])[0]
        assert row["order_count"] == len(plan["order_rows"])
        assert row["done_count"] == 0

        plans.approve(plan["plan_id"])
        plans.execute_plan(plan["plan_id"])
        row = plans.list_plans(account["account_id"])[0]
        assert row["done_count"] == row["order_count"]
        assert row["notified_count"] == row["order_count"]
    finally:
        service.delete_account(account["account_id"])
        strategy_service.delete_strategy(strategy["strategy_id"])


def test_plan_excludes_recomputed_signal_and_refuses_double_execute(monkeypatch):
    account = _account()
    strategy = _strategy(account)
    try:
        plan = plans.create(account["account_id"], execution_mode="paper")
        assert plan["order_rows"]
        plans.approve(plan["plan_id"])

        def _boom(*args, **kwargs):
            raise AssertionError("execute_plan must use the stored orders")

        monkeypatch.setattr(strategy_service, "compute_signal", _boom)
        result = plans.execute_plan(plan["plan_id"])
        assert result["executed"] is True
        assert plans.get(plan["plan_id"])["status"] == "executed"
        rows = plans.get(plan["plan_id"])["order_rows"]
        assert rows
        assert all(row["status"] in ("filled", "skipped") for row in rows)

        with pytest.raises(plans.PlanError):
            plans.execute_plan(plan["plan_id"])
    finally:
        service.delete_account(account["account_id"])
        strategy_service.delete_strategy(strategy["strategy_id"])


def test_paper_pending_plan_submits_orders():
    account = _account()
    strategy = _strategy(account)
    try:
        plan = plans.create(account["account_id"], execution_mode="paper_pending")
        plans.approve(plan["plan_id"])
        result = plans.execute_plan(plan["plan_id"])
        assert result["submitted"] is not None
        stored = plans.get(plan["plan_id"])
        assert stored["status"] == "submitted"
        assert stored["order_rows"]
        assert all(row["status"] == "submitted" for row in stored["order_rows"])
        pending = [
            order
            for order in service.list_orders(account["account_id"])
            if order["status"] == "pending"
        ]
        assert pending
    finally:
        service.delete_account(account["account_id"])
        strategy_service.delete_strategy(strategy["strategy_id"])


def test_reservations_round_trip():
    account = _account()
    try:
        row = reservations.upsert(account["account_id"], "600000.SH", 1000, "manual")
        assert row["reserved_qty"] == 1000
        assert reservations.reserved_qty(account["account_id"], "600000.SH") == 1000
        assert reservations.list_reservations(account["account_id"])
        assert reservations.delete(row["reservation_id"])
        assert reservations.reserved_qty(account["account_id"], "600000.SH") == 0
    finally:
        service.delete_account(account["account_id"])


def test_equity_snapshots_upsert():
    account = _account()
    try:
        snapshots.record(
            account["account_id"], "2026-01-02", equity=100.0, cash=100.0, market_value=0.0
        )
        snapshots.record(
            account["account_id"], "2026-01-02", equity=110.0, cash=110.0, market_value=0.0
        )
        points = snapshots.series(account["account_id"])
        assert len(points) == 1
        assert points[0]["equity"] == 110.0
    finally:
        service.delete_account(account["account_id"])
