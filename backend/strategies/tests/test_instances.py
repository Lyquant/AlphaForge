"""Strategy instances pin a source version and carry execution scope."""

from __future__ import annotations

import uuid

import pytest

from backend.strategies import instances, service, versions
from backend.strategies.spec import StrategySpec

CODE_V1 = """
def initialize(context):
    context.set_universe(["600000.SH"])
    context.set_warmup(5)

def handle_data(context, data):
    order_target_percent("600000.SH", 0.5, reason="v1")
"""

CODE_V2 = CODE_V1.replace("0.5", "0.4").replace("v1", "v2")


def _source(name: str, code: str) -> dict:
    return service.create_strategy(
        StrategySpec.from_dict(
            {"name": name, "engine": "code", "code": code, "market": "cn_a", "interval": "1d"}
        )
    )


def test_instance_pins_the_source_version():
    name = f"inst_src_{uuid.uuid4().hex[:8]}"
    source = _source(name, CODE_V1)
    try:
        instance = instances.create(
            source["strategy_id"], f"{name} paper", execution_mode="paper", status="stopped"
        )
        try:
            assert instance["source_version"] == 1
            assert instance["status"] == "stopped"

            service.update_strategy(source["strategy_id"], _source_spec(name, CODE_V2))
            assert versions.latest_version(source["strategy_id"])["version"] == 2

            spec, version = instances.resolve_spec(instance["instance_id"])
            assert version == 1
            assert "0.5" in spec.code
            assert "v1" in spec.code

            instances.set_status(instance["instance_id"], "paused")
            assert instances.get(instance["instance_id"])["status"] == "paused"
        finally:
            instances.delete(instance["instance_id"])
    finally:
        service.delete_strategy(source["strategy_id"])


def test_instance_runs_the_pinned_spec_and_applies_sweep_overrides():
    name = f"inst_src_{uuid.uuid4().hex[:8]}"
    source = _source(name, CODE_V1)
    try:
        changed = _source_spec(name, CODE_V1)
        changed.rebalance = "monthly"
        changed.constraints.max_holdings = 7
        service.update_strategy(source["strategy_id"], changed)

        instance = instances.create(
            source["strategy_id"],
            f"{name} pinned",
            execution_mode="paper",
            status="stopped",
            source_version=1,
            config={"deployed_from_run": "bt-x", "overrides": {"params.signal": 9}},
        )
        try:
            spec, version = instances.resolve_spec(instance["instance_id"])
            assert version == 1
            assert spec.rebalance == "weekly"
            assert spec.constraints.max_holdings == 50
            assert spec.params["signal"] == 9
        finally:
            instances.delete(instance["instance_id"])
    finally:
        service.delete_strategy(source["strategy_id"])


def _source_spec(name: str, code: str) -> StrategySpec:
    return StrategySpec.from_dict(
        {"name": name, "engine": "code", "code": code, "market": "cn_a", "interval": "1d"}
    )


def test_paper_instance_cannot_start_without_an_account():
    name = f"inst_src_{uuid.uuid4().hex[:8]}"
    source = _source(name, CODE_V1)
    try:
        with pytest.raises(instances.InstanceError):
            instances.create(
                source["strategy_id"], f"{name} bad", execution_mode="paper", status="running"
            )
        instance = instances.create(
            source["strategy_id"], f"{name} ok", execution_mode="paper", status="stopped"
        )
        try:
            with pytest.raises(instances.InstanceError):
                instances.set_status(instance["instance_id"], "running")
            assert instances.get(instance["instance_id"])["status"] == "stopped"
        finally:
            instances.delete(instance["instance_id"])
    finally:
        service.delete_strategy(source["strategy_id"])


def test_instance_rejects_unknown_source_version():
    name = f"inst_src_{uuid.uuid4().hex[:8]}"
    source = _source(name, CODE_V1)
    try:
        try:
            instances.create(source["strategy_id"], f"{name} bad", source_version=99)
        except instances.InstanceError:
            pass
        else:
            raise AssertionError("expected InstanceError")
    finally:
        service.delete_strategy(source["strategy_id"])


def test_instance_and_account_ownership_is_two_sided():
    from backend.trading import service as trading_service

    name = f"inst_src_{uuid.uuid4().hex[:8]}"
    source = _source(name, CODE_V1)
    account = trading_service.create_account(
        name=f"inst_acc_{uuid.uuid4().hex[:8]}", initial_cash=10_000.0
    )
    try:
        instance = instances.create(
            source["strategy_id"],
            f"{name} bound",
            execution_mode="paper",
            account_id=account["account_id"],
        )
        assert instance["account_id"] == account["account_id"]
        assert (
            trading_service.get_account(account["account_id"])["instance_id"]
            == instance["instance_id"]
        )
        with pytest.raises(instances.InstanceError, match="already attached"):
            instances.create(
                source["strategy_id"],
                f"{name} second",
                execution_mode="paper",
                account_id=account["account_id"],
            )
        instances.delete(instance["instance_id"])
    finally:
        trading_service.delete_account(account["account_id"])
        service.delete_strategy(source["strategy_id"])
