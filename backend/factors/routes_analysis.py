"""Factor analysis routes — single factor analysis, IC decay, portfolio backtest.

All evaluation is delegated to ``backend.factors.evaluation`` (Qlib); this module
only shapes its output into the payload the FactorAnalysis page renders.
"""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import numpy as np
from fastapi import APIRouter, HTTPException

from backend.factors import evaluation, market_data
from backend.factors.config import get_factor_setting
from backend.factors.services import (
    _compute_factor_quality_score,
    _infer_category,
    _sanitize,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# Completed analysis payloads, keyed by "<factor>:<market>" (in-process warm cache)
_jobs: dict[str, dict] = {}

_analysis_pool = ThreadPoolExecutor(
    max_workers=get_factor_setting("analysis_pool_workers", 3), thread_name_prefix="factor-analysis"
)

_PERIOD_MONTHS = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12}


# ── Registry helpers ────────────────────────────────────────────────


def _factor_expression(factor_name: str) -> tuple[str, list[str]]:
    """Qlib expression (+ processors) registered for a factor."""
    from backend.core.db import query

    rows = query("SELECT expression, processors FROM factor_registry WHERE factor_name = %s", (factor_name,))
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")
    expression = (rows[0].get("expression") or "").strip()
    if not expression:
        raise HTTPException(status_code=400, detail=f"Factor '{factor_name}' has no Qlib expression registered")
    processors = rows[0].get("processors")
    if isinstance(processors, str):
        try:
            processors = json.loads(processors)
        except ValueError:
            processors = []
    return expression, list(processors or [])


def _empty_payload(factor_name: str, market: str, formula: str = "") -> dict:
    return {
        "id": f"FAC-{factor_name}",
        "factor_name": factor_name,
        "stock_pool": market,
        "market": market,
        "category": _infer_category(factor_name),
        "description": "",
        "formula": formula,
        "factor_type": "time_series",
        "symbol_count": 0,
        "date_count": 0,
        "ic_stats": {
            "ic_mean": 0, "ic_ir": 0, "ic_std": 0, "ic_positive_ratio": 0,
            "ic_abs_mean": 0, "t_stat": 0, "monotonicity": 0, "quality_score": 0,
            "ic_min": 0, "ic_max": 0,
        },
        "ic_series": [], "rank_ic_series": [], "ic_histogram": [], "decay": [],
        "period_stats": [], "peer_correlation": [], "n_groups": 5, "nav": [],
        "ls_cumulative": [], "group_summary": [], "precision": [], "risk": {},
        "stats": {}, "signal_stability": {}, "computed_at": None,
    }


# ── Presentation aggregation over Qlib's output ─────────────────────


def _histogram(ic_values: list[float]) -> list[dict]:
    if not ic_values:
        return []
    counts, edges = np.histogram(np.asarray(ic_values, dtype=float), bins=np.linspace(-0.1, 0.1, 12))
    return [
        {"bin": f"{round(float(edges[i]), 3)}", "count": int(counts[i])}
        for i in range(len(counts)) if counts[i] > 0
    ]


def _period_stats(ic_series: list[dict], periods: str) -> list[dict]:
    dated = [(datetime.fromisoformat(d["date"]), d["ic"]) for d in ic_series if d.get("ic") is not None]
    if not dated:
        return []
    last = max(dt for dt, _ in dated)
    out = []
    for period in [p.strip() for p in (periods or "").split(",") if p.strip()]:
        months = _PERIOD_MONTHS.get(period)
        if months is None:
            continue
        cutoff = last - timedelta(days=30 * months)
        values = [ic for dt, ic in dated if dt >= cutoff]
        if len(values) < 5:
            continue
        mean = float(np.mean(values))
        std = float(np.std(values))
        out.append({"period": period, "ic": round(mean, 4), "ir": round(mean / (std + 1e-8), 2), "rankIC": round(mean, 4)})
    return out


def _leg_stats(returns: list[float]) -> dict:
    if not returns:
        return {"mean_return": 0, "annualized": 0, "sharpe": 0}
    arr = np.asarray(returns, dtype=float)
    mean = float(arr.mean())
    std = float(arr.std())
    return {
        "mean_return": round(mean, 6),
        "annualized": round(float(np.prod(1 + arr)) ** (252 / len(arr)) - 1, 6) if len(arr) else 0,
        "sharpe": round(mean / (std + 1e-12) * np.sqrt(252), 4),
    }


