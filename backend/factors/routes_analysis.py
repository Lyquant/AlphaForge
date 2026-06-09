"""Factor analysis routes — single factor analysis, decay, batch analysis, analysis jobs, backtest, correlation matrix, save-pool, factor detail."""

import json
import logging
import math
import threading
import uuid
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.factors.services import (
    _resolve_factor_formula, _infer_category, _describe_factor,
    _safe_float, _sanitize, _compute_factor_quality_score,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# Shared compute state — imported from routes_compute
_jobs: dict[str, dict] = {}

# ── Analysis cache helpers ──


def _load_analysis_cache(factor_name: str, stock_pool: str, periods: str = "1M,3M,6M,1Y"):
    """Load pre-computed analysis from separate cache tables. Returns None if IC cache not found."""
    from backend.core.db import query
    import json

    # IC metrics (required) — if not cached, full recompute will be triggered
    ic_rows = query(
        "SELECT * FROM factor_analysis_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not ic_rows:
        return None
    r = ic_rows[0]
    ic_stats = json.loads(r["ic_stats"]) if isinstance(r["ic_stats"], str) else r["ic_stats"] or {}
    ic_histogram = json.loads(r["ic_histogram"]) if isinstance(r["ic_histogram"], str) else r["ic_histogram"] or []
    decay = json.loads(r["decay"]) if isinstance(r["decay"], str) else r["decay"] or []
    period_stats = json.loads(r["period_stats"]) if isinstance(r["period_stats"], str) else r["period_stats"] or []

    # Load IC time series
    ts_rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    ic_series = [{"date": str(r["date"]), "ic": round(float(r["ic_value"]), 4)} for r in (ts_rows or [])] if ts_rows else []

    # Economic Value (optional — may be computed on-demand)
    econ_data = _load_cached_economic(factor_name, stock_pool)
    group_summary = econ_data.get("group_summary", []) if econ_data else []
    # Ensure sharpe field exists in group_summary (legacy cache may lack it)
    for g in group_summary:
        if "sharpe" not in g:
            g["sharpe"] = 0
    ls_cumulative = econ_data.get("ls_cumulative", []) if econ_data else []
    nav = econ_data.get("nav", []) if econ_data else []
    signal_stability = econ_data.get("signal_stability", {}) if econ_data else {}
    n_groups = int(econ_data["n_groups"]) if econ_data else int(r.get("date_count", 0) or 0) // 50 + 1
    econ_stats = econ_data.get("stats", {}) if econ_data else {}

    # Peer correlation (optional)
    peer_corr = _load_cached_peer_correlation(factor_name, stock_pool) or []

    # Get factor info
    fid_rows = query("SELECT factor_id, factor_type FROM factor_registry WHERE factor_name = %s", (factor_name,))
    fid = (fid_rows[0]["factor_id"] or f"FAC-{factor_name}") if fid_rows else f"FAC-{factor_name}"
    ftype = (fid_rows[0].get("factor_type", "time_series") or "time_series") if fid_rows else "time_series"

    ls_annualized = float(econ_stats.get("ls_annualized", 0))
    ls_sharpe = float(econ_stats.get("ls_sharpe", 0))
    mean_ls_return = float(econ_stats.get("mean_ls_return", 0))
    max_dd = float(econ_stats.get("max_drawdown", 0))
    if group_summary and len(group_summary) > 3:
        if not ls_annualized:
            ls_annualized = float(group_summary[3].get("annualized", 0))
        if not mean_ls_return:
            mean_ls_return = float(group_summary[3].get("mean_return", 0))

    return _sanitize({
        "id": fid,
        "analysis_id": None,
        "library_id": None,
        "library_name": None,
        "stock_pool": stock_pool or None,
        "factor_name": factor_name,
        "category": _infer_category(factor_name),
        "description": _describe_factor(factor_name),
        "formula": _resolve_factor_formula(factor_name),
        "factor_type": ftype,
        "symbol_count": int(r["symbol_count"]),
        "date_count": int(r["date_count"]),
        "ic_stats": ic_stats,
        "ic_series": ic_series,
        "ic_histogram": ic_histogram,
        "decay": decay,
        "period_stats": period_stats,
        "peer_correlation": peer_corr,
        "n_groups": int(econ_data["n_groups"]) if econ_data else 5,
        "nav": nav,
        "ls_cumulative": ls_cumulative,
        "group_summary": group_summary,
        "stats": {
            "total_dates": len(ic_series),
            "n_groups": int(econ_data["n_groups"]) if econ_data else 5,
            "mean_ls_return": mean_ls_return,
            "ls_annualized": ls_annualized,
            "ls_sharpe": ls_sharpe,
            "max_drawdown": max_dd,
            "hit_rate": float(econ_stats.get("hit_rate", 0)) if econ_data else 0,
        },
        "signal_stability": signal_stability,
        "computed_at": str(r["computed_at"]),
    })


def _write_ic_cache(factor_name: str, stock_pool: str, result: dict):
    """Write IC metrics to cache (fast path, called during compute_library)."""
    from backend.core.db import execute
    import json

    ic_stats = result.get("ic_stats", {})
    ic_histogram = result.get("ic_histogram", [])
    decay = result.get("decay", [])
    period_stats = result.get("period_stats", [])

    execute(
        """INSERT INTO factor_analysis_cache
           (factor_name, stock_pool, ic_stats, ic_histogram, decay, period_stats,
            symbol_count, date_count, computed_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
           ON CONFLICT (factor_name, stock_pool) DO UPDATE SET
               ic_stats=EXCLUDED.ic_stats, ic_histogram=EXCLUDED.ic_histogram,
               decay=EXCLUDED.decay, period_stats=EXCLUDED.period_stats,
               symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count,
               computed_at=NOW()""",
        (factor_name, stock_pool,
         json.dumps(ic_stats), json.dumps(ic_histogram), json.dumps(decay),
         json.dumps(period_stats),
         result.get("symbol_count", 0), result.get("date_count", 0)),
    )

    # Upsert IC time series (bulk)
    ic_series = result.get("ic_series", [])
    if ic_series:
        ts_values = [(factor_name, stock_pool, d["date"], float(d["ic"])) for d in ic_series]
        if ts_values:
            from psycopg2.extras import execute_values
            from backend.core.db import _connection
            with _connection() as conn:
                with conn.cursor() as cur:
                    execute_values(
                        cur,
                        """INSERT INTO factor_ic_timeseries (factor_name, stock_pool, date, ic_value)
                           VALUES %s ON CONFLICT (factor_name, stock_pool, date) DO UPDATE SET ic_value=EXCLUDED.ic_value""",
                        ts_values,
                        page_size=5000,
                    )
                conn.commit()


def _write_economic_cache(factor_name: str, stock_pool: str, result: dict):
    """Write Economic Value to cache (slow path, called on-demand by analyze_factor)."""
    from backend.core.db import execute
    import json

    stats = result.get("stats", {})
    signal_stability = result.get("signal_stability", {})
    n_groups = result.get("n_groups", 5)

    execute(
        """INSERT INTO factor_economic_cache
           (factor_name, stock_pool, group_summary, ls_cumulative, nav, signal_stability,
            n_groups, total_dates, ls_annualized, ls_sharpe, max_drawdown, hit_rate, computed_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
           ON CONFLICT (factor_name, stock_pool) DO UPDATE SET
               group_summary=EXCLUDED.group_summary, ls_cumulative=EXCLUDED.ls_cumulative,
               nav=EXCLUDED.nav, signal_stability=EXCLUDED.signal_stability,
               n_groups=EXCLUDED.n_groups, total_dates=EXCLUDED.total_dates,
               ls_annualized=EXCLUDED.ls_annualized, ls_sharpe=EXCLUDED.ls_sharpe,
               max_drawdown=EXCLUDED.max_drawdown, hit_rate=EXCLUDED.hit_rate,
               computed_at=NOW()""",
        (factor_name, stock_pool,
         json.dumps(result.get("group_summary", [])),
         json.dumps(result.get("ls_cumulative", [])),
         json.dumps(result.get("nav", [])),
         json.dumps(signal_stability),
         n_groups,
         stats.get("total_dates", 0),
         float(stats.get("ls_annualized", 0)),
         float(stats.get("ls_sharpe", 0)),
         float(stats.get("max_drawdown", 0)),
         float(stats.get("hit_rate", 0))),
    )


def _write_peer_correlation(factor_name: str, stock_pool: str, peer_corrs: list[dict]):
    """Write peer factor correlations to cache (on-demand)."""
    from psycopg2.extras import execute_values
    from backend.core.db import _connection

    if not peer_corrs:
        return

    rows = [(factor_name, stock_pool, p["factor"], float(p["correlation"])) for p in peer_corrs]
    with _connection() as conn:
        with conn.cursor() as cur:
            execute_values(
                cur,
                """INSERT INTO factor_peer_correlation (factor_name, stock_pool, peer_factor, correlation)
                   VALUES %s ON CONFLICT (factor_name, stock_pool, peer_factor) DO UPDATE SET
                   correlation=EXCLUDED.correlation, computed_at=NOW()""",
                rows,
                page_size=5000,
            )
        conn.commit()


def _load_cached_economic(factor_name: str, stock_pool: str) -> dict | None:
    """Load Economic Value from cache if available."""
    from backend.core.db import query
    import json

    rows = query(
        "SELECT * FROM factor_economic_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not rows:
        return None
    r = rows[0]
    return {
        "group_summary": json.loads(r["group_summary"]) if isinstance(r["group_summary"], str) else r["group_summary"],
        "ls_cumulative": json.loads(r["ls_cumulative"]) if isinstance(r["ls_cumulative"], str) else r["ls_cumulative"],
        "nav": json.loads(r["nav"]) if isinstance(r["nav"], str) else r["nav"],
        "signal_stability": json.loads(r["signal_stability"]) if isinstance(r["signal_stability"], str) else r["signal_stability"],
        "n_groups": int(r["n_groups"]),
        "stats": {
            "total_dates": int(r["total_dates"]),
            "n_groups": int(r["n_groups"]),
            "ls_annualized": float(r["ls_annualized"]),
            "ls_sharpe": float(r["ls_sharpe"]),
            "max_drawdown": float(r["max_drawdown"]),
            "mean_ls_return": 0,  # derived from ls_cumulative if needed
            "hit_rate": float(r["hit_rate"]),
        },
    }


def _load_cached_peer_correlation(factor_name: str, stock_pool: str) -> list[dict] | None:
    """Load peer correlations from cache if available."""
    from backend.core.db import query

    rows = query(
        "SELECT peer_factor, correlation FROM factor_peer_correlation WHERE factor_name = %s AND stock_pool = %s ORDER BY correlation DESC",
        (factor_name, stock_pool),
    )
    if not rows:
        return None
    return [{"factor": r["peer_factor"], "correlation": float(r["correlation"])} for r in rows]



def _compute_peer_correlation(factor_name: str, stock_pool: str, symbols: list[str] = None) -> list[dict]:
    """Compute correlation between this factor and other top factors by |IC|."""
    from backend.core.db import query
    from scipy.stats import spearmanr

    # Get top 20 factors by |IC|
    top_factors = query(
        "SELECT factor_name, ABS(ic_mean) as abs_ic FROM factor_metrics ORDER BY abs_ic DESC LIMIT 20"
    )
    if not top_factors:
        return []

    target_factors = [r["factor_name"] for r in top_factors if r["factor_name"] != factor_name]
    if not target_factors:
        return []

    # Load this factor's values — limit to last 2 years for chunk pruning
    date_cutoff = (datetime.now() - pd.DateOffset(years=2)).strftime('%Y-%m-%d')
    if symbols:
        target_rows = query(
            "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s) AND date >= %s",
            (factor_name, symbols, date_cutoff),
        )
    else:
        target_rows = query(
            "SELECT fv.instrument, fv.date, fv.factor_value FROM factor_values fv "
            "WHERE fv.factor_name = %s AND fv.date >= %s AND fv.instrument IN ("
            "  SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 100"
            ")",
            (factor_name, date_cutoff, factor_name),
        )
    if not target_rows:
        return []
    target_df = pd.DataFrame(target_rows)
    target_df["date"] = pd.to_datetime(target_df["date"])
    target_pivot = target_df.set_index(["date", "instrument"])[["factor_value"]].rename(columns={"factor_value": factor_name})

    result = []
    for other in target_factors[:10]:
        try:
            if symbols:
                other_rows = query(
                    "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s) AND date >= %s",
                    (other, symbols, date_cutoff),
                )
            else:
                other_rows = query(
                    "SELECT fv.instrument, fv.date, fv.factor_value FROM factor_values fv "
                    "WHERE fv.factor_name = %s AND fv.date >= %s AND fv.instrument IN ("
                    "  SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 100"
                    ")",
                    (other, date_cutoff, other),
                )
            if not other_rows:
                continue
            other_df = pd.DataFrame(other_rows)
            other_df["date"] = pd.to_datetime(other_df["date"])
            other_pivot = other_df.set_index(["date", "instrument"])[["factor_value"]].rename(columns={"factor_value": other})

            # Find common indices
            common = target_pivot.index.intersection(other_pivot.index)
            if len(common) < 10:
                continue

            t_vals = target_pivot.loc[common, factor_name].dropna().values
            o_vals = other_pivot.loc[common, other].dropna().values
            if len(t_vals) < 10 or len(o_vals) < 10:
                continue

            corr, _ = spearmanr(t_vals, o_vals)
            if not np.isnan(corr):
                result.append({"factor": other, "correlation": round(float(corr), 3)})
        except Exception:
            continue

    result.sort(key=lambda x: abs(x["correlation"]), reverse=True)
    return result[:10]


@router.get("/analysis")
def analyze_factor(factor_name: str, stock_pool: str = "", library_id: str = "", periods: str = "1M,3M,6M,1Y", recompute: bool = False, forward_period: int = 1):
    """Deep analysis for a single factor: IC stats, time series, decay, period breakdown."""
    from backend.factors.evaluator import FactorEvaluator
    from backend.core.db import query
    import json
    import pandas as pd

    # Resolve stock pool
    effective_pool = stock_pool or ""
    pool_symbols: list[str] = []
    if effective_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (effective_pool, effective_pool))
        if pool_rows:
            all_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
            # Limit to 50 symbols for fast interactive analysis
            pool_symbols = all_symbols[:50] if len(all_symbols) > 50 else all_symbols

    # Fast path: serve from pre-computed cache (IC + Economic + Robustness)
    if not recompute:
        cached = _load_analysis_cache(factor_name, effective_pool, periods)
        if cached:
            cached["stock_pool"] = effective_pool
            return cached
        # Cache miss but empty cache exists (symbol_count=0) — return empty result instead of recomputing
        empty_check = query(
            "SELECT symbol_count FROM factor_analysis_cache WHERE factor_name = %s AND stock_pool = %s",
            (factor_name, effective_pool),
        )
        if empty_check and int(empty_check[0]["symbol_count"]) == 0:
            return {
                "factor_name": factor_name, "symbol_count": 0, "date_count": 0,
                "ic_stats": {"ic_mean": 0, "ic_ir": 0, "ic_std": 0, "ic_positive_ratio": 0,
                             "ic_abs_mean": 0, "t_stat": 0, "monotonicity": 0, "quality_score": 0,
                             "ic_min": 0, "ic_max": 0},
                "ic_series": [], "ic_histogram": [], "decay": [], "period_stats": [],
                "peer_correlation": [], "n_groups": 5, "nav": [], "ls_cumulative": [],
                "group_summary": [], "stats": {}, "signal_stability": {},
            }

    # Load factor values — default to last 2 years for interactive analysis speed
    factor_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
    factor_params: list = [factor_name]
    # Add date range for hypertable chunk pruning (default: last 2 years)
    default_start = (datetime.now() - pd.DateOffset(years=2)).strftime('%Y-%m-%d')
    factor_sql += " AND date >= %s"
    factor_params.append(default_start)
    limit_instruments = not pool_symbols  # No pool → limit instruments to avoid loading millions of rows
    if pool_symbols:
        factor_sql += " AND instrument = ANY(%s)"
        factor_params.append(pool_symbols)
    if limit_instruments:
        # Use a subquery to get first 100 instruments with data
        factor_sql = (
            "SELECT fv.instrument, fv.date, fv.factor_value FROM factor_values fv "
            "WHERE fv.factor_name = %s AND fv.instrument IN ("
            "  SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 100"
            ")"
        )
        factor_params = [factor_name, factor_name]
    factor_rows = query(factor_sql, tuple(factor_params))
    if not factor_rows:
        # Factor exists in registry but has no computed data — return empty result
        # instead of 404 to avoid frontend loading spinner
        empty_result = {
            "factor_name": factor_name, "symbol_count": 0, "date_count": 0,
            "ic_stats": {"ic_mean": 0, "ic_ir": 0, "ic_std": 0, "ic_positive_ratio": 0,
                         "ic_abs_mean": 0, "t_stat": 0, "monotonicity": 0, "quality_score": 0,
                         "ic_min": 0, "ic_max": 0},
            "ic_series": [], "ic_histogram": [], "decay": [], "period_stats": [],
            "peer_correlation": [], "n_groups": 5, "nav": [], "ls_cumulative": [],
            "group_summary": [], "stats": {}, "signal_stability": {},
            "computed_at": None,
        }
        if library_id:
            empty_result["library_id"] = library_id
        return empty_result

    factor_df = pd.DataFrame(factor_rows)
    factor_df["factor_name"] = factor_name

    # Narrow pool_symbols to only instruments that have factor data — avoids loading
    # millions of bar rows for the full pool when factors cover far fewer stocks.
    actual_instruments = sorted(factor_df["instrument"].unique().tolist())

    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Build forward returns — only for instruments with factor data
    bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date"
    bar_rows = query(bar_sql, (actual_instruments,))
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data available")
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    evaluator = FactorEvaluator()
    ic_ts_dict = evaluator.compute_ic(pivot, fwd.to_frame())
    if factor_name not in ic_ts_dict:
        raise HTTPException(status_code=404, detail=f"No IC data for '{factor_name}'")

    ic_ts = ic_ts_dict[factor_name]

    # Ensure DatetimeIndex for period breakdown comparisons
    if not isinstance(ic_ts.index, pd.DatetimeIndex):
        ic_ts.index = pd.to_datetime(ic_ts.index)
        ic_ts = ic_ts.sort_index()

    # ── Overall IC statistics ──
    ic_mean = float(ic_ts.mean())
    ic_std = float(ic_ts.std())
    ic_ir = ic_mean / (ic_std + 1e-8)
    ic_positive_ratio = float((ic_ts > 0).mean())
    ic_abs_mean = float(ic_ts.abs().mean())
    t_stat = ic_mean / (ic_std / np.sqrt(len(ic_ts)) + 1e-8) if len(ic_ts) > 0 else 0.0

    # ── Monotonicity (use evaluator.evaluate) ──
    monotonicity = 0.0
    try:
        eval_results = evaluator.evaluate(pivot[[factor_name]].dropna(), fwd.to_frame(), forward_period=forward_period)
        if eval_results:
            monotonicity = float(eval_results[0].monotonicity or 0)
    except Exception:
        pass

    # ── Composite quality score ──
    quality_score = _compute_factor_quality_score(
        ic_abs=abs(ic_mean), ir=ic_ir, mono=monotonicity,
        t_stat=abs(t_stat), ic_pos=ic_positive_ratio,
    )

    # ── IC distribution histogram ──
    ic_values = ic_ts.dropna().values
    ic_min = float(ic_values.min()) if len(ic_values) > 0 else 0.0
    ic_max = float(ic_values.max()) if len(ic_values) > 0 else 0.0
    hist_bins = np.linspace(-0.1, 0.1, 12)
    hist_counts, hist_edges = np.histogram(ic_values, bins=hist_bins)
    ic_histogram = [
        {"bin": f"{round(float(hist_edges[i]), 3)}", "count": int(hist_counts[i])}
        for i in range(len(hist_counts)) if hist_counts[i] > 0
    ]

    # ── IC time series ──
    ic_series = [{"date": str(d), "ic": round(float(v), 4)} for d, v in ic_ts.dropna().items()]

    # ── IC Decay ──
    decay = []
    for lag in [1, 2, 3, 5, 10, 20]:
        ret_lagged = fwd.groupby(level=0).shift(-lag) if lag > 1 else fwd
        ret_lagged = ret_lagged.dropna()
        if ret_lagged.empty or pivot.empty:
            continue
        try:
            common_dates = pivot.index.get_level_values(0).intersection(ret_lagged.index.get_level_values(0))
            if len(common_dates) < 5:
                continue
            fac_slice = pivot.loc[(slice(None),), [factor_name]].dropna()
            fac_aligned = fac_slice[fac_slice.index.get_level_values(0).isin(common_dates)]
            ret_aligned = ret_lagged[ret_lagged.index.get_level_values(0).isin(common_dates)]
            common_idx = fac_aligned.index.intersection(ret_aligned.index)
            if len(common_idx) < 10:
                continue
            fac_v = fac_aligned.loc[common_idx, factor_name]
            ret_v = ret_aligned.loc[common_idx]
            ic_lag = fac_v.rank().corr(ret_v.rank(), method="spearman")
            if not np.isnan(ic_lag):
                decay.append({"lag": lag, "ic": round(float(ic_lag), 4)})
        except Exception:
            continue

    if not decay:
        decay.append({"lag": 1, "ic": ic_mean})

    # ── Period breakdown ──
    period_list = [p.strip() for p in periods.split(",")]
    period_stats = []
    for period in period_list:
        months = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12}.get(period, None)
        if months is None:
            continue
        cutoff = pd.Timestamp.now() - pd.DateOffset(months=months)
        ic_subset = ic_ts[ic_ts.index >= cutoff]
        if len(ic_subset) < 5:
            continue
        p_mean = float(ic_subset.mean())
        p_std = float(ic_subset.std())
        p_ir = p_mean / (p_std + 1e-8)
        period_stats.append({
            "period": period,
            "ic": round(p_mean, 4),
            "ir": round(p_ir, 2),
            "rankIC": round(p_mean, 4),  # Approximate
        })

    # ── Sector/Industry breakdown — skipped (no industry data) ──

    # ── Group returns (quintile analysis) ──
    n_groups = 10
    fac_col = pivot[[factor_name]].squeeze()
    group_daily = []
    ls_returns = []
    total_qs_dates = 0
    mono_count = 0

    # Normalize pivot index dates to Timestamp so they match fwd's index type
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

    # Adaptive: find max stocks available across dates, set threshold accordingly
    # Only consider dates present in both fac_col and fwd indices
    fwd_dates = set(fwd.index.get_level_values(0))
    common_dates = [d for d in pivot.index.get_level_values(0).unique()[:50] if d in fwd_dates]
    max_avail = max(
        len(fac_col.loc[date].dropna().index.intersection(fwd.loc[date].dropna().index))
        for date in common_dates
    ) if common_dates else 0

    # Dynamic grouping: more stocks → finer granularity
    if max_avail >= 100:
        pass  # keep n_groups=10 (decile)
    elif max_avail >= 20:
        n_groups = 5  # quintile
    elif max_avail >= 6:
        n_groups = 3  # tercile
    elif max_avail >= 4:
        n_groups = 2  # binary split

    min_stocks = n_groups + 2  # at least n_groups+2 for basic qcut feasibility
    dates_list = pivot.index.get_level_values(0).unique().tolist()

    for date in dates_list:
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
                n_groups, labels=False, duplicates="drop"
            )
            if q.nunique() < 2:
                continue
            grp_ret = ret.loc[common].groupby(q).mean()
            day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                          for i in range(len(grp_ret))}
            day_groups["_date"] = str(date)
            if len(grp_ret) >= 2:
                day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
            group_daily.append(day_groups)
            diffs = grp_ret.diff().dropna()
            if len(diffs) > 0 and (diffs > 0).all():
                mono_count += 1
            if len(grp_ret) >= 2:
                ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
            total_qs_dates += 1
        except (ValueError, KeyError):
            pass

    # Fallback: reduce groups if still not enough dates
    if len(group_daily) < 5 and n_groups > 2:
        prev_n = n_groups
        n_groups = max(2, n_groups - 2)
        min_stocks = n_groups + 2

        group_daily = []
        ls_returns = []
        total_qs_dates = 0
        mono_count = 0

        for date in dates_list:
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
                    n_groups, labels=False, duplicates="drop"
                )
                if q.nunique() < 2:
                    continue
                grp_ret = ret.loc[common].groupby(q).mean()
                day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                              for i in range(len(grp_ret))}
                day_groups["_date"] = str(date)
                if len(grp_ret) >= 2:
                    day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
                group_daily.append(day_groups)
                diffs = grp_ret.diff().dropna()
                if len(diffs) > 0 and (diffs > 0).all():
                    mono_count += 1
                if len(grp_ret) >= 2:
                    ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
                total_qs_dates += 1
            except (ValueError, KeyError):
                pass

    # ── Quintile NAV curves ──
    quintile_nav = []
    ls_cumulative = []
    if group_daily:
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
            quintile_nav.append(row)
            if not np.isnan(ls_val):
                ls_cumulative.append({
                    "date": g["_date"],
                    "ls_return": ls_val,
                    "cumulative": round(nav_accum["LS"] - 1, 4),
                })

    group_quintile = []
    if group_daily:
        for q_idx in range(n_groups):
            q_name = f"Q{q_idx+1}"
            vals = [g.get(q_name, 0) for g in group_daily]
            if vals and any(v != 0 for v in vals):
                mean_ret = float(np.mean(vals))
                std_ret = float(np.std(vals))
                group_quintile.append({
                    "group": q_name,
                    "mean_return": round(mean_ret, 6),
                    "annualized": round(mean_ret * 252, 4),
                    "sharpe": round(mean_ret / (std_ret + 1e-8), 2),
                })
        if ls_returns:
            ls_vals = [v for v in ls_returns if not np.isnan(v)]
            if ls_vals:
                ls_mean = float(np.mean(ls_vals))
                ls_std = float(np.std(ls_vals))
                group_quintile.append({
                    "group": "Long-Short",
                    "mean_return": round(ls_mean, 6),
                    "annualized": round(ls_mean * 252, 4),
                    "sharpe": round(ls_mean / (ls_std + 1e-8), 2),
                })

    # ── Factor correlation (with peer factors) — limit to actual_instruments ──
    peer_corr = []
    try:
        if actual_instruments:
            all_factor_rows = query(
                "SELECT factor_name FROM factor_registry WHERE factor_name != %s LIMIT 20",
                (factor_name,),
            )
            peer_names = [r["factor_name"] for r in (all_factor_rows or [])] if all_factor_rows else []
            if peer_names:
                all_names = peer_names + [factor_name]
                corr_ph = ",".join(["%s"] * len(all_names))
                inst_ph = ",".join(["%s"] * len(actual_instruments))
                peer_rows = query(
                    f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
                    f"WHERE factor_name IN ({corr_ph}) AND instrument IN ({inst_ph}) ORDER BY date, instrument",
                    tuple(all_names) + tuple(actual_instruments),
                )
            if peer_rows:
                peer_df = pd.DataFrame(peer_rows)
                peer_pivot = peer_df.pivot_table(
                    index=["date", "instrument"], columns="factor_name", values="factor_value"
                )
                peer_corr_matrix = peer_pivot.corr(method="spearman")
                if factor_name in peer_corr_matrix.columns:
                    for fname in peer_corr_matrix.columns:
                        if fname == factor_name:
                            continue
                        cval = peer_corr_matrix[fname].get(factor_name)
                        if cval is not None and not np.isnan(cval):
                            peer_corr.append({
                                "factor": fname,
                                "correlation": round(float(cval), 4),
                            })
                    peer_corr.sort(key=lambda x: abs(x["correlation"]), reverse=True)
                    peer_corr = peer_corr[:10]
    except Exception:
        logger.exception("peer correlation failed")

    # ── Signal stability (rank turnover) ──
    signal_stability = {"avg_rank_corr": 0, "avg_turnover": 0, "top10_turnover": 0}
    turnover_series = []
    try:
        if len(pivot) > 2:
            rank_ts = pivot[[factor_name]].groupby(level=0).rank(method="first").squeeze()
            if isinstance(rank_ts, pd.Series) and rank_ts.nunique() > 1:
                dates_ranked = pivot.index.get_level_values(0).unique()
                prev_ranks = None
                rank_corrs = []
                top10_turns = []
                prev_date = None
                for date in dates_ranked:
                    cur_ranks = rank_ts.loc[date].dropna()
                    if prev_ranks is not None:
                        common_idx = cur_ranks.index.intersection(prev_ranks.index)
                        if len(common_idx) >= 3:
                            rc = cur_ranks.loc[common_idx].rank().corr(prev_ranks.loc[common_idx].rank(), method="spearman")
                            if not np.isnan(rc):
                                rank_corrs.append(float(rc))
                            prev_top = set(prev_ranks.loc[common_idx].nsmallest(10).index)
                            cur_top = set(cur_ranks.loc[common_idx].nsmallest(10).index)
                            if prev_top and cur_top:
                                turnover = len(cur_top - prev_top) / len(prev_top)
                                top10_turns.append(turnover)
                                turnover_series.append({"date": str(prev_date), "turnover": round(turnover, 4)})
                    prev_ranks = cur_ranks
                    prev_date = date
                if rank_corrs:
                    signal_stability["avg_rank_corr"] = round(float(np.mean(rank_corrs)), 4)
                if top10_turns:
                    signal_stability["avg_turnover"] = round(float(np.mean(top10_turns)), 4)
                    signal_stability["top10_turnover"] = round(float(np.mean(top10_turns)), 4)
    except Exception:
        logger.exception("signal stability failed")

    # Get factor_id and factor_type
    fid_rows = query("SELECT factor_id, factor_type FROM factor_registry WHERE factor_name = %s", (factor_name,))
    fid = (fid_rows[0]["factor_id"] or f"FAC-{factor_name}") if fid_rows else f"FAC-{factor_name}"
    ftype = (fid_rows[0].get("factor_type", "time_series") or "time_series") if fid_rows else "time_series"

    result = {
        "id": fid,
        "analysis_id": None,
        "library_id": None,
        "library_name": None,
        "stock_pool": effective_pool,
        "factor_name": factor_name,
        "category": _infer_category(factor_name),
        "description": _describe_factor(factor_name),
        "formula": _resolve_factor_formula(factor_name),
        "factor_type": ftype,
        "symbol_count": int(factor_df["instrument"].nunique()),
        "date_count": int(factor_df["date"].nunique()),
        "ic_stats": {
            "ic_mean": round(ic_mean, 4),
            "ic_ir": round(ic_ir, 2),
            "ic_std": round(ic_std, 4),
            "ic_positive_ratio": round(ic_positive_ratio, 4),
            "ic_abs_mean": round(ic_abs_mean, 4),
            "t_stat": round(t_stat, 2),
            "monotonicity": round(monotonicity, 4),
            "quality_score": quality_score,
            "ic_min": round(ic_min, 4),
            "ic_max": round(ic_max, 4),
        },
        "ic_series": ic_series,
        "ic_histogram": ic_histogram,
        "decay": decay,
        "period_stats": period_stats,
        "peer_correlation": peer_corr,
        "n_groups": n_groups,
        "nav": quintile_nav,
        "ls_cumulative": ls_cumulative,
        "group_summary": group_quintile,
        "stats": {
            "total_dates": len(ic_series),
            "n_groups": n_groups,
            "mean_ls_return": float(np.mean([v for v in ls_returns if not np.isnan(v)])) if ls_returns else 0,
            "ls_annualized": float(np.mean([v for v in ls_returns if not np.isnan(v)]) * 252) if ls_returns else 0,
            "ls_sharpe": 0,
            "max_drawdown": 0,
        },
        "signal_stability": signal_stability,
    }

    # Compute LS sharpe and max drawdown from ls_returns
    ls_vals = [v for v in ls_returns if not np.isnan(v)] if ls_returns else []
    if ls_vals:
        result["stats"]["ls_sharpe"] = round(float(np.mean(ls_vals)) / (float(np.std(ls_vals)) + 1e-8), 2)
        cum = np.cumprod(1 + np.array(ls_vals)) - 1
        if len(cum) > 0:
            result["stats"]["max_drawdown"] = round(float((cum - np.maximum.accumulate(cum)).min()), 4)

    # Write computed result to separate cache tables
    try:
        _write_ic_cache(factor_name, effective_pool, result)
    except Exception:
        logger.warning(f"Failed to write IC cache for {factor_name}/{effective_pool}")
    try:
        _write_economic_cache(factor_name, effective_pool, result)
    except Exception:
        logger.warning(f"Failed to write economic cache for {factor_name}/{effective_pool}")
    try:
        _write_peer_correlation(factor_name, effective_pool, result.get("peer_correlation", []))
    except Exception:
        logger.warning(f"Failed to write peer correlation for {factor_name}/{effective_pool}")

    # Auto-advance workflow stage: discovery → evaluation
    try:
        from backend.core.db import execute
        execute(
            "UPDATE factor_registry SET workflow_stage = 'evaluation' WHERE workflow_stage = 'discovery' AND factor_name = %s",
            (factor_name,),
        )
    except Exception:
        logger.debug("Workflow stage auto-advance failed", exc_info=True)

    return _sanitize(result)


