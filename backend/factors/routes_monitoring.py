"""Factor monitoring routes — drift checks, alerts, schedules."""

import contextlib
import logging
from statistics import pstdev

from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Factor Monitoring ──────────────────────────────────────────────────

_STATUS_RANK = {"healthy": 0, "warning": 1, "critical": 2}


def _grade_health(ic_values: list[float], window: int) -> dict:
    """Shared drift/status grading over a stored IC series.

    Both /monitoring/check and /monitoring/overview call this, so the
    thresholds and sign-flip rule can never drift apart.
    """
    hist = sum(ic_values) / len(ic_values)
    recent = ic_values[-window:] if len(ic_values) > window else ic_values
    recent_mean = sum(recent) / len(recent)
    recent_std = pstdev(recent) if len(recent) > 1 else 0.0

    drift = recent_mean - hist
    drift_pct = abs(drift) / (abs(hist) + 1e-8)
    sign_flip = (hist > 0 and recent_mean < 0) or (hist < 0 and recent_mean > 0)
    hist_abs = abs(hist)
    recent_abs = abs(recent_mean)
    improving = not sign_flip and recent_abs > hist_abs

    if recent_abs < 0.005:
        status, reason = "warning", "weak_ic"
    elif sign_flip and recent_mean > 0:
        status, reason = "warning", "sign_flip_positive"
    elif sign_flip and recent_abs < hist_abs * 0.5:
        status, reason = "critical", "sign_flip_negative"
    elif sign_flip:
        status, reason = "warning", "sign_flip_negative"
    elif improving:
        status, reason = "healthy", "improving"
    elif drift_pct > 1.0:
        status, reason = "critical", "decayed"
    elif drift_pct > 0.5:
        status, reason = "warning", "weakening"
    else:
        status, reason = "healthy", "stable"

    return {
        "historical_ic": hist,
        "recent_ic": recent_mean,
        "recent_std": recent_std,
        "icir": recent_mean / recent_std if recent_std > 1e-12 else 0.0,
        "positive_ratio": sum(1 for v in recent if v > 0) / len(recent) if recent else 0.0,
        "ic_drift": drift,
        "ic_drift_pct": drift_pct,
        "sign_flip": sign_flip,
        "status": status,
        "reason": reason,
        "n_recent": len(recent),
    }


def _load_ic_values(factor_name: str, market: str = "", universe: str = "") -> list[float]:
    from backend.core.db import query

    rows = query(
        "SELECT ic_value FROM factor_ic_timeseries "
        "WHERE factor_name = %s AND (%s = '' OR market = %s) AND (%s = '' OR universe = %s) "
        "AND ic_value IS NOT NULL ORDER BY date",
        (factor_name, market, market, universe, universe),
    )
    return [float(r["ic_value"]) for r in (rows or [])]


@router.post("/monitoring/check")
def check_factor_health(
    factor_name: str,
    market: str = "",
    universe: str = "",
    lookback: int = 60,
):
    """Check factor health: recent IC vs historical IC, detect drift."""
    from backend.core.db import execute

    ic_values = _load_ic_values(factor_name, market, universe)
    if not ic_values:
        return {"status": "unknown", "message": "No IC data available", "factor_name": factor_name}

    graded = _grade_health(ic_values, lookback)
    historical_ic = graded["historical_ic"]
    historical_std = pstdev(ic_values) if len(ic_values) > 1 else 0.0
    recent_ic = graded["recent_ic"]
    ic_drift = graded["ic_drift"]
    ic_drift_pct = graded["ic_drift_pct"]
    sign_flip = graded["sign_flip"]
    status = graded["status"]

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
            "INSERT INTO factor_monitoring_log (factor_name, market, universe, recent_ic_mean, "
            "historical_ic_mean, ic_drift, status, alerts) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (factor_name, market or "cn_a", universe, recent_ic, historical_ic, ic_drift, status, alerts),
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
        "lookback_days": graded["n_recent"],
        "total_dates": len(ic_values),
        "alerts": alerts,
    }


