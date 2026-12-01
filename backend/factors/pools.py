"""Factor pools: a named factor set bound to one market/universe/interval.

A pool is the reusable research object behind strategies and, later, portfolio
optimisation. Its members carry a weight and a direction; the combined signal
is the weighted sum of cross-sectionally normalised member values. Every
membership change appends a version snapshot that copies the expressions, so a
pinned strategy version stays reproducible even if the registry changes.
"""

from __future__ import annotations

import uuid
from typing import Any

import pandas as pd
from psycopg.types.json import Jsonb

from backend.core.db import Array, execute, execute_one, execute_values, query, transaction
from backend.factors.engine.ast import fields, lookback
from backend.factors.engine.errors import ExpressionError
from backend.factors.engine.evaluation import forward_returns, ic_series, summarize_ic
from backend.factors.engine.evaluator import evaluate_frame
from backend.factors.engine.orthogonalize import orthogonalize
from backend.factors.engine.panel import Panel, load_panel
from backend.factors.engine.parser import compile_expression
from backend.factors.engine.processors import apply_processors
from backend.markets import spec as market_spec
from backend.markets import universes

WEIGHTINGS = ("equal", "manual", "ic", "icir")
NORMALIZATIONS = ("cs_zscore", "cs_rank", "minmax")
TRANSFORMS = ("none", "orthogonalize_sequential", "orthogonalize_symmetric")
DIRECTIONS = ("higher_is_long", "lower_is_long")


class PoolError(ValueError):
    """Invalid pool configuration or a failed evaluation."""


def _validate_scope(market: str, universe: str, interval: str) -> str:
    try:
        market_key = market_spec.get_market(market).key
        market_spec.check_interval(market_key, interval)
    except market_spec.MarketError as exc:
        raise PoolError(str(exc)) from exc
    if not universes.is_valid(market_key, universe):
        raise PoolError(f"unknown universe '{universe}' for {market_key}")
    return market_key


def _normalise_members(members: list[Any] | None) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(members or []):
        data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        name = str(data.get("factor_name") or "").strip()
        if not name:
            raise PoolError("every pool member needs a factor_name")
        if name in seen:
            raise PoolError(f"duplicate factor '{name}' in the pool")
        seen.add(name)
        try:
            weight = float(data.get("weight", 1.0))
        except (TypeError, ValueError):
            raise PoolError(f"invalid weight for '{name}'") from None
        if weight < 0:
            raise PoolError(f"weight for '{name}' must not be negative")
        direction = str(data.get("direction") or "higher_is_long")
        if direction not in DIRECTIONS:
            raise PoolError(f"direction for '{name}' must be one of {list(DIRECTIONS)}")
        rows.append(
            {
                "factor_name": name,
                "weight": weight,
                "direction": direction,
                "sort_order": index,
            }
        )
    if not rows:
        raise PoolError("a factor pool needs at least one member")
    registry = query(
        "SELECT factor_name, expression, processors FROM factor_registry "
        "WHERE factor_name = ANY(%s) AND deleted_at IS NULL",
        (Array([row["factor_name"] for row in rows]),),
    )
    source = {row["factor_name"]: row for row in registry}
    for row in rows:
        record = source.get(row["factor_name"]) or {}
        expression = str(record.get("expression") or "").strip()
        if not expression:
            raise PoolError(f"unknown factor '{row['factor_name']}'")
        row["expression"] = expression
        row["processors"] = list(record.get("processors") or [])
    return rows


def _snapshot(
    *,
    name: str,
    market: str,
    universe: str,
    interval: str,
    weighting: str,
    normalization: str,
    transform: str,
    members: list[dict],
) -> dict:
    return {
        "name": name,
        "market": market,
        "universe": universe,
        "interval": interval,
        "weighting": weighting,
        "normalization": normalization,
        "transform": transform,
        "members": [
            {
                "factor_name": row["factor_name"],
                "expression": row["expression"],
                "processors": list(row.get("processors") or []),
                "weight": row["weight"],
                "direction": row["direction"],
            }
            for row in members
        ],
    }


def _write_members(pool_id: str, members: list[dict]) -> None:
    execute_values(
        None,
        "INSERT INTO factor_pool_members "
        "(pool_id, factor_name, weight, direction, enabled, sort_order) VALUES %s",
        [
            (pool_id, row["factor_name"], row["weight"], row["direction"], True, row["sort_order"])
            for row in members
        ],
    )


