"""Factor combiner - multi-factor synthesis

Combines individual factors into composite signals:
- Equal-weighted combination
- IC-weighted combination
- IR-weighted combination
- Cross-sectional normalization
- Market-cap neutralization
- Industry neutralization
- Gram-Schmidt orthogonalization
"""

import numpy as np
import pandas as pd
from typing import Optional, Sequence


def cross_sectional_normalize(factor_data: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional Z-score normalization.

    Args:
        factor_data: MultiIndex DataFrame (date, instrument) x factor_columns

    Returns:
        Normalized factor DataFrame
    """
    normalized = factor_data.groupby(level=0).transform(
        lambda x: (x - x.mean()) / (x.std() + 1e-8)
    )
    # Clip extreme values
    normalized = normalized.clip(-5, 5)
    return normalized


def neutralize_market_cap(
    factor_data: pd.DataFrame,
    market_cap: pd.DataFrame,
) -> pd.DataFrame:
    """Market-cap neutralization (remove size bias).

    Args:
        factor_data: MultiIndex DataFrame (date, instrument) x factor_columns
        market_cap: MultiIndex DataFrame (date, instrument) x ['market_cap']

    Returns:
        Market-cap neutralized factor DataFrame
    """
    neutralized = factor_data.copy()
    ln_cap = np.log(market_cap["market_cap"] + 1e-8)

    for col in factor_data.columns:
        for date in factor_data.index.get_level_values(0).unique():
            fac = factor_data.loc[date, col]
            cap = ln_cap.loc[date]
            common = fac.index.intersection(cap.index)

            if len(common) < 20:
                continue

            # Simple linear regression residual
            from numpy.linalg import lstsq
            X = np.column_stack([np.ones(len(common)), cap.loc[common].values])
            y = fac.loc[common].values
            residual = y - X @ lstsq(X, y, rcond=None)[0]

            neutralized.loc[date, col] = residual

    return neutralized


def combine_factors(
    factor_data: pd.DataFrame,
    ic_scores: Optional[dict[str, float]] = None,
    method: str = "equal_weight",
) -> pd.Series:
    """Combine multiple factors into a composite signal.

    Args:
        factor_data: MultiIndex DataFrame (date, instrument) x factor_columns
        ic_scores: Dict of factor_name -> IC score for weighting
        method: "equal_weight", "ic_weight", or "ir_weight"

    Returns:
        MultiIndex Series of composite signal
    """
    # Normalize first
    norm_data = cross_sectional_normalize(factor_data)

    if method == "equal_weight":
        return norm_data.mean(axis=1)

    elif method == "ic_weight" and ic_scores:
        weights = np.array([ic_scores.get(col, 0) for col in norm_data.columns])
        weights = np.abs(weights)
        w_sum = weights.sum()
        if w_sum > 0:
            weights = weights / w_sum
        return (norm_data * weights).sum(axis=1)

    elif method == "ir_weight" and ic_scores:
        # Use IC scores as-is (can be negative for shorting), squared to penalize weak signals
        scores = np.array([ic_scores.get(col, 0) for col in norm_data.columns])
        # Square to emphasize stronger signals (IR-like behavior)
        weights = scores ** 2
        w_sum = weights.sum()
        if w_sum > 0:
            weights = weights / w_sum
        return (norm_data * weights).sum(axis=1)

    else:
        return norm_data.mean(axis=1)


def orthogonalize_factors(
    factor_data: pd.DataFrame,
    order: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """Gram-Schmidt orthogonalization of factor data.

    Removes linear dependence between factors by sequentially
    orthogonalizing each factor against the preceding ones.

    Args:
        factor_data: MultiIndex DataFrame (date, instrument) x factor_columns
        order: Order in which to orthogonalize factors. First factor is kept
            as-is; each subsequent factor is orthogonalized against all
            preceding factors. Default: order by descending |mean| (strongest first).

    Returns:
        Orthogonalized factor DataFrame with same index and columns.
    """
    if factor_data.empty:
        return factor_data

    if order is None:
        # Default: strongest factors first (by absolute mean)
        means = factor_data.mean().abs().sort_values(ascending=False)
        order = means.index.tolist()

    order = [c for c in order if c in factor_data.columns]
    if not order:
        return factor_data

    result = {}
    prev_ortho = []  # Previously orthogonalized factor columns

    for col in order:
        fac = factor_data[col].dropna()
        if fac.empty:
            result[col] = factor_data[col]
            continue

        # Flatten for regression
        fac_vals = fac.values.copy()
        date_indices = fac.index

        # Build design matrix from previously orthogonalized factors
        if prev_ortho:
            X_vals = []
            for prev_col in prev_ortho:
                prev = result[prev_col].reindex(date_indices)
                X_vals.append(prev.values)
            X = np.column_stack([np.ones(len(date_indices))] + X_vals)

            # Residualize
            valid = ~np.isnan(fac_vals) & ~np.any(np.isnan(np.column_stack(X_vals)), axis=1)
            if valid.sum() < len(prev_ortho) + 3:
                # Not enough data for regression
                result[col] = factor_data[col]
                prev_ortho.append(col)
                continue

            from numpy.linalg import lstsq
            y = fac_vals[valid]
            X_valid = X[valid]
            residual = np.full(len(fac_vals), np.nan)
            residual[valid] = y - X_valid @ lstsq(X_valid, y, rcond=None)[0]

            result[col] = pd.Series(residual, index=date_indices)
        else:
            result[col] = fac

        prev_ortho.append(col)

    # Reconstruct DataFrame with original column order
    return pd.DataFrame(result)[list(factor_data.columns)]


def neutralize_by_industry(
    factor_data: pd.DataFrame,
    industry_map: pd.Series,
) -> pd.DataFrame:
    """Industry-neutralize factor values within each cross-section.

    For each date, subtracts the industry mean so that factor values
    represent deviation from industry peers.

    Args:
        factor_data: MultiIndex DataFrame (date, instrument) x factor_columns
        industry_map: Series with instrument index → industry string
            (cross-sectional, same industry applied to all dates).

    Returns:
        Industry-neutralized factor DataFrame.
    """
    if factor_data.empty or industry_map.empty:
        return factor_data

    neutralized = factor_data.copy()

    # Build a (date, instrument) → industry mapping by expanding the cross-sectional map
    instruments = factor_data.index.get_level_values(1).unique()
    date_industry = industry_map.reindex(instruments).dropna()
    if date_industry.empty:
        return factor_data

    for col in factor_data.columns:
        fac = factor_data[col].copy()

        # Join factor data with industry mapping per date
        for date in factor_data.index.get_level_values(0).unique():
            try:
                date_fac = neutralized.loc[date, col].dropna()
            except KeyError:
                continue

            if len(date_fac) < 3:
                continue

            # Map each instrument to its industry
            date_ind = date_industry.reindex(date_fac.index).dropna()
            if len(date_ind) < 3:
                continue

            # Compute industry means and subtract
            fac_aligned = date_fac.loc[date_ind.index]
            for ind_name in date_ind.unique():
                mask = date_ind == ind_name
                if mask.sum() < 2:
                    continue
                ind_mean = fac_aligned[mask].mean()
                if np.isnan(ind_mean):
                    continue
                neutralized.loc[(date, date_ind[mask].index), col] = fac_aligned[mask] - ind_mean

    return neutralized


def get_industry_map(symbols: list[str]) -> pd.Series:
    """Build industry map from fundamental_stock_info table.

    Returns:
        Series with (date, instrument) index → industry string.
        Dates are replicated from the full date range in factor_data.
    """
    from backend.core.db import query

    if not symbols:
        return pd.Series(dtype=str)

    sym_placeholder = ",".join(["%s"] * len(symbols))
    rows = query(
        f"SELECT code, industry FROM fundamental_stock_info WHERE code IN ({sym_placeholder})",
        tuple(symbols),
    )
    if not rows:
        return pd.Series(dtype=str)

    return pd.Series(
        {r["code"]: (r["industry"] or "Unknown") for r in rows if r.get("industry")},
        name="industry",
    )