def _check_one_factor(factor_name: str, market: str = "", universe: str = "", lookback: int = 60) -> dict:
    """Internal: check health for one factor without response overhead."""
    from backend.core.db import execute

    ic_values = _load_ic_values(factor_name, market, universe)
    if not ic_values:
        return {"factor_name": factor_name, "status": "unknown"}

    graded = _grade_health(ic_values, lookback)
    historical_ic = graded["historical_ic"]
    recent_ic = graded["recent_ic"]
    ic_drift = graded["ic_drift"]
    ic_drift_pct = graded["ic_drift_pct"]
    status = graded["status"]

    alerts = []
    if graded["sign_flip"]:
        alerts.append(f"Sign flip: {historical_ic:.4f} → {recent_ic:.4f}")
    if ic_drift_pct > 0.5:
        alerts.append(f"IC drift {ic_drift_pct:.0%}: {ic_drift:.4f}")

    with contextlib.suppress(Exception):
        execute(
            "INSERT INTO factor_monitoring_log (factor_name, market, universe, recent_ic_mean, "
            "historical_ic_mean, ic_drift, status, alerts) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (factor_name, market or "cn_a", universe, recent_ic, historical_ic, ic_drift, status, alerts),
        )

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
    market: str = "",
    universe: str = "",
    lookback: int = 60,
):
    """Batch health check for all factors with IC data."""
    from backend.core.db import query

    ic_rows = query(
        "SELECT DISTINCT factor_name FROM factor_ic_timeseries "
        "WHERE (%s = '' OR market = %s) AND (%s = '' OR universe = %s)",
        (market, market, universe, universe),
    )
    if not ic_rows:
        return {"checked": 0, "results": []}

    factor_names = [r["factor_name"] for r in ic_rows]
    results = []
    checked = 0
    for fname in factor_names:
        try:
            r = _check_one_factor(fname, market, universe, lookback)
            results.append(r)
            checked += 1
        except Exception as e:
            results.append({"factor_name": fname, "status": "error", "error": str(e)})

    summary = {"healthy": 0, "warning": 0, "critical": 0, "unknown": 0, "error": 0}
    for r in results:
        s = r.get("status", "unknown")
        if s in summary:
            summary[s] += 1

    # Tiers are set by hand and health never moves them. A healthy reading says the
    # factor still works; whether to put it in production is a separate judgement.
    return {"checked": checked, "total": len(factor_names), "summary": summary, "results": results}


@router.get("/monitoring")
def list_monitored_factors(
    market: str = "",
    universe: str = "",
    limit: int = 100,
):
    """List all factors with their latest health check status.

    Empty ``market``/``universe`` mean "any", so the page is not silently
    empty when IC rows carry an explicit universe (e.g. ``csi300``).
    """
    from backend.core.db import query

    # Get latest monitoring log per factor
    rows = query(
        """SELECT factor_name, market, universe, check_date, recent_ic_mean,
                  historical_ic_mean, ic_drift, status, alerts
           FROM factor_monitoring_log m
           WHERE (%s = '' OR market = %s) AND (%s = '' OR universe = %s)
             AND check_date = (SELECT MAX(check_date) FROM factor_monitoring_log
                               WHERE factor_name = m.factor_name AND market = m.market
                                 AND universe = m.universe)
           ORDER BY factor_name
           LIMIT %s""",
        (market, market, universe, universe, limit),
    )

    results = []
    for r in (rows or []):
        results.append({
            "factor_name": r["factor_name"],
            "market": r["market"],
            "universe": r["universe"],
            "check_date": str(r["check_date"]) if r["check_date"] else None,
            "status": r["status"],
            "recent_ic_mean": round(float(r["recent_ic_mean"]), 4) if r["recent_ic_mean"] else None,
            "historical_ic_mean": round(float(r["historical_ic_mean"]), 4) if r["historical_ic_mean"] else None,
            "ic_drift": round(float(r["ic_drift"]), 4) if r["ic_drift"] else None,
            "alerts": r["alerts"] or [],
        })

    # Also include factors without monitoring logs but with IC data
    ic_rows = query(
        "SELECT DISTINCT factor_name, market, universe FROM factor_ic_timeseries "
        "WHERE (%s = '' OR market = %s) AND (%s = '' OR universe = %s) "
        "ORDER BY factor_name LIMIT %s",
        (market, market, universe, universe, limit),
    )
    monitored_names = {r["factor_name"] for r in results}
    for r in (ic_rows or []):
        if r["factor_name"] not in monitored_names:
            results.append({
                "factor_name": r["factor_name"],
                "market": r["market"],
                "universe": r["universe"],
                "check_date": None,
                "status": "not_checked",
                "recent_ic_mean": None,
                "historical_ic_mean": None,
                "ic_drift": None,
                "alerts": [],
            })

    return {"factors": results, "total": len(results)}


