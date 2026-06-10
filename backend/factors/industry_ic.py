"""Industry-neutral IC analysis.

When a factor's IC is driven by industry allocation rather than
stock-picking skill within industries, the factor may not generalize.
Industry-neutral IC removes the industry effect:

1. Per-date industry de-meaning: factor_i = factor_i - mean(factor | industry_i)
2. Per-date return de-meaning: return_i = return_i - mean(return | industry_i)
3. Compute Rank IC on residualized factor and return

Also provides per-industry IC breakdown to identify which industries
contribute most to the factor's overall IC.

WorldQuant Alpha platform uses industry-neutral IC as a primary quality filter.
"""

from __future__ import annotations

import logging
from collections import defaultdict

import numpy as np
import pandas as pd
from scipy.stats import rankdata

logger = logging.getLogger(__name__)


def get_industry_map(symbols: list[str]) -> dict[str, str]:
    """Build instrument → industry mapping from fundamental data.

    Returns:
        Dict mapping symbol → industry string.
    """
    from backend.core.db import query

    if not symbols:
        return {}

    sym_placeholder = ",".join(["%s"] * len(symbols))
    rows = query(
        f"SELECT code, industry FROM fundamental_stock_info WHERE code IN ({sym_placeholder})",
        tuple(symbols),
    )
    if not rows:
        return {}

    return {
        r["code"]: (r["industry"] or "Unknown")
        for r in rows
        if r.get("industry")
    }


def _demean_by_group(
    values: np.ndarray,
    groups: np.ndarray,
) -> np.ndarray:
    """Subtract group mean from each value (per-row operation).

    Args:
        values: 1D array of values.
        groups: 1D array of group labels (same length as values).

    Returns:
        Demeaned values array.
    """
    result = np.empty_like(values)
    group_indices: dict[str, list[int]] = defaultdict(list)
    for i, g in enumerate(groups):
        group_indices[g].append(i)

    for indices in group_indices.values():
        vals = values[indices]
        mean = np.nanmean(vals)
        result[indices] = vals - mean

    return result


def compute_industry_neutral_ic(
    factor_pivot: pd.DataFrame,
    fwd_pivot: pd.DataFrame,
    industry_map: dict[str, str],
) -> dict:
    """Compute industry-neutral IC.

    For each date:
    1. Extract factor values and forward returns
    2. Look up industry for each instrument
    3. Demean both factor and return within each industry
    4. Compute Spearman rank correlation on residuals

    Args:
        factor_pivot: (date × instrument) factor values.
        fwd_pivot: (date × instrument) forward returns.
        industry_map: symbol → industry mapping.

    Returns:
        Dict with:
        - neutral_ic: mean industry-neutral IC across dates
        - neutral_ic_series: list of {date, ic} for charting
        - raw_ic: mean raw (non-neutralized) IC for comparison
        - industry_attribution: per-industry IC contribution
    """
    common_dates = factor_pivot.index.intersection(fwd_pivot.index)
    if len(common_dates) < 5:
        return {
            "neutral_ic": 0,
            "neutral_ic_series": [],
            "raw_ic": 0,
            "industry_attribution": [],
            "warning": "Too few common dates",
        }

    all_instruments = sorted(set(factor_pivot.columns) & set(fwd_pivot.columns))
    if not all_instruments:
        return {
            "neutral_ic": 0,
            "neutral_ic_series": [],
            "raw_ic": 0,
            "industry_attribution": [],
        }

    # Look up industries for all instruments
    industries = np.array(
        [industry_map.get(sym, "Unknown") for sym in all_instruments]
    )

    neutral_ic_series = []
    raw_ic_series = []
    industry_ic_tracker: dict[str, list[float]] = defaultdict(list)

    for date in common_dates:
        try:
            fac = factor_pivot.loc[date].reindex(all_instruments).values
            ret = fwd_pivot.loc[date].reindex(all_instruments).values
        except KeyError:
            continue

        valid = ~np.isnan(fac) & ~np.isnan(ret)
        if valid.sum() < 10:
            continue

        fac_valid = fac[valid]
        ret_valid = ret[valid]
        industries_valid = industries[valid]

        if len(np.unique(industries_valid)) < 2:
            # Only one industry — industry neutralization meaningless
            # Fall back to raw IC
            f_rank = rankdata(fac_valid)
            r_rank = rankdata(ret_valid)
            fc = f_rank - f_rank.mean()
            rc = r_rank - r_rank.mean()
            denom = np.sqrt(np.sum(fc**2) * np.sum(rc**2))
            if denom > 1e-10:
                ic = np.sum(fc * rc) / denom
                if not np.isnan(ic):
                    raw_ic_series.append(float(ic))
                    neutral_ic_series.append({"date": str(date), "ic": round(float(ic), 4)})
            continue

        # ── Raw IC ──
        f_rank = rankdata(fac_valid)
        r_rank = rankdata(ret_valid)
        fc = f_rank - f_rank.mean()
        rc = r_rank - r_rank.mean()
        denom = np.sqrt(np.sum(fc**2) * np.sum(rc**2))
        raw_ic = np.sum(fc * rc) / denom if denom > 1e-10 else 0.0

        # ── Industry-neutralized IC ──
        fac_demeaned = _demean_by_group(fac_valid, industries_valid)
        ret_demeaned = _demean_by_group(ret_valid, industries_valid)

        # Remove any NaN from demeaning
        valid2 = ~np.isnan(fac_demeaned) & ~np.isnan(ret_demeaned)
        if valid2.sum() < 10:
            continue

        fac_d = fac_demeaned[valid2]
        ret_d = ret_demeaned[valid2]
        ind_d = industries_valid[valid2]

        f_rank_d = rankdata(fac_d)
        r_rank_d = rankdata(ret_d)
        fc_d = f_rank_d - f_rank_d.mean()
        rc_d = r_rank_d - r_rank_d.mean()
        denom_d = np.sqrt(np.sum(fc_d**2) * np.sum(rc_d**2))
        neutral_ic = np.sum(fc_d * rc_d) / denom_d if denom_d > 1e-10 else 0.0

        if not np.isnan(raw_ic):
            raw_ic_series.append(float(raw_ic))
        if not np.isnan(neutral_ic):
            neutral_ic_series.append({"date": str(date), "ic": round(float(neutral_ic), 4)})

        # Track per-industry contribution
        unique_inds = np.unique(ind_d)
        for ind in unique_inds:
            mask = ind_d == ind
            if mask.sum() < 3:
                continue
            f_i = rankdata(fac_d[mask])
            r_i = rankdata(ret_d[mask])
            fc_i = f_i - f_i.mean()
            rc_i = r_i - r_i.mean()
            denom_i = np.sqrt(np.sum(fc_i**2) * np.sum(rc_i**2))
            if denom_i > 1e-10:
                ic_i = np.sum(fc_i * rc_i) / denom_i
                if not np.isnan(ic_i):
                    industry_ic_tracker[str(ind)].append(float(ic_i))

    # ── Aggregates ──
    neutral_ic_values = [w["ic"] for w in neutral_ic_series]
    raw_ic_values = raw_ic_series

    industry_attribution = []
    for ind, ics in sorted(industry_ic_tracker.items(), key=lambda x: -abs(np.mean(x[1]))):
        arr = np.array(ics)
        industry_attribution.append({
            "industry": ind,
            "ic_mean": round(float(np.mean(arr)), 4),
            "ic_std": round(float(np.std(arr)), 4),
            "ic_ir": round(float(np.mean(arr) / (np.std(arr) + 1e-8)), 3),
            "positive_ratio": round(float(np.mean(arr > 0)), 3),
            "n_dates": len(arr),
        })

    return {
        "neutral_ic": round(float(np.mean(neutral_ic_values)), 4) if neutral_ic_values else 0,
        "neutral_ic_std": round(float(np.std(neutral_ic_values)), 4) if neutral_ic_values else 0,
        "neutral_ic_ir": round(
            float(np.mean(neutral_ic_values) / (np.std(neutral_ic_values) + 1e-8)), 3
        ) if neutral_ic_values else 0,
        "neutral_ic_series": neutral_ic_series,
        "raw_ic": round(float(np.mean(raw_ic_values)), 4) if raw_ic_values else 0,
        "raw_ic_std": round(float(np.std(raw_ic_values)), 4) if raw_ic_values else 0,
        "industry_attribution": industry_attribution[:20],  # Top 20 industries
        "n_industries": len(industry_ic_tracker),
        "n_dates": len(neutral_ic_series),
        "ic_decay_pct": round(
            1 - abs(np.mean(neutral_ic_values)) / (abs(np.mean(raw_ic_values)) + 1e-8),
            4,
        ) if neutral_ic_values and raw_ic_values else 0,
    }


