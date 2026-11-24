"""PostgreSQL access layer — pool, transactions and query helpers.

Callers write native PostgreSQL SQL (`%s` placeholders, `NOW()`, JSONB,
`ON CONFLICT`, ...). Connections come from a `psycopg_pool.ConnectionPool`
configured by `DATABASE_URL`.

Transaction contract: `transaction()` checks out one connection and stores it
in a ContextVar. Every helper called inside the block reuses that connection,
so nested `execute()`/`query()` calls join the transaction instead of
committing early.

JSONB: dict/list parameters are wrapped in `psycopg.types.json.Jsonb`;
reads return Python objects automatically. A `str` parameter is sent as
`text`, and PostgreSQL has no text -> timestamptz/date/jsonb/boolean cast, so
callers must pass `datetime`, `Jsonb(...)` and real booleans for those columns.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, cast

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)

TIERS = ("inventory", "candidate", "live")

_SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_SCHEMA_LOCK_ID = 847291
_VALUES_LIST_RE = re.compile(r"\bVALUES\s+%s\b", re.IGNORECASE)
_PG_MAX_PARAMS = 65535


class DBError(RuntimeError):
    """Raised when the database is unavailable or a helper is misused."""


_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()
_conn_ctx: ContextVar[Connection | None] = ContextVar("alphaforge_conn", default=None)


# ── Pool ────────────────────────────────────────────────────────────────


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise DBError("DATABASE_URL is not set")
    return url


def _get_pool() -> ConnectionPool:
    global _pool
    if _pool is not None:
        return _pool
    with _pool_lock:
        if _pool is not None:
            return _pool
        pool = ConnectionPool(
            _database_url(),
            min_size=int(os.getenv("DB_POOL_MIN_SIZE", "1")),
            max_size=int(os.getenv("DB_POOL_MAX_SIZE", "10")),
            timeout=float(os.getenv("DB_POOL_TIMEOUT", "5")),
            open=False,
            kwargs={
                "autocommit": True,
                "row_factory": dict_row,
                "application_name": "alphaforge",
                "options": "-c timezone=UTC",
            },
            check=ConnectionPool.check_connection,
        )
        try:
            pool.open(wait=True, timeout=float(os.getenv("DB_POOL_OPEN_TIMEOUT", "10")))
        except Exception:
            pool.close()
            raise
        _pool = pool
    return _pool


def init_pool() -> None:
    """Open the connection pool. Safe to call repeatedly."""
    _get_pool()


def pool_stats() -> dict:
    """Pool gauges for /metrics; empty when the pool is not open."""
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
    """Yield the active transaction connection, or borrow one from the pool."""
    current = _conn_ctx.get()
    if current is not None and not current.closed:
        yield current
        return
    pool = _get_pool()
    conn = pool.getconn()
    token = _conn_ctx.set(conn)
    try:
        yield conn
    finally:
        _conn_ctx.reset(token)
        pool.putconn(conn)


@contextmanager
def transaction() -> Iterator[Connection]:
    """Run a block in one transaction; nested blocks become savepoints."""
    with _connection() as conn, conn.transaction():
        yield conn


# ── Parameters ──────────────────────────────────────────────────────────


class Array(list):
    """A list meant for a PostgreSQL array parameter (``= ANY(%s)``).

    Plain lists are adapted to JSONB, which is what most callers want; wrap a
    list in ``Array`` when the SQL expects ``text[]``/``int[]`` instead.
    """


def _adapt_value(value: Any) -> Any:
    if isinstance(value, Array):
        return list(value)
    if isinstance(value, (dict, list)):
        return Jsonb(value)
    return value


def _adapt_params(params: Any) -> Any:
    if params is None:
        return None
    if isinstance(params, dict):
        return {k: _adapt_value(v) for k, v in params.items()}
    return tuple(_adapt_value(v) for v in params)


# ── Query helpers ───────────────────────────────────────────────────────


def query(
    sql: str,
    params: Any = (),
    row_factory: Any = None,
) -> list[dict]:
    """Run a SELECT and return dict rows."""
    rows: list[dict] = []
    with _connection() as conn, conn.cursor() as cur:
        cur.execute(sql, _adapt_params(params) or ())
        if cur.description is not None:
            rows = cast(list[dict], list(cur.fetchall()))
    return [row_factory(row) for row in rows] if row_factory else rows


def copy_bytes(sql: str, params: Any = ()) -> bytes:
    """Run a COPY ... TO STDOUT and return its bytes (CSV).

    The app pool has no built-in bulk-read path; this mirrors
    ``core.market_db.copy_bytes`` so both stores can load panels the same way.
    """
    import io

    with _connection() as conn, conn.cursor() as cur:
        buf = io.BytesIO()
        with cur.copy(sql, _adapt_params(params) or ()) as copy:
            for chunk in copy:
                buf.write(chunk)
        return buf.getvalue()


def execute(sql: str, params: Any = ()) -> int:
    """Run a statement and return the affected row count.

    Outside `transaction()` the connection is in autocommit mode, so the
    statement is committed immediately.
    """
    with _connection() as conn, conn.cursor() as cur:
        cur.execute(sql, _adapt_params(params) or ())
        return cur.rowcount


def execute_one(sql: str, params: Any = ()) -> dict | None:
    """Run a SELECT and return the first row, or None."""
    rows = query(sql, params)
    return rows[0] if rows else None


def execute_returning(sql: str, params: Any = ()) -> list[dict]:
    """Run a statement with RETURNING and return its rows."""
    return query(sql, params)


# Deprecated alias kept for older callers.
executeReturning = execute_returning


def _expand_values(sql: str, n_cols: int) -> str:
    placeholders = ", ".join(["%s"] * n_cols)
    return _VALUES_LIST_RE.sub(f"VALUES ({placeholders})", sql, count=1)


def execute_values(
    cur: Any = None,
    sql: str | None = None,
    rows: list[tuple] | None = None,
    template: str | None = None,
    page_size: int = 10000,
) -> int:
    """Bulk-execute rows, accepting both calling conventions.

    - `execute_values(cursor, sql, rows, page_size=...)` — caller owns the transaction.
    - `execute_values(sql, rows)` — this helper opens its own transaction.
    """
    cursor: Any = cur
    statement_sql: str | None = sql
    data = rows
    if isinstance(cursor, str):
        # Legacy (sql, rows) form.
        cursor, statement_sql, data = None, cursor, cast(list[tuple], sql)
    if not data:
        return 0
    if statement_sql is None:
        raise DBError("execute_values requires SQL")

    n_cols = len(data[0])
    statement = (
        _expand_values(statement_sql, n_cols)
        if _VALUES_LIST_RE.search(statement_sql)
        else statement_sql
    )
    batch_size = max(1, min(page_size, _PG_MAX_PARAMS // max(n_cols, 1)))
    written = 0

    def _run(c: Any) -> None:
        nonlocal written
        for start in range(0, len(data), batch_size):
            chunk = data[start : start + batch_size]
            c.executemany(statement, [_adapt_params(row) for row in chunk])
            written += len(chunk)

    if cursor is not None:
        _run(cursor)
    else:
        with transaction() as conn, conn.cursor() as own:
            _run(own)
    return written


# ── Availability / lifecycle ────────────────────────────────────────────


def is_available() -> bool:
    try:
        with _connection() as conn:
            conn.execute("SELECT 1")
        return True
    except Exception as exc:
        logger.debug("PostgreSQL unavailable: %s", exc)
        return False


def ensure_available() -> None:
    if not is_available():
        raise DBError("PostgreSQL is not available; check DATABASE_URL")


def close() -> None:
    global _pool
    pool, _pool = _pool, None
    if pool is not None:
        pool.close()


# ── Schema ──────────────────────────────────────────────────────────────


def init_schema() -> bool:
    """Create the schema if missing. Idempotent and safe across workers."""
    try:
        ddl = _SCHEMA_PATH.read_text(encoding="utf-8")
        with transaction() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK_ID,))
            conn.execute(ddl)
            from backend.core.schema_version import record_version

            record_version()
        logger.info("PostgreSQL schema initialized")
        return True
    except Exception as exc:
        logger.error("Schema initialization failed: %s", exc)
        return False


# ── Async wrappers ──────────────────────────────────────────────────────


async def aquery(sql: str, params: Any = (), row_factory: Any = None) -> list[dict]:
    return await asyncio.to_thread(query, sql, params, row_factory)


async def aexecute(sql: str, params: Any = ()) -> int:
    return await asyncio.to_thread(execute, sql, params)


async def aexecute_one(sql: str, params: Any = ()) -> dict | None:
    return await asyncio.to_thread(execute_one, sql, params)
