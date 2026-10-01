"""SQLite — thread-safe database layer, one connection per thread.

All business data (users, data sources, stock pools, etc.)
and time-series data (daily bars, factor values) are stored here.

Usage:
    from backend.core.db import db
    db.ensure_available()          # raises if the file cannot be opened
    db.init_schema()               # CREATE TABLE + indexes + column migrations
    db.query("SELECT ...")         # thread-safe, uses this thread's connection

The database file defaults to ``data/alphaforge.db`` under the repo root and is
overridable with the ``ALPHAFORGE_DB`` environment variable. SQLite serialises
writers, so a connection pool buys nothing: every thread opens one connection
on first use and keeps it. Write helpers additionally take a module-level lock
so the ThreadPoolExecutor compute path cannot interleave writes.

The SQL kept in the callers is PostgreSQL dialect; a small translation shim in
the cursor applies it to SQLite (see _translate).
"""

import asyncio
import json
import logging
import os
import re
import sqlite3
import threading
from collections import namedtuple
from contextlib import contextmanager, suppress
from datetime import date, datetime
from datetime import time as _time
from decimal import Decimal
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ── Database file ───────────────────────────────────────────────────────────

_DB_ENV = "ALPHAFORGE_DB"
_DB_DEFAULT = Path("data") / "alphaforge.db"
_REPO_ROOT = Path(__file__).resolve().parents[2]

# ── Connection state ────────────────────────────────────────────────────────

_local = threading.local()

# Held around every write helper. SQLite has a single writer; without this the
# compute ThreadPoolExecutor can wedge a connection on SQLITE_BUSY.
write_lock = threading.Lock()


def _db_path() -> Path:
    """Resolve the SQLite file: $ALPHAFORGE_DB, else <repo>/data/alphaforge.db."""
    raw = os.environ.get(_DB_ENV)
    path = Path(raw) if raw else _DB_DEFAULT
    if not path.is_absolute():
        path = _REPO_ROOT / path
    return path


def _connect() -> sqlite3.Connection | None:
    """Open and configure a new connection for the calling thread."""
    path = _db_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=5.0)
    except Exception as e:
        logger.warning(f"SQLite open failed for {path}: {e}")
        return None
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()
    return conn


