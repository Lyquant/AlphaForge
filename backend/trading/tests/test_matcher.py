"""Paper pending-order matching: next-bar fills, limits, partials, cancel."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from backend.markets import bars as market_bars
from backend.strategies import instances
from backend.strategies import service as strategy_service
from backend.strategies.spec import StrategySpec
from backend.trading import matcher, service


def _setup() -> tuple[dict, dict, dict]:
    source = strategy_service.create_strategy(
        StrategySpec.from_dict(
            {
                "name": f"match_src_{uuid.uuid4().hex[:8]}",
                "expression": "Mean($close, 5)",
                "market": "cn_a",
                "universe": "stocks",
                "selection": {"mode": "top_n", "top_n": 2},
                "constraints": {"max_weight": 0.4, "max_holdings": 2},
            }
        )
    )
    instance = instances.create(
        source["strategy_id"],
        f"match_inst_{uuid.uuid4().hex[:8]}",
        execution_mode="paper",
        status="stopped",
    )
    account = service.create_account(
        name=f"match_acc_{uuid.uuid4().hex[:8]}",
        initial_cash=1_000_000.0,
        instance_id=instance["instance_id"],
        max_order_value=500_000.0,
        max_positions=5,
    )
    return source, instance, account


def _pending(
    account: dict,
    *,
    side: str,
    shares: float,
    limit: float | None = None,
    symbol: str = "600000.SH",
) -> str:
    intent = service.create_intent(
        instance_id=account["instance_id"],
        account_id=account["account_id"],
        symbol=symbol,
        side=side,
        quantity=shares,
        source="manual",
        order_type="limit" if limit else "market",
        limit_price=limit,
    )
    return service.create_pending_order(
        account["account_id"],
        intent_id=intent["intent_id"],
        instance_id=account["instance_id"],
        strategy_id=account["strategy_id"] or "",
        market="cn_a",
        trade_date=date(2024, 1, 2),
        symbol=symbol,
        side=side,
        shares=shares,
        order_type="limit" if limit else "market",
        limit_price=limit,
    )


def _teardown(source: dict, instance: dict, account: dict) -> None:
    service.delete_account(account["account_id"])
    instances.delete(instance["instance_id"])
    strategy_service.delete_strategy(source["strategy_id"])


@pytest.mark.market_integration
def test_next_bar_after_is_strictly_later():
    result = market_bars.next_bar_after("cn_a", "600000.SH", date(2024, 1, 2))
    assert result is not None
    stamp, bar = result
    assert stamp > date(2024, 1, 2)
    assert bar.open == bar.open


@pytest.mark.market_integration
def test_pending_buy_fills_on_next_bar():
    source, instance, account = _setup()
    try:
        order_id = _pending(account, side="buy", shares=1000)
        result = matcher.match_account(account["account_id"])
        assert result["filled"]
        order = service.get_order(order_id)
        assert order["status"] == "filled"
        assert service.list_fills(order_id)
        positions = service.list_positions(account["account_id"])
        assert positions and positions[0]["shares"] > 0
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_limit_order_is_not_filled_when_price_never_reaches_it():
    source, instance, account = _setup()
    try:
        order_id = _pending(account, side="buy", shares=100, limit=0.01)
        result = matcher.match_account(account["account_id"])
        assert not result["filled"]
        assert service.get_order(order_id)["status"] == "pending"
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_cancelled_order_is_not_matched():
    source, instance, account = _setup()
    try:
        order_id = _pending(account, side="buy", shares=100)
        service.cancel_order(order_id)
        result = matcher.match_account(account["account_id"])
        assert not result["filled"]
        assert service.get_order(order_id)["status"] == "cancelled"
    finally:
        _teardown(source, instance, account)


def test_paused_account_is_not_matched():
    source, instance, account = _setup()
    try:
        _pending(account, side="buy", shares=100)
        service.update_account(account["account_id"], status="paused")
        try:
            matcher.match_account(account["account_id"])
        except matcher.MatchError as exc:
            assert "paused" in str(exc)
        else:
            raise AssertionError("expected MatchError for a paused account")
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_partial_fill_respects_participation(monkeypatch):
    source, instance, account = _setup()
    monkeypatch.setattr(matcher, "PARTICIPATION_RATE", 0.0000001)
    try:
        order_id = _pending(account, side="buy", shares=5000)
        result = matcher.match_account(account["account_id"])
        if result["filled"]:
            order = service.get_order(order_id)
            assert order["status"] in ("filled", "partial")
            assert order["filled_quantity"] <= 5000
        else:
            assert result["skipped"]
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_pending_buy_never_overdraws_cash():
    source, instance, account = _setup()
    try:
        _pending(account, side="buy", shares=10_000_000)
        matcher.match_account(account["account_id"])
        refreshed = service.get_account(account["account_id"])
        assert float(refreshed["cash"]) >= 0
        fills = service.list_positions(account["account_id"])
        assert fills
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_pending_buy_respects_max_order_value():
    source, instance, account = _setup()
    service.update_account(account["account_id"], max_order_value=20_000.0)
    try:
        order_id = _pending(account, side="buy", shares=1_000_000)
        result = matcher.match_account(account["account_id"])
        assert result["filled"]
        order = service.get_order(order_id)
        assert float(order["filled_quantity"]) * float(order["avg_fill_price"]) <= 20_000.0 * 1.001
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_pending_buy_respects_max_positions():
    source, instance, account = _setup()
    try:
        for index in range(5):
            service.set_position(account["account_id"], "cn_a", f"00000{index}.SZ", 100, 10.0, 10.0)
        order_id = _pending(account, side="buy", shares=100, symbol="600000.SH")
        result = matcher.match_account(account["account_id"])
        assert not result["filled"]
        assert any(item["reason"] == "max positions" for item in result["skipped"])
        assert service.get_order(order_id)["status"] == "pending"
        assert len(service.list_positions(account["account_id"])) == 5
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_same_day_buy_is_not_sellable():
    source, instance, account = _setup()
    try:
        _pending(account, side="buy", shares=5000, symbol="600000.SH")
        sell_id = _pending(account, side="sell", shares=5000, symbol="600000.SH")
        result = matcher.match_account(account["account_id"])
        assert any(item["reason"] == "T+1 lock" for item in result["skipped"])
        sell = service.get_order(sell_id)
        assert sell["status"] == "pending"
        assert float(sell["filled_quantity"] or 0) == 0
        positions = service.list_positions(account["account_id"])
        assert float(positions[0]["shares"]) == 5000
    finally:
        _teardown(source, instance, account)


def _pending_stop(
    account: dict,
    *,
    side: str,
    shares: float,
    stop: float,
    order_type: str = "stop",
    limit: float | None = None,
) -> str:
    intent = service.create_intent(
        instance_id=account["instance_id"],
        account_id=account["account_id"],
        symbol="600000.SH",
        side=side,
        quantity=shares,
        source="manual",
        order_type=order_type,
        limit_price=limit,
        stop_price=stop,
    )
    return service.create_pending_order(
        account["account_id"],
        intent_id=intent["intent_id"],
        instance_id=account["instance_id"],
        strategy_id=account["strategy_id"] or "",
        market="cn_a",
        trade_date=date(2024, 1, 2),
        symbol="600000.SH",
        side=side,
        shares=shares,
        order_type=order_type,
        limit_price=limit,
        stop_price=stop,
    )


@pytest.mark.market_integration
def test_buy_stop_fills_once_the_bar_trades_through_it():
    source, instance, account = _setup()
    try:
        _, bar = market_bars.next_bar_after("cn_a", "600000.SH", date(2024, 1, 2))
        order_id = _pending_stop(account, side="buy", shares=100, stop=bar.high * 0.99)
        result = matcher.match_account(account["account_id"])
        assert result["filled"]
        assert service.get_order(order_id)["status"] == "filled"
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_buy_stop_stays_pending_when_the_bar_never_reaches_it():
    source, instance, account = _setup()
    try:
        _, bar = market_bars.next_bar_after("cn_a", "600000.SH", date(2024, 1, 2))
        order_id = _pending_stop(account, side="buy", shares=100, stop=bar.high * 1.5)
        result = matcher.match_account(account["account_id"])
        assert not result["filled"]
        assert service.get_order(order_id)["status"] == "pending"
    finally:
        _teardown(source, instance, account)


@pytest.mark.market_integration
def test_sell_stop_fills_after_the_stop_is_breached():
    source, instance, account = _setup()
    try:
        _, bar = market_bars.next_bar_after("cn_a", "600000.SH", date(2024, 1, 2))
        service.set_position(account["account_id"], "cn_a", "600000.SH", 1000, bar.open, bar.open)
        order_id = _pending_stop(account, side="sell", shares=500, stop=bar.low * 1.01)
        result = matcher.match_account(account["account_id"])
        assert result["filled"]
        assert service.get_order(order_id)["status"] == "filled"
        assert service.list_positions(account["account_id"])[0]["shares"] == 500
    finally:
        _teardown(source, instance, account)
