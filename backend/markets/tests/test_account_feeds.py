"""Account-bound quote feed resolution (no database)."""

from __future__ import annotations

import pytest

from backend.markets import quotes
from backend.trading import service


@pytest.fixture
def forex_feed(monkeypatch):
    feed = {
        "feed_id": "qf-exness",
        "name": "Exness FX",
        "market": "forex",
        "provider": "exness",
        "enabled": False,
    }
    monkeypatch.setattr(
        quotes, "get_feed", lambda feed_id: feed if feed_id == "qf-exness" else None
    )
    seen: dict = {}

    def fake_enabled(market: str):
        seen["market"] = market
        return {"feed_id": "qf-global", "market": market, "enabled": True}

    monkeypatch.setattr(quotes, "enabled_feed", fake_enabled)
    return feed, seen


def test_resolve_feed_prefers_the_bound_feed(forex_feed):
    feed, seen = forex_feed
    resolved = quotes.resolve_feed("forex", "qf-exness")
    assert resolved is feed
    assert seen == {}


def test_resolve_feed_ignores_a_feed_from_another_market(forex_feed):
    _feed, seen = forex_feed
    resolved = quotes.resolve_feed("crypto", "qf-exness")
    assert resolved["feed_id"] == "qf-global"
    assert seen["market"] == "crypto"


def test_resolve_feed_falls_back_without_a_binding(forex_feed):
    _feed, seen = forex_feed
    assert quotes.resolve_feed("forex", "")["feed_id"] == "qf-global"
    assert quotes.resolve_feed("forex", "qf-missing")["feed_id"] == "qf-global"
    assert seen["market"] == "forex"


def test_snapshot_for_returns_empty_without_a_feed():
    assert quotes.snapshot_for(None, ["EURUSD"]) == {}
    assert quotes.snapshot_for({"feed_id": "qf-exness"}, []) == {}


def test_validate_quote_feed_accepts_matching_market(forex_feed):
    _feed, _seen = forex_feed
    assert service._validate_quote_feed("forex", "qf-exness") == "qf-exness"


def test_validate_quote_feed_rejects_market_mismatch(forex_feed):
    with pytest.raises(service.TradingError, match="serves market 'forex'"):
        service._validate_quote_feed("crypto", "qf-exness")


def test_validate_quote_feed_rejects_unknown_feed(forex_feed):
    with pytest.raises(service.TradingError, match="unknown quote feed"):
        service._validate_quote_feed("forex", "qf-missing")
    assert service._validate_quote_feed("forex", "") == ""
