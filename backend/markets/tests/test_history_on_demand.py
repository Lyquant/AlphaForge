"""On-demand history: one instrument, no stored bars, fetch on selection."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.markets import history, instruments, store


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


class _Ctx:
    def __init__(self) -> None:
        self.status = ""
        self.error = ""
        self.updates: list[dict] = []

    def update(self, **fields):
        self.updates.append(fields)
        return True

    def log(self, message, level="info"):
        return None

    def alive(self):
        return True

    def cancel_requested(self):
        return False

    def finish(self, status="completed", error=None):
        self.status = status
        self.error = error or ""


def _bar(day: date) -> dict:
    return {
        "market": "us",
        "symbol": "AAPL",
        "interval": "1d",
        "ts": day,
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.5,
        "pre_close": 100.0,
        "volume": 1000.0,
        "amount": 100500.0,
        "pct_chg": 0.5,
        "raw_open": 100.0,
        "raw_close": 100.5,
        "factor": 1.0,
    }


def test_history_status_reports_rows_and_rejects_bad_input(client: TestClient):
    instruments.upsert_instruments([{"market": "us", "symbol": "AAPL", "currency": "USD"}])
    empty = client.get("/api/markets/us/history?symbol=AAPL")
    assert empty.status_code == 200, empty.text
    assert empty.json()["rows"] == 0
    assert empty.json()["read_only"] is False

    store.upsert_bars([_bar(date(2026, 1, 5))], source="test")
    filled = client.get("/api/markets/us/history?symbol=AAPL")
    assert filled.json()["rows"] == 1
    assert filled.json()["last_date"] == "2026-01-05"

    assert client.get("/api/markets/nope/history?symbol=AAPL").status_code == 404
    assert client.get("/api/markets/us/history?symbol=AAPL%3BDROP").status_code == 400


def test_sync_endpoint_returns_ready_when_bars_exist(client: TestClient):
    instruments.upsert_instruments([{"market": "us", "symbol": "AAPL"}])
    store.upsert_bars([_bar(date(2026, 1, 5))], source="test")
    r = client.post("/api/markets/us/history?symbol=AAPL")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ready"


def test_sync_endpoint_queues_a_job_when_empty(client: TestClient, monkeypatch):
    instruments.upsert_instruments([{"market": "us", "symbol": "AAPL"}])
    calls: list[dict] = []

    def fake_enqueue(market, symbols, start=None, end=None, interval="1d"):
        calls.append(
            {"market": market, "symbols": symbols, "start": start, "end": end, "interval": interval}
        )
        return {"status": "started", "job_id": "cj-market-symbol-test", "market": market, "symbols": symbols}

    monkeypatch.setattr(history, "enqueue_symbols", fake_enqueue)
    r = client.post("/api/markets/us/history?symbol=aapl")
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued"
    assert body["job_id"] == "cj-market-symbol-test"
    assert calls == [
        {"market": "us", "symbols": ["AAPL"], "start": None, "end": None, "interval": "1d"}
    ]


def test_cn_a_is_read_only(client: TestClient):
    r = client.post("/api/markets/cn_a/history?symbol=600000.SH")
    assert r.status_code == 409
    assert "Data module" in r.json()["detail"]


def test_cn_a_intraday_is_queued_on_demand(client: TestClient, monkeypatch):
    calls: list[str] = []

    def fake_enqueue(market, symbols, start=None, end=None, interval="1d"):
        calls.append(interval)
        return {"status": "started", "job_id": "cj-cn-1h", "market": market, "symbols": symbols}

    monkeypatch.setattr(history, "enqueue_symbols", fake_enqueue)
    r = client.post("/api/markets/cn_a/history?symbol=600000.SH&interval=1H")
    assert r.status_code == 202, r.text
    assert calls == ["1H"]


def test_enqueue_symbols_dedupes_by_market_and_symbol(monkeypatch):
    monkeypatch.setattr(history.worker, "submit", lambda job_id: None)
    first = history.enqueue_symbols("us", ["AAPL"])
    assert first["status"] == "started"
    assert first["job_id"]

    second = history.enqueue_symbols("us", ["AAPL"])
    assert second["status"] == "already_running"
    assert second["job_id"] == first["job_id"]

    with pytest.raises(history.HistoryError):
        history.enqueue_symbols("cn_a", ["600000.SH"])


def test_run_claimed_uses_a_synthetic_feed(monkeypatch):
    frame = pd.DataFrame(
        [
            {
                "adj_open": 100.0,
                "adj_high": 101.0,
                "adj_low": 99.0,
                "adjusted_close": 100.5,
                "pre_close": 100.0,
                "volume": 1000.0,
                "amount": 100500.0,
                "pct_chg": 0.5,
                "open": 100.0,
                "close": 100.5,
                "factor": 1.0,
            }
        ],
        index=pd.to_datetime(["2026-01-05"]),
    )
    writes: list[tuple[list[dict], str]] = []
    monkeypatch.setattr(history, "_fetch_frame", lambda *args, **kwargs: frame)
    monkeypatch.setattr(
        history.store, "upsert_bars", lambda rows, source="": writes.append((rows, source)) or len(rows)
    )
    monkeypatch.setattr(history.bars, "clear_cache", lambda: None)

    ctx = _Ctx()
    job = {
        "id": "cj-market-symbol-test",
        "params": {"market": "us", "provider": "eastmoney", "symbols": ["AAPL"], "interval": "1d"},
        "start_date": date(2026, 1, 1),
        "end_date": date(2026, 1, 31),
    }
    history.run_claimed(job, ctx)
    assert ctx.status == "completed"
    assert len(writes) == 1
    rows, source = writes[0]
    assert source == "eastmoney"
    assert rows[0]["symbol"] == "AAPL"


def test_run_claimed_honours_the_requested_interval(monkeypatch):
    feeds = {
        "feed-crypto": {
            "feed_id": "feed-crypto",
            "market": "crypto",
            "provider": "binance",
            "interval": "1d",
            "symbols": "",
        }
    }
    monkeypatch.setattr(history, "get_feed", lambda feed_id: feeds.get(feed_id))
    seen: list[dict] = []

    def fake_fetch(feed, symbol, start, end):
        seen.append(feed)
        return pd.DataFrame(
            [
                {
                    "adj_open": 100.0,
                    "adj_high": 101.0,
                    "adj_low": 99.0,
                    "adjusted_close": 100.5,
                    "pre_close": 100.0,
                    "volume": 10.0,
                    "amount": 1005.0,
                    "pct_chg": 0.5,
                    "open": 100.0,
                    "close": 100.5,
                    "factor": 1.0,
                }
            ],
            index=pd.to_datetime(["2026-01-05 10:00"]),
        )

    writes: list[list[dict]] = []
    monkeypatch.setattr(history, "_fetch_frame", fake_fetch)
    monkeypatch.setattr(
        history.store, "upsert_bars", lambda rows, source="": writes.append(rows) or len(rows)
    )
    monkeypatch.setattr(history.bars, "clear_cache", lambda: None)

    ctx = _Ctx()
    job = {
        "id": "cj-market-symbol-intraday",
        "params": {
            "feed_id": "feed-crypto",
            "market": "crypto",
            "provider": "binance",
            "symbols": ["BTC/USDT"],
            "interval": "1H",
        },
        "start_date": date(2026, 1, 1),
        "end_date": date(2026, 1, 31),
    }
    history.run_claimed(job, ctx)
    assert ctx.status == "completed"
    assert seen[0]["interval"] == "1H"
    assert writes[0][0]["interval"] == "1H"


def test_run_claimed_reports_provider_failure(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(history, "_fetch_frame", boom)
    ctx = _Ctx()
    job = {
        "id": "cj-market-symbol-test",
        "params": {"market": "us", "provider": "eastmoney", "symbols": ["AAPL"], "interval": "1d"},
        "start_date": date(2026, 1, 1),
        "end_date": date(2026, 1, 31),
    }
    history.run_claimed(job, ctx)
    assert ctx.status == "failed"
    assert "provider unavailable" in ctx.error


def test_intraday_history_reuses_the_daily_factor_chain(monkeypatch):
    from datetime import date

    raw = pd.DataFrame(
        {
            "open": [10.0, 10.2],
            "high": [10.1, 10.3],
            "low": [9.9, 10.1],
            "close": [10.0, 10.2],
            "volume": [100.0, 120.0],
            "amount": [1000.0, 1224.0],
            "trade_date": [date(2026, 11, 24), date(2026, 11, 24)],
        },
        index=pd.to_datetime(["2026-11-24 01:30", "2026-11-24 02:30"]),
    )
    monkeypatch.setattr(history.eastmoney, "fetch_intraday", lambda *args, **kw: raw)
    monkeypatch.setattr(
        history, "_daily_factors", lambda *args, **kw: {date(2026, 11, 24): 10.0}
    )

    frame = history._fetch_eastmoney_intraday(
        "cn_a", "600000.SH", "1.600000", "1H", date(2026, 11, 1), date(2026, 11, 30)
    )
    assert frame["factor"].tolist() == [10.0, 10.0]
    assert frame["adjusted_close"].tolist() == [100.0, 102.0]
    assert frame["adj_open"].tolist() == [100.0, 102.0]
    assert frame["amount"].tolist() == [10000.0, 12240.0]
    assert frame["pre_close"].iloc[1] == 100.0
    assert frame.index[1] == pd.Timestamp("2026-11-24 02:30")
