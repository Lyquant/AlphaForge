"""Tests for the system settings API, including the Data section."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def test_data_section_has_complete_defaults(client: TestClient):
    data = client.get("/api/system/settings").json()["data"]
    assert data["providers"]["primary"] == "baostock"
    assert data["providers"]["fallback"] == "tushare"
    assert "baostock" in data["providers"]["enabled"]
    assert data["schedule"]["time"] == "18:20"
    assert data["sync"]["lookback_days"] > 0
    assert "daily" in data["sync"]["datasets"]
    assert data["market"]["benchmark"] == "000300.SH"


def test_data_section_round_trips_into_the_runtime_setting(client: TestClient):
    data = client.get("/api/system/settings/data").json()
    original = data["schedule"]["time"]
    data["schedule"]["time"] = "19:05"
    updated = client.put("/api/system/settings/data", json=data)
    assert updated.status_code == 200, updated.text
    assert client.get("/api/system/settings/data").json()["schedule"]["time"] == "19:05"

    from backend.datafeed.config import get_data_setting

    assert get_data_setting("schedule.time", "") == "19:05"

    data["schedule"]["time"] = original
    client.put("/api/system/settings/data", json=data)