@router.get("/{factor_name}/decay-history")
def factor_decay_history(factor_name: str, stock_pool: str = "", window_months: int = 12, step_months: int = 3):
    """Compute rolling window IC decay history for a factor.

    Returns IC Mean over rolling time windows to show how factor
    predictive power changes over time.

    Args:
        factor_name: Factor name
        stock_pool: Stock pool filter
        window_months: Rolling window size in months (default 12)
        step_months: Step size between windows in months (default 3)
    """
    from backend.core.db import query
    import pandas as pd
    from scipy.stats import rankdata

    # Get IC time series from cache
    ts_rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    if not ts_rows:
        return {"factor_name": factor_name, "windows": [], "trend": "unknown", "warning": "No IC time series data"}

    ic_ts = pd.Series(
        [float(r["ic_value"]) for r in ts_rows],
        index=pd.DatetimeIndex([str(r["date"]) for r in ts_rows]),
    ).sort_index()

    if len(ic_ts) < window_months * 2:  # Need at least 2 windows
        return {"factor_name": factor_name, "windows": [], "trend": "insufficient_data", "total_dates": len(ic_ts)}

    # Compute rolling windows
    windows = []
    dates = ic_ts.index
    start_date = dates[0]
    end_date = dates[-1]

    current_end = end_date
    while current_end > start_date + pd.DateOffset(months=window_months):
        window_start = current_end - pd.DateOffset(months=window_months)
        window_data = ic_ts[(ic_ts.index >= window_start) & (ic_ts.index <= current_end)]

        if len(window_data) >= 5:  # Minimum 5 dates for meaningful IC
            ic_mean = float(window_data.mean())
            ic_std = float(window_data.std()) if len(window_data) > 1 else 0
            ic_ir = ic_mean / (ic_std + 1e-8)
            positive_ratio = float((window_data > 0).mean())

            windows.append({
                "end_date": current_end.strftime("%Y-%m-%d"),
                "start_date": window_start.strftime("%Y-%m-%d"),
                "ic_mean": round(ic_mean, 4),
                "ic_std": round(ic_std, 4),
                "ic_ir": round(ic_ir, 2),
                "positive_ratio": round(positive_ratio, 4),
                "n_dates": len(window_data),
            })

        current_end -= pd.DateOffset(months=step_months)

    windows.reverse()  # Oldest first

    # Determine trend
    if len(windows) >= 2:
        recent = [w["ic_mean"] for w in windows[-3:]]
        older = [w["ic_mean"] for w in windows[:3]]
        recent_avg = sum(recent) / len(recent)
        older_avg = sum(older) / len(older)

        if recent_avg > older_avg * 1.2 and recent_avg > 0.01:
            trend = "improving"
        elif recent_avg < older_avg * 0.8 and abs(recent_avg) < abs(older_avg):
            trend = "decaying"
        else:
            trend = "stable"
    else:
        trend = "insufficient_data"

    return {"factor_name": factor_name, "windows": windows, "trend": trend, "total_dates": len(ic_ts)}