def compute_industry_ic_breakdown(
    factor_pivot: pd.DataFrame,
    fwd_pivot: pd.DataFrame,
    industry_map: dict[str, str],
) -> dict:
    """Compute IC breakdown by industry.

    For each industry, compute the IC of the factor restricted to
    stocks within that industry only.

    Returns:
        Dict with per-industry IC metrics.
    """
    # Group instruments by industry
    industry_instruments: dict[str, list[str]] = defaultdict(list)
    for sym, ind in industry_map.items():
        if sym in factor_pivot.columns:
            industry_instruments[ind].append(sym)

    if not industry_instruments:
        return {"industries": []}

    results = []
    for industry, instruments in industry_instruments.items():
        if len(instruments) < 5:
            continue

        # Restrict to instruments in this industry
        fac_sub = factor_pivot[[s for s in instruments if s in factor_pivot.columns]]
        fwd_sub = fwd_pivot[[s for s in instruments if s in fwd_pivot.columns]]

        common_dates = fac_sub.index.intersection(fwd_sub.index)
        if len(common_dates) < 5:
            continue

        ic_values = []
        for date in common_dates:
            try:
                fac = fac_sub.loc[date].dropna().values
                ret = fwd_sub.loc[date].dropna().values
            except KeyError:
                continue
            if len(fac) < 3 or len(ret) < 3:
                continue
            common_len = min(len(fac), len(ret))
            if common_len < 3:
                continue
            f_rank = rankdata(fac[:common_len])
            r_rank = rankdata(ret[:common_len])
            fc = f_rank - f_rank.mean()
            rc = r_rank - r_rank.mean()
            denom = np.sqrt(np.sum(fc**2) * np.sum(rc**2))
            if denom > 1e-10:
                ic = np.sum(fc * rc) / denom
                if not np.isnan(ic):
                    ic_values.append(float(ic))

        if ic_values:
            arr = np.array(ic_values)
            results.append({
                "industry": industry,
                "n_stocks": len(instruments),
                "n_dates": len(ic_values),
                "ic_mean": round(float(np.mean(arr)), 4),
                "ic_std": round(float(np.std(arr)), 4),
                "ic_ir": round(float(np.mean(arr) / (np.std(arr) + 1e-8)), 3),
                "positive_ratio": round(float(np.mean(arr > 0)), 3),
            })

    results.sort(key=lambda x: abs(x["ic_mean"]), reverse=True)

    return {
        "industries": results,
        "total_industries": len(results),
    }
