"""System monitoring API — resource info for the frontend Monitor.vue page."""

from __future__ import annotations

import logging
import os
import platform
import shutil
import sys
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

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


class ResourceUsage(BaseModel):
    cpu_percent: float
    memory_used_gb: float
    memory_total_gb: float
    memory_percent: float
    disk_used_gb: float
    disk_total_gb: float
    disk_percent: float
    timestamp: str


class GPUInfo(BaseModel):
    id: int
    name: str
    memory_total_gb: float
    memory_used_gb: float
    memory_percent: float
    utilization: int
    task_id: str | None
    temperature_c: int


class RunningTask(BaseModel):
    task_id: str
    worker_id: str
    progress: float
    status: str
    assigned_at: str | None = None
    interim_metrics: dict | None = None


class QueuedTask(BaseModel):
    task_id: str
    status: str
    priority: int = 0
    params: dict | None = None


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


def _try_pynvml_gpus() -> list[dict] | None:
    """Attempt to read real GPU info via pynvml. Returns None if unavailable."""
    try:
        import pynvml
        pynvml.nvmlInit()
        gpus = []
        device_count = pynvml.nvmlDeviceGetCount()
        for i in range(device_count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
            util = pynvml.nvmlDeviceGetUtilizationRates(handle)
            temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
            gpus.append({
                "id": i,
                "name": pynvml.nvmlDeviceGetName(handle),
                "memory_total_gb": round(mem.total / 1024**3, 1),
                "memory_used_gb": round(mem.used / 1024**3, 1),
                "utilization": util.gpu,
                "task_id": None,
                "temperature_c": temp,
            })
        pynvml.nvmlShutdown()
        return gpus
    except Exception:
        return None


def _no_gpus_available() -> list[dict]:
    """Return empty list when pynvml is not installed. Logs a warning on first call."""
    logger.debug("pynvml not installed or not available — GPU monitoring disabled")
    return []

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


@router.get("/gpus", response_model=list[GPUInfo])
async def system_gpus():
    """Return GPU information. Uses pynvml if available, otherwise returns mock data."""
    real = _try_pynvml_gpus()
    if real is not None:
        gpus = real
    else:
        gpus = _no_gpus_available()

    result = []
    for g in gpus:
        mem_pct = round(g["memory_used_gb"] / g["memory_total_gb"] * 100, 1) if g["memory_total_gb"] else 0
        result.append(GPUInfo(
            id=g["id"],
            name=g["name"],
            memory_total_gb=g["memory_total_gb"],
            memory_used_gb=g["memory_used_gb"],
            memory_percent=mem_pct,
            utilization=g["utilization"],
            task_id=g["task_id"],
            temperature_c=g["temperature_c"],
        ))
    return result


@router.get("/running-tasks")
async def running_tasks():
    """Return currently running tasks."""
    try:
        from backend.tasks.routes import list_tasks
        running = [t for t in list_tasks(None, "running")]
        return {"tasks": running, "total": len(running)}
    except (ImportError, ModuleNotFoundError):
        return {"tasks": [], "total": 0}


@router.get("/queued-tasks")
async def queued_tasks():
    """Return queued tasks."""
    try:
        from backend.tasks.routes import list_tasks
        queued = [t for t in list_tasks(None, "queued")]
        return {"tasks": queued, "total": len(queued)}
    except (ImportError, ModuleNotFoundError):
        return {"tasks": [], "total": 0}


@router.post("/migrate")
async def run_migrations():
    """Run pending database migrations explicitly.

    Instead of relying on import-time migrations, call this endpoint
    to apply pending schema changes. Returns created/skipped/failed counts.
    """
    try:
        from backend.factors.routes import run_migrations
        results = run_migrations()
        return {
            "status": "ok",
            "created": len(results["created"]),
            "skipped": len(results["skipped"]),
            "failed": len(results["failed"]),
            "details": results,
        }
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"Migration module unavailable: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Migration failed: {e}")
