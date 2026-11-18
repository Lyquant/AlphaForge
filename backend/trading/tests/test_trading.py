"""Tests for the trading module — account bookkeeping and paper-trading guards."""

from __future__ import annotations

from datetime import date

import pytest

from backend.markets import instruments, store
from backend.trading import runner, service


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
    assert ignored["broker"] == "paper"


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


def test_account_snapshot_values_numeric_positions():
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
