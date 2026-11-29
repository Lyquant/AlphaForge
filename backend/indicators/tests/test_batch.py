"""Batch indicator values: one bar load, several aligned series."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.markets import instruments, store


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _seed() -> None:
    instruments.upsert_instruments([{"market": "us", "symbol": "AAPL", "currency": "USD"}])
    rows = []
    start = date(2026, 1, 1)
    for i in range(80):
        close = 100.0 + i * 0.5 + (i % 5)
        rows.append(
            {
                "market": "us",
                "symbol": "AAPL",
                "interval": "1d",
                "ts": start + timedelta(days=i),
                "open": close - 0.2,
                "high": close + 0.5,
                "low": close - 0.5,
                "close": close,
                "pre_close": close - 0.5,
                "volume": 1000.0 + i,
                "amount": (1000.0 + i) * close,
                "pct_chg": 0.5,
                "raw_open": close - 0.2,
                "raw_close": close,
                "factor": 1.0,
            }
        )
    store.upsert_bars(rows, source="test")


def test_batch_matches_single_indicator(client: TestClient):
    _seed()
    single = client.get(
        "/api/indicator/values",
        params={"indicator": "ma", "symbol": "AAPL", "market": "us", "points": 4000},
    )
    assert single.status_code == 200, single.text
    single_payload = single.json()

    batch = client.post(
        "/api/indicator/values/batch",
        json={
            "symbol": "AAPL",
            "market": "us",
            "points": 4000,
            "indicators": [{"id": "i1", "key": "ma", "params": {}}],
        },
    )
    assert batch.status_code == 200, batch.text
    payload = batch.json()
    assert payload["dates"] == single_payload["dates"]
    assert payload["bars"] == single_payload["bars"]
    assert payload["series"][0]["series"] == single_payload["series"]
    assert payload["series"][0]["panel"] == single_payload["indicator"]["panel"]


def test_batch_allows_duplicate_keys_with_different_params(client: TestClient):
    _seed()
    batch = client.post(
        "/api/indicator/values/batch",
        json={
            "symbol": "AAPL",
            "market": "us",
            "indicators": [
                {"id": "fast", "key": "ma", "params": {"window": 5}},
                {"id": "slow", "key": "ma", "params": {"window": 20}},
            ],
        },
    )
    assert batch.status_code == 200, batch.text
    payload = batch.json()
    assert [row["id"] for row in payload["series"]] == ["fast", "slow"]
    assert payload["series"][0]["resolved_params"]["window"] == 5
    assert payload["series"][1]["resolved_params"]["window"] == 20
    assert payload["series"][0]["series"] != payload["series"][1]["series"]


def test_batch_multi_pane_outputs_are_aligned(client: TestClient):
    _seed()
    batch = client.post(
        "/api/indicator/values/batch",
        json={
            "symbol": "AAPL",
            "market": "us",
            "indicators": [
                {"id": "macd", "key": "macd"},
                {"id": "rsi", "key": "rsi"},
                {"id": "boll", "key": "boll"},
            ],
        },
    )
    assert batch.status_code == 200, batch.text
    payload = batch.json()
    n = len(payload["dates"])
    assert n == len(payload["bars"]["close"])
    for row in payload["series"]:
        assert row["panel"] in ("overlay", "subpanel")
        for values in row["series"].values():
            assert len(values) == n


def test_batch_rejects_unknown_and_oversized(client: TestClient):
    _seed()
    unknown = client.post(
        "/api/indicator/values/batch",
        json={"symbol": "AAPL", "market": "us", "indicators": [{"key": "nope"}]},
    )
    assert unknown.status_code == 400
    too_many = client.post(
        "/api/indicator/values/batch",
        json={
            "symbol": "AAPL",
            "market": "us",
            "indicators": [{"key": "ma"} for _ in range(21)],
        },
    )
    assert too_many.status_code == 400


def test_batch_empty_bars_returns_404(client: TestClient):
    _seed()
    response = client.post(
        "/api/indicator/values/batch",
        json={"symbol": "NOPE", "market": "us", "indicators": [{"key": "ma"}]},
    )
    assert response.status_code == 404


def test_batch_keeps_intraday_timestamps(client: TestClient):
    instruments.upsert_instruments([{"market": "crypto", "symbol": "SOL/USDT"}])
    rows = []
    start = datetime(2026, 1, 5, 0, 0)
    for i in range(60):
        close = 20.0 + i * 0.05
        rows.append(
            {
                "market": "crypto",
                "symbol": "SOL/USDT",
                "interval": "1H",
                "ts": start + timedelta(hours=i),
                "open": close - 0.02,
                "high": close + 0.05,
                "low": close - 0.05,
                "close": close,
                "pre_close": close - 0.02,
                "volume": 100.0 + i,
                "amount": (100.0 + i) * close,
                "pct_chg": 0.1,
                "raw_open": close - 0.02,
                "raw_close": close,
                "factor": 1.0,
            }
        )
    store.upsert_bars(rows, source="test")

    response = client.post(
        "/api/indicator/values/batch",
        json={
            "symbol": "SOL/USDT",
            "market": "crypto",
            "interval": "1H",
            "points": 4000,
            "indicators": [{"id": "i1", "key": "ma", "params": {"window": 5}}],
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["dates"]) == 60
    assert len(set(payload["dates"])) == 60
    assert payload["dates"][0] == "2026-01-05 00:00"
    assert payload["dates"][-1] == "2026-01-07 11:00"

    rejected = client.post(
        "/api/indicator/values/batch",
        json={"symbol": "AAPL", "market": "us", "interval": "4H", "indicators": [{"key": "ma"}]},
    )
    assert rejected.status_code == 400


def test_unknown_indicator_parameter_is_rejected(client: TestClient):
    _seed()
    single = client.get(
        "/api/indicator/values",
        params={"indicator": "ma", "symbol": "AAPL", "market": "us", "params": '{"n": 5}'},
    )
    assert single.status_code == 400
    assert "unknown parameter" in single.json()["detail"]
    batch = client.post(
        "/api/indicator/values/batch",
        json={"symbol": "AAPL", "market": "us", "indicators": [{"key": "ma", "params": {"n": 5}}]},
    )
    assert batch.status_code == 400
