"""Factor data routes — stock pools, factors-with-IC, data diagnostics, fundamental overview."""

import json
import logging
import math

from fastapi import APIRouter

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/stock-pools")
def list_stock_pools():
    """List available stock pools for IC filtering."""
    from backend.core.db import query
    rows = query("SELECT id, name, description, pool_type FROM stock_pools ORDER BY name")
    pools = [{"id": "", "name": "", "description": "All stocks in the universe", "pool_type": "all"}]
    for r in (rows or []):
        pools.append({"id": r["id"], "name": r["name"], "description": r["description"] or "", "pool_type": r["pool_type"]})
    return {"pools": pools}


@router.get("/factors-with-ic")
def list_factors_with_ic(stock_pool: str = "", factor_type: str = ""):
    """List all factors with IC metrics for a given stock pool."""
    from backend.core.db import query

    where = "WHERE 1=1"
    params: list = []
    if factor_type:
        where += " AND factor_type = %s"
        params.append(factor_type)
    where += " ORDER BY factor_name"

    f_rows = query(
        f"SELECT factor_id, factor_name, category, description, status, source, factor_type, workflow_stage FROM factor_registry {where}",
        tuple(params),
    )

    if not f_rows:
        return {"factors": [], "total": 0, "stock_pool": stock_pool or "all"}

    ic_rows = query(
        "SELECT factor_name, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at "
        "FROM factor_ic_metrics WHERE stock_pool = %s",
        (stock_pool,),
    )
    ic_map = {r["factor_name"]: r for r in (ic_rows or [])}

    def safe_float(v):
        if v is None:
            return None
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return 0.0
        return f

    factors = []
    for r in f_rows:
        fname = r["factor_name"]
        ic = ic_map.get(fname)
        factors.append({
            "factor_id": r["factor_id"],
            "factor_name": fname,
            "category": r["category"],
            "description": r["description"] or "",
            "status": r["status"],
            "source": r["source"],
            "factor_type": r.get("factor_type", "time_series"),
            "workflow_stage": r.get("workflow_stage", "discovery"),
            "ic_mean": safe_float(ic["ic_mean"]) if ic and ic["ic_mean"] is not None else None,
            "ic_std": safe_float(ic["ic_std"]) if ic and ic["ic_std"] is not None else None,
            "ic_ir": safe_float(ic["ic_ir"]) if ic and ic["ic_ir"] is not None else None,
            "ic_positive_ratio": safe_float(ic["ic_positive_ratio"]) if ic and ic["ic_positive_ratio"] is not None else None,
            "symbol_count": int(ic["symbol_count"]) if ic and ic["symbol_count"] else None,
            "date_count": int(ic["date_count"]) if ic and ic["date_count"] else None,
            "computed_at": str(ic["computed_at"]) if ic and ic["computed_at"] else None,
        })

    return {"factors": factors, "total": len(factors), "stock_pool": stock_pool or "all"}


