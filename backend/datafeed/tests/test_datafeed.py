"""Tests for the data module — catalog, providers, storage and the API."""

from __future__ import annotations

import os

import numpy as np
import pandas as pd
import pytest

from backend.core.db import execute, query

TEST_MARKET_DSN = os.environ.get(
    "TEST_MARKET_DATABASE_URL", "postgresql://alphaforge:alphaforge@localhost:5432/alphaforge_test"
)
os.environ.setdefault("MARKET_MIRROR_DATABASE_URL", TEST_MARKET_DSN)


@pytest.fixture
def mirror_db():
    """Mirror tables in the test database, truncated afterwards."""
    from backend.datafeed import store

    store.close_pools()
    store.ensure_mirror_schema()
    yield store
    with store.mirror_pool().connection() as conn, conn.cursor() as cur:
        cur.execute(
            "TRUNCATE daily, daily_basic, adj_factor, trade_cal, stock_basic, namechange, "
            "index_daily RESTART IDENTITY CASCADE"
        )
    store.close_pools()


# ── Catalog ───────────────────────────────────────────────────────────


def test_catalog_entries_are_complete():
    from backend.datafeed import catalog

    assert catalog.CATALOG
    for dataset in catalog.CATALOG:
        assert dataset.name and dataset.table
        assert dataset.fields, dataset.name
        assert dataset.primary_key, dataset.name
        assert dataset.cursor in dataset.fields, dataset.name
        assert dataset.status in ("ready", "pending", "blocked")
        if dataset.status == "ready":
            assert dataset.providers, dataset.name
        if dataset.status == "blocked":
            assert not dataset.providers or dataset.name == "index_weight"


def test_catalog_mirrors_tushare_api_names():
    from backend.datafeed import catalog

    by_name = {d.name: d for d in catalog.CATALOG}
    assert by_name["daily"].tushare_api == "daily"
    assert by_name["adj_factor"].tushare_api == "adj_factor"
    assert by_name["daily"].fields[:3] == ("ts_code", "trade_date", "open")


def test_mirror_ddl_has_primary_key():
    from backend.datafeed import catalog, store

    ddl = store.mirror_ddl("daily")
    assert "CREATE TABLE IF NOT EXISTS daily" in ddl
    assert "PRIMARY KEY (ts_code, trade_date)" in ddl
    assert "trade_date date" in ddl
    assert catalog.get("nope") is None


# ── Providers ─────────────────────────────────────────────────────────


def test_provider_status_is_reported():
    from backend.datafeed.providers.registry import provider_status

    statuses = {s["name"]: s for s in provider_status()}
    assert "baostock" in statuses and "tushare" in statuses
    for status in statuses.values():
        assert "installed" in status and "configured" in status
        assert status["capabilities"]


def test_unknown_provider_is_none():
    from backend.datafeed.providers.registry import get_provider

    assert get_provider("nope") is None


# ── Field semantics ───────────────────────────────────────────────────


def test_limit_mult_rules():
    from backend.datafeed.fields import limit_mult

    assert limit_mult("600000.SH", 0, "20260101", "20200101") == (1.10, 0.90)
    assert limit_mult("600000.SH", 1, "20260101", "20200101") == (1.05, 0.95)
    assert limit_mult("300001.SZ", 0, "20200101", "20100101") == (1.10, 0.90)
    assert limit_mult("300001.SZ", 0, "20260101", "20100101") == (1.20, 0.80)
    assert limit_mult("688001.SH", 0, "20260101", "20200101") == (1.20, 0.80)
    assert limit_mult("600000.SH", 0, "20240111", "20240111") == (1.44, 0.64)
    assert limit_mult("600000.SH", 0, "20260101", "20240112") == (1.10, 0.90)


def test_factor_chain_starts_at_one_and_chains():
    from backend.datafeed.fields import factor_chain

    raw_close = np.array([10.0, 11.0, 12.0])
    raw_pre = np.array([10.0, 10.0, 11.0])
    factors = factor_chain(raw_close, raw_pre, None)
    assert factors[0] == 1.0
    assert factors[1] == 10.0 / 10.0
    assert factors[2] == 11.0 / 11.0


def test_build_fields_uses_the_factor():
    from backend.datafeed.fields import build_fields_from_daily

    df = pd.DataFrame(
        {
            "ts_code": ["600000.SH", "600000.SH"],
            "trade_date": ["2026-01-02", "2026-01-05"],
            "open": [10.0, 11.0],
            "high": [10.5, 11.5],
            "low": [9.5, 10.5],
            "close": [10.0, 11.0],
            "pre_close": [9.8, 10.0],
            "pct_chg": [2.0, 10.0],
            "vol": [100.0, 200.0],
            "amount": [1000.0, 2200.0],
        }
    )
    out = build_fields_from_daily(df, "600000.SH", list_date="20200101")
    assert out["factor"].iloc[0] == 1.0
    assert out["close"].iloc[0] == 10.0
    assert out["volume"].iloc[0] == 10000.0
    assert out["amount"].iloc[0] == 1000.0 * 1000.0
    assert out["limit_up_price"].iloc[0] == 10.78  # 9.8 * 1.10


