"""PostgreSQL + TimescaleDB — thread-safe database layer with connection pooling.

All business data (experiments, tasks, users, live trading, etc.)
and time-series data (daily/minute bars, factor values) are stored here.

Usage:
    from backend.core.db import db
    db.ensure_available()          # raises if PG not configured
    db.init_schema()               # CREATE TABLE + hypertables
    db.query("SELECT ...")         # thread-safe, borrows from pool

When DATABASE_URL is not set, db.available returns False and callers
should fall back to legacy storage (SQLite/memory).
"""

import asyncio
import logging
import os
import threading
from contextlib import contextmanager
from typing import Optional

import psycopg2
from psycopg2 import extras, pool

logger = logging.getLogger(__name__)

# ── Connection Pool ─────────────────────────────────────────────────────────

_pool: Optional[pool.ThreadedConnectionPool] = None
_pool_lock = threading.Lock()
_DATABASE_URL: str | None = None


def _resolve_url() -> str | None:
    """Resolve DATABASE_URL from env or default docker-compose service name."""
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    if os.environ.get("DEV_MODE"):
        # Local dev without Docker — try localhost fallback
        return "postgresql://alphaforge:alphaforge@localhost:5432/alphaforge"
    return "postgresql://alphaforge:alphaforge@postgres:5432/alphaforge"


def _ensure_pool() -> Optional[pool.ThreadedConnectionPool]:
    """Lazy-init the connection pool. Thread-safe."""
    global _pool, _DATABASE_URL
    if _pool is not None:
        return _pool

    with _pool_lock:
        if _pool is not None:
            return _pool

        url = _resolve_url()
        if not url:
            return None

        _DATABASE_URL = url
        try:
            _pool = pool.ThreadedConnectionPool(
                minconn=5, maxconn=50, dsn=url
            )
            # Test the pool
            conn = _pool.getconn()
            conn.close()
            _pool.putconn(conn)
            logger.info("PostgreSQL pool created (min=5, max=50)")
        except Exception as e:
            logger.warning(f"PostgreSQL pool creation failed: {e}")
            _pool = None
    return _pool


@contextmanager
def _connection():
    """Borrow a connection from the pool for the duration of the context."""
    p = _ensure_pool()
    if p is None:
        yield None
        return
    conn = p.getconn()
    try:
        yield conn
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        p.putconn(conn)


# ── Public API ──────────────────────────────────────────────────────────────

def is_available() -> bool:
    """True if PostgreSQL is configured and reachable."""
    p = _ensure_pool()
    return p is not None


def ensure_available():
    """Raise RuntimeError if PostgreSQL is not available."""
    if not is_available():
        raise RuntimeError(
            "PostgreSQL not available. Set DATABASE_URL env var "
            "or start Docker Compose (docker compose up -d postgres)."
        )


def get_conn():
    """Get a fresh connection from the pool. Caller MUST call putconn() when done.

    Prefer using query()/execute() or the _connection() context manager instead.
    """
    p = _ensure_pool()
    if p is None:
        return None
    return p.getconn()


def putconn(conn):
    """Return a connection to the pool."""
    p = _ensure_pool()
    if p is not None and conn is not None:
        p.putconn(conn)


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
    """Borrow a single connection for multiple statements in one transaction.

    Usage:
        with transaction() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE tasks SET ...")
            cur.execute("UPDATE training_nodes SET ...")
            # commit happens automatically; rollback on exception
    """
    with _connection() as conn:
        if conn is None:
            raise DBError("PostgreSQL not available")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def close():
    """Close all connections in the pool."""
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.closeall()
            _pool = None
            logger.info("PostgreSQL pool closed")


# ── Schema Initialization ──────────────────────────────────────────────────

