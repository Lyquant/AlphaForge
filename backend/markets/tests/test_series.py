"""The chart's plain bar series endpoint (comparison, export, no-indicator charts)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.markets import instruments, store


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _seed() -> None:
    instruments.upsert_instruments([{"market": "us", "symbol": "MSFT", "currency": "USD"}])
    start = date(2026, 1, 1)
    rows = []
    for index in range(120):
        close = 100.0 + index
        rows.append(
            {
                "market": "us",
                "symbol": "MSFT",
                "interval": "1d",
                "ts": start + timedelta(days=index),
                "open": close - 0.5,
                "high": close + 1.0,
                "low": close - 1.0,
                "close": close,
                "volume": 1000.0 + index,
                "amount": (1000.0 + index) * close,
                "raw_open": close - 0.5,
                "raw_close": close,
                "factor": 2.0,
            }
        )
    store.upsert_bars(rows, source="test")


def test_series_returns_bars_and_raw_prices(client: TestClient):
    _seed()
    res = client.get(
        "/api/markets/us/series",
        params={"symbol": "MSFT", "interval": "1d", "range": "1y", "points": 50},
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["symbol"] == "MSFT"
    assert len(payload["dates"]) == len(payload["times"]) == 40
    assert payload["downsampled"] is True
    assert payload["bars"]["close"][-1] == pytest.approx(219.0)
    assert payload["bars"]["raw_close"][-1] == pytest.approx(219.0 / 2.0)
    assert payload["bars"]["open"][0] == pytest.approx(100.0 - 0.5)
    assert payload["source_points"] == 120


def test_series_without_indicators_is_reachable(client: TestClient):
    _seed()
    res = client.post(
        "/api/indicator/values/batch",
        json={
            "symbol": "MSFT",
            "market": "us",
            "interval": "1d",
            "range": "1y",
            "points": 50,
            "indicators": [],
        },
    )
    assert res.status_code == 400
    assert "at least one indicator" in res.text


def test_instrument_quality_reports_a_gap(client: TestClient):
    _seed()
    instruments.upsert_instruments([{"market": "us", "symbol": "GAP", "currency": "USD"}])
    start = date(2026, 1, 1)
    rows = []
    for index in range(120):
        if index == 50:
            continue
        close = 50.0 + index
        rows.append(
            {
                "market": "us",
                "symbol": "GAP",
                "interval": "1d",
                "ts": start + timedelta(days=index),
                "open": close,
                "high": close + 1,
                "low": close - 1,
                "close": close,
                "volume": 500.0,
                "amount": 500.0 * close,
                "factor": 1.0,
            }
        )
    store.upsert_bars(rows, source="test")
    res = client.get(
        "/api/markets/us/instruments/GAP/quality",
        params={"interval": "1d", "days": 730},
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["symbol"] == "GAP"
    assert payload["missing_count"] >= 1
    assert payload["rows"] >= 119