def create_pool(
    name: str,
    *,
    description: str = "",
    market: str = "cn_a",
    universe: str = "stocks",
    interval: str = "1d",
    weighting: str = "equal",
    normalization: str = "cs_zscore",
    transform: str = "none",
    members: list[Any] | None = None,
    created_by: str = "",
) -> dict:
    name = (name or "").strip()
    if not name:
        raise PoolError("pool name must not be empty")
    market_key = _validate_scope(market, universe, interval)
    if weighting not in WEIGHTINGS:
        raise PoolError(f"weighting must be one of {list(WEIGHTINGS)}")
    if normalization not in NORMALIZATIONS:
        raise PoolError(f"normalization must be one of {list(NORMALIZATIONS)}")
    if transform not in TRANSFORMS:
        raise PoolError(f"transform must be one of {list(TRANSFORMS)}")
    rows = _normalise_members(members)
    snapshot = _snapshot(
        name=name,
        market=market_key,
        universe=universe,
        interval=interval,
        weighting=weighting,
        normalization=normalization,
        transform=transform,
        members=rows,
    )
    pool_id = f"pool-{uuid.uuid4().hex[:10]}"
    with transaction():
        if execute_one("SELECT pool_id FROM factor_pools WHERE name=%s", (name,)):
            raise PoolError(f"a factor pool named '{name}' already exists")
        execute(
            "INSERT INTO factor_pools "
            "(pool_id, name, description, market, universe, interval, weighting, "
            " normalization, transform, current_version, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s)",
            (
                pool_id,
                name,
                description,
                market_key,
                universe,
                interval,
                weighting,
                normalization,
                transform,
                created_by,
            ),
        )
        _write_members(pool_id, rows)
        execute(
            "INSERT INTO factor_pool_versions (pool_id, version, snapshot, note) "
            "VALUES (%s, 1, %s, 'created')",
            (pool_id, Jsonb(snapshot)),
        )
    return get_pool(pool_id) or {}


def update_pool(
    pool_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    market: str | None = None,
    universe: str | None = None,
    interval: str | None = None,
    weighting: str | None = None,
    normalization: str | None = None,
    transform: str | None = None,
    members: list[Any] | None = None,
    note: str = "updated",
) -> dict:
    current = execute_one("SELECT * FROM factor_pools WHERE pool_id=%s", (pool_id,))
    if not current:
        raise PoolError(f"unknown factor pool '{pool_id}'")
    next_name = (name if name is not None else current["name"]).strip()
    if not next_name:
        raise PoolError("pool name must not be empty")
    next_market = str(market if market is not None else current["market"])
    next_universe = str(universe if universe is not None else current["universe"])
    next_interval = str(interval if interval is not None else current["interval"])
    market_key = _validate_scope(next_market, next_universe, next_interval)
    next_weighting = str(weighting if weighting is not None else current["weighting"])
    next_normalization = str(
        normalization if normalization is not None else current["normalization"]
    )
    next_transform = str(transform if transform is not None else current["transform"])
    if next_weighting not in WEIGHTINGS:
        raise PoolError(f"weighting must be one of {list(WEIGHTINGS)}")
    if next_normalization not in NORMALIZATIONS:
        raise PoolError(f"normalization must be one of {list(NORMALIZATIONS)}")
    if next_transform not in TRANSFORMS:
        raise PoolError(f"transform must be one of {list(TRANSFORMS)}")
    rows = _normalise_members(members) if members is not None else _current_members(pool_id)
    snapshot = _snapshot(
        name=next_name,
        market=market_key,
        universe=next_universe,
        interval=next_interval,
        weighting=next_weighting,
        normalization=next_normalization,
        transform=next_transform,
        members=rows,
    )
    version = int(current["current_version"]) + 1
    with transaction():
        clash = execute_one(
            "SELECT pool_id FROM factor_pools WHERE name=%s AND pool_id<>%s",
            (next_name, pool_id),
        )
        if clash:
            raise PoolError(f"a factor pool named '{next_name}' already exists")
        execute(
            "UPDATE factor_pools SET name=%s, description=%s, market=%s, universe=%s, "
            "interval=%s, weighting=%s, normalization=%s, transform=%s, current_version=%s, "
            "updated_at=NOW() WHERE pool_id=%s",
            (
                next_name,
                description if description is not None else current["description"],
                market_key,
                next_universe,
                next_interval,
                next_weighting,
                next_normalization,
                next_transform,
                version,
                pool_id,
            ),
        )
        if members is not None:
            execute("DELETE FROM factor_pool_members WHERE pool_id=%s", (pool_id,))
            _write_members(pool_id, rows)
        execute(
            "INSERT INTO factor_pool_versions (pool_id, version, snapshot, note) "
            "VALUES (%s, %s, %s, %s)",
            (pool_id, version, Jsonb(snapshot), note),
        )
    return get_pool(pool_id) or {}


