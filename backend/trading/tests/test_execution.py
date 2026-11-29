"""Paper-side order construction without a database."""

from __future__ import annotations

from dataclasses import replace

import pytest

from backend.markets.rules import RuleSet, TradingRules, pure_ruleset
from backend.strategies.spec import CostModel
from backend.trading import execution


class Bar:
    def __init__(self, close, *, pre_close=None, suspended=False, limit_up=False, limit_down=False):
        self.close = close
        self.pre_close = pre_close if pre_close is not None else close
        self.suspended = suspended
        self.limit_up = limit_up
        self.limit_down = limit_down


def _ruleset(market="us", symbols=("AAA", "BBB"), **overrides) -> RuleSet:
    base = pure_ruleset(market, symbols)
    return RuleSet(
        market=market,
        defaults=base.defaults,
        overrides={symbol: replace(base.for_symbol(symbol), **overrides) for symbol in symbols},
    )


def _costs() -> CostModel:
    return CostModel(commission_bps=0, min_commission=0, stamp_duty_bps=0, slippage_bps=0)


def test_split_flip_separates_close_and_open():
    assert execution.split_flip(100, -40) == [(-100, "close"), (-40, "open")]
    assert execution.split_flip(-100, 40) == [(100, "close"), (40, "open")]
    assert execution.split_flip(100, 40) == [(-60, "reduce")]
    assert execution.split_flip(0, 40) == [(40, "open")]
    assert execution.split_flip(40, 100) == [(60, "add")]


def test_build_orders_sizes_from_equity_and_price():
    ruleset = _ruleset("us", lot_size=1, fractional=True)
    positions = {}
    orders, equity = execution.build_orders(
        target={"AAA": 0.5},
        bars={"AAA": Bar(10.0)},
        ruleset=ruleset,
        positions=positions,
        cash=100_000.0,
        prices={"AAA": 10.0},
        cost_model=_costs(),
        allow_short=False,
        max_positions=10,
        max_order_value=0.0,
    )
    assert equity == pytest.approx(100_000.0)
    assert orders[0]["side"] == "buy"
    assert orders[0]["shares"] == pytest.approx(5_000.0)


def test_build_orders_respects_short_permission_and_lot():
    ruleset = _ruleset("us", lot_size=100, fractional=False, shortable=False)
    blocked, _ = execution.build_orders(
        target={"AAA": -0.5},
        bars={"AAA": Bar(10.0)},
        ruleset=ruleset,
        positions={},
        cash=100_000.0,
        prices={"AAA": 10.0},
        cost_model=_costs(),
        allow_short=True,
        max_positions=10,
        max_order_value=0.0,
    )
    assert blocked == []

    ruleset = _ruleset("us", lot_size=100, fractional=False, shortable=True)
    orders, _ = execution.build_orders(
        target={"AAA": -0.5},
        bars={"AAA": Bar(10.0)},
        ruleset=ruleset,
        positions={},
        cash=100_000.0,
        prices={"AAA": 10.0},
        cost_model=_costs(),
        allow_short=True,
        max_positions=10,
        max_order_value=0.0,
    )
    assert orders[0]["side"] == "sell"
    assert orders[0]["shares"] == pytest.approx(5_000.0)
    assert orders[0]["position_effect"] == "open"


def test_build_orders_uses_the_contract_multiplier():
    ruleset = _ruleset(
        "futures",
        symbols=("GC",),
        lot_size=1,
        fractional=True,
        multiplier=100,
        margin_rate=0.1,
    )
    orders, _ = execution.build_orders(
        target={"GC": 1.0},
        bars={"GC": Bar(2000.0)},
        ruleset=ruleset,
        positions={},
        cash=1_000_000.0,
        prices={"GC": 2000.0},
        cost_model=_costs(),
        allow_short=False,
        max_positions=10,
        max_order_value=0.0,
    )
    assert orders[0]["shares"] == pytest.approx(5.0)
    assert orders[0]["multiplier"] == pytest.approx(100.0)


def test_build_orders_applies_max_order_value_and_reservations():
    ruleset = _ruleset("us", lot_size=1, fractional=True)
    orders, _ = execution.build_orders(
        target={"AAA": 0.0},
        bars={"AAA": Bar(10.0)},
        ruleset=ruleset,
        positions={"AAA": {"symbol": "AAA", "shares": 5_000.0, "avg_cost": 10.0}},
        cash=0.0,
        prices={"AAA": 10.0},
        cost_model=_costs(),
        allow_short=False,
        max_positions=10,
        max_order_value=20_000.0,
        reserved_qty=lambda symbol: 1_000.0,
        t_plus_one_locked={"AAA": 500.0},
    )
    # 5,000 - 1,000 reserved - 500 same-day buys = 3,500; the value cap is 2,000.
    assert orders[0]["side"] == "sell"
    assert orders[0]["shares"] == pytest.approx(2_000.0)


def test_limit_blocked_uses_flags_and_the_derived_band():
    rules = TradingRules(market="us", symbol="AAA", price_limit_pct=0.10, tick_size=0.01)
    assert execution.limit_blocked(rules, Bar(11.5, pre_close=10.0), "buy", 11.5) == "limit up"
    assert execution.limit_blocked(rules, Bar(9.5, pre_close=10.0), "sell", 9.5) == ""
    assert execution.limit_blocked(rules, Bar(9.0, pre_close=10.0), "sell", 9.0) == "limit down"
    assert execution.limit_blocked(rules, Bar(11.0, pre_close=10.0), "buy", 11.0) == "limit up"
    assert execution.limit_blocked(rules, Bar(10.0, suspended=True), "buy", 10.0) == "suspended"