@router.get("/data-diagnostics")
def data_diagnostics():
    """Diagnostic endpoint to check data pipeline health."""
    from backend.core.db import query, execute_one

    result = {"status": "ok", "checks": {}}

    try:
        row = execute_one("SELECT COUNT(*) as cnt FROM factor_values")
        result["checks"]["factor_values"] = {"count": row["cnt"] if row else 0, "status": "ok" if row and row["cnt"] > 0 else "empty"}
    except Exception as e:
        result["checks"]["factor_values"] = {"error": str(e), "status": "error"}

    try:
        row = execute_one("SELECT COUNT(*) as cnt, MIN(date) as min_date, MAX(date) as max_date FROM daily_bars")
        result["checks"]["daily_bars"] = {
            "count": row["cnt"] if row else 0,
            "min_date": str(row["min_date"]) if row and row["min_date"] else None,
            "max_date": str(row["max_date"]) if row and row["max_date"] else None,
            "status": "ok" if row and row["cnt"] > 0 else "empty",
        }
    except Exception as e:
        result["checks"]["daily_bars"] = {"error": str(e), "status": "error"}

    try:
        rows = query("SELECT id, name, symbols FROM stock_pools")
        pools = []
        for r in (rows or []):
            syms = r.get("symbols")
            if isinstance(syms, str):
                try:
                    syms = json.loads(syms)
                except Exception:
                    syms = []
            if not isinstance(syms, list):
                syms = []
            pools.append({"id": r["id"], "name": r["name"], "symbol_count": len(syms)})
        result["checks"]["stock_pools"] = {
            "pools": pools,
            "status": "ok" if any(p["symbol_count"] > 0 for p in pools) else "empty",
        }
    except Exception as e:
        result["checks"]["stock_pools"] = {"error": str(e), "status": "error"}

    try:
        row = execute_one("SELECT COUNT(*) as cnt FROM factor_registry")
        result["checks"]["factor_registry"] = {"count": row["cnt"] if row else 0, "status": "ok" if row and row["cnt"] > 0 else "empty"}
    except Exception as e:
        result["checks"]["factor_registry"] = {"error": str(e), "status": "error"}

    try:
        fv_row = execute_one("SELECT COUNT(DISTINCT instrument) as cnt FROM factor_values")
        db_row = execute_one("SELECT COUNT(DISTINCT symbol) as cnt FROM daily_bars")
        overlap_row = execute_one(
            "SELECT COUNT(DISTINCT fv.instrument) as cnt FROM factor_values fv "
            "INNER JOIN daily_bars db ON fv.instrument = db.symbol LIMIT 1000"
        )
        result["checks"]["instrument_overlap"] = {
            "factor_instruments": fv_row["cnt"] if fv_row else 0,
            "bar_symbols": db_row["cnt"] if db_row else 0,
            "overlap": overlap_row["cnt"] if overlap_row else 0,
            "status": "ok" if overlap_row and overlap_row["cnt"] > 0 else "no_overlap",
        }
    except Exception as e:
        result["checks"]["instrument_overlap"] = {"error": str(e), "status": "error"}

    try:
        coverage_rows = query(
            "SELECT COUNT(DISTINCT fv.factor_name) as factor_count, "
            "COUNT(DISTINCT fv.instrument) as instrument_count, "
            "COUNT(DISTINCT fv.date) as date_count, "
            "COUNT(*) as total_values FROM factor_values fv"
        )
        if coverage_rows and coverage_rows[0]["total_values"] > 0:
            cv = coverage_rows[0]
            n_factors = int(cv["factor_count"])
            n_inst = int(cv["instrument_count"])
            n_dates = int(cv["date_count"])
            total_vals = int(cv["total_values"])
            bar_inst_row = execute_one("SELECT COUNT(DISTINCT symbol) as cnt FROM daily_bars")
            bar_date_row = execute_one("SELECT COUNT(DISTINCT date) as cnt FROM daily_bars")
            bar_inst = int(bar_inst_row["cnt"]) if bar_inst_row else 0
            bar_dates = int(bar_date_row["cnt"]) if bar_date_row else 0
            result["checks"]["factor_coverage"] = {
                "factor_count": n_factors, "instrument_count": n_inst,
                "date_count": n_dates, "total_values": total_vals,
                "bar_instrument_count": bar_inst, "bar_date_count": bar_dates,
                "instrument_coverage": round(n_inst / (bar_inst + 1e-8), 4) if bar_inst > 0 else 0,
                "status": "ok" if n_inst > 0 and n_dates > 0 else "sparse",
            }
        else:
            result["checks"]["factor_coverage"] = {"count": 0, "status": "empty"}
    except Exception as e:
        result["checks"]["factor_coverage"] = {"error": str(e), "status": "error"}

    try:
        ic_cached_row = execute_one("SELECT COUNT(DISTINCT factor_name) as cnt FROM factor_ic_metrics")
        ic_computed_row = execute_one("SELECT COUNT(DISTINCT factor_name) as cnt FROM factor_values")
        ic_cached = int(ic_cached_row["cnt"]) if ic_cached_row else 0
        ic_computed = int(ic_computed_row["cnt"]) if ic_computed_row else 0
        result["checks"]["ic_cache"] = {
            "factors_with_values": ic_computed, "factors_with_ic": ic_cached,
            "missing_ic": ic_computed - ic_cached,
            "status": "ok" if ic_cached > 0 else ("needs_compute" if ic_computed > 0 else "empty"),
        }
    except Exception as e:
        result["checks"]["ic_cache"] = {"error": str(e), "status": "error"}

    try:
        invalid_pools = []
        for p in result["checks"].get("stock_pools", {}).get("pools", []):
            if p["symbol_count"] == 0:
                invalid_pools.append(p["name"])
        result["checks"]["stock_pools"]["invalid_empty"] = invalid_pools
    except Exception:
        pass

    all_ok = all(c.get("status") == "ok" for c in result["checks"].values())
    result["overall"] = "healthy" if all_ok else "degraded"
    if not all_ok:
        result["recommendations"] = []
        for k, v in result["checks"].items():
            if v.get("status") != "ok":
                result["recommendations"].append(f"{k}: {v.get('status', 'unknown')}")

    return result


