"""System health monitor — probes external components and aggregates status."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
from datetime import datetime, timezone

import httpx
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

async def check_qmt(url: str) -> dict:
    """Probe QMT server (remote Windows) health via HTTP."""
    try:
        start = time.time()
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{url}/health")
            latency_ms = round((time.time() - start) * 1000, 1)

        if resp.status_code == 200:
            data = resp.json()
            checks = data.get("checks", {})
            sys_info = data.get("system_info", {})
            return {
                "status": data.get("status", "unknown"),
                "component": "qmt_server",
                "display_name": "QMT Server",
                "url": url,
                "latency_ms": latency_ms,
                "last_seen": datetime.now(timezone.utc).isoformat(),
                "checks": checks,
                "system_info": sys_info,
            }
        return {
            "status": "error",
            "component": "qmt_server",
            "display_name": "QMT Server",
            "url": url,
            "error": f"HTTP {resp.status_code}",
            "last_seen": None,
        }
    except Exception as e:
        return {
            "status": "offline",
            "component": "qmt_server",
            "display_name": "QMT Server",
            "url": url,
            "error": str(e),
            "last_seen": None,
        }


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


async def _get_qmt_url() -> str:
    """Read QMT URL from registered endpoints, then env var, then data_sources table."""
    from backend.core.db import aquery

    # 1. Check registered endpoints table
    try:
        rows = await aquery("SELECT url FROM endpoints WHERE endpoint_type = 'qmt' AND status = 'online' ORDER BY last_heartbeat DESC LIMIT 1")
        if rows and rows[0].get("url"):
            url = rows[0]["url"]
            if url and not url.startswith("http"):
                pass
            if url:
                return url.rstrip("/")
    except Exception:
        pass

    # 2. Try env var
    env_url = os.environ.get("QMT_URL")
    if env_url:
        return env_url.rstrip("/")

    # 3. Fallback to data_sources table
    try:
        rows = await aquery("SELECT credentials FROM data_sources WHERE source_type = 'qmt' AND enabled = TRUE ORDER BY created_at DESC LIMIT 1")
        if rows:
            creds = json.loads(rows[0]["credentials"]) if isinstance(rows[0]["credentials"], str) else {}
            url = creds.get("qmt_url")
            if url:
                return url.rstrip("/")
    except Exception:
        pass

    from backend.core.config import QMT_TERMINAL_URL
    return QMT_TERMINAL_URL.rstrip("/")


async def check_training_nodes() -> dict:
    """Check training node cluster health."""
    from backend.core.db import aquery, aexecute_one

    try:
        nodes = await aquery("SELECT id, name, status, gpu_info, envs, system_info, last_heartbeat, current_task_id, total_completed, total_failed FROM training_nodes ORDER BY name")
        if not nodes:
            return {
                "status": "idle",
                "component": "training_nodes",
                "display_name": "Training Workers",
                "node_count": 0,
                "last_seen": datetime.now(timezone.utc).isoformat(),
            }

        node_list = []
        online = 0
        busy = 0
        for n in nodes:
            gpu = json.loads(n.get("gpu_info", "{}")) if isinstance(n.get("gpu_info"), str) else {}
            envs = json.loads(n.get("envs", "[]")) if isinstance(n.get("envs"), str) else []
            last_hb = n.get("last_heartbeat")
            if last_hb and hasattr(last_hb, "isoformat"):
                last_hb = last_hb.isoformat()

            # Check if heartbeat is stale (>60s)
            is_stale = False
            if last_hb and hasattr(last_hb, "replace"):
                try:
                    hb_time = datetime.fromisoformat(last_hb.replace("Z", "+00:00"))
                    if (datetime.now(timezone.utc) - hb_time).total_seconds() > 60:
                        is_stale = True
                except Exception:
                    pass

            status = n["status"]
            if is_stale and status != "offline":
                status = "stale"

            if status in ("online",):
                online += 1
            elif status == "busy":
                busy += 1

            sys_info = json.loads(n.get("system_info", "{}")) if isinstance(n.get("system_info"), str) else {}
            cpu_info = sys_info.get("cpu", {}) if isinstance(sys_info, dict) else {}
            mem_info = sys_info.get("memory", {}) if isinstance(sys_info, dict) else {}
            # Capacity info stored in system_info (merged during registration)
            capacity = {
                "max_factor_tasks": sys_info.get("max_factor_tasks", 0),
                "max_rl_tasks": sys_info.get("max_rl_tasks", 0),
                "resource_summary": sys_info.get("resource_summary", ""),
            }

            # Get active task count
            active_count_row = await aexecute_one(
                "SELECT COUNT(*) as c FROM node_active_tasks WHERE node_id = %s", (n["id"],)
            )
            active_task_count = int(active_count_row["c"]) if active_count_row and active_count_row.get("c") else 0

            # Get active task IDs
            active_tasks = await aquery(
                "SELECT task_id, task_type FROM node_active_tasks WHERE node_id = %s", (n["id"],)
            )

            node_list.append({
                "id": n["id"],
                "name": n["name"],
                "status": status,
                "gpu": gpu.get("gpu_name", ""),
                "gpu_count": gpu.get("gpu_count", 0),
                "envs": envs,
                "last_heartbeat": last_hb,
                "current_task": n.get("current_task_id"),
                "active_task_count": active_task_count,
                "active_tasks": [{"task_id": t["task_id"], "task_type": t["task_type"]} for t in (active_tasks or [])],
                "capacity": capacity,
                "total_completed": n.get("total_completed", 0),
                "total_failed": n.get("total_failed", 0),
                "hostname": sys_info.get("hostname", n.get("hostname", "")),
                "system_info": sys_info,
                # Surface hardware resources for frontend display
                "hardware": {
                    "cpu_cores": cpu_info.get("cpu_count", 0),
                    "cpu_pct": cpu_info.get("cpu_pct", 0),
                    "memory_gb": mem_info.get("total_gb", 0),
                    "memory_pct": mem_info.get("used_pct", 0),
                    "disk_gb": sys_info.get("disk_total_gb", 0) if isinstance(sys_info, dict) else 0,
                    "gpu_count": gpu.get("gpu_count", 0),
                    "gpu_name": gpu.get("gpu_name", ""),
                    "gpu_vram_mb": gpu.get("vram_mb", 0),
                },
            })

        overall = "ok" if online + busy > 0 else "idle"

        return {
            "status": overall,
            "component": "training_nodes",
            "display_name": "Training Workers",
            "node_count": len(nodes),
            "online": online,
            "busy": busy,
            "offline": len(nodes) - online - busy,
            "nodes": node_list,
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        return {
            "status": "error",
            "component": "training_nodes",
            "display_name": "Training Workers",
            "error": str(e),
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }


async def refresh_all() -> None:
    """Run all health checks and cache results."""
    global _last_refresh
    _last_refresh = time.time()

    _component_health["server"] = await check_server()
    _component_health["database"] = await check_database()

    qmt_url = await _get_qmt_url()
    _component_health["qmt"] = await check_qmt(qmt_url)

    _component_health["training_nodes"] = await check_training_nodes()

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

            # Skip endpoints already covered by dedicated health checks
            if ep_type == "qmt":
                continue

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