def _current_members(pool_id: str) -> list[dict]:
    rows = query(
        "SELECT m.factor_name, m.weight, m.direction, m.sort_order, "
        "       r.expression, r.processors "
        "FROM factor_pool_members m "
        "LEFT JOIN factor_registry r ON r.factor_name = m.factor_name "
        "WHERE m.pool_id=%s ORDER BY m.sort_order, m.factor_name",
        (pool_id,),
    )
    result = []
    for row in rows:
        expression = str(row.get("expression") or "").strip()
        if not expression:
            raise PoolError(f"factor '{row['factor_name']}' is missing or deleted")
        result.append(
            {
                "factor_name": row["factor_name"],
                "expression": expression,
                "processors": list(row.get("processors") or []),
                "weight": float(row["weight"]),
                "direction": row["direction"],
                "sort_order": int(row["sort_order"] or 0),
            }
        )
    return result


def get_pool(pool_id: str, version: int | None = None) -> dict | None:
    row = execute_one("SELECT * FROM factor_pools WHERE pool_id=%s", (pool_id,))
    if not row:
        return None
    result = dict(row)
    if version:
        saved = execute_one(
            "SELECT snapshot, note, created_at FROM factor_pool_versions "
            "WHERE pool_id=%s AND version=%s",
            (pool_id, version),
        )
        if not saved:
            return None
        snapshot = dict(saved["snapshot"] or {})
        for key in (
            "name",
            "market",
            "universe",
            "interval",
            "weighting",
            "normalization",
            "transform",
        ):
            if key in snapshot:
                result[key] = snapshot[key]
        result["transform"] = snapshot.get("transform") or "none"
        result.update(
            {
                "version": version,
                "note": saved["note"],
                "version_created_at": saved["created_at"],
                "members": snapshot.get("members") or [],
                "snapshot": snapshot,
            }
        )
        return result
    result["members"] = query(
        "SELECT m.factor_name, m.weight, m.direction, m.enabled, m.sort_order, "
        "       r.expression, r.processors "
        "FROM factor_pool_members m "
        "LEFT JOIN factor_registry r ON r.factor_name = m.factor_name "
        "WHERE m.pool_id=%s ORDER BY m.sort_order, m.factor_name",
        (pool_id,),
    )
    result["versions"] = query(
        "SELECT version, note, created_at FROM factor_pool_versions "
        "WHERE pool_id=%s ORDER BY version DESC LIMIT 50",
        (pool_id,),
    )
    return result


def list_pools() -> list[dict]:
    """Pools plus cheap member-level IC aggregates for the list table.

    The combined pool IC (after normalisation and weights) is computed by
    ``evaluate_pool`` on the detail page; the list shows the member aggregate
    so it never has to load a panel per row.
    """
    return query(
        "SELECT p.*, COALESCE(x.member_count, 0) AS member_count, "
        "       COALESCE(x.enabled_count, 0) AS enabled_count, "
        "       x.member_ic_mean, x.member_ic_ir, x.member_ic_positive_ratio, "
        "       x.member_ic_days "
        "FROM factor_pools p "
        "LEFT JOIN ("
        "  SELECT m.pool_id, count(*) AS member_count, "
        "         count(*) FILTER (WHERE m.enabled) AS enabled_count, "
        "         SUM(CASE WHEN m.enabled AND r.ic_mean IS NOT NULL "
        "                  THEN m.weight * r.ic_mean ELSE 0 END) "
        "           / NULLIF(SUM(CASE WHEN m.enabled AND r.ic_mean IS NOT NULL "
        "                             THEN m.weight ELSE 0 END), 0) AS member_ic_mean, "
        "         AVG(CASE WHEN m.enabled THEN r.ic_ir END) AS member_ic_ir, "
        "         AVG(CASE WHEN m.enabled THEN r.ic_positive_ratio END) "
        "           AS member_ic_positive_ratio, "
        "         MAX(CASE WHEN m.enabled THEN r.date_count END) AS member_ic_days "
        "  FROM factor_pool_members m "
        "  JOIN factor_pools p2 ON p2.pool_id = m.pool_id "
        "  LEFT JOIN factor_ic_metrics r "
        "    ON r.factor_name = m.factor_name "
        "   AND r.market = p2.market AND r.universe = p2.universe "
        "   AND r.interval = p2.interval "
        "  GROUP BY m.pool_id"
        ") x ON x.pool_id = p.pool_id "
        "ORDER BY p.updated_at DESC, p.name"
    )


