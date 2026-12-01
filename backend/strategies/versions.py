"""Append-only strategy source versions.

Every save of a code strategy appends a row so a backtest can be reproduced
from the exact source that produced it. Expression strategies are versioned
too (their source is the expression), which keeps the history uniform.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from psycopg.types.json import Jsonb

from backend.core.db import execute_one, execute_returning, query

if TYPE_CHECKING:
    from backend.strategies.spec import StrategySpec


def save_version(
    strategy_id: str,
    *,
    code: str,
    code_hash: str = "",
    manifest: dict | None = None,
    params: dict | None = None,
    spec: dict | None = None,
    note: str = "",
    origin: str = "ui",
    actor: str = "",
) -> int:
    # The caller holds a FOR UPDATE lock on the strategy row, so MAX+1 is
    # serialized per strategy; the INSERT and the strategy write share one
    # transaction.
    rows = execute_returning(
        "INSERT INTO strategy_source_versions "
        "(strategy_id, version, code, code_hash, manifest, params, spec, note, origin, actor) "
        "SELECT %s, COALESCE(MAX(version), 0) + 1, %s, %s, %s, %s, %s, %s, %s, %s "
        "FROM strategy_source_versions WHERE strategy_id=%s RETURNING version",
        (
            strategy_id,
            code,
            code_hash,
            Jsonb(manifest or {}),
            Jsonb(params or {}),
            Jsonb(spec or {}),
            note,
            origin,
            actor,
            strategy_id,
        ),
    )
    return int(rows[0]["version"]) if rows else 0


def list_versions(strategy_id: str, limit: int = 50) -> list[dict]:
    return query(
        "SELECT strategy_id, version, code_hash, params, note, created_at, spec, origin "
        "FROM strategy_source_versions WHERE strategy_id=%s "
        "ORDER BY version DESC LIMIT %s",
        (strategy_id, limit),
    )


def list_summaries(strategy_id: str, limit: int = 50) -> list[dict]:
    """Version metadata without the source/spec body (agent listings and context)."""
    return query(
        "SELECT strategy_id, version, code_hash, note, created_at, origin "
        "FROM strategy_source_versions WHERE strategy_id=%s "
        "ORDER BY version DESC LIMIT %s",
        (strategy_id, limit),
    )


def get_version(strategy_id: str, version: int) -> dict | None:
    return execute_one(
        "SELECT * FROM strategy_source_versions WHERE strategy_id=%s AND version=%s",
        (strategy_id, version),
    )


def latest_version(strategy_id: str) -> dict | None:
    return execute_one(
        "SELECT * FROM strategy_source_versions WHERE strategy_id=%s ORDER BY version DESC LIMIT 1",
        (strategy_id,),
    )


def spec_from_row(strategy_id: str, row: dict) -> StrategySpec:
    """Rebuild the exact spec a version row was saved with.

    A deployment pins a source version; using today's strategy row instead
    would silently run a different selection/constraints/cost model.
    """
    from backend.strategies import service
    from backend.strategies.spec import Constraints, CostModel, Selection, StrategySpec

    saved = row.get("spec") or {}
    if saved:
        return StrategySpec(
            name=saved.get("name") or "",
            expression=saved.get("expression") or "",
            description=saved.get("description") or "",
            market=saved.get("market") or "cn_a",
            universe=saved.get("universe") or "stocks",
            interval=saved.get("interval") or "1d",
            benchmark=saved.get("benchmark") or "",
            factor_name=saved.get("factor_name") or "",
            direction=saved.get("direction") or "higher_is_long",
            rebalance=saved.get("rebalance") or "weekly",
            selection=Selection(**(saved.get("selection") or {})),
            weighting=saved.get("weighting") or "equal",
            constraints=Constraints(**(saved.get("constraints") or {})),
            cost_model=CostModel(**(saved.get("cost_model") or {})),
            engine=saved.get("engine") or "expression",
            code=row.get("code") or "",
            code_hash=row.get("code_hash") or "",
            manifest=dict(row.get("manifest") or {}),
            params=dict(row.get("params") or {}),
            factor_pool_id=str(saved.get("factor_pool_id") or ""),
            factor_pool_version=int(saved.get("factor_pool_version") or 0),
        )
    spec = service.load_spec(strategy_id)
    spec.code = row.get("code") or ""
    spec.params = dict(row.get("params") or {})
    spec.expression = spec.code if spec.engine == "expression" else spec.expression
    return spec


def restore_version(strategy_id: str, version: int) -> dict | None:
    row = get_version(strategy_id, version)
    if not row:
        return None
    from backend.strategies import service

    spec = spec_from_row(strategy_id, row)
    return service.update_strategy(strategy_id, spec, version_note=f"restored from v{version}")


__all__ = [
    "get_version",
    "latest_version",
    "list_summaries",
    "list_versions",
    "restore_version",
    "save_version",
    "spec_from_row",
]
