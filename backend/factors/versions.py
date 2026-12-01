"""Factor definition versions.

Every create, expression edit, re-registration and restore appends a row to
``factor_versions`` and advances ``factor_registry.current_version``. IC rows
also carry the version and expression hash that produced them, so an old IC
series can be traced back to the definition it belongs to instead of silently
describing a factor that has since changed.
"""

from __future__ import annotations

import json
from typing import Any, cast

from psycopg.types.json import Jsonb

from backend.core.db import execute, execute_one, query, transaction
from backend.factors.engine import analysis_cache


def _processors(value) -> list[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return [str(v) for v in value] if isinstance(value, list) else []


def _same_definition(
    latest: dict | None,
    expression: str,
    processors: list[str],
    forward_period: int,
) -> bool:
    if not latest:
        return False
    return (
        str(latest.get("expression") or "") == expression
        and _processors(latest.get("processors")) == processors
        and int(latest.get("forward_period") or 1) == int(forward_period)
    )


def record_definition(
    factor_name: str,
    expression: str,
    processors: list[str] | None,
    forward_period: int,
    *,
    note: str = "",
    actor: str = "system",
) -> int:
    """Append a version when the definition changed; return the current version."""
    proc_list = _processors(processors)
    expression = str(expression or "").strip()
    period = max(1, int(forward_period or 1))
    with transaction() as conn:
        row = cast(
            dict[str, Any] | None,
            conn.execute(
                "SELECT current_version FROM factor_registry "
                "WHERE factor_name = %s AND deleted_at IS NULL FOR UPDATE",
                (factor_name,),
            ).fetchone(),
        )
        if not row:
            raise LookupError(f"unknown factor '{factor_name}'")
        latest = cast(
            dict[str, Any] | None,
            conn.execute(
                "SELECT version, expression, processors, forward_period "
                "FROM factor_versions WHERE factor_name = %s "
                "ORDER BY version DESC LIMIT 1",
                (factor_name,),
            ).fetchone(),
        )
        if _same_definition(latest, expression, proc_list, period):
            return int(row["current_version"])
        version = 1 if not latest else int(latest["version"]) + 1
        conn.execute(
            "INSERT INTO factor_versions "
            "(factor_name, version, expression, processors, forward_period, note, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (factor_name, version, expression, Jsonb(proc_list), period, note, actor),
        )
        conn.execute(
            "UPDATE factor_registry SET current_version = %s, updated_at = NOW() "
            "WHERE factor_name = %s",
            (version, factor_name),
        )
    return version


def list_versions(factor_name: str) -> list[dict]:
    rows = query(
        "SELECT version, expression, processors, forward_period, note, created_by, created_at "
        "FROM factor_versions WHERE factor_name = %s ORDER BY version DESC",
        (factor_name,),
    )
    for row in rows:
        row["processors"] = _processors(row.get("processors"))
        row["created_at"] = str(row["created_at"]) if row.get("created_at") else None
    return rows


def get_version(factor_name: str, version: int) -> dict | None:
    row = execute_one(
        "SELECT version, expression, processors, forward_period, note, created_by, created_at "
        "FROM factor_versions WHERE factor_name = %s AND version = %s",
        (factor_name, int(version)),
    )
    if row:
        row["processors"] = _processors(row.get("processors"))
        row["created_at"] = str(row["created_at"]) if row.get("created_at") else None
    return row


def restore_version(factor_name: str, version: int, actor: str = "system") -> dict:
    """Restore an older definition by appending it as a new version."""
    target = get_version(factor_name, version)
    if not target:
        raise LookupError(f"unknown version {version} for factor '{factor_name}'")
    current = execute_one(
        "SELECT expression, processors, forward_period, current_version "
        "FROM factor_registry WHERE factor_name = %s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not current:
        raise LookupError(f"unknown factor '{factor_name}'")
    proc_list = _processors(target["processors"])
    if _same_definition(current, str(target["expression"] or ""), proc_list, target["forward_period"]):
        return {
            "factor_name": factor_name,
            "restored_from": int(version),
            "version": int(current["current_version"]),
            "changed": False,
        }
    execute(
        "UPDATE factor_registry SET expression = %s, processors = %s, "
        "forward_period = %s, updated_at = NOW() WHERE factor_name = %s",
        (str(target["expression"] or "").strip(), Jsonb(proc_list), int(target["forward_period"]), factor_name),
    )
    new_version = record_definition(
        factor_name,
        str(target["expression"] or ""),
        proc_list,
        int(target["forward_period"]),
        note=f"restored from v{version}",
        actor=actor,
    )
    analysis_cache.invalidate_factor(factor_name)
    return {
        "factor_name": factor_name,
        "restored_from": int(version),
        "version": new_version,
        "changed": True,
    }


__all__ = [
    "get_version",
    "list_versions",
    "record_definition",
    "restore_version",
]
