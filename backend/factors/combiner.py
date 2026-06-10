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

    Vectorized: for each date, builds a single design matrix and
    computes residuals for all factor columns simultaneously.

    Args:
        factor_data: MultiIndex DataFrame (date, instrument) x factor_columns
        market_cap: MultiIndex DataFrame (date, instrument) x ['market_cap']

    Returns:
        Market-cap neutralized factor DataFrame
    """
    from numpy.linalg import lstsq

    neutralized = {}
    n_factors = len(factor_data.columns)

    for date in factor_data.index.get_level_values(0).unique():
        try:
            fac = factor_data.loc[date]  # (n_instruments, n_factors)
        except KeyError:
            continue

        cap = market_cap.loc[date] if date in market_cap.index.get_level_values(0) else None
        if cap is None or cap.empty:
            for col in factor_data.columns:
                neutralized[(date, col)] = factor_data.loc[date, col]
            continue

        ln_cap = np.log(cap["market_cap"].values + 1e-8)
        valid_cap = ~np.isnan(ln_cap)
        cap_vals = ln_cap[valid_cap]

        if len(cap_vals) < 20:
            for col in factor_data.columns:
                neutralized[(date, col)] = factor_data.loc[date, col]
            continue

        common = fac.index[valid_cap] if len(valid_cap) == len(fac) else fac.index.intersection(cap.dropna().index)
        if len(common) < 20:
            for col in factor_data.columns:
                neutralized[(date, col)] = factor_data.loc[date, col]
            continue

        # Build X matrix once: [1, ln_cap]
        cap_common = np.log(cap.loc[common]["market_cap"].values + 1e-8)
        X = np.column_stack([np.ones(len(common)), cap_common])

        for col in factor_data.columns:
            y = fac.loc[common][col].values.astype(float)
            valid = ~np.isnan(y)
            if valid.sum() < 20:
                neutralized[(date, col)] = factor_data.loc[date, col]
                continue

            X_valid = X[valid]
            y_valid = y[valid]
            try:
                residual = y_valid - X_valid @ lstsq(X_valid, y_valid, rcond=None)[0]
                result = np.full(len(fac), np.nan)
                result[valid] = residual
                neutralized[(date, col)] = pd.Series(result, index=fac.index)
            except np.linalg.LinAlgError:
                neutralized[(date, col)] = factor_data.loc[date, col]

    if not neutralized:
        return factor_data

    return pd.DataFrame(
        {col: pd.Series({(d, c): neutralized.get((d, c), factor_data.loc[d, col])
                        for d in factor_data.index.get_level_values(0).unique()
                        for c in [col]}, name=col)
         for col in factor_data.columns}
    ).reindex(factor_data.index)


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


# ── Portfolio Weight Optimizer ────────────────────────────────────────

def optimize_weights_mvo(
    factor_returns: pd.DataFrame,
    risk_aversion: float = 3.0,
    max_weight: float = 0.5,
    min_weight: float = 0.0,
) -> dict[str, float]:
    """Mean-Variance Optimization (Markowitz).

    Maximizes: μ'w - (γ/2) w'Σw
    Subject to: Σw = 1, min_weight ≤ w_i ≤ max_weight

    Args:
        factor_returns: DataFrame of factor returns (n_dates × n_factors)
        risk_aversion: Risk aversion coefficient (γ)
        max_weight: Maximum single factor weight
        min_weight: Minimum single factor weight (0 = long-only)

    Returns:
        Dict of factor_name → optimal weight
    """
    from scipy.optimize import minimize

    n_factors = len(factor_returns.columns)
    mu = factor_returns.mean().values
    Sigma = factor_returns.cov().values

    # Objective: -μ'w + (γ/2) w'Σw
    def objective(w):
        return -(mu @ w) + 0.5 * risk_aversion * (w @ Sigma @ w)

    def grad(w):
        return -mu + risk_aversion * (Sigma @ w)

    # Constraints: sum to 1
    constraints = [{'type': 'eq', 'fun': lambda w: np.sum(w) - 1}]

    # Bounds
    bounds = [(min_weight, max_weight)] * n_factors

    # Initial guess: equal weight
    w0 = np.ones(n_factors) / n_factors

    result = minimize(objective, w0, jac=grad, method='SLSQP',
                     bounds=bounds, constraints=constraints,
                     options={'ftol': 1e-12, 'maxiter': 1000})

    if not result.success:
        # Fallback to equal weight
        return {col: 1.0 / n_factors for col in factor_returns.columns}

    weights = np.clip(result.x, min_weight, max_weight)
    weights = weights / weights.sum()  # Re-normalize

    return {col: round(float(weights[i]), 4) for i, col in enumerate(factor_returns.columns)}


def optimize_weights_risk_parity(
    factor_returns: pd.DataFrame,
    max_iterations: int = 1000,
) -> dict[str, float]:
    """Risk Parity optimization — equal risk contribution from each factor.

    Uses the CCD (Cyclical Coordinate Descent) algorithm.
    """
    n = len(factor_returns.columns)
    Sigma = factor_returns.cov().values

    # Start with equal weights
    w = np.ones(n) / n

    for _ in range(max_iterations):
        for i in range(n):
            # Risk contribution of factor i
            sigma_p = np.sqrt(w @ Sigma @ w)
            if sigma_p < 1e-10:
                continue

            # Marginal risk contribution
            mr = Sigma @ w
            rc_i = w[i] * mr[i] / sigma_p
            target_rc = sigma_p / n  # Equal risk contribution

            # Update weight
            if mr[i] > 1e-10:
                w[i] = target_rc * sigma_p / mr[i]
            w[i] = max(w[i], 1e-8)

        # Normalize
        w = w / w.sum()

    return {col: round(float(w[i]), 4) for i, col in enumerate(factor_returns.columns)}


def optimize_weights(
    factor_returns: pd.DataFrame,
    method: str = "equal_weight",
    risk_aversion: float = 3.0,
    max_weight: float = 0.5,
) -> dict[str, float]:
    """Optimize factor combination weights.

    Args:
        factor_returns: DataFrame of factor returns (n_dates × n_factors)
        method: "equal_weight", "ic_weight", "ir_weight", "mvo", "risk_parity"
        risk_aversion: Risk aversion for MVO
        max_weight: Maximum single factor weight

    Returns:
        Dict of factor_name → weight
    """
    if method == "equal_weight":
        n = len(factor_returns.columns)
        return {col: round(1.0 / n, 4) for col in factor_returns.columns}

    elif method == "ic_weight":
        ic_scores = factor_returns.mean().abs()
        total = ic_scores.sum()
        if total > 0:
            return {col: round(float(ic_scores[col] / total), 4) for col in factor_returns.columns}
        return optimize_weights(factor_returns, "equal_weight")

    elif method == "ir_weight":
        ir_scores = (factor_returns.mean() / (factor_returns.std() + 1e-8)).abs()
        total = ir_scores.sum()
        if total > 0:
            return {col: round(float(ir_scores[col] / total), 4) for col in factor_returns.columns}
        return optimize_weights(factor_returns, "equal_weight")

    elif method == "mvo":
        return optimize_weights_mvo(factor_returns, risk_aversion=risk_aversion, max_weight=max_weight)

    elif method == "risk_parity":
        return optimize_weights_risk_parity(factor_returns)

    else:
        return optimize_weights(factor_returns, "equal_weight")
