"""Production operations: schema marker, retention, metrics, rate limits, config."""

from __future__ import annotations

import os

from backend.core import metrics, ratelimit, retention
from backend.core.schema_version import SCHEMA_VERSION, current_version


def test_schema_version_is_recorded():
    assert current_version() == SCHEMA_VERSION


def test_metrics_render_includes_schema_and_http_counters():
    metrics.observe("GET", "/test/route", 200, 0.01)
    text = metrics.render()
    assert f"alphaforge_schema_version {SCHEMA_VERSION}" in text
    assert 'alphaforge_http_requests_total{method="GET",route="/test/route",status="200"}' in text


def test_postgres_rate_limiter_counts_down():
    old = os.environ.get("RATE_LIMIT_BACKEND")
    os.environ["RATE_LIMIT_BACKEND"] = "postgres"
    try:
        assert ratelimit.check("test-bucket", 2, 60)[0] is True
        assert ratelimit.check("test-bucket", 2, 60)[0] is True
        allowed, count = ratelimit.check("test-bucket", 2, 60)
        assert allowed is False
        assert count == 3
    finally:
        if old is None:
            os.environ.pop("RATE_LIMIT_BACKEND", None)
        else:
            os.environ["RATE_LIMIT_BACKEND"] = old


def test_retention_purge_runs():
    removed = retention.purge()
    assert isinstance(removed, dict)


def test_production_config_validation(monkeypatch):
    from backend.core.config import validate_startup

    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.delenv("REQUIRE_API_TOKEN", raising=False)
    monkeypatch.delenv("ALPHAFORGE_API_TOKEN", raising=False)
    monkeypatch.delenv("ALPHAFORGE_API_TOKEN_FILE", raising=False)
    monkeypatch.delenv("CORS_ORIGIN", raising=False)
    problems = validate_startup()
    assert any("REQUIRE_API_TOKEN" in item for item in problems)
    assert any("CORS_ORIGIN" in item for item in problems)
