"""Server-push bus: PostgreSQL LISTEN/NOTIFY fan-out to SSE subscribers.

The API cannot observe state written by another process — jobs run under
separate workers and production runs ``uvicorn --workers 2`` — so the database
is the bus. Triggers in ``schema.sql`` NOTIFY on the tables the UI watches; one
dedicated connection here LISTENs and hands each event to every open stream.

The LISTEN connection is deliberately outside the pool (the same pattern as
``core/leader.py``): it lives for the whole process and must not consume a
pool slot.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import threading
import time
from collections.abc import AsyncIterator, Iterable

import psycopg

logger = logging.getLogger(__name__)

CHANNEL = "alphaforge_events"
QUEUE_MAX = 1000
RECONNECT_MIN = 1.0
RECONNECT_MAX = 30.0

TOPICS = ("job", "run", "notification", "event", "assistant")
CLOSE_TOPIC = "__close__"


class EventHub:
    """One listener thread per process, one queue per open SSE stream."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queues: dict[int, tuple[asyncio.Queue, frozenset[str] | None]] = {}
        self._next_token = 0
        self._guarded = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._connected = threading.Event()
        self.stopping = threading.Event()

    # ── lifecycle ──────────────────────────────────────────────────────

    def start(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        if self._thread is not None:
            return
        self.stopping.clear()
        self._loop = loop or asyncio.get_event_loop()
        self._stop.clear()
        self._thread = threading.Thread(target=self._listen, name="realtime-listener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Close every open stream first, or uvicorn waits on them forever."""
        self.stopping.set()
        self._stop.set()
        loop = self._loop
        if loop is not None and not loop.is_closed():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._close_streams)
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=3)

    def _close_streams(self) -> None:
        with self._guarded:
            queues = [queue for queue, _topics in self._queues.values()]
        for queue in queues:
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait({"topic": CLOSE_TOPIC})

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    # ── listener thread ────────────────────────────────────────────────

    def _listen(self) -> None:
        dsn = os.getenv("DATABASE_URL", "").strip()
        if not dsn:
            logger.warning("realtime listener disabled: DATABASE_URL is not set")
            return
        backoff = RECONNECT_MIN
        while not self._stop.is_set():
            try:
                with psycopg.connect(
                    dsn, autocommit=True, application_name="alphaforge-realtime"
                ) as conn:
                    conn.execute(f"LISTEN {CHANNEL}")
                    self._connected.set()
                    backoff = RECONNECT_MIN
                    logger.info("realtime listener attached to %s", CHANNEL)
                    while not self._stop.is_set():
                        for notify in conn.notifies(timeout=1.0):
                            self._dispatch(notify.payload)
            except Exception as exc:  # noqa: BLE001 - the listener must reconnect
                self._connected.clear()
                if self._stop.is_set():
                    return
                logger.warning("realtime listener lost the connection: %s", exc)
                time.sleep(backoff)
                backoff = min(backoff * 2, RECONNECT_MAX)
        self._connected.clear()

    def _dispatch(self, payload: str) -> None:
        try:
            event = json.loads(payload)
        except (TypeError, ValueError):
            return
        if not isinstance(event, dict) or not event.get("topic"):
            return
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._deliver, event)

    def _deliver(self, event: dict) -> None:  # runs on the event loop
        topic = str(event.get("topic"))
        with self._guarded:
            targets = list(self._queues.values())
        for queue, topics in targets:
            if topics is not None and topic not in topics:
                continue
            if queue.full():
                # A slow client must never grow without bound; drop its oldest.
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(event)

    # ── subscriptions ──────────────────────────────────────────────────

    def register(self, queue: asyncio.Queue, topics: Iterable[str] | None) -> int:
        with self._guarded:
            self._next_token += 1
            token = self._next_token
            self._queues[token] = (queue, frozenset(topics) if topics else None)
            return token

    def unregister(self, token: int) -> None:
        with self._guarded:
            self._queues.pop(token, None)

    @property
    def subscriber_count(self) -> int:
        with self._guarded:
            return len(self._queues)


hub = EventHub()


async def subscribe(topics: Iterable[str] | None = None) -> AsyncIterator[dict]:
    """Yield events for ``topics`` (all topics when empty) until cancelled."""
    queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAX)
    token = hub.register(queue, topics)
    try:
        while True:
            yield await queue.get()
    finally:
        hub.unregister(token)


def parse_topics(raw: str | None) -> frozenset[str] | None:
    names = {item.strip().lower() for item in str(raw or "").split(",") if item.strip()}
    if not names:
        return None
    unknown = names - set(TOPICS)
    if unknown:
        raise ValueError(f"unknown topic(s) {sorted(unknown)}; expected {list(TOPICS)}")
    return frozenset(names)


__all__ = ["CHANNEL", "EventHub", "TOPICS", "hub", "parse_topics", "subscribe"]
