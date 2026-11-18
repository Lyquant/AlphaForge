"""Turn a factor expression into target portfolio weights.

The signal is a cross-section on every rebalance date: the expression is
evaluated over the market panel, the cross-section is ranked, names are
selected, and the selection is weighted. Weights are held until the next
rebalance date, which is what the backtest engine and the paper trader both
consume.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from backend.strategies.spec import StrategySpec

TRADING_DAYS_PER_YEAR = 252


def rebalance_dates(index: pd.DatetimeIndex, frequency: str) -> set[pd.Timestamp]:
    """The dates on which the portfolio is re-formed."""
    if len(index) == 0:
        return set()
    if frequency == "daily":
        return set(index)
    if frequency == "weekly":
        # Every fifth trading day, anchored on the first date of the window.
        return {index[i] for i in range(0, len(index), 5)}
    if frequency == "monthly":
        seen: set[tuple[int, int]] = set()
        dates: set[pd.Timestamp] = set()
        for stamp in index:
            key = (stamp.year, stamp.month)
            if key not in seen:
                seen.add(key)
                dates.add(stamp)
        return dates
    return set(index)


def oriented_signal(spec: StrategySpec, values: pd.DataFrame) -> pd.DataFrame:
    """The signal with the direction applied: higher always means 'long more'."""
    if spec.direction == "lower_is_long":
        return -values
    return values


def _rank_desc(values: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional rank, 1 = best."""
    return values.rank(axis=1, ascending=False, method="first")


def _selection_mask(
    spec: StrategySpec, ranks: pd.DataFrame, valid: pd.DataFrame
) -> pd.DataFrame:
    """Names to hold on each date, given the selection rule."""
    if spec.selection.mode == "top_n":
        keep = ranks <= spec.selection.count
    else:
        counts = valid.sum(axis=1)
        size = np.maximum(1, np.ceil(counts * float(spec.selection.quantile)))
        keep = ranks.le(size, axis=0) & valid
    keep &= valid
    keep &= ranks <= spec.constraints.max_holdings
    return keep.fillna(False)


def _cap_row(weights: np.ndarray, cap: float) -> np.ndarray:
    """Project a weight vector onto the capped simplex (sum 1, each ≤ cap)."""
    if cap <= 0 or not np.isfinite(cap):
        return weights
    if weights.size == 0 or weights.max() <= cap:
        return weights
    low, high = 0.0, 1.0
    while np.minimum(cap, high * weights).sum() < 1.0:
        high *= 2.0
        if high > 1e12:
            break
    for _ in range(60):
        mid = (low + high) / 2.0
        if np.minimum(cap, mid * weights).sum() < 1.0:
            low = mid
        else:
            high = mid
    return np.minimum(cap, high * weights)


def _apply_cap(weights: pd.DataFrame, cap: float) -> pd.DataFrame:
    values = weights.to_numpy(dtype=float)
    for row in range(values.shape[0]):
        row_values = values[row]
        if not np.isfinite(row_values).any():
            continue
        filled = np.nan_to_num(row_values, nan=0.0)
        if filled.max() <= cap:
            continue
        values[row] = _cap_row(filled, cap)
    return pd.DataFrame(values, index=weights.index, columns=weights.columns)


def target_weights(
    spec: StrategySpec,
    values: pd.DataFrame,
    *,
    liquidity: pd.DataFrame | None = None,
    limit_up: pd.DataFrame | None = None,
    volatility: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Target weights per date (rows) and instrument (columns).

    ``values`` is the raw factor panel; ``liquidity`` is an average turnover
    panel used by the liquidity filter; ``limit_up`` marks names that cannot
    be bought (limit-up at the signal date); ``volatility`` feeds the
    ``inverse_vol`` weighting.
    """
    if values.empty:
        return values.copy()

    signal = oriented_signal(spec, values)
    valid = signal.notna() & np.isfinite(signal)

    if liquidity is not None and spec.constraints.min_amount > 0:
        valid &= liquidity.notna() & (liquidity >= spec.constraints.min_amount)

    if limit_up is not None and spec.constraints.skip_limit_moved:
        valid &= ~(limit_up.fillna(0) > 0)

    ranks = _rank_desc(signal.where(valid))
    keep = _selection_mask(spec, ranks, valid)
    counts = keep.sum(axis=1)

    if spec.weighting == "score":
        scored = signal.where(keep)
        shifted = scored.sub(scored.min(axis=1), axis=0)
        raw = shifted.where(shifted > 0, 0.0).fillna(0.0)
        totals = raw.sum(axis=1)
        equal = keep.astype(float).div(counts.replace(0, np.nan), axis=0).fillna(0.0)
        weights = raw.div(totals.replace(0.0, np.nan), axis=0).fillna(0.0)
        weights = weights.where(totals > 0, equal)
    elif spec.weighting == "inverse_vol":
        if volatility is None:
            equal = keep.astype(float).div(counts.replace(0, np.nan), axis=0).fillna(0.0)
            weights = equal
        else:
            inverse = (1.0 / volatility.where(volatility > 0)).where(keep).fillna(0.0)
            totals = inverse.sum(axis=1)
            equal = keep.astype(float).div(counts.replace(0, np.nan), axis=0).fillna(0.0)
            weights = inverse.div(totals.replace(0.0, np.nan), axis=0).fillna(0.0)
            weights = weights.where(totals > 0, equal)
    else:
        weights = keep.astype(float).div(counts.replace(0, np.nan), axis=0).fillna(0.0)

    weights = _apply_cap(weights, float(spec.constraints.max_weight))
    weights = weights.where(keep, 0.0)
    return weights


def inverse_volatility(
    close: pd.DataFrame, window: int = 20
) -> pd.DataFrame:
    """Annualised volatility per date and instrument."""
    returns = close.pct_change()
    vol = returns.rolling(window, min_periods=max(2, window // 2)).std()
    return vol * np.sqrt(TRADING_DAYS_PER_YEAR)


def liquidity_filter(amount: pd.DataFrame, window: int = 20) -> pd.DataFrame:
    """Average daily turnover over the window."""
    return amount.rolling(window, min_periods=max(2, window // 2)).mean()


def holdings_summary(weights: pd.DataFrame, top: int = 10) -> list[dict]:
    """The last rebalance's holdings, for the strategy detail page."""
    if weights.empty:
        return []
    last = weights.iloc[-1]
    selected = last[last > 0].sort_values(ascending=False)
    return [
        {"ts_code": code, "weight": float(weight)} for code, weight in selected.head(top).items()
    ]


__all__ = [
    "TRADING_DAYS_PER_YEAR",
    "holdings_summary",
    "inverse_volatility",
    "liquidity_filter",
    "oriented_signal",
    "rebalance_dates",
    "target_weights",
]