def _get_conn() -> sqlite3.Connection | None:
    """This thread's connection, opening and configuring it on first use."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    return conn


# ── SQL translation shim ────────────────────────────────────────────────────

_CONCURRENTLY_RE = re.compile(r"\bCONCURRENTLY\b\s*", re.IGNORECASE)
_NOW_RE = re.compile(r"\bNOW\s*\(\s*\)", re.IGNORECASE)
_CAST_RE = re.compile(r"::\s*[A-Za-z_][A-Za-z0-9_]*(?:\s*\[\s*\])?(?:\s*\([^)]*\))?")
_DDL_RE = re.compile(r"^\s*(?:CREATE|ALTER|DROP)\b", re.IGNORECASE)
_DROP_TABLE_CASCADE_RE = re.compile(
    r"(DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?[A-Za-z_][A-Za-z0-9_]*)\s+CASCADE\b", re.IGNORECASE
)
_DEFAULT_EXPR_RE = re.compile(r"\s+DEFAULT\s+(\(.*\))\s*$", re.IGNORECASE | re.DOTALL)
_ADD_COLUMN_RE = re.compile(
    r"^\s*ALTER\s+TABLE\s+([A-Za-z_][A-Za-z0-9_]*)\s+ADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\s+"
    r"([A-Za-z_][A-Za-z0-9_]*)\s*(.*?)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_DROP_COLUMN_RE = re.compile(
    r"^\s*ALTER\s+TABLE\s+([A-Za-z_][A-Za-z0-9_]*)\s+DROP\s+COLUMN\s+IF\s+EXISTS\s+"
    r"([A-Za-z_][A-Za-z0-9_]*)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_DDL_TYPE_REWRITES = (
    (re.compile(r"\bTIMESTAMPTZ\b", re.IGNORECASE), "TEXT"),
    (re.compile(r"\bTIMESTAMP\s+WITH\s+TIME\s+ZONE\b", re.IGNORECASE), "TEXT"),
    (re.compile(r"\bDOUBLE\s+PRECISION\b", re.IGNORECASE), "REAL"),
    (re.compile(r"\bJSONB\b", re.IGNORECASE), "TEXT"),
    (re.compile(r"\bBOOLEAN\b", re.IGNORECASE), "INTEGER"),
    (re.compile(r"\bBIGSERIAL\b", re.IGNORECASE), "INTEGER"),
    (re.compile(r"\bSERIAL\b", re.IGNORECASE), "INTEGER"),
)


def _translate(sql: str, params: Any = None, fragment: bool = False) -> str:
    """Rewrite PostgreSQL syntax into SQLite syntax.

    Rules and why each one is safe here:

    * ``%s`` -> ``?``  — every ``%s`` in the surviving SQL is a parameter
      placeholder; the code base contains no literal ``%`` (no LIKE, no ``%%``,
      no modulo), so a plain replace cannot corrupt a literal. Skipped when no
      parameters are supplied: then the statement cannot contain a placeholder,
      so a stray ``%s`` could only be data (psycopg2.extras.execute_values
      inlines values through mogrify()).
    * ``NOW()`` -> ``(datetime('now'))`` — same instant, same text rendering.
      Parenthesised so it is also legal as a column DEFAULT.
    * ``CONCURRENTLY`` -> dropped — SQLite has no concurrent index build.
    * ``::type`` -> dropped — SQLite is dynamically typed and every cast in the
      code base merely restates the declared column type.
    * DDL type names -> SQLite affinities: TIMESTAMPTZ/TEXT, JSONB/TEXT,
      DOUBLE PRECISION/REAL, BOOLEAN/INTEGER, SERIAL/BIGSERIAL/INTEGER
      (INTEGER PRIMARY KEY is SQLite's rowid alias, so it still auto-assigns).
      Only applied to DDL or to a column-definition fragment, so type words
      appearing in data are never touched.
    * ``DROP TABLE ... CASCADE`` -> ``DROP TABLE ...`` — SQLite never cascades
      on DROP; the rewrite is anchored on DROP TABLE so ``ON DELETE CASCADE``
      survives.
    """
    upper = sql.upper()
    if "CONCURRENTLY" in upper:
        sql = _CONCURRENTLY_RE.sub("", sql)
    if "NOW" in upper:
        sql = _NOW_RE.sub("(datetime('now'))", sql)
    if "::" in sql:
        sql = _CAST_RE.sub("", sql)
    if fragment or _DDL_RE.match(sql):
        sql = _DROP_TABLE_CASCADE_RE.sub(r"\1", sql)
        for pattern, replacement in _DDL_TYPE_REWRITES:
            sql = pattern.sub(replacement, sql)
    if params:
        sql = sql.replace("%s", "?")
    return sql


def _adapt_value(value: Any) -> Any:
    """Coerce a parameter into something sqlite3 can bind.

    Mirrors what psycopg2 did implicitly: dict/list -> JSON (psycopg2 adapted
    them to json/jsonb), bool -> 0/1, date/datetime -> ISO text.
    """
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, _time)):
        return value.isoformat()
    return value


def _adapt_params(params: Any) -> Any:
    if params is None:
        return None
    if isinstance(params, dict):
        return {k: _adapt_value(v) for k, v in params.items()}
    return tuple(_adapt_value(v) for v in params)


def _sql_literal(value: Any) -> str:
    """Render a value as an SQL literal (used by _Cursor.mogrify)."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return "X'" + bytes(value).hex() + "'"
    if isinstance(value, (dict, list)):
        value = json.dumps(value)
    elif isinstance(value, datetime):
        value = value.isoformat(sep=" ")
    elif isinstance(value, (date, _time)):
        value = value.isoformat()
    return "'" + str(value).replace("'", "''") + "'"


def _strip_leading_comments(sql: str) -> str:
    """Drop whole-line ``--`` and ``/* */`` comments from the head of a statement.

    The migration files open with a comment, and the statement patterns used by
    the shim are anchored on the statement verb.
    """
    text = sql.lstrip()
    while text:
        if text.startswith("--"):
            newline = text.find("\n")
            if newline == -1:
                return ""
            text = text[newline + 1 :].lstrip()
        elif text.startswith("/*"):
            end = text.find("*/")
            if end == -1:
                return ""
            text = text[end + 2 :].lstrip()
        else:
            return text
    return text


def _statements(sql: str) -> list[str]:
    """Split a script into statements.

    psycopg2 accepted multi-statement strings (three call sites pass a whole
    .sql migration file to execute()); sqlite3 does not. sqlite3.complete_statement
    is used rather than a regex split so semicolons inside literals survive.
    """
    body = sql.strip().rstrip(";")
    if ";" not in body:
        return [_strip_leading_comments(body)]
    parts: list[str] = []
    buffer = ""
    for line in body.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            parts.append(buffer.strip().rstrip(";").strip())
            buffer = ""
    tail = buffer.strip().rstrip(";").strip()
    if tail:
        parts.append(tail)
    # Drop chunks that are comments only (executing those raises).
    cleaned = []
    for part in parts:
        stripped = _strip_leading_comments(part)
        if stripped:
            cleaned.append(stripped)
    return cleaned


# ── JSON columns ────────────────────────────────────────────────────────────

# Columns declared JSONB in PostgreSQL, so psycopg2 handed callers parsed
# dict/list objects. They are plain TEXT in SQLite, so the read helpers decode
# them by column name; without this the callers would silently receive str.
# Derived from every JSONB declaration in the schema: db.py itself plus
# factors/routes.py and factors/routes_management.py.
_JSON_COLUMNS = frozenset(
    {
        "alerts",
        "decay",
        "details",
        "eval_fields",
        "filters",
        "group_summary",
        "ic_histogram",
        "ic_stats",
        "logs_json",
        "ls_cumulative",
        "nav",
        "new_value",
        "old_value",
        "params",
        "period_stats",
        "processors",
        "result",
        "signal_stability",
        "source_detail",
        "stats",
        "value",
    }
)


def _row_dict(columns: list[str], row) -> dict:
    """Build a row dict, decoding JSON columns back into Python objects."""
    out = {}
    for name, value in zip(columns, row, strict=False):
        if value is not None and name in _JSON_COLUMNS and isinstance(value, str):
            with suppress(TypeError, ValueError):
                value = json.loads(value)
        out[name] = value
    return out


# ── psycopg2-shaped facades ─────────────────────────────────────────────────

_Column = namedtuple(
    "_Column", "name type_code display_size internal_size precision scale null_ok"
)


class _Cursor:
    """Thin psycopg2-cursor facade over a sqlite3 cursor.

    Applies the SQL translation shim and parameter adaptation so callers can
    keep writing PostgreSQL dialect, and exposes ``description[i].name`` plus
    ``mogrify()`` so psycopg2.extras.execute_values works against it.
    """

    def __init__(self, cur: sqlite3.Cursor, conn: "_Connection"):
        self._cur = cur
        self._conn = conn

    @property
    def connection(self) -> "_Connection":
        return self._conn

    @property
    def description(self):
        desc = self._cur.description
        if desc is None:
            return None
        return [_Column(*d) for d in desc]

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    @property
    def lastrowid(self) -> int:
        return self._cur.lastrowid

    def execute(self, sql, params=None):
        if isinstance(sql, (bytes, bytearray)):
            sql = sql.decode("utf-8", "replace")
        parts = _statements(sql)
        if len(parts) == 1:
            return self._execute_one(parts[0], params)
        if params:
            raise sqlite3.ProgrammingError(
                "parameters are not supported for multi-statement SQL"
            )
        for part in parts:
            self._execute_one(part, None)
        return None

    def executemany(self, sql, seq_of_params):
        stmt = _translate(sql, seq_of_params)
        rows = [_adapt_params(p) for p in (seq_of_params or ())]
        return self._cur.executemany(stmt, rows)

    def mogrify(self, template, args) -> bytes:
        """Render placeholders inline; psycopg2.extras.execute_values needs it."""
        text = template.decode("utf-8") if isinstance(template, (bytes, bytearray)) else template
        out: list[str] = []
        i = 0
        index = 0
        while i < len(text):
            if text[i] == "%" and i + 1 < len(text):
                nxt = text[i + 1]
                if nxt == "s":
                    out.append(_sql_literal(args[index]))
                    index += 1
                    i += 2
                    continue
                if nxt == "%":
                    out.append("%")
                    i += 2
                    continue
            out.append(text[i])
            i += 1
        return "".join(out).encode("utf-8")

    def fetchone(self):
        return self._cur.fetchone()

    def fetchmany(self, size=None):
        if size is None:
            return self._cur.fetchmany()
        return self._cur.fetchmany(size)

    def fetchall(self):
        return self._cur.fetchall()

    def close(self) -> None:
        self._cur.close()

    def __iter__(self):
        return iter(self._cur)

    def __enter__(self) -> "_Cursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _execute_one(self, sql: str, params):
        if not params:
            # SQLite has no ADD/DROP COLUMN IF [NOT] EXISTS — do it from Python.
            match = _ADD_COLUMN_RE.match(sql)
            if match:
                add_column_if_missing(
                    match.group(1), match.group(2), match.group(3), self._cur.connection
                )
                return None
            match = _DROP_COLUMN_RE.match(sql)
            if match:
                drop_column_if_exists(match.group(1), match.group(2), self._cur.connection)
                return None
        stmt = _translate(sql, params)
        if params is None:
            return self._cur.execute(stmt)
        return self._cur.execute(stmt, _adapt_params(params))


class _Connection:
    """Thin psycopg2-connection facade over a sqlite3 connection."""

    # psycopg2.extras.execute_values encodes through encodings[cur.connection.encoding]
    encoding = "UTF8"

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def cursor(self) -> _Cursor:
        return _Cursor(self._conn.cursor(), self)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()

    def executescript(self, script: str) -> None:
        self._conn.executescript(script)


# ── Column migration helpers ────────────────────────────────────────────────

def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def add_column_if_missing(
    table: str, column: str, ddl: str, conn: sqlite3.Connection | None = None
) -> bool:
    """SQLite's ``ADD COLUMN IF NOT EXISTS`` is a no-op; gate it on PRAGMA table_info."""
    target = conn if conn is not None else _get_conn()
    if target is None:
        return False
    if not _table_exists(target, table):
        logger.debug(f"add_column_if_missing: no table {table}, skipping {column}")
        return False
    if column in _table_columns(target, table):
        return False
    statement = f"ALTER TABLE {table} ADD COLUMN {column} {_translate(ddl, fragment=True)}"
    try:
        target.execute(statement)
    except sqlite3.OperationalError as e:
        match = _DEFAULT_EXPR_RE.search(statement)
        if not match:
            raise
        # SQLite only accepts a non-constant DEFAULT on ADD COLUMN while the
        # table is empty; add the column plain and backfill existing rows.
        logger.debug(f"add_column_if_missing: inlining DEFAULT for {table}.{column}: {e}")
        target.execute(_DEFAULT_EXPR_RE.sub("", statement))
        target.execute(
            f"UPDATE {table} SET {column} = {match.group(1)} WHERE {column} IS NULL"
        )
    return True


def drop_column_if_exists(
    table: str, column: str, conn: sqlite3.Connection | None = None
) -> bool:
    """SQLite's ``DROP COLUMN IF EXISTS`` is a no-op; gate it on PRAGMA table_info."""
    target = conn if conn is not None else _get_conn()
    if target is None or not _table_exists(target, table):
        return False
    if column not in _table_columns(target, table):
        return False
    try:
        target.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        return True
    except sqlite3.OperationalError as e:
        logger.warning(f"drop_column_if_exists: cannot drop {table}.{column}: {e}")
        return False


# ── Public API ──────────────────────────────────────────────────────────────

@contextmanager
def _connection():
    """Yield this thread's connection for the duration of the context.

    Yields a psycopg2-like object (cursor/commit/rollback); rolls back if the
    body raises. Never commits on the caller's behalf — callers do that.
    """
    raw = _get_conn()
    if raw is None:
        yield None
        return
    try:
        yield _Connection(raw)
    except Exception:
        with suppress(Exception):
            raw.rollback()
        raise


def is_available() -> bool:
    """True if the SQLite file can be opened."""
    return _get_conn() is not None


def ensure_available():
    """Raise RuntimeError if the SQLite file cannot be opened."""
    if not is_available():
        raise RuntimeError(f"SQLite database not available at {_db_path()}")


def get_conn() -> _Connection | None:
    """Return this thread's connection. Caller must NOT close it.

    Prefer using query()/execute() or the _connection() context manager instead.
    """
    raw = _get_conn()
    if raw is None:
        return None
    return _Connection(raw)


def putconn(conn):
    """No-op: connections are per-thread and long-lived, there is no pool."""
    return None


# ── Custom exception ────────────────────────────────────────────────────────

class DBError(Exception):
    """Raised when a database operation fails. Callers can distinguish
    "not found" (empty result from successful query) from "DB error"."""
    pass

# ── Async wrappers (non-blocking for FastAPI event loop) ────────────────────

async def aquery(sql: str, params: tuple = (), row_factory=None) -> list[dict]:
    """Async wrapper around query(). Runs in thread pool to avoid blocking."""
    return await asyncio.to_thread(query, sql, params, row_factory)

async def aexecute(sql: str, params: tuple = ()) -> None:
    """Async wrapper around execute(). Runs in thread pool."""
    return await asyncio.to_thread(execute, sql, params)

async def aexecute_one(sql: str, params: tuple = ()):
    """Async wrapper around execute_one(). Runs in thread pool."""
    return await asyncio.to_thread(execute_one, sql, params)

# ── Transaction context manager ─────────────────────────────────────────────

@contextmanager
def transaction():
    """Use a single connection for multiple statements in one transaction.

    Usage:
        with transaction() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE factor_registry SET ...")
            # commit happens automatically; rollback on exception
    """
    with _connection() as conn:
        if conn is None:
            raise DBError("SQLite database not available")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

def close():
    """Close this thread's connection. Other threads are unaffected."""
    conn = getattr(_local, "conn", None)
    _local.conn = None
    if conn is not None:
        try:
            conn.close()
            logger.info("SQLite connection closed")
        except Exception as e:
            logger.warning(f"SQLite close failed: {e}")

# ── Schema Initialization ──────────────────────────────────────────────────

_SCHEMA_SQL = """
-- ═══════════════════════════════════════════════════════════
-- Factor storage
-- ═══════════════════════════════════════════════════════════

-- eval_* records the environment the expression was validated against. An
-- expression is not self-contained: $close is the adjusted close, and it only
-- means anything relative to a field set, an engine version and a calendar. When
-- several projects register factors into one library, a store swap or rebuild is
-- otherwise undetectable.
CREATE TABLE IF NOT EXISTS factor_registry (
    factor_id       TEXT PRIMARY KEY,
    factor_name     TEXT UNIQUE NOT NULL,
    category        TEXT NOT NULL DEFAULT 'other',
    description     TEXT DEFAULT '',
    status          TEXT DEFAULT 'active',
    source          TEXT DEFAULT 'manual',
    factor_type     TEXT DEFAULT 'time_series',
    expression      TEXT DEFAULT '',
    processors      TEXT DEFAULT '[]',
    eval_provider   TEXT DEFAULT '',
    eval_qlib_version TEXT DEFAULT '',
    eval_fields     TEXT DEFAULT '[]',
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Per-market IC summary metrics (updated on each compute run)
-- symbol_count/date_count/total_values describe the factor values that were
-- evaluated for this (factor, market): distinct instruments, distinct dates and
-- total non-null values. symbol_count is also the weight used when pooling IC
-- across markets, so it must be a symbol count, not a date count.
-- Written by: routes_compute.py
-- Read by: routes_core.py, routes_advanced.py

CREATE TABLE IF NOT EXISTS factor_ic_metrics (
    factor_name       TEXT NOT NULL,
    stock_pool        TEXT NOT NULL DEFAULT '',
    ic_mean           REAL DEFAULT 0,
    ic_std            REAL DEFAULT 0,
    ic_ir             REAL DEFAULT 0,
    ic_positive_ratio REAL DEFAULT 0,
    symbol_count      INTEGER DEFAULT 0,
    date_count        INTEGER DEFAULT 0,
    total_values      INTEGER DEFAULT 0,
    computed_at       TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (factor_name, stock_pool)
);

CREATE TABLE IF NOT EXISTS factor_ic_timeseries (
    factor_name TEXT NOT NULL,
    stock_pool  TEXT NOT NULL DEFAULT '',
    date        DATE NOT NULL,
    ic_value    REAL,
    PRIMARY KEY (factor_name, stock_pool, date)
);
CREATE INDEX IF NOT EXISTS idx_ic_ts_factor ON factor_ic_timeseries (factor_name, stock_pool, date);

-- Compute job history (persistent task tracking)

CREATE TABLE IF NOT EXISTS compute_jobs (
    id              TEXT PRIMARY KEY,
    library_id      TEXT NOT NULL,
    library_name    TEXT NOT NULL,
    stock_pool      TEXT DEFAULT '',
    factor_pool     TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'running',
    progress        REAL DEFAULT 0,
    total_factors   INT DEFAULT 0,
    computed_factors INT DEFAULT 0,
    params_json     TEXT DEFAULT '{}',
    error           TEXT DEFAULT '',
    created_at      TEXT DEFAULT (datetime('now')),
    started_at      TEXT DEFAULT (datetime('now')),
    completed_at    TEXT,
    duration_seconds REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_compute_jobs_status ON compute_jobs (status);
CREATE INDEX IF NOT EXISTS idx_compute_jobs_created ON compute_jobs (created_at DESC);

CREATE TABLE IF NOT EXISTS compute_job_logs (
    id              INTEGER PRIMARY KEY,
    job_id          TEXT NOT NULL REFERENCES compute_jobs(id) ON DELETE CASCADE,
    log_ts          TEXT NOT NULL,
    log_msg         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_compute_job_logs_job_id ON compute_job_logs(job_id);

-- Factor economic cache (group returns, NAV, LS cumulative — computed on-demand)

CREATE TABLE IF NOT EXISTS factor_economic_cache (
    factor_name       TEXT NOT NULL,
    stock_pool        TEXT NOT NULL DEFAULT '',
    group_summary     TEXT NOT NULL DEFAULT '[]',
    ls_cumulative     TEXT NOT NULL DEFAULT '[]',
    nav               TEXT NOT NULL DEFAULT '[]',
    signal_stability  TEXT NOT NULL DEFAULT '{}',
    n_groups          INTEGER DEFAULT 5,
    total_dates       INTEGER DEFAULT 0,
    ls_annualized     REAL DEFAULT 0,
    ls_sharpe         REAL DEFAULT 0,
    max_drawdown      REAL DEFAULT 0,
    hit_rate          REAL DEFAULT 0,
    computed_at       TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (factor_name, stock_pool)
);

-- Factor peer correlation cache (computed on-demand)

CREATE TABLE IF NOT EXISTS factor_peer_correlation (
    factor_name    TEXT NOT NULL,
    stock_pool     TEXT NOT NULL DEFAULT '',
    peer_factor    TEXT NOT NULL,
    correlation    REAL,
    computed_at    TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (factor_name, stock_pool, peer_factor)
);

-- ═══════════════════════════════════════════════════════════
-- Stock status (trading status, ST, suspension, delisting)
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS stock_status (
    code            TEXT PRIMARY KEY,
    name            TEXT,
    market          TEXT,
    industry        TEXT,
    list_date       DATE,
    delist_date     DATE,
    is_trading      INTEGER DEFAULT 1,
    is_st          INTEGER DEFAULT 0,
    is_suspended    INTEGER DEFAULT 0,
    updated_at      TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_stock_status_trading ON stock_status(is_trading);
CREATE INDEX IF NOT EXISTS idx_stock_status_st ON stock_status(is_st);

-- ═══════════════════════════════════════════════════════════
-- System settings (one row per section)
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS system_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ═══════════════════════════════════════════════════════════
-- Performance indexes for factor module queries
-- ═══════════════════════════════════════════════════════════
CREATE INDEX IF NOT EXISTS idx_factor_registry_status ON factor_registry (status);
CREATE INDEX IF NOT EXISTS idx_factor_registry_name ON factor_registry (factor_name);
CREATE INDEX IF NOT EXISTS idx_ic_metrics_abs_ic ON factor_ic_metrics ((ABS(ic_mean)));
CREATE INDEX IF NOT EXISTS idx_economic_cache_pool ON factor_economic_cache (stock_pool);
CREATE INDEX IF NOT EXISTS idx_factor_registry_type ON factor_registry (factor_type);
-- Cross-project batch ingest lookups (Phase 2): the idempotency check in
-- /api/factor/batch queries by batch_id on every call, so an index is
-- required once the registry has more than a few thousand factors.
CREATE INDEX IF NOT EXISTS idx_factor_registry_batch ON factor_registry (batch_id) WHERE batch_id <> '';
CREATE INDEX IF NOT EXISTS idx_factor_registry_mined_by ON factor_registry (mined_by) WHERE mined_by <> '';
CREATE INDEX IF NOT EXISTS idx_ic_metrics_ingest_batch ON factor_ic_metrics (ingest_batch_id) WHERE ingest_batch_id <> '';

-- ═══════════════════════════════════════════════════════════
-- Persistent compute state (was in-memory _compute_state)
-- ═══════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS compute_state (
    id              TEXT PRIMARY KEY DEFAULT 'global',
    status          TEXT DEFAULT 'idle',
    progress        INTEGER DEFAULT 0,
    total           INTEGER DEFAULT 0,
    computed        INTEGER DEFAULT 0,
    error           TEXT DEFAULT '',
    logs_json       TEXT DEFAULT '[]',
    task_id         TEXT DEFAULT '',
    last_computed_at TEXT,
    updated_at      TEXT DEFAULT (datetime('now'))
);
-- Seed initial row if not exists
INSERT INTO compute_state (id) SELECT 'global' WHERE NOT EXISTS (SELECT 1 FROM compute_state WHERE id = 'global');

-- ═══════════════════════════════════════════════════════════
-- API tokens (per-project caller identity for cross-project ingest)
-- ═══════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS api_tokens (
    token_hash      TEXT PRIMARY KEY,
    project_name    TEXT NOT NULL,
    scopes          TEXT NOT NULL DEFAULT '["read","register","ingest"]',
    enabled         INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    last_used_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_api_tokens_project ON api_tokens (project_name);
"""

# Column migrations that PostgreSQL expressed as ADD COLUMN IF NOT EXISTS.
# They are replayed through the shim, which routes them to add_column_if_missing.
_SCHEMA_COLUMN_ADDITIONS = (
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS factor_type TEXT DEFAULT 'time_series'",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS expression TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS processors TEXT DEFAULT '[]'",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS eval_provider TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS eval_qlib_version TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS eval_fields TEXT DEFAULT '[]'",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS author TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS expected_direction TEXT DEFAULT 'higher_is_long'",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS forward_period INTEGER DEFAULT 1",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS submission_status TEXT DEFAULT 'pending'",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS reviewer TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS review_notes TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS theoretical_basis TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS reference TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS tags TEXT DEFAULT '[]'",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS rebalance_frequency TEXT DEFAULT 'daily'",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS computation_cost_hint TEXT DEFAULT 'low'",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS license TEXT DEFAULT 'internal'",
    "ALTER TABLE factor_ic_metrics ADD COLUMN IF NOT EXISTS total_values INTEGER DEFAULT 0",
    # Cross-project batch ingest (Phase 2): provenance for factors arriving from
    # AlphaGPT / AlphaGen / external compute runs. batch_id makes the call
    # idempotent; mined_* attributes which miner produced the expression.
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS batch_id TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS mined_by TEXT DEFAULT ''",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS mined_at TIMESTAMPTZ",
    "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS miner_config_hash TEXT DEFAULT ''",
    "ALTER TABLE factor_ic_metrics ADD COLUMN IF NOT EXISTS ingest_batch_id TEXT DEFAULT ''",
)

# Tables retired from the schema.
# - factor_values mirrored every factor's expression output into SQLite; nothing ever
#   read it back (Qlib recomputes from the expression on demand).
# - factor_analysis_cache and factor_backtest_cache were the storage for factor
#   analysis and portfolio backtests. Nothing ever wrote either one, and the portfolio
#   backtest itself is gone — this project manages the factor library, it does not
#   build portfolios.
_SCHEMA_TABLE_DROPS = ("factor_values", "factor_analysis_cache", "factor_backtest_cache")


def drop_table_if_exists(table: str, conn: sqlite3.Connection | None = None) -> bool:
    """Gate a DROP TABLE on the table actually existing (SQLite has no IF EXISTS
    for the retired-table migrations, and they must stay idempotent)."""
    target = conn if conn is not None else _get_conn()
    if target is None or not _table_exists(target, table):
        return False
    target.execute(f"DROP TABLE {table}")
    logger.info(f"Dropped retired table {table}")
    return True


def rename_column_if_exists(
    table: str, old: str, new: str, conn: sqlite3.Connection | None = None
) -> bool:
    """Gate a RENAME COLUMN on the old name being present and the new one absent —
    RENAME COLUMN has no IF EXISTS form and is not idempotent."""
    target = conn if conn is not None else _get_conn()
    if target is None or not _table_exists(target, table):
        return False
    columns = _table_columns(target, table)
    if old not in columns or new in columns:
        return False
    target.execute(f"ALTER TABLE {table} RENAME COLUMN {old} TO {new}")
    logger.info(f"Renamed {table}.{old} -> {new}")
    return True


# How far a factor has got towards live trading. Set by hand — it states a judgement
# ("I might put this in production"), not something derivable from the data. Defaults
# to `inventory` so that machine-mined factors arriving in bulk sink to the bottom
# instead of swelling the two tiers that people actually work with.
TIERS = ("inventory", "candidate", "live")


def _migrate_workflow_stage_to_tier(conn: sqlite3.Connection) -> None:
    """Retire the five-stage research workflow in favour of the three tiers.

    Those stages described a process — evaluation, backtest — that this project
    deliberately does not run, and nothing ever read the column. Every old stage value
    collapses to `inventory` rather than being mapped onto a tier: the old labels were
    never a statement about production, so promoting `production` to `live` would
    invent a judgement nobody made.
    """
    rename_column_if_exists("factor_registry", "workflow_stage", "tier", conn)
    if "tier" not in _table_columns(conn, "factor_registry"):
        return
    conn.execute(
        f"UPDATE factor_registry SET tier = 'inventory' "
        f"WHERE tier IS NULL OR tier NOT IN ({','.join('?' * len(TIERS))})",
        TIERS,
    )


def init_schema() -> bool:
    """Create all tables, indexes and column migrations. Idempotent."""
    raw = _get_conn()
    if raw is None:
        return False
    with write_lock:
        try:
            raw.executescript(_SCHEMA_SQL)
            cur = _Connection(raw).cursor()
            for statement in _SCHEMA_COLUMN_ADDITIONS:
                cur.execute(statement)
            cur.close()
            _migrate_workflow_stage_to_tier(raw)
            for table in _SCHEMA_TABLE_DROPS:
                drop_table_if_exists(table, raw)
            # Backfill seed factors with default author + approved status so the
            # submission workflow has something to display for legacy rows.
            cur = _Connection(raw).cursor()
            cur.execute(
                "UPDATE factor_registry SET author = 'alpha158-seed' "
                "WHERE author = '' AND factor_name LIKE 'a158\\_%' ESCAPE '\\'"
            )
            cur.execute(
                "UPDATE factor_registry SET submission_status = 'approved' "
                "WHERE submission_status = 'pending' AND factor_name LIKE 'a158\\_%' ESCAPE '\\'"
            )
            cur.close()
            raw.commit()
            logger.info(f"SQLite schema initialized at {_db_path()}")
            return True
        except Exception as e:
            logger.error(f"Schema initialization failed: {e}")
            with suppress(Exception):
                raw.rollback()
            return False

# ── Query helpers (thread-safe; each thread reuses its own connection) ──────

def query(sql: str, params: tuple = (), row_factory=None) -> list[dict]:
    """Execute a SELECT query, return list of dicts. Thread-safe."""
    with _connection() as conn:
        if conn is None:
            return []
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            if cur.description is None:
                cur.close()
                return []
            columns = [desc[0] for desc in cur.description]
            rows = [_row_dict(columns, row) for row in cur.fetchall()]
            cur.close()
            return [row_factory(r) for r in rows] if row_factory else rows
        except Exception as e:
            logger.error(f"query() error: {e} | SQL: {sql}")
            raise DBError(f"Query failed: {e}") from e

def execute(sql: str, params: tuple = ()):
    """Execute an INSERT/UPDATE/DELETE. Thread-safe. Auto-commits."""
    with write_lock, _connection() as conn:
            if conn is None:
                return
            try:
                cur = conn.cursor()
                cur.execute(sql, params)
                conn.commit()
                cur.close()
            except Exception as e:
                logger.error(f"execute() error: {e} | SQL: {sql}")
                with suppress(Exception):
                    conn.rollback()
                raise

def execute_one(sql: str, params: tuple = ()):
    """Execute a SELECT and return the first row as dict, or None. Thread-safe."""
    with _connection() as conn:
        if conn is None:
            return None
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            if cur.description is None:
                cur.close()
                return None
            columns = [desc[0] for desc in cur.description]
            row = cur.fetchone()
            cur.close()
            if row is None:
                return None
            return _row_dict(columns, row)
        except Exception as e:
            logger.error(f"execute_one() error: {e} | SQL: {sql}")
            raise DBError(f"execute_one failed: {e}") from e

def execute_returning(sql: str, params: tuple = ()):
    """Execute INSERT/UPDATE/DELETE with RETURNING, return list of dicts. Thread-safe."""
    with write_lock, _connection() as conn:
            if conn is None:
                return []
            try:
                cur = conn.cursor()
                cur.execute(sql, params)
                if cur.description is None:
                    cur.close()
                    return []
                columns = [desc[0] for desc in cur.description]
                rows = [_row_dict(columns, row) for row in cur.fetchall()]
                conn.commit()
                cur.close()
                return rows
            except Exception:
                conn.rollback()
                return []

# Backward-compat alias (deprecated, will be removed)
executeReturning = execute_returning

_VALUES_LIST_RE = re.compile(r"\bVALUES\s+%s\b", re.IGNORECASE)


def _expand_values(sql: str, n_cols: int) -> str:
    """Expand psycopg2's ``VALUES %s`` into an explicit ``VALUES (?, ?, ...)``."""
    placeholders = ", ".join(["?"] * n_cols)
    expanded, count = _VALUES_LIST_RE.subn(f"VALUES ({placeholders})", sql, count=1)
    if count == 0:
        raise DBError("execute_values(): SQL has no 'VALUES %s' placeholder")
    return expanded


def execute_values(cur, sql: str = None, rows: list[tuple] = None, template=None, page_size: int = 10000):
    """Bulk INSERT, batched into multi-row VALUES statements.

    Accepts psycopg2's ``execute_values(cursor, sql, rows, page_size=...)`` form, so
    callers that manage their own cursor and transaction keep working, and the plain
    ``(sql, rows)`` form for callers that have no cursor. With a cursor the caller owns
    the commit; without one this opens a connection and commits itself.

    SQLite binds at most SQLITE_MAX_VARIABLE_NUMBER parameters per statement, so the
    batch size is derived from page_size and the column count.

    Args:
        cur: A cursor from ``_connection()``, or the SQL string in the plain form.
        sql: Full INSERT statement, e.g.
            "INSERT INTO t (a,b,c) VALUES (%s,%s,%s) ON CONFLICT ..."
            (psycopg2's single ``VALUES %s`` form is also accepted)
        rows: List of tuples to insert.
        page_size: Max rows per statement.
    """
    if isinstance(cur, str):
        cur, sql, rows = None, cur, sql
    if not rows:
        return
    n_cols = len(rows[0])
    statement = _expand_values(sql, n_cols) if _VALUES_LIST_RE.search(sql) else sql
    max_vars = 32766 if sqlite3.sqlite_version_info >= (3, 32) else 999
    batch_size = max(1, min(page_size, max_vars // max(n_cols, 1)))

    if cur is not None:
        with write_lock:
            for start in range(0, len(rows), batch_size):
                cur.executemany(statement, rows[start : start + batch_size])
        return

    with write_lock, _connection() as conn:
            if conn is None:
                return
            try:
                own = conn.cursor()
                for start in range(0, len(rows), batch_size):
                    own.executemany(statement, rows[start : start + batch_size])
                conn.commit()
                own.close()
            except Exception as e:
                logger.error(f"execute_values() error: {e}")
                with suppress(Exception):
                    conn.rollback()
                raise