def _analysis_payload(
    factor_name: str,
    expression: str,
    processors: list[str],
    market: str,
    start_date: str,
    end_date: str,
    periods: str,
    forward_period: int,
) -> dict:
    """Shape ``evaluation.factor_report`` (+ IC decay) into the analysis page payload."""
    report = evaluation.factor_report(
        expression,
        market=market,
        start_date=start_date,
        end_date=end_date,
        processors=processors,
        forward_periods=forward_period,
    )
    if report.get("empty"):
        return _empty_payload(factor_name, market, expression)

    summary = report.get("summary") or {}
    ic_series = report.get("ic") or []
    rank_ic_series = report.get("rank_ic") or []
    long_short = report.get("long_short") or []
    risk = report.get("risk") or {}
    quantile = report.get("quantile") or 0.2
    n_groups = max(2, int(round(1.0 / quantile)))

    ic_values = [d["ic"] for d in ic_series if d.get("ic") is not None]
    ic_mean = float(summary.get("ic_mean") or 0.0)
    ic_std = float(summary.get("ic_std") or 0.0)
    n_dates = int(summary.get("n_dates") or len(ic_values))
    t_stat = ic_mean / (ic_std / np.sqrt(n_dates) + 1e-8) if n_dates else 0.0
    ic_positive_ratio = float(summary.get("ic_positive_ratio") or 0.0)

    # Long/short cumulative curve
    cumulative = 0.0
    ls_cumulative = []
    nav = []
    for d in long_short:
        cumulative = (1.0 + cumulative) * (1.0 + d["ls"]) - 1.0
        ls_cumulative.append({"date": d["date"], "ls_return": d["ls"], "cumulative": round(cumulative, 6)})
        nav.append({"date": d["date"], "LS": round(cumulative, 6)})

    universe = market_data.get_universe(market)
    ic_stats = {
        "ic_mean": round(ic_mean, 4),
        "ic_ir": round(float(summary.get("icir") or 0.0), 2),
        "ic_std": round(ic_std, 4),
        "ic_positive_ratio": round(ic_positive_ratio, 4),
        "ic_abs_mean": round(float(np.mean(np.abs(ic_values))), 4) if ic_values else 0.0,
        "t_stat": round(t_stat, 2),
        "monotonicity": 0.0,
        "quality_score": _compute_factor_quality_score(
            ic_abs=abs(ic_mean),
            ir=float(summary.get("icir") or 0.0),
            mono=0.0,
            t_stat=abs(t_stat),
            ic_pos=ic_positive_ratio,
        ),
        "ic_min": round(min(ic_values), 4) if ic_values else 0.0,
        "ic_max": round(max(ic_values), 4) if ic_values else 0.0,
    }

    return _sanitize({
        "id": f"FAC-{factor_name}",
        "factor_name": factor_name,
        "stock_pool": market,
        "market": market,
        "category": _infer_category(factor_name),
        "description": "",
        "formula": expression,
        "factor_type": "time_series",
        "symbol_count": len(universe),
        "date_count": n_dates,
        "ic_stats": ic_stats,
        "ic_series": ic_series,
        "rank_ic_series": rank_ic_series,
        "ic_histogram": _histogram(ic_values),
        "decay": [
            {"lag": d["period"], "ic": d.get("ic_mean")}
            for d in evaluation.ic_by_period(expression, market=market, start_date=start_date, end_date=end_date)
        ],
        "period_stats": _period_stats(ic_series, periods),
        "peer_correlation": [],
        "n_groups": n_groups,
        "nav": nav,
        "ls_cumulative": ls_cumulative,
        "group_summary": [
            {"group": "Long", **_leg_stats([d["long"] for d in long_short])},
            {"group": "Short", **_leg_stats([d["short"] for d in long_short])},
        ],
        "precision": report.get("precision") or [],
        "risk": risk,
        "stats": {
            "total_dates": n_dates,
            "n_groups": n_groups,
            "mean_ls_return": round(float(risk.get("mean") or 0.0), 6),
            "ls_annualized": round(float(risk.get("annualized_return") or 0.0), 6),
            "ls_sharpe": round(float(risk.get("information_ratio") or 0.0), 4),
            "max_drawdown": round(float(risk.get("max_drawdown") or 0.0), 6),
        },
        "signal_stability": {},
        "computed_at": datetime.now().isoformat(timespec="seconds"),
    })


# ── Routes ──────────────────────────────────────────────────────────


@router.get("/analysis")
def analyze_factor(
    factor_name: str,
    market: str = "all",
    periods: str = "1M,3M,6M,1Y",
    recompute: bool = False,
    forward_period: int = 1,
    start_date: str = "",
    end_date: str = "",
):
    """Deep analysis for a single factor: IC stats, time series, decay, portfolio legs."""
    expression, processors = _factor_expression(factor_name)

    state_key = f"{factor_name}:{market}"
    if not recompute:
        cached = _jobs.get(state_key)
        if cached and cached.get("status") == "completed":
            return cached["result"]

    return _analysis_payload(
        factor_name, expression, processors, market, start_date, end_date, periods, forward_period
    )


@router.get("/{factor_name}/decay-history")
def factor_decay_history(factor_name: str, market: str = "all", start_date: str = "", end_date: str = ""):
    """IC decay: the factor scored against forward returns of several horizons."""
    expression, _ = _factor_expression(factor_name)
    decay = evaluation.ic_by_period(expression, market=market, start_date=start_date, end_date=end_date)
    return {
        "factor_name": factor_name,
        "market": market,
        "decay": decay,
        "periods": [d["period"] for d in decay],
    }


@router.post("/analysis/{factor_name}/compute")
def compute_factor_analysis(factor_name: str, market: str = "all", periods: str = "1M,3M,6M,1Y", forward_period: int = 1):
    """Run the analysis in the background and cache the payload in memory."""
    state_key = f"{factor_name}:{market}"
    state = _jobs.get(state_key)
    if state and state.get("status") == "running":
        return {"status": "already_running", "factor": factor_name, "market": market}

    expression, processors = _factor_expression(factor_name)

    def _run():
        _jobs[state_key] = {"status": "running", "factor": factor_name, "market": market}
        try:
            result = _analysis_payload(factor_name, expression, processors, market, "", "", periods, forward_period)
            _jobs[state_key] = {"status": "completed", "factor": factor_name, "market": market, "result": result}
        except Exception as e:
            _jobs[state_key] = {"status": "failed", "factor": factor_name, "market": market, "error": str(e)}
            logger.exception(f"Compute analysis failed for {factor_name}/{market}")

    _analysis_pool.submit(_run)
    return {"status": "started", "factor": factor_name, "market": market}


@router.get("/analysis/{factor_name}/compute/progress")
def compute_analysis_progress(factor_name: str, market: str = "all"):
    """Check progress of a factor analysis computation."""
    state = _jobs.get(f"{factor_name}:{market}", {})
    return {k: v for k, v in state.items() if k != "result"}
