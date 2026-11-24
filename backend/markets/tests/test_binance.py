"""Binance public market data provider (data-api.binance.vision)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pandas as pd
import pytest

from backend.markets.providers import binance


def test_symbol_round_trip():
    assert binance.exchange_symbol("btc/usdt") == "BTCUSDT"
    assert binance.exchange_symbol("BTCUSDT") == "BTCUSDT"
    assert binance.display_symbol("btc", "usdt") == "BTC/USDT"


def test_list_instruments_filters_spot_usdt(monkeypatch):
    monkeypatch.setattr(
        binance,
        "_get",
        lambda *args, **kwargs: {
            "symbols": [
                {"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT", "status": "TRADING"},
                {"symbol": "ETHUSDT", "baseAsset": "ETH", "quoteAsset": "USDT", "status": "TRADING"},
                {"symbol": "BTCUSDC", "baseAsset": "BTC", "quoteAsset": "USDC", "status": "TRADING"},
                {"symbol": "OLDUSDT", "baseAsset": "OLD", "quoteAsset": "USDT", "status": "BREAK"},
            ]
        },
    )
    rows = binance.list_instruments()
    assert [row["symbol"] for row in rows] == ["BTC/USDT", "ETH/USDT"]
    assert rows[0]["meta"]["binance_symbol"] == "BTCUSDT"


def test_fetch_daily_builds_adjusted_columns(monkeypatch):
    day = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
    rows = [
        [day, "100.0", "110.0", "90.0", "105.0", "10.0", day + 1, "1050.0", 10, "5.0", "500.0", "0"],
        [day + 86_400_000, "105.0", "115.0", "95.0", "110.0", "12.0", day + 1, "1320.0", 10, "5.0", "500.0", "0"],
    ]
    monkeypatch.setattr(binance, "_get", lambda *args, **kwargs: rows)
    frame = binance.fetch_daily("BTC/USDT", date(2026, 1, 1), date(2026, 1, 2))
    assert list(frame.index) == [
        pd.Timestamp("2026-01-01"),
        pd.Timestamp("2026-01-02"),
    ]
    assert frame.iloc[-1]["adjusted_close"] == pytest.approx(110.0)
    assert frame.iloc[-1]["pre_close"] == pytest.approx(105.0)
    assert frame.iloc[-1]["pct_chg"] == pytest.approx(110 / 105 * 100 - 100)
    assert (frame["factor"] == 1.0).all()


def test_fetch_quote_maps_ticker(monkeypatch):
    monkeypatch.setattr(
        binance,
        "_get",
        lambda *args, **kwargs: {
            "lastPrice": "61846.0",
            "openPrice": "63000.0",
            "highPrice": "63500.0",
            "lowPrice": "61000.0",
            "prevClosePrice": "63501.17",
            "priceChange": "-1655.17",
            "priceChangePercent": "-2.607",
            "volume": "12345",
            "quoteVolume": "765432",
            "closeTime": 1_795_155_602_009,
        },
    )
    quote = binance.fetch_quote("BTC/USDT")
    assert quote["price"] == pytest.approx(61846.0)
    assert quote["prev_close"] == pytest.approx(63501.17)
    assert quote["change_pct"] == pytest.approx(-2.607)
    assert quote["as_of"] == pytest.approx(1_795_155_602.009)
