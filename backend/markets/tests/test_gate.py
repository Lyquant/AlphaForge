"""Gate.io crypto fallback provider."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from backend.markets.providers import gate


def test_exchange_symbol():
    assert gate.exchange_symbol("btc/usdt") == "BTC_USDT"


def test_fetch_daily_maps_candlestick_columns(monkeypatch):
    rows = [
        ["1763596800", "1000.0", "105.0", "110.0", "90.0", "100.0", "10.0", "true"],
        ["1763683200", "1200.0", "110.0", "115.0", "95.0", "105.0", "12.0", "true"],
    ]
    monkeypatch.setattr(gate, "_get", lambda *args, **kwargs: rows)
    frame = gate.fetch_daily("BTC/USDT", date(2026, 1, 1), date(2026, 1, 2))
    assert list(frame.index) == [pd.Timestamp("2025-11-20"), pd.Timestamp("2025-11-21")]
    assert frame.iloc[-1]["open"] == pytest.approx(105.0)
    assert frame.iloc[-1]["close"] == pytest.approx(110.0)
    assert frame.iloc[-1]["volume"] == pytest.approx(12.0)
    assert frame.iloc[-1]["amount"] == pytest.approx(1200.0)
    assert (frame["factor"] == 1.0).all()


def test_fetch_quote_maps_ticker(monkeypatch):
    monkeypatch.setattr(
        gate,
        "_get",
        lambda *args, **kwargs: [
            {
                "last": "100.0",
                "change_percentage": "10.0",
                "high_24h": "110.0",
                "low_24h": "90.0",
                "base_volume": "12.0",
                "quote_volume": "1200.0",
            }
        ],
    )
    quote = gate.fetch_quote("BTC/USDT")
    assert quote["price"] == pytest.approx(100.0)
    assert quote["prev_close"] == pytest.approx(100 / 1.1)
    assert quote["change_pct"] == pytest.approx(10.0)


def test_crypto_falls_back_to_gate_when_binance_fails(monkeypatch):
    from backend.markets import quotes
    from backend.markets.providers import binance

    def fail(*args, **kwargs):
        raise binance.BinanceError("blocked")

    monkeypatch.setattr(binance, "fetch_quote", fail)
    monkeypatch.setattr(
        gate, "fetch_quote", lambda symbol: {"symbol": symbol, "price": 1.0}
    )
    feed = {"feed_id": "qf-c", "market": "crypto", "provider": "binance"}
    quote = quotes._fetch_with_fallback(feed, "BTC/USDT")
    assert quote["price"] == pytest.approx(1.0)
    assert quote["source"] == "gate"
