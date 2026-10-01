"""Factor advanced routes — factor monitoring, schedules, alerts."""

import json
import logging

import numpy as np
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
    hist = float(np.mean(ic_values))
    recent = ic_values[-window:] if len(ic_values) > window else ic_values
    arr = np.asarray(recent, dtype=float)
    recent_mean = float(arr.mean())
    recent_std = float(arr.std())

    drift = recent_mean - hist
    drift_pct = abs(drift) / (abs(hist) + 1e-8)
    sign_flip = (hist > 0 and recent_mean < 0) or (hist < 0 and recent_mean > 0)

    if drift_pct > 1.0 or sign_flip:
        status = "critical"
    elif drift_pct > 0.5:
        status = "warning"
    else:
        status = "healthy"

    return {
        "historical_ic": hist,
        "recent_ic": recent_mean,
        "recent_std": recent_std,
        "icir": recent_mean / recent_std if recent_std > 1e-12 else 0.0,
        "positive_ratio": float((arr > 0).mean()) if arr.size else 0.0,
        "ic_drift": drift,
        "ic_drift_pct": drift_pct,
        "sign_flip": sign_flip,
        "status": status,
        "n_recent": int(arr.size),
    }


def _load_ic_values(factor_name: str, stock_pool: str) -> list[float]:
    from backend.core.db import query

    rows = query(
        "SELECT ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    return [float(r["ic_value"]) for r in (rows or [])]


@router.post("/monitoring/check")
def check_factor_health(
    factor_name: str,
    stock_pool: str = "",
    lookback: int = 60,
):
    """Check factor health: recent IC vs historical IC, detect drift."""
    from backend.core.db import execute

    ic_values = _load_ic_values(factor_name, stock_pool)
    if not ic_values:
        return {"status": "unknown", "message": "No IC data available", "factor_name": factor_name}

    graded = _grade_health(ic_values, lookback)
    historical_ic = graded["historical_ic"]
    historical_std = float(np.std(ic_values))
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
        "lookback_days": graded["n_recent"],
        "total_dates": len(ic_values),
        "alerts": alerts,
    }


def _check_one_factor(factor_name: str, stock_pool: str = "", lookback: int = 60) -> dict:
    """Internal: check health for one factor without response overhead."""
    from backend.core.db import execute

    ic_values = _load_ic_values(factor_name, stock_pool)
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

    # Tiers are set by hand and health never moves them. A healthy reading says the
    # factor still works; whether to put it in production is a separate judgement.
    return {"checked": checked, "total": len(factor_names), "summary": summary, "results": results}


@router.get("/monitoring")
def list_monitored_factors(
    stock_pool: str = "",
    limit: int = 100,
):
    """List all factors with their latest health check status.

    ``stock_pool=""`` means any market, so the page is not silently empty
    when IC rows carry an explicit pool (e.g. ``csi300``).
    """
    from backend.core.db import query

    # Get latest monitoring log per factor
    rows = query(
        """SELECT factor_name, stock_pool, check_date, recent_ic_mean, historical_ic_mean, ic_drift, status, alerts
           FROM factor_monitoring_log m
           WHERE (%s = '' OR stock_pool = %s)
             AND check_date = (SELECT MAX(check_date) FROM factor_monitoring_log
                               WHERE factor_name = m.factor_name AND stock_pool = m.stock_pool)
           ORDER BY factor_name
           LIMIT %s""",
        (stock_pool, stock_pool, limit),
    )

    results = []
    for r in (rows or []):
        results.append({
            "factor_name": r["factor_name"],
            "stock_pool": r["stock_pool"],
            "check_date": str(r["check_date"]) if r["check_date"] else None,
            "status": r["status"],
            "recent_ic_mean": round(float(r["recent_ic_mean"]), 4) if r["recent_ic_mean"] else None,
            "historical_ic_mean": round(float(r["historical_ic_mean"]), 4) if r["historical_ic_mean"] else None,
            "ic_drift": round(float(r["ic_drift"]), 4) if r["ic_drift"] else None,
            "alerts": json.loads(r["alerts"]) if isinstance(r["alerts"], str) else (r["alerts"] or []),
        })

    # Also include factors without monitoring logs but with IC data
    ic_rows = query(
        "SELECT DISTINCT factor_name, stock_pool FROM factor_ic_timeseries "
        "WHERE (%s = '' OR stock_pool = %s) ORDER BY factor_name LIMIT %s",
        (stock_pool, stock_pool, limit),
    )
    monitored_names = {r["factor_name"] for r in results}
    for r in (ic_rows or []):
        if r["factor_name"] not in monitored_names:
            results.append({
                "factor_name": r["factor_name"],
                "stock_pool": r["stock_pool"],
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
        "SELECT factor_name, stock_pool, date, ic_value FROM factor_ic_timeseries "
        "WHERE (%s = '' OR stock_pool = %s) ORDER BY factor_name, stock_pool, date",
        (market, market),
    )

    groups: dict[tuple[str, str], list] = {}
    for r in (rows or []):
        groups.setdefault((r["factor_name"], r["stock_pool"] or ""), []).append(r)

    factors = []
    for (fname, pool), rs in groups.items():
        values = [float(r["ic_value"]) for r in rs]
        arr = np.asarray(values, dtype=float)
        hist_mean = float(arr.mean())
        hist_std = float(arr.std())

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
            "market": pool,
            "n_dates": len(values),
            "first_date": str(rs[0]["date"]),
            "last_date": str(rs[-1]["date"]),
            "ic_mean": round(hist_mean, 4),
            "ic_std": round(hist_std, 4),
            "icir": round(hist_mean / hist_std, 3) if hist_std > 1e-12 else 0.0,
            "positive_ratio": round(float((arr > 0).mean()), 3),
            "windows": win_stats,
            "drift": drift,
            "sign_flip": flips,
            "status": worst,
        })

    factors.sort(key=lambda f: (-_STATUS_RANK.get(f["status"], 0), f["factor_name"]))
    return {"factors": factors, "total": len(factors), "windows": window_list}