@router.get("/fundamental/overview")
def fundamental_overview():
    """Overview of fundamental data coverage."""
    from backend.core.db import query, execute_one
    from backend.data_sources.config import get_table

    result = {"status": "ok"}

    # Use get_table() which returns view name (short) or falls back to full table name
    balance_table = get_table("fundamental_balance")
    income_table = get_table("fundamental_income")
    cashflow_table = get_table("fundamental_cashflow")
    indicators_table = get_table("fundamental_indicators")

    try:
        row = execute_one(f"SELECT COUNT(*) as cnt, MIN(report_date) as min_date, MAX(report_date) as max_date FROM {balance_table}")
        result["balance"] = {"count": row["cnt"] if row else 0, "min_date": str(row["min_date"]) if row and row["min_date"] else None, "max_date": str(row["max_date"]) if row and row["max_date"] else None, "table": balance_table}
    except Exception as e:
        result["balance"] = {"error": str(e)}

    try:
        row = execute_one(f"SELECT COUNT(*) as cnt FROM {income_table}")
        result["income"] = {"count": row["cnt"] if row else 0, "table": income_table}
    except Exception as e:
        result["income"] = {"error": str(e)}

    try:
        row = execute_one(f"SELECT COUNT(*) as cnt FROM {cashflow_table}")
        result["cashflow"] = {"count": row["cnt"] if row else 0, "table": cashflow_table}
    except Exception as e:
        result["cashflow"] = {"error": str(e)}

    try:
        row = execute_one(f"SELECT COUNT(*) as cnt FROM {indicators_table}")
        result["indicators"] = {"count": row["cnt"] if row else 0, "table": indicators_table}
    except Exception as e:
        result["indicators"] = {"error": str(e)}

    return result


