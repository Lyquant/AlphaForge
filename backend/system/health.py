"""System health monitor — probes external components and aggregates status."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter

# Project layout: alphaforge/system/health.py
PACKAGE_ROOT = Path(__file__).resolve().parent.parent

logger = logging.getLogger(__name__)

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
        "last_refresh": datetime.fromtimestamp(_last_refresh, tz=timezone.utc).isoformat() if _last_refresh else None,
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
                        used_kb = kb - int([l for l in lines if l.startswith("MemTotal")][0].split(":")[1].strip().split()[0])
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
        "last_seen": datetime.now(timezone.utc).isoformat(),
    }


async def check_database() -> dict:
    """Check SQLite availability and key metrics."""
    from backend.core.db import aquery

    try:
        details = {}

        rows = await aquery("SELECT sqlite_version() AS version")
        details["version"] = f"SQLite {rows[0]['version']}" if rows else "unknown"

        rows = await aquery("SELECT COUNT(*) AS cnt FROM sqlite_master WHERE type = 'table'")
        details["tables"] = int(rows[0]["cnt"]) if rows else 0

        rows = await aquery("SELECT COUNT(*) AS cnt FROM factor_registry")
        details["factors"] = int(rows[0]["cnt"]) if rows else 0

        rows = await aquery("SELECT COUNT(*) AS cnt FROM factor_ic_metrics")
        details["ic_metrics"] = int(rows[0]["cnt"]) if rows else 0

        return {
            "status": "ok",
            "component": "database",
            "display_name": "SQLite",
            "details": details,
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        return {
            "status": "error",
            "component": "database",
            "display_name": "SQLite",
            "error": str(e),
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }


async def check_qlib_store() -> dict:
    """Report the Qlib data store this platform reads from."""
    from backend.factors import market_data

    try:
        details = await asyncio.to_thread(market_data.stats)
        return {
            "status": "ok",
            "component": "qlib_store",
            "display_name": "Qlib data store",
            "details": details,
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        return {
            "status": "offline",
            "component": "qlib_store",
            "display_name": "Qlib data store",
            "error": str(e),
            "last_seen": None,
        }


async def refresh_all() -> None:
    """Run all health checks and cache results."""
    global _last_refresh
    _last_refresh = time.time()

    _component_health["server"] = await check_server()
    _component_health["database"] = await check_database()
    _component_health["qlib_store"] = await check_qlib_store()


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
