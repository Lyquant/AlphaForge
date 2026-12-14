"""Portfolio plans across accounts and the broker adapter boundary."""

from __future__ import annotations

import uuid

import pytest

from backend.strategies import instances
from backend.strategies import service as strategy_service
from backend.strategies.spec import StrategySpec
from backend.trading import portfolio_plans, service
from backend.trading.adapters import BrokerAdapterError, PaperAdapter, adapter_for, describe_broker


def _source() -> dict:
    return strategy_service.create_strategy(
        StrategySpec.from_dict(
            {
                "name": f"pp_src_{uuid.uuid4().hex[:8]}",
                "expression": "Mean($close, 5)",
                "market": "cn_a",
                "universe": "stocks",
                "selection": {"mode": "top_n", "top_n": 2},
                "constraints": {"max_weight": 0.4, "max_holdings": 2},
            }
        )
    )


def _account(source: dict, suffix: str) -> tuple[dict, dict]:
    instance = instances.create(
        source["strategy_id"],
        f"pp_inst_{suffix}_{uuid.uuid4().hex[:6]}",
        execution_mode="paper",
        status="stopped",
    )
    account = service.create_account(
        name=f"pp_acc_{suffix}_{uuid.uuid4().hex[:6]}",
        initial_cash=200_000.0,
        instance_id=instance["instance_id"],
        max_order_value=100_000.0,
        max_positions=2,
    )
    return instance, account


@pytest.mark.market_integration
def test_portfolio_plan_across_accounts():
    source = _source()
    inst_a, acc_a = _account(source, "a")
    inst_b, acc_b = _account(source, "b")
    try:
        plan = portfolio_plans.create(
            "two accounts",
            [acc_a["account_id"], acc_b["account_id"]],
            execution_mode="notify_only",
        )
        assert len(plan["legs"]) == 2
        assert all(leg["status"] == "planned" for leg in plan["legs"])

        approved = portfolio_plans.approve(plan["portfolio_plan_id"])
        assert approved["status"] == "approved"
        assert all(leg["status"] == "approved" for leg in approved["legs"])

        executed = portfolio_plans.execute_plan(plan["portfolio_plan_id"])
        assert executed["status"] == "executed"
        assert all(leg["status"] == "executed" for leg in executed["legs"])
    finally:
        service.delete_account(acc_a["account_id"])
        service.delete_account(acc_b["account_id"])
        instances.delete(inst_a["instance_id"])
        instances.delete(inst_b["instance_id"])
        strategy_service.delete_strategy(source["strategy_id"])


@pytest.mark.market_integration
def test_portfolio_plan_can_be_cancelled():
    source = _source()
    inst, account = _account(source, "c")
    try:
        plan = portfolio_plans.create("cancel me", [account["account_id"]])
        cancelled = portfolio_plans.cancel(plan["portfolio_plan_id"])
        assert cancelled["status"] == "cancelled"
        assert cancelled["legs"][0]["status"] == "cancelled"
    finally:
        service.delete_account(account["account_id"])
        instances.delete(inst["instance_id"])
        strategy_service.delete_strategy(source["strategy_id"])


def test_broker_adapter_boundary_is_explicit():
    assert isinstance(adapter_for({"mode": "paper", "broker_id": ""}), PaperAdapter)
    with pytest.raises(BrokerAdapterError):
        adapter_for({"mode": "live", "broker_id": "citic"})
    capabilities = describe_broker({"broker": "citic", "mode": "live"})
    assert capabilities["installed"] is False
    assert capabilities["live"] is True
    assert describe_broker({"broker": "paper", "mode": "paper"})["installed"] is True