@router.get("/monitoring/overview")
def monitoring_overview(
    market: str = "",
    universe: str = "",
    windows: str = "20,60,120",
):
    """Decay overview: one pass over factor_ic_timeseries, aggregated per factor.

    Returns per-factor windowed IC stats, drift vs full history, sign flips and
    a graded status. ``market=""`` means any market (the market the rows carry
    is reported back). No Qlib recomputation and no per-factor queries.
    """
    from backend.core.db import query

    window_list = sorted({int(w) for w in (windows or "").split(",") if w.strip().isdigit() and int(w) > 0})
    if not window_list:
        window_list = [20, 60, 120]

    rows = query(
        "SELECT factor_name, market, universe, date, ic_value FROM factor_ic_timeseries "
        "WHERE ic_value IS NOT NULL AND (%s = '' OR market = %s) "
        "  AND (%s = '' OR universe = %s) "
        "ORDER BY factor_name, market, universe, date",
        (market, market, universe, universe),
    )

    groups: dict[tuple[str, str, str], list] = {}
    for r in (rows or []):
        groups.setdefault((r["factor_name"], r["market"], r["universe"] or ""), []).append(r)

    factors = []
    for (fname, group_market, group_universe), rs in groups.items():
        values = [float(r["ic_value"]) for r in rs]
        hist_mean = sum(values) / len(values)
        hist_std = pstdev(values) if len(values) > 1 else 0.0

        win_stats: dict[str, dict] = {}
        drift: dict[str, float] = {}
        flips: dict[str, bool] = {}
        worst = "healthy"
        for w in window_list:
            graded = _grade_health(values, w)
            key = str(w)
            win_stats[key] = {
                "ic_mean": round(graded["recent_ic"], 4),
                "icir": round(graded["icir"], 3),
                "positive_ratio": round(graded["positive_ratio"], 3),
            }
            drift[key] = round(graded["ic_drift"], 4)
            flips[key] = graded["sign_flip"]
            if _STATUS_RANK[graded["status"]] > _STATUS_RANK[worst]:
                worst = graded["status"]

        factors.append({
            "factor_name": fname,
            "market": group_market,
            "universe": group_universe,
            "n_dates": len(values),
            "first_date": str(rs[0]["date"]),
            "last_date": str(rs[-1]["date"]),
            "ic_mean": round(hist_mean, 4),
            "ic_std": round(hist_std, 4),
            "icir": round(hist_mean / hist_std, 3) if hist_std > 1e-12 else 0.0,
            "positive_ratio": round(sum(1 for v in values if v > 0) / len(values), 3),
            "windows": win_stats,
            "drift": drift,
            "sign_flip": flips,
            "status": worst,
        })

    factors.sort(key=lambda f: (-_STATUS_RANK.get(str(f["status"]), 0), f["factor_name"]))
    return {"factors": factors, "total": len(factors), "windows": window_list}


@router.get("/monitoring/ic-series")
def monitoring_ic_series(
    factor_name: str,
    market: str = "",
    universe: str = "",
    limit: int = 500,
):
    """Stored per-date IC for one factor (for the expandable trend chart)."""
    from backend.core.db import query

    limit = max(1, min(int(limit or 500), 5000))
    rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries "
        "WHERE factor_name = %s AND (%s = '' OR market = %s) "
        "  AND (%s = '' OR universe = %s) "
        "ORDER BY date DESC LIMIT %s",
        (factor_name, market, market, universe, universe, limit),
    )
    series = [{"date": str(r["date"]), "ic": round(float(r["ic_value"]), 6)} for r in reversed(rows or [])]
    return {
        "factor_name": factor_name,
        "market": market,
        "universe": universe,
        "count": len(series),
        "series": series,
    }


