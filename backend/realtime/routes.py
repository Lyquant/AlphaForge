"""SSE endpoints — the UI's push channel.

``/api/events/stream`` carries domain events (job, run, notification) emitted by
the database triggers in ``schema.sql``. ``/api/markets/quotes/stream`` pushes
quote snapshots to the chart, so the browser no longer polls either.

Both are additive: every REST endpoint the app uses is unchanged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from backend.auth_tokens import SCOPE_READ, require_scope
from backend.core import realtime
from backend.markets import quotes
from backend.markets import spec as market_spec

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["realtime"])

HEARTBEAT_SECONDS = 20.0
MAX_STREAM_SYMBOLS = 20
# No "Connection" header: it is hop-by-hop, and proxies (Vite's included) can
# stall on it. Keep-alive is implicit in HTTP/1.1.
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}


def _sse(event: str, data: dict, event_id: str | int = "") -> str:
    lines = [f"id: {event_id}\n"] if event_id != "" else []
    lines.append(f"event: {event}\n")
    payload = json.dumps(data, default=str)
    for line in payload.splitlines():
        lines.append(f"data: {line}\n")
    lines.append("\n")
    return "".join(lines)


def _quote_push_seconds() -> float:
    try:
        value = float(os.getenv("QUOTE_PUSH_SECONDS", "3"))
    except ValueError:
        value = 3.0
    return max(1.0, min(30.0, value))


def _quote_signature(quote: dict) -> tuple:
    """Everything except the fetch timestamp — a flat price pushes nothing."""
    return tuple(sorted((key, value) for key, value in quote.items() if key != "as_of"))


@router.get("/events/stream", dependencies=[Depends(require_scope(SCOPE_READ))])
async def events_stream(
    request: Request,
    topics: str = Query("", description="Comma-separated: job,run,notification"),
):
    """Server-Sent Events for background work the UI is watching."""
    try:
        selected = realtime.parse_topics(topics)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    async def generator() -> AsyncIterator[str]:
        queue: asyncio.Queue = asyncio.Queue(maxsize=realtime.QUEUE_MAX)
        token = realtime.hub.register(queue, selected)
        try:
            yield _sse(
                "ready",
                {"topics": sorted(selected) if selected else list(realtime.TOPICS)},
            )
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if event.get("topic") == realtime.CLOSE_TOPIC:
                    return
                yield _sse(str(event.get("topic") or "event"), event)
        except asyncio.CancelledError:  # pragma: no cover - client went away
            raise
        finally:
            realtime.hub.unregister(token)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={**SSE_HEADERS, "X-AlphaForge-Stream": "events"},
    )


@router.get("/markets/quotes/stream", dependencies=[Depends(require_scope(SCOPE_READ))])
async def quotes_stream(
    request: Request,
    market: str = Query(market_spec.DEFAULT_MARKET),
    symbols: str = Query(..., description="Comma-separated symbols in one market"),
):
    """Push quote snapshots when they change; no subscribers, no upstream calls."""
    try:
        key = market_spec.get_market(market).key
    except market_spec.MarketError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    codes = [item.strip() for item in symbols.split(",") if item.strip()]
    if not codes:
        raise HTTPException(status_code=400, detail="symbols is required")
    if len(codes) > MAX_STREAM_SYMBOLS:
        raise HTTPException(
            status_code=400, detail=f"at most {MAX_STREAM_SYMBOLS} symbols per stream"
        )

    async def generator() -> AsyncIterator[str]:
        pushed: dict[str, tuple] = {}
        seconds = _quote_push_seconds()
        yield _sse("ready", {"market": key, "symbols": codes, "seconds": seconds})
        while not await request.is_disconnected() and not realtime.hub.stopping.is_set():
            try:
                snapshot = await asyncio.to_thread(quotes.snapshot, key, codes)
            except Exception as exc:  # noqa: BLE001 - one bad fetch must not kill the stream
                logger.warning("quote stream fetch failed for %s: %s", key, exc)
                snapshot = {}
            changed = {}
            for symbol, quote in (snapshot or {}).items():
                signature = _quote_signature(quote)
                if pushed.get(symbol) != signature:
                    pushed[symbol] = signature
                    changed[symbol] = quote
            if changed:
                yield _sse("quote", {"market": key, "quotes": changed})
            try:
                await asyncio.sleep(seconds)
            except asyncio.CancelledError:  # pragma: no cover - client went away
                raise

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={**SSE_HEADERS, "X-AlphaForge-Stream": "quotes"},
    )


__all__ = ["router"]
