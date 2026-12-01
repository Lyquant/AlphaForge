"""Schema version marker and migration entry point.

The schema itself stays idempotent (``schema.sql`` can be re-applied), but a
deployment must be able to tell whether the expected version was applied.
Readiness returns 503 when the marker is missing or stale.
"""

from __future__ import annotations

from backend.core.db import execute, execute_one

NAME = "alphaforge"
SCHEMA_VERSION = 38


def record_version() -> None:
    execute(
        "INSERT INTO schema_migrations (name, version, applied_at) VALUES (%s, %s, NOW()) "
        "ON CONFLICT (name) DO UPDATE SET version=EXCLUDED.version, applied_at=NOW()",
        (NAME, SCHEMA_VERSION),
    )


def current_version() -> int | None:
    row = execute_one("SELECT version FROM schema_migrations WHERE name=%s", (NAME,))
    return int(row["version"]) if row else None


def is_current() -> bool:
    return current_version() == SCHEMA_VERSION


__all__ = ["NAME", "SCHEMA_VERSION", "current_version", "is_current", "record_version"]
