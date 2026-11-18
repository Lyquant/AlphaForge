-- AlphaForge PostgreSQL schema.
-- Idempotent: executed on startup (and by `make db-init`) via init_schema().

CREATE TABLE IF NOT EXISTS factor_registry (
    factor_id             TEXT PRIMARY KEY,
    factor_name           TEXT NOT NULL UNIQUE,
    category              TEXT NOT NULL DEFAULT 'other',
    description           TEXT NOT NULL DEFAULT '',
    status                TEXT NOT NULL DEFAULT 'active',
    tier                  TEXT NOT NULL DEFAULT 'inventory',
    source                TEXT NOT NULL DEFAULT 'manual',
    factor_type           TEXT NOT NULL DEFAULT 'time_series',
    expression            TEXT NOT NULL DEFAULT '',
    processors            JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_detail         JSONB NOT NULL DEFAULT '{}'::jsonb,
    tags                  JSONB NOT NULL DEFAULT '[]'::jsonb,
    author                TEXT NOT NULL DEFAULT '',
    expected_direction    TEXT NOT NULL DEFAULT 'higher_is_long',
    forward_period        INTEGER NOT NULL DEFAULT 1,
    submission_status     TEXT NOT NULL DEFAULT 'pending',
    reviewer              TEXT NOT NULL DEFAULT '',
    review_notes          TEXT NOT NULL DEFAULT '',
    theoretical_basis     TEXT NOT NULL DEFAULT '',
    reference             TEXT NOT NULL DEFAULT '',
    rebalance_frequency   TEXT NOT NULL DEFAULT 'daily',
    computation_cost_hint TEXT NOT NULL DEFAULT 'low',
    license               TEXT NOT NULL DEFAULT 'internal',
    batch_id              TEXT NOT NULL DEFAULT '',
    mined_by              TEXT NOT NULL DEFAULT '',
    mined_at              TIMESTAMPTZ,
    miner_config_hash     TEXT NOT NULL DEFAULT '',
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at            TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS factor_ic_metrics (
    factor_name        TEXT NOT NULL,
    stock_pool         TEXT NOT NULL DEFAULT '',
    ic_mean            DOUBLE PRECISION NOT NULL DEFAULT 0,
    ic_std             DOUBLE PRECISION NOT NULL DEFAULT 0,
    ic_ir              DOUBLE PRECISION NOT NULL DEFAULT 0,
    ic_positive_ratio  DOUBLE PRECISION NOT NULL DEFAULT 0,
    symbol_count       INTEGER NOT NULL DEFAULT 0,
    date_count         INTEGER NOT NULL DEFAULT 0,
    total_values       BIGINT NOT NULL DEFAULT 0,
    ingest_batch_id    TEXT NOT NULL DEFAULT '',
    computed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (factor_name, stock_pool)
);

CREATE TABLE IF NOT EXISTS factor_ic_timeseries (
    factor_name TEXT NOT NULL,
    stock_pool  TEXT NOT NULL DEFAULT '',
    date        DATE NOT NULL,
    ic_value    DOUBLE PRECISION,
    PRIMARY KEY (factor_name, stock_pool, date)
);

CREATE TABLE IF NOT EXISTS factor_analysis_cache (
    factor_name       TEXT NOT NULL,
    stock_pool        TEXT NOT NULL,
    forward_period    INTEGER NOT NULL DEFAULT 1,
    window_start      DATE NOT NULL,
    window_end        DATE NOT NULL,
    expression_hash   TEXT NOT NULL,
    processors_hash   TEXT NOT NULL DEFAULT '',
    payload           JSONB NOT NULL,
    computed_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (factor_name, stock_pool, forward_period, window_start, window_end)
);

CREATE TABLE IF NOT EXISTS data_sync_state (
    dataset      TEXT PRIMARY KEY,
    source       TEXT NOT NULL DEFAULT '',
    watermark    TEXT,
    last_run_at  TIMESTAMPTZ,
    last_status  TEXT NOT NULL DEFAULT 'never',
    last_error   TEXT,
    rows_loaded  BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS data_sync_runs (
    id          BIGSERIAL PRIMARY KEY,
    dataset     TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT '',
    mode        TEXT NOT NULL DEFAULT 'incremental',
    status      TEXT NOT NULL DEFAULT 'running',
    started_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    rows_loaded BIGINT NOT NULL DEFAULT 0,
    error       TEXT,
    note        TEXT
);

CREATE TABLE IF NOT EXISTS factor_change_log (
    id          BIGSERIAL PRIMARY KEY,
    factor_name TEXT NOT NULL,
    change_type TEXT NOT NULL DEFAULT 'update',
    old_value   JSONB,
    new_value   JSONB,
    changed_by  TEXT NOT NULL DEFAULT 'system',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS factor_filter_presets (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL DEFAULT '',
    filters    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS factor_favorites (
    factor_name TEXT NOT NULL,
    user_id     TEXT NOT NULL DEFAULT 'default',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (factor_name, user_id)
);

CREATE TABLE IF NOT EXISTS factor_alerts (
    id              BIGSERIAL PRIMARY KEY,
    factor_name     TEXT NOT NULL,
    stock_pool      TEXT NOT NULL DEFAULT '',
    alert_type      TEXT NOT NULL DEFAULT 'ic_drift',
    severity        TEXT NOT NULL DEFAULT 'warning',
    message         TEXT NOT NULL DEFAULT '',
    details         JSONB NOT NULL DEFAULT '{}'::jsonb,
    acknowledged    BOOLEAN NOT NULL DEFAULT FALSE,
    acknowledged_at TIMESTAMPTZ,
    acknowledged_by TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS factor_monitoring_log (
    id                   BIGSERIAL PRIMARY KEY,
    factor_name          TEXT NOT NULL,
    stock_pool           TEXT NOT NULL DEFAULT '',
    check_date           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    recent_ic_mean       DOUBLE PRECISION,
    historical_ic_mean   DOUBLE PRECISION,
    ic_drift             DOUBLE PRECISION,
    status               TEXT NOT NULL DEFAULT 'unknown',
    alerts               JSONB NOT NULL DEFAULT '[]'::jsonb
);

CREATE TABLE IF NOT EXISTS monitoring_schedules (
    id              TEXT PRIMARY KEY,
    frequency       TEXT NOT NULL DEFAULT 'daily',
    time_utc        TEXT NOT NULL DEFAULT '02:00',
    stock_pool      TEXT NOT NULL DEFAULT '',
    lookback        INTEGER NOT NULL DEFAULT 60,
    alert_threshold TEXT NOT NULL DEFAULT 'warning',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    active          BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS system_settings (
    key        TEXT PRIMARY KEY,
    value      JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS api_tokens (
    token_hash   TEXT PRIMARY KEY,
    project_name TEXT NOT NULL,
    scopes       JSONB NOT NULL DEFAULT '["read","register","ingest","data"]'::jsonb,
    enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS market_membership (
    market   TEXT NOT NULL,
    ts_code  TEXT NOT NULL,
    in_date  DATE NOT NULL,
    out_date DATE,
    source   TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (market, ts_code, in_date)
);

CREATE TABLE IF NOT EXISTS compute_jobs (
    id                TEXT PRIMARY KEY,
    job_type          TEXT NOT NULL DEFAULT 'all',
    factor_name       TEXT NOT NULL DEFAULT '',
    market            TEXT NOT NULL DEFAULT 'all',
    status            TEXT NOT NULL DEFAULT 'queued',
    progress          INTEGER NOT NULL DEFAULT 0,
    total             INTEGER NOT NULL DEFAULT 0,
    computed          INTEGER NOT NULL DEFAULT 0,
    skipped           INTEGER NOT NULL DEFAULT 0,
    error             TEXT,
    cancel_requested  BOOLEAN NOT NULL DEFAULT FALSE,
    current_factor    TEXT NOT NULL DEFAULT '',
    worker_id         TEXT NOT NULL DEFAULT '',
    heartbeat_at      TIMESTAMPTZ,
    started_at        TIMESTAMPTZ,
    completed_at      TIMESTAMPTZ,
    duration_seconds  DOUBLE PRECISION,
    slot              SMALLINT NOT NULL DEFAULT 1,
    with_analysis     BOOLEAN NOT NULL DEFAULT FALSE,
    params            JSONB NOT NULL DEFAULT '{}'::jsonb,
    start_date        DATE,
    end_date          DATE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS with_analysis BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS params JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS start_date DATE;
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS end_date DATE;

CREATE TABLE IF NOT EXISTS compute_job_logs (
    id      BIGSERIAL PRIMARY KEY,
    job_id  TEXT NOT NULL REFERENCES compute_jobs(id) ON DELETE CASCADE,
    ts      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    level   TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_factor_registry_status     ON factor_registry (status);
CREATE INDEX IF NOT EXISTS idx_factor_registry_type       ON factor_registry (factor_type);
CREATE INDEX IF NOT EXISTS idx_factor_registry_deleted    ON factor_registry (deleted_at) WHERE deleted_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_factor_registry_batch      ON factor_registry (batch_id) WHERE batch_id <> '';
CREATE INDEX IF NOT EXISTS idx_factor_registry_mined_by   ON factor_registry (mined_by) WHERE mined_by <> '';
CREATE INDEX IF NOT EXISTS idx_ic_metrics_lookup          ON factor_ic_metrics (factor_name, stock_pool);
CREATE INDEX IF NOT EXISTS idx_ic_metrics_abs_ic          ON factor_ic_metrics ((ABS(ic_mean)));
CREATE INDEX IF NOT EXISTS idx_ic_metrics_batch           ON factor_ic_metrics (ingest_batch_id) WHERE ingest_batch_id <> '';
CREATE INDEX IF NOT EXISTS idx_ic_timeseries_lookup       ON factor_ic_timeseries (factor_name, stock_pool, date);
CREATE INDEX IF NOT EXISTS idx_change_log_factor          ON factor_change_log (factor_name, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_analysis_cache_lookup      ON factor_analysis_cache (factor_name, stock_pool, computed_at DESC);
DELETE FROM factor_analysis_cache WHERE computed_at < NOW() - INTERVAL '30 days';
CREATE INDEX IF NOT EXISTS idx_monitoring_log_factor      ON factor_monitoring_log (factor_name, stock_pool, check_date DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_active              ON factor_alerts (factor_name, created_at DESC) WHERE acknowledged = FALSE;
CREATE INDEX IF NOT EXISTS idx_api_tokens_project         ON api_tokens (project_name);
CREATE INDEX IF NOT EXISTS idx_data_sync_runs_dataset     ON data_sync_runs (dataset, id DESC);
CREATE INDEX IF NOT EXISTS idx_market_membership_lookup   ON market_membership (market, ts_code, in_date);
CREATE UNIQUE INDEX IF NOT EXISTS uq_compute_active_job    ON compute_jobs (slot) WHERE status IN ('queued', 'running');
CREATE INDEX IF NOT EXISTS idx_compute_jobs_status        ON compute_jobs (status, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_compute_logs_job           ON compute_job_logs (job_id, id);

-- ── Strategies module ────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS strategies (
    strategy_id   TEXT PRIMARY KEY,
    strategy_name TEXT NOT NULL UNIQUE,
    description   TEXT NOT NULL DEFAULT '',
    market        TEXT NOT NULL DEFAULT 'stocks',
    expression    TEXT NOT NULL DEFAULT '',
    factor_name   TEXT NOT NULL DEFAULT '',
    direction     TEXT NOT NULL DEFAULT 'higher_is_long',
    rebalance     TEXT NOT NULL DEFAULT 'weekly',
    selection     JSONB NOT NULL DEFAULT '{}'::jsonb,
    weighting     TEXT NOT NULL DEFAULT 'equal',
    constraints   JSONB NOT NULL DEFAULT '{}'::jsonb,
    cost_model    JSONB NOT NULL DEFAULT '{}'::jsonb,
    status        TEXT NOT NULL DEFAULT 'active',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Backtest module ─────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS backtest_runs (
    run_id     TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL DEFAULT '',
    name       TEXT NOT NULL DEFAULT '',
    market     TEXT NOT NULL DEFAULT 'stocks',
    start_date DATE,
    end_date   DATE,
    status     TEXT NOT NULL DEFAULT 'queued',
    metrics    JSONB NOT NULL DEFAULT '{}'::jsonb,
    spec       JSONB NOT NULL DEFAULT '{}'::jsonb,
    error      TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS backtest_equity (
    run_id         TEXT NOT NULL REFERENCES backtest_runs (run_id) ON DELETE CASCADE,
    trade_date     DATE NOT NULL,
    equity         DOUBLE PRECISION NOT NULL DEFAULT 0,
    cash           DOUBLE PRECISION NOT NULL DEFAULT 0,
    position_value DOUBLE PRECISION NOT NULL DEFAULT 0,
    drawdown       DOUBLE PRECISION NOT NULL DEFAULT 0,
    benchmark      DOUBLE PRECISION NOT NULL DEFAULT 0,
    turnover       DOUBLE PRECISION NOT NULL DEFAULT 0,
    holdings       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id, trade_date)
);

CREATE TABLE IF NOT EXISTS backtest_trades (
    id         BIGSERIAL PRIMARY KEY,
    run_id     TEXT NOT NULL REFERENCES backtest_runs (run_id) ON DELETE CASCADE,
    trade_date DATE NOT NULL,
    ts_code    TEXT NOT NULL,
    side       TEXT NOT NULL,
    shares     INTEGER NOT NULL DEFAULT 0,
    price      DOUBLE PRECISION NOT NULL DEFAULT 0,
    amount     DOUBLE PRECISION NOT NULL DEFAULT 0,
    cost       DOUBLE PRECISION NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'filled',
    reason     TEXT NOT NULL DEFAULT ''
);

-- ── Trading module ──────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS trade_accounts (
    account_id     TEXT PRIMARY KEY,
    name           TEXT NOT NULL UNIQUE,
    mode           TEXT NOT NULL DEFAULT 'paper',
    broker         TEXT NOT NULL DEFAULT 'paper',
    initial_cash   DOUBLE PRECISION NOT NULL DEFAULT 1000000,
    cash           DOUBLE PRECISION NOT NULL DEFAULT 1000000,
    status         TEXT NOT NULL DEFAULT 'active',
    strategy_id    TEXT NOT NULL DEFAULT '',
    max_order_value DOUBLE PRECISION NOT NULL DEFAULT 100000,
    max_positions  INTEGER NOT NULL DEFAULT 20,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS trade_positions (
    account_id TEXT NOT NULL REFERENCES trade_accounts (account_id) ON DELETE CASCADE,
    ts_code    TEXT NOT NULL,
    shares     INTEGER NOT NULL DEFAULT 0,
    avg_cost   DOUBLE PRECISION NOT NULL DEFAULT 0,
    last_price DOUBLE PRECISION,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (account_id, ts_code)
);

CREATE TABLE IF NOT EXISTS trade_orders (
    order_id     TEXT PRIMARY KEY,
    account_id   TEXT NOT NULL REFERENCES trade_accounts (account_id) ON DELETE CASCADE,
    strategy_id  TEXT NOT NULL DEFAULT '',
    trade_date   DATE NOT NULL,
    ts_code      TEXT NOT NULL,
    side         TEXT NOT NULL,
    order_type   TEXT NOT NULL DEFAULT 'market',
    shares       INTEGER NOT NULL DEFAULT 0,
    price        DOUBLE PRECISION,
    filled_price DOUBLE PRECISION,
    status       TEXT NOT NULL DEFAULT 'filled',
    cost         DOUBLE PRECISION NOT NULL DEFAULT 0,
    reason       TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS trade_audit (
    id         BIGSERIAL PRIMARY KEY,
    account_id TEXT NOT NULL DEFAULT '',
    ts_code    TEXT NOT NULL DEFAULT '',
    action     TEXT NOT NULL,
    detail     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_strategies_status        ON strategies (status);
CREATE INDEX IF NOT EXISTS idx_backtest_runs_created    ON backtest_runs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backtest_trades_run      ON backtest_trades (run_id, trade_date);
CREATE INDEX IF NOT EXISTS idx_trade_orders_account     ON trade_orders (account_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_trade_audit_account      ON trade_audit (account_id, id DESC);

-- ── Broker connections (configured from Settings → Accounts) ────────────────
-- Secrets are never stored here: `credential_env` names the environment
-- variable that holds the key, so the database and git stay free of them.

CREATE TABLE IF NOT EXISTS broker_accounts (
    broker_id      TEXT PRIMARY KEY,
    name           TEXT NOT NULL UNIQUE,
    broker         TEXT NOT NULL DEFAULT 'paper',
    market         TEXT NOT NULL DEFAULT 'cn_a',
    mode           TEXT NOT NULL DEFAULT 'paper',
    credential_env TEXT NOT NULL DEFAULT '',
    endpoint       TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'active',
    note           TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_broker_accounts_status ON broker_accounts (status);

ALTER TABLE trade_accounts ADD COLUMN IF NOT EXISTS broker_id TEXT NOT NULL DEFAULT '';
