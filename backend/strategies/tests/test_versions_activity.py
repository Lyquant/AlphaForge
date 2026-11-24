"""Version history, activity feed, events and idempotency."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from backend.core import events, idempotency
from backend.strategies import activity, service, versions
from backend.strategies.spec import StrategySpec

CODE_V1 = '''
def initialize(context):
    context.set_universe(["600000.SH"])
    context.set_warmup(5)

def handle_data(context, data):
    order_target_percent("600000.SH", 0.5, reason="v1")
'''

CODE_V2 = CODE_V1.replace("0.5", "0.4").replace("v1", "v2")


def _spec(name: str, code: str) -> StrategySpec:
    return StrategySpec.from_dict(
        {"name": name, "engine": "code", "code": code, "market": "cn_a", "interval": "1d"}
    )


def test_versions_append_and_restore():
    name = f"ver_{uuid.uuid4().hex[:8]}"
    row = service.create_strategy(_spec(name, CODE_V1))
    try:
        history = versions.list_versions(row["strategy_id"])
        assert len(history) == 1
        assert history[0]["note"] == "created"

        service.update_strategy(row["strategy_id"], _spec(name, CODE_V2))
        history = versions.list_versions(row["strategy_id"])
        assert len(history) == 2
        assert history[0]["code_hash"] != history[1]["code_hash"]

        restored = versions.restore_version(row["strategy_id"], 1)
        assert restored is not None
        assert restored["code"] == CODE_V1
        assert len(versions.list_versions(row["strategy_id"])) == 3
    finally:
        service.delete_strategy(row["strategy_id"])


def test_activity_logs_and_notifications():
    activity.log("st-test", "hello", scope="paper", ref_id="acc-1")
    logs = activity.list_logs("st-test")
    assert logs and logs[0]["message"] == "hello"
    assert logs[0]["scope"] == "paper"

    activity.notify("st-test", "fill", "bought 100", account_id="acc-1", kind="fill")
    items = activity.list_notifications()
    assert items and items[0]["title"] == "fill"
    assert activity.mark_read(items[0]["id"]) == 1
    assert activity.list_notifications(unread_only=True) == []


def test_event_outbox_round_trip():
    event_id = events.emit("test.topic", {"a": 1})
    assert event_id > 0
    rows = events.list_events("test.topic")
    assert rows[0]["payload"]["a"] == 1


def test_idempotency_round_trip():
    assert idempotency.lookup("p", "test", "k1") is None
    claimed, prior = idempotency.claim("p", "test", "k1", request_hash="h1")
    assert claimed and prior is None
    assert idempotency.lookup("p", "test", "k1", request_hash="h1") is None

    idempotency.complete("p", "test", "k1", {"ok": True, "when": date(2026, 1, 1)})
    stored = idempotency.lookup("p", "test", "k1", request_hash="h1")
    assert stored["ok"] is True
    assert stored["when"] == "2026-01-01"

    assert idempotency.lookup("q", "test", "k1") is None
    with pytest.raises(idempotency.IdempotencyConflict):
        idempotency.claim("p", "test", "k1", request_hash="different")

    claimed, _ = idempotency.claim("p", "test", "k2", request_hash="h2")
    assert claimed
    idempotency.release("p", "test", "k2")
    assert idempotency.lookup("p", "test", "k2") is None
