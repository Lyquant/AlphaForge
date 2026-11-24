"""Tests for the global entity search endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.core.db import execute


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def instrument():
    execute(
        "INSERT INTO market_instruments (instrument_id, market, symbol, name) "
        "VALUES (%s, %s, %s, %s)",
        ("us:AFSEARCH", "us", "AFSEARCH", "AlphaForge Search Test"),
    )
    yield


class TestSearch:
    def test_short_query_returns_nothing(self, client: TestClient):
        r = client.get("/api/search", params={"q": "a"})
        assert r.status_code == 200
        assert r.json() == {"groups": [], "total": 0}

    def test_finds_instrument_and_builds_deep_link(
        self, client: TestClient, instrument
    ):
        r = client.get("/api/search", params={"q": "AFSEARCH"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["total"] == 1
        group = body["groups"][0]
        assert group["type"] == "Instrument"
        item = group["items"][0]
        assert item["label"] == "AFSEARCH"
        assert item["path"] == "/markets?market=us&symbol=AFSEARCH"

    def test_limit_is_applied_per_group(self, client: TestClient, instrument):
        r = client.get("/api/search", params={"q": "AFSEARCH", "limit": 1})
        assert r.status_code == 200
        assert all(len(group["items"]) <= 1 for group in r.json()["groups"])


def test_indicator_deep_links_open_the_market_chart(client: TestClient):
    r = client.get("/api/search", params={"q": "OBV"})
    assert r.status_code == 200, r.text
    groups = [group for group in r.json()["groups"] if group["type"] == "Indicator"]
    assert groups, r.text
    assert groups[0]["items"][0]["path"].startswith("/markets?indicator=")
