"""Tests for the trading module — account bookkeeping and paper-trading guards."""

from __future__ import annotations

from datetime import date

import pytest

from backend.markets import instruments, store
from backend.trading import brokers, runner, service


@pytest.fixture
def account():
    row = service.create_account("test-paper", initial_cash=100_000.0, max_positions=5)
    yield row
    service.delete_account(row["account_id"])


def test_create_and_read_account(account):
    fetched = service.get_account(account["account_id"])
    assert fetched["name"] == "test-paper"
    assert fetched["mode"] == "paper"
    assert fetched["cash"] == pytest.approx(100_000.0)
    assert fetched["status"] == "active"


@pytest.mark.market_integration
def test_concurrent_steps_keep_cash_non_negative():
    import uuid
    from concurrent.futures import ThreadPoolExecutor

    from backend.strategies import instances
    from backend.strategies import service as strategy_service
    from backend.strategies.spec import StrategySpec

    source = strategy_service.create_strategy(
        StrategySpec.from_dict(
            {
                "name": f"cc_src_{uuid.uuid4().hex[:8]}",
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
        source["strategy_id"], f"cc_inst_{uuid.uuid4().hex[:8]}", execution_mode="paper"
    )
    account = service.create_account(
        name=f"cc_acc_{uuid.uuid4().hex[:8]}",
        initial_cash=100_000.0,
        instance_id=instance["instance_id"],
        max_positions=5,
    )
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: runner.step(account["account_id"]), range(2)))
        assert len(results) == 2
        refreshed = service.get_account(account["account_id"])
        assert float(refreshed["cash"]) >= 0
        assert len(service.list_positions(account["account_id"])) <= 2
        assert int(refreshed["version"]) >= 2
    finally:
        service.delete_account(account["account_id"])
        instances.delete(instance["instance_id"])
        strategy_service.delete_strategy(source["strategy_id"])


def test_account_names_are_unique(account):
    with pytest.raises(service.TradingError):
        service.create_account("test-paper")


def test_account_lookup_by_name(account):
    assert service.get_account_by_name("test-paper")["account_id"] == account["account_id"]


def test_update_account_fields(account):
    updated = service.update_account(account["account_id"], max_positions=3, status="paused")
    assert updated["max_positions"] == 3
    assert updated["status"] == "paused"
    # Unknown fields are ignored rather than written into SQL.
    ignored = service.update_account(account["account_id"], broker="evil")
    assert ignored["broker"] == "default"


def test_positions_upsert_and_remove(account):
    account_id = account["account_id"]
    service.set_position(account_id, "cn_a", "600000.SH", 1000, 10.5, 11.0)
    positions = service.list_positions(account_id)
    assert len(positions) == 1
    assert positions[0]["shares"] == 1000

    service.set_position(account_id, "cn_a", "600000.SH", 1500, 10.6, 11.2)
    positions = service.list_positions(account_id)
    assert positions[0]["shares"] == 1500
    assert float(positions[0]["avg_cost"]) == pytest.approx(10.6)

    service.remove_position(account_id, "cn_a", "600000.SH")
    assert service.list_positions(account_id) == []


def test_orders_and_audit_are_recorded(account):
    account_id = account["account_id"]
    order_id = service.create_order(
        account_id,
        strategy_id="",
        market="cn_a",
        trade_date=__import__("datetime").date(2026, 1, 5),
        symbol="600000.SH",
        side="buy",
        shares=100,
        price=10.0,
        cost=5.0,
    )
    orders = service.list_orders(account_id)
    assert orders[0]["order_id"] == order_id
    assert orders[0]["status"] == "filled"

    service.audit(account_id, "note", {"why": "test"})
    entries = service.list_audit(account_id)
    assert entries[0]["action"] == "note"
    assert entries[0]["detail"] == {"why": "test"}


def test_delete_account_cascades(account):
    account_id = account["account_id"]
    service.set_position(account_id, "cn_a", "600000.SH", 100, 10.0, 10.0)
    assert service.delete_account(account_id)
    assert service.get_account(account_id) is None
    assert service.list_positions(account_id) == []


# ── runner guards (no market access needed) ─────────────────────────────


def test_step_requires_a_strategy(account):
    with pytest.raises(runner.TradingError, match="no strategy"):
        runner.step(account["account_id"])


def test_step_requires_an_active_account(account):
    service.update_account(account["account_id"], status="paused", strategy_id="st-unknown")
    with pytest.raises(runner.TradingError, match="paused"):
        runner.step(account["account_id"])


def test_step_rejects_unknown_account():
    with pytest.raises(runner.TradingError, match="unknown account"):
        runner.step("acc-does-not-exist")


