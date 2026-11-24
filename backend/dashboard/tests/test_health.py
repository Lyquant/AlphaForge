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


class TestApiSlashRedirect:
    def test_collection_without_trailing_slash_redirects(self, client: TestClient):
        r = client.get("/api/jobs?limit=1", follow_redirects=False)
        assert r.status_code == 307
        assert r.headers["location"].endswith("/api/jobs/?limit=1")
        assert client.get("/api/jobs/").status_code == 200

    def test_unknown_api_path_stays_404(self, client: TestClient):
        assert client.get("/api/no-such-endpoint").status_code == 404


class TestReadiness:
    def test_ready_reports_database(self, client: TestClient):
        r = client.get("/health/ready")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "ok"
        assert body["checks"]["database"]["status"] == "ok"
        assert body["checks"]["database"]["tables"] > 0
        assert body["checks"]["schema"]["status"] == "ok"

    def test_ready_returns_503_when_database_is_down(self, client: TestClient, monkeypatch):
        monkeypatch.setattr("backend.core.db.is_available", lambda: False)

        r = client.get("/health/ready")
        assert r.status_code == 503
        body = r.json()
        assert body["status"] == "degraded"
        assert body["checks"]["database"]["status"] == "down"

    def test_ready_requires_a_live_external_worker(self, client: TestClient, monkeypatch):
        from backend.core.jobs import heartbeat_worker

        monkeypatch.setenv("WORKER_MODE", "external")
        assert client.get("/health/ready").status_code == 503
        heartbeat_worker("test-worker", "backtest")
        assert client.get("/health/ready").status_code == 200

    def test_metrics_endpoint_exposes_gauges(self, client: TestClient):
        r = client.get("/api/system/metrics")
        assert r.status_code == 200
        assert "alphaforge_schema_version" in r.text
        assert "alphaforge_http_requests_total" in r.text
