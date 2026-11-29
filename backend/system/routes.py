"""System monitoring API — resource info for the frontend Monitor.vue page."""

from __future__ import annotations

import logging
import os
import platform
import shutil
import sys
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_READ, SCOPE_REGISTER, current_project, require_scope
from backend.core.schema_version import SCHEMA_VERSION
from backend.system import workspace

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/system", tags=["system"])

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class SystemInfo(BaseModel):
    hostname: str
    os: str
    os_version: str
    platform: str
    python_version: str
    cpu_cores: int
    cpu_freq_mhz: float | None
    total_memory_gb: float
    uptime_seconds: float | None
    timestamp: str
    # A client checks these before trusting the API: the schema revision it is
    # talking to and the oldest client the server still supports.
    api_version: int = 0
    min_client_version: str = ""


class ResourceUsage(BaseModel):
    cpu_percent: float
    memory_used_gb: float
    memory_total_gb: float
    memory_percent: float
    disk_used_gb: float
    disk_total_gb: float
    disk_percent: float
    timestamp: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_uptime_seconds() -> float | None:
    """Return system uptime in seconds (Unix only)."""
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except (FileNotFoundError, PermissionError, ValueError):
        # macOS / Windows fallback
        try:
            import subprocess
            if sys.platform == "darwin":
                result = subprocess.run(
                    ["sysctl", "-n", "kern.boottime"],
                    capture_output=True, text=True, timeout=5,
                )
                # Parse boot time from output like "{ sec = 1715500000, usec = 123456 } ..."
                parts = result.stdout.strip().split()
                for p in parts:
                    if p.startswith("sec"):
                        boot = int(parts[parts.index(p) + 1].rstrip(","))
                        return (datetime.now(UTC).timestamp() - boot)
        except Exception:
            pass
    return None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("/info", response_model=SystemInfo)
async def system_info():
    """Return static system information (hostname, OS, Python version, CPU, memory)."""
    try:
        import psutil
        total_mem_gb = round(psutil.virtual_memory().total / 1024**3, 1)
        cpu_cores = psutil.cpu_count(logical=True)
        cpu_freq = psutil.cpu_freq()
        freq_mhz = round(cpu_freq.current, 0) if cpu_freq else None
    except ImportError:
        total_mem_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3, 1)
        cpu_cores = os.cpu_count() or 1
        freq_mhz = None

    return SystemInfo(
        hostname=platform.node(),
        os=platform.system(),
        os_version=platform.release(),
        platform=platform.machine(),
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        cpu_cores=cpu_cores,
        cpu_freq_mhz=freq_mhz,
        total_memory_gb=total_mem_gb,
        uptime_seconds=_get_uptime_seconds(),
        timestamp=datetime.now(UTC).isoformat(),
        api_version=SCHEMA_VERSION,
        min_client_version=os.getenv("MIN_CLIENT_VERSION", ""),
    )


@router.get("/resources", response_model=ResourceUsage)
async def system_resources():
    """Return current resource utilisation (CPU, memory, disk)."""
    try:
        import psutil
        cpu_pct = psutil.cpu_percent(interval=0.1)
        vm = psutil.virtual_memory()
        mem_used_gb = round(vm.used / 1024**3, 2)
        mem_total_gb = round(vm.total / 1024**3, 2)
        mem_pct = vm.percent

        disk = shutil.disk_usage("/")
        disk_used_gb = round(disk.used / 1024**3, 2)
        disk_total_gb = round(disk.total / 1024**3, 2)
        disk_pct = round(disk.used / disk.total * 100, 1)
    except ImportError:
        # Minimal fallback without psutil
        cpu_pct = 0.0
        mem_used_gb = mem_total_gb = 0.0
        mem_pct = 0.0
        disk = shutil.disk_usage("/")
        disk_used_gb = round(disk.used / 1024**3, 2)
        disk_total_gb = round(disk.total / 1024**3, 2)
        disk_pct = round(disk.used / disk.total * 100, 1)

    return ResourceUsage(
        cpu_percent=cpu_pct,
        memory_used_gb=mem_used_gb,
        memory_total_gb=mem_total_gb,
        memory_percent=mem_pct,
        disk_used_gb=disk_used_gb,
        disk_total_gb=disk_total_gb,
        disk_percent=disk_pct,
        timestamp=datetime.now(UTC).isoformat(),
    )


@router.get("/metrics", dependencies=[Depends(require_scope(SCOPE_READ))])
def metrics():
    from backend.core.metrics import render

    return PlainTextResponse(render(), media_type="text/plain; version=0.0.4")


@router.post("/migrate", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
async def run_migrations():
    """Apply the PostgreSQL schema (idempotent). Disabled outside dev by default."""
    from backend.core.config import app_env

    if app_env() in ("prod", "production", "staging") and os.getenv(
        "ALLOW_REMOTE_MIGRATE", "false"
    ).lower() not in ("1", "true", "yes"):
        raise HTTPException(
            status_code=403,
            detail="remote migration is disabled outside dev; run scripts/migrate.py",
        )
    try:
        from backend.core.db import init_schema

        ok = init_schema()
        if not ok:
            raise HTTPException(status_code=500, detail="Schema initialization failed")
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Migration failed: {e}") from e

class WorkspacePayload(BaseModel):
    state: dict = Field(default_factory=dict)
    rev: int | None = None


@router.get("/workspace", dependencies=[Depends(require_scope(SCOPE_READ))])
def read_workspace(request: Request):
    """The project's open sessions and their active ids."""
    return workspace.get_workspace(current_project(request))


@router.put("/workspace", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def write_workspace(body: WorkspacePayload, request: Request):
    try:
        return workspace.put_workspace(current_project(request), body.state, body.rev)
    except workspace.WorkspaceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc

