"""Fama-MacBeth regression engine for factor research.

Two-pass regression:
1. Cross-sectional regression at each time t:
   return_i,t = α_t + Σ β_k,t * factor_k,i,t + ε_i,t
2. Time-series average of coefficients:
   β̄_k = (1/T) Σ β_k,t
   t-stat(β̄_k) = β̄_k / (std(β_k,t) / √T)

This estimates factor risk premiums and tests statistical significance.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

logger = logging.getLogger(__name__)


@dataclass
class CrossSectionalResult:
    """Result from a single cross-sectional regression."""
    date: str
    intercept: float
    intercept_t: float
    intercept_p: float
    coefficients: dict[str, float]       # factor_name → beta
    t_statistics: dict[str, float]       # factor_name → t-stat
    p_values: dict[str, float]           # factor_name → p-value
    r_squared: float
    n_stocks: int


@dataclass
class FamaMacBethResult:
    """Complete Fama-MacBeth regression result."""
    factor_names: list[str]
    n_periods: int
    # Time-series averages
    mean_coefficients: dict[str, float]   # factor_name → mean beta
    mean_intercept: float
    # Time-series standard errors
    se_coefficients: dict[str, float]     # factor_name → std(beta) / sqrt(T)
    se_intercept: float
    # t-statistics and p-values
    t_statistics: dict[str, float]
    t_stat_intercept: float
    p_values: dict[str, float]
    p_value_intercept: float
    # Significance flags (|t| > 1.96 at 5%)
    significant: dict[str, bool]
    significant_intercept: bool
    # Newey-West HAC standard errors and t-stats (lag=3 default)
    nw_se_coefficients: dict[str, float] = field(default_factory=dict)
    nw_t_statistics: dict[str, float] = field(default_factory=dict)
    nw_p_values: dict[str, float] = field(default_factory=dict)
    nw_significant: dict[str, bool] = field(default_factory=dict)
    # R-squared series
    mean_r_squared: float
    r_squared_series: list[dict]  # [{date, r_squared}]
    # Per-period results (for charting)
    period_results: list[dict]  # [{date, intercept, coefficients, r_squared, n_stocks}]


def _newey_west_se(coef_series: np.ndarray, lags: int = 3) -> float:
    """Newey-West HAC standard error for a time series of coefficients.

    Computes the heteroskedasticity-and-autocorrelation-consistent (HAC)
    standard error for the mean of a coefficient time series.

    SE_NW = sqrt( (1/T) * [γ₀ + 2 * Σ_{j=1}^{lags} (1 - j/(lags+1)) * γⱼ] )

    where γⱼ is the j-th autocovariance of the coefficient series.

    Args:
        coef_series: Time series of coefficient estimates (from cross-sectional regressions).
        lags: Number of autocorrelation lags (default 3).

    Returns:
        Newey-West standard error of the mean.
    """
    T = len(coef_series)
    if T < 5:
        return float(np.std(coef_series, ddof=1) / np.sqrt(T))

    mean = np.mean(coef_series)
    centered = coef_series - mean

    # γ₀: variance
    gamma_0 = float(np.mean(centered ** 2))

    # Σ weighted autocovariances
    hac = gamma_0
    for j in range(1, lags + 1):
        if j >= T:
            break
        gamma_j = float(np.mean(centered[j:] * centered[:-j]))
        weight = 1.0 - j / (lags + 1)  # Bartlett kernel
        hac += 2.0 * weight * gamma_j

    return float(np.sqrt(hac / T))


def fama_macbeth_regression(
    returns: pd.DataFrame,    # (n_dates, n_stocks) — forward returns
    factors: pd.DataFrame,    # (n_dates, n_stocks, n_factors) — factor values
    min_stocks: int = 30,
    winsorize_pct: Optional[float] = None,
) -> FamaMacBethResult:
    """Run Fama-MacBeth two-pass regression.

    Args:
        returns: DataFrame with DatetimeIndex, columns = stock symbols, values = forward returns
        factors: DataFrame with DatetimeIndex, MultiIndex columns = (factor_name, stock)
                 or dict[str, pd.DataFrame] of factor_name → (n_dates × n_stocks)
        min_stocks: Minimum stocks required per cross-section
        winsorize_pct: Winsorize returns at this percentile (e.g., 1.0 for 1st/99th)

    Returns:
        FamaMacBethResult with all coefficients, t-stats, p-values
    """
    # Normalize factors input
    if isinstance(factors, dict):
        factor_names = list(factors.keys())
        factor_dfs = factors
    else:
        # Assume columns are MultiIndex (factor_name, stock) or flat
        if isinstance(factors.columns, pd.MultiIndex):
            factor_names = list(factors.columns.get_level_values(0).unique())
            factor_dfs = {
                fname: factors.xs(fname, axis=1, level=0)
                for fname in factor_names
            }
        else:
            factor_names = ['factor']
            factor_dfs = {'factor': factors}

    # Align dates
    common_dates = returns.index
    for fname, fdf in factor_dfs.items():
        common_dates = common_dates.intersection(fdf.index)
    common_dates = sorted(common_dates)

    if len(common_dates) < 2:
        raise ValueError(f"Not enough common dates for regression: {len(common_dates)}")

    # Per-period cross-sectional regressions
    period_results: list[dict] = []
    cs_results: list[CrossSectionalResult] = []
    coef_series: dict[str, list[float]] = {fname: [] for fname in factor_names}
    intercept_series: list[float] = []
    r_squared_series: list[float] = []

    for date in common_dates:
        try:
            ret = returns.loc[date].dropna()
            if len(ret) < min_stocks:
                continue

            # Build X matrix
            X_cols = []
            valid_mask = ret.index  # stocks with returns
            X_data = []

            for fname, fdf in factor_dfs.items():
                fvals = fdf.loc[date] if date in fdf.index else pd.Series(dtype=float)
                fvals = fvals.reindex(valid_mask)
                if fvals.isna().sum() > len(fvals) * 0.5:
                    # Too many NaNs in this factor for this date
                    break
                fvals = fvals.fillna(fvals.median())
                X_cols.append(fname)
                X_data.append(fvals.values)
            else:
                # All factors loaded successfully
                if len(X_cols) < 1:
                    continue

                y = ret.loc[valid_mask].values
                # Winsorize
                if winsorize_pct:
                    lo, hi = np.percentile(y, winsorize_pct), np.percentile(y, 100 - winsorize_pct)
                    y = np.clip(y, lo, hi)

                X = np.column_stack([np.ones(len(y))] + X_data)

                # OLS: β = (X'X)⁻¹ X'y
                try:
                    XtX = X.T @ X
                    XtX_inv = np.linalg.inv(XtX)
                    beta = XtX_inv @ X.T @ y

                    # Residuals and R²
                    y_hat = X @ beta
                    ss_res = np.sum((y - y_hat) ** 2)
                    ss_tot = np.sum((y - y.mean()) ** 2)
                    r_sq = 1 - ss_res / (ss_tot + 1e-10)

                    # Standard errors
                    n = len(y)
                    k = len(beta)
                    sigma2 = ss_res / (n - k)
                    se = np.sqrt(np.diag(XtX_inv) * sigma2)
                    t_stats = beta / (se + 1e-10)
                    p_vals = [2 * (1 - scipy_stats.t.cdf(abs(t), df=n - k)) for t in t_stats]

                    # Store results
                    intercept_series.append(float(beta[0]))
                    for i, fname in enumerate(X_cols):
                        coef_series[fname].append(float(beta[i + 1]))

                    r_squared_series.append(float(r_sq))
                    period_results.append({
                        'date': str(date),
                        'intercept': round(float(beta[0]), 6),
                        'intercept_t': round(float(t_stats[0]), 3),
                        'coefficients': {fname: round(float(beta[i + 1]), 6) for i, fname in enumerate(X_cols)},
                        't_statistics': {fname: round(float(t_stats[i + 1]), 3) for i, fname in enumerate(X_cols)},
                        'r_squared': round(float(r_sq), 6),
                        'n_stocks': n,
                    })

                except np.linalg.LinAlgError:
                    continue  # Singular matrix, skip

        except Exception as e:
            logger.debug(f"Fama-MacBeth period {date} failed: {e}")
            continue

    if len(intercept_series) < 5:
        raise ValueError(f"Not enough valid periods for Fama-MacBeth: {len(intercept_series)}")

    # Time-series averages and t-tests
    T = len(intercept_series)
    n_factors = len(factor_names)

    mean_intercept = float(np.mean(intercept_series))
    se_intercept = float(np.std(intercept_series, ddof=1) / np.sqrt(T))
    t_stat_intercept = mean_intercept / (se_intercept + 1e-10)
    p_value_intercept = float(2 * (1 - scipy_stats.t.cdf(abs(t_stat_intercept), df=T - 1)))

    mean_coefficients = {}
    se_coefficients = {}
    t_statistics = {}
    p_values = {}
    significant = {}

    for fname in factor_names:
        vals = coef_series[fname]
        if len(vals) < 2:
            mean_coefficients[fname] = 0.0
            se_coefficients[fname] = 0.0
            t_statistics[fname] = 0.0
            p_values[fname] = 1.0
            significant[fname] = False
            continue

        mean = float(np.mean(vals))
        se = float(np.std(vals, ddof=1) / np.sqrt(T))
        t = mean / (se + 1e-10)
        p = float(2 * (1 - scipy_stats.t.cdf(abs(t), df=T - 1)))

        mean_coefficients[fname] = mean
        se_coefficients[fname] = se
        t_statistics[fname] = t
        p_values[fname] = p
        significant[fname] = abs(t) > 1.96

    # ── Newey-West HAC standard errors (lag=3) ──
    nw_se_coefficients = {}
    nw_t_statistics = {}
    nw_p_values = {}
    nw_significant = {}

    for fname in factor_names:
        vals = coef_series[fname]
        if len(vals) < 5:
            nw_se_coefficients[fname] = 0.0
            nw_t_statistics[fname] = 0.0
            nw_p_values[fname] = 1.0
            nw_significant[fname] = False
            continue

        mean = mean_coefficients[fname]
        nw_se = _newey_west_se(np.array(vals), lags=3)
        nw_t = mean / (nw_se + 1e-10)
        nw_p = float(2 * (1 - scipy_stats.t.cdf(abs(nw_t), df=T - 1)))

        nw_se_coefficients[fname] = nw_se
        nw_t_statistics[fname] = nw_t
        nw_p_values[fname] = nw_p
        nw_significant[fname] = abs(nw_t) > 1.96

    return FamaMacBethResult(
        factor_names=factor_names,
        n_periods=T,
        mean_coefficients=mean_coefficients,
        mean_intercept=mean_intercept,
        se_coefficients=se_coefficients,
        se_intercept=se_intercept,
        t_statistics=t_statistics,
        t_stat_intercept=t_stat_intercept,
        p_values=p_values,
        p_value_intercept=p_value_intercept,
        significant=significant,
        significant_intercept=abs(t_stat_intercept) > 1.96,
        nw_se_coefficients=nw_se_coefficients,
        nw_t_statistics=nw_t_statistics,
        nw_p_values=nw_p_values,
        nw_significant=nw_significant,
        mean_r_squared=float(np.mean(r_squared_series)) if r_squared_series else 0.0,
        r_squared_series=[
            {'date': period_results[i]['date'], 'r_squared': period_results[i]['r_squared']}
            for i in range(len(period_results))
        ],
        period_results=period_results,
    )


def run_fama_macbeth_for_factors(
    factor_names: list[str],
    stock_pool: str = "",
    start_date: str = "",
    end_date: str = "",
    winsorize_pct: Optional[float] = None,
) -> dict:
    """High-level Fama-MacBeth runner using data from the database.

    Returns a JSON-serializable dict with the regression results.
    """
    from backend.core.db import query
    import json

    # Load forward returns
    where = "WHERE 1=1"
    params: list = []
    if start_date:
        where += " AND date >= %s"
        params.append(start_date)
    if end_date:
        where += " AND date <= %s"
        params.append(end_date)

    # Get stock pool symbols
    symbols = None
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            syms = pool_rows[0].get("symbols")
            if isinstance(syms, str):
                try:
                    syms = json.loads(syms)
                except Exception:
                    syms = []
            if isinstance(syms, list) and syms:
                symbols = syms[:500]  # Limit for performance
                where += " AND symbol = ANY(%s)"
                params.append(symbols)

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {where} ORDER BY symbol, date",
        tuple(params),
    )
    if not bar_rows:
        raise ValueError("No bar data found for the specified criteria")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    bar_df = bar_df.dropna(subset=["forward_return"])

    # Pivot to (date × symbol) returns matrix
    returns_pivot = bar_df.pivot_table(index="date", columns="symbol", values="forward_return")
    returns_pivot.index = pd.to_datetime(returns_pivot.index)
    returns_pivot = returns_pivot.sort_index()

    # Load factor values
    available_factors = []
    factor_dfs = {}

    all_symbols = sorted(returns_pivot.columns.tolist())

    for fname in factor_names:
        sym_placeholder = ",".join(["%s"] * len(all_symbols)) if all_symbols else ""
        where_f = "WHERE factor_name = %s"
        params_f: list = [fname]
        if all_symbols:
            where_f += f" AND instrument IN ({sym_placeholder})"
            params_f.extend(all_symbols)
        if start_date:
            where_f += " AND date >= %s"
            params_f.append(start_date)
        if end_date:
            where_f += " AND date <= %s"
            params_f.append(end_date)

        f_rows = query(
            f"SELECT instrument, date, factor_value FROM factor_values {where_f}",
            tuple(params_f),
        )
        if not f_rows:
            continue

        f_df = pd.DataFrame(f_rows)
        f_df["date"] = pd.to_datetime(f_df["date"])
        f_pivot = f_df.pivot_table(index="date", columns="instrument", values="factor_value")
        f_pivot.index = pd.to_datetime(f_pivot.index)
        f_pivot = f_pivot.sort_index()

        if len(f_pivot) < 10:
            continue

        # Reindex to match returns
        f_pivot = f_pivot.reindex(index=returns_pivot.index, columns=returns_pivot.columns)
        factor_dfs[fname] = f_pivot
        available_factors.append(fname)

    if not factor_dfs:
        raise ValueError("No factor data found matching the criteria")

    # Run regression
    result = fama_macbeth_regression(
        returns=returns_pivot,
        factors=factor_dfs,
        min_stocks=10,
        winsorize_pct=winsorize_pct,
    )

    # Convert to JSON-serializable
    return {
        "factor_names": result.factor_names,
        "n_periods": result.n_periods,
        "mean_coefficients": {k: round(v, 6) for k, v in result.mean_coefficients.items()},
        "mean_intercept": round(result.mean_intercept, 6),
        "se_coefficients": {k: round(v, 6) for k, v in result.se_coefficients.items()},
        "se_intercept": round(result.se_intercept, 6),
        "t_statistics": {k: round(v, 3) for k, v in result.t_statistics.items()},
        "t_stat_intercept": round(result.t_stat_intercept, 3),
        "p_values": {k: round(v, 6) for k, v in result.p_values.items()},
        "p_value_intercept": round(result.p_value_intercept, 6),
        "significant": result.significant,
        "significant_intercept": result.significant_intercept,
        # Newey-West HAC (robust to heteroskedasticity + autocorrelation)
        "nw_se_coefficients": {k: round(v, 6) for k, v in result.nw_se_coefficients.items()},
        "nw_t_statistics": {k: round(v, 3) for k, v in result.nw_t_statistics.items()},
        "nw_p_values": {k: round(v, 6) for k, v in result.nw_p_values.items()},
        "nw_significant": result.nw_significant,
        "mean_r_squared": round(result.mean_r_squared, 6),
        "r_squared_series": result.r_squared_series[-200:],  # Limit for charting
        "period_results": result.period_results[-200:],
    }
