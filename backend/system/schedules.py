"""System Schedules API — unified view of all background task statuses.

GET /api/system/schedules — returns status of all scheduled/background tasks.
"""

from fastapi import APIRouter

router = APIRouter(prefix="/api/system/schedules", tags=["system-schedules"])


@router.get("")
async def list_schedules():
    """Return status of all background tasks and scheduled jobs."""
    tasks = []

    # 1. Auto Sync
    try:
        from backend.data_sources.routes import get_sync_status, _get_section
        sync = get_sync_status()
        data = _get_section("data")
        schedule = data.get("schedule", {})
        freqs = data.get("frequencies", {})
        tasks.append({
            "name": "Auto Sync",
            "type": "data_sync",
            "running": sync.get("running", False),
            "last_run": sync.get("last_sync_time"),
            "last_status": sync.get("last_sync_status"),
            "last_error": sync.get("last_error"),
            "total_runs": sync.get("total_syncs", 0),
            "config": {
                "sync_time_utc": schedule.get("sync_time_utc", "08:00"),
                "sync_on_weekend": schedule.get("sync_on_weekend", False),
                "sync_on_startup": schedule.get("sync_on_startup", True),
                "daily_auto_sync": freqs.get("daily", {}).get("auto_sync", True),
                "minute_auto_sync": freqs.get("minute", {}).get("auto_sync", True),
            },
        })
    except Exception as e:
        tasks.append({"name": "Auto Sync", "type": "data_sync", "status": f"error: {e}"})

    # 2. QMT Fetcher
    try:
        from backend.live_trading.qmt_fetcher import (
            _last_fetch, _last_success, _error_count,
        )
        import time
        now = time.time()
        tasks.append({
            "name": "QMT Fetcher",
            "type": "qmt_fetch",
            "running": True,  # Always running if started
            "last_fetch": _last_fetch,
            "last_success": _last_success,
            "consecutive_errors": _error_count,
            "seconds_since_fetch": round(now - _last_fetch, 0) if _last_fetch else None,
        })
    except Exception as e:
        tasks.append({"name": "QMT Fetcher", "type": "qmt_fetch", "status": f"error: {e}"})

    # 3. Health Monitor
    try:
        from backend.system.health import _last_refresh, _last_health
        tasks.append({
            "name": "Health Monitor",
            "type": "health_check",
            "running": True,
            "last_refresh": _last_refresh.isoformat() if _last_refresh else None,
        })
    except Exception as e:
        tasks.append({"name": "Health Monitor", "type": "health_check", "status": f"error: {e}"})

    # 4. Stale Task Reclaimer
    tasks.append({
        "name": "Stale Task Reclaimer",
        "type": "stale_reclaim",
        "running": True,
        "interval": "60s",
    })

    return {"tasks": tasks}
