"""Redis integration layer for AlphaForge — optional shared state.

When REDIS_URL is set, uses Redis for:
- Rate limiting counters (shared across workers)
- Session storage
- Cache for expensive computations (factor analysis results)

When Redis is not available, falls back to in-memory dicts.

Usage:
    from backend.core.redis_client import redis_client

    # Rate limiting
    redis_client.incr(f"rate:{ip}:{endpoint}", ttl=60)

    # Cache
    redis_client.set(f"cache:analysis:{key}", result, ttl=3600)
    cached = redis_client.get(f"cache:analysis:{key}")

    # Sessions
    redis_client.set(f"session:{token}", user_data, ttl=86400)
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)


class _MemoryStore:
    """Thread-safe in-memory fallback when Redis is not available."""

    def __init__(self):
        self._store: dict[str, Any] = {}
        self._expiry: dict[str, float] = {}
        self._lock = threading.Lock()

    def _cleanup(self):
        now = time.time()
        expired = [k for k, v in self._expiry.items() if v < now]
        for k in expired:
            self._store.pop(k, None)
            self._expiry.pop(k, None)

    def get(self, key: str) -> Any | None:
        with self._lock:
            self._cleanup()
            return self._store.get(key)

    def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        with self._lock:
            self._store[key] = value
            if ttl:
                self._expiry[key] = time.time() + ttl
            return True

    def delete(self, key: str) -> bool:
        with self._lock:
            self._store.pop(key, None)
            self._expiry.pop(key, None)
            return True

    def incr(self, key: str, ttl: int | None = None) -> int:
        with self._lock:
            self._cleanup()
            val = int(self._store.get(key, 0)) + 1
            self._store[key] = val
            if ttl and key not in self._expiry:
                self._expiry[key] = time.time() + ttl
            return val

    def keys(self, pattern: str = "*") -> list[str]:
        import fnmatch
        with self._lock:
            self._cleanup()
            if pattern == "*":
                return list(self._store.keys())
            return [k for k in self._store if fnmatch.fnmatch(k, pattern)]

    def ttl(self, key: str) -> int:
        with self._lock:
            exp = self._expiry.get(key)
            if exp is None:
                return -1  # No expiry
            remaining = int(exp - time.time())
            return max(0, remaining)


class RedisClient:
    """Unified Redis client with graceful fallback to in-memory store.

    Mirrors the most commonly needed Redis operations with a consistent API.
    """

    def __init__(self, url: str | None = None):
        self._url = url or os.environ.get("REDIS_URL")
        self._redis = None
        self._fallback = _MemoryStore()

        if self._url:
            self._connect()

    def _connect(self):
        try:
            import redis
            self._redis = redis.from_url(
                self._url,
                decode_responses=True,
                socket_connect_timeout=5,
                socket_timeout=5,
            )
            self._redis.ping()
            logger.info(f"Redis connected at {self._url}")
        except ImportError:
            logger.warning("redis-py not installed, using in-memory fallback")
        except Exception as e:
            logger.warning(f"Redis connection failed: {e}, using in-memory fallback")
            self._redis = None

    @property
    def available(self) -> bool:
        return self._redis is not None

    def get(self, key: str) -> Any | None:
        if self._redis:
            try:
                return self._redis.get(key)
            except Exception as e:
                logger.warning(f"Redis GET failed: {e}")
        return self._fallback.get(key)

    def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        if self._redis:
            try:
                if ttl:
                    return self._redis.setex(key, ttl, str(value))
                return self._redis.set(key, str(value))
            except Exception as e:
                logger.warning(f"Redis SET failed: {e}")
        return self._fallback.set(key, value, ttl)

    def delete(self, key: str) -> bool:
        if self._redis:
            try:
                return bool(self._redis.delete(key))
            except Exception as e:
                logger.warning(f"Redis DELETE failed: {e}")
        return self._fallback.delete(key)

    def incr(self, key: str, ttl: int | None = None) -> int:
        if self._redis:
            try:
                pipe = self._redis.pipeline(True)
                try:
                    pipe.incr(key)
                    if ttl:
                        pipe.expire(key, ttl)
                    results = pipe.execute()
                    return results[0]
                finally:
                    pipe.reset()
            except Exception as e:
                logger.warning(f"Redis INCR failed: {e}")
        return self._fallback.incr(key, ttl)

    def keys(self, pattern: str = "*") -> list[str]:
        if self._redis:
            try:
                return self._redis.keys(pattern)
            except Exception as e:
                logger.warning(f"Redis KEYS failed: {e}")
        return self._fallback.keys(pattern)

    def ttl(self, key: str) -> int:
        if self._redis:
            try:
                return self._redis.ttl(key)
            except Exception as e:
                logger.warning(f"Redis TTL failed: {e}")
        return self._fallback.ttl(key)

    def set_json(self, key: str, value: dict, ttl: int | None = None) -> bool:
        import json
        return self.set(key, json.dumps(value), ttl)

    def get_json(self, key: str) -> dict | None:
        import json
        raw = self.get(key)
        if raw is None:
            return None
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except (json.JSONDecodeError, TypeError):
            return None


# Global instance (lazy-init on first use)
redis_client = RedisClient()
