"""Startup configuration validation and environment separation."""

from __future__ import annotations

import os


def app_env() -> str:
    return os.getenv("APP_ENV", "dev").strip().lower()


def schema_auto_init() -> bool:
    """Whether the app may apply ``schema.sql`` at startup.

    Dev defaults to true for convenience. Production/staging default to false:
    schema changes go through ``scripts/migrate.py``, and startup only verifies
    the recorded version (readiness fails on a stale one).
    """
    raw = os.getenv("SCHEMA_AUTO_INIT", "").strip().lower()
    if raw:
        return raw in ("1", "true", "yes", "on")
    return app_env() not in ("prod", "production", "staging")


def validate_startup() -> list[str]:
    """Return the production blockers; an empty list means safe to boot."""
    env = app_env()
    if env not in ("prod", "production", "staging"):
        return []
    problems: list[str] = []
    from backend.auth_tokens import is_required

    if not is_required():
        problems.append(
            "REQUIRE_API_TOKEN must be true (or ALPHAFORGE_API_TOKEN set) outside dev"
        )
    if os.getenv("LOG_FORMAT", "json").strip().lower() != "json":
        problems.append("LOG_FORMAT must be 'json' outside dev")
    if not os.getenv("CORS_ORIGIN", "").strip():
        problems.append("CORS_ORIGIN must list the frontend origin outside dev")
    dsn = os.getenv("DATABASE_URL", "")
    if not dsn:
        problems.append("DATABASE_URL is required")
    elif "localhost" in dsn or "127.0.0.1" in dsn:
        problems.append("DATABASE_URL must point at a managed database outside dev")
    if not os.getenv("MARKET_DATABASE_URL", "").strip():
        problems.append("MARKET_DATABASE_URL is required")
    return problems


__all__ = ["app_env", "schema_auto_init", "validate_startup"]
