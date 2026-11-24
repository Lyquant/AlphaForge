"""Idempotency keys for mutating HTTP operations.

A key is scoped to ``(project, scope, key)``, carries a hash of the request
body, and is claimed atomically before the mutation runs. The completed
response is stored as JSON-safe data and replayed on retry.
"""

from __future__ import annotations

import hashlib
import json
import logging

from psycopg.types.json import Jsonb

from backend.core.db import execute, execute_one, execute_returning

logger = logging.getLogger(__name__)


class IdempotencyConflict(RuntimeError):
    """The same key was reused with a different request body."""


def request_hash(payload) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _jsonb(value: dict) -> Jsonb:
    return Jsonb(value, dumps=lambda obj: json.dumps(obj, default=str))


def claim(
    project: str,
    scope: str,
    key: str,
    *,
    request_hash: str = "",
) -> tuple[bool, dict | None]:
    """Atomically claim a key.

    Returns ``(claimed, prior_response)``. ``claimed=False`` with a response
    means the operation already completed and the caller should replay it;
    ``claimed=False`` with no response means another request is in flight.
    """
    if not key:
        return True, None
    rows = execute_returning(
        "INSERT INTO idempotency_keys (project, scope, key, request_hash, status) "
        "VALUES (%s, %s, %s, %s, 'pending') "
        "ON CONFLICT (project, scope, key) DO NOTHING RETURNING project",
        (project, scope, key, request_hash),
    )
    if rows:
        return True, None
    row = execute_one(
        "SELECT request_hash, status, response FROM idempotency_keys "
        "WHERE project=%s AND scope=%s AND key=%s",
        (project, scope, key),
    )
    if not row:
        return True, None
    if request_hash and row.get("request_hash") and row["request_hash"] != request_hash:
        raise IdempotencyConflict("the same idempotency key was used with a different body")
    if row["status"] == "completed":
        return False, dict(row["response"] or {})
    return False, None


def complete(project: str, scope: str, key: str, response: dict) -> None:
    if not key:
        return
    execute(
        "UPDATE idempotency_keys SET status='completed', response=%s "
        "WHERE project=%s AND scope=%s AND key=%s",
        (_jsonb(response), project, scope, key),
    )


def release(project: str, scope: str, key: str) -> None:
    """Drop a pending claim after a failed mutation so a retry can run."""
    if not key:
        return
    execute(
        "DELETE FROM idempotency_keys WHERE project=%s AND scope=%s AND key=%s "
        "AND status='pending'",
        (project, scope, key),
    )


def lookup(
    project: str, scope: str, key: str, *, request_hash: str = ""
) -> dict | None:
    if not key:
        return None
    row = execute_one(
        "SELECT request_hash, status, response FROM idempotency_keys "
        "WHERE project=%s AND scope=%s AND key=%s",
        (project, scope, key),
    )
    if not row:
        return None
    if request_hash and row.get("request_hash") and row["request_hash"] != request_hash:
        raise IdempotencyConflict("the same idempotency key was used with a different body")
    return dict(row["response"] or {}) if row["status"] == "completed" else None


def remember(project: str, scope: str, key: str, response: dict) -> None:
    """Backward-compatible write used by older callers."""
    complete(project, scope, key, response)


def purge(older_than_days: int = 7) -> int:
    return execute(
        "DELETE FROM idempotency_keys WHERE created_at < NOW() - (%s || ' days')::interval",
        (int(older_than_days),),
    )


__all__ = [
    "IdempotencyConflict",
    "claim",
    "complete",
    "lookup",
    "purge",
    "release",
    "remember",
    "request_hash",
]
