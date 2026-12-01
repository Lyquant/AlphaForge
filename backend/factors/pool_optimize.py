"""Suggested factor-pool weights from the stored IC series.

``max_icir`` is the tangency direction of the IC covariance (clipped to
non-negative weights), ``risk_parity`` is inverse-volatility, which equalises
each member's risk contribution when the IC series are roughly uncorrelated.
Both use the IC history of the pool's own market/universe/interval.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from backend.core.db import Array, query
from backend.factors import pools

METHODS = ("max_icir", "risk_parity")
_MIN_DATES = 10


def _ic_frame(snapshot: dict, names: list[str]) -> pd.DataFrame:
    rows = query(
        "SELECT factor_name, date, ic_value FROM factor_ic_timeseries "
        "WHERE factor_name = ANY(%s) AND market = %s AND universe = %s "
        "  AND interval = %s AND ic_value IS NOT NULL ORDER BY date",
        (Array(names), snapshot["market"], snapshot["universe"], snapshot["interval"]),
    )
    if not rows:
        return pd.DataFrame(columns=names)
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"])
    wide = frame.pivot_table(
        index="date", columns="factor_name", values="ic_value", aggfunc="last"
    )
    return wide.reindex(columns=names)


def _normalise(weights: np.ndarray) -> np.ndarray:
    clipped = np.clip(np.nan_to_num(weights, nan=0.0, posinf=0.0, neginf=0.0), 0.0, None)
    total = float(clipped.sum())
    if total <= 1e-12:
        return np.ones(len(weights), dtype=float) / max(1, len(weights))
    return np.asarray(clipped / total, dtype=float)


def optimize_weights(snapshot: dict, method: str) -> tuple[np.ndarray, int]:
    """Return normalised weights aligned to the snapshot's member order."""
    members = snapshot.get("members") or []
    names = [member["factor_name"] for member in members]
    frame = _ic_frame(snapshot, names)
    for member in members:
        if member.get("direction") == "lower_is_long":
            frame[member["factor_name"]] = -frame[member["factor_name"]]
    frame = frame.dropna(how="all")
    if len(frame) < _MIN_DATES:
        raise pools.PoolError(
            f"not enough stored IC dates for the pool ({len(frame)}; need {_MIN_DATES})"
        )

    means = frame.mean(skipna=True).to_numpy(dtype=float)
    covariance = frame.cov().to_numpy(dtype=float)
    covariance = np.nan_to_num(covariance, nan=0.0, posinf=0.0, neginf=0.0)
    diagonal = np.diag(covariance).copy()
    diagonal[diagonal <= 0] = 0.0
    volatility = np.sqrt(diagonal)

    if method == "risk_parity":
        inverse = np.divide(
            1.0,
            volatility,
            out=np.zeros_like(volatility),
            where=volatility > 1e-12,
        )
        return _normalise(inverse), int(len(frame))

    ridge = max(float(np.trace(covariance)) / max(1, len(names)), 1e-12) * 1e-6
    regularised = covariance + np.eye(len(names)) * ridge
    try:
        raw = np.linalg.solve(regularised, means)
    except np.linalg.LinAlgError:
        raw = np.divide(
            means,
            diagonal,
            out=np.zeros_like(means),
            where=diagonal > 1e-12,
        )
    weights = _normalise(raw)
    if not np.any(weights > 0):
        inverse = np.divide(
            1.0,
            volatility,
            out=np.zeros_like(volatility),
            where=volatility > 1e-12,
        )
        weights = _normalise(inverse)
    return weights, int(len(frame))


def optimize_pool(
    pool_id: str,
    *,
    method: str = "max_icir",
    apply: bool = False,
    note: str = "",
) -> dict:
    if method not in METHODS:
        raise pools.PoolError(f"method must be one of {list(METHODS)}")
    snapshot = pools.pool_snapshot(pool_id)
    weights, dates = optimize_weights(snapshot, method)
    members = snapshot.get("members") or []
    result_members = [
        {
            "factor_name": member["factor_name"],
            "direction": member.get("direction") or "higher_is_long",
            "weight": round(float(weight), 6),
        }
        for member, weight in zip(members, weights, strict=False)
    ]
    result = {
        "pool_id": pool_id,
        "version": snapshot.get("version"),
        "method": method,
        "sample_dates": dates,
        "members": result_members,
        "applied": False,
    }
    if apply:
        pool = pools.update_pool(
            pool_id,
            weighting="manual",
            members=result_members,
            note=note or f"optimized weights ({method})",
        )
        result["applied"] = True
        result["pool"] = pool
    return result


__all__ = ["METHODS", "optimize_pool", "optimize_weights"]
