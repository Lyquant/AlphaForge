"""Cross-sectional orthogonalisation of factor panels.

Sequential (Gram–Schmidt) residualises each factor against the factors before
it, preserving the caller's order. Symmetric residualises every factor against
all the others, which reduces shared exposure without imposing an order (the
result is not exactly orthogonal, but is the usual redundancy-adjusted view).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

METHODS = ("sequential", "symmetric")
_MIN_CROSS_SECTION = 10


def _residualize(target: pd.DataFrame, base: pd.DataFrame) -> pd.DataFrame:
    aligned_target, aligned_base = target.align(base, join="inner")
    result = aligned_target.copy()
    for ts in aligned_target.index:
        row = aligned_target.loc[ts]
        other = aligned_base.loc[ts]
        valid = row.notna() & other.notna()
        symbols = list(row.index[valid])
        if len(symbols) < _MIN_CROSS_SECTION:
            result.loc[ts] = np.nan
            continue
        y = row.loc[symbols].to_numpy(dtype=float)
        x = other.loc[symbols].to_numpy(dtype=float)
        design = np.column_stack([np.ones(len(symbols)), x])
        if design.shape[1] + 1 > len(symbols):
            result.loc[ts] = np.nan
            continue
        beta, *_ = np.linalg.lstsq(design, y, rcond=None)
        residual = y - design @ beta
        result.loc[ts] = np.nan
        result.loc[ts, symbols] = residual
    return result


def _residualize_many(
    target: pd.DataFrame, bases: list[pd.DataFrame]
) -> pd.DataFrame:
    """Residual of ``target`` on all ``bases`` at once (one OLS per date)."""
    symbols = list(target.columns)
    for base in bases:
        symbols = [symbol for symbol in symbols if symbol in base.columns]
    result = target.copy()
    minimum = max(_MIN_CROSS_SECTION, len(bases) + 3)
    for ts in target.index:
        rows = [frame.loc[ts, symbols] for frame in [target, *bases]]
        valid = np.ones(len(symbols), dtype=bool)
        for series in rows:
            valid &= series.notna().to_numpy()
        selected = [symbol for symbol, keep in zip(symbols, valid, strict=False) if keep]
        if len(selected) < minimum:
            result.loc[ts] = np.nan
            continue
        y = target.loc[ts, selected].to_numpy(dtype=float)
        columns = [np.ones(len(selected), dtype=float)]
        columns.extend(
            base.loc[ts, selected].to_numpy(dtype=float) for base in bases
        )
        design = np.column_stack(columns)
        beta, *_ = np.linalg.lstsq(design, y, rcond=None)
        residual = y - design @ beta
        result.loc[ts] = np.nan
        result.loc[ts, selected] = residual
    return result


def orthogonalize(
    frames: dict[str, pd.DataFrame],
    method: str = "sequential",
) -> dict[str, pd.DataFrame]:
    if method not in METHODS:
        raise ValueError(f"method must be one of {list(METHODS)}")
    names = list(frames)
    if len(names) < 2:
        raise ValueError("orthogonalisation needs at least two factors")
    if method == "sequential":
        out: dict[str, pd.DataFrame] = {}
        bases: list[pd.DataFrame] = []
        for name in names:
            frame = frames[name]
            for base in bases:
                frame = _residualize(frame, base)
            out[name] = frame
            bases.append(frame)
        return out

    out = {}
    for name in names:
        others = [frames[other] for other in names if other != name]
        out[name] = _residualize_many(frames[name], others)
    return out


__all__ = ["METHODS", "orthogonalize"]
