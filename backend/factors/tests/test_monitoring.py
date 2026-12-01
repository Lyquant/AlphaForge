"""Monitoring aggregates by interval instead of mixing stored IC series."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _seed(factor_name: str, interval: str, base: float, periods: int = 30) -> None:
    from backend.core.db import execute

    start = date(2026, 1, 1)
    for index in range(periods):
        execute(
            "INSERT INTO factor_ic_timeseries "
            "(factor_name, market, universe, interval, date, ic_value) "
            "VALUES (%s, 'cn_a', 'all', %s, %s, %s)",
            (factor_name, interval, start + timedelta(days=index), base + (index % 3) * 0.001),
        )


def test_overview_aggregates_per_interval(client: TestClient):
    _seed("mon_daily", "1d", 0.02)
    _seed("mon_hourly", "1H", -0.01)

    daily = client.get(
        "/api/factor/monitoring/overview",
        params={"market": "cn_a", "universe": "all", "interval": "1d"},
    ).json()
    hourly = client.get(
        "/api/factor/monitoring/overview",
        params={"market": "cn_a", "universe": "all", "interval": "1H"},
    ).json()

    daily_rows = [row for row in daily["factors"] if row["factor_name"] == "mon_daily"]
    hourly_rows = [row for row in hourly["factors"] if row["factor_name"] == "mon_daily"]
    assert len(daily_rows) == 1
    assert daily_rows[0]["interval"] == "1d"
    assert daily_rows[0]["n_dates"] == 30
    assert set(daily_rows[0]["windows"]) == {"20", "60", "120"}
    assert daily_rows[0]["ic_mean"] == pytest.approx(0.021, abs=0.002)
    assert hourly_rows == []

    hourly_rows = [row for row in hourly["factors"] if row["factor_name"] == "mon_hourly"]
    assert len(hourly_rows) == 1
    assert hourly_rows[0]["interval"] == "1H"


def test_check_writes_the_checked_interval(client: TestClient):
    _seed("mon_check", "1d", 0.03)

    checked = client.post(
        "/api/factor/monitoring/check",
        params={
            "factor_name": "mon_check",
            "market": "cn_a",
            "universe": "all",
            "interval": "1d",
        },
    )
    assert checked.status_code == 200, checked.text
    assert checked.json()["interval"] == "1d"

    daily = client.get(
        "/api/factor/monitoring/history",
        params={"factor_name": "mon_check", "interval": "1d"},
    ).json()["history"]
    hourly = client.get(
        "/api/factor/monitoring/history",
        params={"factor_name": "mon_check", "interval": "1H"},
    ).json()["history"]
    assert daily and daily[0]["interval"] == "1d"
    assert hourly == []