# ── Storage ───────────────────────────────────────────────────────────


def test_mirror_upsert_and_coverage(mirror_db):
    rows = pd.DataFrame(
        {
            "ts_code": ["600000.SH", "600000.SH"],
            "trade_date": ["2026-01-02", "2026-01-05"],
            "open": [10.0, 11.0],
            "high": [10.5, 11.5],
            "low": [9.5, 10.5],
            "close": [10.0, 11.0],
            "pre_close": [9.8, 10.0],
            "change": [0.2, 1.0],
            "pct_chg": [2.0, 10.0],
            "vol": [100.0, 200.0],
            "amount": [1000.0, 2200.0],
        }
    )
    written = mirror_db.upsert_mirror("daily", rows)
    assert written == 2
    coverage = mirror_db.mirror_coverage("daily")
    assert coverage["rows"] == 2
    assert coverage["min_date"] == "2026-01-02"
    assert coverage["max_date"] == "2026-01-05"

    # Re-writing the same rows must not duplicate them.
    mirror_db.upsert_mirror("daily", rows)
    assert mirror_db.mirror_coverage("daily")["rows"] == 2


# ── API ───────────────────────────────────────────────────────────────


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from backend.dashboard.app import app

    with TestClient(app) as test_client:
        yield test_client


def test_datasets_endpoint_lists_the_catalog(client):
    response = client.get("/api/data/datasets")
    assert response.status_code == 200
    names = [d["name"] for d in response.json()["datasets"]]
    assert "daily" in names
    assert "quarterly_financial" in names


def test_sources_endpoint_reports_state(client):
    response = client.get("/api/data/sources")
    assert response.status_code == 200
    sources = {s["name"] for s in response.json()["sources"]}
    assert {"baostock", "tushare"} <= sources


def test_health_endpoint_reports_a_summary(client):
    response = client.get("/api/data/health")
    assert response.status_code == 200
    assert "summary" in response.json()


def test_sync_rejects_unknown_dataset(client):
    response = client.post("/api/data/sync", json={"datasets": ["not_a_dataset"]})
    assert response.status_code == 400


def test_sync_rejects_blocked_dataset(client):
    response = client.post("/api/data/sync", json={"datasets": ["index_weight"]})
    assert response.status_code == 409


def test_sync_runs_with_a_stub_provider(monkeypatch, mirror_db):
    from backend.datafeed import sync
    from backend.datafeed.providers import base as provider_base

    class StubProvider:
        name = "stub"
        label = "Stub"

        def capabilities(self):
            return ["daily"]

        def status(self):
            return provider_base.ProviderStatus(name="stub", label="Stub", installed=True)

        def fetch_daily(self, start, end, symbols=None):
            return pd.DataFrame(
                {
                    "ts_code": ["600000.SH"],
                    "trade_date": ["2026-01-02"],
                    "open": [10.0],
                    "high": [10.5],
                    "low": [9.5],
                    "close": [10.0],
                    "pre_close": [9.8],
                    "pct_chg": [2.0],
                    "vol": [100.0],
                    "amount": [1000.0],
                }
            )

    monkeypatch.setattr(
        "backend.datafeed.providers.registry.get_provider", lambda name: StubProvider()
    )
    monkeypatch.setattr(sync, "derive_adjusted", lambda daily: pd.DataFrame())
    monkeypatch.setattr(sync.store, "upsert_adjusted", lambda df: 0)
    monkeypatch.setattr(sync.store, "record_run", lambda *a, **k: None)

    rows = sync.sync_daily(StubProvider(), "2026-01-01", "2026-01-05", ["600000.SH"])
    assert rows == 1
    assert mirror_db.mirror_coverage("daily")["rows"] == 1


def test_sync_state_round_trip():
    from backend.datafeed import sync

    sync.set_state(
        "daily",
        source="baostock",
        watermark="2026-01-05",
        last_status="ok",
        rows_loaded=10,
    )
    state = sync.dataset_state("daily")
    assert state["source"] == "baostock"
    assert state["rows_loaded"] == 10
    execute("DELETE FROM data_sync_state WHERE dataset=%s", ("daily",))
    assert query("SELECT count(*) AS n FROM data_sync_runs")[0]["n"] >= 0
