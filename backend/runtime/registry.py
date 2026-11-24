"""Storage for user-authored Python indicators and strategies."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from psycopg.types.json import Jsonb

from backend.core import db
from backend.runtime.validator import assert_valid

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
STATUSES = ("draft", "validated", "approved", "active", "disabled")


class ScriptError(ValueError):
    """Raised for invalid keys, duplicate names or illegal status changes."""


def _hash(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if key != "source"}


_LIST_SQL = """
    SELECT s.script_key, s.kind, s.name, s.source_hash, s.status, s.version, s.author,
           s.inputs_schema, s.outputs_schema, s.error, s.created_at, s.updated_at,
           run.status AS last_run_status,
           run.started_at AS last_run_at,
           run.duration_ms AS last_run_ms
    FROM python_scripts s
    LEFT JOIN LATERAL (
        SELECT status, started_at, duration_ms
        FROM script_runs r
        WHERE r.script_key = s.script_key
        ORDER BY r.id DESC
        LIMIT 1
    ) run ON TRUE
"""


def list_scripts(kind: str | None = None) -> list[dict[str, Any]]:
    if kind:
        return db.query(
            _LIST_SQL + " WHERE s.kind = %s ORDER BY s.updated_at DESC",
            (kind,),
        )
    return db.query(_LIST_SQL + " ORDER BY s.updated_at DESC")


def get_script(key: str) -> dict[str, Any] | None:
    return db.execute_one("SELECT * FROM python_scripts WHERE script_key = %s", (key,))


def active_script(key: str) -> dict[str, Any] | None:
    return db.execute_one(
        "SELECT * FROM python_scripts WHERE script_key = %s AND status = 'active'",
        (key,),
    )


def create_script(
    key: str,
    name: str,
    source: str,
    *,
    kind: str = "indicator",
    author: str = "",
    note: str = "",
) -> dict[str, Any]:
    key = (key or "").strip().lower()
    if not KEY_RE.match(key):
        raise ScriptError("key must match [a-z][a-z0-9_]{2,63}")
    if kind not in ("indicator", "strategy"):
        raise ScriptError("kind must be indicator or strategy")
    label = (name or "").strip() or key
    assert_valid(source)
    if get_script(key):
        raise ScriptError(f"script '{key}' already exists")
    digest = _hash(source)
    db.execute(
        "INSERT INTO python_scripts "
        "(script_key, kind, name, source, source_hash, status, version, author) "
        "VALUES (%s, %s, %s, %s, %s, 'draft', 1, %s)",
        (key, kind, label, source, digest, (author or "").strip()),
    )
    db.execute(
        "INSERT INTO python_script_versions "
        "(script_key, version, source, source_hash, note) VALUES (%s, 1, %s, %s, %s)",
        (key, source, digest, (note or "created").strip()),
    )
    return get_script(key) or {}


def update_script(
    key: str,
    source: str,
    *,
    note: str = "",
    author: str = "",
) -> dict[str, Any]:
    existing = get_script(key)
    if existing is None:
        raise ScriptError(f"script '{key}' does not exist")
    assert_valid(source)
    digest = _hash(source)
    version = int(existing["version"]) + 1
    db.execute(
        "INSERT INTO python_script_versions "
        "(script_key, version, source, source_hash, note) VALUES (%s, %s, %s, %s, %s)",
        (key, version, source, digest, (note or "updated").strip()),
    )
    db.execute(
        "UPDATE python_scripts SET source = %s, source_hash = %s, version = %s, "
        "status = 'draft', error = '', author = CASE WHEN %s = '' THEN author ELSE %s END, "
        "updated_at = now() WHERE script_key = %s",
        (source, digest, version, (author or "").strip(), (author or "").strip(), key),
    )
    return get_script(key) or {}


def save_validation(
    key: str,
    *,
    meta: dict[str, Any],
    inputs: list[dict[str, Any]],
    outputs: list[Any],
    requires: list[str] | None = None,
) -> dict[str, Any]:
    existing = get_script(key)
    status = "active" if existing and existing.get("status") == "active" else "validated"
    db.execute(
        "UPDATE python_scripts SET status = %s, error = '', "
        "meta = %s, requires = %s, inputs_schema = %s, outputs_schema = %s, "
        "updated_at = now() WHERE script_key = %s",
        (status, Jsonb(meta), Jsonb(requires or []), Jsonb(inputs), Jsonb(outputs), key),
    )
    return get_script(key) or {}


def save_validation_error(key: str, message: str) -> dict[str, Any]:
    db.execute(
        "UPDATE python_scripts SET status = 'draft', error = %s, updated_at = now() "
        "WHERE script_key = %s",
        (message[:2000], key),
    )
    return get_script(key) or {}


def set_status(key: str, status: str) -> dict[str, Any]:
    if status not in STATUSES:
        raise ScriptError(f"status must be one of {', '.join(STATUSES)}")
    existing = get_script(key)
    if existing is None:
        raise ScriptError(f"script '{key}' does not exist")
    if status == "active" and existing["status"] not in ("validated", "approved", "active"):
        raise ScriptError("validate the script before activating it")
    db.execute(
        "UPDATE python_scripts SET status = %s, updated_at = now() WHERE script_key = %s",
        (status, key),
    )
    return get_script(key) or {}


def delete_script(key: str) -> bool:
    return db.execute("DELETE FROM python_scripts WHERE script_key = %s", (key,)) > 0


def list_versions(key: str) -> list[dict[str, Any]]:
    return db.query(
        "SELECT version, source_hash, note, created_at FROM python_script_versions "
        "WHERE script_key = %s ORDER BY version DESC",
        (key,),
    )


def get_version(key: str, version: int) -> dict[str, Any] | None:
    return db.execute_one(
        "SELECT script_key, version, source, source_hash, note, created_at "
        "FROM python_script_versions WHERE script_key = %s AND version = %s",
        (key, int(version)),
    )


def rollback(key: str, version: int, note: str = "") -> dict[str, Any]:
    existing = get_script(key)
    if existing is None:
        raise ScriptError(f"script '{key}' does not exist")
    target = get_version(key, version)
    if target is None:
        raise ScriptError(f"version {version} does not exist")
    new_version = int(existing["version"]) + 1
    digest = str(target["source_hash"])
    db.execute(
        "INSERT INTO python_script_versions "
        "(script_key, version, source, source_hash, note) VALUES (%s, %s, %s, %s, %s)",
        (key, new_version, target["source"], digest, (note or f"rollback to v{version}")[:200]),
    )
    db.execute(
        "UPDATE python_scripts SET source = %s, source_hash = %s, version = %s, "
        "status = 'draft', error = '', updated_at = now() WHERE script_key = %s",
        (target["source"], digest, new_version, key),
    )
    return get_script(key) or {}


def record_alerts(key: str, version: int, alerts: list[dict[str, Any]]) -> int:
    rows = [
        (
            key,
            version,
            int(alert.get("index") or 0),
            str(alert.get("date") or ""),
            str(alert.get("message") or "")[:500],
        )
        for alert in alerts
    ]
    if not rows:
        return 0
    db.execute_values(
        None,
        "INSERT INTO script_alerts (script_key, version, bar_index, bar_time, message) VALUES %s",
        rows,
    )
    return len(rows)


def list_runs(key: str, limit: int = 50) -> list[dict[str, Any]]:
    return db.query(
        "SELECT id, script_key, version, status, market, symbol, started_at, finished_at, "
        "duration_ms, error, stats FROM script_runs WHERE script_key = %s "
        "ORDER BY id DESC LIMIT %s",
        (key, max(1, min(500, int(limit)))),
    )


def list_alerts(key: str, limit: int = 100) -> list[dict[str, Any]]:
    return db.query(
        "SELECT id, script_key, version, bar_index, bar_time, message, created_at "
        "FROM script_alerts WHERE script_key = %s ORDER BY id DESC LIMIT %s",
        (key, max(1, min(1000, int(limit)))),
    )


def record_run(
    key: str,
    version: int,
    *,
    market: str,
    symbol: str,
    status: str,
    duration_ms: int,
    error: str = "",
    stats: dict[str, Any] | None = None,
) -> None:
    db.execute(
        "INSERT INTO script_runs "
        "(script_key, version, status, market, symbol, started_at, finished_at, "
        "duration_ms, error, stats) "
        "VALUES (%s, %s, %s, %s, %s, now(), now(), %s, %s, %s)",
        (key, version, status, market, symbol, duration_ms, error[:2000], Jsonb(stats or {})),
    )


__all__ = [
    "KEY_RE",
    "STATUSES",
    "ScriptError",
    "active_script",
    "create_script",
    "delete_script",
    "get_script",
    "list_alerts",
    "list_runs",
    "list_scripts",
    "list_versions",
    "record_alerts",
    "record_run",
    "rollback",
    "save_validation",
    "save_validation_error",
    "set_status",
    "update_script",
]
