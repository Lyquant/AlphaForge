"""Standalone training worker — runs on GPU machines, polls main server for tasks.

Deploy this directory to a GPU machine alongside the full AlphaForge repo.
The worker:
1. Registers itself with the main server (GPU info, available envs)
2. Polls for queued tasks via HTTP
3. Executes them locally using the worker's training environments
4. Reports progress and results back to the server

Usage:
    cd worker && pip install -e ..
    SERVER_URL=http://192.168.1.100:8200 WORKER_SECRET=<secret> python -m worker

Environment variables:
    SERVER_URL         Main server URL (required)
    WORKER_SECRET      Shared secret for X-Worker-Token auth (required)
    NODE_NAME          Worker display name (auto-generated if not set)
    POLL_INTERVAL      Seconds between task polls (default: 3)
    HEARTBEAT_INTERVAL Seconds between heartbeats (default: 30)
    TASK_TIMEOUT       Max seconds per task (default: 1800 = 30 min)
    LOG_LEVEL          Logging level (default: INFO)
"""

from __future__ import annotations

import importlib
import logging
import os
import platform
import random
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, Future

import httpx

logger = logging.getLogger("worker")

# ── Add project root to sys.path so worker can import backend.* ──
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# ---------------------------------------------------------------------------
# Config — reads from env vars with optional backend settings fetch
# ---------------------------------------------------------------------------

SERVER_URL = os.environ.get("SERVER_URL", "").rstrip("/")
WORKER_SECRET = os.environ.get("WORKER_SECRET", "")
# Use hostname as persistent worker name (not random UUID)
_DEFAULT_NODE_NAME = f"worker-{platform.node().split('.')[0]}" if platform.node() else "worker-local"
NODE_NAME = os.environ.get("NODE_NAME", _DEFAULT_NODE_NAME)
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()

# Concurrency — 0 means auto-detect based on hardware
MAX_CONCURRENT_TASKS = int(os.environ.get("MAX_CONCURRENT_TASKS", "0"))

# Worker defaults — read from backend settings if available, else env, else hardcoded
_DEFAULT_POLL_INTERVAL = 3
_DEFAULT_HEARTBEAT_INTERVAL = 30
_DEFAULT_TASK_TIMEOUT = 3600  # 60 minutes
_DEFAULT_MAX_ERRORS = 20


def _fetch_worker_settings() -> dict:
    """Fetch worker settings from backend API. Returns empty dict on failure."""
    try:
        resp = httpx.get(
            f"{SERVER_URL}/api/system/settings/worker",
            headers={"X-Worker-Token": WORKER_SECRET},
            timeout=5,
        )
        if resp.status_code == 200:
            return resp.json()
    except Exception:
        pass
    return {}


def _config_int(env_key: str, settings_key: str, default: int) -> int:
    """Read an int config: env var > backend settings > default."""
    env_val = os.environ.get(env_key)
    if env_val:
        return int(env_val)
    settings = _fetch_worker_settings()
    if settings and settings_key in settings:
        return int(settings[settings_key])
    return default


POLL_INTERVAL = _config_int("POLL_INTERVAL", "poll_interval_seconds", _DEFAULT_POLL_INTERVAL)
HEARTBEAT_INTERVAL = _config_int("HEARTBEAT_INTERVAL", "heartbeat_interval_seconds", _DEFAULT_HEARTBEAT_INTERVAL)
TASK_TIMEOUT = _config_int("TASK_TIMEOUT", "task_timeout_seconds", _DEFAULT_TASK_TIMEOUT)
MAX_ERRORS = _config_int("MAX_ERRORS", "max_errors", _DEFAULT_MAX_ERRORS)

# ── Local data management ──
MODELS_DIR = Path.home() / ".alphaforge" / "training" / "models"