@router.get("/monitoring/ic-series")
def monitoring_ic_series(
    factor_name: str,
    market: str = "",
    limit: int = 500,
):
    """Stored per-date IC for one factor (for the expandable trend chart)."""
    from backend.core.db import query

    limit = max(1, min(int(limit or 500), 5000))
    rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries "
        "WHERE factor_name = %s AND (%s = '' OR stock_pool = %s) "
        "ORDER BY date DESC LIMIT %s",
        (factor_name, market, market, limit),
    )
    series = [{"date": str(r["date"]), "ic": round(float(r["ic_value"]), 6)} for r in reversed(rows or [])]
    return {"factor_name": factor_name, "market": market, "count": len(series), "series": series}


@router.get("/monitoring/history")
def monitoring_history(
    factor_name: str,
    market: str = "",
    limit: int = 50,
):
    """Check timeline for one factor, newest first."""
    from backend.core.db import query

    limit = max(1, min(int(limit or 50), 1000))
    rows = query(
        "SELECT id, factor_name, stock_pool, check_date, recent_ic_mean, historical_ic_mean, ic_drift, status, alerts "
        "FROM factor_monitoring_log "
        "WHERE factor_name = %s AND (%s = '' OR stock_pool = %s) "
        "ORDER BY check_date DESC, id DESC LIMIT %s",
        (factor_name, market, market, limit),
    )
    results = []
    for r in (rows or []):
        results.append({
            "id": r["id"],
            "factor_name": r["factor_name"],
            "stock_pool": r["stock_pool"],
            "check_date": str(r["check_date"]) if r["check_date"] else None,
            "recent_ic_mean": round(float(r["recent_ic_mean"]), 4) if r["recent_ic_mean"] is not None else None,
            "historical_ic_mean": round(float(r["historical_ic_mean"]), 4) if r["historical_ic_mean"] is not None else None,
            "ic_drift": round(float(r["ic_drift"]), 4) if r["ic_drift"] is not None else None,
            "status": r["status"],
            "alerts": json.loads(r["alerts"]) if isinstance(r["alerts"], str) else (r["alerts"] or []),
        })
    return {"factor_name": factor_name, "history": results, "total": len(results)}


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
    from datetime import datetime

    from backend.core.db import transaction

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
    stock_pool: str = "",
    status: str = "",  # all | active | acknowledged
    limit: int = 50,
):
    """List factor alerts. ``stock_pool=""`` means any market."""
    from backend.core.db import query

    where = "WHERE (%s = '' OR stock_pool = %s)"
    params: list = [stock_pool, stock_pool]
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
