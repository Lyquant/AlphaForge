"""Factor combiner - multi-factor synthesis

Combines individual factors into composite signals:
- Equal-weighted combination
- IC-weighted combination
- IR-weighted combination
- Cross-sectional normalization
"""

import numpy as np
import pandas as pd
from typing import Optional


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
        # Use absolute IC scores as IR proxy for weighting
        weights = np.array([ic_scores.get(col, 0) for col in norm_data.columns])
        weights = np.abs(weights)
        w_sum = weights.sum()
        if w_sum > 0:
            weights = weights / w_sum
        return (norm_data * weights).sum(axis=1)

    else:
        return norm_data.mean(axis=1)