_SCHEMA_SQL = """
-- ═══════════════════════════════════════════════════════════
-- Time-series hypertables
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS daily_bars (
    symbol          TEXT NOT NULL,
    date            DATE NOT NULL,
    period          TEXT NOT NULL DEFAULT '1d',
    open            DOUBLE PRECISION,
    high            DOUBLE PRECISION,
    low             DOUBLE PRECISION,
    close           DOUBLE PRECISION,
    volume          DOUBLE PRECISION,
    amount          DOUBLE PRECISION,
    adjusted_close  DOUBLE PRECISION,
    source          TEXT DEFAULT 'qmt',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (symbol, date, period)
);

CREATE TABLE IF NOT EXISTS minute_bars (
    symbol      TEXT NOT NULL,
    period      TEXT NOT NULL,
    datetime    TIMESTAMPTZ NOT NULL,
    open        DOUBLE PRECISION,
    high        DOUBLE PRECISION,
    low         DOUBLE PRECISION,
    close       DOUBLE PRECISION,
    volume      DOUBLE PRECISION,
    amount      DOUBLE PRECISION,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (symbol, period, datetime)
);

CREATE TABLE IF NOT EXISTS tick_bars (
    symbol          TEXT NOT NULL,
    time            TIMESTAMPTZ NOT NULL,
    last_price      DOUBLE PRECISION,
    last_volume     DOUBLE PRECISION,
    volume          DOUBLE PRECISION,
    amount          DOUBLE PRECISION,
    open            DOUBLE PRECISION,
    high            DOUBLE PRECISION,
    low             DOUBLE PRECISION,
    close           DOUBLE PRECISION,
    bid1_price      DOUBLE PRECISION,
    bid1_volume     DOUBLE PRECISION,
    ask1_price      DOUBLE PRECISION,
    ask1_volume     DOUBLE PRECISION,
    bid2_price      DOUBLE PRECISION,
    bid2_volume     DOUBLE PRECISION,
    bid3_price      DOUBLE PRECISION,
    bid3_volume     DOUBLE PRECISION,
    bid4_price      DOUBLE PRECISION,
    bid4_volume     DOUBLE PRECISION,
    bid5_price      DOUBLE PRECISION,
    bid5_volume     DOUBLE PRECISION,
    ask2_price      DOUBLE PRECISION,
    ask2_volume     DOUBLE PRECISION,
    ask3_price      DOUBLE PRECISION,
    ask3_volume     DOUBLE PRECISION,
    ask4_price      DOUBLE PRECISION,
    ask4_volume     DOUBLE PRECISION,
    ask5_price      DOUBLE PRECISION,
    ask5_volume     DOUBLE PRECISION,
    open_interest   DOUBLE PRECISION,
    source          TEXT DEFAULT 'qmt',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (symbol, time)
);

CREATE TABLE IF NOT EXISTS factor_values (
    instrument  TEXT NOT NULL,
    date        DATE NOT NULL,
    factor_name TEXT NOT NULL,
    factor_value DOUBLE PRECISION,
    PRIMARY KEY (instrument, date, factor_name)
);

CREATE TABLE IF NOT EXISTS factor_registry (
    factor_id       TEXT PRIMARY KEY,
    factor_name     TEXT UNIQUE NOT NULL,
    category        TEXT NOT NULL DEFAULT 'other',
    description     TEXT DEFAULT '',
    status          TEXT DEFAULT 'active',
    source          TEXT DEFAULT 'manual',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS factor_metrics (
    factor_name       TEXT PRIMARY KEY,
    ic_mean           DOUBLE PRECISION DEFAULT 0,
    ic_std            DOUBLE PRECISION DEFAULT 0,
    ic_ir             DOUBLE PRECISION DEFAULT 0,
    ic_positive_ratio DOUBLE PRECISION DEFAULT 0,
    t_stat            DOUBLE PRECISION DEFAULT 0,
    coverage          INTEGER DEFAULT 0,
    symbol_count      INTEGER DEFAULT 0,
    date_count        INTEGER DEFAULT 0,
    computed_at       TIMESTAMPTZ DEFAULT NOW()
);

-- Per-pool IC summary metrics (updated on each compute/mining run)
-- Written by: routes_compute.py:141, miner.py:602, worker/envs/factor_env.py:325
-- Read by: routes_core.py:179/231, routes_analysis.py:290, routes_mining.py:480/542,
--          routes_fundamental.py:372, routes_live_gap.py:37

CREATE TABLE IF NOT EXISTS factor_ic_metrics (
    factor_name       TEXT NOT NULL,
    stock_pool        TEXT NOT NULL DEFAULT '',
    ic_mean           DOUBLE PRECISION DEFAULT 0,
    ic_std            DOUBLE PRECISION DEFAULT 0,
    ic_ir             DOUBLE PRECISION DEFAULT 0,
    ic_positive_ratio DOUBLE PRECISION DEFAULT 0,
    symbol_count      INTEGER DEFAULT 0,
    date_count        INTEGER DEFAULT 0,
    computed_at       TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (factor_name, stock_pool)
);

-- factor_pools table removed — was a dead feature (factor grouping that was never used in computation)

CREATE TABLE IF NOT EXISTS factor_libraries (
    id          TEXT PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,
    description TEXT DEFAULT '',
    stock_pool  TEXT DEFAULT '',
    factor_pool TEXT DEFAULT '',
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS factor_library_ic (
    id              TEXT,
    library_id      TEXT NOT NULL,
    factor_name     TEXT NOT NULL,
    ic_mean         DOUBLE PRECISION DEFAULT 0,
    ic_std          DOUBLE PRECISION DEFAULT 0,
    ic_ir           DOUBLE PRECISION DEFAULT 0,
    ic_positive_ratio DOUBLE PRECISION DEFAULT 0,
    symbol_count    INTEGER DEFAULT 0,
    date_count      INTEGER DEFAULT 0,
    computed_at     TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (library_id, factor_name)
);

-- ═══════════════════════════════════════════════════════════
-- Factor analysis cache (IC metrics only — computed during library compute)

CREATE TABLE IF NOT EXISTS factor_analysis_cache (
    factor_name       TEXT NOT NULL,
    stock_pool        TEXT NOT NULL DEFAULT '',
    ic_stats          JSONB NOT NULL DEFAULT '{}',
    ic_histogram      JSONB NOT NULL DEFAULT '[]',
    decay             JSONB NOT NULL DEFAULT '[]',
    period_stats      JSONB NOT NULL DEFAULT '[]',
    symbol_count      INTEGER DEFAULT 0,
    date_count        INTEGER DEFAULT 0,
    computed_at       TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (factor_name, stock_pool)
);

CREATE TABLE IF NOT EXISTS factor_ic_timeseries (
    factor_name TEXT NOT NULL,
    stock_pool  TEXT NOT NULL DEFAULT '',
    date        DATE NOT NULL,
    ic_value    DOUBLE PRECISION,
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
    progress        DOUBLE PRECISION DEFAULT 0,
    total_factors   INT DEFAULT 0,
    computed_factors INT DEFAULT 0,
    params_json     TEXT DEFAULT '{}',
    error           TEXT DEFAULT '',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    started_at      TIMESTAMPTZ DEFAULT NOW(),
    completed_at    TIMESTAMPTZ,
    duration_seconds REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_compute_jobs_status ON compute_jobs (status);
CREATE INDEX IF NOT EXISTS idx_compute_jobs_created ON compute_jobs (created_at DESC);

CREATE TABLE IF NOT EXISTS compute_job_logs (
    id              BIGSERIAL PRIMARY KEY,
    job_id          TEXT NOT NULL REFERENCES compute_jobs(id) ON DELETE CASCADE,
    log_ts          TEXT NOT NULL,
    log_msg         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_compute_job_logs_job_id ON compute_job_logs(job_id);

-- Factor economic cache (group returns, NAV, LS cumulative — computed on-demand)

CREATE TABLE IF NOT EXISTS factor_economic_cache (
    factor_name       TEXT NOT NULL,
    stock_pool        TEXT NOT NULL DEFAULT '',
    group_summary     JSONB NOT NULL DEFAULT '[]',
    ls_cumulative     JSONB NOT NULL DEFAULT '[]',
    nav               JSONB NOT NULL DEFAULT '[]',
    signal_stability  JSONB NOT NULL DEFAULT '{}',
    n_groups          INTEGER DEFAULT 5,
    total_dates       INTEGER DEFAULT 0,
    ls_annualized     DOUBLE PRECISION DEFAULT 0,
    ls_sharpe         DOUBLE PRECISION DEFAULT 0,
    max_drawdown      DOUBLE PRECISION DEFAULT 0,
    hit_rate          DOUBLE PRECISION DEFAULT 0,
    computed_at       TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (factor_name, stock_pool)
);

-- Factor peer correlation cache (computed on-demand)

CREATE TABLE IF NOT EXISTS factor_peer_correlation (
    factor_name    TEXT NOT NULL,
    stock_pool     TEXT NOT NULL DEFAULT '',
    peer_factor    TEXT NOT NULL,
    correlation    DOUBLE PRECISION,
    computed_at    TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (factor_name, stock_pool, peer_factor)
);

CREATE TABLE IF NOT EXISTS factor_backtest_cache (
    factor_name TEXT NOT NULL,
    stock_pool  TEXT NOT NULL DEFAULT '',
    ls_cumulative    JSONB,
    group_summary    JSONB,
    nav              JSONB,
    stats            JSONB,
    n_groups         INTEGER,
    total_dates      INTEGER,
    ls_annualized    DOUBLE PRECISION,
    ls_sharpe        DOUBLE PRECISION,
    max_drawdown     DOUBLE PRECISION,
    hit_rate         DOUBLE PRECISION,
    score            DOUBLE PRECISION,
    computed_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (factor_name, stock_pool)
);

CREATE TABLE IF NOT EXISTS factor_comparison_cache (
    stock_pool   TEXT NOT NULL DEFAULT '',
    results      JSONB,
    n_factors    INTEGER,
    universe_size INTEGER,
    computed_at  TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (stock_pool)
);

-- ═══════════════════════════════════════════════════════════
-- Experiment tracking
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS experiments (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT DEFAULT '',
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS runs (
    id              TEXT PRIMARY KEY,
    experiment_id   TEXT REFERENCES experiments(id),
    experiment_name TEXT NOT NULL,
    run_name        TEXT NOT NULL,
    model_type      TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'running',
    params_json     TEXT DEFAULT '{}',
    metrics_json    TEXT DEFAULT '{}',
    tags_json       TEXT DEFAULT '[]',
    parent_run_id   TEXT REFERENCES runs(id),
    curves_json     TEXT DEFAULT '{}',
    artifacts_json  TEXT DEFAULT '[]',
    notes           TEXT DEFAULT '',
    started_at      TIMESTAMPTZ NOT NULL,
    completed_at    TIMESTAMPTZ,
    error           TEXT DEFAULT '',
    duration_seconds REAL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_runs_experiment ON runs(experiment_id);
CREATE INDEX IF NOT EXISTS idx_runs_model_type ON runs(model_type);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);
CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_parent ON runs(parent_run_id);

CREATE TABLE IF NOT EXISTS run_metrics (
    run_id        TEXT REFERENCES runs(id),
    metric_name   TEXT,
    metric_value  DOUBLE PRECISION,
    PRIMARY KEY (run_id, metric_name)
);
CREATE INDEX IF NOT EXISTS idx_metrics_name ON run_metrics(metric_name);
CREATE INDEX IF NOT EXISTS idx_metrics_value ON run_metrics(metric_value);

-- ═══════════════════════════════════════════════════════════
-- Tasks
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS tasks (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    type            TEXT NOT NULL,
    env             TEXT,
    node_id         TEXT,
    status          TEXT NOT NULL DEFAULT 'queued',
    progress        DOUBLE PRECISION DEFAULT 0,
    priority        INT DEFAULT 0,
    params_json     TEXT DEFAULT '{}',
    metrics_json    TEXT DEFAULT '{}',
    error           TEXT DEFAULT '',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    duration_seconds REAL DEFAULT 0
);

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS node_id TEXT;

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_type ON tasks(type);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at DESC);

-- ═══════════════════════════════════════════════════════════
-- Training environments
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS environments (
    name            TEXT PRIMARY KEY,
    env_type        TEXT NOT NULL,
    class_path      TEXT NOT NULL,
    description     TEXT DEFAULT '',
    params_schema   TEXT DEFAULT '{}',
    requires_gpu    BOOLEAN DEFAULT FALSE,
    dependencies    TEXT DEFAULT '[]',
    enabled         BOOLEAN DEFAULT TRUE,
    tags            TEXT DEFAULT '[]'
);

-- ═══════════════════════════════════════════════════════════
-- Strategies
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS strategies (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    strategy_type   TEXT NOT NULL,
    model_id        TEXT DEFAULT '',
    factor_names    TEXT DEFAULT '[]',
    stock_pool_id   TEXT DEFAULT '',
    config          TEXT DEFAULT '{}',
    universe        TEXT DEFAULT '[]',
    account_ids     TEXT DEFAULT '[]',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    status          TEXT DEFAULT 'draft',
    backtest_metrics TEXT DEFAULT '{}'
);

ALTER TABLE strategies ADD COLUMN IF NOT EXISTS stock_pool_id TEXT DEFAULT '';

-- ═══════════════════════════════════════════════════════════
-- Auth / Users
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS users (
    username        TEXT PRIMARY KEY,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'viewer',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    last_login      TEXT DEFAULT ''
);

-- ═══════════════════════════════════════════════════════════
-- Live trading
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS live_positions (
    symbol          TEXT NOT NULL,
    account_type    TEXT NOT NULL DEFAULT 'live',
    account_id      TEXT DEFAULT '',
    data            TEXT NOT NULL,
    updated_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (symbol, account_type, account_id)
);

CREATE TABLE IF NOT EXISTS live_orders (
    id              SERIAL PRIMARY KEY,
    order_id        TEXT,
    symbol          TEXT,
    account_type    TEXT NOT NULL DEFAULT 'live',
    account_id      TEXT DEFAULT '',
    data            TEXT NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_live_orders_time ON live_orders(created_at);
CREATE INDEX IF NOT EXISTS idx_live_orders_account ON live_orders(account_id);

CREATE TABLE IF NOT EXISTS live_pnl (
    id              SERIAL PRIMARY KEY,
    account_type    TEXT NOT NULL DEFAULT 'live',
    account_id      TEXT DEFAULT '',
    data            TEXT NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_live_pnl_time ON live_pnl(created_at);
CREATE INDEX IF NOT EXISTS idx_live_pnl_account ON live_pnl(account_id);

CREATE TABLE IF NOT EXISTS live_accounts (
    id              SERIAL PRIMARY KEY,
    account_type    TEXT,
    account_id      TEXT DEFAULT '',
    data            TEXT NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════
-- Paper trading
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS paper_accounts (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    initial_capital DOUBLE PRECISION NOT NULL,
    strategy_ids    TEXT DEFAULT '[]',
    symbols         TEXT DEFAULT '[]',
    stock_pool_id   TEXT DEFAULT '',
    status          TEXT DEFAULT 'running',
    notes           TEXT DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE paper_accounts ADD COLUMN IF NOT EXISTS notes TEXT DEFAULT '{}';
ALTER TABLE paper_accounts ADD COLUMN IF NOT EXISTS stock_pool_id TEXT DEFAULT '';

CREATE TABLE IF NOT EXISTS paper_orders (
    id              SERIAL PRIMARY KEY,
    account_id      TEXT NOT NULL,
    data            TEXT NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_paper_orders_account ON paper_orders(account_id);

CREATE TABLE IF NOT EXISTS paper_positions (
    id              SERIAL PRIMARY KEY,
    account_id      TEXT NOT NULL,
    data            TEXT NOT NULL,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_paper_positions_account ON paper_positions(account_id);

CREATE TABLE IF NOT EXISTS paper_pnl (
    id              SERIAL PRIMARY KEY,
    account_id      TEXT NOT NULL,
    data            TEXT NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_paper_pnl_account ON paper_pnl(account_id);

-- ═══════════════════════════════════════════════════════════
-- Data sync jobs
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS sync_jobs (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    source_id       TEXT,
    target_table    TEXT,
    frequency       TEXT DEFAULT 'daily',
    status          TEXT DEFAULT 'idle',
    progress        DOUBLE PRECISION DEFAULT 0,
    params          TEXT DEFAULT '{}',
    last_run        TIMESTAMPTZ,
    next_run        TIMESTAMPTZ,
    error           TEXT DEFAULT '',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sync_run_history (
    id              BIGSERIAL PRIMARY KEY,
    task_id         TEXT,
    task_name       TEXT,
    target          TEXT,
    status          TEXT,
    progress        DOUBLE PRECISION DEFAULT 0,
    started_at      TIMESTAMPTZ,
    finished_at     TIMESTAMPTZ,
    symbols_stored  INT DEFAULT 0,
    symbols_skipped INT DEFAULT 0,
    symbols_failed  INT DEFAULT 0,
    duration_sec    INT DEFAULT 0,
    log             TEXT DEFAULT '',
    error           TEXT DEFAULT ''
);
ALTER TABLE sync_run_history ADD COLUMN IF NOT EXISTS symbols_total INT DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_sync_history_target ON sync_run_history(target);
CREATE INDEX IF NOT EXISTS idx_sync_history_status ON sync_run_history(status);

-- ═══════════════════════════════════════════════════════════
-- Data settings (single row, key = 'global')
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS data_settings (
    key             TEXT PRIMARY KEY,
    frequencies     TEXT DEFAULT '{"daily":{"retention_days":730},"minute":{"retention_days":90},"tick":{"retention_days":30}}',
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════
-- QMT health
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS qmt_health (
    id              SERIAL PRIMARY KEY,
    component       TEXT NOT NULL,
    status          TEXT NOT NULL,
    details         TEXT DEFAULT '{}',
    last_check      TIMESTAMPTZ DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════
-- Model registry
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS models (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    model_type      TEXT NOT NULL,
    version         TEXT NOT NULL,
    qlib_config     TEXT DEFAULT '{}',
    rl_config       TEXT DEFAULT '{}',
    metrics         TEXT DEFAULT '{}',
    status          TEXT NOT NULL DEFAULT 'registered',
    path            TEXT DEFAULT '',
    training_history TEXT DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    notes           TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_models_type ON models(model_type);
CREATE INDEX IF NOT EXISTS idx_models_status ON models(status);

CREATE TABLE IF NOT EXISTS active_models (
    model_type      TEXT PRIMARY KEY,
    model_id        TEXT NOT NULL REFERENCES models(id),
    activated_at    TIMESTAMPTZ DEFAULT NOW(),
    activated_by    TEXT DEFAULT ''
);

-- ═══════════════════════════════════════════════════════════
-- Data sources configuration
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS data_sources (
    name            TEXT PRIMARY KEY,
    source_type     TEXT NOT NULL,
    url             TEXT DEFAULT '',
    credentials     TEXT DEFAULT '{}',
    enabled         BOOLEAN DEFAULT TRUE,
    params          TEXT DEFAULT '{}',
    last_sync       TIMESTAMPTZ,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════
-- Metadata (generic key-value store)
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS metadata (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════
-- Stock pools
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS stock_pools (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    description     TEXT DEFAULT '',
    pool_type       TEXT DEFAULT 'manual',
    symbols         TEXT DEFAULT '[]',
    symbol_count    INT DEFAULT 0,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_stock_pools_type ON stock_pools(pool_type);

-- ═══════════════════════════════════════════════════════════
-- Training nodes (remote GPU workers)
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS training_nodes (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    hostname        TEXT,
    gpu_info        TEXT DEFAULT '{}',
    envs            TEXT DEFAULT '[]',
    status          TEXT DEFAULT 'offline',
    system_info     TEXT DEFAULT '{}',
    last_heartbeat  TIMESTAMPTZ,
    current_task_id TEXT,
    total_completed INT DEFAULT 0,
    total_failed    INT DEFAULT 0,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_training_nodes_status ON training_nodes(status);

-- Active tasks per node (for multi-task concurrency)
CREATE TABLE IF NOT EXISTS node_active_tasks (
    node_id         TEXT NOT NULL REFERENCES training_nodes(id) ON DELETE CASCADE,
    task_id         TEXT NOT NULL PRIMARY KEY,
    task_type       TEXT NOT NULL,
    assigned_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(node_id, task_id)
);
CREATE INDEX IF NOT EXISTS idx_node_active_tasks_node ON node_active_tasks(node_id);
CREATE INDEX IF NOT EXISTS idx_node_active_tasks_type ON node_active_tasks(task_type);

ALTER TABLE training_nodes ADD COLUMN IF NOT EXISTS system_info TEXT DEFAULT '{}';

-- ═══════════════════════════════════════════════════════════
-- Endpoints (unified component registry)
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS endpoints (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    endpoint_type   TEXT NOT NULL,
    url             TEXT DEFAULT '',
    status          TEXT DEFAULT 'offline',
    system_info     TEXT DEFAULT '{}',
    capabilities    TEXT DEFAULT '[]',
    metadata        TEXT DEFAULT '{}',
    last_heartbeat  TIMESTAMPTZ,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_endpoints_type ON endpoints(endpoint_type);
CREATE INDEX IF NOT EXISTS idx_endpoints_status ON endpoints(status);

-- ═══════════════════════════════════════════════════════════
-- Trading nodes (QMT terminals with JWT auth)
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS trading_nodes (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    hostname        TEXT,
    system_info     TEXT DEFAULT '{}',
    status          TEXT DEFAULT 'offline',
    last_heartbeat  TIMESTAMPTZ,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_trading_nodes_status ON trading_nodes(status);

-- ═══════════════════════════════════════════════════════════
-- Fundamental data
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS fundamental_stock_info (
    code            TEXT PRIMARY KEY,
    name            TEXT,
    market          TEXT,
    industry        TEXT,
    list_date       DATE,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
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
    is_trading      BOOLEAN DEFAULT TRUE,
    is_st           BOOLEAN DEFAULT FALSE,
    is_suspended    BOOLEAN DEFAULT FALSE,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_stock_status_trading ON stock_status(is_trading);
CREATE INDEX IF NOT EXISTS idx_stock_status_st ON stock_status(is_st);

CREATE TABLE IF NOT EXISTS fundamental_financial_reports (
    code            TEXT NOT NULL,
    report_date     DATE NOT NULL,
    report_type     TEXT DEFAULT 'annual',
    data            TEXT NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (code, report_date, report_type)
);
CREATE INDEX IF NOT EXISTS idx_fundamental_financial_code ON fundamental_financial_reports(code);

CREATE TABLE IF NOT EXISTS fundamental_valuation (
    code            TEXT NOT NULL,
    date            DATE NOT NULL,
    pe_ratio        DOUBLE PRECISION,
    pb_ratio        DOUBLE PRECISION,
    ps_ratio        DOUBLE PRECISION,
    dividend_yield  DOUBLE PRECISION,
    market_cap      DOUBLE PRECISION,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (code, date)
);
CREATE INDEX IF NOT EXISTS idx_fundamental_valuation_code ON fundamental_valuation(code);

CREATE TABLE IF NOT EXISTS fundamental_data_updates (
    data_type       TEXT NOT NULL,
    symbol          TEXT NOT NULL,
    last_update     TIMESTAMPTZ DEFAULT NOW(),
    row_count       INT DEFAULT 0,
    status          TEXT DEFAULT 'completed',
    PRIMARY KEY (data_type, symbol)
);

-- ═══════════════════════════════════════════════════════════
-- Structured financial data tables (for ML factor computation)
-- ═══════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS fundamental_balance_sheet (
    code            TEXT NOT NULL,
    report_date     DATE NOT NULL,
    report_type     TEXT DEFAULT 'annual',
    total_assets            DOUBLE PRECISION,
    current_assets          DOUBLE PRECISION,
    cash_and_equivalents    DOUBLE PRECISION,
    accounts_receivable     DOUBLE PRECISION,
    inventory               DOUBLE PRECISION,
    fixed_assets            DOUBLE PRECISION,
    intangible_assets       DOUBLE PRECISION,
    total_liabilities       DOUBLE PRECISION,
    current_liabilities     DOUBLE PRECISION,
    non_current_liabilities DOUBLE PRECISION,
    accounts_payable        DOUBLE PRECISION,
    short_term_debt         DOUBLE PRECISION,
    long_term_debt          DOUBLE PRECISION,
    shareholders_equity     DOUBLE PRECISION,
    retained_earnings       DOUBLE PRECISION,
    capital_reserve         DOUBLE PRECISION,
    minority_interest       DOUBLE PRECISION,
    data                    JSONB,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (code, report_date, report_type)
);
CREATE INDEX IF NOT EXISTS idx_balance_sheet_code ON fundamental_balance_sheet(code);
ALTER TABLE fundamental_balance_sheet ADD COLUMN IF NOT EXISTS data JSONB;

CREATE TABLE IF NOT EXISTS fundamental_income_statement (
    code            TEXT NOT NULL,
    report_date     DATE NOT NULL,
    report_type     TEXT DEFAULT 'annual',
    revenue                 DOUBLE PRECISION,
    cost_of_sales           DOUBLE PRECISION,
    selling_expense         DOUBLE PRECISION,
    admin_expense           DOUBLE PRECISION,
    finance_expense         DOUBLE PRECISION,
    operating_profit        DOUBLE PRECISION,
    total_profit            DOUBLE PRECISION,
    net_profit              DOUBLE PRECISION,
    net_profit_parent       DOUBLE PRECISION,
    ebit                    DOUBLE PRECISION,
    ebitda                  DOUBLE PRECISION,
    eps_basic               DOUBLE PRECISION,
    eps_diluted             DOUBLE PRECISION,
    data                    JSONB,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (code, report_date, report_type)
);
CREATE INDEX IF NOT EXISTS idx_income_statement_code ON fundamental_income_statement(code);
ALTER TABLE fundamental_income_statement ADD COLUMN IF NOT EXISTS data JSONB;

CREATE TABLE IF NOT EXISTS fundamental_cash_flow (
    code            TEXT NOT NULL,
    report_date     DATE NOT NULL,
    report_type     TEXT DEFAULT 'annual',
    operating_cash_flow         DOUBLE PRECISION,
    investing_cash_flow         DOUBLE PRECISION,
    financing_cash_flow         DOUBLE PRECISION,
    free_cash_flow              DOUBLE PRECISION,
    operating_cash_flow_per_share DOUBLE PRECISION,
    data                        JSONB,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (code, report_date, report_type)
);
CREATE INDEX IF NOT EXISTS idx_cash_flow_code ON fundamental_cash_flow(code);
ALTER TABLE fundamental_cash_flow ADD COLUMN IF NOT EXISTS data JSONB;

CREATE TABLE IF NOT EXISTS fundamental_financial_indicators (
    code                TEXT NOT NULL,
    report_date         DATE NOT NULL,
    report_type         TEXT DEFAULT 'annual',
    roe                 DOUBLE PRECISION,
    roa                 DOUBLE PRECISION,
    gross_margin        DOUBLE PRECISION,
    net_margin          DOUBLE PRECISION,
    debt_to_asset_ratio DOUBLE PRECISION,
    current_ratio       DOUBLE PRECISION,
    quick_ratio         DOUBLE PRECISION,
    revenue_growth      DOUBLE PRECISION,
    net_profit_growth   DOUBLE PRECISION,
    asset_turnover      DOUBLE PRECISION,
    inventory_turnover  DOUBLE PRECISION,
    book_value_per_share DOUBLE PRECISION,
    data                JSONB,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (code, report_date, report_type)
);
CREATE INDEX IF NOT EXISTS idx_financial_indicators_code ON fundamental_financial_indicators(code);
ALTER TABLE fundamental_financial_indicators ADD COLUMN IF NOT EXISTS data JSONB;

-- ═══════════════════════════════════════════════════════════
-- Factor schema migrations (idempotent, safe to re-run)
-- ═══════════════════════════════════════════════════════════
ALTER TABLE factor_analysis_cache DROP COLUMN IF EXISTS group_summary;
ALTER TABLE factor_analysis_cache DROP COLUMN IF EXISTS ls_cumulative;
ALTER TABLE factor_analysis_cache DROP COLUMN IF EXISTS nav;
ALTER TABLE factor_analysis_cache DROP COLUMN IF EXISTS signal_stability;
ALTER TABLE factor_analysis_cache DROP COLUMN IF EXISTS n_groups;

ALTER TABLE factor_metrics DROP COLUMN IF EXISTS status;
ALTER TABLE factor_metrics DROP COLUMN IF EXISTS source;
ALTER TABLE factor_metrics DROP COLUMN IF EXISTS category;
ALTER TABLE factor_metrics DROP COLUMN IF EXISTS description;
ALTER TABLE factor_metrics DROP COLUMN IF EXISTS factor_id;

DO $$BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'factor_values_pkey') THEN
    ALTER TABLE factor_values ADD PRIMARY KEY (instrument, date, factor_name);
  END IF;
END$$;

-- ═══════════════════════════════════════════════════════════
-- Performance indexes for factor module queries
-- ═══════════════════════════════════════════════════════════
CREATE INDEX IF NOT EXISTS idx_factor_values_name_date ON factor_values (factor_name, date);
CREATE INDEX IF NOT EXISTS idx_factor_values_name_inst ON factor_values (factor_name, instrument);
CREATE INDEX IF NOT EXISTS idx_factor_registry_status ON factor_registry (status);
CREATE INDEX IF NOT EXISTS idx_factor_registry_name ON factor_registry (factor_name);
CREATE INDEX IF NOT EXISTS idx_ic_metrics_abs_ic ON factor_ic_metrics ((ABS(ic_mean)));
CREATE INDEX IF NOT EXISTS idx_analysis_cache_pool ON factor_analysis_cache (stock_pool);
CREATE INDEX IF NOT EXISTS idx_economic_cache_pool ON factor_economic_cache (stock_pool);
CREATE INDEX IF NOT EXISTS idx_backtest_cache_pool_score ON factor_backtest_cache (stock_pool, score DESC);

-- ═══════════════════════════════════════════════════════════
-- Factor type classification (time_series / cross_sectional / hybrid)
-- ═══════════════════════════════════════════════════════════
ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS factor_type TEXT DEFAULT 'time_series';
ALTER TABLE factor_metrics ADD COLUMN IF NOT EXISTS factor_type TEXT DEFAULT 'time_series';
CREATE INDEX IF NOT EXISTS idx_factor_registry_type ON factor_registry (factor_type);

-- ═══════════════════════════════════════════════════════════
-- Persistent research log (was in-memory _research_log)
-- ═══════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS research_log (
    id              TEXT PRIMARY KEY,
    factors         JSONB NOT NULL DEFAULT '[]',
    method          TEXT DEFAULT 'equal_weight',
    top_n           INTEGER DEFAULT 30,
    stock_pool      TEXT DEFAULT '',
    annual_return   DOUBLE PRECISION DEFAULT 0,
    sharpe          DOUBLE PRECISION DEFAULT 0,
    max_drawdown    DOUBLE PRECISION DEFAULT 0,
    win_rate        DOUBLE PRECISION DEFAULT 0,
    total_trades    INTEGER DEFAULT 0,
    notes           TEXT DEFAULT '',
    timestamp       TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_research_log_time ON research_log (timestamp DESC);

-- ═══════════════════════════════════════════════════════════
-- Persistent factor test results (was in-memory _test_results)
-- ═══════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS factor_test_results (
    id              TEXT PRIMARY KEY,
    factors         JSONB NOT NULL DEFAULT '[]',
    stock_pool      TEXT DEFAULT '',
    benchmark       TEXT DEFAULT '000300',
    status          TEXT NOT NULL DEFAULT 'running',
    progress        DOUBLE PRECISION DEFAULT 0,
    metrics_json    JSONB DEFAULT '[]',
    correlation_matrix JSONB,
    screening       JSONB,
    error           TEXT DEFAULT '',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    completed_at    TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_test_results_time ON factor_test_results (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_test_results_status ON factor_test_results (status);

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
    logs_json       JSONB DEFAULT '[]',
    task_id         TEXT DEFAULT '',
    last_computed_at TIMESTAMPTZ,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);
-- Seed initial row if not exists
INSERT INTO compute_state (id) SELECT 'global' WHERE NOT EXISTS (SELECT 1 FROM compute_state WHERE id = 'global');
"""

