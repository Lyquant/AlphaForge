"""Process-isolated execution for user-authored strategy code.

QuantDinger runs strategy code in a separate containerised worker. AlphaForge
keeps its no-container deployment, so the same boundary is drawn with a
spawned child process: the child holds no database or network handle, runs
with CPU/file-size limits, and the parent enforces a wall-clock timeout and
kills it. This is process isolation, not a hardened OS sandbox — Python-level
reflection can still escape. Code authoring therefore requires the ``register``
scope and is intended for trusted operators only.
"""

from __future__ import annotations

import contextlib
import logging
import multiprocessing as mp
import os
import sys
import time
import traceback
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULT_CALL_TIMEOUT = float(os.getenv("CODE_CALL_TIMEOUT_SECONDS", "5"))
_DEFAULT_TOTAL_TIMEOUT = float(os.getenv("CODE_RUN_TIMEOUT_SECONDS", "300"))


class CodeRuntimeError(RuntimeError):
    """A user-code failure, timeout, or sandbox violation."""

    def __init__(
        self,
        message: str,
        *,
        kind: str = "runtime",
        line: int | None = None,
        traceback_text: str = "",
        issues: list[dict] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.line = line
        self.traceback_text = traceback_text
        self.issues = issues or []


def _apply_limits() -> None:
    try:
        import resource

        cpu = int(os.getenv("CODE_CPU_SECONDS", "300"))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
    except Exception:  # pragma: no cover - platform dependent
        logger.debug("could not apply resource limits", exc_info=True)


def _error_payload(exc: BaseException) -> dict:
    line = None
    for frame in traceback.extract_tb(exc.__traceback__):
        if frame.filename == "<strategy>":
            line = frame.lineno
    return {
        "message": f"{type(exc).__name__}: {exc}",
        "kind": "runtime",
        "line": line,
        "traceback": traceback.format_exc()[-4000:],
    }


_SAFE_ENV = frozenset({"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR"})


def _scrub_env() -> None:
    """Drop every credential-bearing variable before user code runs.

    The spawned child inherits the API environment, including DATABASE_URL and
    ALPHAFORGE_API_TOKEN. Only the handful of variables the interpreter and
    numpy need survive.
    """
    for key in list(os.environ):
        if key not in _SAFE_ENV:
            os.environ.pop(key, None)
    os.environ.setdefault("PATH", "/usr/bin:/bin")
    os.environ.setdefault("LANG", "C.UTF-8")
    os.environ["HOME"] = "/nonexistent"
    os.environ["MPLCONFIGDIR"] = "/nonexistent"


def _child_entry(conn) -> None:  # pragma: no cover - runs in the spawned child
    sys.dont_write_bytecode = True
    _scrub_env()
    _apply_limits()
    from backend.strategies.code_runtime import ChildSession

    session = ChildSession()
    while True:
        try:
            message = conn.recv()
        except (EOFError, KeyboardInterrupt):
            break
        op = message.get("op")
        if op == "close":
            break
        try:
            if op == "init":
                reply = {"ok": True, **session.init(message)}
            elif op == "decide":
                reply = {"ok": True, **session.decide(message)}
            else:
                reply = {"ok": False, "error": {"message": f"unknown op {op!r}"}}
        except BaseException as exc:  # noqa: BLE001 - user code may raise SystemExit
            reply = {"ok": False, "error": _error_payload(exc)}
        try:
            conn.send(reply)
        except Exception:  # noqa: BLE001 - parent may have gone away
            break


class Worker:
    """Parent-side handle to one spawned strategy child."""

    def __init__(self, proc, conn, *, timeout: float, total_timeout: float) -> None:
        self._proc = proc
        self._conn = conn
        self._timeout = timeout
        self._total_timeout = total_timeout
        self._started = time.monotonic()
        self._closed = False

    def request(self, payload: dict, *, timeout: float | None = None) -> dict:
        if self._closed:
            raise CodeRuntimeError("strategy worker is closed", kind="closed")
        if time.monotonic() - self._started > self._total_timeout:
            self.kill()
            raise CodeRuntimeError(
                f"strategy exceeded the {self._total_timeout:.0f}s run budget",
                kind="timeout",
            )
        try:
            self._conn.send(payload)
        except (BrokenPipeError, EOFError) as exc:
            self.kill()
            raise CodeRuntimeError("strategy worker exited unexpectedly", kind="crashed") from exc

        limit = timeout or self._timeout
        if not self._conn.poll(limit):
            self.kill()
            raise CodeRuntimeError(
                f"strategy exceeded the {limit:.0f}s time limit", kind="timeout"
            )
        try:
            reply: dict = self._conn.recv()
        except (EOFError, BrokenPipeError) as exc:
            self.kill()
            raise CodeRuntimeError("strategy worker exited unexpectedly", kind="crashed") from exc
        if not reply.get("ok"):
            error = reply.get("error") or {}
            raise CodeRuntimeError(
                str(error.get("message") or "strategy failed"),
                kind=str(error.get("kind") or "runtime"),
                line=error.get("line"),
                traceback_text=str(error.get("traceback") or ""),
                issues=error.get("issues"),
            )
        return reply

    def kill(self) -> None:
        self._closed = True
        with contextlib.suppress(Exception):
            self._conn.close()
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(0.5)
        if self._proc.is_alive():
            self._proc.kill()
            self._proc.join(0.5)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(Exception):
            self._conn.send({"op": "close"})
        with contextlib.suppress(Exception):
            self._proc.join(1.0)
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(0.5)
        with contextlib.suppress(Exception):
            self._conn.close()


def start_worker(
    *, timeout: float | None = None, total_timeout: float | None = None
) -> Worker:
    """Spawn a child process to host one strategy."""
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=True)
    proc = ctx.Process(target=_child_entry, args=(child,), daemon=True)
    proc.start()
    child.close()
    return Worker(
        proc,
        parent,
        timeout=timeout or _DEFAULT_CALL_TIMEOUT,
        total_timeout=total_timeout or _DEFAULT_TOTAL_TIMEOUT,
    )


__all__: list[Any] = ["CodeRuntimeError", "Worker", "start_worker"]