def delete_pool(pool_id: str) -> bool:
    return execute("DELETE FROM factor_pools WHERE pool_id=%s", (pool_id,)) > 0


def list_versions(pool_id: str) -> list[dict]:
    return query(
        "SELECT version, note, created_at FROM factor_pool_versions "
        "WHERE pool_id=%s ORDER BY version DESC",
        (pool_id,),
    )


def restore_version(pool_id: str, version: int) -> dict:
    snapshot = pool_snapshot(pool_id, version)
    current = execute_one("SELECT current_version FROM factor_pools WHERE pool_id=%s", (pool_id,))
    if not current:
        raise PoolError(f"unknown factor pool '{pool_id}'")
    next_version = int(current["current_version"]) + 1
    rows = [
        {
            "factor_name": member["factor_name"],
            "expression": member["expression"],
            "processors": list(member.get("processors") or []),
            "weight": float(member.get("weight", 1.0)),
            "direction": member.get("direction") or "higher_is_long",
            "sort_order": index,
        }
        for index, member in enumerate(snapshot.get("members") or [])
    ]
    if not rows:
        raise PoolError("the snapshot has no members")
    with transaction():
        execute(
            "UPDATE factor_pools SET name=%s, market=%s, universe=%s, interval=%s, "
            "weighting=%s, normalization=%s, transform=%s, current_version=%s, updated_at=NOW() "
            "WHERE pool_id=%s",
            (
                snapshot["name"],
                snapshot["market"],
                snapshot["universe"],
                snapshot["interval"],
                snapshot["weighting"],
                snapshot["normalization"],
                snapshot.get("transform") or "none",
                next_version,
                pool_id,
            ),
        )
        execute("DELETE FROM factor_pool_members WHERE pool_id=%s", (pool_id,))
        _write_members(pool_id, rows)
        execute(
            "INSERT INTO factor_pool_versions (pool_id, version, snapshot, note) "
            "VALUES (%s, %s, %s, %s)",
            (pool_id, next_version, Jsonb(snapshot), f"restored from v{version}"),
        )
    return get_pool(pool_id) or {}


def pool_snapshot(pool_id: str, version: int = 0) -> dict:
    """The executable definition: expressions are copied into every snapshot."""
    if version:
        row = execute_one(
            "SELECT snapshot FROM factor_pool_versions WHERE pool_id=%s AND version=%s",
            (pool_id, version),
        )
        if not row:
            raise PoolError(f"unknown version {version} for pool '{pool_id}'")
        return dict(row["snapshot"] or {})
    pool = execute_one("SELECT * FROM factor_pools WHERE pool_id=%s", (pool_id,))
    if not pool:
        raise PoolError(f"unknown factor pool '{pool_id}'")
    members = _current_members(pool_id)
    return _snapshot(
        name=pool["name"],
        market=pool["market"],
        universe=pool["universe"],
        interval=pool["interval"],
        weighting=pool["weighting"],
        normalization=pool["normalization"],
        transform=pool.get("transform") or "none",
        members=members,
    )


def _lookup_ic(snapshot: dict, names: list[str]) -> dict[str, dict]:
    rows = query(
        "SELECT factor_name, ic_mean, ic_ir FROM factor_ic_metrics "
        "WHERE factor_name = ANY(%s) AND market=%s AND universe=%s AND interval=%s",
        (
            Array(names),
            snapshot["market"],
            snapshot["universe"],
            snapshot.get("interval") or "1d",
        ),
    )
    return {row["factor_name"]: dict(row) for row in rows}