_HYPERTABLE_SQL = """
SELECT create_hypertable('daily_bars', 'date', if_not_exists => TRUE);
SELECT create_hypertable('minute_bars', 'datetime', if_not_exists => TRUE);
SELECT create_hypertable('tick_bars', 'time', if_not_exists => TRUE);
SELECT create_hypertable('factor_values', 'date', if_not_exists => TRUE);
"""


def init_schema():
    """Create all tables and TimescaleDB hypertables. Idempotent."""
    with _connection() as conn:
        if conn is None:
            return False
        try:
            cur = conn.cursor()
            cur.execute(_SCHEMA_SQL)
            # Migrate old columns -> single frequencies JSON column
            try:
                cur.execute("""
                    SELECT column_name FROM information_schema.columns
                    WHERE table_name = 'data_settings' AND column_name != 'key' AND column_name != 'updated_at' AND column_name != 'frequencies'
                """)
                old_cols = [r[0] for r in cur.fetchall() or []]
                if old_cols:
                    # Read old values
                    cur.execute("SELECT * FROM data_settings WHERE key = 'global'")
                    old = cur.fetchone()
                    auto_sync = old_dict = {}
                    retention_days = {}
                    start_date = "2020-01-01"
                    if old:
                        if "auto_sync" in dict(zip(cur.description, [None]*len(cur.description))):
                            pass  # handled below
                        row = dict(zip([d.name for d in cur.description], old))
                        as_raw = row.get("auto_sync", "")
                        if isinstance(as_raw, str):
                            try:
                                as_raw = json.loads(as_raw)
                            except Exception:
                                as_raw = {"daily": True, "minute": True, "tick": False}
                        elif isinstance(as_raw, bool):
                            as_raw = {"daily": as_raw, "minute": as_raw, "tick": as_raw}
                        auto_sync = as_raw
                        retention_days = row.get("retention_days", {})
                        if isinstance(retention_days, str):
                            retention_days = json.loads(retention_days)
                        start_date = row.get("start_date", "2020-01-01")

                    freq = {
                        "daily": {"auto_sync": auto_sync.get("daily", True), "retention_days": retention_days.get("daily", 730), "start_date": start_date},
                        "minute": {"auto_sync": auto_sync.get("minute", True), "retention_days": retention_days.get("minute", 90), "start_date": start_date},
                        "tick": {"auto_sync": auto_sync.get("tick", False), "retention_days": retention_days.get("tick", 30), "start_date": start_date},
                    }
                    # Drop old columns
                    for col in old_cols:
                        cur.execute(f"ALTER TABLE data_settings DROP COLUMN IF EXISTS {col}")
                    # Add frequencies column
                    cur.execute("""
                        ALTER TABLE data_settings ADD COLUMN IF NOT EXISTS frequencies TEXT
                        DEFAULT '{"daily":{"retention_days":730},"minute":{"retention_days":90},"tick":{"retention_days":30}}'
                    """)
                    cur.execute("UPDATE data_settings SET frequencies = %s WHERE key = 'global'", (json.dumps(freq),))
                    logger.info("Migrated data_settings to frequencies JSON column")
            except Exception as e:
                logger.debug(f"data_settings migration skipped: {e}")
            try:
                cur.execute("SELECT extname FROM pg_extension WHERE extname = 'timescaledb'")
                if cur.fetchone():
                    cur.execute(_HYPERTABLE_SQL)
                    logger.info("TimescaleDB hypertables created")
                else:
                    logger.info("TimescaleDB extension not found, skipping hypertables")
            except Exception as e:
                logger.warning(f"TimescaleDB setup skipped: {e}")
            conn.commit()
            cur.close()
            logger.info("PostgreSQL schema initialized")
            return True
        except Exception as e:
            logger.error(f"Schema initialization failed: {e}")
            conn.rollback()
            return False


