"""Scheduled research turns.

A trigger is a prompt bound to one tab's scope. The scheduler (one process, via
the shared leader lock) claims due rows and enqueues a normal ``agent_turn`` in a
dedicated session. The turn uses the same tools, approvals, budgets and
transcript as an interactive one, so a scheduled run is auditable rather than a
second execution path.

Set ``AGENT_SCHEDULER_SECONDS=0`` to disable the loop.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from contextlib import suppress

from backend.agent import assistant, definitions
from backend.core import activity, db
from backend.core.leader import AGENT_SCHEDULER, LeaderLock
from backend.markets import spec as market_spec
from backend.strategies import service

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL = 1440
MIN_INTERVAL = 15
MAX_INTERVAL = 10080
CHECK_SECONDS = float(os.getenv("AGENT_SCHEDULER_SECONDS", "60"))


def _trigger_id() -> str:
    return f"agtr-{uuid.uuid4().hex[:10]}"


def list_triggers(project: str) -> list[dict]:
    return db.query(
        "SELECT * FROM agent_triggers WHERE project=%s ORDER BY created_at DESC",
        (project,),
    )


def save_trigger(project: str, payload: dict, trigger_id: str = "") -> dict:
    trigger_key = str(trigger_id or payload.get("trigger_id") or "").strip() or _trigger_id()
    raw_scope = str(payload.get("scope") or "").strip()
    prompt = str(payload.get("prompt") or "").strip()
    if not raw_scope:
        raise ValueError("scope is required")
    if not prompt:
        raise ValueError("prompt is required")
    interval = str(payload.get("interval") or "1d")
    kind, parts = assistant.parse_scope(raw_scope)
    if kind == "strategy":
        if not parts or not service.get_strategy(parts[0]):
            raise ValueError(f"unknown strategy '{parts[0] if parts else ''}'")
        scope = assistant.strategy_scope(parts[0])
        interval = "1d"
    elif kind == "chart":
        if len(parts) < 2:
            raise ValueError("chart scope must be chart:<market>:<symbol>")
        try:
            market_key = market_spec.get_market(parts[0]).key
            symbol = market_spec.normalize_symbol(market_key, parts[1])
            market_spec.check_interval(market_key, interval)
        except market_spec.MarketError as exc:
            raise ValueError(str(exc)) from exc
        scope = assistant.chart_scope(market_key, symbol)
    else:
        raise ValueError("scope must start with strategy: or chart:")
    every = max(
        MIN_INTERVAL,
        min(MAX_INTERVAL, int(payload.get("every_minutes") or DEFAULT_INTERVAL)),
    )
    row = db.execute_one(
        """
        INSERT INTO agent_triggers
            (trigger_id, project, scope, prompt, every_minutes, model_key, interval, enabled,
             next_run_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
        ON CONFLICT (trigger_id) DO UPDATE SET
            scope = EXCLUDED.scope,
            prompt = EXCLUDED.prompt,
            every_minutes = EXCLUDED.every_minutes,
            model_key = EXCLUDED.model_key,
            interval = EXCLUDED.interval,
            enabled = EXCLUDED.enabled,
            thread_id = CASE
                WHEN agent_triggers.scope = EXCLUDED.scope
                 AND agent_triggers.interval = EXCLUDED.interval
                THEN agent_triggers.thread_id
                ELSE ''
            END,
            next_run_at = CASE
                WHEN agent_triggers.enabled = FALSE AND EXCLUDED.enabled THEN NOW()
                ELSE agent_triggers.next_run_at
            END,
            updated_at = NOW()
        RETURNING *
        """,
        (
            trigger_key,
            project,
            scope[:200],
            prompt[:4000],
            every,
            str(payload.get("model_key") or "")[:120],
            interval,
            bool(payload.get("enabled", True)),
        ),
    )
    return row or {}


def delete_trigger(project: str, trigger_id: str) -> bool:
    return (
        db.execute(
            "DELETE FROM agent_triggers WHERE trigger_id=%s AND project=%s",
            (trigger_id, project),
        )
        > 0
    )


def _scope_params(scope: str, interval: str = "1d") -> dict:
    kind, parts = assistant.parse_scope(scope)
    if kind == "chart" and len(parts) >= 2:
        return {"market": parts[0], "symbol": parts[1], "interval": interval or "1d"}
    if kind == "strategy" and parts:
        return {"strategy_id": parts[0], "label": parts[0]}
    return {}


def run_trigger(row: dict) -> dict | None:
    project = str(row.get("project") or "")
    scope = str(row.get("scope") or "")
    prompt = str(row.get("prompt") or "")
    params = _scope_params(scope, str(row.get("interval") or "1d"))
    thread_id = str(row.get("thread_id") or "")
    if thread_id:
        thread = assistant.get_thread(thread_id)
        if (
            not thread
            or str(thread.get("project")) != project
            or str(thread.get("scope")) != scope
            or thread.get("archived")
        ):
            thread_id = ""

    def start(thread: str) -> dict:
        return assistant.create_turn(
            scope=scope,
            project=project,
            prompt=prompt,
            thread_id=thread,
            model_key=str(row.get("model_key") or ""),
            scheduled=True,
            **params,
        )

    if not thread_id:
        thread_id = assistant.ensure_thread(
            scope,
            str(params.get("strategy_id") or ""),
            project,
            f"Scheduled: {prompt[:40]}",
        )
        db.execute(
            "UPDATE agent_triggers SET thread_id=%s WHERE trigger_id=%s",
            (thread_id, row["trigger_id"]),
        )
    try:
        created = start(thread_id)
    except assistant.TurnBusy:
        return None
    except ValueError:
        # The session was archived or its scope changed under the trigger.
        thread_id = assistant.ensure_thread(
            scope,
            str(params.get("strategy_id") or ""),
            project,
            f"Scheduled: {prompt[:40]}",
        )
        db.execute(
            "UPDATE agent_triggers SET thread_id=%s WHERE trigger_id=%s",
            (thread_id, row["trigger_id"]),
        )
        created = start(thread_id)
    if scope.startswith("strategy:") and params.get("strategy_id"):
        with suppress(Exception):
            activity.notify(
                str(params["strategy_id"]),
                "Scheduled research started",
                prompt[:500],
                kind="info",
            )
    return created


def tick() -> int:
    """Claim due triggers and queue their turns. Returns how many were queued."""
    rows = db.query(
        """
        WITH due AS (
            SELECT trigger_id FROM agent_triggers
             WHERE enabled AND next_run_at <= NOW()
             ORDER BY next_run_at
             LIMIT 5
             FOR UPDATE SKIP LOCKED
        )
        UPDATE agent_triggers t
           SET last_run_at=NOW(),
               next_run_at=NOW() + (t.every_minutes || ' minutes')::interval,
               updated_at=NOW()
          FROM due
         WHERE t.trigger_id=due.trigger_id
        RETURNING t.*
        """
    )
    queued = 0
    for row in rows:
        try:
            if run_trigger(row):
                queued += 1
        except Exception:  # noqa: BLE001 - one trigger must not stop the loop
            logger.exception("agent trigger %s failed", row.get("trigger_id"))
    return queued


_stop = threading.Event()
_thread: threading.Thread | None = None


def start_scheduler() -> None:
    global _thread
    if CHECK_SECONDS <= 0 or _thread is not None:
        return
    _stop.clear()

    def loop() -> None:
        lock = LeaderLock(AGENT_SCHEDULER, "agent-scheduler")
        while not _stop.is_set():
            if not lock.try_acquire():
                _stop.wait(5)
                continue
            try:
                tick()
            except Exception:  # noqa: BLE001 - keep the loop alive
                logger.exception("agent scheduler tick failed")
            _stop.wait(max(10.0, CHECK_SECONDS))
        lock.release()

    _thread = threading.Thread(target=loop, name="agent-scheduler", daemon=True)
    _thread.start()


def stop_scheduler() -> None:
    global _thread
    _stop.set()
    thread, _thread = _thread, None
    if thread:
        thread.join(timeout=3)


def ensure_seeded() -> None:
    """The default agents exist before a scheduled turn resolves one."""
    with suppress(Exception):
        definitions.ensure_seeded()


__all__ = [
    "delete_trigger",
    "ensure_seeded",
    "list_triggers",
    "run_trigger",
    "save_trigger",
    "start_scheduler",
    "stop_scheduler",
    "tick",
]