def _member_weights(snapshot: dict) -> list[float]:
    members = snapshot.get("members") or []
    method = str(snapshot.get("weighting") or "equal")
    if method == "manual":
        raw = [float(member.get("weight", 0.0)) for member in members]
    elif method in ("ic", "icir"):
        metrics = _lookup_ic(snapshot, [member["factor_name"] for member in members])
        key = "ic_mean" if method == "ic" else "ic_ir"
        raw = [
            abs(float((metrics.get(member["factor_name"]) or {}).get(key) or 0.0))
            for member in members
        ]
        if sum(raw) <= 0:
            raw = [1.0 for _ in members]
    else:
        raw = [1.0 for _ in members]
    total = sum(raw)
    if total <= 0:
        raw = [1.0 for _ in members]
        total = float(len(members))
    return [value / total for value in raw]


def compute_pool_frames(
    snapshot: dict,
    *,
    start=None,
    end=None,
    extra_fields: set[str] | list[str] | None = None,
) -> tuple[Panel, list[tuple[dict, pd.DataFrame, float]]]:
    """Load one panel and evaluate every member into a normalised frame."""
    members = snapshot.get("members") or []
    if not members:
        raise PoolError("the factor pool has no members")
    compiled = []
    wanted = set(extra_fields or ())
    wanted.add("close")
    max_lookback = 20
    for member in members:
        expression = str(member.get("expression") or "").strip()
        if not expression:
            raise PoolError(f"factor '{member.get('factor_name')}' has no expression")
        try:
            ast = compile_expression(expression)
        except ExpressionError as exc:
            raise PoolError(f"{member['factor_name']}: {exc}") from exc
        wanted |= set(fields(ast))
        max_lookback = max(max_lookback, lookback(ast))
        compiled.append((member, ast))
    available = set(
        market_spec.panel_fields(snapshot["market"], snapshot.get("interval") or "1d")
    ) | {"close"}
    wanted &= available
    panel = load_panel(
        snapshot["market"],
        snapshot["universe"],
        snapshot["interval"],
        start=start,
        end=end,
        fields=wanted,
        lookback=max_lookback,
        forward=0,
    )
    index = panel.slice(panel.close()).index
    columns = panel.columns
    normalization = str(snapshot.get("normalization") or "cs_zscore")
    transform = str(snapshot.get("transform") or "none")
    raw: dict[str, pd.DataFrame] = {}
    for member, ast in compiled:
        try:
            frame = evaluate_frame(ast, panel)
            frame = panel.slice(frame)
            member_processors = list(member.get("processors") or [])
            if member_processors:
                frame = apply_processors(frame, member_processors)
        except Exception as exc:  # noqa: BLE001 - name the failing factor
            raise PoolError(f"{member['factor_name']}: {exc}") from exc
        raw[member["factor_name"]] = frame.reindex(index=index, columns=columns)
    if transform != "none" and len(raw) >= 2:
        method = "symmetric" if transform.endswith("symmetric") else "sequential"
        try:
            raw = orthogonalize(raw, method)
        except ValueError as exc:
            raise PoolError(str(exc)) from exc

    parts: list[tuple[dict, pd.DataFrame, float]] = []
    for member in members:
        frame = raw[member["factor_name"]]
        frame = apply_processors(frame, [normalization])
        if member.get("direction") == "lower_is_long":
            frame = -frame
        parts.append((member, frame.reindex(index=index, columns=columns), 1.0))
    weights = _member_weights(snapshot)
    return panel, [
        (member, frame, weight) for (member, frame, _), weight in zip(parts, weights, strict=False)
    ]