# ── Query helpers (thread-safe, each call borrows a separate connection) ────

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
            rows = []
            for row in cur.fetchall():
                d = dict(zip(columns, row, strict=True))
                rows.append(row_factory(d) if row_factory else d)
            cur.close()
            return rows
        except Exception as e:
            logger.error(f"query() error: {e} | SQL: {sql}")
            raise DBError(f"Query failed: {e}") from e


def execute(sql: str, params: tuple = ()):
    """Execute an INSERT/UPDATE/DELETE. Thread-safe. Auto-commits."""
    with _connection() as conn:
        if conn is None:
            return
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        except Exception as e:
            logger.error(f"execute() error: {e} | SQL: {sql}")
            try:
                conn.rollback()
            except Exception:
                pass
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
            return dict(zip(columns, row, strict=True))
        except Exception as e:
            logger.error(f"execute_one() error: {e} | SQL: {sql}")
            raise DBError(f"execute_one failed: {e}") from e


def execute_returning(sql: str, params: tuple = ()):
    """Execute INSERT/UPDATE/DELETE with RETURNING, return list of dicts. Thread-safe."""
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
            rows = []
            for row in cur.fetchall():
                rows.append(dict(zip(columns, row, strict=True)))
            conn.commit()
            cur.close()
            return rows
        except Exception:
            conn.rollback()
            return []


# Backward-compat alias (deprecated, will be removed)
executeReturning = execute_returning


def execute_values(sql: str, rows: list[tuple], page_size: int = 10000):
    """Fast bulk INSERT using psycopg2.extras.execute_values.

    Uses COPY-like protocol under the hood — 10-50x faster than
    building giant VALUE clauses in Python.

    Args:
        sql: Full INSERT statement, e.g.
            "INSERT INTO t (a,b,c) VALUES (%s,%s,%s) ON CONFLICT ..."
        rows: List of tuples to insert.
        page_size: Batch size per round-trip.
    """
    with _connection() as conn:
        if conn is None:
            return
        try:
            cur = conn.cursor()
            extras.execute_values(cur, sql, rows, page_size=page_size)
            conn.commit()
            cur.close()
        except Exception as e:
            logger.error(f"execute_values() error: {e}")
            try:
                conn.rollback()
            except Exception:
                pass
            raise