@router.post("/analysis/{factor_name}/compute")
def compute_factor_analysis(factor_name: str, stock_pool: str = ""):
    """Trigger pre-computation of factor analysis and cache the result."""
    state_key = f"{factor_name}:{stock_pool}"
    state = _jobs.get(state_key)
    if state and state.get("status") == "running":
        return {"status": "already_running", "factor": factor_name, "stock_pool": stock_pool}

    import threading

    def _run():
        _jobs[state_key] = {"status": "running", "factor": factor_name, "stock_pool": stock_pool}
        try:
            # Call the analysis endpoint logic directly (triggers compute + cache)
            import httpx
            from backend.core.db import query
            import json

            pool_symbols: list[str] = []
            if stock_pool:
                pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
                if pool_rows:
                    all_syms = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
                    pool_symbols = all_syms[:200] if len(all_syms) > 200 else all_syms

            # Load factor values
            factor_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
            factor_params: list = [factor_name]
            if pool_symbols:
                factor_sql += " AND instrument = ANY(%s)"
                factor_params.append(pool_symbols)
            factor_rows = query(factor_sql, tuple(factor_params))
            if not factor_rows:
                _jobs[state_key] = {"status": "failed", "error": "No factor data"}
                return

            factor_df = pd.DataFrame(factor_rows)
            factor_df["factor_name"] = factor_name
            actual_instruments = sorted(factor_df["instrument"].unique().tolist())

            pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

            bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date"
            bar_rows = query(bar_sql, (actual_instruments,))
            if not bar_rows:
                _jobs[state_key] = {"status": "failed", "error": "No bar data"}
                return
            bar_df = pd.DataFrame(bar_rows)
            bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
            bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
            fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

            evaluator = FactorEvaluator()
            ic_ts_dict = evaluator.compute_ic(pivot, fwd.to_frame())
            if factor_name not in ic_ts_dict:
                _jobs[state_key] = {"status": "failed", "error": "No IC data"}
                return

            ic_ts = ic_ts_dict[factor_name]
            if not isinstance(ic_ts.index, pd.DatetimeIndex):
                ic_ts.index = pd.to_datetime(ic_ts.index)
                ic_ts = ic_ts.sort_index()

            # Build minimal result dict for cache
            ic_mean = float(ic_ts.mean())
            ic_std = float(ic_ts.std())
            ic_ir = ic_mean / (ic_std + 1e-8)
            ic_positive_ratio = float((ic_ts > 0).mean())
            ic_abs_mean = float(ic_ts.abs().mean())
            ic_values = ic_ts.dropna().values
            ic_min = float(ic_values.min()) if len(ic_values) > 0 else 0.0
            ic_max = float(ic_values.max()) if len(ic_values) > 0 else 0.0

            hist_bins = np.linspace(-0.1, 0.1, 12)
            hist_counts, hist_edges = np.histogram(ic_values, bins=hist_bins)
            ic_histogram = [
                {"bin": f"{round(float(hist_edges[i]), 3)}", "count": int(hist_counts[i])}
                for i in range(len(hist_counts)) if hist_counts[i] > 0
            ]

            ic_series = [{"date": str(d), "ic": round(float(v), 4)} for d, v in ic_ts.dropna().items()]

            # IC decay (simplified)
            decay = []
            for lag in [1, 2, 3, 5, 10, 20]:
                ret_lagged = fwd.groupby(level=0).shift(-lag) if lag > 1 else fwd
                ret_lagged = ret_lagged.dropna()
                if ret_lagged.empty or pivot.empty:
                    continue
                try:
                    common_dates = pivot.index.get_level_values(0).intersection(ret_lagged.index.get_level_values(0))
                    if len(common_dates) < 5:
                        continue
                    fac_aligned = pivot.loc[(slice(None),), [factor_name]].dropna()
                    fac_aligned = fac_aligned[fac_aligned.index.get_level_values(0).isin(common_dates)]
                    ret_aligned = ret_lagged[ret_lagged.index.get_level_values(0).isin(common_dates)]
                    common_idx = fac_aligned.index.intersection(ret_aligned.index)
                    if len(common_idx) < 10:
                        continue
                    ic_lag = fac_aligned.loc[common_idx, factor_name].rank().corr(ret_aligned.loc[common_idx].rank(), method="spearman")
                    if not np.isnan(ic_lag):
                        decay.append({"lag": lag, "ic": round(float(ic_lag), 4)})
                except Exception:
                    continue
            if not decay:
                decay.append({"lag": 1, "ic": ic_mean})

            # Period stats
            period_stats = []
            for period, months in [("1M", 1), ("3M", 3), ("6M", 6), ("1Y", 12)]:
                cutoff = pd.Timestamp.now() - pd.DateOffset(months=months)
                ic_subset = ic_ts[ic_ts.index >= cutoff]
                if len(ic_subset) < 5:
                    continue
                p_mean = float(ic_subset.mean())
                p_std = float(ic_subset.std())
                p_ir = p_mean / (p_std + 1e-8)
                period_stats.append({"period": period, "ic": round(p_mean, 4), "ir": round(p_ir, 2), "rankIC": round(p_mean, 4)})

            # Group returns
            grp_result = _compute_group_returns(pivot, fwd, factor_name)

            result = {
                "factor_name": factor_name,
                "symbol_count": int(factor_df["instrument"].nunique()),
                "date_count": int(factor_df["date"].nunique()),
                "ic_stats": {
                    "ic_mean": round(ic_mean, 4), "ic_ir": round(ic_ir, 2), "ic_std": round(ic_std, 4),
                    "ic_positive_ratio": round(ic_positive_ratio, 4), "ic_abs_mean": round(ic_abs_mean, 4),
                    "t_stat": round(ic_mean / (ic_std / np.sqrt(len(ic_ts)) + 1e-8), 2),
                    "monotonicity": 0, "quality_score": 0, "ic_min": round(ic_min, 4), "ic_max": round(ic_max, 4),
                },
                "ic_series": ic_series,
                "ic_histogram": ic_histogram,
                "decay": decay,
                "period_stats": period_stats,
                "n_groups": grp_result.get("n_groups", 10),
                **grp_result,
            }

            _write_ic_cache(factor_name, stock_pool, result)
            _write_economic_cache(factor_name, stock_pool, result)
            _write_peer_correlation(factor_name, stock_pool, result.get("peer_correlation", []))
            _jobs[state_key] = {"status": "completed", "factor": factor_name, "stock_pool": stock_pool}

        except Exception as e:
            _jobs[state_key] = {"status": "failed", "error": str(e)}
            logger.exception(f"Compute analysis failed for {factor_name}/{stock_pool}")

    threading.Thread(target=_run, daemon=True).start()
    return {"status": "started", "factor": factor_name, "stock_pool": stock_pool}


