"""Realtime quote feeds: parsing, config CRUD, snapshots and paper valuation."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.markets import quotes
from backend.markets.providers import binance, eastmoney


@pytest.fixture(autouse=True)
def _clear_quote_cache():
    quotes.clear_cache()
    yield
    quotes.clear_cache()


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def test_secid_maps_cn_a_and_us():
    assert eastmoney.secid_for("cn_a", "600000.SH") == "1.600000"
    assert eastmoney.secid_for("cn_a", "000001.SZ") == "0.000001"
    assert eastmoney.secid_for("us", "AAPL", exchange_id="NASDAQ") == "105.AAPL"
    assert eastmoney.secid_for("us", "IBM", exchange_id="NYSE") == "106.IBM"


def test_fetch_quote_scales_by_venue_precision(monkeypatch):
    monkeypatch.setattr(
        eastmoney,
        "_get",
        lambda *args, **kwargs: {
            "data": {
                "f43": 1066,
                "f44": 1076,
                "f45": 1060,
                "f46": 1068,
                "f47": 438612,
                "f48": 467981782.0,
                "f57": "600000",
                "f58": "浦发银行",
                "f59": 2,
                "f60": 1070,
                "f86": 1795151499,
                "f169": -4,
                "f170": -37,
            }
        },
    )
    quote = eastmoney.fetch_quote("1.600000")
    assert quote["price"] == pytest.approx(10.66)
    assert quote["prev_close"] == pytest.approx(10.70)
    assert quote["change_pct"] == pytest.approx(-0.37)
    assert quote["name"] == "浦发银行"
    assert quote["as_of"] == 1795151499


def test_feed_crud_and_validation(client: TestClient):
    r = client.post(
        "/api/markets/feeds",
        json={"name": "cn_a quote", "market": "cn_a", "provider": "eastmoney"},
    )
    assert r.status_code == 200, r.text
    feed = r.json()["feed"]
    assert feed["enabled"] is True

    listed = client.get("/api/markets/feeds").json()
    assert [row["feed_id"] for row in listed["feeds"]] == [feed["feed_id"]]

    updated = client.patch(f"/api/markets/feeds/{feed['feed_id']}", json={"enabled": False})
    assert updated.status_code == 200
    assert updated.json()["feed"]["enabled"] is False

    bad = client.post(
        "/api/markets/feeds",
        json={"name": "bad", "market": "cn_a", "provider": "unknown"},
    )
    assert bad.status_code == 400

    assert client.delete(f"/api/markets/feeds/{feed['feed_id']}").status_code == 200
    assert client.get("/api/markets/feeds").json()["feeds"] == []


def test_quote_provider_must_match_market(client: TestClient):
    us_binance = client.post(
        "/api/markets/feeds",
        json={"name": "us binance", "market": "us", "provider": "binance"},
    )
    assert us_binance.status_code == 400

    crypto_eastmoney = client.post(
        "/api/markets/feeds",
        json={"name": "crypto eastmoney", "market": "crypto", "provider": "eastmoney"},
    )
    assert crypto_eastmoney.status_code == 400

    crypto = client.post(
        "/api/markets/feeds",
        json={"name": "crypto binance", "market": "crypto", "provider": "binance"},
    )
    assert crypto.status_code == 200, crypto.text

    listed = client.get("/api/markets/feeds").json()
    assert listed["intervals"] == ["snapshot"]

    client.delete(f"/api/markets/feeds/{crypto.json()['feed']['feed_id']}")


def test_enabling_one_feed_disables_the_others_for_that_market(client: TestClient):
    first = client.post(
        "/api/markets/feeds",
        json={"name": "first", "market": "cn_a", "provider": "eastmoney"},
    ).json()["feed"]
    second = client.post(
        "/api/markets/feeds",
        json={"name": "second", "market": "cn_a", "provider": "sina"},
    ).json()["feed"]

    feeds = {row["feed_id"]: row for row in client.get("/api/markets/feeds").json()["feeds"]}
    assert feeds[first["feed_id"]]["enabled"] is False
    assert feeds[second["feed_id"]]["enabled"] is True

    client.patch(f"/api/markets/feeds/{first['feed_id']}", json={"enabled": True})
    feeds = {row["feed_id"]: row for row in client.get("/api/markets/feeds").json()["feeds"]}
    assert feeds[first["feed_id"]]["enabled"] is True
    assert feeds[second["feed_id"]]["enabled"] is False

    client.delete(f"/api/markets/feeds/{first['feed_id']}")
    client.delete(f"/api/markets/feeds/{second['feed_id']}")


def test_quote_endpoint_uses_the_enabled_feed(client: TestClient, monkeypatch):
    client.post(
        "/api/markets/feeds", json={"name": "cn_a quote", "market": "cn_a"}
    )
    quotes.clear_cache()
    monkeypatch.setattr(
        eastmoney,
        "fetch_quote",
        lambda secid, endpoint="": {
            "symbol": secid.split(".")[-1],
            "name": "浦发银行",
            "price": 10.66,
            "open": 10.68,
            "high": 10.76,
            "low": 10.60,
            "prev_close": 10.70,
            "change": -0.04,
            "change_pct": -0.37,
            "volume": 1,
            "amount": 2,
            "as_of": 1795151499,
            "secid": secid,
        },
    )
    r = client.get("/api/markets/quote", params={"market": "cn_a", "symbols": "600000.SH"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 1
    assert body["quotes"]["600000.SH"]["price"] == pytest.approx(10.66)


@pytest.mark.market_integration
def test_paper_bars_use_realtime_price(monkeypatch):
    from backend.core.market_db import market_query
    from backend.trading import runner

    rows = market_query(
        "SELECT max(trade_date) AS d FROM public.daily_bar WHERE ts_code='600000.SH'"
    )
    day = rows[0]["d"]
    monkeypatch.setattr(
        quotes,
        "snapshot",
        lambda market, symbols: {
            "600000.SH": {"symbol": "600000.SH", "price": 99.0, "as_of": 1}
        },
    )
    bars = runner._bars("cn_a", day, ["600000.SH"])
    assert bars["600000.SH"].close == pytest.approx(99.0)


def test_disabled_feed_falls_back_to_the_default_data_source(client: TestClient):
    feed = client.post(
        "/api/markets/feeds",
        json={"name": "off", "market": "cn_a", "enabled": False},
    ).json()["feed"]
    quotes.clear_cache()
    resolved = quotes.enabled_feed("cn_a")
    assert resolved and resolved["provider"] == "broker"
    assert resolved["is_default"] is True
    assert feed["enabled"] is False


def test_binance_crypto_feed_returns_quotes(client: TestClient, monkeypatch):
    client.post(
        "/api/markets/feeds",
        json={"name": "crypto", "market": "crypto", "provider": "binance"},
    )
    quotes.clear_cache()
    monkeypatch.setattr(
        binance,
        "fetch_quote",
        lambda symbol, base="": {
            "symbol": symbol,
            "name": "BTC",
            "price": 61846.0,
            "open": 63000.0,
            "high": 63500.0,
            "low": 61000.0,
            "prev_close": 63501.17,
            "change": -1655.17,
            "change_pct": -2.607,
            "volume": 1,
            "amount": 2,
            "as_of": 1795155602,
            "secid": "BTCUSDT",
        },
    )
    r = client.get("/api/markets/quote", params={"market": "crypto", "symbols": "BTC/USDT"})
    assert r.status_code == 200, r.text
    assert r.json()["quotes"]["BTC/USDT"]["price"] == pytest.approx(61846.0)


def test_seed_defaults_creates_one_feed_per_market(monkeypatch):
    monkeypatch.setenv("SEED_DEFAULT_QUOTE_FEEDS", "true")
    assert quotes.seed_defaults() == 6
    assert quotes.seed_defaults() == 0
    markets = {feed["market"] for feed in quotes.list_feeds()}
    assert markets == {"cn_a", "us", "hk", "forex", "futures", "crypto"}
