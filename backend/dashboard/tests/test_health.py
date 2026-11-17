"""Tests for /health/live and /health/ready probes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


class TestLiveness:
    def test_live_returns_200(self, client: TestClient):
        r = client.get("/health/live")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"
        assert "version" in r.json()

    def test_legacy_health_alias(self, client: TestClient):
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


class TestReadiness:
    def test_ready_reports_database(self, client: TestClient):
        r = client.get("/health/ready")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "ok"
        assert body["checks"]["database"]["status"] == "ok"
        assert body["checks"]["database"]["tables"] > 0

    def test_ready_returns_503_when_database_is_down(self, client: TestClient, monkeypatch):
        monkeypatch.setattr("backend.core.db.is_available", lambda: False)

        r = client.get("/health/ready")
        assert r.status_code == 503
        body = r.json()
        assert body["status"] == "degraded"
        assert body["checks"]["database"]["status"] == "down"
