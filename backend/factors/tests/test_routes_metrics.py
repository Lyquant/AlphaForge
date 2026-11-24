"""The list page's IC columns come from one bulk call, not one call per factor."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _seed(rows):
    from backend.core.db import execute

    for factor_name, market, universe, ic_mean, ic_ir, hit, symbols in rows:
        execute(
            "INSERT INTO factor_ic_metrics (factor_name, market, universe, ic_mean, ic_ir, "
            "ic_positive_ratio, symbol_count, date_count) VALUES (%s, %s, %s, %s, %s, %s, %s, 100) "
            "ON CONFLICT (factor_name, market, universe) DO UPDATE SET ic_mean=EXCLUDED.ic_mean",
            (factor_name, market, universe, ic_mean, ic_ir, hit, symbols),
        )


def test_metrics_summary_is_one_row_per_factor(client):
    _seed(
        [
            ("bulk_a", "cn_a", "csi300", 0.04, 0.5, 0.55, 300),
            ("bulk_b", "cn_a", "csi300", -0.02, -0.3, 0.45, 300),
        ]
    )
    resp = client.get("/api/factor/metrics/summary", params={"market": "cn_a"})
    assert resp.status_code == 200
    metrics = resp.json()["metrics"]
    assert metrics["bulk_a"]["ic_mean"] == pytest.approx(0.04)
    assert metrics["bulk_a"]["ic_positive_ratio"] == pytest.approx(0.55)
    assert metrics["bulk_b"]["best_ic"] == pytest.approx(-0.02)


def test_metrics_summary_filters_by_market(client):
    _seed([("bulk_c", "us", "all", 0.03, 0.2, 0.52, 5)])
    assert "bulk_c" not in client.get(
        "/api/factor/metrics/summary", params={"market": "cn_a"}
    ).json()["metrics"]
    assert client.get("/api/factor/metrics/summary", params={"market": "us"}).json()[
        "metrics"
    ]["bulk_c"]["ic_mean"] == pytest.approx(0.03)


def test_metrics_summary_is_not_swallowed_by_the_factor_route(client):
    # '/{factor_name}' is registered after this route; a regression would answer
    # this path with an "unknown factor" 404 instead of a metrics payload.
    resp = client.get("/api/factor/metrics/summary")
    assert resp.status_code == 200
    assert "metrics" in resp.json()
