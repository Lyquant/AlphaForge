"""Fundamental / cross-sectional factor computation — NumPy vectorized.

Input: 2D arrays (n_dates, n_symbols) for each fundamental metric.
Output: dict of 2D arrays (n_dates, n_symbols) with factor names.

Most fundamental factors are pass-through (no rolling computation needed).
The cross-sectional ranking is done per date row.
"""

import numpy as np
from scipy.stats import rankdata


def compute_valuation_numpy(
    pe_ratio: np.ndarray,
    pb_ratio: np.ndarray,
    ps_ratio: np.ndarray,
    dividend_yield: np.ndarray,
) -> dict[str, np.ndarray]:
    """Valuation factors.

    Returns pe_ratio, pb_ratio, ps_ratio, dividend_yield, inverse_pe.
    """
    factors = {
        "pe_ratio": pe_ratio.copy(),
        "pb_ratio": pb_ratio.copy(),
        "ps_ratio": ps_ratio.copy(),
        "dividend_yield": dividend_yield.copy(),
    }
    # Earnings yield = 1/PE (handle negative PE)
    pe_pos = np.where(pe_ratio > 0, pe_ratio, np.nan)
    factors["inverse_pe"] = 1.0 / (pe_pos + 1e-8)
    return factors


def compute_size_numpy(
    market_cap: np.ndarray,
) -> dict[str, np.ndarray]:
    """Size factors from market cap.

    Returns market_cap, ln_market_cap, market_cap_rank.
    """
    factors = {"market_cap": market_cap.copy()}
    mc_pos = np.clip(market_cap, 1e-6, None)
    factors["ln_market_cap"] = np.log(mc_pos)

    # Cross-sectional percentile rank per date
    n_dates = market_cap.shape[0]
    ranks = np.empty_like(market_cap)
    for i in range(n_dates):
        row = market_cap[i]
        valid = ~np.isnan(row)
        if valid.sum() >= 2:
            ranks[i, valid] = rankdata(row[valid]) / valid.sum()
            ranks[i, ~valid] = np.nan
        else:
            ranks[i, :] = np.nan
    factors["market_cap_rank"] = ranks
    return factors


def compute_quality_numpy(
    roe: np.ndarray,
    roa: np.ndarray,
    gross_margin: np.ndarray,
    net_margin: np.ndarray,
    asset_turnover: np.ndarray,
) -> dict[str, np.ndarray]:
    """Quality factors — pass-through."""
    return {
        "roe": roe.copy(),
        "roa": roa.copy(),
        "gross_margin": gross_margin.copy(),
        "net_margin": net_margin.copy(),
        "asset_turnover": asset_turnover.copy(),
    }


def compute_growth_numpy(
    revenue_growth: np.ndarray,
    net_profit_growth: np.ndarray,
    roe: np.ndarray,
) -> dict[str, np.ndarray]:
    """Growth factors.

    Returns revenue_growth, net_profit_growth, roe_change.
    """
    factors = {
        "revenue_growth": revenue_growth.copy(),
        "net_profit_growth": net_profit_growth.copy(),
    }
    # ROE change
    if roe is not None:
        roe_change = np.empty_like(roe)
        roe_change[1:] = roe[1:] - roe[:-1]
        roe_change[0] = np.nan
        factors["roe_change"] = roe_change
    return factors


def compute_leverage_numpy(
    debt_to_asset_ratio: np.ndarray,
    current_ratio: np.ndarray,
    quick_ratio: np.ndarray,
) -> dict[str, np.ndarray]:
    """Leverage factors — pass-through."""
    return {
        "debt_to_asset": debt_to_asset_ratio.copy(),
        "current_ratio": current_ratio.copy(),
        "quick_ratio": quick_ratio.copy(),
    }


def compute_all_fundamental_numpy(
    pe_ratio: np.ndarray,
    pb_ratio: np.ndarray,
    ps_ratio: np.ndarray,
    dividend_yield: np.ndarray,
    market_cap: np.ndarray,
    roe: np.ndarray,
    roa: np.ndarray,
    gross_margin: np.ndarray,
    net_margin: np.ndarray,
    asset_turnover: np.ndarray,
    revenue_growth: np.ndarray,
    net_profit_growth: np.ndarray,
    debt_to_asset_ratio: np.ndarray,
    current_ratio: np.ndarray,
    quick_ratio: np.ndarray,
) -> dict[str, np.ndarray]:
    """Compute all fundamental factors."""
    factors = {}
    factors.update(compute_valuation_numpy(pe_ratio, pb_ratio, ps_ratio, dividend_yield))
    factors.update(compute_size_numpy(market_cap))
    factors.update(compute_quality_numpy(roe, roa, gross_margin, net_margin, asset_turnover))
    factors.update(compute_growth_numpy(revenue_growth, net_profit_growth, roe))
    factors.update(compute_leverage_numpy(debt_to_asset_ratio, current_ratio, quick_ratio))
    return factors