def cleanup_old_data():
    """Remove stale local model files already uploaded to server.
    .pt files older than 24h are deleted — they are safe on the server."""
    now = time.time()
    models_dir = Path(MODELS_DIR)
    if models_dir.is_dir():
        for f in models_dir.iterdir():
            if f.suffix == ".pt" and f.is_file():
                age_hours = (now - f.stat().st_mtime) / 3600
                if age_hours > 24:
                    try:
                        f.unlink()
                        logger.info("Cleaned stale model: %s (%.1fh)", f.name, age_hours)
                    except OSError:
                        pass


running = True
_current_task_id: str | None = None  # tracked for graceful shutdown
_task_id_lock = threading.Lock()


def _handle_signal(signum, frame):
    global running
    running = False


signal.signal(signal.SIGINT, _handle_signal)
signal.signal(signal.SIGTERM, _handle_signal)

# ---------------------------------------------------------------------------
# GPU detection
# ---------------------------------------------------------------------------


def detect_gpu_info() -> dict:
    """Detect GPU info (NVIDIA only for now)."""
    result = {"gpu_count": 0, "gpu_name": "", "vram_mb": 0, "cuda_version": ""}
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            text=True, timeout=10,
        )
        lines = [l.strip() for l in out.strip().split("\n") if l.strip()]
        if lines:
            parts = lines[0].split(", ")
            if len(parts) >= 2:
                result["gpu_name"] = parts[0].strip()
                result["vram_mb"] = int(float(parts[1].replace(" MiB", "").replace(" MB", "")))
                result["gpu_count"] = len(lines)
    except Exception:
        pass

    try:
        import torch
        result["cuda_version"] = torch.version.cuda or ""
    except Exception:
        pass

    return result


def detect_system_info() -> dict:
    """Collect system resources for health monitoring."""
    info = {
        "hostname": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    }
    try:
        import psutil
        import shutil
        disk = shutil.disk_usage("/")
        info["disk_used_pct"] = round(disk.used / disk.total * 100, 1)
        info["disk_total_gb"] = round(disk.total / 1024**3, 1)
        mem = psutil.virtual_memory()
        info["memory"] = {
            "total_gb": round(mem.total / 1024**3, 1),
            "used_gb": round(mem.used / 1024**3, 1),
            "used_pct": mem.percent,
        }
        info["cpu"] = {
            "cpu_count": psutil.cpu_count(),
            "cpu_count_physical": psutil.cpu_count(logical=False) or psutil.cpu_count(),
            "cpu_pct": psutil.cpu_percent(interval=0),
            "cpu_freq": round(psutil.cpu_freq().current, 0) if psutil.cpu_freq() else 0,
        }
    except ImportError:
        pass
    return info


