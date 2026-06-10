"""Factor exposure analysis — Barra-style style factor exposures.

Computes each stock's exposure to canonical style factors:
- Size (log market cap)
- Value (inverse PE, inverse PB)
- Momentum (recent returns)
- Volatility (realized vol)
- Liquidity (turnover)
- Growth (earnings/revenue growth)
- Quality (ROE, margins)

Exposure is computed via cross-sectional regression at each date:
    return_i = α + Σ β_k * style_factor_k,i + ε

Returns time-series of β_k with mean, t-stat, and significance.

WorldQuant uses style factor exposures as a primary risk control:
alpha returns should be orthogonal to common style factors.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

logger = logging.getLogger(__name__)


@dataclass
class ExposureResult:
    """Factor exposure result for a single factor."""
    factor_name: str
    mean_exposure: float = 0.0
    std_exposure: float = 0.0
    t_stat: float = 0.0
    p_value: float = 1.0
    significant: bool = False
    exposure_series: list[dict] = field(default_factory=list)  # [{date, beta}]


def compute_barra_exposures(
    returns_pivot: pd.DataFrame,       # (date, symbol) → forward returns
    factor_pivots: dict[str, pd.DataFrame],  # name → (date, symbol) → factor values
    style_factors: list[str] | None = None,
) -> dict:
    """Compute Barra-style factor exposures.

    For each date, runs cross-sectional regression:
        return_i = α + β_size*size_i + β_value*value_i + ... + ε_i

    Returns time-series mean β for each style factor with t-tests.

    Args:
        returns_pivot: (date, symbol) → forward returns.
        factor_pivots: Dict of factor_name → (date, symbol) → factor values.
            Keys should be style factor names like 'size', 'value', 'momentum'.
        style_factors: Optional list of factor names to include. Default: all.

    Returns:
        Dict with per-factor exposure metrics and series for charting.
    """
    if not factor_pivots:
        return {"factors": [], "warning": "No factor data provided"}

    available = list(factor_pivots.keys())
    if style_factors:
        available = [f for f in style_factors if f in factor_pivots]

    if not available:
        return {"factors": [], "warning": "No requested factors available"}

    common_dates = returns_pivot.index
    for fname in available:
        common_dates = common_dates.intersection(factor_pivots[fname].index)
    common_dates = sorted(common_dates)

    if len(common_dates) < 10:
        return {"factors": [], "warning": f"Only {len(common_dates)} common dates"}

    # Per-date regressions
    coef_series: dict[str, list[float]] = {f: [] for f in available}
    t_stat_series: dict[str, list[float]] = {f: [] for f in available}
    exposure_series: dict[str, list[dict]] = {f: [] for f in available}

    for date in common_dates:
        try:
            ret = returns_pivot.loc[date].dropna()
        except KeyError:
            continue

        if len(ret) < 10:
            continue

        # Build X matrix: [1, factor_1, factor_2, ...]
        X_cols = []
        y_mask = ret.index  # stocks with returns

        factor_data = {}
        for fname in available:
            try:
                fvals = factor_pivots[fname].loc[date].reindex(y_mask)
            except KeyError:
                continue
            if fvals.isna().sum() > len(fvals) * 0.5:
                continue  # Too many NaNs
            fvals = fvals.fillna(fvals.median())
            factor_data[fname] = fvals.values
            X_cols.append(fname)

        if len(X_cols) < 1:
            continue

        y = ret.loc[y_mask].values.astype(float)
        valid = ~np.isnan(y)
        if valid.sum() < 10:
            continue

        y = y[valid]

        # Build X with only valid rows
        X = np.column_stack([np.ones(len(y))] + [
            factor_data[f][valid] for f in X_cols
        ])

        try:
            XtX = X.T @ X
            XtX_inv = np.linalg.inv(XtX)
            beta = XtX_inv @ X.T @ y

            # Standard errors
            y_hat = X @ beta
            ss_res = np.sum((y - y_hat) ** 2)
            n = len(y)
            k = len(beta)
            sigma2 = ss_res / (n - k)
            se = np.sqrt(np.diag(XtX_inv) * sigma2)

            for i, fname in enumerate(X_cols):
                b = float(beta[i + 1])
                s = float(se[i + 1])
                t = b / (s + 1e-10)
                coef_series[fname].append(b)
                t_stat_series[fname].append(t)
                exposure_series[fname].append({
                    "date": str(date),
                    "beta": round(b, 6),
                    "t_stat": round(t, 3),
                    "n_stocks": n,
                })
        except np.linalg.LinAlgError:
            continue

    # ── Aggregate results ──
    results = []
    for fname in available:
        vals = coef_series[fname]
        t_vals = t_stat_series[fname]

        if len(vals) < 5:
            results.append({
                "factor": fname,
                "mean_exposure": 0,
                "std_exposure": 0,
                "t_stat": 0,
                "p_value": 1,
                "significant": False,
                "n_periods": len(vals),
                "exposure_series": [],
            })
            continue

        mean = float(np.mean(vals))
        std = float(np.std(vals, ddof=1))
        mean_t = float(np.mean(t_vals))
        p = float(2 * (1 - scipy_stats.t.cdf(abs(mean_t), df=len(vals) - 1)))

        results.append({
            "factor": fname,
            "mean_exposure": round(mean, 6),
            "std_exposure": round(std, 6),
            "t_stat": round(mean_t, 3),
            "p_value": round(p, 6),
            "significant": abs(mean_t) > 1.96,
            "n_periods": len(vals),
            "exposure_series": exposure_series[fname][-200:],  # Limit for charting
        })

    return {
        "factors": results,
        "n_dates": len(common_dates),
    }


def compute_factor_contribution(
    portfolio_returns: pd.Series,
    factor_returns: dict[str, pd.Series],
) -> dict:
    """Brinson-style factor contribution analysis.

    Decomposes portfolio returns into style factor contributions:
        R_p = α + Σ β_k * R_style_k + ε

    Contribution of factor k = β_k * mean(R_style_k) * n_periods

    Args:
        portfolio_returns: Portfolio return series.
        factor_returns: Dict of factor_name → return series.

    Returns:
        Dict with total return, alpha, per-factor contributions, R².
    """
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
        }

    y = portfolio_returns.loc[common_dates].values.astype(float)
    factor_names = sorted(factor_returns.keys())

    X_data = []
    for fname in factor_names:
        X_data.append(factor_returns[fname].loc[common_dates].values.astype(float))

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

    y_hat = X @ beta
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r_squared = float(1 - ss_res / (ss_tot + 1e-10))

    alpha = float(beta[0])
    contributions = []

    for i, fname in enumerate(factor_names):
        factor_mean = float(np.mean(X_data[i]))
        contribution = float(beta[i + 1] * factor_mean * len(y))
        contributions.append({
            "factor": fname,
            "contribution": round(contribution, 6),
            "beta": round(float(beta[i + 1]), 4),
            "factor_mean_return": round(factor_mean, 6),
        })

    total_return = float(np.prod(1 + y) - 1)
    total_abs = sum(abs(c["contribution"]) for c in contributions) + abs(alpha)

    if total_abs > 0:
        residual_pct = round(abs(alpha) / total_abs * 100, 1)
    else:
        residual_pct = 100

    return {
        "n_periods": len(common_dates),
        "total_return": round(total_return, 6),
        "alpha": round(alpha, 6),
        "contributions": contributions,
        "residual_pct": residual_pct,
        "r_squared": round(r_squared, 4),
    }


def compute_style_factors(
    bar_df: pd.DataFrame,
    industry_map: dict[str, str] | None = None,
) -> dict[str, pd.DataFrame]:
    """Compute canonical style factors from raw bar data.

    Returns:
        Dict of factor_name → (date, symbol) DataFrame with factor values.
    """
    if bar_df.empty:
        return {}

    pivots = {}

    # Size: log market cap (if available) or proxy via price * volume
    if "market_cap" in bar_df.columns:
        mc = bar_df.pivot_table(index="date", columns="symbol", values="market_cap")
        pivots["size"] = np.log(mc + 1e-8)
    elif "close" in bar_df.columns and "volume" in bar_df.columns:
        # Proxy: price * average volume as size proxy
        close = bar_df.pivot_table(index="date", columns="symbol", values="close")
        vol = bar_df.pivot_table(index="date", columns="symbol", values="volume")
        pivots["size"] = np.log(close * vol + 1e-8)

    # Momentum: 1-month return (21 trading days)
    if "close" in bar_df.columns:
        close = bar_df.pivot_table(index="date", columns="symbol", values="close")
        pivots["momentum"] = close.pct_change(21)

    # Volatility: 20-day realized volatility
    if "close" in bar_df.columns:
        ret = bar_df.pivot_table(index="date", columns="symbol", values="close").pct_change()
        pivots["volatility"] = ret.rolling(20).std()

    # Liquidity: turnover rate (volume / market cap, or volume proxy)
    if "volume" in bar_df.columns and "close" in bar_df.columns:
        vol = bar_df.pivot_table(index="date", columns="symbol", values="volume")
        close = bar_df.pivot_table(index="date", columns="symbol", values="close")
        pivots["liquidity"] = (vol * close).rolling(20).mean()

    return pivots
