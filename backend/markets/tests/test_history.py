"""Configurable historical bar feeds."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.markets import history


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def test_seed_defaults_covers_every_supported_market(monkeypatch):
    monkeypatch.setenv("SEED_DEFAULT_HISTORY_FEEDS", "true")
    assert history.seed_defaults() == 6
    assert history.seed_defaults() == 0
    markets = {feed["market"] for feed in history.list_feeds()}
    assert markets == {"cn_a", "us", "hk", "forex", "futures", "crypto"}


def test_history_feed_crud_api(client: TestClient):
    r = client.post(
        "/api/data/history-feeds",
        json={
            "name": "test us",
            "market": "us",
            "provider": "eastmoney",
            "symbols": "AAPL,MSFT",
            "symbol_limit": 2,
        },
    )
    assert r.status_code == 200, r.text
    feed = r.json()["feed"]
    assert feed["provider"] == "eastmoney"
    assert feed["symbols"] == "AAPL,MSFT"

    listed = client.get("/api/data/history-feeds").json()
    assert [row["feed_id"] for row in listed["feeds"]] == [feed["feed_id"]]
    assert listed["providers"]["us"] == ["eastmoney"]

    updated = client.patch(
        f"/api/data/history-feeds/{feed['feed_id']}", json={"enabled": False}
    )
    assert updated.status_code == 200
    assert updated.json()["feed"]["enabled"] is False

    bad = client.post(
        "/api/data/history-feeds",
        json={"name": "bad", "market": "us", "provider": "binance"},
    )
    assert bad.status_code == 400

    assert client.delete(f"/api/data/history-feeds/{feed['feed_id']}").status_code == 200
    assert client.get("/api/data/history-feeds").json()["feeds"] == []


def test_a_share_history_delegates_to_the_data_module(monkeypatch):
    feed = history.create_feed("a-share", "cn_a", provider="baostock", enabled=True)
    calls = {}

    def fake_enqueue(datasets, chain, mode="incremental", start=None, end=None):
        calls.update(datasets=datasets, chain=chain, mode=mode)
        return {"id": "cj-sync-test", "status": "queued"}

    from backend.datafeed import sync as datafeed_sync

    monkeypatch.setattr(datafeed_sync, "enqueue_sync", fake_enqueue)
    result = history.enqueue(feed["feed_id"])
    assert result["id"] == "cj-sync-test"
    assert calls["datasets"] == ["daily", "adj_factor"]
    assert calls["chain"] == ["baostock"]


def test_a_share_history_does_not_store_a_symbol_subset():
    feed = history.create_feed(
        "a-share subset", "cn_a", provider="baostock", symbols="600000.SH"
    )
    assert feed["symbols"] == ""

    updated = history.update_feed(feed["feed_id"], symbols="600000.SH")
    assert updated["symbols"] == ""
