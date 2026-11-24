"""Isolated execution of user-authored Python.

The API process never executes user code. Each run spawns a dedicated worker
interpreter, which applies resource limits and installs an audit hook before
the user source is compiled. This is defence in depth: production deployments
must add OS-level isolation (systemd sandboxing, bubblewrap/nsjail or a
container).
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import logging
import os
import pickle
import resource
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from backend.runtime.outputs import OutputLimits
from backend.runtime.validator import ALLOWED_IMPORTS, assert_valid

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]

DEFAULT_TIMEOUT = 10.0
DEFAULT_STRATEGY_TIMEOUT = 30.0
DEFAULT_LIMITS = {
    "cpu_seconds": 5,
    "memory_mb": 1024,
    "max_points": 20_000,
    "max_file_bytes": 1_000_000,
    "max_open_files": 64,
}
DEFAULT_MAX_CONCURRENCY = int(os.getenv("SCRIPT_MAX_CONCURRENCY", "6"))
DEFAULT_QUEUE_TIMEOUT = float(os.getenv("SCRIPT_QUEUE_TIMEOUT", "15"))

_runtime: dict[str, Any] = {
    "limits": dict(DEFAULT_LIMITS),
    "indicator_timeout": DEFAULT_TIMEOUT,
    "strategy_timeout": DEFAULT_STRATEGY_TIMEOUT,
}


class _Limiter:
    """Caps how many worker processes run at once; the rest queue."""

    def __init__(self, max_concurrency: int, queue_timeout: float):
        self._lock = threading.Lock()
        self._semaphore = threading.BoundedSemaphore(max(1, int(max_concurrency)))
        self._max = max(1, int(max_concurrency))
        self._queue_timeout = max(0.0, float(queue_timeout))
        self._active = 0

    def configure(self, max_concurrency: int, queue_timeout: float) -> None:
        limit = max(1, min(64, int(max_concurrency)))
        with self._lock:
            self._max = limit
            self._queue_timeout = max(0.0, float(queue_timeout))
            self._semaphore = threading.BoundedSemaphore(limit)

    @property
    def max_concurrency(self) -> int:
        with self._lock:
            return self._max

    @property
    def queue_timeout(self) -> float:
        with self._lock:
            return self._queue_timeout

    def acquire(self) -> threading.BoundedSemaphore:
        with self._lock:
            semaphore = self._semaphore
            timeout = self._queue_timeout
            limit = self._max
        if not semaphore.acquire(timeout=timeout):
            raise SandboxBusy(f"too many concurrent scripts (limit {limit}); retry in a moment")
        with self._lock:
            self._active += 1
        return semaphore

    def release(self, semaphore: threading.BoundedSemaphore) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)
        semaphore.release()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "max_concurrency": self._max,
                "queue_timeout_seconds": self._queue_timeout,
                "active": self._active,
            }


_limiter = _Limiter(DEFAULT_MAX_CONCURRENCY, DEFAULT_QUEUE_TIMEOUT)


def configure(
    *,
    max_concurrency: int | None = None,
    queue_timeout: float | None = None,
    indicator_timeout: float | None = None,
    strategy_timeout: float | None = None,
    limits: dict[str, Any] | None = None,
) -> None:
    """Reconfigure the limiter and defaults without a restart."""
    if max_concurrency is not None or queue_timeout is not None:
        _limiter.configure(
            max_concurrency if max_concurrency is not None else _limiter.max_concurrency,
            queue_timeout if queue_timeout is not None else _limiter.queue_timeout,
        )
    if indicator_timeout is not None:
        _runtime["indicator_timeout"] = max(1.0, float(indicator_timeout))
    if strategy_timeout is not None:
        _runtime["strategy_timeout"] = max(1.0, float(strategy_timeout))
    if limits:
        for key in DEFAULT_LIMITS:
            value = limits.get(key)
            if value is not None:
                _runtime["limits"][key] = int(value)


def configure_from_settings(section: dict[str, Any]) -> None:
    scripts = (section or {}).get("scripts") or {}
    configure(
        max_concurrency=scripts.get("max_concurrency"),
        queue_timeout=scripts.get("queue_timeout_seconds"),
        indicator_timeout=scripts.get("indicator_timeout_seconds"),
        strategy_timeout=scripts.get("strategy_timeout_seconds"),
        limits={key: scripts.get(key) for key in DEFAULT_LIMITS},
    )


_BLOCKED_PREFIXES = (
    "socket.",
    "subprocess.",
    "ctypes.",
    "urllib.",
    "http.client",
    "shutil.",
    "pty.",
    "os.exec",
    "os.spawn",
    "os.posix_spawn",
    "os.fork",
)

_BLOCKED_EVENTS = {
    "os.system",
    "os.kill",
    "os.killpg",
    "os.remove",
    "os.rename",
    "os.mkdir",
    "os.rmdir",
    "os.chmod",
    "os.chown",
    "os.link",
    "os.symlink",
    "os.truncate",
    "os.utime",
    "os.chflags",
    "os.setxattr",
    "os.removexattr",
}


class SandboxError(RuntimeError):
    """Raised when a sandboxed run fails, times out or violates a limit."""


class SandboxBusy(SandboxError):
    """Raised when the concurrency limiter cannot grant a slot in time."""


def _read_roots() -> tuple[str, ...]:
    roots = {
        os.path.realpath(sys.prefix),
        os.path.realpath(sys.base_prefix),
        "/usr",
        "/System",
        "/Library",
        "/opt",
        "/private/tmp",
        "/tmp",
    }
    return tuple(sorted(root for root in roots if root))


_READ_ROOTS = _read_roots()


def _path_allowed(path: str) -> bool:
    try:
        real = os.path.realpath(path)
    except OSError:
        return False
    return any(real == root or real.startswith(root + os.sep) for root in _READ_ROOTS)


def _audit_hook(event: str, args: tuple[Any, ...]) -> None:
    for prefix in _BLOCKED_PREFIXES:
        if event.startswith(prefix):
            raise PermissionError(f"{event} is not allowed in user scripts")
    if event in _BLOCKED_EVENTS:
        raise PermissionError(f"{event} is not allowed in user scripts")
    if event == "open":
        path = args[0] if args else ""
        mode = str(args[1]) if len(args) > 1 else ""
        if any(character in mode for character in "wax+"):
            raise PermissionError("writing files is not allowed in user scripts")
        if isinstance(path, (str, bytes, os.PathLike)):
            text = os.fsdecode(os.fspath(path))
            if not _path_allowed(text):
                raise PermissionError(f"reading '{text}' is not allowed in user scripts")
    elif event == "import":
        name = str(args[0]) if args else ""
        if name.split(".", 1)[0] not in ALLOWED_IMPORTS:
            raise ImportError(f"import of '{name}' is not allowed in user scripts")


def _apply_limits(limits: dict[str, Any]) -> None:
    cpu = int(limits.get("cpu_seconds") or DEFAULT_LIMITS["cpu_seconds"])
    memory = int(limits.get("memory_mb") or DEFAULT_LIMITS["memory_mb"])
    files = int(limits.get("max_open_files") or DEFAULT_LIMITS["max_open_files"])
    file_bytes = int(limits.get("max_file_bytes") or DEFAULT_LIMITS["max_file_bytes"])
    for name, soft, hard in (
        (resource.RLIMIT_CPU, cpu, cpu + 1),
        (resource.RLIMIT_AS, memory * 1024 * 1024, memory * 1024 * 1024),
        (resource.RLIMIT_NOFILE, files, files),
        (resource.RLIMIT_FSIZE, file_bytes, file_bytes),
        (resource.RLIMIT_NPROC, 16, 16),
    ):
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(name, (soft, hard))


def sandbox_mode() -> str:
    return (os.environ.get("SCRIPT_SANDBOX") or "process").strip().lower()


def _bwrap_available() -> bool:
    return shutil.which("bwrap") is not None


def effective_mode() -> str:
    requested = sandbox_mode()
    if requested == "bwrap" and _bwrap_available():
        return "bwrap"
    return "process"


def _worker_command() -> list[str]:
    base = [sys.executable, "-m", "backend.runtime.worker"]
    if effective_mode() != "bwrap":
        return base
    command = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
    ]
    for path in ("/usr", "/lib", "/lib64", "/bin", "/sbin", "/etc", "/sys"):
        if os.path.exists(path):
            command += ["--ro-bind", path, path]
    for path in {str(ROOT), os.path.realpath(sys.prefix), os.path.realpath(sys.base_prefix)}:
        command += ["--ro-bind", path, path]
    command += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--chdir", str(ROOT), "--"]
    return command + base


def info() -> dict[str, Any]:
    """The isolation actually in force, for health checks and the API."""
    requested = sandbox_mode()
    effective = effective_mode()
    warning = None
    if requested == "bwrap" and effective != "bwrap":
        warning = "bwrap was requested but is not installed; running with process isolation"
    snapshot = _limiter.snapshot()
    return {
        "requested": requested,
        "effective": effective,
        "warning": warning,
        **snapshot,
        "limits": dict(_runtime["limits"]),
        "timeouts": {
            "indicator": _runtime["indicator_timeout"],
            "strategy": _runtime["strategy_timeout"],
        },
    }


def _worker_env() -> dict[str, str]:
    keep = ("PATH", "LANG", "LC_ALL", "TMPDIR", "HOME", "SYSTEMROOT")
    env = {key: os.environ[key] for key in keep if key in os.environ}
    existing = os.environ.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing if existing else "")
    env["PYTHONUNBUFFERED"] = "1"
    if effective_mode() == "bwrap":
        env["HOME"] = "/tmp"
        env["TMPDIR"] = "/tmp"
    return env


def _execute(job: dict[str, Any], timeout: float) -> dict[str, Any]:
    try:
        payload = pickle.dumps(job, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception as exc:
        raise SandboxError(f"could not prepare the run: {exc}") from None
    semaphore = _limiter.acquire()
    try:
        completed = subprocess.run(
            _worker_command(),
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=str(ROOT),
            env=_worker_env(),
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise SandboxError(f"the script did not finish within {timeout:g}s") from None
    finally:
        _limiter.release(semaphore)
    if not completed.stdout:
        raise SandboxError(f"the sandbox exited with code {completed.returncode}")
    try:
        message = pickle.loads(completed.stdout)
    except Exception:
        raise SandboxError("the sandbox returned an unreadable result") from None
    if not isinstance(message, dict):
        raise SandboxError("the sandbox returned an invalid result")
    if "error" in message:
        raise SandboxError(str(message["error"]))
    result = message.get("ok")
    if not isinstance(result, dict):
        raise SandboxError("the sandbox returned an invalid result")
    return result


def run_script(
    *,
    source: str,
    fields: dict[str, Any],
    timestamps: list[str],
    symbol: str,
    timeframe: str,
    input_values: dict[str, Any] | None = None,
    security: dict[str, Any] | None = None,
    syminfo: dict[str, Any] | None = None,
    limits: dict[str, Any] | None = None,
    output_limits: OutputLimits | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Run one indicator in an isolated worker process and return its outputs."""
    assert_valid(source)
    timeout = float(_runtime["indicator_timeout"] if timeout is None else timeout)
    effective = {**_runtime["limits"], **(limits or {})}
    if len(timestamps) > int(effective["max_points"]):
        raise SandboxError(f"at most {effective['max_points']} bars per run")
    return _execute(
        {
            "mode": "indicator",
            "source": source,
            "fields": fields,
            "timestamps": timestamps,
            "symbol": symbol,
            "timeframe": timeframe,
            "input_values": input_values or {},
            "security": security or {},
            "syminfo": syminfo or {},
            "limits": effective,
            "output_limits": output_limits,
        },
        timeout,
    )