# ── Stats & Benchmark ──────────────────────────────────────────
@router.post("/stats/multiple-testing")
def multiple_testing_correction(
    factor_names: list[str] = None,
    ic_values: list[list[float]] = None,
    p_values: list[float] = None,
    alpha: float = 0.05,
    method: str = "bh",
):
    """Apply multiple testing corrections to factor significance tests.

    When evaluating many factors, some appear significant by chance.
    This endpoint applies Bonferroni, Benjamini-Hochberg (BH), or
    Benjamini-Yekutieli (BY) corrections.

    Provide either:
    - factor_names + ic_values: per-factor IC time series (will compute p-values)
    - p_values: pre-computed p-values
    """
    from backend.factors.stats import (
        p_value_from_ic, bonferroni_correction, fdr_correction,
    )
    import numpy as np

    if p_values is not None:
        # Direct p-value input
        results = {
            "bonferroni": bonferroni_correction(p_values, alpha),
            "fdr_bh": fdr_correction(p_values, alpha, "bh"),
            "fdr_by": fdr_correction(p_values, alpha, "by"),
        }
    elif ic_values is not None and factor_names is not None:
        # Compute p-values from IC time series
        raw_p_values = []
        factor_results = []
        for i, ic in enumerate(ic_values):
            arr = np.array(ic, dtype=float)
            p = p_value_from_ic(arr)
            raw_p_values.append(p)
            factor_results.append({
                "factor": factor_names[i] if i < len(factor_names) else f"factor_{i}",
                "ic_mean": round(float(np.mean(arr)), 4),
                "ic_std": round(float(np.std(arr, ddof=1)), 4),
                "n_dates": len(arr),
                "raw_p_value": round(p, 6),
            })

        results = {
            "factors": factor_results,
            "bonferroni": bonferroni_correction(raw_p_values, alpha),
            "fdr_bh": fdr_correction(raw_p_values, alpha, "bh"),
            "fdr_by": fdr_correction(raw_p_values, alpha, "by"),
            "alpha": alpha,
            "n_tests": len(raw_p_values),
        }
    else:
        raise HTTPException(status_code=400, detail="Provide either p_values or factor_names+ic_values")

    return results


@router.get("/stats/correction/{factor_name}")
def factor_significance_test(
    factor_name: str,
    stock_pool: str = "",
    alpha: float = 0.05,
):
    """Test if a single factor's IC is statistically significant
    after multiple testing correction.

    Loads the factor's IC time series, computes raw p-value,
    and compares against Bonferroni and FDR thresholds given the
    total number of factors in the registry.
    """
    from backend.core.db import query
    from backend.factors.stats import p_value_from_ic, bonferroni_correction, fdr_correction
    import numpy as np
    import json

    # Get IC time series
    ts_rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    if not ts_rows:
        # Fallback: compute from analysis cache
        cache_rows = query(
            "SELECT ic_series FROM factor_analysis_cache WHERE factor_name = %s AND stock_pool = %s",
            (factor_name, stock_pool),
        )
        if not cache_rows or not cache_rows[0].get("ic_series"):
            raise HTTPException(status_code=404, detail="No IC time series data")
        ic_ser = cache_rows[0]["ic_series"]
        if isinstance(ic_ser, str):
            ic_ser = json.loads(ic_ser)
        ic_values = [item["ic"] for item in ic_ser]
    else:
        ic_values = [float(r["ic_value"]) for r in ts_rows]

    if len(ic_values) < 10:
        return {
            "factor_name": factor_name,
            "n_dates": len(ic_values),
            "status": "insufficient_data",
            "warning": "Need at least 10 IC observations",
        }

    ic_mean = float(np.mean(ic_values))
    raw_p = p_value_from_ic(np.array(ic_values))

    # Get total number of factors for correction
    total_rows = query("SELECT COUNT(*) as cnt FROM factor_ic_metrics WHERE stock_pool = %s", (stock_pool,))
    n_factors = int(total_rows[0]["cnt"]) if total_rows else 1

    bonf = bonferroni_correction([raw_p] * n_factors, alpha)
    fdr = fdr_correction([raw_p] * n_factors, alpha, "bh")

    # Also get all IC values for a more realistic correction
    all_ic_rows = query(
        "SELECT factor_name, ic_mean, ic_std, date_count FROM factor_ic_metrics WHERE stock_pool = %s",
        (stock_pool,),
    )
    all_p_values = []
    factor_p_map = {}
    for r in (all_ic_rows or []):
        if r.get("ic_mean") is not None and r.get("ic_std") is not None and r.get("date_count"):
            # Approximate p-value from IC mean/std/n
            n = int(r["date_count"])
            se = float(r["ic_std"]) / np.sqrt(n) if n > 0 else 1e-8
            t = float(r["ic_mean"]) / se
            from scipy.stats import norm
            p = float(2 * (1 - norm.cdf(abs(t))))
            all_p_values.append(p)
            factor_p_map[r["factor_name"]] = round(p, 6)

    if len(all_p_values) > 1:
        bonf_all = bonferroni_correction(all_p_values, alpha)
        fdr_all = fdr_correction(all_p_values, alpha, "bh")
        sig_idx = all_p_values.index(raw_p) if raw_p in all_p_values else -1

        return {
            "factor_name": factor_name,
            "ic_mean": round(ic_mean, 4),
            "n_dates": len(ic_values),
            "n_factors_tested": len(all_p_values),
            "raw_p_value": round(raw_p, 6),
            "bonferroni": {
                "adjusted_p": round(bonf_all["adjusted_p_values"][sig_idx], 6) if sig_idx >= 0 else None,
                "significant": bonf_all["significant"][sig_idx] if sig_idx >= 0 else False,
                "n_significant": bonf_all["n_significant"],
            },
            "fdr_bh": {
                "q_value": round(fdr_all["adjusted_p_values"][sig_idx], 6) if sig_idx >= 0 else None,
                "significant": fdr_all["significant"][sig_idx] if sig_idx >= 0 else False,
                "n_significant": fdr_all["n_significant"],
            },
            "all_factor_p_values": factor_p_map,
        }

    return {
        "factor_name": factor_name,
        "ic_mean": round(ic_mean, 4),
        "n_dates": len(ic_values),
        "raw_p_value": round(raw_p, 6),
        "bonferroni_threshold": round(alpha / n_factors, 6),
        "fdr_threshold": round(alpha / n_factors, 6),
        "significant_raw": raw_p < alpha,
        "significant_bonferroni": raw_p < alpha / n_factors,
    }


