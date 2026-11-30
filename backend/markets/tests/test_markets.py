"""Tests for the market layer — vocabulary, storage and the Eastmoney parser."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from backend.markets import bars, instruments, spec, store, universes, watchlist
from backend.markets.providers import eastmoney

# ── vocabulary ────────────────────────────────────────────────────────


def test_every_market_is_complete():
    for market in spec.REGISTRY.values():
        assert market.label
        assert market.currency
        assert market.universes
        assert market.default_universe in market.universes
        assert market.bars_per_year > 0
        assert market.lot_size > 0
        assert {
            "commission_bps",
            "min_commission",
            "stamp_duty_bps",
            "slippage_bps",
        } <= set(market.default_cost_model)
        assert set(market.default_cost_model) <= {
            "commission_bps",
            "min_commission",
            "stamp_duty_bps",
            "slippage_bps",
            "stamp_duty_both_sides",
        }
        assert market.fields
        assert market.session_minutes > 0
        assert market.trading_days_per_week > 0


def test_intraday_fields_match_the_store_that_serves_them():
    daily = set(spec.available_fields("cn_a"))
    intraday = set(spec.available_fields("cn_a", "1H"))
    assert {"is_limit_up", "is_suspended", "limit_up_price"} <= daily
    assert not ({"is_limit_up", "is_suspended", "limit_up_price"} & intraday)
    assert {"open", "close", "volume", "amount", "factor"} <= intraday


def test_intraday_panels_still_expose_daily_limit_flags():
    assert "is_limit_up" in spec.panel_fields("cn_a", "1H")
    assert "is_limit_up" not in spec.available_fields("cn_a", "1H")
    assert spec.daily_only_fields("cn_a", "1H") == (
        "turn",
        "is_limit_up",
        "is_limit_down",
        "is_suspended",
        "limit_up_price",
        "limit_down_price",
    )
    assert spec.daily_only_fields("cn_a", "1d") == ()
    assert spec.daily_only_fields("us", "1H") == ()


def test_periods_per_year_follow_the_bar_interval():
    assert spec.periods_per_year("cn_a", "1d") == 252
    assert spec.periods_per_year("cn_a", "1H") == 252 * 4
    assert spec.periods_per_year("us", "30m") == 252 * 13
    assert spec.periods_per_year("crypto", "4H") == 365 * 6
    assert spec.periods_per_year("crypto", "1d") == 365
    assert spec.periods_per_year("cn_a", "1w") == 50
    assert spec.periods_per_year("crypto", "1w") == 52
    # Unknown intervals keep the daily count instead of inventing one.
    assert spec.periods_per_year("cn_a", "3d") == 252


def test_cn_a_keeps_its_rules():
    cn = spec.get_market("cn_a")
    assert cn.lot_size == 100
    assert cn.t_plus_one is True
    assert cn.price_limits is True
    assert cn.bars_per_year == 252
    assert "is_limit_up" in cn.fields


def test_us_is_fractional_free_and_has_no_limits():
    us = spec.get_market("us")
    assert us.lot_size == 1
    assert us.price_limits is False
    assert us.default_cost_model["stamp_duty_bps"] == 0


def test_legacy_universe_names_are_rejected_as_markets():
    with pytest.raises(spec.MarketError, match="universe"):
        spec.get_market("csi300")
    with pytest.raises(spec.MarketError):
        spec.get_market("nasdaq")


def test_instrument_id_round_trip():
    value = spec.instrument_id("us", "aapl")
    assert value == "us:AAPL"
    assert spec.parse_instrument_id(value) == ("us", "AAPL")
    with pytest.raises(spec.MarketError):
        spec.parse_instrument_id("AAPL")


def test_symbol_normalisation():
    assert spec.normalize_symbol("us", "aapl") == "AAPL"
    assert spec.normalize_symbol("crypto", "btc/usdt") == "BTC/USDT"
    assert spec.normalize_symbol("cn_a", "600000.SH") == "600000.SH"
    with pytest.raises(spec.MarketError):
        spec.normalize_symbol("us", "AAPL;$DROP")


def test_interval_validation():
    assert spec.check_interval("us", "1d") == "1d"
    assert spec.check_interval("cn_a", "1H") == "1H"
    assert spec.check_interval("forex", "15m") == "15m"
    assert spec.check_interval("crypto", "1H") == "1H"
    with pytest.raises(spec.MarketError):
        spec.check_interval("cn_a", "4H")
    with pytest.raises(spec.MarketError):
        spec.check_interval("forex", "4H")
    with pytest.raises(spec.MarketError):
        spec.check_interval("crypto", "3d")


# ── store + bars ──────────────────────────────────────────────────────


def test_bars_round_trip():
    instruments.upsert_instruments(
        [{"market": "us", "symbol": "AAPL", "exchange_id": "NASDAQ", "currency": "USD"}]
    )
    rows = [
        {
            "market": "us",
            "symbol": "AAPL",
            "interval": "1d",
            "ts": date(2026, 1, 5),
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 1000.0,
        },
        {
            "market": "us",
            "symbol": "AAPL",
            "interval": "1d",
            "ts": date(2026, 1, 6),
            "open": 100.5,
            "high": 102.0,
            "low": 100.0,
            "close": 101.5,
            "volume": 1200.0,
        },
    ]
    assert store.upsert_bars(rows, source="test") == 2
    # Re-writing the same rows is idempotent.
    assert store.upsert_bars(rows, source="test") == 2

    assert bars.latest_bar_date("us", "1d") == date(2026, 1, 6)
    frame = bars.load_frame("us", ["AAPL"], "1d", date(2026, 1, 1), date(2026, 1, 31), ["close"])
    assert len(frame) == 2
    assert float(frame["close"].iloc[-1]) == pytest.approx(101.5)
    assert isinstance(frame["trade_date"].iloc[-1], pd.Timestamp)

    raw = bars.raw_bars("us", date(2026, 1, 6), ["AAPL"])
    assert raw["AAPL"].close == pytest.approx(101.5)

    coverage = bars.coverage("us", "1d")
    assert coverage["symbols"] == 1
    assert coverage["rows"] == 2


def test_bars_reject_fields_the_market_lacks():
    instruments.upsert_instruments([{"market": "us", "symbol": "MSFT"}])
    store.upsert_bars(
        [
            {
                "market": "us",
                "symbol": "MSFT",
                "interval": "1d",
                "ts": date(2026, 1, 5),
                "close": 400.0,
            }
        ]
    )
    from backend.markets.errors import MarketDataError

    with pytest.raises(MarketDataError):
        bars.load_frame("us", ["MSFT"], "1d", date(2026, 1, 1), date(2026, 1, 31), ["turn"])


def test_universe_symbols_kind():
    instruments.upsert_instruments(
        [{"market": "us", "symbol": "AAPL"}, {"market": "us", "symbol": "MSFT"}]
    )
    universes.register_universe(
        "us", "test_basket", kind="symbols", definition={"symbols": ["AAPL"]}
    )
    resolved = universes.resolve("us", "test_basket", "1d", date(2026, 1, 1), date(2026, 1, 31))
    assert resolved == ["AAPL"]


def test_universe_all_kind_uses_bars_in_window():
    instruments.upsert_instruments(
        [{"market": "us", "symbol": "AAPL"}, {"market": "us", "symbol": "MSFT"}]
    )
    store.upsert_bars(
        [
            {
                "market": "us",
                "symbol": "AAPL",
                "interval": "1d",
                "ts": date(2026, 1, 5),
                "close": 1.0,
            },
            {
                "market": "us",
                "symbol": "MSFT",
                "interval": "1d",
                "ts": date(2026, 3, 5),
                "close": 1.0,
            },
        ]
    )
    resolved = universes.resolve("us", "all", "1d", date(2026, 1, 1), date(2026, 1, 31))
    assert resolved == ["AAPL"]


# ── Eastmoney parser (no network) ─────────────────────────────────────


def _payload(lines: list[str]) -> dict:
    return {"data": {"klines": lines}}


def test_eastmoney_builds_raw_and_adjusted_prices(monkeypatch):
    raw = _payload(
        [
            "2026-01-05,100.0,101.0,102.0,99.0,1000,101000",
            "2026-01-06,101.0,103.0,104.0,100.0,1200,123000",
        ]
    )
    adjusted = _payload(
        [
            "2026-01-05,100.0,50.5,51.0,49.5,1000,101000",
            "2026-01-06,101.0,51.5,52.0,50.0,1200,123000",
        ]
    )
    calls = {"n": 0}

    def fake_get(url, params):
        calls["n"] += 1
        return raw if params["fqt"] == 0 else adjusted

    monkeypatch.setattr(eastmoney, "_get", fake_get)
    frame = eastmoney.fetch_daily("105.AAPL", date(2026, 1, 1), date(2026, 1, 31))

    assert calls["n"] == 2
    assert list(frame.index) == list(pd.to_datetime(["2026-01-05", "2026-01-06"]))
    assert frame["close"].iloc[-1] == pytest.approx(103.0)
    # fqt=2 is rebased onto the last raw close, so the series reads in today's
    # money: the latest adjusted bar equals the raw one and the factor is 1.
    assert frame["adjusted_close"].iloc[-1] == pytest.approx(103.0)
    assert frame["factor"].iloc[-1] == pytest.approx(1.0)
    assert frame["adjusted_close"].iloc[0] == pytest.approx(103.0 / 51.5 * 50.5)
    assert frame["adj_open"].iloc[-1] == pytest.approx(101.0)
    assert frame["pct_chg"].iloc[-1] == pytest.approx((103.0 / 101.0 - 1) * 100)


def test_eastmoney_fetch_intraday_converts_beijing_time(monkeypatch):
    payload = _payload(["2026-11-24 23:25,100.0,101.0,102.0,99.0,1000,101000"])
    monkeypatch.setattr(eastmoney, "_get", lambda url, params: payload)
    frame = eastmoney.fetch_intraday("105.AAPL", date(2026, 11, 1), date(2026, 11, 30), "1H", "us")
    assert list(frame.index) == [pd.Timestamp("2026-11-24 15:25")]
    assert frame["trade_date"].iloc[0] == date(2026, 11, 24)
    assert frame["close"].iloc[0] == pytest.approx(101.0)


def test_eastmoney_raises_on_empty_payload(monkeypatch):
    monkeypatch.setattr(eastmoney, "_get", lambda url, params: {"data": None})
    with pytest.raises(eastmoney.ProviderError):
        eastmoney.fetch_daily("105.NOPE", date(2026, 1, 1), date(2026, 1, 31))


def test_secid_prefers_the_stored_value():
    assert eastmoney.secid_for("us", "AAPL", "NYSE", {"eastmoney_secid": "106.AAPL"}) == "106.AAPL"
    assert eastmoney.secid_for("forex", "EURUSD") == "119.EURUSD"
    assert eastmoney.secid_for("futures", "GC00Y", "COMEX") == "101.GC00Y"


# ── watchlist ─────────────────────────────────────────────────────────


def test_watchlist_upsert_list_and_remove():
    row = watchlist.add("cn_a", "600000.SH", "浦发银行", "core holding")
    assert row["symbol"] == "600000.SH"
    again = watchlist.add("cn_a", "600000.SH", "浦发银行", "updated")
    assert again["note"] == "updated"
    items = watchlist.list_items("cn_a")
    assert len(items) == 1
    assert watchlist.remove(items[0]["id"]) is True
    assert watchlist.list_items("cn_a") == []
