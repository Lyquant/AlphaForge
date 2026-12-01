"""Cross-factor comparison, IC correlation and multiple-testing correction."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _seed(client: TestClient, name: str, ic_mean: float, ic_std: float, values: list[float]):
    from backend.core.db import execute

    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, expression) "
        "VALUES (%s, %s, '$close')",
        (f"FAC-{name.upper()}", name),
    )
    execute(
        "INSERT INTO factor_ic_metrics "
        "(factor_name, market, universe, interval, ic_mean, ic_std, ic_ir, "
        " ic_positive_ratio, symbol_count, date_count) "
        "VALUES (%s, 'cn_a', 'all', '1d', %s, %s, 0.5, 0.6, 100, %s)",
        (name, ic_mean, ic_std, len(values)),
    )
    start = date(2026, 1, 1)
    for index, value in enumerate(values):
        execute(
            "INSERT INTO factor_ic_timeseries "
            "(factor_name, market, universe, interval, date, ic_value) "
            "VALUES (%s, 'cn_a', 'all', '1d', %s, %s)",
            (name, start + timedelta(days=index), value),
        )


@pytest.fixture
def three_factors(client):
    values = [0.03, 0.01, -0.02, 0.04, 0.02, -0.01, 0.05, 0.03, 0.0, 0.02] * 2
    _seed(client, "cmp_a", 0.02, 0.02, values)
    _seed(client, "cmp_b", 0.02, 0.02, values)
    _seed(client, "cmp_c", -0.02, 0.02, [-value for value in values])
    return client


def test_compare_returns_significance_and_correlation(three_factors: TestClient):
    resp = three_factors.post(
        "/api/factor/compare",
        json={
            "factor_names": ["cmp_a", "cmp_b", "cmp_c"],
            "market": "cn_a",
            "universe": "all",
            "interval": "1d",
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert [row["factor_name"] for row in payload["factors"]] == ["cmp_a", "cmp_b", "cmp_c"]
    for row in payload["factors"]:
        assert row["t_stat"] is not None
        assert row["p_value"] is not None
        assert row["q_value"] is not None
        assert row["ic_series"]

    matrix = payload["correlation"]["matrix"]
    assert matrix[0][1] == pytest.approx(1.0)
    assert matrix[0][2] == pytest.approx(-1.0)
    assert payload["correlation"]["counts"][0][1] == 20


def test_correlation_endpoint_reads_stored_ic(three_factors: TestClient):
    resp = three_factors.get(
        "/api/factor/correlation",
        params={"factors": "cmp_a,cmp_c", "market": "cn_a", "universe": "all", "interval": "1d"},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["method"] == "ic"
    assert payload["matrix"][0][1] == pytest.approx(-1.0)
    assert payload["rank_matrix"][0][1] == pytest.approx(-1.0)


def test_significance_applies_benjamini_hochberg(three_factors: TestClient):
    resp = three_factors.get(
        "/api/factor/significance",
        params={"market": "cn_a", "universe": "all", "interval": "1d", "alpha": 0.05},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["total"] == 3
    q_values = [row["q_value"] for row in payload["factors"]]
    assert all(value is not None for value in q_values)
    assert q_values == sorted(q_values)
    # A q-value can never exceed the raw p-value for the same test.
    by_name = {row["factor_name"]: row for row in payload["factors"]}
    assert by_name["cmp_a"]["q_value"] >= by_name["cmp_a"]["p_value"]


def test_correlation_requires_two_factors(three_factors: TestClient):
    resp = three_factors.get(
        "/api/factor/correlation",
        params={"factors": "cmp_a", "market": "cn_a", "universe": "all"},
    )
    assert resp.status_code == 400
