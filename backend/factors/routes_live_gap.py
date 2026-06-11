"""Live vs Backtest Gap Analysis — compare live trading results with backtest expectations.

This endpoint helps researchers identify whether a factor's live performance
matches its backtest results, flagging potential overfitting.
"""

import json
import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/live-backtest-gap")
def live_backtest_gap(
    factor_name: str,
    stock_pool: str = "",
    lookback_days: int = 90,
):
    """Compare factor's live trading returns vs backtest expectations.

    Returns:
        - backtest_ic: Expected IC from backtest
        - live_ic: Actual IC from live trading
        - gap: Difference (live - backtest)
        - gap_pct: Percentage degradation
        - status: 'ok', 'warning', or 'critical'
        - analysis: Human-readable explanation
    """
    from backend.core.db import query

    # Get backtest IC from cache
    backtest_rows = query(
        "SELECT ic_mean, ic_ir, computed_at FROM factor_ic_metrics "
        "WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not backtest_rows:
        raise HTTPException(status_code=404, detail=f"No backtest data for {factor_name}")

    backtest_ic = float(backtest_rows[0]["ic_mean"])
    backtest_ir = float(backtest_rows[0]["ic_ir"])

    # Get live IC from live trading results
    # Note: This assumes live results are stored in a live_factor_ic table
    # In production, this would connect to the trading terminal's results
    try:
        live_rows = query(
            "SELECT AVG(ic_value) as live_ic, COUNT(*) as n_days "
            "FROM live_factor_ic "
            "WHERE factor_name = %s AND date >= NOW() - INTERVAL '%s days'",
            (factor_name, lookback_days),
        )
        if live_rows and live_rows[0]["live_ic"]:
            live_ic = float(live_rows[0]["live_ic"])
            n_live_days = int(live_rows[0]["n_days"])
        else:
            live_ic = None
            n_live_days = 0
    except Exception:
        live_ic = None
        n_live_days = 0

    # Calculate gap
    if live_ic is not None:
        gap = live_ic - backtest_ic
        gap_pct = abs(gap) / (abs(backtest_ic) + 1e-8)

        # Determine status
        if gap_pct > 1.0 or (backtest_ic > 0 and live_ic < 0):
            status = "critical"
        elif gap_pct > 0.5:
            status = "warning"
        else:
            status = "ok"

        analysis = _generate_analysis(factor_name, backtest_ic, live_ic, gap, gap_pct, status)
    else:
        gap = None
        gap_pct = None
        status = "no_live_data"
        analysis = f"No live trading data for {factor_name} in the last {lookback_days} days."

    return {
        "factor_name": factor_name,
        "stock_pool": stock_pool or "all",
        "lookback_days": lookback_days,
        "backtest_ic": round(backtest_ic, 4),
        "backtest_ir": round(backtest_ir, 2),
        "live_ic": round(live_ic, 4) if live_ic is not None else None,
        "n_live_days": n_live_days,
        "gap": round(gap, 4) if gap is not None else None,
        "gap_pct": round(gap_pct, 3) if gap_pct is not None else None,
        "status": status,
        "analysis": analysis,
        "timestamp": datetime.now().isoformat(),
    }


def _generate_analysis(factor_name, backtest_ic, live_ic, gap, gap_pct, status):
    """Generate human-readable analysis of the gap."""
    if status == "critical":
        if backtest_ic > 0 and live_ic < 0:
            return (f"🚨 CRITICAL: {factor_name} IC flipped sign! "
                    f"Backtest IC={backtest_ic:.4f}, Live IC={live_ic:.4f}. "
                    f"Factor may be overfit or market regime has changed.")
        else:
            return (f"🚨 CRITICAL: {factor_name} live IC degraded {gap_pct:.0%} from backtest. "
                    f"Backtest IC={backtest_ic:.4f}, Live IC={live_ic:.4f}. "
                    f"Consider removing from production.")
    elif status == "warning":
        return (f"⚠️ WARNING: {factor_name} live IC degraded {gap_pct:.0%} from backtest. "
                f"Backtest IC={backtest_ic:.4f}, Live IC={live_ic:.4f}. "
                f"Monitor closely.")
    else:
        return (f"✅ OK: {factor_name} live IC ({live_ic:.4f}) is within "
                f"expected range of backtest IC ({backtest_ic:.4f}).")


@router.get("/live-backtest-gap/all")
def live_backtest_gap_all(
    stock_pool: str = "",
    lookback_days: int = 90,
):
    """Gap analysis for all factors with live data."""
    from backend.core.db import query

    # Get all factors with live data
    try:
        factors_rows = query(
            "SELECT DISTINCT factor_name FROM live_factor_ic "
            "WHERE date >= NOW() - INTERVAL '%s days'",
            (lookback_days,),
        )
        factor_names = [r["factor_name"] for r in (factors_rows or [])]
    except Exception:
        return {"factors": [], "total": 0}

    results = []
    for fname in factor_names[:50]:  # Limit to 50
        try:
            result = live_backtest_gap(fname, stock_pool, lookback_days)
            results.append(result)
        except Exception:
            pass

    # Sort by gap (worst first)
    results.sort(key=lambda x: -abs(x.get("gap_pct") or 0))

    return {
        "factors": results,
        "total": len(results),
        "critical": sum(1 for r in results if r["status"] == "critical"),
        "warning": sum(1 for r in results if r["status"] == "warning"),
        "ok": sum(1 for r in results if r["status"] == "ok"),
    }
