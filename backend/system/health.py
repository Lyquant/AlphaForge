"""System health monitor — probes external components and aggregates status."""

from __future__ import annotations

import asyncio
import logging
import shutil
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter

# Project layout: alphaforge/system/health.py
PACKAGE_ROOT = Path(__file__).resolve().parent.parent

logger = logging.getLogger(__name__)

_market_probe_lock = threading.Lock()
_market_probe_cache: tuple[float, dict] | None = None
_MARKET_PROBE_TTL = 60.0

router = APIRouter(prefix="/api/system/health", tags=["system-health"])

# ---------------------------------------------------------------------------
# Health state (in-memory, refreshed by background task)
# ---------------------------------------------------------------------------

_component_health: dict[str, dict] = {}
_last_refresh: float = 0
_refresh_interval = 10  # seconds


def get_health() -> dict:
    """Return current cached health state."""
    return {
        "components": _component_health,
        "last_refresh": datetime.fromtimestamp(_last_refresh, tz=UTC).isoformat() if _last_refresh else None,
    }


# ---------------------------------------------------------------------------
# Component checkers
# ---------------------------------------------------------------------------

# Captured at module load time
process_start_time = time.time()


async def check_server() -> dict:
    """Check server own health."""
    import platform
    import sys

    disk = shutil.disk_usage("/")

    # Memory info (Linux/macOS)
    mem_info = {}
    try:
        import psutil
        mem = psutil.virtual_memory()
        mem_info = {
            "total_gb": round(mem.total / 1024**3, 1),
            "used_gb": round(mem.used / 1024**3, 1),
            "used_pct": mem.percent,
        }
    except ImportError:
        # Fallback: read /proc/meminfo on Linux
        meminfo_path = Path("/proc/meminfo")
        if meminfo_path.exists():
            lines = meminfo_path.read_text().splitlines()
            for line in lines:
                if line.startswith(("MemTotal", "MemAvailable")):
                    key, val = line.split(":")
                    kb = int(val.strip().split()[0])
                    if key == "MemTotal":
                        mem_info["total_gb"] = round(kb / 1024**2, 1)
                    elif key == "MemAvailable":
                        total_line = [ln for ln in lines if ln.startswith("MemTotal")][0]
                        used_kb = kb - int(total_line.split(":")[1].strip().split()[0])
                        mem_info["used_gb"] = round(used_kb / 1024**2, 1)
                        mem_info["used_pct"] = round(used_kb / kb * 100, 1) if kb else 0

    # CPU info
    cpu_info = {}
    try:
        import psutil
        cpu_info = {
            "cpu_count": psutil.cpu_count(),
            "cpu_pct": psutil.cpu_percent(interval=0),
        }
    except ImportError:
        import os as _os
        cpu_info = {"cpu_count": _os.cpu_count() or 1}

    return {
        "status": "ok",
        "component": "server",
        "hostname": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "uptime": time.time() - process_start_time,
        "disk_used_pct": round(disk.used / disk.total * 100, 1),
        "disk_total_gb": round(disk.total / 1024**3, 1),
        "memory": mem_info,
        "cpu": cpu_info,
        "last_seen": datetime.now(UTC).isoformat(),
    }


async def check_database() -> dict:
    """Check PostgreSQL availability and key metrics."""
    from backend.core.db import aquery

    try:
        details = {}

        rows = await aquery("SELECT version() AS version")
        details["version"] = rows[0]["version"] if rows else "unknown"

        rows = await aquery(
            "SELECT COUNT(*) AS cnt FROM information_schema.tables "
            "WHERE table_schema = current_schema()"
        )
        details["tables"] = int(rows[0]["cnt"]) if rows else 0

        rows = await aquery("SELECT COUNT(*) AS cnt FROM factor_registry")
        details["factors"] = int(rows[0]["cnt"]) if rows else 0

        rows = await aquery("SELECT COUNT(*) AS cnt FROM factor_ic_metrics")
        details["ic_metrics"] = int(rows[0]["cnt"]) if rows else 0

        return {
            "status": "ok",
            "component": "database",
            "display_name": "PostgreSQL",
            "details": details,
            "last_seen": datetime.now(UTC).isoformat(),
        }
    except Exception as e:
        return {
            "status": "error",
            "component": "database",
            "display_name": "PostgreSQL",
            "error": str(e),
            "last_seen": datetime.now(UTC).isoformat(),
        }


async def check_market_database() -> dict:
    """Report the read-only market-data database used by the compute engine."""

    def _probe() -> dict:
        from backend.core.market_db import check_permissions, market_query

        info = check_permissions()
        if not info.get("reachable"):
            raise RuntimeError(info.get("error", "market database unreachable"))
        if not info.get("can_select"):
            raise PermissionError(
                "the application role cannot SELECT public.daily_bar; run "
                "GRANT SELECT ON public.daily_bar, public.stock_basic, public.index_bar TO <role>"
            )

        dates = market_query(
            "SELECT min(trade_date) AS min_date, max(trade_date) AS max_date "
            "FROM public.daily_bar"
        )
        stocks = market_query("SELECT count(*) AS n FROM public.stock_basic")
        return {
            "database": info.get("database"),
            "user": info.get("user_name"),
            "min_date": str(dates[0]["min_date"]) if dates and dates[0]["min_date"] else None,
            "max_date": str(dates[0]["max_date"]) if dates and dates[0]["max_date"] else None,
            "stocks": int(stocks[0]["n"]) if stocks else 0,
        }

    def _cached_probe() -> dict:
        global _market_probe_cache
        now = time.time()
        with _market_probe_lock:
            if _market_probe_cache and now - _market_probe_cache[0] < _MARKET_PROBE_TTL:
                return _market_probe_cache[1]
        details = _probe()
        with _market_probe_lock:
            _market_probe_cache = (now, details)
        return details

    try:
        details = await asyncio.to_thread(_cached_probe)
        return {
            "status": "ok",
            "component": "market_data",
            "display_name": "Market data (PostgreSQL)",
            "details": details,
            "last_seen": datetime.now(UTC).isoformat(),
        }
    except Exception as e:
        return {
            "status": "offline",
            "component": "market_data",
            "display_name": "Market data (PostgreSQL)",
            "error": str(e),
            "last_seen": datetime.now(UTC).isoformat(),
        }


async def refresh_all() -> None:
    """Run all health checks and cache results."""
    global _last_refresh
    _last_refresh = time.time()

    _component_health["server"] = await check_server()
    _component_health["database"] = await check_database()
    _component_health["market_data"] = await check_market_database()


# ---------------------------------------------------------------------------
# Background refresh loop
# ---------------------------------------------------------------------------

async def _health_loop():
    """Periodically refresh health state."""
    while True:
        try:
            await refresh_all()
        except Exception:
            logger.exception("Health check failed")
        await asyncio.sleep(_refresh_interval)


def start_health_monitor():
    """Start background health monitoring (called from app lifespan)."""
    asyncio.create_task(_health_loop())


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("")
async def system_health():
    """Return aggregated system health status."""
    if not _last_refresh:
        await refresh_all()
    return get_health()


@router.get("/components/{name}")
async def component_health(name: str):
    """Return health status of a specific component."""
    if name not in _component_health:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"Component {name} not found")
    return _component_health[name]


@router.post("/refresh")
async def refresh_health():
    """Force an immediate health check refresh."""
    await refresh_all()
    return {"status": "ok", "message": "Health check refreshed"}
