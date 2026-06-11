"""Factor advanced analysis routes — Fama-MacBeth, attribution, rolling IC, monitoring, stress test."""

import json
import logging
from datetime import datetime

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Fama-MacBeth Regression ───────────────────────────────────────────

@router.post("/fama-macbeth")
def run_fama_macbeth(
    factors: list[str],
    stock_pool: str = "",
    start_date: str = "",
    end_date: str = "",
    winsorize_pct: float = 1.0,
):
    """Run Fama-MacBeth two-pass regression.

    Cross-sectional regression at each date: return_i = α + Σ β_k * factor_k,i + ε
    Then time-series average of β_k with t-tests for statistical significance.
    """
    from backend.factors.fama_macbeth import run_fama_macbeth_for_factors

    if not factors:
        raise HTTPException(status_code=400, detail="At least one factor required")
    if len(factors) > 20:
        raise HTTPException(status_code=400, detail="Maximum 20 factors per regression")

    try:
        result = run_fama_macbeth_for_factors(
            factor_names=factors,
            stock_pool=stock_pool,
            start_date=start_date,
            end_date=end_date,
            winsorize_pct=winsorize_pct if winsorize_pct > 0 else None,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("Fama-MacBeth regression failed")
        raise HTTPException(status_code=500, detail=str(e))


# ── Factor Attribution ─────────────────────────────────────────────────

@router.post("/attribution")
def run_factor_attribution(
    factors: list[str],
    stock_pool: str = "",
    start_date: str = "",
    end_date: str = "",
    method: str = "timeseries_regression",  # timeseries_regression | brinson
):
    """Decompose portfolio/factor returns into factor contributions.

    Brinson-style attribution: R_p = α + Σ w_k * R_factor_k + ε
    Shows how much each factor contributes to total returns.
    """
    from backend.core.db import query
    from backend.factors.attributions import factor_attribution

    if not factors:
        raise HTTPException(status_code=400, detail="At least one factor required")

    try:
        # Load forward returns
        where = "WHERE 1=1"
        params: list = []
        if start_date:
            where += " AND date >= %s"; params.append(start_date)
        if end_date:
            where += " AND date <= %s"; params.append(end_date)

        symbols = None
        if stock_pool:
            pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
            if pool_rows:
                syms = pool_rows[0].get("symbols")
                if isinstance(syms, str):
                    try: syms = json.loads(syms)
                    except Exception: syms = []
                if isinstance(syms, list) and syms:
                    symbols = syms[:500]
                    where += " AND symbol = ANY(%s)"; params.append(symbols)

        bar_rows = query(
            f"SELECT symbol, date, close FROM daily_bars {where} ORDER BY date, symbol",
            tuple(params),
        )
        if not bar_rows:
            raise HTTPException(status_code=400, detail="No bar data found")

        bar_df = pd.DataFrame(bar_rows)
        bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
        bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
        bar_df = bar_df.dropna(subset=["forward_return"])

        # Pivot returns
        returns_pivot = bar_df.pivot_table(index="date", columns="symbol", values="forward_return")
        returns_pivot.index = pd.to_datetime(returns_pivot.index)
        returns_pivot = returns_pivot.sort_index()

        # Load factor values
        factor_returns = {}
        for fname in factors:
            all_symbols = sorted(returns_pivot.columns.tolist())
            sym_placeholder = ",".join(["%s"] * len(all_symbols)) if all_symbols else ""
            where_f = "WHERE factor_name = %s"
            params_f: list = [fname]
            if all_symbols:
                where_f += f" AND instrument IN ({sym_placeholder})"
                params_f.extend(all_symbols)
            if start_date:
                where_f += " AND date >= %s"; params_f.append(start_date)
            if end_date:
                where_f += " AND date <= %s"; params_f.append(end_date)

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
            f_pivot = f_pivot.reindex(index=returns_pivot.index, columns=returns_pivot.columns)

            # Factor return = long top quantile - short bottom quantile
            f_pivot_ranked = f_pivot.rank(axis=1, pct=True)
            top_mask = f_pivot_ranked >= 0.8
            bottom_mask = f_pivot_ranked <= 0.2
            top_ret = (returns_pivot * top_mask).sum(axis=1) / top_mask.sum(axis=1).replace(0, np.nan)
            bottom_ret = (returns_pivot * bottom_mask).sum(axis=1) / bottom_mask.sum(axis=1).replace(0, np.nan)
            factor_ret = top_ret - bottom_ret
            factor_ret = factor_ret.dropna()

            if len(factor_ret) > 10:
                factor_returns[fname] = factor_ret

        if not factor_returns:
            return {"status": "empty", "message": "No factor return series available", "contributions": []}

        # Run attribution
        portfolio_ret = returns_pivot.mean(axis=1)  # Equal-weight portfolio
        result = factor_attribution(portfolio_ret, factor_returns)

        return {
            "status": "ok",
            "method": method,
            "n_periods": result["n_periods"],
            "total_return": round(result["total_return"], 6),
            "alpha": round(result["alpha"], 6),
            "residual_pct": round(result["residual_pct"], 2),
            "contributions": result["contributions"],  # [{factor, contribution, weight, factor_return}]
            "r_squared": round(result["r_squared"], 4),
        }

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Factor attribution failed")
        raise HTTPException(status_code=500, detail=str(e))


# ── Rolling Window IC ──────────────────────────────────────────────────

@router.get("/rolling-ic")
def rolling_ic_analysis(
    factor_name: str,
    stock_pool: str = "",
    window: int = 60,
    step: int = 20,
    start_date: str = "",
    end_date: str = "",
):
    """Compute rolling window IC to track factor performance over time."""
    from backend.core.db import query
    from scipy.stats import rankdata

    # Load factor values
    where = "WHERE factor_name = %s"
    params: list = [factor_name]
    if start_date:
        where += " AND date >= %s"; params.append(start_date)
    if end_date:
        where += " AND date <= %s"; params.append(end_date)

    f_rows = query(
        f"SELECT instrument, date, factor_value FROM factor_values {where} ORDER BY date",
        tuple(params),
    )
    if not f_rows:
        raise HTTPException(status_code=404, detail="Factor data not found")

    f_df = pd.DataFrame(f_rows)
    f_df["date"] = pd.to_datetime(f_df["date"])

    # Load forward returns
    symbols = sorted(f_df["instrument"].unique().tolist())
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            syms = pool_rows[0].get("symbols")
            if isinstance(syms, str):
                try: syms = json.loads(syms)
                except Exception: syms = []
            if isinstance(syms, list) and syms:
                symbols = list(set(symbols) & set(syms))

    if not symbols:
        raise HTTPException(status_code=400, detail="No symbols available")

    sym_placeholder = ",".join(["%s"] * len(symbols))
    bar_where = f"WHERE symbol IN ({sym_placeholder})"
    bar_params = list(symbols)
    if start_date:
        bar_where += " AND date >= %s"; bar_params.append(start_date)
    if end_date:
        bar_where += " AND date <= %s"; bar_params.append(end_date)

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {bar_where} ORDER BY date, symbol",
        tuple(bar_params),
    )
    if not bar_rows:
        raise HTTPException(status_code=400, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    bar_df = bar_df.dropna(subset=["forward_return"])

    # Pivot both
    f_pivot = f_df.pivot_table(index="date", columns="instrument", values="factor_value")
    f_pivot.index = pd.to_datetime(f_pivot.index)
    ret_pivot = bar_df.pivot_table(index="date", columns="symbol", values="forward_return")
    ret_pivot.index = pd.to_datetime(ret_pivot.index)

    common_dates = sorted(set(f_pivot.index) & set(ret_pivot.index))
    if len(common_dates) < window:
        raise HTTPException(status_code=400, detail=f"Not enough data for rolling window: need {window}, have {len(common_dates)}")

    # Rolling windows
    windows = []
    for i in range(0, len(common_dates) - window + 1, step):
        win_dates = common_dates[i:i + window]
        ic_values = []

        for date in win_dates:
            try:
                fac = f_pivot.loc[date].dropna()
                ret = ret_pivot.loc[date].dropna()
            except KeyError:
                continue
            common = fac.index.intersection(ret.index)
            if len(common) < 5:
                continue
            f_v = fac.loc[common].values.astype(float)
            r_v = ret.loc[common].values.astype(float)
            mask = ~np.isnan(f_v) & ~np.isnan(r_v)
            if mask.sum() < 5:
                continue
            ic = np.corrcoef(rankdata(f_v[mask]), rankdata(r_v[mask]))[0, 1]
            if not np.isnan(ic):
                ic_values.append(float(ic))

        if ic_values:
            ic_mean = float(np.mean(ic_values))
            ic_std = float(np.std(ic_values))
            windows.append({
                "start_date": str(win_dates[0].date()),
                "end_date": str(win_dates[-1].date()),
                "ic_mean": round(ic_mean, 4),
                "ic_std": round(ic_std, 4),
                "ic_ir": round(ic_mean / (ic_std + 1e-8), 3),
                "ic_positive_ratio": round(float(np.mean(np.array(ic_values) > 0)), 3),
                "n_dates": len(ic_values),
            })

    # Trend analysis
    if len(windows) >= 3:
        recent_ic = np.mean([w["ic_mean"] for w in windows[-3:]])
        historical_ic = np.mean([w["ic_mean"] for w in windows])
        trend = "stable" if abs(recent_ic - historical_ic) < 0.01 else ("improving" if recent_ic > historical_ic else "declining")
    else:
        trend = "insufficient_data"

    return {"windows": windows, "n_windows": len(windows), "trend": trend}


# ── Market Regime Analysis ─────────────────────────────────────────────

@router.get("/regime-analysis")
def market_regime_analysis(
    factor_name: str,
    stock_pool: str = "",
    benchmark: str = "000300",
    start_date: str = "",
    end_date: str = "",
):
    """Analyze factor performance across market regimes (bull/bear/neutral)."""
    from backend.core.db import query
    from scipy.stats import rankdata

    # Load factor values and returns (same as rolling IC)
    where = "WHERE factor_name = %s"
    params: list = [factor_name]
    if start_date:
        where += " AND date >= %s"; params.append(start_date)
    if end_date:
        where += " AND date <= %s"; params.append(end_date)

    f_rows = query(
        f"SELECT instrument, date, factor_value FROM factor_values {where} ORDER BY date",
        tuple(params),
    )
    if not f_rows:
        raise HTTPException(status_code=404, detail="Factor data not found")

    f_df = pd.DataFrame(f_rows)
    f_df["date"] = pd.to_datetime(f_df["date"])

    symbols = sorted(f_df["instrument"].unique().tolist())
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            syms = pool_rows[0].get("symbols")
            if isinstance(syms, str):
                try: syms = json.loads(syms)
                except Exception: syms = []
            if isinstance(syms, list) and syms:
                symbols = list(set(symbols) & set(syms))

    sym_placeholder = ",".join(["%s"] * len(symbols)) if symbols else ""
    bar_where = f"WHERE symbol IN ({sym_placeholder})" if symbols else "WHERE 1=1"
    bar_params = list(symbols) if symbols else []
    if start_date:
        bar_where += " AND date >= %s"; bar_params.append(start_date)
    if end_date:
        bar_where += " AND date <= %s"; bar_params.append(end_date)

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {bar_where} ORDER BY date, symbol",
        tuple(bar_params),
    )
    if not bar_rows:
        raise HTTPException(status_code=400, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    bar_df["market_return"] = bar_df.groupby("date")["close"].transform(
        lambda x: x.pct_change().shift(-1)
    )
    bar_df = bar_df.dropna(subset=["forward_return"])

    # Compute daily IC and market returns
    f_pivot = f_df.pivot_table(index="date", columns="instrument", values="factor_value")
    f_pivot.index = pd.to_datetime(f_pivot.index)
    market_ret = bar_df.drop_duplicates("date")[["date", "market_return"]].dropna()
    market_ret["date"] = pd.to_datetime(market_ret["date"])
    market_ret = market_ret.set_index("date")["market_return"]

    # Compute IC per date
    ic_by_date = []
    for date in sorted(set(f_pivot.index) & set(market_ret.index)):
        try:
            fac = f_pivot.loc[date].dropna()
            ret = bar_df[bar_df["date"] == date]["forward_return"]
        except Exception:
            continue
        common = fac.index.intersection(ret.index if hasattr(ret, 'index') else [])
        if len(common) < 5:
            continue
        f_v = fac.values.astype(float)
        r_v = ret.loc[common].values.astype(float)
        mask = ~np.isnan(f_v) & ~np.isnan(r_v)
        if mask.sum() < 5:
            continue
        ic = np.corrcoef(rankdata(f_v[mask]), rankdata(r_v[mask]))[0, 1]
        if not np.isnan(ic):
            mkt = market_ret.get(date, 0)
            ic_by_date.append({"date": str(date), "ic": float(ic), "market_return": float(mkt)})

    if not ic_by_date:
        return {"status": "empty", "message": "No IC data available"}

    # Classify regimes by market return percentiles
    market_returns = [d["market_return"] for d in ic_by_date]
    p25 = np.percentile(market_returns, 25)
    p75 = np.percentile(market_returns, 75)

    regimes = {"bull": [], "bear": [], "neutral": []}
    for d in ic_by_date:
        mr = d["market_return"]
        ic = d["ic"]
        if mr > p75:
            regimes["bull"].append(ic)
        elif mr < p25:
            regimes["bear"].append(ic)
        else:
            regimes["neutral"].append(ic)

    def regime_stats(ics):
        if not ics:
            return {"n_days": 0, "ic_mean": 0, "ic_std": 0, "ic_ir": 0, "ic_positive_ratio": 0}
        arr = np.array(ics)
        return {
            "n_days": len(arr),
            "ic_mean": round(float(np.mean(arr)), 4),
            "ic_std": round(float(np.std(arr)), 4),
            "ic_ir": round(float(np.mean(arr) / (np.std(arr) + 1e-8)), 3),
            "ic_positive_ratio": round(float(np.mean(arr > 0)), 3),
        }

    return {
        "factor_name": factor_name,
        "n_total_dates": len(ic_by_date),
        "thresholds": {"bull_pct": round(p75 * 100, 2), "bear_pct": round(p25 * 100, 2)},
        "bull": regime_stats(regimes["bull"]),
        "bear": regime_stats(regimes["bear"]),
        "neutral": regime_stats(regimes["neutral"]),
    }


# ── Factor Monitoring ──────────────────────────────────────────────────

@router.post("/monitoring/check")
def check_factor_health(
    factor_name: str,
    stock_pool: str = "",
    lookback: int = 60,
):
    """Check factor health: recent IC vs historical IC, detect drift."""
    from backend.core.db import query, execute

    # Get historical IC
    ic_rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    if not ic_rows:
        return {"status": "unknown", "message": "No IC data available", "factor_name": factor_name}

    ic_values = [float(r["ic_value"]) for r in ic_rows]
    ic_dates = [str(r["date"]) for r in ic_rows]

    historical_ic = float(np.mean(ic_values))
    historical_std = float(np.std(ic_values))

    # Recent IC
    recent = ic_values[-lookback:] if len(ic_values) > lookback else ic_values
    recent_ic = float(np.mean(recent))

    # Drift detection
    ic_drift = recent_ic - historical_ic
    ic_drift_pct = abs(ic_drift) / (abs(historical_ic) + 1e-8)
    sign_flip = (historical_ic > 0 and recent_ic < 0) or (historical_ic < 0 and recent_ic > 0)

    # Status
    if ic_drift_pct > 1.0 or sign_flip:
        status = "critical"
    elif ic_drift_pct > 0.5:
        status = "warning"
    else:
        status = "healthy"

    # Alerts
    alerts = []
    if sign_flip:
        alerts.append(f"Sign flip detected: IC changed from {historical_ic:.4f} to {recent_ic:.4f}")
    if ic_drift_pct > 1.0:
        alerts.append(f"IC drift > 100%: {ic_drift:.4f} ({ic_drift_pct:.0%})")
    elif ic_drift_pct > 0.5:
        alerts.append(f"IC drift > 50%: {ic_drift:.4f} ({ic_drift_pct:.0%})")

    # Store in monitoring log
    try:
        execute(
            "INSERT INTO factor_monitoring_log (factor_name, stock_pool, recent_ic_mean, historical_ic_mean, ic_drift, status, alerts) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (factor_name, stock_pool, recent_ic, historical_ic, ic_drift, status, json.dumps(alerts)),
        )
    except Exception as e:
        logger.debug(f"Monitoring log insert failed: {e}")

    # Send notification for warning/critical
    if status in ("warning", "critical"):
        try:
            from backend.factors.routes_notifications import notify_monitoring_alert
            notify_monitoring_alert(factor_name, status, ic_drift)
        except Exception:
            pass

    return {
        "factor_name": factor_name,
        "status": status,
        "historical_ic_mean": round(historical_ic, 4),
        "historical_ic_std": round(historical_std, 4),
        "recent_ic_mean": round(recent_ic, 4),
        "ic_drift": round(ic_drift, 4),
        "ic_drift_pct": round(ic_drift_pct, 3),
        "sign_flip": sign_flip,
        "lookback_days": len(recent),
        "total_dates": len(ic_values),
        "alerts": alerts,
    }


def _check_one_factor(factor_name: str, stock_pool: str = "", lookback: int = 60) -> dict:
    """Internal: check health for one factor without response overhead."""
    from backend.core.db import query, execute

    ic_rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    if not ic_rows:
        return {"factor_name": factor_name, "status": "unknown"}

    ic_values = [float(r["ic_value"]) for r in ic_rows]
    historical_ic = float(np.mean(ic_values))
    recent = ic_values[-lookback:] if len(ic_values) > lookback else ic_values
    recent_ic = float(np.mean(recent))

    ic_drift = recent_ic - historical_ic
    ic_drift_pct = abs(ic_drift) / (abs(historical_ic) + 1e-8)
    sign_flip = (historical_ic > 0 and recent_ic < 0) or (historical_ic < 0 and recent_ic > 0)

    if ic_drift_pct > 1.0 or sign_flip:
        status = "critical"
    elif ic_drift_pct > 0.5:
        status = "warning"
    else:
        status = "healthy"

    alerts = []
    if sign_flip:
        alerts.append(f"Sign flip: {historical_ic:.4f} → {recent_ic:.4f}")
    if ic_drift_pct > 0.5:
        alerts.append(f"IC drift {ic_drift_pct:.0%}: {ic_drift:.4f}")

    try:
        execute(
            "INSERT INTO factor_monitoring_log (factor_name, stock_pool, recent_ic_mean, historical_ic_mean, ic_drift, status, alerts) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (factor_name, stock_pool, recent_ic, historical_ic, ic_drift, status, json.dumps(alerts)),
        )
    except Exception:
        pass

    # Send notification for warning/critical
    if status in ("warning", "critical"):
        try:
            from backend.factors.routes_notifications import notify_monitoring_alert
            notify_monitoring_alert(factor_name, status, ic_drift)
        except Exception:
            pass

    return {"factor_name": factor_name, "status": status, "ic_drift": round(ic_drift, 4), "alerts": alerts}


@router.post("/monitoring/check-all")
def check_all_factors_health(
    stock_pool: str = "",
    lookback: int = 60,
):
    """Batch health check for all factors with IC data."""
    from backend.core.db import query

    ic_rows = query(
        "SELECT DISTINCT factor_name FROM factor_ic_timeseries WHERE stock_pool = %s",
        (stock_pool,),
    )
    if not ic_rows:
        return {"checked": 0, "results": []}

    factor_names = [r["factor_name"] for r in ic_rows]
    results = []
    checked = 0
    for fname in factor_names:
        try:
            r = _check_one_factor(fname, stock_pool, lookback)
            results.append(r)
            checked += 1
        except Exception as e:
            results.append({"factor_name": fname, "status": "error", "error": str(e)})

    summary = {"healthy": 0, "warning": 0, "critical": 0, "unknown": 0, "error": 0}
    for r in results:
        s = r.get("status", "unknown")
        if s in summary:
            summary[s] += 1

    # Auto-advance workflow stage: deployed → monitoring (for healthy factors)
    if results:
        try:
            from backend.core.db import execute
            healthy_names = [r["factor_name"] for r in results if r.get("status") == "healthy"]
            if healthy_names:
                execute(
                    "UPDATE factor_registry SET workflow_stage = 'monitoring' WHERE workflow_stage = 'deployed' AND factor_name = ANY(%s)",
                    (healthy_names,),
                )
        except Exception:
            logger.debug("Workflow stage auto-advance failed", exc_info=True)

    return {"checked": checked, "total": len(factor_names), "summary": summary, "results": results}


@router.get("/monitoring")
def list_monitored_factors(
    stock_pool: str = "",
    limit: int = 100,
):
    """List all factors with their latest health check status."""
    from backend.core.db import query

    # Get latest monitoring log per factor
    rows = query(
        """SELECT DISTINCT ON (factor_name) factor_name, check_date, recent_ic_mean,
           historical_ic_mean, ic_drift, status, alerts
           FROM factor_monitoring_log
           WHERE stock_pool = %s
           ORDER BY factor_name, check_date DESC
           LIMIT %s""",
        (stock_pool, limit),
    )

    results = []
    for r in (rows or []):
        results.append({
            "factor_name": r["factor_name"],
            "check_date": str(r["check_date"]) if r["check_date"] else None,
            "status": r["status"],
            "recent_ic_mean": round(float(r["recent_ic_mean"]), 4) if r["recent_ic_mean"] else None,
            "historical_ic_mean": round(float(r["historical_ic_mean"]), 4) if r["historical_ic_mean"] else None,
            "ic_drift": round(float(r["ic_drift"]), 4) if r["ic_drift"] else None,
            "alerts": json.loads(r["alerts"]) if isinstance(r["alerts"], str) else (r["alerts"] or []),
        })

    # Also include factors without monitoring logs but with IC data
    ic_rows = query(
        "SELECT DISTINCT factor_name FROM factor_ic_timeseries WHERE stock_pool = %s ORDER BY factor_name LIMIT %s",
        (stock_pool, limit),
    )
    monitored_names = {r["factor_name"] for r in results}
    for r in (ic_rows or []):
        if r["factor_name"] not in monitored_names:
            results.append({
                "factor_name": r["factor_name"],
                "check_date": None,
                "status": "not_checked",
                "recent_ic_mean": None,
                "historical_ic_mean": None,
                "ic_drift": None,
                "alerts": [],
            })

    return {"factors": results, "total": len(results)}


# ── Stress Test ────────────────────────────────────────────────────────

@router.post("/stress-test")
def run_stress_test(
    factor_name: str,
    stock_pool: str = "",
    start_date: str = "",
    end_date: str = "",
):
    """Test factor performance under stress scenarios."""
    from backend.core.db import query
    from scipy.stats import rankdata

    # Load data
    where = "WHERE factor_name = %s"
    params: list = [factor_name]
    if start_date:
        where += " AND date >= %s"; params.append(start_date)
    if end_date:
        where += " AND date <= %s"; params.append(end_date)

    f_rows = query(
        f"SELECT instrument, date, factor_value FROM factor_values {where} ORDER BY date",
        tuple(params),
    )
    if not f_rows:
        raise HTTPException(status_code=404, detail="Factor data not found")

    f_df = pd.DataFrame(f_rows)
    f_df["date"] = pd.to_datetime(f_df["date"])

    symbols = sorted(f_df["instrument"].unique().tolist())
    sym_placeholder = ",".join(["%s"] * len(symbols)) if symbols else ""
    bar_where = f"WHERE symbol IN ({sym_placeholder})" if symbols else "WHERE 1=1"
    bar_params = list(symbols) if symbols else []

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {bar_where} ORDER BY date, symbol",
        tuple(bar_params),
    )
    if not bar_rows:
        raise HTTPException(status_code=400, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    bar_df = bar_df.dropna(subset=["forward_return"])

    f_pivot = f_df.pivot_table(index="date", columns="instrument", values="factor_value")
    f_pivot.index = pd.to_datetime(f_pivot.index)
    ret_pivot = bar_df.pivot_table(index="date", columns="symbol", values="forward_return")
    ret_pivot.index = pd.to_datetime(ret_pivot.index)

    common_dates = sorted(set(f_pivot.index) & set(ret_pivot.index))

    # Define stress scenarios
    scenarios = [
        {"name": "market_crash", "desc": "Market drop > 3%", "market_threshold": -0.03},
        {"name": "extreme_rally", "desc": "Market surge > 3%", "market_threshold": 0.03},
        {"name": "high_volatility", "desc": "Market vol > 2.5%", "vol_threshold": 0.025},
        {"name": "low_liquidity", "desc": "Bottom 10% volume days", "volume_percentile": 10},
    ]

    results = {}
    for scenario in scenarios:
        # Identify stress dates
        market_ret = bar_df.groupby("date")["close"].apply(
            lambda x: (x.pct_change().shift(-1)).mean() if len(x) > 1 else 0
        )
        market_vol = bar_df.groupby("date")["close"].apply(
            lambda x: x.pct_change().std() if len(x) > 1 else 0
        )
        total_vol = bar_df.groupby("date")["volume"].sum()

        stress_dates = []
        for date in common_dates:
            mr = market_ret.get(date, 0)
            mv = market_vol.get(date, 0)
            vol = total_vol.get(date, 0)

            is_stress = False
            if "market_threshold" in scenario and mr < scenario["market_threshold"]:
                is_stress = True
            if "market_threshold" in scenario and mr > scenario["market_threshold"] and scenario["name"] == "extreme_rally":
                is_stress = True
            if "vol_threshold" in scenario and mv > scenario["vol_threshold"]:
                is_stress = True

            if is_stress:
                stress_dates.append(date)

        if not stress_dates:
            results[scenario["name"]] = {
                "description": scenario["desc"],
                "n_dates": 0,
                "ic_mean": None, "ic_ir": None, "ic_positive_ratio": None,
                "message": "No stress dates found",
            }
            continue

        # Compute IC during stress
        ic_values = []
        for date in stress_dates:
            try:
                fac = f_pivot.loc[date].dropna()
                ret = ret_pivot.loc[date].dropna()
            except KeyError:
                continue
            common = fac.index.intersection(ret.index)
            if len(common) < 5:
                continue
            f_v = fac.loc[common].values.astype(float)
            r_v = ret.loc[common].values.astype(float)
            mask = ~np.isnan(f_v) & ~np.isnan(r_v)
            if mask.sum() < 5:
                continue
            ic = np.corrcoef(rankdata(f_v[mask]), rankdata(r_v[mask]))[0, 1]
            if not np.isnan(ic):
                ic_values.append(float(ic))

        if ic_values:
            arr = np.array(ic_values)
            results[scenario["name"]] = {
                "description": scenario["desc"],
                "n_dates": len(arr),
                "ic_mean": round(float(np.mean(arr)), 4),
                "ic_std": round(float(np.std(arr)), 4),
                "ic_ir": round(float(np.mean(arr) / (np.std(arr) + 1e-8)), 3),
                "ic_positive_ratio": round(float(np.mean(arr > 0)), 3),
            }
        else:
            results[scenario["name"]] = {
                "description": scenario["desc"],
                "n_dates": 0,
                "ic_mean": None, "ic_ir": None, "ic_positive_ratio": None,
            }

    return {"factor_name": factor_name, "scenarios": results}


# ── Portfolio Weight Optimizer ─────────────────────────────────────────

@router.post("/portfolio/optimize")
def optimize_portfolio_weights(
    factors: list[str],
    stock_pool: str = "",
    method: str = "mvo",  # mvo | risk_parity | ic_weight | ir_weight | equal_weight
    start_date: str = "",
    end_date: str = "",
    risk_aversion: float = 3.0,
    max_weight: float = 0.5,
):
    """Optimize factor combination weights using various methods.

    Methods:
    - equal_weight: Simple equal allocation
    - ic_weight: Proportional to |IC|
    - ir_weight: Proportional to |IR|
    - mvo: Mean-Variance Optimization (Markowitz)
    - risk_parity: Equal risk contribution
    """
    from backend.core.db import query
    from backend.factors.combiner import optimize_weights as _optimize

    if not factors:
        raise HTTPException(status_code=400, detail="At least one factor required")
    if len(factors) > 20:
        raise HTTPException(status_code=400, detail="Maximum 20 factors")

    # Load factor returns (long-short returns)
    all_symbols = None
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            syms = pool_rows[0].get("symbols")
            if isinstance(syms, str):
                try: syms = json.loads(syms)
                except Exception: syms = []
            if isinstance(syms, list) and syms:
                all_symbols = syms[:500]

    # Load bar data
    bar_where = "WHERE 1=1"
    bar_params: list = []
    if all_symbols:
        bar_where += " AND symbol = ANY(%s)"
        bar_params.append(all_symbols)
    if start_date:
        bar_where += " AND date >= %s"; bar_params.append(start_date)
    if end_date:
        bar_where += " AND date <= %s"; bar_params.append(end_date)

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {bar_where} ORDER BY date, symbol",
        tuple(bar_params),
    )
    if not bar_rows:
        raise HTTPException(status_code=400, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    bar_df = bar_df.dropna(subset=["forward_return"])

    ret_pivot = bar_df.pivot_table(index="date", columns="symbol", values="forward_return")
    ret_pivot.index = pd.to_datetime(ret_pivot.index)
    ret_pivot = ret_pivot.sort_index()

    # Load factor values and compute long-short returns
    factor_returns = {}
    for fname in factors:
        f_where = "WHERE factor_name = %s"
        f_params: list = [fname]
        if all_symbols:
            sym_list = sorted(set(bar_df["symbol"].tolist()))
            if sym_list:
                f_where += f" AND instrument IN ({','.join(['%s'] * len(sym_list))})"
                f_params.extend(sym_list)
        if start_date:
            f_where += " AND date >= %s"; f_params.append(start_date)
        if end_date:
            f_where += " AND date <= %s"; f_params.append(end_date)

        f_rows = query(
            f"SELECT instrument, date, factor_value FROM factor_values {f_where}",
            tuple(f_params),
        )
        if not f_rows:
            continue

        f_df = pd.DataFrame(f_rows)
        f_df["date"] = pd.to_datetime(f_df["date"])
        f_pivot = f_df.pivot_table(index="date", columns="instrument", values="factor_value")
        f_pivot.index = pd.to_datetime(f_pivot.index)
        f_pivot = f_pivot.reindex(index=ret_pivot.index, columns=ret_pivot.columns)

        # Long-short return: top 20% - bottom 20%
        f_ranked = f_pivot.rank(axis=1, pct=True)
        top_mask = f_ranked >= 0.8
        bottom_mask = f_ranked <= 0.2
        top_ret = (ret_pivot * top_mask).sum(axis=1) / top_mask.sum(axis=1).replace(0, np.nan)
        bottom_ret = (ret_pivot * bottom_mask).sum(axis=1) / bottom_mask.sum(axis=1).replace(0, np.nan)
        ls_ret = top_ret - bottom_ret
        ls_ret = ls_ret.dropna()

        if len(ls_ret) > 20:
            factor_returns[fname] = ls_ret

    if not factor_returns:
        raise HTTPException(status_code=400, detail="No factor return data available")

    # Convert to DataFrame
    fr_df = pd.DataFrame(factor_returns)
    fr_df = fr_df.dropna()

    # Optimize
    weights = _optimize(fr_df, method=method, risk_aversion=risk_aversion, max_weight=max_weight)

    # Compute portfolio metrics
    port_ret = (fr_df * pd.Series(weights)).sum(axis=1)
    total_return = float(np.prod(1 + port_ret) - 1)
    ann_return = float((1 + total_return) ** (252 / len(port_ret)) - 1)
    ann_vol = float(port_ret.std() * np.sqrt(252))
    sharpe = ann_return / (ann_vol + 1e-8)

    # Per-factor stats
    factor_stats = {}
    for fname in factors:
        if fname in fr_df.columns:
            f_ret = fr_df[fname]
            factor_stats[fname] = {
                "mean_return": round(float(f_ret.mean()), 6),
                "volatility": round(float(f_ret.std()), 6),
                "sharpe": round(float(f_ret.mean() / (f_ret.std() + 1e-8)), 3),
                "max_drawdown": round(float((np.cumprod(1 + f_ret) / np.maximum.accumulate(np.cumprod(1 + f_ret)) - 1).min()), 4),
            }

    return {
        "method": method,
        "n_factors": len(weights),
        "n_periods": len(port_ret),
        "weights": weights,
        "portfolio_metrics": {
            "total_return": round(total_return, 4),
            "annual_return": round(ann_return, 4),
            "annual_volatility": round(ann_vol, 4),
            "sharpe_ratio": round(sharpe, 3),
        },
        "factor_stats": factor_stats,
    }


# ── Industry-Neutral IC ──────────────────────────────────────────────────

@router.get("/industry-ic")
def industry_neutral_ic(
    factor_name: str,
    stock_pool: str = "",
    start_date: str = "",
    end_date: str = "",
):
    """Compute industry-neutral IC — removes industry allocation effect.

    Returns the IC of factor values after demeaning within each industry,
    allowing evaluation of stock-picking skill vs industry beta.
    """
    from backend.core.db import query
    from backend.factors.industry_ic import (
        compute_industry_neutral_ic, get_industry_map,
    )
    import json

    # Load factor values
    where = "WHERE factor_name = %s"
    params: list = [factor_name]
    if start_date:
        where += " AND date >= %s"; params.append(start_date)
    if end_date:
        where += " AND date <= %s"; params.append(end_date)

    f_rows = query(
        f"SELECT instrument, date, factor_value FROM factor_values {where} ORDER BY date",
        tuple(params),
    )
    if not f_rows:
        raise HTTPException(status_code=404, detail="Factor data not found")

    f_df = pd.DataFrame(f_rows)
    f_df["date"] = pd.to_datetime(f_df["date"])
    f_pivot = f_df.pivot_table(index="date", columns="instrument", values="factor_value")
    f_pivot.index = pd.to_datetime(f_pivot.index)

    # Load forward returns
    symbols = sorted(f_df["instrument"].unique().tolist())
    bar_where = "WHERE 1=1"
    bar_params: list = []
    if symbols:
        bar_where = f"WHERE symbol IN ({','.join(['%s'] * len(symbols))})"
        bar_params = list(symbols)
    if start_date:
        bar_where += " AND date >= %s"; bar_params.append(start_date)
    if end_date:
        bar_where += " AND date <= %s"; bar_params.append(end_date)

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {bar_where} ORDER BY date, symbol",
        tuple(bar_params),
    )
    if not bar_rows:
        raise HTTPException(status_code=400, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    bar_df = bar_df.dropna(subset=["forward_return"])
    ret_pivot = bar_df.pivot_table(index="date", columns="symbol", values="forward_return")
    ret_pivot.index = pd.to_datetime(ret_pivot.index)

    # Get industry map
    industry_map = get_industry_map(symbols)
    if not industry_map:
        return {
            "factor_name": factor_name,
            "neutral_ic": 0,
            "raw_ic": 0,
            "warning": "No industry data available. Store industry info in fundamental_stock_info.",
            "industry_attribution": [],
        }

    result = compute_industry_neutral_ic(f_pivot, ret_pivot, industry_map)
    return {**result, "factor_name": factor_name}


@router.get("/industry-ic-breakdown")
def industry_ic_breakdown(
    factor_name: str,
    stock_pool: str = "",
    start_date: str = "",
    end_date: str = "",
):
    """IC breakdown by industry — shows which industries contribute most."""
    from backend.core.db import query
    from backend.factors.industry_ic import (
        compute_industry_ic_breakdown, get_industry_map,
    )
    import json

    # Same data loading as above
    where = "WHERE factor_name = %s"
    params: list = [factor_name]
    if start_date:
        where += " AND date >= %s"; params.append(start_date)
    if end_date:
        where += " AND date <= %s"; params.append(end_date)

    f_rows = query(
        f"SELECT instrument, date, factor_value FROM factor_values {where}",
        tuple(params),
    )
    if not f_rows:
        raise HTTPException(status_code=404, detail="Factor data not found")

    f_df = pd.DataFrame(f_rows)
    f_df["date"] = pd.to_datetime(f_df["date"])
    f_pivot = f_df.pivot_table(index="date", columns="instrument", values="factor_value")
    f_pivot.index = pd.to_datetime(f_pivot.index)

    symbols = sorted(f_df["instrument"].unique().tolist())
    sym_ph = ",".join(["%s"] * len(symbols)) if symbols else ""
    bar_where = f"WHERE symbol IN ({sym_ph})" if symbols else "WHERE 1=1"
    bar_params = list(symbols) if symbols else []
    if start_date:
        bar_where += " AND date >= %s"; bar_params.append(start_date)
    if end_date:
        bar_where += " AND date <= %s"; bar_params.append(end_date)

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {bar_where} ORDER BY date, symbol",
        tuple(bar_params),
    )
    if not bar_rows:
        raise HTTPException(status_code=400, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    ret_pivot = bar_df.pivot_table(index="date", columns="symbol", values="forward_return")
    ret_pivot.index = pd.to_datetime(ret_pivot.index)

    industry_map = get_industry_map(symbols)
    result = compute_industry_ic_breakdown(f_pivot, ret_pivot, industry_map)
    return {**result, "factor_name": factor_name}


# ── Factor Exposure (Barra-style) ────────────────────────────────────────

@router.post("/factor-exposure")
def compute_factor_exposure(
    factors: list[str],
    stock_pool: str = "",
    start_date: str = "",
    end_date: str = "",
):
    """Compute Barra-style factor exposures.

    Runs cross-sectional regressions of returns against style factors
    to estimate each factor's average exposure and statistical significance.
    """
    from backend.core.db import query
    from backend.factors.factor_exposure import compute_barra_exposures
    import json

    # Resolve stock pool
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
                symbols = syms[:500]

    # Load bar data for returns
    bar_where = "WHERE 1=1"
    bar_params: list = []
    if symbols:
        bar_where += " AND symbol = ANY(%s)"; bar_params.append(symbols)
    if start_date:
        bar_where += " AND date >= %s"; bar_params.append(start_date)
    if end_date:
        bar_where += " AND date <= %s"; bar_params.append(end_date)

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {bar_where} ORDER BY symbol, date",
        tuple(bar_params),
    )
    if not bar_rows:
        raise HTTPException(status_code=400, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    bar_df = bar_df.dropna(subset=["forward_return"])
    returns_pivot = bar_df.pivot_table(index="date", columns="symbol", values="forward_return")
    returns_pivot.index = pd.to_datetime(returns_pivot.index)

    # Load factor values
    factor_pivots = {}
    all_symbols = sorted(returns_pivot.columns.tolist())
    for fname in factors:
        sym_ph = ",".join(["%s"] * len(all_symbols)) if all_symbols else ""
        f_where = "WHERE factor_name = %s"
        f_params: list = [fname]
        if all_symbols:
            f_where += f" AND instrument IN ({sym_ph})"
            f_params.extend(all_symbols)
        if start_date:
            f_where += " AND date >= %s"; f_params.append(start_date)
        if end_date:
            f_where += " AND date <= %s"; f_params.append(end_date)

        f_rows = query(
            f"SELECT instrument, date, factor_value FROM factor_values {f_where}",
            tuple(f_params),
        )
        if not f_rows:
            continue

        f_df = pd.DataFrame(f_rows)
        f_df["date"] = pd.to_datetime(f_df["date"])
        f_pivot = f_df.pivot_table(index="date", columns="instrument", values="factor_value")
        f_pivot.index = pd.to_datetime(f_pivot.index)
        f_pivot = f_pivot.reindex(index=returns_pivot.index, columns=returns_pivot.columns)

        if len(f_pivot) >= 10:
            factor_pivots[fname] = f_pivot

    result = compute_barra_exposures(returns_pivot, factor_pivots)
    return result


# ── Multiple Testing Correction ──────────────────────────────────────────

@router.post("/multiple-testing")
def apply_multiple_testing_correction(
    p_values: list[float],
    method: str = "bh",  # bh | bonferroni | holm
    alpha: float = 0.05,
):
    """Apply multiple testing correction to a list of p-values.

    When testing hundreds of factor candidates, naive p-value thresholds
    produce too many false discoveries. This endpoint applies:

    - `bh`: Benjamini-Hochberg FDR correction (default)
    - `bonferroni`: Bonferroni FWER correction (conservative)
    - `holm`: Holm-Bonferroni step-down (more powerful than Bonferroni)

    Returns adjusted p-values (q-values) and significance flags.
    """
    from backend.factors.multiple_testing import (
        benjamini_hochberg, bonferroni, holm_bonferroni, compute_q_values,
    )

    if not p_values:
        return {"corrected": [], "q_values": [], "n_significant": 0, "total": 0}

    if method == "bh":
        significant = benjamini_hochberg(p_values, alpha=alpha)
        q_values = compute_q_values(p_values)
    elif method == "bonferroni":
        significant = bonferroni(p_values, alpha=alpha)
        q_values = [min(p * len(p_values), 1.0) for p in p_values]
    elif method == "holm":
        significant = holm_bonferroni(p_values, alpha=alpha)
        q_values = compute_q_values(p_values)
    else:
        raise HTTPException(status_code=400, detail=f"Unknown method: {method}")

    return {
        "method": method,
        "alpha": alpha,
        "total": len(p_values),
        "n_significant": sum(1 for s in significant if s),
        "significant": significant,
        "q_values": [round(q, 6) for q in q_values],
        "raw_p_values": [round(p, 6) for p in p_values],
    }


# ── Factor Knowledge Graph ──────────────────────────────────────────────


# ── Monitoring Schedule & Alerts ─────────────────────────────────────────

@router.post("/monitoring/schedule")
def schedule_monitoring(
    frequency: str = "daily",      # daily | weekly
    time_utc: str = "02:00",
    stock_pool: str = "",
    lookback: int = 60,
    alert_threshold: str = "warning",  # warning | critical
):
    """Schedule automatic factor health checks.

    Creates a monitoring job that runs at the specified frequency,
    checks all factors with IC data, and records alerts for
    warning/critical factors.
    """
    from backend.core.db import query, transaction
    from datetime import datetime
    import json

    if frequency not in ("daily", "weekly"):
        raise HTTPException(status_code=400, detail="frequency must be 'daily' or 'weekly'")
    if alert_threshold not in ("warning", "critical"):
        raise HTTPException(status_code=400, detail="alert_threshold must be 'warning' or 'critical'")

    # Store schedule in DB
    schedule_id = f"sched-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    schedule = {
        "id": schedule_id,
        "frequency": frequency,
        "time_utc": time_utc,
        "stock_pool": stock_pool,
        "lookback": lookback,
        "alert_threshold": alert_threshold,
        "created_at": datetime.now().isoformat(),
        "active": True,
    }

    try:
        with transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO monitoring_schedules (id, frequency, time_utc, stock_pool, lookback, alert_threshold, created_at, active) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (id) DO UPDATE SET frequency=%s, time_utc=%s, stock_pool=%s, lookback=%s, alert_threshold=%s, active=%s",
                (schedule_id, frequency, time_utc, stock_pool, lookback, schedule["created_at"], True,
                 frequency, time_utc, stock_pool, lookback, alert_threshold, True),
            )
            conn.commit()
            cur.close()
    except Exception:
        # Table may not exist yet — create it
        try:
            with transaction() as conn:
                cur = conn.cursor()
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS monitoring_schedules (
                        id TEXT PRIMARY KEY,
                        frequency TEXT DEFAULT 'daily',
                        time_utc TEXT DEFAULT '02:00',
                        stock_pool TEXT DEFAULT '',
                        lookback INTEGER DEFAULT 60,
                        alert_threshold TEXT DEFAULT 'warning',
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        active BOOLEAN DEFAULT TRUE
                    )
                """)
                cur.execute(
                    "INSERT INTO monitoring_schedules (id, frequency, time_utc, stock_pool, lookback, alert_threshold, active) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (schedule_id, frequency, time_utc, stock_pool, lookback, alert_threshold, True),
                )
                conn.commit()
                cur.close()
        except Exception as e:
            logger.warning(f"Could not create monitoring schedule: {e}")

    # Also run an immediate check
    try:
        check_all_factors_health(stock_pool, lookback)
    except Exception:
        pass

    return {"status": "scheduled", "schedule": schedule, "message": f"Monitoring scheduled: {frequency} at {time_utc} UTC"}


@router.get("/monitoring/schedules")
def list_monitoring_schedules():
    """List all monitoring schedules."""
    from backend.core.db import query

    try:
        rows = query("SELECT * FROM monitoring_schedules ORDER BY created_at DESC")
        return {"schedules": rows or []}
    except Exception:
        return {"schedules": []}


@router.delete("/monitoring/schedules/{schedule_id}")
def delete_monitoring_schedule(schedule_id: str):
    """Delete a monitoring schedule."""
    from backend.core.db import execute

    try:
        execute("UPDATE monitoring_schedules SET active = FALSE WHERE id = %s", (schedule_id,))
        return {"status": "deleted", "schedule_id": schedule_id}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/monitoring/alerts/acknowledge")
def acknowledge_alert(factor_name: str, alert_type: str = ""):
    """Acknowledge a factor alert — marks it as reviewed."""
    from backend.core.db import execute, query
    from datetime import datetime

    try:
        where = "WHERE factor_name = %s AND acknowledged = FALSE"
        params: list = [factor_name]
        if alert_type:
            where += " AND alert_type = %s"
            params.append(alert_type)

        execute(
            f"UPDATE factor_alerts SET acknowledged = TRUE, acknowledged_at = NOW() {where}",
            tuple(params),
        )
        return {"status": "acknowledged", "factor_name": factor_name}
    except Exception:
        # Table may not exist
        return {"status": "ok", "note": "Alerts table not yet created"}


@router.get("/monitoring/alerts")
def list_monitoring_alerts(
    stock_pool: str = "",
    status: str = "",  # all | active | acknowledged
    limit: int = 50,
):
    """List factor alerts."""
    from backend.core.db import query

    where = "WHERE 1=1"
    params: list = []
    if stock_pool:
        where += " AND stock_pool = %s"
        params.append(stock_pool)
    if status == "active":
        where += " AND acknowledged = FALSE"
    elif status == "acknowledged":
        where += " AND acknowledged = TRUE"

    try:
        rows = query(
            f"SELECT * FROM factor_alerts {where} ORDER BY created_at DESC LIMIT %s",
            tuple(params) + (limit,),
        )
        return {"alerts": rows or []}
    except Exception:
        return {"alerts": []}
