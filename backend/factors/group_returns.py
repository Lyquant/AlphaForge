"""Factor group returns — quintile/decile analysis, NAV curves, signal stability.

Single source of truth for daily factor grouping logic, used by:
- analyze_factor (routes_analysis.py)
- compute_factor_analysis (routes_analysis.py)
- factor_backtest (routes_analysis.py)
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def compute_group_returns(
    pivot: pd.DataFrame,
    fwd: pd.Series,
    factor_name: str,
    start_date: str = "",
    end_date: str = "",
) -> dict:
    """Compute factor group returns (daily grouping, NAV, LS cumulative, stats).

    Adaptive grouping: decile (10) for ≥100 stocks, quintile (5) for ≥20,
    tercile (3) for ≥6, binary (2) for ≥4.

    Args:
        pivot: MultiIndex DataFrame (date, instrument) x factor_columns
        fwd: MultiIndex Series (date, instrument) → forward return
        factor_name: Factor column name
        start_date: Optional date range filter start
        end_date: Optional date range filter end

    Returns:
        Dict with nav, ls_cumulative, group_summary, stats, signal_stability, n_groups.
    """
    n_groups = 5
    fac_col = pivot[[factor_name]].squeeze() if len(pivot) > 0 else pd.Series(dtype=float)

    # Normalize pivot index dates to Timestamp
    if len(pivot) > 0:
        first_date = pivot.index.get_level_values(0)[0]
        if not isinstance(first_date, pd.Timestamp):
            pivot = pivot.copy()
            pivot.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(pivot.index.get_level_values(0)), pivot.index.get_level_values(1)],
                names=pivot.index.names,
            )
            fac_col = pivot[[factor_name]].squeeze()

    if len(fwd) > 0:
        first_fwd_date = fwd.index.get_level_values(0)[0]
        if not isinstance(first_fwd_date, pd.Timestamp):
            fwd = fwd.copy()
            fwd.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(fwd.index.get_level_values(0)), fwd.index.get_level_values(1)],
                names=fwd.index.names,
            )

    # Apply date range filter
    all_dates = pivot.index.get_level_values(0).unique().tolist()
    if start_date:
        try:
            sd = pd.Timestamp(start_date)
            all_dates = [d for d in all_dates if d >= sd]
        except Exception:
            pass
    if end_date:
        try:
            ed = pd.Timestamp(end_date)
            all_dates = [d for d in all_dates if d <= ed]
        except Exception:
            pass

    # Filter to dates present in both pivot and fwd
    fwd_dates = set(fwd.index.get_level_values(0))
    all_dates = [d for d in all_dates if d in fwd_dates]

    # Adaptive n_groups based on available stocks
    max_avail = max(
        len(fac_col.loc[date].dropna().index.intersection(fwd.loc[date].dropna().index))
        for date in all_dates[:50]
    ) if all_dates else 0

    if max_avail >= 100:
        n_groups = 10  # decile
    elif max_avail >= 20:
        n_groups = 5   # quintile
    elif max_avail >= 6:
        n_groups = 3   # tercile
    elif max_avail >= 4:
        n_groups = 2   # binary split

    min_stocks = n_groups + 2

    # ── First pass ──
    group_daily, ls_returns = _grouping_pass(
        fac_col, fwd, all_dates, n_groups, min_stocks,
    )

    # Fallback: reduce groups if not enough dates
    if len(group_daily) < 5 and n_groups > 2:
        n_groups = max(2, n_groups - 2)
        min_stocks = n_groups + 2
        group_daily, ls_returns = _grouping_pass(
            fac_col, fwd, all_dates, n_groups, min_stocks,
        )

    # ── Build NAV curves ──
    nav, ls_cumulative = _build_nav(group_daily, n_groups)

    # ── Group summary stats ──
    group_summary = _group_summary(group_daily, ls_returns, n_groups)

    # ── Stats ──
    ls_vals = [v for v in ls_returns if not np.isnan(v)]
    stats = {
        "total_dates": len(group_daily),
        "n_groups": n_groups,
        "mean_ls_return": round(float(np.mean(ls_vals)), 6) if ls_vals else 0,
        "ls_annualized": round(float(np.mean(ls_vals) * 252), 4) if ls_vals else 0,
        "ls_sharpe": 0,
        "max_drawdown": 0,
    }
    if ls_vals:
        ls_std = float(np.std(ls_vals))
        stats["ls_sharpe"] = round(float(np.mean(ls_vals)) / (ls_std + 1e-8), 2)
        cum = np.cumprod(1 + np.array(ls_vals)) - 1
        if len(cum) > 0:
            stats["max_drawdown"] = round(float((cum - np.maximum.accumulate(cum)).min()), 4)

    # ── Signal stability ──
    signal_stability = _signal_stability(pivot, factor_name, group_daily)

    return {
        "factor_name": factor_name,
        "n_groups": n_groups,
        "nav": nav,
        "ls_cumulative": ls_cumulative,
        "group_summary": group_summary,
        "stats": stats,
        "signal_stability": signal_stability,
    }


def _grouping_pass(
    fac_col: pd.Series,
    fwd: pd.Series,
    all_dates: list,
    n_groups: int,
    min_stocks: int,
) -> tuple[list[dict], list[float]]:
    """Single pass of daily factor grouping."""
    group_daily = []
    ls_returns = []

    for date in all_dates:
        fac = fac_col.loc[date].dropna()
        if date not in fwd.index.get_level_values(0):
            continue
        ret = fwd.loc[date].dropna()
        common = fac.index.intersection(ret.index)
        if len(common) < min_stocks:
            continue
        if fac.loc[common].std() < 1e-10:
            continue
        try:
            q = pd.qcut(
                fac.loc[common].rank(method="first"),
                n_groups, labels=False, duplicates="drop",
            )
            if q.nunique() < 2:
                continue
            grp_ret = ret.loc[common].groupby(q).mean()
            day_groups = {
                f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                for i in range(len(grp_ret))
            }
            day_groups["_date"] = str(date)
            if len(grp_ret) >= 2:
                day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
            group_daily.append(day_groups)
            if len(grp_ret) >= 2:
                ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
        except (ValueError, KeyError):
            pass

    return group_daily, ls_returns


def _build_nav(
    group_daily: list[dict],
    n_groups: int,
) -> tuple[list[dict], list[dict]]:
    """Build NAV curves from daily group returns."""
    nav = []
    ls_cumulative = []
    if not group_daily:
        return nav, ls_cumulative

    nav_accum = {f"Q{i+1}": 1.0 for i in range(n_groups)}
    nav_accum["LS"] = 1.0

    for g in group_daily:
        row = {"date": g["_date"]}
        for qi in range(n_groups):
            qn = f"Q{qi+1}"
            ret_val = g.get(qn, 0)
            nav_accum[qn] *= (1 + ret_val)
            row[qn] = round(nav_accum[qn], 4)
        ls_val = g.get("_ls", 0)
        if not np.isnan(ls_val):
            nav_accum["LS"] *= (1 + ls_val)
        row["LS"] = round(nav_accum["LS"], 4)
        nav.append(row)
        if not np.isnan(ls_val):
            ls_cumulative.append({
                "date": g["_date"],
                "ls_return": round(ls_val, 6),
                "cumulative": round(nav_accum["LS"] - 1, 4),
            })

    return nav, ls_cumulative


def _group_summary(
    group_daily: list[dict],
    ls_returns: list[float],
    n_groups: int,
) -> list[dict]:
    """Compute per-group summary statistics."""
    if not group_daily:
        return []

    group_summary = []
    for q_idx in range(n_groups):
        q_name = f"Q{q_idx+1}"
        vals = [g.get(q_name, 0) for g in group_daily]
        mean_ret = float(np.mean(vals))
        group_summary.append({
            "group": q_name,
            "mean_return": round(mean_ret, 6),
            "annualized": round(mean_ret * 252, 4),
            "sharpe": round(mean_ret / (float(np.std(vals)) + 1e-8), 2),
        })

    ls_vals = [v for v in ls_returns if not np.isnan(v)]
    if ls_vals:
        ls_mean = float(np.mean(ls_vals))
        ls_std = float(np.std(ls_vals))
        group_summary.append({
            "group": "Long-Short",
            "mean_return": round(ls_mean, 6),
            "annualized": round(ls_mean * 252, 4),
            "sharpe": round(ls_mean / (ls_std + 1e-8), 2),
        })

    return group_summary


def _signal_stability(
    pivot: pd.DataFrame,
    factor_name: str,
    group_daily: list[dict],
) -> dict:
    """Compute signal stability (rank turnover, rank correlation)."""
    rank_corrs = []
    top10_turns = []

    if group_daily and len(pivot) > 2:
        try:
            rank_ts = pivot[[factor_name]].groupby(level=0).rank(method="first").squeeze()
            if isinstance(rank_ts, pd.Series) and rank_ts.nunique() > 1:
                dates_ranked = pivot.index.get_level_values(0).unique()
                date_set = set(pd.Timestamp(g["_date"]) for g in group_daily)
                prev_ranks = None
                for date in dates_ranked:
                    cur_ranks = rank_ts.loc[date].dropna()
                    if prev_ranks is not None and pd.Timestamp(date) in date_set:
                        common_idx = cur_ranks.index.intersection(prev_ranks.index)
                        if len(common_idx) >= 3:
                            rc = cur_ranks.loc[common_idx].rank().corr(
                                prev_ranks.loc[common_idx].rank(), method="spearman"
                            )
                            if not np.isnan(rc):
                                rank_corrs.append(float(rc))
                            prev_top = set(prev_ranks.loc[common_idx].nsmallest(10).index)
                            cur_top = set(cur_ranks.loc[common_idx].nsmallest(10).index)
                            if prev_top and cur_top:
                                turnover = len(cur_top - prev_top) / len(prev_top)
                                top10_turns.append(turnover)
                    prev_ranks = cur_ranks
        except Exception:
            pass

    return {
        "avg_rank_corr": round(float(np.mean(rank_corrs)), 4) if rank_corrs else 0,
        "avg_turnover": round(float(np.mean(top10_turns)), 4) if top10_turns else 0,
        "top10_turnover": round(float(np.mean(top10_turns)), 4) if top10_turns else 0,
    }