def run_strategy(
    *,
    source: str,
    panels: dict[str, Any],
    dates: list[str],
    symbols: list[str],
    rebalance_dates: list[str],
    input_values: dict[str, Any] | None = None,
    limits: dict[str, Any] | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Run one strategy over a cross-sectional panel."""
    assert_valid(source)
    timeout = float(_runtime["strategy_timeout"] if timeout is None else timeout)
    return _execute(
        {
            "mode": "strategy",
            "source": source,
            "panels": panels,
            "dates": dates,
            "symbols": symbols,
            "rebalance_dates": rebalance_dates,
            "input_values": input_values or {},
            "limits": {**_runtime["limits"], **(limits or {})},
        },
        timeout,
    )


def describe_source(source: str, *, timeout: float | None = None) -> dict[str, Any]:
    """Compile and instantiate a script with no data to read its metadata."""
    assert_valid(source)
    timeout = float(_runtime["indicator_timeout"] if timeout is None else timeout)
    result = _execute({"mode": "describe", "source": source, "limits": _runtime["limits"]}, timeout)
    meta = result.get("meta")
    if not isinstance(meta, dict):
        raise SandboxError("the script returned no metadata")
    return meta


def benchmark(*, workers: int = 4, bars: int = 160) -> dict[str, Any]:
    """Run N trivial indicators concurrently and report the observed capacity."""
    import numpy as np

    workers = max(1, min(16, int(workers)))
    bars = max(20, min(2000, int(bars)))
    close = np.linspace(10.0, 100.0, bars)
    fields = {
        "open": close,
        "high": close + 0.5,
        "low": close - 0.5,
        "close": close,
        "volume": np.full(bars, 1000.0),
        "amount": close * 1000.0,
    }
    timestamps = [f"2025-{1 + (index // 28):02d}-{1 + (index % 28):02d}" for index in range(bars)]
    source = (
        "from alphaforge.runtime import indicator\n\n"
        "@indicator(key='probe', label='Probe')\n"
        "class Probe:\n"
        "    def on_bar(self, bar, ctx):\n"
        "        ctx.plot('sma', ctx.ta.sma(20))\n"
    )
    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        list(
            pool.map(
                lambda _: run_script(
                    source=source,
                    fields=fields,
                    timestamps=timestamps,
                    symbol="BENCH",
                    timeframe="1d",
                ),
                range(workers),
            )
        )
    wall = time.perf_counter() - started
    snapshot = _limiter.snapshot()
    return {
        "workers": workers,
        "bars": bars,
        "wall_ms": int(wall * 1000),
        "per_run_ms": int(wall / workers * 1000),
        "throughput_per_second": round(workers / wall, 2),
        "max_concurrency": snapshot["max_concurrency"],
        "active_after": snapshot["active"],
    }


__all__ = [
    "DEFAULT_LIMITS",
    "DEFAULT_MAX_CONCURRENCY",
    "DEFAULT_QUEUE_TIMEOUT",
    "DEFAULT_STRATEGY_TIMEOUT",
    "DEFAULT_TIMEOUT",
    "SandboxBusy",
    "SandboxError",
    "benchmark",
    "configure",
    "configure_from_settings",
    "describe_source",
    "effective_mode",
    "info",
    "run_script",
    "run_strategy",
]
