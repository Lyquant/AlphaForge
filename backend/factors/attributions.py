"""Factor attribution analysis — decompose returns into factor contributions.

Provides Brinson-style attribution and time-series regression attribution.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def factor_attribution(
    portfolio_returns: pd.Series,
    factor_returns: dict[str, pd.Series],
    method: str = "timeseries_regression",
) -> dict:
    """Decompose portfolio returns into factor contributions.

    Uses time-series regression: R_p = α + Σ w_k * R_f_k + ε
    Contribution of factor k = β_k * mean(R_f_k) * n_periods

    Args:
        portfolio_returns: Series of portfolio returns (DatetimeIndex)
        factor_returns: Dict of factor_name → Series of factor returns
        method: "timeseries_regression" (default) or "brinson"

    Returns:
        Dict with:
        - n_periods: number of periods
        - total_return: total portfolio return
        - alpha: residual alpha
        - contributions: list of {factor, contribution, weight, factor_return}
        - residual_pct: percentage of return unexplained
        - r_squared: regression R²
    """
    # Align all series
    common_dates = portfolio_returns.index
    for fname, fs in factor_returns.items():
        common_dates = common_dates.intersection(fs.index)
    common_dates = sorted(common_dates)

    if len(common_dates) < 10:
        return {
            "n_periods": len(common_dates),
            "total_return": 0,
            "alpha": 0,
            "contributions": [],
            "residual_pct": 100,
            "r_squared": 0,
            "message": "Not enough aligned data for attribution",
        }

    y = portfolio_returns.loc[common_dates].values.astype(float)

    # Build factor matrix
    factor_names = sorted(factor_returns.keys())
    X_data = []
    for fname in factor_names:
        fs = factor_returns[fname].loc[common_dates].values.astype(float)
        X_data.append(fs)

    if not X_data:
        return {
            "n_periods": len(common_dates),
            "total_return": float(np.prod(1 + y) - 1),
            "alpha": 0,
            "contributions": [],
            "residual_pct": 100,
            "r_squared": 0,
        }

    X = np.column_stack([np.ones(len(y))] + X_data)

    # OLS
    try:
        XtX_inv = np.linalg.inv(X.T @ X)
        beta = XtX_inv @ X.T @ y
    except np.linalg.LinAlgError:
        return {
            "n_periods": len(common_dates),
            "total_return": float(np.prod(1 + y) - 1),
            "alpha": 0,
            "contributions": [],
            "residual_pct": 100,
            "r_squared": 0,
        }

    # Residuals and R²
    y_hat = X @ beta
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r_squared = float(1 - ss_res / (ss_tot + 1e-10))

    alpha = float(beta[0])

    # Factor contributions
    contributions = []
    total_explained = 0
    for i, fname in enumerate(factor_names):
        factor_mean = float(np.mean(X_data[i]))
        contribution = float(beta[i + 1] * factor_mean * len(y))
        total_explained += abs(contribution)
        contributions.append({
            "factor": fname,
            "contribution": round(contribution, 6),
            "beta": round(float(beta[i + 1]), 4),
            "factor_mean_return": round(factor_mean, 6),
            "pct_of_total": 0,  # computed below
        })

    # Compute percentages
    total_abs = sum(abs(c["contribution"]) for c in contributions) + abs(alpha)
    if total_abs > 0:
        for c in contributions:
            c["pct_of_total"] = round(abs(c["contribution"]) / total_abs * 100, 1)
        residual_pct = round(abs(alpha) / total_abs * 100, 1)
    else:
        residual_pct = 100

    total_return = float(np.prod(1 + y) - 1)

    return {
        "n_periods": len(common_dates),
        "total_return": round(total_return, 6),
        "alpha": round(alpha, 6),
        "contributions": contributions,
        "residual_pct": residual_pct,
        "r_squared": round(r_squared, 4),
    }