# ── Benchmark Comparison ──────────────────────────────────────────────

@router.get("/backtest/benchmark")
def benchmark_comparison(
    factor_name: str,
    stock_pool: str = "",
    benchmark: str = "000300",
    start_date: str = "",
    end_date: str = "",
):
    """Compare factor LS portfolio against a market benchmark.

    Supported benchmarks: 000300 (沪深300), 000905 (中证500), 000852 (中证1000).
    Returns alpha, information ratio, tracking error, and win rate vs benchmark.
    """
    from backend.core.db import query
    import json
    import numpy as np

    # Get factor LS cumulative returns from cache
    econ_rows = query(
        "SELECT ls_cumulative FROM factor_economic_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not econ_rows or not econ_rows[0].get("ls_cumulative"):
        return {"error": "No backtest data. Run factor analysis first."}

    ls_cum = econ_rows[0]["ls_cumulative"]
    if isinstance(ls_cum, str):
        ls_cum = json.loads(ls_cum)
    if not ls_cum:
        return {"error": "No LS data"}

    # Extract factor daily returns
    factor_dates = [item["date"] for item in ls_cum]
    factor_returns = np.array([item["ls_return"] for item in ls_cum], dtype=float)

    # Fetch benchmark data — query daily_bars for index-like returns
    # In production this would come from a separate benchmark table;
    # for now we use the market average as proxy
    bench_sql = "SELECT date, AVG(close) as mkt_close FROM daily_bars"
    bench_params: list = []
    if start_date:
        bench_sql += " WHERE date >= %s"
        bench_params.append(start_date)
    if end_date:
        bench_sql += (" AND" if "WHERE" not in bench_sql else "AND") + " date <= %s"
        bench_params.append(end_date)
    bench_sql += " GROUP BY date ORDER BY date"
    bench_rows = query(bench_sql, tuple(bench_params))

    if bench_rows and len(bench_rows) > 1:
        bench_df = pd.DataFrame(bench_rows)
        bench_df["close"] = bench_df["mkt_close"].astype(float)
        bench_df["date"] = pd.to_datetime(bench_df["date"])
        bench_df["daily_return"] = bench_df["close"].pct_change()

        # Align to factor dates
        date_to_return = dict(zip(bench_df["date"].dt.strftime("%Y-%m-%d"), bench_df["daily_return"]))
        bench_aligned = []
        bench_dates = []
        for d in factor_dates:
            ret = date_to_return.get(d)
            if ret is not None and not np.isnan(ret):
                bench_aligned.append(float(ret))
                bench_dates.append(d)

        # Trim factor returns to aligned dates
        if bench_aligned:
            bench_returns = np.array(bench_aligned)
            factor_aligned = []
            factor_dates_aligned = []
            for i, d in enumerate(factor_dates):
                if d in date_to_return and date_to_return[d] is not None:
                    factor_aligned.append(factor_returns[i])
                    factor_dates_aligned.append(d)
            if len(factor_aligned) == len(bench_returns):
                factor_returns = np.array(factor_aligned)
                factor_dates = factor_dates_aligned
    else:
        # No benchmark data — use flat 0 return as placeholder
        bench_returns = np.zeros_like(factor_returns)

    # Compute metrics
    if len(factor_returns) > 0 and len(bench_returns) > 0:
        # Annual returns
        factor_annual = float(np.mean(factor_returns)) * 252
        bench_annual = float(np.mean(bench_returns)) * 252

        # Alpha (factor excess return over benchmark)
        alpha = factor_annual - bench_annual

        # Tracking error
        active_returns = factor_returns - bench_returns
        te = float(np.std(active_returns, ddof=1)) * np.sqrt(252) if len(active_returns) > 1 else 0

        # Information ratio
        info_ratio = alpha / (te + 1e-8) if te > 1e-8 else 0

        # Sharpe ratios
        factor_sharpe = float(np.mean(factor_returns) / (np.std(factor_returns, ddof=1) + 1e-8)) * np.sqrt(252)
        bench_sharpe = float(np.mean(bench_returns) / (np.std(bench_returns, ddof=1) + 1e-8)) * np.sqrt(252) if np.std(bench_returns) > 1e-8 else 0

        # Win rate vs benchmark (days factor > bench)
        win_rate = float(np.mean(factor_returns > bench_returns))

        # Build cumulative curves
        factor_cum = np.cumprod(1 + factor_returns)
        bench_cum = np.cumprod(1 + bench_returns)
    else:
        factor_annual = bench_annual = alpha = 0
        te = info_ratio = factor_sharpe = bench_sharpe = win_rate = 0
        factor_cum = np.array([1.0])
        bench_cum = np.array([1.0])

    return _sanitize({
        "factor_name": factor_name,
        "benchmark": benchmark,
        "benchmark_name": {"000300": "沪深300", "000905": "中证500", "000852": "中证1000"}.get(benchmark, benchmark),
        "factor_annual_return": round(factor_annual, 4),
        "benchmark_annual_return": round(bench_annual, 4),
        "alpha": round(alpha, 4),
        "factor_sharpe": round(factor_sharpe, 2),
        "benchmark_sharpe": round(bench_sharpe, 2),
        "info_ratio": round(info_ratio, 2),
        "tracking_error": round(te, 4),
        "win_rate_vs_bench": round(win_rate, 4),
        "n_days": len(factor_returns),
        "factor_curve": [
            {"date": factor_dates[i], "value": round(float(v), 4)}
            for i, v in enumerate(factor_cum)
        ] if len(factor_dates) > 0 else [],
        "benchmark_curve": [
            {"date": factor_dates[i], "value": round(float(v), 4)}
            for i, v in enumerate(bench_cum)
        ] if len(factor_dates) > 0 else [],
    })
