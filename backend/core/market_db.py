"""Read-only access to the market-data PostgreSQL database.

The registry's own metadata lives in ``DATABASE_URL``. Market bars live in a
separate, independently maintained database configured by
``MARKET_DATABASE_URL``. This module keeps a small read-only pool and
never opens a transaction that writes.
"""

from __future__ import annotations

import io
import logging
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)


class MarketDataError(RuntimeError):
    """Raised when market data is not configured or not reachable."""


_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


def market_dsn() -> str:
    dsn = os.environ.get("MARKET_DATABASE_URL", "").strip()
    if not dsn:
        raise MarketDataError(
            "MARKET_DATABASE_URL is not set; point it at the PostgreSQL market-data "
            "database (for example postgresql://user:<password>@host:5432/market)"
        )
    return dsn


def _get_pool() -> ConnectionPool:
    global _pool
    if _pool is not None:
        return _pool
    with _pool_lock:
        if _pool is not None:
            return _pool
        pool = ConnectionPool(
            market_dsn(),
            min_size=int(os.getenv("MARKET_POOL_MIN_SIZE", "0")),
            max_size=int(os.getenv("MARKET_POOL_MAX_SIZE", "4")),
            timeout=float(os.getenv("MARKET_POOL_TIMEOUT", "10")),
            open=False,
            kwargs={
                "autocommit": True,
                "row_factory": dict_row,
                "application_name": "alphaforge-market",
                "options": (
                    "-c default_transaction_read_only=on "
                    "-c statement_timeout=60000 "
                    "-c timezone=UTC"
                ),
            },
            check=ConnectionPool.check_connection,
        )
        try:
            pool.open(wait=True, timeout=float(os.getenv("MARKET_POOL_OPEN_TIMEOUT", "10")))
        except Exception:
            pool.close()
            raise
        _pool = pool
    return _pool


def init_market_pool() -> None:
    _get_pool()


def pool_stats() -> dict:
    pool = _pool
    if pool is None:
        return {}
    try:
        stats = pool.get_stats()
    except Exception:
        return {}
    return {
        "size": int(getattr(stats, "pool_size", 0) or 0),
        "available": int(getattr(stats, "pool_available", 0) or 0),
        "waiting": int(getattr(stats, "requests_waiting", 0) or 0),
        "errors": int(getattr(stats, "requests_errors", 0) or 0),
    }


@contextmanager
def _connection() -> Iterator[Connection]:
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
    except Exception:
        conn.close()
        pool.putconn(conn)
        raise
    else:
        pool.putconn(conn)


def market_query(sql: str, params: Any = ()) -> list[dict]:
    with _connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params or ())
        return cast(list[dict], list(cur.fetchall())) if cur.description is not None else []


def copy_bytes(sql: str, params: Any = ()) -> bytes:
    """Run a COPY ... TO STDOUT and return its bytes (CSV)."""
    with _connection() as conn:
        try:
            with conn.cursor() as cur:
                buf = io.BytesIO()
                with cur.copy(sql, params or ()) as copy:
                    for chunk in copy:
                        buf.write(chunk)
                return buf.getvalue()
        except Exception:
            # A failed COPY can leave the connection mid-stream; discard it.
            raise


def is_available() -> bool:
    try:
        market_query("SELECT 1 AS ok")
        return True
    except Exception as exc:
        logger.debug("Market database unavailable: %s", exc)
        return False


def check_permissions() -> dict:
    """Return privilege/diagnostic info without scanning the table."""
    try:
        rows = market_query(
            "SELECT current_database() AS database, "
            "current_user AS user_name, "
            "has_table_privilege(current_user, 'public.daily_bar', 'SELECT') AS can_select"
        )
        info = rows[0] if rows else {}
        info["reachable"] = True
        return info
    except Exception as exc:
        return {"reachable": False, "error": str(exc)}


def close_market_pool() -> None:
    global _pool
    pool, _pool = _pool, None
    if pool is not None:
        pool.close()