def compute_max_concurrent_tasks() -> dict:
    """Compute task concurrency limits based on available hardware.

    If MAX_CONCURRENT_TASKS env var is set (>0), uses that as override.
    Otherwise auto-detects based on CPU, RAM, GPU.

    Returns dict with:
    - max_concurrent_tasks: total max concurrent tasks
    - max_factor_tasks: max concurrent factor/HPO tasks (CPU-only)
    - max_rl_tasks: max concurrent RL training tasks (GPU or heavy CPU)
    - resource_summary: human-readable summary
    """
    import psutil

    cpu_count = psutil.cpu_count() or 4
    mem = psutil.virtual_memory()
    mem_gb = mem.total / 1024**3
    gpu_info = detect_gpu_info()
    gpu_count = gpu_info.get("gpu_count", 0)

    # Override from env var
    if MAX_CONCURRENT_TASKS > 0:
        max_concurrent = MAX_CONCURRENT_TASKS
        # Distribute: 75% factor tasks, 25% RL tasks (at least 1 each)
        max_rl_tasks = max(1, max_concurrent // 4)
        max_factor_tasks = max(1, max_concurrent - max_rl_tasks)
        return {
            "max_concurrent_tasks": max_concurrent,
            "max_factor_tasks": max_factor_tasks,
            "max_rl_tasks": max_rl_tasks,
            "resource_summary": f"{cpu_count} cores, {mem_gb:.1f}GB RAM, {gpu_count} GPU(s) [override={MAX_CONCURRENT_TASKS}]",
        }

    # Base limits
    max_factor_tasks = 1  # minimum
    max_rl_tasks = 1  # minimum (always sequential for RL)

    # Factor tasks: CPU-only, lightweight
    # Each factor task needs ~500MB RAM + 0.5 CPU core
    factor_mem_limit = int((mem_gb - 4) / 0.5)  # reserve 4GB for system
    factor_cpu_limit = max(1, cpu_count - 1)  # reserve 1 core for system
    max_factor_tasks = min(factor_mem_limit, factor_cpu_limit, 8)  # cap at 8

    # RL tasks: GPU-exclusive if available, otherwise CPU-heavy
    if gpu_count > 0:
        # One RL task per GPU (GPU memory is the bottleneck)
        max_rl_tasks = gpu_count
    else:
        # CPU-only RL: each RL task needs ~4GB RAM + 2 CPU cores
        rl_mem_limit = int((mem_gb - 6) / 4)  # reserve 6GB for system + factor tasks
        rl_cpu_limit = max(1, cpu_count // 2)
        max_rl_tasks = min(rl_mem_limit, rl_cpu_limit, 2)  # cap at 2 for CPU-only

    max_concurrent = max_factor_tasks + max_rl_tasks

    return {
        "max_concurrent_tasks": max_concurrent,
        "max_factor_tasks": max_factor_tasks,
        "max_rl_tasks": max_rl_tasks,
        "resource_summary": f"{cpu_count} cores, {mem_gb:.1f}GB RAM, {gpu_count} GPU(s)",
    }


def detect_available_envs() -> list[str]:
    """Check which training environments have their dependencies installed."""
    envs = []
    candidates = {
        "rl": ["stable_baselines3", "gymnasium"],
        "qlib": ["qlib"],
        "optuna": ["optuna"],
        "factor": [],
    }
    for name, deps in candidates.items():
        ok = True
        for dep in deps:
            try:
                importlib.import_module(dep)
            except ImportError:
                ok = False
                break
        if ok:
            envs.append(name)
    return envs


# ---------------------------------------------------------------------------
# Server communication
# ---------------------------------------------------------------------------


class WorkerClient:
    """HTTP client for communicating with the main server."""

    def __init__(self, server_url: str, worker_secret: str):
        self.base = server_url
        self.node_id: str | None = None
        self.jwt_token: str | None = None  # JWT token from registration
        self.secret = worker_secret  # Used ONLY for initial registration
        self.client = httpx.Client(timeout=30)
        # Set secret header ONLY for the initial register call
        if self.secret:
            self.client.headers["X-Worker-Token"] = self.secret

    def _switch_to_jwt(self):
        """Switch from X-Worker-Token to Bearer JWT after registration."""
        if self.jwt_token:
            self.client.headers.pop("X-Worker-Token", None)
            self.client.headers["Authorization"] = f"Bearer {self.jwt_token}"

    def _retry(self, fn, max_retries=5, base_delay=2.0):
        """Execute fn() with exponential backoff + jitter on failure."""
        import random
        for attempt in range(max_retries):
            try:
                return fn()
            except Exception as e:
                if attempt == max_retries - 1:
                    raise
                delay = base_delay * (2 ** attempt) + random.uniform(0, 1)
                logger.warning("Request failed, retry %d/%d in %.1fs: %s", attempt + 1, max_retries, delay, e)
                time.sleep(delay)

    def check_exclusive(self) -> bool:
        """Check if another worker is already running on this host.
        If so, refuse to start — one worker per machine."""
        try:
            resp = self.client.get(
                f"{self.base}/api/training/nodes",
                timeout=5,
            )
            if resp.status_code == 200:
                nodes = resp.json()
                hostname = platform.node()
                for n in nodes:
                    if n.get("hostname") == hostname and n.get("status") in ("online", "busy"):
                        logger.warning(
                            "Worker %s (%s) already running on %s. "
                            "Only one worker per machine is allowed. Exiting.",
                            n.get("name"), n.get("id"), hostname,
                        )
                        return False
            return True
        except Exception as e:
            logger.warning("Exclusivity check failed: %s — proceeding anyway", e)
            return True

    def register(self) -> str:
        gpu_info = detect_gpu_info()
        envs = detect_available_envs()
        system_info = detect_system_info()
        capacity = compute_max_concurrent_tasks()

        resp = self.client.post(
            f"{self.base}/api/training/nodes/register",
            json={
                "name": NODE_NAME,
                "hostname": platform.node(),
                "gpu_info": gpu_info,
                "envs": envs,
                "system_info": {**system_info, **capacity},
                "max_concurrent_tasks": capacity["max_concurrent_tasks"],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        self.node_id = data["node_id"]

        # Switch to JWT authentication after registration
        self.jwt_token = data.get("token")
        if self.jwt_token:
            self._switch_to_jwt()
            logger.info("Switched to JWT authentication")

            # Clean up stale active tasks from previous runs
            try:
                r = self.client.post(
                    f"{self.base}/api/training/nodes/{self.node_id}/cleanup-active",
                    timeout=10,
                )
                if r.status_code == 200:
                    cleaned = r.json().get("cleaned", 0)
                    if cleaned > 0:
                        logger.info("Cleaned up %d stale active tasks", cleaned)
            except Exception as e:
                logger.debug("Cleanup active tasks failed: %s", e)

        logger.info(
            "Registered as %s (%s) — GPUs: %s, Envs: %s, Capacity: %s",
            self.node_id, data["name"],
            gpu_info.get("gpu_name", "none"), envs,
            capacity["resource_summary"],
        )
        return self.node_id

    def unregister(self) -> None:
        if not self.node_id:
            return
        try:
            self.client.post(f"{self.base}/api/training/nodes/{self.node_id}/unregister")
        except Exception:
            pass
        logger.info("Unregistered %s", self.node_id)

    def heartbeat(self) -> bool:
        if not self.node_id:
            return False
        try:
            system_info = detect_system_info()
            self._retry(
                lambda: self.client.post(
                    f"{self.base}/api/training/nodes/{self.node_id}/heartbeat",
                    json={"system_info": system_info},
                ).raise_for_status(),
                max_retries=3,
                base_delay=1.0,
            )
            return True
        except Exception:
            return False

    def poll_task(self) -> dict | None:
        if not self.node_id:
            return None
        resp = self.client.get(f"{self.base}/api/training/nodes/{self.node_id}/poll")
        resp.raise_for_status()
        data = resp.json()
        return data.get("task")

    def report_progress(self, task_id: str, progress: float, stage: str = "",
                         stage_progress: float = 0, detail: str = "",
                         cpu_pct: float = 0, mem_pct: float = 0,
                         eta: float = 0) -> bool:
        """Report task progress with structured detail."""
        if not self.node_id:
            return False
        try:
            payload = {
                "task_id": task_id,
                "progress": progress,
                "stage": stage,
                "stage_progress": stage_progress,
                "progress_detail": detail,
                "worker_cpu": cpu_pct or 0,
                "worker_memory": mem_pct or 0,
                "eta_seconds": eta or 0,
            }
            self._retry(
                lambda: self.client.post(
                    f"{self.base}/api/training/nodes/{self.node_id}/progress",
                    json=payload,
                ).raise_for_status(),
                max_retries=3,
                base_delay=1.0,
            )
            return True
        except Exception:
            return False

    def upload_model(self, task_id: str, artifact_path: str) -> str:
        """Upload a trained model file to the server. Returns server-side path.
        Deletes local file after successful upload to prevent disk bloat."""
        if not artifact_path or not os.path.isfile(artifact_path):
            return ""
        try:
            with open(artifact_path, "rb") as f:
                files = {"file": (f"{task_id}.pt", f, "application/octet-stream")}
                resp = self.client.post(
                    f"{self.base}/api/training/nodes/{self.node_id}/upload-model",
                    params={"task_id": task_id},
                    files=files,
                    timeout=30,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    logger.info("Uploaded model for %s: %s (%d bytes)", task_id, data.get("path", ""), data.get("size", 0))
                    # Clean up local file after successful upload
                    try:
                        os.remove(artifact_path)
                        logger.debug("Deleted local model %s", artifact_path)
                    except OSError:
                        pass
                    return data.get("path", "")
                else:
                    logger.warning("Model upload failed: %s", resp.text)
                    return ""
        except Exception as e:
            logger.error("Model upload error: %s", e)
            return ""

    def report_result(self, task_id: str, status: str, metrics: dict, error: str, duration: float,
                      artifact_path: str = "") -> bool:
        if not self.node_id:
            return False
        # Convert numpy types to native Python for JSON serialization
        def _sanitize(obj):
            import numpy as np
            if isinstance(obj, dict):
                return {k: _sanitize(v) for k, v in obj.items()}
            elif isinstance(obj, (list, tuple)):
                return [_sanitize(v) for v in obj]
            elif isinstance(obj, (np.integer,)):
                return int(obj)
            elif isinstance(obj, (np.floating,)):
                return float(obj)
            elif isinstance(obj, np.ndarray):
                return obj.tolist()
            return obj
        try:
            payload = {
                "task_id": task_id,
                "status": status,
                "metrics": _sanitize(metrics),
                "error": error,
                "duration_seconds": float(duration),
            }
            if artifact_path:
                payload["artifact_path"] = artifact_path
            self._retry(
                lambda: self.client.post(
                    f"{self.base}/api/training/nodes/{self.node_id}/result",
                    json=payload,
                ).raise_for_status(),
                max_retries=5,
                base_delay=2.0,
            )
            return True
        except Exception:
            logger.error("Failed to report result for task %s after retries", task_id)
            return False


# ---------------------------------------------------------------------------
# Local task executor — loads training envs from this directory only
# ---------------------------------------------------------------------------


class LocalExecutor:
    """Loads training environments from local envs/ directory."""

    def __init__(self, server_url: str = "", auth_token: str = "", node_id: str = ""):
        self._envs: dict = {}
        self.server_url = server_url
        self.auth_token = auth_token
        self.node_id = node_id
        self._init_envs()

    def _init_envs(self):
        env_imports = {
            "rl": ("envs.rl_env", "RLEnv"),
            "qlib": ("envs.qlib_env", "QlibEnv"),
            "optuna": ("envs.optuna_env", "OptunaEnv"),
            "factor": ("envs.factor_env", "FactorEnv"),
        }
        for name, (module_path, class_name) in env_imports.items():
            try:
                mod = importlib.import_module(module_path)
                cls = getattr(mod, class_name)
                # FactorEnv needs server info for HTTP data fetching
                if name == "factor":
                    self._envs[name] = cls(
                        server_url=self.server_url,
                        auth_token=self.auth_token,
                        node_id=self.node_id,
                    )
                else:
                    self._envs[name] = cls()
                logger.info("Environment '%s' loaded", name)
            except Exception as e:
                logger.info("Environment '%s' skipped: %s", name, e)

    def execute(self, task_id: str, env_name: str, params: dict, timeout: int = 1800,
                progress_callback=None) -> dict:
        """Execute task in a thread with timeout. Raises TimeoutError if exceeded."""
        if env_name not in self._envs:
            raise RuntimeError(f"Unknown training environment: {env_name}")

        # Re-create env with task_id as run_id so model file is unique per task
        module_path, class_name = {
            "rl": ("envs.rl_env", "RLEnv"),
            "qlib": ("envs.qlib_env", "QlibEnv"),
            "optuna": ("envs.optuna_env", "OptunaEnv"),
            "factor": ("envs.factor_env", "FactorEnv"),
        }.get(env_name, (None, None))
        if module_path is None:
            raise RuntimeError(f"Unknown environment: {env_name}")

        mod = importlib.import_module(module_path)
        cls = getattr(mod, class_name)
        env = cls(run_id=task_id)
        result_holder: list = []
        error_holder: list = []

        def _run():
            try:
                start = time.time()
                data_path = params.pop("data_path", None)
                metrics, artifacts = env.run(params, data_path=data_path, progress_callback=progress_callback)
                duration = time.time() - start
                result_holder.append({"metrics": metrics, "artifacts": artifacts, "duration_seconds": duration})
            except Exception as e:
                error_holder.append(e)

        thread = threading.Thread(target=_run, daemon=True, name=f"task-{task_id}")
        thread.start()
        thread.join(timeout=timeout)

        if thread.is_alive():
            # Attempt GPU memory cleanup before abandoning the daemon thread
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception:
                pass
            raise TimeoutError(f"Task {task_id} exceeded {timeout}s timeout — killed")

        if error_holder:
            raise error_holder[0]

        if not result_holder:
            raise RuntimeError(f"Task {task_id} completed but produced no result")

        return result_holder[0]


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

client = WorkerClient(SERVER_URL, WORKER_SECRET) if SERVER_URL else None


def execute_task(task: dict, executor, client: WorkerClient) -> None:
    """Execute a single training task and report the result.

    A background thread sends heartbeats during execution so the node
    doesn't appear stale to the server while a long-running task is active.
    """
    global _current_task_id
    task_id = task["id"]
    env_name = task.get("env", "rl")
    params = task.get("params", {})
    with _task_id_lock:
        _current_task_id = task_id

    logger.info("Starting task %s (env=%s, params=%s)", task_id, env_name, params)

    # Background heartbeat thread — fires every HEARTBEAT_INTERVAL
    heartbeat_stop = threading.Event()

    def _bg_heartbeat():
        while not heartbeat_stop.is_set():
            heartbeat_stop.wait(HEARTBEAT_INTERVAL)
            if heartbeat_stop.is_set():
                break
            if not client.heartbeat():
                logger.warning("Background heartbeat failed")

    hb_thread = threading.Thread(target=_bg_heartbeat, daemon=True, name="heartbeat-bg")
    hb_thread.start()

    try:
        start_time = time.time()
        env_stage = [""]

        # Throttle state shared across progress_cb calls
        import time
        _throttle = {"last": time.time() - 10}  # Allow first call immediately

        def progress_cb(pct: float, stage: str = "", detail: str = ""):
            """Throttled progress reporting — max once per 5 seconds."""
            import time
            now = time.time()
            if now - _throttle["last"] < 5.0:
                return  # Skip — too soon
            _throttle["last"] = now

            if stage:
                env_stage[0] = stage
            try:
                import psutil
                cpu = psutil.cpu_percent(interval=0.1)
                mem = psutil.virtual_memory().percent
            except Exception:
                cpu, mem = 0, 0
            client.report_progress(
                task_id, pct,
                stage=stage or env_stage[0],
                stage_progress=pct,
                detail=detail,
                cpu_pct=cpu, mem_pct=mem,
            )
        result = executor.execute(task_id, env_name, params, timeout=TASK_TIMEOUT,
                                  progress_callback=progress_cb)
        duration = result["duration_seconds"]
        metrics = result.get("metrics", {})
        artifacts = result.get("artifacts", [])
        artifact_path = artifacts[0] if artifacts else ""
        # Upload model file to server before reporting result
        server_path = client.upload_model(task_id, artifact_path) if artifact_path else ""
        logger.info("Task %s completed in %.1fs (model: %s)", task_id, duration, server_path or "none")
        client.report_result(task_id, "completed", metrics, "", duration, server_path or artifact_path)
    except TimeoutError as e:
        duration = time.time() - start_time
        logger.error("Task %s timed out: %s", task_id, e)
        client.report_result(task_id, "failed", {}, str(e), duration)
    except Exception as e:
        duration = time.time() - start_time
        logger.exception("Task %s failed: %s", task_id, e)
        client.report_result(task_id, "failed", {}, str(e), duration)
    finally:
        heartbeat_stop.set()
        hb_thread.join(timeout=5)
        with _task_id_lock:
            _current_task_id = None


def run():
    global running
    logging.basicConfig(
        level=getattr(logging, LOG_LEVEL, logging.INFO),
        format="%(asctime)s [worker] %(levelname)s %(message)s",
    )

    if not SERVER_URL:
        logger.error("SERVER_URL environment variable is required")
        logger.info("Usage: SERVER_URL=http://192.168.1.100:8200 python worker.py")
        sys.exit(1)

    if not WORKER_SECRET:
        logger.error("WORKER_SECRET environment variable is required")
        logger.info("Generate one: python -c \"import secrets; print(secrets.token_hex(32))\"")
        sys.exit(1)

    # Exclusivity check: only one worker per machine
    if not client.check_exclusive():
        sys.exit(1)

    # Register with main server — retry on failure instead of exiting
    max_reg_retries = 10
    for attempt in range(max_reg_retries):
        try:
            client.register()
            break
        except Exception as e:
            if attempt == max_reg_retries - 1:
                logger.error("Failed to register with server at %s after %d attempts: %s", SERVER_URL, max_reg_retries, e)
                time.sleep(30)
                sys.exit(1)
            delay = 5 * (2 ** attempt)
            logger.warning("Registration failed (attempt %d/%d), retrying in %ds: %s", attempt + 1, max_reg_retries, delay, e)
            time.sleep(delay)

    # Create local task executor (pass server info for HTTP data fetching)
    executor = LocalExecutor(
        server_url=SERVER_URL,
        auth_token=client.jwt_token or "",
        node_id=client.node_id or "",
    )
    logger.info("Loaded %d environments: %s", len(executor._envs), list(executor._envs.keys()))

    # Thread pool for concurrent task execution
    # Max workers = max_concurrent_tasks from registration (computed from hardware)
    capacity = compute_max_concurrent_tasks()
    max_workers = capacity["max_concurrent_tasks"]
    task_pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="task")

    # Track active tasks: task_id -> Future
    active_tasks: dict[str, dict] = {}

    last_heartbeat = time.time()
    last_task_time = time.time()
    last_cleanup = time.time()
    poll_errors = 0

    logger.info("Worker started — max %d concurrent tasks, polling every %ds, heartbeat every %ds",
                max_workers, POLL_INTERVAL, HEARTBEAT_INTERVAL)

    while running:
        now = time.time()

        # Heartbeat
        if now - last_heartbeat >= HEARTBEAT_INTERVAL:
            ok = client.heartbeat()
            if not ok:
                logger.warning("Heartbeat failed")
            last_heartbeat = now

        # Check completed tasks
        completed_task_ids = []
        for task_id, task_info in list(active_tasks.items()):
            future = task_info["future"]
            if future.done():
                completed_task_ids.append(task_id)

        for task_id in completed_task_ids:
            task_info = active_tasks.pop(task_id)
            future = task_info["future"]
            try:
                result = future.result()
                duration = result.get("duration", result.get("duration_seconds", 0))
                metrics = result.get("metrics", {})
                server_path = result.get("server_path", "")
                logger.info("Task %s completed in %.1fs (model: %s)", task_id, duration, server_path or "none")
                client.report_result(task_id, "completed", metrics, "", duration, server_path)
            except Exception as e:
                logger.exception("Task %s failed: %s", task_id, e)
                try:
                    client.report_result(task_id, "failed", {}, str(e), 0)
                except Exception:
                    pass

        # Cleanup stale local models every 6 hours
        if now - last_cleanup >= 21600:
            cleanup_old_data()
            last_cleanup = now

        # Poll for new tasks
        if now - last_task_time >= POLL_INTERVAL:
            try:
                task = client.poll_task()
                poll_errors = 0
                if task:
                    last_task_time = now
                    task_id = task["id"]

                    # Skip if already running
                    if task_id in active_tasks:
                        continue

                    # Submit task to thread pool
                    task_env = task.get("env", "")
                    task_params = task.get("params", {})
                    task_name = task.get("name", "")
                    task_type = task.get("type", "")

                    logger.info("Submitting task %s (%s, type=%s) — active: %d/%d",
                               task_id, task_name, task_type, len(active_tasks), max_workers)

                    with _task_id_lock:
                        _current_task_id = task_id  # For shutdown tracking

                    future = task_pool.submit(
                        _execute_task_in_thread, task_id, task_env, task_params, executor, client
                    )
                    active_tasks[task_id] = {
                        "future": future,
                        "name": task_name,
                        "type": task_type,
                        "submitted_at": now,
                    }
                    time.sleep(0.5)  # Small cooldown between task submissions
                else:
                    time.sleep(POLL_INTERVAL)
            except Exception as e:
                poll_errors += 1
                if poll_errors >= MAX_ERRORS:
                    logger.error("Too many consecutive poll errors (%d), shutting down", poll_errors)
                    running = False
                    break
                backoff = min(POLL_INTERVAL * (2 ** poll_errors), 60) + random.uniform(0, 2)
                logger.warning("Poll error %d/%d: %s, backing off %.1fs", poll_errors, MAX_ERRORS, e, backoff)
                time.sleep(backoff)
        else:
            time.sleep(0.5)

    # Graceful shutdown — report in-progress tasks as failed
    logger.info("Shutting down... waiting for %d active tasks to complete or fail", len(active_tasks))
    for task_id, task_info in active_tasks.items():
        future = task_info["future"]
        if not future.done():
            future.cancel()
            try:
                client.report_result(task_id, "failed", {}, "Worker shut down", 0)
            except Exception:
                pass

    task_pool.shutdown(wait=False)
    logger.info("Worker shutting down...")
    client.unregister()


def _execute_task_in_thread(task_id, env_name, params, executor, client):
    """Execute a task in a thread pool worker. Returns the result dict."""
    start_time = time.time()
    env_stage = [""]

    def progress_cb(pct: float, stage: str = "", detail: str = ""):
        if stage:
            env_stage[0] = stage
        try:
            import psutil
            cpu = psutil.cpu_percent(interval=0.1)
            mem = psutil.virtual_memory().percent
        except Exception:
            cpu, mem = 0, 0
        client.report_progress(
            task_id, pct,
            stage=stage or env_stage[0],
            stage_progress=pct,
            detail=detail,
            cpu_pct=cpu, mem_pct=mem,
        )

    result = executor.execute(task_id, env_name, params, timeout=TASK_TIMEOUT,
                              progress_callback=progress_cb)
    duration = result.get("duration_seconds", time.time() - start_time)
    metrics = result.get("metrics", {})
    artifacts = result.get("artifacts", [])
    artifact_path = artifacts[0] if artifacts else ""
    # Upload model
    server_path = client.upload_model(task_id, artifact_path) if artifact_path else ""
    logger.info("Task %s completed in %.1fs", task_id, duration)
    # Return result for main loop to report — don't report here
    return {**result, "server_path": server_path or artifact_path, "duration": duration}


if __name__ == "__main__":
    run()
