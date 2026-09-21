"""System health monitor — probes external components and aggregates status."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from datetime import datetime, timezone

from fastapi import APIRouter
from pathlib import Path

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
    """Check PostgreSQL connectivity and key metrics."""
    from backend.core.db import aquery

    try:
        details = {}

        rows = await aquery("SELECT version()")
        if not rows:
            return {"status": "offline", "component": "database", "display_name": "PostgreSQL", "error": "Connection not available", "last_seen": None}
        pg_version = rows[0]["version"]
        details["version"] = pg_version.split(",")[0] if "," in pg_version else pg_version[:50]

        rows = await aquery("SELECT extname, extversion FROM pg_extension WHERE extname = 'timescaledb'")
        details["timescaledb"] = f"v{rows[0]['extversion']}" if rows else "not installed"

        rows = await aquery("SELECT current_database()")
        details["database"] = rows[0]["current_database"] if rows else "unknown"

        rows = await aquery("SELECT pg_database_size(current_database()) as size")
        details["total_size_mb"] = round(float(rows[0]["size"]) / 1024 / 1024, 1) if rows else 0

        rows = await aquery("SELECT count(*) as cnt FROM pg_stat_activity WHERE datname = current_database()")
        details["active_connections"] = int(rows[0]["cnt"]) if rows else 0

        return {
            "status": "ok",
            "component": "database",
            "display_name": "PostgreSQL",
            "details": details,
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        return {
            "status": "error",
            "component": "database",
            "display_name": "PostgreSQL",
            "error": str(e),
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }


async def refresh_all() -> None:
    """Run all health checks and cache results."""
    global _last_refresh
    _last_refresh = time.time()

    _component_health["server"] = await check_server()
    _component_health["database"] = await check_database()

    # Check all registered endpoints for stale heartbeats
    await _check_registered_endpoints()


async def _check_registered_endpoints() -> None:
    """Scan endpoints table and add stale/offline endpoints to health."""
    from backend.core.db import aquery

    try:
        rows = await aquery("SELECT * FROM endpoints ORDER BY endpoint_type, name")
        if not rows:
            return

        for row in rows:
            ep_id = row["id"]
            ep_type = row["endpoint_type"]
            ep_name = row["name"]
            status = row.get("status", "unknown")
            last_hb = row.get("last_heartbeat")

            # Check heartbeat staleness
            is_stale = False
            if last_hb:
                try:
                    hb_time = last_hb.replace(tzinfo=UTC) if last_hb.tzinfo is None else last_hb
                    if (datetime.now(timezone.utc) - hb_time).total_seconds() > 60:
                        is_stale = True
                except Exception:
                    pass

            component_key = f"{ep_type}:{ep_id}"
            if is_stale and status not in ("offline",):
                _component_health[component_key] = {
                    "status": "stale",
                    "component": ep_type,
                    "display_name": ep_name,
                    "endpoint_id": ep_id,
                    "url": row.get("url", ""),
                    "last_heartbeat": last_hb.isoformat() if last_hb else None,
                    "error": "Heartbeat stale (>60s)",
                }
            else:
                _component_health[component_key] = {
                    "status": status,
                    "component": ep_type,
                    "display_name": ep_name,
                    "endpoint_id": ep_id,
                    "url": row.get("url", ""),
                    "last_heartbeat": last_hb.isoformat() if last_hb else None,
                }
    except Exception as e:
        logger.warning(f"Failed to check registered endpoints: {e}")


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
