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
    scopes       JSONB NOT NULL DEFAULT '["read","register","ingest"]'::jsonb,
    enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at TIMESTAMPTZ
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
CREATE INDEX IF NOT EXISTS idx_monitoring_log_factor      ON factor_monitoring_log (factor_name, stock_pool, check_date DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_active              ON factor_alerts (factor_name, created_at DESC) WHERE acknowledged = FALSE;
CREATE INDEX IF NOT EXISTS idx_api_tokens_project         ON api_tokens (project_name);