def test_account_snapshot_values_numeric_positions(monkeypatch):
    from backend.markets import quotes

    monkeypatch.setattr(quotes, "snapshot", lambda *args, **kwargs: {})
    monkeypatch.setattr(quotes, "snapshot_for", lambda *args, **kwargs: {})
    account = service.create_account("us-snapshot", initial_cash=50_000.0, market="us")
    try:
        instruments.upsert_instruments([{"market": "us", "symbol": "AAPL", "name": "Apple"}])
        store.upsert_bars(
            [
                {
                    "market": "us",
                    "symbol": "AAPL",
                    "interval": "1d",
                    "ts": date(2026, 1, 5),
                    "close": 150.0,
                    "raw_close": 150.0,
                }
            ]
        )
        service.set_position(account["account_id"], "us", "AAPL", 10, 100.0, 100.0)
        snapshot = runner.account_snapshot(service.get_account(account["account_id"]))
        assert snapshot["market_value"] == pytest.approx(1500.0)
        assert snapshot["equity"] == pytest.approx(51_500.0)
    finally:
        service.delete_account(account["account_id"])


def test_account_cannot_hijack_an_instance():
    import uuid

    from backend.strategies import instances
    from backend.strategies import service as strategy_service
    from backend.strategies.spec import StrategySpec

    source = strategy_service.create_strategy(
        StrategySpec.from_dict(
            {
                "name": f"own_src_{uuid.uuid4().hex[:8]}",
                "expression": "Mean($close, 5)",
                "market": "cn_a",
                "universe": "stocks",
            }
        )
    )
    instance = instances.create(
        source["strategy_id"], f"own_inst_{uuid.uuid4().hex[:8]}", execution_mode="paper"
    )
    first = service.create_account(
        name=f"own_a_{uuid.uuid4().hex[:8]}",
        instance_id=instance["instance_id"],
        initial_cash=10_000.0,
    )
    try:
        with pytest.raises(service.TradingError, match="already attached"):
            service.create_account(
                name=f"own_b_{uuid.uuid4().hex[:8]}",
                instance_id=instance["instance_id"],
                initial_cash=10_000.0,
            )
        assert instances.get(instance["instance_id"])["account_id"] == first["account_id"]
    finally:
        service.delete_account(first["account_id"])
        instances.delete(instance["instance_id"])
        strategy_service.delete_strategy(source["strategy_id"])


def test_delete_account_detaches_instance_and_clears_history():
    import uuid

    from backend.core.db import execute_one
    from backend.strategies import instances
    from backend.strategies import service as strategy_service
    from backend.strategies.spec import StrategySpec

    source = strategy_service.create_strategy(
        StrategySpec.from_dict(
            {
                "name": f"del_src_{uuid.uuid4().hex[:8]}",
                "expression": "Mean($close, 5)",
                "market": "cn_a",
                "universe": "stocks",
            }
        )
    )
    instance = instances.create(
        source["strategy_id"], f"del_inst_{uuid.uuid4().hex[:8]}", execution_mode="paper"
    )
    account = service.create_account(
        name=f"del_acc_{uuid.uuid4().hex[:8]}",
        instance_id=instance["instance_id"],
        initial_cash=10_000.0,
    )
    account_id = account["account_id"]
    service.set_position(account_id, "cn_a", "600000.SH", 100, 10.0, 10.0)
    service.audit(account_id, "note", {"why": "delete test"})
    try:
        assert service.delete_account(account_id)
        assert instances.get(instance["instance_id"])["account_id"] == ""
        assert (
            execute_one(
                "SELECT 1 AS ok FROM trade_audit WHERE account_id=%s LIMIT 1", (account_id,)
            )
            is None
        )
        assert service.list_positions(account_id) == []
    finally:
        instances.delete(instance["instance_id"])
        strategy_service.delete_strategy(source["strategy_id"])


def test_fleet_summary_reports_fleet_counts(account):
    from backend.trading import overview

    data = overview.fleet()
    assert data["totals"]["accounts"] >= 1
    assert data["totals"]["cash"] >= 100_000.0
    assert data["totals"]["instances"] >= 0
    assert isinstance(data["exceptions"], list)
    assert isinstance(data["instances"], list)


def test_fleet_mode_separates_paper_and_live(account):
    from backend.trading import overview

    paper = overview.fleet("paper")
    live = overview.fleet("live")
    assert paper["totals"]["accounts"] >= 1
    assert live["totals"]["accounts"] == 0


def test_live_account_is_configured_but_not_executable_without_an_adapter():
    connection = brokers.create_broker(
        "Exness live",
        broker="exness",
        market="forex",
        environment="live",
        credential_env="EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID",
    )
    account = service.create_account(
        "test-live", market="forex", broker_id=connection["broker_id"]
    )
    try:
        fetched = service.get_account(account["account_id"])
        assert fetched["mode"] == "live"
        assert fetched["environment"] == "live"
        assert fetched["executable"] is False
        assert float(fetched["cash"]) == 0.0
    finally:
        service.delete_account(account["account_id"])
        brokers.delete_broker(connection["broker_id"])


def test_repointing_an_account_with_positions_is_rejected(account):
    other = brokers.create_broker("Paper Alt", broker="paper", environment="paper")
    try:
        service.set_position(account["account_id"], "cn_a", "600000.SH", 100, 10.0, 10.0)
        with pytest.raises(service.TradingError, match="cannot change the broker connection"):
            service.update_account(account["account_id"], broker_id=other["broker_id"])
    finally:
        service.remove_position(account["account_id"], "cn_a", "600000.SH")
        brokers.delete_broker(other["broker_id"])
