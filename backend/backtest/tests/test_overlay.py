"""Chart overlay: one completed backtest as equity plus per-symbol fills."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from backend.core.db import execute


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _seed(run_id: str = "bt-overlay-test", status: str = "completed") -> None:
    start = date(2026, 1, 5)
    execute(
        "INSERT INTO backtest_runs "
        "(run_id, strategy_id, name, market, universe, interval, start_date, end_date, "
        "status, metrics, spec) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            run_id,
            "st-overlay",
            "overlay run",
            "us",
            "us_large_cap",
            "1d",
            start,
            start + timedelta(days=4),
            status,
            Jsonb({"total_return": 0.12, "sharpe": 1.4}),
            Jsonb({"code": "secret"}),
        ),
    )
    for offset in range(5):
        execute(
            "INSERT INTO backtest_equity (run_id, trade_date, equity, benchmark) "
            "VALUES (%s,%s,%s,%s)",
            (run_id, start + timedelta(days=offset), 100.0 + offset * 10, 100.0 + offset * 5),
        )
    trades = [
        ("AAPL", "buy", "filled", "rebalance"),
        ("AAPL", "sell", "filled", "rebalance"),
        ("AAPL", "buy", "skipped", "no cash"),
        ("MSFT", "buy", "filled", "rebalance"),
    ]
    for symbol, side, trade_status, reason in trades:
        execute(
            "INSERT INTO backtest_trades "
            "(run_id, market, trade_date, symbol, side, shares, price, amount, status, reason) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                run_id,
                "us",
                start + timedelta(days=1),
                symbol,
                side,
                10,
                101.5,
                1015.0,
                trade_status,
                reason,
            ),
        )


def test_overlay_returns_equity_and_only_filled_symbol_fills(client: TestClient):
    _seed()
    response = client.get(
        "/api/backtest/runs/bt-overlay-test/overlay", params={"symbol": "aapl"}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["symbol"] == "AAPL"
    assert len(payload["equity"]) == 5
    assert [row["side"] for row in payload["markers"]] == ["buy", "sell"]
    assert payload["counts"] == {"buy": 1, "sell": 1}
    assert payload["run"]["name"] == "overlay run"
    assert payload["run"]["metrics"]["sharpe"] == 1.4
    assert "spec" not in payload["run"]


def test_overlay_downsamples_but_keeps_the_last_row(client: TestClient):
    _seed()
    response = client.get(
        "/api/backtest/runs/bt-overlay-test/overlay",
        params={"symbol": "AAPL", "points": 2},
    )
    assert response.status_code == 200, response.text
    equity = response.json()["equity"]
    assert len(equity) < 5
    assert equity[-1]["trade_date"] == "2026-01-09"


def test_overlay_for_untraded_symbol_still_returns_equity(client: TestClient):
    _seed()
    response = client.get(
        "/api/backtest/runs/bt-overlay-test/overlay", params={"symbol": "TSLA"}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["markers"] == []
    assert payload["counts"] == {}
    assert len(payload["equity"]) == 5


def test_overlay_rejects_unknown_incomplete_and_bad_symbols(client: TestClient):
    _seed("bt-overlay-running", status="running")
    _seed()

    missing = client.get("/api/backtest/runs/bt-nope/overlay", params={"symbol": "AAPL"})
    assert missing.status_code == 404

    running = client.get(
        "/api/backtest/runs/bt-overlay-running/overlay", params={"symbol": "AAPL"}
    )
    assert running.status_code == 409
    assert "not completed" in running.json()["detail"]

    bad = client.get(
        "/api/backtest/runs/bt-overlay-test/overlay", params={"symbol": "AAPL;DROP"}
    )
    assert bad.status_code == 400
