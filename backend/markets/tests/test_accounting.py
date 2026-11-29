"""Shared portfolio accounting: cash, margin, shorts, multipliers."""

from __future__ import annotations

import pytest

from backend.markets import accounting
from backend.markets.rules import RuleSet, TradingRules


def cash_rules(**overrides) -> RuleSet:
    rules = TradingRules(market="us", symbol="AAA", lot_size=1, fractional=True, **overrides)
    return RuleSet(market="us", defaults=rules, overrides={})


def margin_rules() -> RuleSet:
    rules = TradingRules(
        market="futures",
        symbol="GC",
        lot_size=1,
        fractional=True,
        multiplier=100,
        margin_rate=0.1,
    )
    return RuleSet(market="futures", defaults=rules, overrides={})


def test_long_buy_and_mark_to_market():
    rs = cash_rules()
    fill = accounting.apply_fill(
        quantity=0, avg_cost=0, delta=10, price=10, fee=0, rules=rs.defaults
    )
    assert fill.quantity == 10 and fill.avg_cost == 10
    assert fill.cash_delta == pytest.approx(-100)
    summary = accounting.summarize({"AAA": 10}, {"AAA": 10}, -100, {"AAA": 12}, rs)
    assert summary.equity == pytest.approx(20)
    assert summary.market_value == pytest.approx(120)


def test_fees_enter_the_cost_basis():
    rs = cash_rules()
    fill = accounting.apply_fill(
        quantity=0, avg_cost=0, delta=10, price=10, fee=5, rules=rs.defaults
    )
    assert fill.avg_cost == pytest.approx(10.5)
    assert fill.cash_delta == pytest.approx(-105)


def test_partial_close_keeps_the_basis_and_realizes_pnl():
    rs = cash_rules()
    fill = accounting.apply_fill(
        quantity=10, avg_cost=10, delta=-4, price=12, fee=0, rules=rs.defaults
    )
    assert fill.quantity == 6 and fill.avg_cost == 10
    assert fill.realized_pnl == pytest.approx(8.0)
    assert fill.cash_delta == pytest.approx(48.0)
    assert fill.position_effect == "reduce"


def test_flip_realizes_the_old_leg_and_rebuilds_the_cost():
    rs = cash_rules()
    fill = accounting.apply_fill(
        quantity=10, avg_cost=10, delta=-15, price=12, fee=0, rules=rs.defaults
    )
    assert fill.quantity == -5 and fill.avg_cost == 12
    assert fill.realized_pnl == pytest.approx(20.0)
    assert fill.cash_delta == pytest.approx(180.0)
    assert fill.position_effect == "flip"


def test_short_open_marks_negative_and_posts_collateral():
    rs = cash_rules()
    opened = accounting.apply_fill(
        quantity=0, avg_cost=0, delta=-10, price=10, fee=0, rules=rs.defaults
    )
    assert opened.quantity == -10 and opened.cash_delta == pytest.approx(100)
    summary = accounting.summarize({"AAA": -10}, {"AAA": 10}, 100, {"AAA": 8}, rs)
    assert summary.equity == pytest.approx(20)
    assert summary.market_value == pytest.approx(-80)
    assert summary.short_collateral == pytest.approx(80)
    covered = accounting.apply_fill(
        quantity=-10, avg_cost=10, delta=10, price=8, fee=0, rules=rs.defaults
    )
    assert covered.quantity == 0
    assert covered.realized_pnl == pytest.approx(20)
    assert covered.cash_delta == pytest.approx(-80)


def test_multiplier_scales_notional_and_pnl():
    rs = margin_rules()
    fill = accounting.apply_fill(
        quantity=0, avg_cost=0, delta=2, price=2000, fee=0, rules=rs.defaults
    )
    assert fill.cash_delta == pytest.approx(0)
    summary = accounting.summarize({"GC": 2}, {"GC": 2000}, 1_000_000, {"GC": 2010}, rs)
    assert summary.equity == pytest.approx(1_002_000)
    assert summary.market_value == pytest.approx(0)
    assert summary.unrealized == pytest.approx(2_000)
    assert summary.margin_used == pytest.approx(40_200)
    assert summary.maintenance_margin == pytest.approx(40_200)
    assert not summary.margin_call


def test_margin_close_settles_cash_and_releases_margin():
    rs = margin_rules()
    fill = accounting.apply_fill(
        quantity=2, avg_cost=2000, delta=-2, price=2010, fee=0, rules=rs.defaults
    )
    assert fill.quantity == 0
    assert fill.realized_pnl == pytest.approx(2_000)
    assert fill.cash_delta == pytest.approx(2_000)
    assert fill.position_effect == "close"


def test_margin_call_when_equity_falls_below_maintenance():
    rs = margin_rules()
    summary = accounting.summarize({"GC": 2}, {"GC": 2000}, 30_000, {"GC": 1900}, rs)
    assert summary.equity == pytest.approx(10_000)
    assert summary.maintenance_margin == pytest.approx(38_000)
    assert summary.margin_call


def test_buying_power_and_admission():
    rs = margin_rules()
    summary = accounting.summarize({"GC": 1}, {"GC": 2000}, 100_000, {"GC": 2000}, rs)
    power = accounting.buying_power(summary, rs.defaults)
    assert power == pytest.approx((100_000 - 20_000) / 0.1)
    allowed, reason = accounting.can_increase(summary, rs.defaults, 500_000)
    assert allowed and reason == ""
    blocked, reason = accounting.can_increase(summary, rs.defaults, 5_000_000)
    assert not blocked and reason == "insufficient margin"


def test_affordable_quantity_respects_margin_and_commission():
    rs = margin_rules()
    quantity = accounting.affordable_quantity(
        1_000, 2000, rs.defaults, type("Cost", (), {"commission_bps": 0, "min_commission": 0})()
    )
    assert quantity == pytest.approx(0.05)  # 10,000 / (2,000 × 100)