@router.get("/analysis/{factor_name}/compute/progress")
def compute_analysis_progress(factor_name: str, stock_pool: str = ""):
    """Check progress of a factor analysis computation."""
    state_key = f"{factor_name}:{stock_pool}"
    state = _jobs.get(state_key, {})
    return state


class BatchAnalysisRequest(BaseModel):
    """Batch pre-compute analysis for multiple factors."""
    factors: list[str] = Field(min_length=1, max_length=100)
    stock_pool: str = Field(default="")


_batch_analysis_state: dict = {"status": "idle", "total": 0, "completed": 0, "current": "", "errors": []}


@router.post("/analysis/batch")
def batch_analyze_factors(req: BatchAnalysisRequest):
    """Batch pre-compute analysis cache for multiple factors.

    Triggers background computation of IC + Economic + Robustness
    analysis for each factor, caching results for fast interactive reads.
    """
    if _batch_analysis_state["status"] == "running":
        return {"status": "already_running", "total": _batch_analysis_state["total"],
                "completed": _batch_analysis_state["completed"], "current": _batch_analysis_state["current"]}

    import threading

    _batch_analysis_state.update(
        status="running",
        total=len(req.factors),
        completed=0,
        current="",
        errors=[],
    )

    def _run_batch():
        for fname in req.factors:
            try:
                _batch_analysis_state["current"] = fname
                # Trigger analysis which writes to cache
                analyze_factor(fname, req.stock_pool)
                _batch_analysis_state["completed"] += 1
            except Exception as e:
                _batch_analysis_state["errors"].append({"factor": fname, "error": str(e)})
                _batch_analysis_state["completed"] += 1

        _batch_analysis_state.update(status="completed")

    threading.Thread(target=_run_batch, daemon=True).start()
    return {"status": "started", "total": len(req.factors)}


