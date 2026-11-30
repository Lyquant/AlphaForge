"""Per-instrument rule resolution."""

from __future__ import annotations

import pytest

from backend.markets import rules


def test_market_defaults_follow_the_market_spec():
    cn = rules.market_defaults("cn_a", "600000.SH")
    assert cn.lot_size == 100 and cn.t_plus_one and cn.price_limit_pct == 0.10
    assert rules.market_defaults("cn_a", "300750.SZ").price_limit_pct == 0.20
    assert rules.market_defaults("cn_a", "830799.BJ").price_limit_pct == 0.30
    us = rules.market_defaults("us", "AAPL")
    assert us.lot_size == 1 and us.price_limit_pct is None and not us.t_plus_one


def test_pure_ruleset_resolves_per_symbol_and_falls_back():
    rs = rules.pure_ruleset("cn_a", ["600000.SH", "300750.SZ"])
    assert rs.for_symbol("600000.SH").price_limit_pct == 0.10
    assert rs.for_symbol("300750.SZ").price_limit_pct == 0.20
    assert rs.for_symbol("999999.SH").lot_size == 100


def test_lot_rounding_and_fractional_markets():
    cn = rules.market_defaults("cn_a", "600000.SH")
    assert cn.round_qty(1234) == 1200
    assert cn.floor_qty(1234) == 1200
    crypto = rules.market_defaults("crypto", "BTC/USDT")
    assert crypto.fractional
    assert crypto.round_qty(0.123456789) == 0.123457


def test_tick_rounding_happens_in_raw_price_space():
    r = rules.TradingRules(market="us", symbol="AAPL", tick_size=0.01)
    assert r.round_price(10.004) == pytest.approx(10.0)
    assert r.round_price(5.003, factor=0.5) == pytest.approx(5.005)


def test_adjusted_lot_rounding_keeps_a_real_raw_lot():
    r = rules.TradingRules(market="cn_a", symbol="600000.SH", lot_size=100)
    rounded = r.round_adjusted_qty(155, 1.5)
    floored = r.floor_adjusted_qty(155, 1.5)
    assert (rounded * 1.5) % 100 == pytest.approx(0)
    assert (floored * 1.5) % 100 == pytest.approx(0)
    assert floored * 1.5 <= 155 * 1.5


def test_hong_kong_uses_price_banded_ticks():
    r = rules.TradingRules(market="hk", symbol="00700.HK", lot_size=100)
    assert r.tick_for(0.3) == pytest.approx(0.005)
    assert r.round_price(10.004) == pytest.approx(10.0)
    assert r.round_price(0.303) == pytest.approx(0.305)


def test_derived_limits_scale_with_the_adjustment_factor():
    r = rules.TradingRules(market="cn_a", symbol="600000.SH", tick_size=0.01, price_limit_pct=0.10)
    up, down = r.limit_prices(10.0, factor=1.0)
    assert up == pytest.approx(11.0) and down == pytest.approx(9.0)
    up, down = r.limit_prices(5.0, factor=0.5)
    assert up == pytest.approx(5.5) and down == pytest.approx(4.5)


def test_margin_defaults_to_eighty_percent_maintenance():
    r = rules.TradingRules(market="futures", symbol="GC00Y", multiplier=100, margin_rate=0.1)
    assert r.is_margin
    assert r.maintenance_margin_rate == pytest.approx(0.08)


def test_a_rule_row_overrides_the_market_and_zero_limit_means_none():
    base = rules.market_defaults("hk", "00700.HK")
    row = {
        "lot_size": 500,
        "tick_size": 0.2,
        "price_limit_pct": 0.0,
        "multiplier": 1,
        "margin_rate": None,
        "maintenance_margin_rate": None,
        "t_plus_one": False,
        "shortable": True,
        "tradable": True,
    }
    out = rules._apply_row(base, row, "00700.HK")
    assert out.lot_size == 500
    assert out.tick_size == 0.2
    assert out.price_limit_pct is None
    assert out.shortable is True
    assert out.source == "instrument"


def test_upsert_validation_rejects_bad_values():
    with pytest.raises(ValueError):
        rules._clean_values({"lot_size": 0})
    with pytest.raises(ValueError):
        rules._clean_values({"margin_rate": 2})
    with pytest.raises(ValueError):
        rules._clean_values({"price_limit_pct": 1.0})
