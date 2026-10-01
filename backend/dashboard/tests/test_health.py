"""Tests for /health/live and /health/ready probes."""

from __future__ import annotations

import importlib
import sys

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
    def test_ready_reports_qlib_when_enabled(self, client: TestClient, monkeypatch):
        # Default compute_enabled=true with no QLIB_PROVIDER_URI — readiness
        # should flag Qlib as down.
        monkeypatch.delenv("QLIB_PROVIDER_URI", raising=False)
        r = client.get("/health/ready")
        assert r.status_code == 503
        body = r.json()
        assert body["status"] == "degraded"
        assert body["checks"]["database"]["status"] == "ok"
        assert body["checks"]["qlib_store"]["status"] == "down"
        assert "QLIB_PROVIDER_URI" in body["checks"]["qlib_store"]["error"]

    def test_ready_skips_qlib_when_disabled(self, monkeypatch):
        # In cloud mode the Qlib check is skipped, so readiness should pass
        # even without QLIB_PROVIDER_URI.
        monkeypatch.setenv("COMPUTE_ENABLED", "false")
        for mod in ["backend.factors.routes", "backend.dashboard.app"]:
            if mod in sys.modules:
                importlib.reload(sys.modules[mod])

        from backend.dashboard.app import app

        with TestClient(app) as c:
            r = c.get("/health/ready")
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["status"] == "ok"
            assert body["compute_enabled"] is False
            assert body["checks"]["qlib_store"]["status"] == "skipped"
