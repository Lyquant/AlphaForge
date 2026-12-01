"""Tests for routes_ingest — batch register and IC summary push.

Covers the idempotency contract: same batch_id + same factor set returns prior
result, same batch_id + different factor set returns 409, IC ingest is a no-op
when (factor, market, batch_id) was already ingested.

Runs against the PostgreSQL test database configured by the root conftest.
Tests clean up their own rows by prefix (`ingest_test_*`).
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """TestClient with auth disabled so tests focus on idempotency, not tokens."""
    os.environ.pop("REQUIRE_API_TOKEN", None)
    os.environ.pop("ALPHAFORGE_API_TOKEN", None)
    from backend.dashboard.app import app
    with TestClient(app) as c:
        yield c


def _cleanup(client: TestClient, prefix: str = "ingest_test_") -> None:
    """Wipe rows created by tests so reruns stay clean."""
    from backend.core.db import execute

    for table in ("factor_ic_timeseries", "factor_ic_metrics", "factor_change_log", "factor_registry"):
        execute(f"DELETE FROM {table} WHERE factor_name LIKE %s", (f"{prefix}%",))


@pytest.fixture(autouse=True)
def cleanup_around(client):
    _cleanup(client)
    yield
    _cleanup(client)


def _batch(batch_id: str | None = None, factors: list[dict] | None = None) -> dict:
    return {
        "batch_id": batch_id or str(uuid.uuid4()),
        "factors": factors or [],
    }


def test_batch_register_creates_factors(client: TestClient):
    body = _batch("test-create-001", [
        {"factor_name": "ingest_test_a", "expression": "$close/Ref($close,20)-1",
         "source": "alphagpt", "mined_by": "alphagpt", "miner_config_hash": "h1"},
        {"factor_name": "ingest_test_b", "expression": "Std($close,5)/$close",
         "source": "alphagen"},
    ])
    r = client.post("/api/factor/batch", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["batch_id"] == "test-create-001"
    assert out["created"] == 2
    assert out["skipped"] == 0
    assert out["rejected"] == 0
    assert {res["status"] for res in out["results"]} == {"created"}


def test_batch_idempotency_same_set_returns_prior(client: TestClient):
    batch_id = "test-idem-sameset-001"
    body = _batch(batch_id, [{"factor_name": "ingest_test_a", "expression": "$close"}])

    r1 = client.post("/api/factor/batch", json=body)
    assert r1.json()["created"] == 1

    # Same batch_id, same factor set, different expression — must NOT overwrite.
    body2 = _batch(batch_id, [{"factor_name": "ingest_test_a", "expression": "OVERWRITTEN"}])
    r2 = client.post("/api/factor/batch", json=body2)
    assert r2.status_code == 200
    assert r2.json()["created"] == 0
    assert r2.json()["skipped"] == 1

    detail = client.get("/api/factor/ingest_test_a")
    assert detail.json()["factor"]["expression"] == "$close", "expression was overwritten!"


def test_batch_idempotency_different_set_returns_409(client: TestClient):
    batch_id = "test-idem-diffset-001"
    body = _batch(batch_id, [{"factor_name": "ingest_test_a", "expression": "$close"}])
    r1 = client.post("/api/factor/batch", json=body)
    assert r1.status_code == 200

    body2 = _batch(batch_id, [{"factor_name": "ingest_test_z", "expression": "$close"}])
    r2 = client.post("/api/factor/batch", json=body2)
    assert r2.status_code == 409
    assert "ingest_test_z" in r2.json()["detail"] or "different" in r2.json()["detail"].lower()


def test_batch_rejects_illegal_batch_id(client: TestClient):
    body = _batch("bad;batch", [{"factor_name": "ingest_test_a", "expression": "$close"}])
    r = client.post("/api/factor/batch", json=body)
    assert r.status_code == 400
    assert "illegal" in r.json()["detail"].lower()


def test_batch_empty_factors_rejected(client: TestClient):
    body = _batch("test-empty-001", [])
    r = client.post("/api/factor/batch", json=body)
    assert r.status_code == 422  # Pydantic min_length=1


def test_ic_ingest_creates_then_idempotent(client: TestClient):
    client.post("/api/factor/batch", json=_batch("test-ic-001", [
        {"factor_name": "ingest_test_a", "expression": "$close"},
    ]))

    body = {
        "batch_id": "test-ic-summary-001",
        "stock_pool": "all",
        "ic_mean": 0.025,
        "ic_std": 0.08,
        "ic_ir": 0.31,
        "ic_positive_ratio": 0.55,
        "symbol_count": 5400,
        "date_count": 2400,
        "total_values": 12000000,
        "ic_series": [
            {"date": "2024-01-02", "ic_value": 0.01},
            {"date": "2024-01-03", "ic_value": 0.02},
        ],
    }
    r1 = client.put("/api/factor/ingest_test_a/ic", json=body)
    assert r1.status_code == 200, r1.text
    assert r1.json()["status"] == "ingested"
    assert r1.json()["series_written"] == 2

    # Same (factor, market, batch_id) — no-op, returns existing.
    body2 = {**body, "ic_mean": 0.99}
    r2 = client.put("/api/factor/ingest_test_a/ic", json=body2)
    assert r2.status_code == 200
    assert r2.json()["status"] == "exists"


def test_ic_ingest_404_for_unknown_factor(client: TestClient):
    body = {"batch_id": "x", "stock_pool": "all", "ic_mean": 0.01}
    r = client.put("/api/factor/nonexistent_xyz/ic", json=body)
    assert r.status_code == 404
    assert "not found" in r.json()["detail"].lower()


def test_ic_ingest_overwrites_when_batch_id_differs(client: TestClient):
    client.post("/api/factor/batch", json=_batch("test-ic-overwrite", [
        {"factor_name": "ingest_test_a", "expression": "$close"},
    ]))

    r1 = client.put("/api/factor/ingest_test_a/ic", json={
        "batch_id": "ic-batch-A", "stock_pool": "all", "ic_mean": 0.01,
    })
    assert r1.json()["status"] == "ingested"

    r2 = client.put("/api/factor/ingest_test_a/ic", json={
        "batch_id": "ic-batch-B", "stock_pool": "all", "ic_mean": 0.05,
    })
    assert r2.json()["status"] == "ingested"

    detail = client.get("/api/factor/ingest_test_a")
    metrics = detail.json().get("libraries", [])
    assert metrics, "expected at least one IC summary row"
    assert abs(metrics[0]["ic_mean"] - 0.05) < 1e-6, "later batch should overwrite earlier"


def test_ic_ingest_scopes_by_interval(client: TestClient):
    client.post("/api/factor/batch", json=_batch("test-ic-interval", [
        {"factor_name": "ingest_interval_a", "expression": "$close"},
    ]))

    for interval, batch_id, ic_mean in (
        ("1d", "ic-int-daily", 0.02),
        ("1H", "ic-int-hourly", -0.09),
    ):
        resp = client.put("/api/factor/ingest_interval_a/ic", json={
            "batch_id": batch_id,
            "universe": "all",
            "interval": interval,
            "ic_mean": ic_mean,
        })
        assert resp.json()["status"] == "ingested", resp.text

    daily = client.get("/api/factor/ingest_interval_a", params={"interval": "1d"}).json()
    hourly = client.get("/api/factor/ingest_interval_a", params={"interval": "1H"}).json()
    assert [row["ic_mean"] for row in daily["libraries"]] == pytest.approx([0.02])
    assert [row["ic_mean"] for row in hourly["libraries"]] == pytest.approx([-0.09])


def test_list_factor_exposes_provenance_fields(client: TestClient):
    client.post("/api/factor/batch", json=_batch("test-prov", [
        {
            "factor_name": "ingest_test_a",
            "expression": "$close",
            "source": "alphagpt",
            "mined_by": "alphagpt-v3",
            "miner_config_hash": "abc123",
            "tags": ["run-2026-10"],
        },
    ]))
    listing = client.get("/api/factor/?q=ingest_test_a").json()
    assert listing["factors"], "expected at least one factor"
    f = listing["factors"][0]
    assert f["mined_by"] == "alphagpt-v3"
    assert f["miner_config_hash"] == "abc123"
    assert f["batch_id"] == "test-prov"
    assert "run-2026-10" in f["tags"]