@router.get("/analysis/batch/progress")
def batch_analysis_progress():
    """Get progress of batch analysis computation."""
    return _batch_analysis_state


def _compute_group_returns(pivot, fwd, factor_name, start_date="", end_date=""):
    """Compute factor group returns (daily grouping, NAV, LS cumulative, stats).
    Reusable by both analyze_factor and factor_backtest."""

    # Normalize pivot index dates to Timestamp so they match fwd's index type
    if len(pivot) > 0:
        first_date = pivot.index.get_level_values(0)[0]
        if not isinstance(first_date, pd.Timestamp):
            pivot = pivot.copy()
            pivot.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(pivot.index.get_level_values(0)), pivot.index.get_level_values(1)],
                names=pivot.index.names,
            )

    if len(fwd) > 0:
        first_fwd_date = fwd.index.get_level_values(0)[0]
        if not isinstance(first_fwd_date, pd.Timestamp):
            fwd = fwd.copy()
            fwd.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(fwd.index.get_level_values(0)), fwd.index.get_level_values(1)],
                names=fwd.index.names,
            )

    n_groups = 5
    fac_col = pivot[[factor_name]].squeeze() if len(pivot) > 0 else pd.Series(dtype=float)

    # Apply date range filter if provided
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

    group_daily = []
    ls_returns = []

    # Filter dates to those present in both pivot and fwd
    fwd_dates = set(fwd.index.get_level_values(0))
    all_dates = [d for d in all_dates if d in fwd_dates]

    # Adaptive n_groups based on available stocks
    max_avail = max(
        len(fac_col.loc[date].dropna().index.intersection(fwd.loc[date].dropna().index))
        for date in all_dates[:50]
    ) if all_dates else 0

    if max_avail >= 15:
        pass  # keep n_groups=5
    elif max_avail >= 6:
        n_groups = 3
    elif max_avail >= 4:
        n_groups = 2

    min_stocks = n_groups + 2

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
                n_groups, labels=False, duplicates="drop"
            )
            if q.nunique() < 2:
                continue
            grp_ret = ret.loc[common].groupby(q).mean()
            day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                          for i in range(len(grp_ret))}
            day_groups["_date"] = str(date)
            if len(grp_ret) >= 2:
                day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
            group_daily.append(day_groups)
            if len(grp_ret) >= 2:
                ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
        except (ValueError, KeyError):
            pass

    # Fallback: reduce groups if still not enough dates
    if len(group_daily) < 5 and n_groups > 2:
        n_groups = max(2, n_groups - 2)
        min_stocks = n_groups + 2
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
                    n_groups, labels=False, duplicates="drop"
                )
                if q.nunique() < 2:
                    continue
                grp_ret = ret.loc[common].groupby(q).mean()
                day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                              for i in range(len(grp_ret))}
                day_groups["_date"] = str(date)
                if len(grp_ret) >= 2:
                    day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
                group_daily.append(day_groups)
                if len(grp_ret) >= 2:
                    ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
            except (ValueError, KeyError):
                pass

    # Build NAV curves
    nav = []
    ls_cumulative = []
    if group_daily:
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

    # Group summary
    group_summary = []
    if group_daily:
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

    # Stats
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
            running_max = np.maximum.accumulate(cum)
            drawdowns = cum - running_max
            stats["max_drawdown"] = round(float(drawdowns.min()), 4)

    # Signal stability — rank turnover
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
                            rc = cur_ranks.loc[common_idx].rank().corr(prev_ranks.loc[common_idx].rank(), method="spearman")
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

    signal_stability = {
        "avg_rank_corr": round(float(np.mean(rank_corrs)), 4) if rank_corrs else 0,
        "avg_turnover": round(float(np.mean(top10_turns)), 4) if top10_turns else 0,
        "top10_turnover": round(float(np.mean(top10_turns)), 4) if top10_turns else 0,
    }

    return {
        "factor_name": factor_name,
        "n_groups": n_groups,
        "nav": nav,
        "ls_cumulative": ls_cumulative,
        "group_summary": group_summary,
        "stats": stats,
        "signal_stability": signal_stability,
    }


