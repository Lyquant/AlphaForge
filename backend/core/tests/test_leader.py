"""Advisory-lock leader election."""

from __future__ import annotations

import uuid

from backend.core.leader import LeaderLock


def test_only_one_leader_holds_a_key():
    key = 9_000_000 + int(uuid.uuid4().int % 100_000)
    first = LeaderLock(key, "test-first")
    second = LeaderLock(key, "test-second")
    try:
        assert first.try_acquire() is True
        assert first.is_leader is True
        assert second.try_acquire() is False
        first.release()
        assert first.is_leader is False
        assert second.try_acquire() is True
    finally:
        first.release()
        second.release()
