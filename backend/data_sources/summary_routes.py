"""Dashboard summary and factor overview APIs."""

import logging

from fastapi import APIRouter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/summary")
def api_summary():
    from backend.core.db import query

    stock_count = query("SELECT COUNT(DISTINCT symbol) as count FROM daily_bars")[0].get("count", 0)
    date_range = query("SELECT MIN(date) as min_date, MAX(date) as max_date FROM daily_bars")
    dates = [date_range[0]["min_date"], date_range[0]["max_date"]] if date_range else [None, None]
    factor_records = query("SELECT COUNT(*) as c FROM factor_values")[0].get("c", 0)
    factor_count = query("SELECT COUNT(DISTINCT factor_name) as c FROM factor_values")[0].get("c", 0)
    storage_rows = query("SELECT COUNT(*) as c FROM daily_bars")[0].get("c", 0)
    storage_mb = round(storage_rows * 200 / (1024 * 1024), 1)
    return {
        "stock_count": stock_count,
        "date_range": dates,
        "factor_count": factor_count,
        "factor_records": factor_records,
        "storage_size_mb": storage_mb,
        "mode": "production",
    }


@router.get("/factors")
def api_factors(top_n: int = 20):
    """List factors with IC computed from daily_bars forward returns."""
    from backend.core.db import query
    from backend.factors.evaluator import FactorEvaluator
    import pandas as pd

    factor_names = query("SELECT DISTINCT factor_name FROM factor_values")
    if not factor_names:
        return []

    # Build forward returns from daily_bars (1-day forward return)
    bar_rows = query(
        "SELECT symbol, date, close FROM daily_bars ORDER BY symbol, date"
    )
    if not bar_rows:
        return []

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    evaluator = FactorEvaluator()
    results = []

    for fn in factor_names[:200]:
        fname = fn["factor_name"]
        factor_rows = query(
            "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s",
            (fname,),
        )
        if not factor_rows:
            continue

        factor_df = pd.DataFrame(factor_rows)
        pivot = factor_df.set_index(["date", "instrument"])[["factor_value"]]

        if pivot.empty or fwd.empty:
            results.append({"factor": fname, "ic": 0, "ic_ir": 0})
            continue

        try:
            eval_results = evaluator.evaluate(pivot, fwd.to_frame())
            if eval_results:
                fm = eval_results[0]
                results.append({
                    "factor": fname,
                    "ic": round(float(fm.ic_mean or 0), 4),
                    "ic_ir": round(float(fm.ir or 0), 4),
                })
            else:
                results.append({"factor": fname, "ic": 0, "ic_ir": 0})
        except Exception:
            results.append({"factor": fname, "ic": 0, "ic_ir": 0})

    results.sort(key=lambda x: abs(x["ic"]), reverse=True)
    return results[:top_n]
