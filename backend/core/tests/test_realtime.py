"""Realtime push: NOTIFY triggers, the fan-out hub and the SSE endpoints."""

from __future__ import annotations

import asyncio
import json
import os
import uuid

import psycopg
import pytest

from backend.core import realtime
from backend.core.db import execute


def test_parse_topics_filters_and_rejects_unknown():
    assert realtime.parse_topics("") is None
    assert realtime.parse_topics("job,run") == frozenset({"job", "run"})
    assert realtime.parse_topics("JOB") == frozenset({"job"})
    with pytest.raises(ValueError):
        realtime.parse_topics("job,nope")


def test_hub_delivers_only_to_matching_subscribers():
    hub = realtime.EventHub()
    everything: asyncio.Queue = asyncio.Queue()
    jobs_only: asyncio.Queue = asyncio.Queue()

    async def scenario():
        token_all = hub.register(everything, None)
        token_jobs = hub.register(jobs_only, {"job"})
        hub._deliver({"topic": "job", "id": "a"})
        hub._deliver({"topic": "notification", "id": "b"})
        hub.unregister(token_all)
        hub.unregister(token_jobs)
        return everything.qsize(), jobs_only.qsize()

    assert asyncio.run(scenario()) == (2, 1)


def test_hub_drops_the_oldest_frame_for_a_slow_client():
    hub = realtime.EventHub()
    queue: asyncio.Queue = asyncio.Queue(maxsize=2)

    async def scenario():
        hub.register(queue, None)
        for index in range(3):
            hub._deliver({"topic": "job", "id": str(index)})
        return [queue.get_nowait()["id"] for _ in range(queue.qsize())]

    assert asyncio.run(scenario()) == ["1", "2"]


@pytest.mark.skipif(
    not os.getenv("DATABASE_URL"), reason="needs PostgreSQL for LISTEN/NOTIFY"
)
def test_job_transitions_are_notified():
    """The trigger in schema.sql is the bus — verify it emits."""
    job_id = f"probe-{uuid.uuid4().hex[:8]}"
    dsn = os.environ["DATABASE_URL"]
    with psycopg.connect(dsn, autocommit=True, application_name="probe-listen") as listener:
        listener.execute(f"LISTEN {realtime.CHANNEL}")
        execute(
            "INSERT INTO compute_jobs (id, job_type, status, progress) "
            "VALUES (%s, 'probe', 'queued', 0)",
            (job_id,),
        )
        execute("UPDATE compute_jobs SET status='running', progress=7 WHERE id=%s", (job_id,))
        execute("DELETE FROM compute_jobs WHERE id=%s", (job_id,))
        seen = []
        for notify in listener.notifies(timeout=5.0):
            payload = json.loads(notify.payload)
            if payload.get("id") != job_id:
                continue
            seen.append((payload["topic"], payload["status"], payload["progress"]))
            if len(seen) == 2:
                break
    assert seen[0][:2] == ("job", "queued")
    assert seen[1] == ("job", "running", 7)


@pytest.fixture
def client():
    os.environ.pop("REQUIRE_API_TOKEN", None)
    os.environ.pop("ALPHAFORGE_API_TOKEN", None)
    from fastapi.testclient import TestClient

    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def test_events_stream_sends_ready_and_rejects_bad_topics(client):
    bad = client.get("/api/events/stream", params={"topics": "nope"})
    assert bad.status_code == 400

    with client.stream("GET", "/api/events/stream", params={"topics": "job"}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers.get("x-alphaforge-stream") == "events"
        first = ""
        for chunk in response.iter_text():
            first += chunk
            if "event: ready" in first:
                break
    assert '"job"' in first


def test_quote_stream_rejects_an_unknown_market(client):
    response = client.get(
        "/api/markets/quotes/stream", params={"market": "nope", "symbols": "X"}
    )
    assert response.status_code == 404


def test_stream_accepts_a_query_token_only_on_stream_paths(client, monkeypatch):
    monkeypatch.setenv("REQUIRE_API_TOKEN", "true")
    monkeypatch.setenv("ALPHAFORGE_API_TOKEN", "test-token")

    anonymous = client.get("/api/events/stream")
    assert anonymous.status_code == 401

    with client.stream(
        "GET", "/api/events/stream", params={"token": "test-token"}
    ) as response:
        assert response.status_code == 200

    # Anywhere else the token still has to be a header.
    assert client.get("/api/markets/catalog", params={"token": "test-token"}).status_code == 401
    assert (
        client.get(
            "/api/markets/catalog", headers={"Authorization": "Bearer test-token"}
        ).status_code
        == 200
    )
