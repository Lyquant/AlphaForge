"""Factor risk routes — transaction costs, walk-forward, risk analysis, batch walk-forward."""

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

logger = logging.getLogger(__name__)
router = APIRouter()

_jobs: dict[str, dict] = {}

class MiningJobCreate(BaseModel):
    name: str
    stock_pool: str = ""
    min_abs_ic: float = 0.015
    min_ir: float = 0.1
    min_symbols: int = 50
    train_ratio: float = 0.6

class TestJobCreate(BaseModel):
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""
    benchmark: str = "000300"

@router.post("/risk/transaction-costs")
def analyze_transaction_costs(
    factor_name: str = "",
    stock_pool: str = "",
    commission_rate: float = 0.0003,
    stamp_duty_rate: float = 0.0005,
    slippage_bps: float = 3.0,
    market_impact_coeff: float = 0.1,
):
    """Apply realistic A-share trading costs to factor backtest returns.

    Returns gross vs cost-adjusted metrics showing the real achievable
    performance after commissions, stamp duty, slippage, and market impact.
    """
    from backend.core.db import query
    from backend.factors.transaction_costs import CostEngine, CostConfig
    import json

    # Get LS cumulative returns from economic cache
    econ_rows = query(
        "SELECT ls_cumulative FROM factor_economic_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not econ_rows or not econ_rows[0].get("ls_cumulative"):
        # Fallback: compute from group returns
        return {"error": "No backtest data available. Run factor analysis first.", "portfolio_value": []}

    ls_cum = econ_rows[0]["ls_cumulative"]
    if isinstance(ls_cum, str):
        ls_cum = json.loads(ls_cum)

    if not ls_cum:
        return {"error": "No LS cumulative data", "portfolio_value": []}

    # Build portfolio value curve from cumulative returns
    portfolio_value = [{"date": ls_cum[0]["date"], "value": 1.0}]
    for item in ls_cum:
        portfolio_value.append({"date": item["date"], "value": 1.0 + item["cumulative"]})

    # Apply costs
    config = CostConfig(
        commission_rate=commission_rate,
        stamp_duty_rate=stamp_duty_rate,
        slippage_bps=slippage_bps,
        market_impact_coeff=market_impact_coeff,
    )
    engine = CostEngine(config)
    result = engine.apply_to_portfolio(portfolio_value)

    return result


# ── Walk-Forward Validation ──────────────────────────────────────────

@router.post("/risk/walk-forward")
def run_walk_forward_validation(
    factor_name: str,
    stock_pool: str = "",
    scheme: str = "expanding",       # "expanding" or "rolling"
    train_months: int = 12,
    test_months: int = 3,
    embargo_days: int = 5,
):
    """Walk-forward validation: rolling train/test split for OOS factor evaluation.

    Measures how well the factor performs out-of-sample, guarding against
    in-sample overfitting. Returns per-split IS/OOS IC metrics and
    aggregate degradation statistics.
    """
    from backend.core.db import query
    from backend.factors.walk_forward import WalkForwardValidator, compute_purged_kfold
    from backend.factors.evaluator import FactorEvaluator
    import pandas as pd

    # Load factor data (limit to recent data for speed)
    factor_rows = query(
        "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s",
        (factor_name,),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data")

    factor_df = pd.DataFrame(factor_rows)
    actual_instruments = sorted(factor_df["instrument"].unique().tolist())[:100]
    if not actual_instruments:
        return {"error": "No instruments with factor data", "splits": []}

    factor_df = factor_df[factor_df["instrument"].isin(actual_instruments)]
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Build forward returns
    bar_rows = query(
        "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date",
        (actual_instruments,),
    )
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    if scheme == "purged_kfold":
        result = compute_purged_kfold(pivot, fwd, factor_name, n_splits=5, embargo_days=embargo_days)
    else:
        validator = WalkForwardValidator(
            scheme=scheme, train_months=train_months,
            test_months=test_months, embargo_days=embargo_days,
        )
        result = validator.validate(pivot, fwd, factor_name)

    return _sanitize(result.to_dict())


# ── Risk Analysis ─────────────────────────────────────────────────────

@router.post("/risk/analysis")
def run_risk_analysis(
    factor_name: str = "",
    stock_pool: str = "",
    max_drawdown_pct: float = 0.15,
    max_single_weight: float = 0.10,
    var_confidence: float = 0.95,
):
    """Comprehensive risk analysis for a factor's long-short portfolio.

    Returns drawdown analysis, concentration metrics, tail risk (VaR/CVaR),
    and risk-adjusted performance ratios (Calmar, Sortino, Omega).
    """
    from backend.core.db import query
    from backend.factors.risk_manager import RiskManager, RiskConfig
    import json

    # Get LS cumulative returns
    econ_rows = query(
        "SELECT ls_cumulative FROM factor_economic_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not econ_rows or not econ_rows[0].get("ls_cumulative"):
        return {"error": "No backtest data available", "metrics": {}}

    ls_cum = econ_rows[0]["ls_cumulative"]
    if isinstance(ls_cum, str):
        ls_cum = json.loads(ls_cum)

    if not ls_cum:
        return {"error": "No LS data", "metrics": {}}

    # Extract daily returns from cumulative
    daily_returns = []
    dates = []
    for item in ls_cum:
        dates.append(item["date"])
        daily_returns.append(item["ls_return"])

    config = RiskConfig(
        max_drawdown_pct=max_drawdown_pct,
        max_single_weight=max_single_weight,
        var_confidence=var_confidence,
    )
    manager = RiskManager(config)
    metrics = manager.compute_risk_metrics(daily_returns, dates)

    # Drawdown stop-loss check
    portfolio_value = [{"date": item["date"], "value": 1.0 + item["cumulative"]} for item in ls_cum]
    stop_loss = manager.apply_drawdown_stop_loss(portfolio_value)

    return _sanitize({
        "metrics": metrics.to_dict(),
        "stop_loss": stop_loss,
        "factor_name": factor_name,
        "stock_pool": stock_pool,
        "n_trading_days": len(ls_cum),
    })


# ── Portfolio Risk Analysis (accepts portfolio values directly) ───────

class PortfolioRiskRequest(BaseModel):
    portfolio_value: list[dict] = Field(description="List of {date, value}")
    commission_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005
    slippage_bps: float = 3.0
    market_impact_coeff: float = 0.1
    max_drawdown_pct: float = 0.15
    max_single_weight: float = 0.10
    var_confidence: float = 0.95


@router.post("/risk/portfolio")
def analyze_portfolio_risk(req: PortfolioRiskRequest):
    """Analyze risk metrics and transaction costs for a portfolio value curve.

    Accepts portfolio values directly — used by combination results,
    editor results, and any strategy that hasn't been cached yet.
    """
    from backend.factors.transaction_costs import CostEngine, CostConfig
    from backend.factors.risk_manager import RiskManager, RiskConfig
    from scipy import stats as _scipy_stats

    pv = req.portfolio_value
    if not pv or len(pv) < 2:
        return {"error": "Need at least 2 portfolio values", "metrics": {}}

    # Extract daily returns
    daily_returns = []
    dates = []
    for i in range(1, len(pv)):
        prev_val = pv[i - 1].get("value", 1)
        curr_val = pv[i].get("value", 1)
        dates.append(pv[i].get("date", ""))
        if prev_val > 0:
            daily_returns.append((curr_val - prev_val) / prev_val)
        else:
            daily_returns.append(0.0)

    # ── Transaction Costs ──
    cost_config = CostConfig(
        commission_rate=req.commission_rate,
        stamp_duty_rate=req.stamp_duty_rate,
        slippage_bps=req.slippage_bps,
        market_impact_coeff=req.market_impact_coeff,
    )
    cost_engine = CostEngine(cost_config)
    cost_result = cost_engine.apply_to_portfolio(pv)

    # ── Risk Metrics ──
    risk_config = RiskConfig(
        max_drawdown_pct=req.max_drawdown_pct,
        max_single_weight=req.max_single_weight,
        var_confidence=req.var_confidence,
    )
    risk_mgr = RiskManager(risk_config)
    risk_metrics = risk_mgr.compute_risk_metrics(daily_returns, dates)
    stop_loss = risk_mgr.apply_drawdown_stop_loss(pv)

    # ── Summary Stats ──
    arr = np.array(daily_returns)
    total_return = pv[-1].get("value", 1) / pv[0].get("value", 1) - 1
    n_days = len(daily_returns)
    annual_return = np.mean(arr) * 252
    annual_std = np.std(arr, ddof=1) * np.sqrt(252)
    sharpe = annual_return / (annual_std + 1e-8)
    skew = float(_scipy_stats.skew(arr)) if len(arr) > 2 else 0
    kurt = float(_scipy_stats.kurtosis(arr)) if len(arr) > 2 else 0

    return _sanitize({
        "total_return": round(total_return, 4),
        "annual_return": round(annual_return, 4),
        "annual_std": round(annual_std, 4),
        "sharpe": round(sharpe, 2),
        "skewness": round(skew, 3),
        "excess_kurtosis": round(kurt, 3),
        "n_trading_days": n_days,
        "cost_adjusted": cost_result,
        "risk_metrics": risk_metrics.to_dict(),
        "stop_loss": stop_loss,
    })


# ── Portfolio Walk-Forward ─────────────────────────────────────────────

class PortfolioWalkForwardRequest(BaseModel):
    factors: list[str] = Field(min_length=1)
    stock_pool: str = ""
    method: str = "equal_weight"
    top_n: int = 30
    scheme: str = "expanding"
    train_months: int = 12
    test_months: int = 3
    embargo_days: int = 5
    start_date: str = ""
    end_date: str = ""


@router.post("/portfolio/walk-forward")
def portfolio_walk_forward(req: PortfolioWalkForwardRequest):
    """Walk-forward validation for a factor portfolio.

    Uses the same portfolio construction logic but with train/test splits
    to measure out-of-sample predictive power of the factor combination.
    """
    from backend.core.db import query
    from backend.factors.combiner import combine_factors, cross_sectional_normalize
    from backend.factors.walk_forward import WalkForwardValidator
    import json

    # Resolve stock pool
    pool_symbols: list[str] = []
    if req.stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    if not pool_symbols:
        sample_rows = query(
            "SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 500",
            (req.factors[0],),
        )
        pool_symbols = [r["instrument"] for r in sample_rows] if sample_rows else []

    if not pool_symbols:
        raise HTTPException(status_code=400, detail="No symbols available")

    # Load factor values
    ph = ",".join(["%s"] * len(req.factors))
    params: list = list(req.factors) + [pool_symbols]
    date_filter = ""
    if req.start_date:
        date_filter += " AND date >= %s"
        params.append(req.start_date)
    if req.end_date:
        date_filter += " AND date <= %s"
        params.append(req.end_date)

    factor_rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
        f"WHERE factor_name IN ({ph}) AND instrument = ANY(%s){date_filter}",
        tuple(params),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    factor_df = pd.DataFrame(factor_rows)
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Build forward returns
    all_symbols = sorted(factor_df["instrument"].unique().tolist())[:1000]
    bar_rows = query(
        "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date",
        (all_symbols,),
    )
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data")
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    # Normalize factor data
    norm_pivot = cross_sectional_normalize(pivot)

    # Run walk-forward
    wf = WalkForwardValidator(
        scheme=req.scheme,
        train_months=req.train_months,
        test_months=req.test_months,
        embargo_days=req.embargo_days,
    )

    # Create a temporary composite factor column for walk-forward
    available = [c for c in req.factors if c in norm_pivot.columns]
    if not available:
        raise HTTPException(status_code=400, detail="None of the requested factors exist")

    composite_signal = norm_pivot[available].mean(axis=1)
    composite_pivot = composite_signal.to_frame("composite")

    wf_result = wf.validate(composite_pivot, fwd.to_frame(), "composite")

    return _sanitize({
        "scheme": req.scheme,
        "factors_used": available,
        "method": req.method,
        "n_splits": wf_result.n_splits,
        "mean_is_ic": round(wf_result.mean_is_ic, 4),
        "mean_oos_ic": round(wf_result.mean_oos_ic, 4),
        "mean_oos_ir": round(wf_result.mean_oos_ir, 2),
        "mean_oos_hit_rate": round(wf_result.mean_oos_hit_rate, 4),
        "mean_degradation": round(wf_result.mean_degradation, 4),
        "oos_consistency": round(wf_result.oos_consistency, 4),
        "splits": wf_result.to_dict().get("splits", []),
    })


# ── Batch Walk-Forward ─────────────────────────────────────────────────

class BatchWalkForwardRequest(BaseModel):
    factors: list[str] = Field(min_length=1, max_length=100)
    stock_pool: str = ""
    scheme: str = "expanding"
    train_months: int = 12
    test_months: int = 3
    embargo_days: int = 5


_batch_wf_state: dict = {"status": "idle", "total": 0, "completed": 0, "current": "", "results": []}


@router.post("/risk/batch-walk-forward")
def batch_walk_forward(req: BatchWalkForwardRequest):
    """Run walk-forward validation for multiple factors in background."""
    if _batch_wf_state["status"] == "running":
        return {"status": "already_running"}

    import threading

    _batch_wf_state.update(
        status="running",
        total=len(req.factors),
        completed=0,
        current="",
        results=[],
    )

    def _run_batch():
        from backend.core.db import query
        from backend.factors.walk_forward import WalkForwardValidator

        # Load forward returns once
        all_symbols = list(set(
            r["instrument"] for r in query(
                "SELECT DISTINCT instrument FROM factor_values WHERE factor_name = ANY(%s)",
                (req.factors,),
            )
        ))[:500]

        bar_rows = query(
            "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date",
            (all_symbols,),
        )
        if not bar_rows:
            _batch_wf_state.update(status="failed", error="No bar data")
            return
        bar_df = pd.DataFrame(bar_rows)
        bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
        bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

        wf = WalkForwardValidator(
            scheme=req.scheme,
            train_months=req.train_months,
            test_months=req.test_months,
            embargo_days=req.embargo_days,
        )

        for fname in req.factors:
            try:
                _batch_wf_state["current"] = fname
                rows = query(
                    "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s)",
                    (fname, all_symbols),
                )
                if not rows:
                    _batch_wf_state["completed"] += 1
                    continue

                fdf = pd.DataFrame(rows)
                fpivot = fdf.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

                wf_result = wf.validate(fpivot, fwd.to_frame(), fname)

                _batch_wf_state["results"].append({
                    "factor_name": fname,
                    "n_splits": wf_result.n_splits,
                    "mean_is_ic": round(wf_result.mean_is_ic, 4),
                    "mean_oos_ic": round(wf_result.mean_oos_ic, 4),
                    "mean_oos_ir": round(wf_result.mean_oos_ir, 2),
                    "mean_degradation": round(wf_result.mean_degradation, 4),
                    "oos_consistency": round(wf_result.oos_consistency, 4),
                })
            except Exception as e:
                logger.warning(f"Batch WF failed for {fname}: {e}")
            finally:
                _batch_wf_state["completed"] += 1

        _batch_wf_state.update(status="completed")

    threading.Thread(target=_run_batch, daemon=True).start()
    return {"status": "started", "total": len(req.factors)}


@router.get("/risk/batch-walk-forward/progress")
def batch_walk_forward_progress():
    return _batch_wf_state


# ── Fundamental Data Overview ───────────────────────────────────────────────

