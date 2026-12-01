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
            "INSERT INTO factor_ic_metrics "
            "(factor_name, market, universe, interval, ic_mean, ic_ir, "
            "ic_positive_ratio, symbol_count, date_count) "
            "VALUES (%s, %s, %s, '1d', %s, %s, %s, %s, 100) "
            "ON CONFLICT (factor_name, market, universe, interval) "
            "DO UPDATE SET ic_mean=EXCLUDED.ic_mean",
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


def test_metrics_summary_scopes_by_interval(client):
    # Same factor computed on 1d and 1H must not collapse into one row.
    from backend.core.db import execute

    for interval, ic_mean in (("1d", 0.04), ("1H", -0.02)):
        execute(
            "INSERT INTO factor_ic_metrics "
            "(factor_name, market, universe, interval, ic_mean, ic_ir, "
            "ic_positive_ratio, symbol_count, date_count) "
            "VALUES (%s, %s, %s, %s, %s, 0.1, 0.5, 100, 100)",
            ("bulk_interval", "cn_a", "all", interval, ic_mean),
        )

    daily = client.get(
        "/api/factor/metrics/summary",
        params={"market": "cn_a", "universe": "all", "interval": "1d"},
    ).json()["metrics"]
    hourly = client.get(
        "/api/factor/metrics/summary",
        params={"market": "cn_a", "universe": "all", "interval": "1H"},
    ).json()["metrics"]
    assert daily["bulk_interval"]["ic_mean"] == pytest.approx(0.04)
    assert hourly["bulk_interval"]["ic_mean"] == pytest.approx(-0.02)


def test_factor_list_scopes_ic_by_interval(client):
    from backend.core.db import execute

    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, expression) "
        "VALUES ('FAC-INTERVAL', 'list_interval', '$close')"
    )
    for interval, ic_mean in (("1d", 0.04), ("1H", -0.02)):
        execute(
            "INSERT INTO factor_ic_metrics "
            "(factor_name, market, universe, interval, ic_mean, ic_ir, "
            "ic_positive_ratio, symbol_count, date_count) "
            "VALUES (%s, 'cn_a', 'all', %s, %s, 0.1, 0.5, 100, 100)",
            ("list_interval", interval, ic_mean),
        )

    resp = client.get(
        "/api/factor/", params={"market": "cn_a", "universe": "all", "interval": "1H"}
    )
    assert resp.status_code == 200
    row = next(r for r in resp.json()["factors"] if r["factor"] == "list_interval")
    assert row["ic_mean"] == pytest.approx(-0.02)


def test_metrics_summary_is_not_swallowed_by_the_factor_route(client):
    # '/{factor_name}' is registered after this route; a regression would answer
    # this path with an "unknown factor" 404 instead of a metrics payload.
    resp = client.get("/api/factor/metrics/summary")
    assert resp.status_code == 200
    assert "metrics" in resp.json()
