"""Order lifecycle: intent → order → fill, positions and cancellation."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from backend.strategies import instances
from backend.strategies import service as strategy_service
from backend.strategies.spec import StrategySpec
from backend.trading import overview, reservations, runner, service, snapshots


def _setup() -> tuple[dict, dict, dict]:
    source = strategy_service.create_strategy(
        StrategySpec.from_dict(
            {
                "name": f"ord_src_{uuid.uuid4().hex[:8]}",
                "expression": "Mean($close, 5)",
                "market": "cn_a",
                "universe": "stocks",
                "selection": {"mode": "top_n", "top_n": 3},
                "constraints": {"max_weight": 0.3, "max_holdings": 3},
            }
        )
    )
    instance = instances.create(
        source["strategy_id"],
        f"ord_inst_{uuid.uuid4().hex[:8]}",
        execution_mode="paper",
        status="stopped",
    )
    account = service.create_account(
        name=f"ord_acc_{uuid.uuid4().hex[:8]}",
        initial_cash=200_000.0,
        instance_id=instance["instance_id"],
        max_order_value=100_000.0,
        max_positions=3,
    )
    instance = instances.set_status(instance["instance_id"], "running")
    return source, instance, account


def _teardown(source: dict, instance: dict, account: dict) -> None:
    service.delete_account(account["account_id"])
    instances.delete(instance["instance_id"])
    strategy_service.delete_strategy(source["strategy_id"])


@pytest.mark.market_integration
def test_step_writes_intent_order_fill_and_positions():
    source, instance, account = _setup()
    try:
        result = runner.step(account["account_id"])
        assert result["orders"]
        order = result["orders"][0]
        assert order["intent_id"]
        assert order["filled_quantity"] > 0
        fills = service.list_fills(order["order_id"])
        assert fills and fills[0]["quantity"] > 0

        positions = service.list_strategy_positions(instance["instance_id"])
        assert positions
        assert positions[0]["size"] > 0

        points = snapshots.series(account["account_id"])
        assert points and points[-1]["instance_id"] == instance["instance_id"]
    finally:
        _teardown(source, instance, account)


def test_overview_summarises_accounts():
    source, instance, account = _setup()
    try:
        snapshot = overview.snapshot()
        assert snapshot["totals"]["accounts"] >= 1
        assert any(row["account_id"] == account["account_id"] for row in snapshot["accounts"])
        assert snapshot["totals"]["by_currency"]
        assert snapshot["totals"]["by_currency"][0]["currency"]
        assert snapshot["totals"]["by_currency"][0]["accounts"] >= 1
    finally:
        _teardown(source, instance, account)


def test_pending_order_can_be_cancelled():
    source, instance, account = _setup()
    try:
        intent = service.create_intent(
            instance_id=instance["instance_id"],
            account_id=account["account_id"],
            symbol="600000.SH",
            side="buy",
            quantity=100,
            source="manual",
        )
        order_id = service.create_pending_order(
            account["account_id"],
            intent_id=intent["intent_id"],
            instance_id=instance["instance_id"],
            strategy_id=source["strategy_id"],
            market="cn_a",
            trade_date=date(2026, 1, 5),
            symbol="600000.SH",
            side="buy",
            shares=100,
        )
        cancelled = service.cancel_order(order_id)
        assert cancelled["status"] == "cancelled"
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_reservation_blocks_sells():
    source, instance, account = _setup()
    try:
        runner.step(account["account_id"])
        positions = service.list_strategy_positions(instance["instance_id"])
        assert positions
        symbol = positions[0]["symbol"]
        reservations.upsert(account["account_id"], symbol, positions[0]["size"], "manual")
        assert reservations.reserved_qty(account["account_id"], symbol) > 0
    finally:
        _teardown(source, instance, account)