# ── Backtest cache helpers ──

def _load_backtest_cache(factor_name: str, stock_pool: str) -> dict | None:
    """Load cached backtest result. Returns None on miss."""
    from backend.core.db import query
    import json
    rows = query(
        "SELECT * FROM factor_backtest_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not rows:
        return None
    r = rows[0]
    def _json(k):
        v = r.get(k)
        if v is None:
            return []
        return json.loads(v) if isinstance(v, str) else v
    return {
        "factor_name": factor_name,
        "n_groups": int(r["n_groups"]),
        "nav": _json("nav"),
        "ls_cumulative": _json("ls_cumulative"),
        "group_summary": _json("group_summary"),
        "stats": {
            "total_dates": int(r.get("total_dates") or 0),
            "n_groups": int(r.get("n_groups") or 5),
            "mean_ls_return": 0,
            "ls_annualized": float(r.get("ls_annualized") or 0),
            "ls_sharpe": float(r.get("ls_sharpe") or 0),
            "max_drawdown": float(r.get("max_drawdown") or 0),
        },
        "signal_stability": {"avg_rank_corr": 0, "avg_turnover": 0, "top10_turnover": 0},
    }


def _write_backtest_cache(factor_name: str, stock_pool: str, bt_result: dict, score: float = 0):
    """Write backtest result to cache."""
    from backend.core.db import execute
    import json
    stats = bt_result.get("stats", {})
    ls_cum = bt_result.get("ls_cumulative", [])
    grp = bt_result.get("group_summary", [])
    nav = bt_result.get("nav", [])

    def _j(v):
        return json.dumps(v) if v else "[]"

    execute(
        """INSERT INTO factor_backtest_cache
           (factor_name, stock_pool, ls_cumulative, group_summary, nav, stats,
            n_groups, total_dates, ls_annualized, ls_sharpe, max_drawdown, hit_rate, score, computed_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
           ON CONFLICT (factor_name, stock_pool) DO UPDATE SET
               ls_cumulative=EXCLUDED.ls_cumulative, group_summary=EXCLUDED.group_summary,
               nav=EXCLUDED.nav, stats=EXCLUDED.stats,
               n_groups=EXCLUDED.n_groups, total_dates=EXCLUDED.total_dates,
               ls_annualized=EXCLUDED.ls_annualized, ls_sharpe=EXCLUDED.ls_sharpe,
               max_drawdown=EXCLUDED.max_drawdown, hit_rate=EXCLUDED.hit_rate,
               score=EXCLUDED.score, computed_at=NOW()""",
        (factor_name, stock_pool,
         _j(ls_cum), _j(grp), _j(nav), _j(stats),
         bt_result.get("n_groups", 5), stats.get("total_dates", 0),
         stats.get("ls_annualized", 0), stats.get("ls_sharpe", 0),
         stats.get("max_drawdown", 0), 0, score),
    )




# ── Backtest ────────────────────────────────────────────────────
@router.get("/backtest")
def factor_backtest(factor_name: str, stock_pool: str = "", start_date: str = "", end_date: str = ""):
    """Backtest a factor via daily group-return analysis."""
    from backend.core.db import query
    import json

    # Fast path: serve from cache when no date filter
    if not start_date and not end_date:
        cached = _load_backtest_cache(factor_name, stock_pool)
        if cached:
            return cached

    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    factor_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
    factor_params: list = [factor_name]
    if pool_symbols:
        factor_sql += " AND instrument = ANY(%s)"
        factor_params.append(pool_symbols)
    if start_date:
        factor_sql += " AND date >= %s"
        factor_params.append(start_date)
    if end_date:
        factor_sql += " AND date <= %s"
        factor_params.append(end_date)
    factor_rows = query(factor_sql, tuple(factor_params))
    if not factor_rows:
        raise HTTPException(status_code=404, detail=f"No factor data for '{factor_name}'")

    factor_df = pd.DataFrame(factor_rows)
    factor_df["factor_name"] = factor_name
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Limit bar data to instruments with factor data and date range
    bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol IN (SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s"
    bar_params: list = [factor_name]
    if start_date:
        bar_sql += " AND date >= %s"
        bar_params.append(start_date)
    if end_date:
        bar_sql += " AND date <= %s"
        bar_params.append(end_date)
    bar_sql += ")"
    if pool_symbols:
        bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s)"
        bar_params = [pool_symbols]
        if start_date:
            bar_sql += " AND date >= %s"
            bar_params.append(start_date)
        if end_date:
            bar_sql += " AND date <= %s"
            bar_params.append(end_date)
    bar_sql += " ORDER BY symbol, date"
    bar_rows = query(bar_sql, tuple(bar_params))
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data available")
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    result = _compute_group_returns(pivot, fwd, factor_name, start_date, end_date)

    # Cache result when no date filter applied
    if not start_date and not end_date:
        try:
            _write_backtest_cache(factor_name, stock_pool, result)
        except Exception:
            logger.warning("Failed to write backtest cache for %s", factor_name)

    return result


@router.post("/backtest/batch")
def batch_backtest(stock_pool: str = "", start_date: str = "", end_date: str = ""):
    """Batch backtest all factors, returning summary metrics for ranking."""
    from backend.core.db import query
    import json

    # Fast path: serve from cache when no date filter
    if not start_date and not end_date:
        cache_rows = query(
            "SELECT factor_name, ls_annualized, ls_sharpe, max_drawdown, hit_rate, score, total_dates, n_groups "
            "FROM factor_backtest_cache WHERE stock_pool = %s ORDER BY score DESC",
            (stock_pool,),
        )
        if cache_rows:
            return {"results": [{
                "factor_name": r["factor_name"],
                "ls_annualized": float(r["ls_annualized"]),
                "ls_sharpe": float(r["ls_sharpe"]),
                "max_drawdown": float(r["max_drawdown"]),
                "hit_rate": float(r["hit_rate"]),
                "score": float(r["score"]),
                "total_dates": int(r["total_dates"]),
                "n_groups": int(r["n_groups"]),
            } for r in cache_rows], "cached": True}

    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Get all distinct factor names
    factor_sql = "SELECT DISTINCT factor_name FROM factor_values"
    factor_params: list = []
    if pool_symbols:
        factor_sql += " WHERE instrument = ANY(%s)"
        factor_params.append(pool_symbols)
    if start_date:
        factor_sql += (" AND " if pool_symbols else " WHERE ") + "date >= %s"
        factor_params.append(start_date)
    if end_date:
        factor_sql += " AND date <= %s"
        factor_params.append(end_date)
    factor_names = [r["factor_name"] for r in query(factor_sql, tuple(factor_params))]
    if not factor_names:
        raise HTTPException(status_code=404, detail="No factors found")

    # Load bar data once (shared across all factors)
    bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol IN (SELECT DISTINCT instrument FROM factor_values WHERE factor_name = ANY(%s)"
    bar_params = [factor_names] if factor_names else []
    if start_date:
        bar_sql += " AND date >= %s"
        bar_params.append(start_date)
    if end_date:
        bar_sql += " AND date <= %s"
        bar_params.append(end_date)
    bar_sql += ")"
    if pool_symbols:
        bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s)"
        bar_params = [pool_symbols]
        if start_date:
            bar_sql += " AND date >= %s"
            bar_params.append(start_date)
        if end_date:
            bar_sql += " AND date <= %s"
            bar_params.append(end_date)
    bar_sql += " ORDER BY symbol, date"
    bar_rows = query(bar_sql, tuple(bar_params))
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data available")
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    results = []
    for fname in factor_names:
        try:
            fv_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
            fv_params: list = [fname]
            if pool_symbols:
                fv_sql += " AND instrument = ANY(%s)"
                fv_params.append(pool_symbols)
            if start_date:
                fv_sql += " AND date >= %s"
                fv_params.append(start_date)
            if end_date:
                fv_sql += " AND date <= %s"
                fv_params.append(end_date)
            fv_rows = query(fv_sql, tuple(fv_params))
            if not fv_rows:
                continue
            pivot = pd.DataFrame(fv_rows).pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")
            bt = _compute_group_returns(pivot, fwd, fname, start_date, end_date)
            stats = bt["stats"]
            hit_rate = sum(1 for r in bt.get("ls_cumulative", []) if r.get("ls_return", 0) > 0) / max(stats["total_dates"], 1)
            sharpe = stats["ls_sharpe"]
            score = min(100, max(0, round(
                30 * min(abs(sharpe) / 2, 1) +
                30 * min(stats["ls_annualized"] / 0.2, 1) +
                20 * hit_rate +
                20 * ((1 - abs(stats["max_drawdown"])) if stats["max_drawdown"] != 0 else 0.5)
            )))
            results.append({
                "factor_name": fname,
                "ls_annualized": stats["ls_annualized"],
                "ls_sharpe": sharpe,
                "max_drawdown": stats["max_drawdown"],
                "hit_rate": round(hit_rate, 4),
                "score": score,
                "total_dates": stats["total_dates"],
                "n_groups": bt["n_groups"],
            })

            # Cache individual factor result for single-factor backtest endpoint
            if not start_date and not end_date:
                try:
                    _write_backtest_cache(fname, stock_pool, bt, score)
                except Exception:
                    pass

        except Exception:
            logger.exception("batch backtest failed for %s", fname)
            continue

    # Auto-advance workflow stage: evaluation → backtest
    if results:
        try:
            from backend.core.db import execute
            execute(
                "UPDATE factor_registry SET workflow_stage = 'backtest' WHERE workflow_stage = 'evaluation' AND factor_name = ANY(%s)",
                ([r["factor_name"] for r in results],),
            )
        except Exception:
            logger.debug("Workflow stage auto-advance failed", exc_info=True)

    return {"results": results}