@router.get("/monitoring/history")
def monitoring_history(
    factor_name: str,
    market: str = "",
    universe: str = "",
    limit: int = 50,
):
    """Check timeline for one factor, newest first."""
    from backend.core.db import query

    limit = max(1, min(int(limit or 50), 1000))
    rows = query(
        "SELECT id, factor_name, market, universe, check_date, recent_ic_mean, "
        "historical_ic_mean, ic_drift, status, alerts "
        "FROM factor_monitoring_log "
        "WHERE factor_name = %s AND (%s = '' OR market = %s) "
        "  AND (%s = '' OR universe = %s) "
        "ORDER BY check_date DESC, id DESC LIMIT %s",
        (factor_name, market, market, universe, universe, limit),
    )
    results = []
    for r in (rows or []):
        results.append({
            "id": r["id"],
            "factor_name": r["factor_name"],
            "market": r["market"],
            "universe": r["universe"],
            "check_date": str(r["check_date"]) if r["check_date"] else None,
            "recent_ic_mean": round(float(r["recent_ic_mean"]), 4) if r["recent_ic_mean"] is not None else None,
            "historical_ic_mean": round(float(r["historical_ic_mean"]), 4) if r["historical_ic_mean"] is not None else None,
            "ic_drift": round(float(r["ic_drift"]), 4) if r["ic_drift"] is not None else None,
            "status": r["status"],
            "alerts": r["alerts"] or [],
        })
    return {"factor_name": factor_name, "history": results, "total": len(results)}


# ── Monitoring Schedule & Alerts ─────────────────────────────────────────

@router.post("/monitoring/schedule")
def schedule_monitoring(
    frequency: str = "daily",      # daily | weekly
    time_utc: str = "02:00",
    market: str = "",
    universe: str = "",
    lookback: int = 60,
    alert_threshold: str = "warning",  # warning | critical
):
    """Schedule automatic factor health checks.

    Creates a monitoring job that runs at the specified frequency,
    checks all factors with IC data, and records alerts for
    warning/critical factors.
    """
    from datetime import UTC, datetime

    from backend.core.db import transaction

    if frequency not in ("daily", "weekly"):
        raise HTTPException(status_code=400, detail="frequency must be 'daily' or 'weekly'")
    if alert_threshold not in ("warning", "critical"):
        raise HTTPException(status_code=400, detail="alert_threshold must be 'warning' or 'critical'")

    # Store schedule in DB
    now = datetime.now(UTC)
    schedule_id = f"sched-{now.strftime('%Y%m%d%H%M%S')}"
    schedule = {
        "id": schedule_id,
        "frequency": frequency,
        "time_utc": time_utc,
        "market": market,
        "universe": universe,
        "lookback": lookback,
        "alert_threshold": alert_threshold,
        "created_at": now.isoformat(),
        "active": True,
    }

    try:
        with transaction() as conn:
            conn.execute(
                "INSERT INTO monitoring_schedules (id, frequency, time_utc, market, universe, "
                "lookback, alert_threshold, created_at, active) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (id) DO UPDATE SET frequency=%s, time_utc=%s, market=%s, "
                "universe=%s, lookback=%s, alert_threshold=%s, active=%s",
                (schedule_id, frequency, time_utc, market or "cn_a", universe, lookback,
                 alert_threshold, now, True,
                 frequency, time_utc, market or "cn_a", universe, lookback, alert_threshold, True),
            )
    except Exception as e:
        logger.warning(f"Could not create monitoring schedule: {e}")

    # Also run an immediate check
    with contextlib.suppress(Exception):
        check_all_factors_health(market, universe, lookback)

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
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/monitoring/alerts/acknowledge")
def acknowledge_alert(factor_name: str, alert_type: str = ""):
    """Acknowledge a factor alert — marks it as reviewed."""
    from backend.core.db import execute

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
    market: str = "",
    universe: str = "",
    status: str = "",  # all | active | acknowledged
    limit: int = 50,
):
    """List factor alerts. Empty ``market``/``universe`` mean any."""
    from backend.core.db import query

    where = "WHERE (%s = '' OR market = %s) AND (%s = '' OR universe = %s)"
    params: list = [market, market, universe, universe]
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