def combine_pool_frames(snapshot: dict, panel) -> pd.DataFrame:
    """Combine a pool over an already-loaded panel (for code strategies)."""
    members = snapshot.get("members") or []
    if not members:
        raise PoolError("the factor pool has no members")
    index = panel.slice(panel.close()).index
    columns = list(panel.columns)
    normalization = str(snapshot.get("normalization") or "cs_zscore")
    transform = str(snapshot.get("transform") or "none")
    raw: dict[str, pd.DataFrame] = {}
    for member in members:
        expression = str(member.get("expression") or "").strip()
        if not expression:
            raise PoolError(f"factor '{member.get('factor_name')}' has no expression")
        try:
            frame = evaluate_frame(compile_expression(expression), panel)
            frame = panel.slice(frame)
            member_processors = list(member.get("processors") or [])
            if member_processors:
                frame = apply_processors(frame, member_processors)
        except Exception as exc:  # noqa: BLE001 - name the failing factor
            raise PoolError(f"{member.get('factor_name')}: {exc}") from exc
        raw[member["factor_name"]] = frame.reindex(index=index, columns=columns)
    if transform != "none" and len(raw) >= 2:
        method = "symmetric" if transform.endswith("symmetric") else "sequential"
        try:
            raw = orthogonalize(raw, method)
        except ValueError as exc:
            raise PoolError(str(exc)) from exc

    frames: list[pd.DataFrame] = []
    for member in members:
        frame = apply_processors(raw[member["factor_name"]], [normalization])
        if member.get("direction") == "lower_is_long":
            frame = -frame
        frames.append(frame.reindex(index=index, columns=columns))
    weights = _member_weights(snapshot)
    combined = pd.DataFrame(0.0, index=index, columns=columns)
    for frame, weight in zip(frames, weights, strict=False):
        combined = combined.add(frame.fillna(0.0) * weight, fill_value=0.0)
    return combined.reindex(index=panel.index, columns=panel.columns)


def compute_pool_signal(
    snapshot: dict,
    *,
    start=None,
    end=None,
    extra_fields: set[str] | list[str] | None = None,
) -> tuple[Panel, pd.DataFrame]:
    """The pool's combined signal, ready for strategy selection."""
    panel, parts = compute_pool_frames(
        snapshot, start=start, end=end, extra_fields=extra_fields
    )
    index = parts[0][1].index
    columns = list(parts[0][1].columns)
    combined = pd.DataFrame(0.0, index=index, columns=columns)
    for _member, frame, weight in parts:
        combined = combined.add(frame.fillna(0.0) * weight, fill_value=0.0)
    return panel, combined


def evaluate_pool(
    pool_id: str,
    *,
    version: int = 0,
    start=None,
    end=None,
    forward_period: int = 1,
) -> dict:
    snapshot = pool_snapshot(pool_id, version)
    panel, parts = compute_pool_frames(
        snapshot, start=start, end=end, extra_fields={"close"}
    )
    index = parts[0][1].index
    columns = list(parts[0][1].columns)
    combined = pd.DataFrame(0.0, index=index, columns=columns)
    for _member, frame, weight in parts:
        combined = combined.add(frame.fillna(0.0) * weight, fill_value=0.0)
    close = panel.close().reindex(index)
    label = forward_returns(close, int(forward_period))
    ic, rank_ic = ic_series(combined, label)
    metrics = summarize_ic(ic, rank_ic)
    metrics["ic_ir"] = metrics.get("icir")
    components = []
    for member, frame, weight in parts:
        member_ic, member_rank = ic_series(frame, label)
        member_metrics = summarize_ic(member_ic, member_rank)
        components.append(
            {
                "factor_name": member["factor_name"],
                "weight": weight,
                "direction": member.get("direction") or "higher_is_long",
                "ic_mean": member_metrics.get("ic_mean"),
                "ic_ir": member_metrics.get("icir"),
                "ic_positive_ratio": member_metrics.get("ic_positive_ratio"),
                "n_dates": member_metrics.get("n_dates"),
            }
        )
    coverage = (
        float(combined.notna().sum().sum()) / float(combined.size)
        if combined.size
        else 0.0
    )
    series = [
        {
            "date": stamp.strftime("%Y-%m-%d"),
            "ic": None if pd.isna(ic.loc[stamp]) else float(ic.loc[stamp]),
            "rank_ic": None if pd.isna(rank_ic.loc[stamp]) else float(rank_ic.loc[stamp]),
        }
        for stamp in ic.index
    ]
    return {
        "pool_id": pool_id,
        "version": version or None,
        "market": snapshot["market"],
        "universe": snapshot["universe"],
        "interval": snapshot["interval"],
        "weighting": snapshot["weighting"],
        "normalization": snapshot["normalization"],
        "forward_period": int(forward_period),
        "metrics": metrics,
        "components": components,
        "coverage": coverage,
        "series": series,
    }


__all__ = [
    "DIRECTIONS",
    "NORMALIZATIONS",
    "PoolError",
    "WEIGHTINGS",
    "compute_pool_frames",
    "compute_pool_signal",
    "create_pool",
    "delete_pool",
    "evaluate_pool",
    "get_pool",
    "list_pools",
    "list_versions",
    "pool_snapshot",
    "restore_version",
    "update_pool",
]
