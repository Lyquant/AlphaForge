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

-- ── Factor pools ────────────────────────────────────────────────────────────
-- A named set of factors bound to one market/universe/interval. Strategies and
-- later optimisation/rebalancing consume the pool's combined signal.
CREATE TABLE IF NOT EXISTS factor_pools (
    pool_id         TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    description     TEXT NOT NULL DEFAULT '',
    market          TEXT NOT NULL,
    universe        TEXT NOT NULL,
    interval        TEXT NOT NULL DEFAULT '1d',
    weighting       TEXT NOT NULL DEFAULT 'equal',
    normalization   TEXT NOT NULL DEFAULT 'cs_zscore',
    current_version INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL DEFAULT 'active',
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS factor_pool_members (
    pool_id     TEXT NOT NULL REFERENCES factor_pools(pool_id) ON DELETE CASCADE,
    factor_name TEXT NOT NULL,
    weight      DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    direction   TEXT NOT NULL DEFAULT 'higher_is_long',
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order  INT NOT NULL DEFAULT 0,
    PRIMARY KEY (pool_id, factor_name)
);

CREATE TABLE IF NOT EXISTS factor_pool_versions (
    pool_id    TEXT NOT NULL REFERENCES factor_pools(pool_id) ON DELETE CASCADE,
    version    INTEGER NOT NULL,
    snapshot   JSONB NOT NULL DEFAULT '{}'::jsonb,
    note       TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (pool_id, version)
);

CREATE TABLE IF NOT EXISTS factor_ic_metrics (
    factor_name        TEXT NOT NULL,
    market             TEXT NOT NULL DEFAULT 'cn_a',
    universe           TEXT NOT NULL DEFAULT '',
    ic_mean            DOUBLE PRECISION NOT NULL DEFAULT 0,
    ic_std             DOUBLE PRECISION NOT NULL DEFAULT 0,
    ic_ir              DOUBLE PRECISION NOT NULL DEFAULT 0,
    ic_positive_ratio  DOUBLE PRECISION NOT NULL DEFAULT 0,
    symbol_count       INTEGER NOT NULL DEFAULT 0,
    date_count         INTEGER NOT NULL DEFAULT 0,
    total_values       BIGINT NOT NULL DEFAULT 0,
    ingest_batch_id    TEXT NOT NULL DEFAULT '',
    computed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (factor_name, market, universe)
);

CREATE TABLE IF NOT EXISTS factor_ic_timeseries (
    factor_name TEXT NOT NULL,
    market      TEXT NOT NULL DEFAULT 'cn_a',
    universe    TEXT NOT NULL DEFAULT '',
    date        DATE NOT NULL,
    ic_value    DOUBLE PRECISION,
    PRIMARY KEY (factor_name, market, universe, date)
);

CREATE TABLE IF NOT EXISTS factor_analysis_cache (
    factor_name       TEXT NOT NULL,
    market            TEXT NOT NULL DEFAULT 'cn_a',
    universe          TEXT NOT NULL,
    forward_period    INTEGER NOT NULL DEFAULT 1,
    window_start      DATE NOT NULL,
    window_end        DATE NOT NULL,
    expression_hash   TEXT NOT NULL,
    processors_hash   TEXT NOT NULL DEFAULT '',
    payload           JSONB NOT NULL,
    computed_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (factor_name, market, universe, forward_period, window_start, window_end)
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
    market          TEXT NOT NULL DEFAULT 'cn_a',
    universe        TEXT NOT NULL DEFAULT '',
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
    market               TEXT NOT NULL DEFAULT 'cn_a',
    universe             TEXT NOT NULL DEFAULT '',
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
    market          TEXT NOT NULL DEFAULT 'cn_a',
    universe        TEXT NOT NULL DEFAULT '',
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

CREATE TABLE IF NOT EXISTS universe_membership (
    market   TEXT NOT NULL,
    universe TEXT NOT NULL,
    symbol   TEXT NOT NULL,
    in_date  DATE NOT NULL,
    out_date DATE,
    source   TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (market, universe, symbol, in_date)
);

-- Drop the old source label left by the Qlib-era seeder.
UPDATE universe_membership SET source = 'csi300_static' WHERE source = 'qlib_csi300_static';

CREATE TABLE IF NOT EXISTS compute_jobs (
    id                TEXT PRIMARY KEY,
    job_type          TEXT NOT NULL DEFAULT 'all',
    factor_name       TEXT NOT NULL DEFAULT '',
    market            TEXT NOT NULL DEFAULT 'cn_a',
    universe          TEXT NOT NULL DEFAULT 'all',
    interval          TEXT NOT NULL DEFAULT '1d',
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

DELETE FROM factor_analysis_cache WHERE computed_at < NOW() - INTERVAL '30 days';

-- ── Strategies module ────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS strategies (
    strategy_id   TEXT PRIMARY KEY,
    strategy_name TEXT NOT NULL UNIQUE,
    description   TEXT NOT NULL DEFAULT '',
    market        TEXT NOT NULL DEFAULT 'cn_a',
    universe      TEXT NOT NULL DEFAULT 'stocks',
    interval      TEXT NOT NULL DEFAULT '1d',
    benchmark     TEXT NOT NULL DEFAULT '',
    expression    TEXT NOT NULL DEFAULT '',
    factor_name   TEXT NOT NULL DEFAULT '',
    direction     TEXT NOT NULL DEFAULT 'higher_is_long',
    rebalance     TEXT NOT NULL DEFAULT 'weekly',
    selection     JSONB NOT NULL DEFAULT '{}'::jsonb,
    weighting     TEXT NOT NULL DEFAULT 'equal',
    constraints   JSONB NOT NULL DEFAULT '{}'::jsonb,
    cost_model    JSONB NOT NULL DEFAULT '{}'::jsonb,
    engine        TEXT NOT NULL DEFAULT 'expression',
    code          TEXT NOT NULL DEFAULT '',
    code_hash     TEXT NOT NULL DEFAULT '',
    manifest      JSONB NOT NULL DEFAULT '{}'::jsonb,
    params        JSONB NOT NULL DEFAULT '{}'::jsonb,
    factor_pool_id      TEXT NOT NULL DEFAULT '',
    factor_pool_version INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'active',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE strategies ADD COLUMN IF NOT EXISTS factor_pool_id TEXT NOT NULL DEFAULT '';
ALTER TABLE strategies ADD COLUMN IF NOT EXISTS factor_pool_version INTEGER NOT NULL DEFAULT 0;

-- ── Backtest module ─────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS backtest_runs (
    run_id     TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL DEFAULT '',
    name       TEXT NOT NULL DEFAULT '',
    market     TEXT NOT NULL DEFAULT 'cn_a',
    universe   TEXT NOT NULL DEFAULT 'stocks',
    interval   TEXT NOT NULL DEFAULT '1d',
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

CREATE TABLE IF NOT EXISTS strategy_portfolios (
    portfolio_id TEXT PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    description  TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS strategy_portfolio_members (
    portfolio_id TEXT NOT NULL REFERENCES strategy_portfolios (portfolio_id) ON DELETE CASCADE,
    run_id       TEXT NOT NULL REFERENCES backtest_runs (run_id) ON DELETE CASCADE,
    weight       DOUBLE PRECISION NOT NULL DEFAULT 1,
    PRIMARY KEY (portfolio_id, run_id)
);

CREATE TABLE IF NOT EXISTS backtest_trades (
    id         BIGSERIAL PRIMARY KEY,
    run_id     TEXT NOT NULL REFERENCES backtest_runs (run_id) ON DELETE CASCADE,
    market     TEXT NOT NULL DEFAULT 'cn_a',
    trade_date DATE NOT NULL,
    symbol     TEXT NOT NULL,
    side       TEXT NOT NULL,
    shares     NUMERIC(20, 8) NOT NULL DEFAULT 0,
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
    market         TEXT NOT NULL DEFAULT 'cn_a',
    initial_cash   DOUBLE PRECISION NOT NULL DEFAULT 1000000,
    cash           DOUBLE PRECISION NOT NULL DEFAULT 1000000,
    status         TEXT NOT NULL DEFAULT 'active',
    strategy_id    TEXT NOT NULL DEFAULT '',
    max_order_value DOUBLE PRECISION NOT NULL DEFAULT 100000,
    max_positions  INTEGER NOT NULL DEFAULT 20,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS trade_cash_flows (
    id         BIGSERIAL PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES trade_accounts (account_id) ON DELETE CASCADE,
    amount     DOUBLE PRECISION NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_trade_cash_flows_account ON trade_cash_flows (account_id, id);

CREATE TABLE IF NOT EXISTS trade_positions (
    account_id TEXT NOT NULL REFERENCES trade_accounts (account_id) ON DELETE CASCADE,
    market     TEXT NOT NULL DEFAULT 'cn_a',
    symbol     TEXT NOT NULL,
    shares     NUMERIC(20, 8) NOT NULL DEFAULT 0,
    avg_cost   DOUBLE PRECISION NOT NULL DEFAULT 0,
    last_price DOUBLE PRECISION,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (account_id, market, symbol)
);

CREATE TABLE IF NOT EXISTS trade_orders (
    order_id     TEXT PRIMARY KEY,
    account_id   TEXT NOT NULL REFERENCES trade_accounts (account_id) ON DELETE CASCADE,
    strategy_id  TEXT NOT NULL DEFAULT '',
    market       TEXT NOT NULL DEFAULT 'cn_a',
    trade_date   DATE NOT NULL,
    symbol       TEXT NOT NULL,
    side         TEXT NOT NULL,
    order_type   TEXT NOT NULL DEFAULT 'market',
    limit_price  DOUBLE PRECISION,
    stop_price   DOUBLE PRECISION,
    shares       NUMERIC(20, 8) NOT NULL DEFAULT 0,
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
    market     TEXT NOT NULL DEFAULT 'cn_a',
    symbol     TEXT NOT NULL DEFAULT '',
    action     TEXT NOT NULL,
    detail     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE trade_audit ADD COLUMN IF NOT EXISTS instance_id TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_trade_audit_instance ON trade_audit (instance_id, id DESC);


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


ALTER TABLE trade_accounts ADD COLUMN IF NOT EXISTS broker_id TEXT NOT NULL DEFAULT '';

-- ═══════════════════════════════════════════════════════════════════════════
-- Multi-asset market data (QuantDinger vocabulary)
-- ═══════════════════════════════════════════════════════════════════════════

-- Instruments make (market, symbol) unique and give bars a stable identity.
-- `instrument_id` is QuantDinger's `market:SYMBOL` shape.
CREATE TABLE IF NOT EXISTS market_instruments (
    instrument_id TEXT PRIMARY KEY,
    market        TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    name          TEXT NOT NULL DEFAULT '',
    exchange_id   TEXT NOT NULL DEFAULT '',
    market_type   TEXT NOT NULL DEFAULT 'spot',
    currency      TEXT NOT NULL DEFAULT '',
    tradable      BOOLEAN NOT NULL DEFAULT TRUE,
    source        TEXT NOT NULL DEFAULT '',
    meta          JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (market, symbol, exchange_id, market_type)
);

-- The multi-asset bar store. Daily rows use 00:00 UTC of the trading date;
-- intraday rows use the bar's open time. A-share daily data stays in the
-- separate daily_bar store until it is migrated here.
CREATE TABLE IF NOT EXISTS market_bars (
    instrument_id TEXT NOT NULL REFERENCES market_instruments (instrument_id) ON DELETE CASCADE,
    interval      TEXT NOT NULL,
    ts            TIMESTAMPTZ NOT NULL,
    open          DOUBLE PRECISION,
    high          DOUBLE PRECISION,
    low           DOUBLE PRECISION,
    close         DOUBLE PRECISION,
    pre_close     DOUBLE PRECISION,
    volume        DOUBLE PRECISION,
    amount        DOUBLE PRECISION,
    vwap          DOUBLE PRECISION,
    pct_chg       DOUBLE PRECISION,
    raw_open      DOUBLE PRECISION,
    raw_close     DOUBLE PRECISION,
    factor        DOUBLE PRECISION NOT NULL DEFAULT 1,
    source        TEXT NOT NULL DEFAULT '',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (instrument_id, interval, ts)
);


-- The universe registry: which baskets exist, and how each is defined.
-- `all` resolves from the instruments that have bars; `symbols` from
-- definition->'symbols'; `index`/`custom` from universe_membership.
CREATE TABLE IF NOT EXISTS market_universes (
    market       TEXT NOT NULL,
    universe     TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    kind         TEXT NOT NULL DEFAULT 'static',
    definition   JSONB NOT NULL DEFAULT '{}'::jsonb,
    source       TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (market, universe)
);

-- Realtime quote feeds. Separate from broker_accounts: a data vendor and an
-- execution venue are different trust domains. Credentials are never stored,
-- only the environment variable that holds them.
CREATE TABLE IF NOT EXISTS quote_feeds (
    feed_id        TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    market         TEXT NOT NULL,
    provider       TEXT NOT NULL DEFAULT 'eastmoney',
    interval       TEXT NOT NULL DEFAULT 'snapshot',
    endpoint       TEXT NOT NULL DEFAULT '',
    credential_env TEXT NOT NULL DEFAULT '',
    enabled        BOOLEAN NOT NULL DEFAULT TRUE,
    status         TEXT NOT NULL DEFAULT 'active',
    last_error     TEXT NOT NULL DEFAULT '',
    last_quote_at  TIMESTAMPTZ,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (market, name)
);

-- Historical bars used by backtests. Separate from quote_feeds: a live quote
-- vendor may differ from the vendor that supplies history, and a backtest must
-- never depend on a realtime feed.
CREATE TABLE IF NOT EXISTS history_feeds (
    feed_id       TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    market        TEXT NOT NULL,
    provider      TEXT NOT NULL,
    interval      TEXT NOT NULL DEFAULT '1d',
    symbols       TEXT NOT NULL DEFAULT '',
    symbol_limit  INTEGER NOT NULL DEFAULT 50,
    lookback_days INTEGER NOT NULL DEFAULT 1095,
    enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    status        TEXT NOT NULL DEFAULT 'active',
    last_error    TEXT NOT NULL DEFAULT '',
    last_sync_at  TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (market, name)
);

INSERT INTO market_universes (market, universe, display_name, kind, source) VALUES
    ('cn_a', 'all',    'All A-Shares',   'all',   'stock_basic'),
    ('cn_a', 'stocks', 'Listed stocks',  'all',   'stock_basic'),
    ('cn_a', 'csi300', 'CSI 300',        'index', 'csi300_static'),
    ('us',   'all',    'All US stocks',  'all',   'market_bars')
ON CONFLICT (market, universe) DO NOTHING;

-- Same for universe rows registered before the store was renamed.
UPDATE market_universes SET source = 'stock_basic'
 WHERE market = 'cn_a' AND source = 'qlib_cn.stock_basic';
UPDATE market_universes SET source = 'csi300_static'
 WHERE market = 'cn_a' AND universe = 'csi300' AND source = 'qlib';

-- User-defined indicators: a TDX-flavoured formula saved from the Indicators
-- page. Built-ins stay in catalog.py; these are data, not code.
CREATE TABLE IF NOT EXISTS custom_indicators (
    indicator_key  TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    formula        TEXT NOT NULL,
    panel          TEXT NOT NULL DEFAULT 'subpanel',
    description    TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Legacy upgrade ─────────────────────────────────────────────────────────
-- CREATE TABLE IF NOT EXISTS never alters an existing table, so upgrades are
-- handled here: renames (guarded), additive columns, backfills and PK swaps.
-- Everything is idempotent; a fresh database skips it entirely.

DO $$
BEGIN
    -- stock_pool → universe on the factor/IC/monitoring tables
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'factor_ic_metrics' AND column_name = 'stock_pool') THEN
        ALTER TABLE factor_ic_metrics RENAME COLUMN stock_pool TO universe;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'factor_ic_timeseries' AND column_name = 'stock_pool') THEN
        ALTER TABLE factor_ic_timeseries RENAME COLUMN stock_pool TO universe;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'factor_analysis_cache' AND column_name = 'stock_pool') THEN
        ALTER TABLE factor_analysis_cache RENAME COLUMN stock_pool TO universe;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'factor_alerts' AND column_name = 'stock_pool') THEN
        ALTER TABLE factor_alerts RENAME COLUMN stock_pool TO universe;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'factor_monitoring_log' AND column_name = 'stock_pool') THEN
        ALTER TABLE factor_monitoring_log RENAME COLUMN stock_pool TO universe;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'monitoring_schedules' AND column_name = 'stock_pool') THEN
        ALTER TABLE monitoring_schedules RENAME COLUMN stock_pool TO universe;
    END IF;

    -- ts_code → symbol on trading/backtest tables
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'backtest_trades' AND column_name = 'ts_code') THEN
        ALTER TABLE backtest_trades RENAME COLUMN ts_code TO symbol;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'trade_positions' AND column_name = 'ts_code') THEN
        ALTER TABLE trade_positions RENAME COLUMN ts_code TO symbol;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'trade_orders' AND column_name = 'ts_code') THEN
        ALTER TABLE trade_orders RENAME COLUMN ts_code TO symbol;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'trade_audit' AND column_name = 'ts_code') THEN
        ALTER TABLE trade_audit RENAME COLUMN ts_code TO symbol;
    END IF;
END $$;

-- Additive columns (never rename targets — those exist after the block above).
ALTER TABLE factor_ic_metrics      ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE factor_ic_timeseries   ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE factor_analysis_cache  ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE factor_alerts          ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE factor_monitoring_log  ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE monitoring_schedules   ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE backtest_trades        ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE trade_positions        ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE trade_orders           ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE trade_audit            ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE trade_accounts         ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT 'cn_a';
ALTER TABLE compute_jobs           ADD COLUMN IF NOT EXISTS universe TEXT NOT NULL DEFAULT 'all';
ALTER TABLE compute_jobs           ADD COLUMN IF NOT EXISTS interval TEXT NOT NULL DEFAULT '1d';
ALTER TABLE strategies             ADD COLUMN IF NOT EXISTS universe TEXT NOT NULL DEFAULT 'stocks';
ALTER TABLE strategies             ADD COLUMN IF NOT EXISTS interval TEXT NOT NULL DEFAULT '1d';
ALTER TABLE strategies             ADD COLUMN IF NOT EXISTS benchmark TEXT NOT NULL DEFAULT '';
ALTER TABLE indicator_alerts       ADD COLUMN IF NOT EXISTS universe TEXT NOT NULL DEFAULT '';
ALTER TABLE strategies             ADD COLUMN IF NOT EXISTS engine TEXT NOT NULL DEFAULT 'expression';
ALTER TABLE strategies             ADD COLUMN IF NOT EXISTS code TEXT NOT NULL DEFAULT '';
ALTER TABLE strategies             ADD COLUMN IF NOT EXISTS code_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE strategies             ADD COLUMN IF NOT EXISTS manifest JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE strategies             ADD COLUMN IF NOT EXISTS params JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE backtest_runs          ADD COLUMN IF NOT EXISTS universe TEXT NOT NULL DEFAULT 'stocks';
ALTER TABLE backtest_runs          ADD COLUMN IF NOT EXISTS interval TEXT NOT NULL DEFAULT '1d';

-- Old `market` on these three tables held a universe name; move it.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM compute_jobs WHERE market IN ('all','stocks','csi300')) THEN
        UPDATE compute_jobs SET universe = market WHERE market IN ('all','stocks','csi300');
        UPDATE compute_jobs SET market = 'cn_a' WHERE market IN ('all','stocks','csi300');
    END IF;
    IF EXISTS (SELECT 1 FROM strategies WHERE market IN ('all','stocks','csi300')) THEN
        UPDATE strategies SET universe = market WHERE market IN ('all','stocks','csi300');
        UPDATE strategies SET market = 'cn_a' WHERE market IN ('all','stocks','csi300');
    END IF;
    IF EXISTS (SELECT 1 FROM backtest_runs WHERE market IN ('all','stocks','csi300')) THEN
        UPDATE backtest_runs SET universe = market WHERE market IN ('all','stocks','csi300');
        UPDATE backtest_runs SET market = 'cn_a' WHERE market IN ('all','stocks','csi300');
    END IF;
END $$;

ALTER TABLE compute_jobs  ALTER COLUMN market SET DEFAULT 'cn_a';
ALTER TABLE strategies    ALTER COLUMN market SET DEFAULT 'cn_a';
ALTER TABLE backtest_runs ALTER COLUMN market SET DEFAULT 'cn_a';

-- Old market_membership rows carried the universe in `market`.
DO $$
BEGIN
    IF to_regclass('public.market_membership') IS NOT NULL THEN
        INSERT INTO universe_membership (market, universe, symbol, in_date, out_date, source)
        SELECT 'cn_a', market, ts_code, in_date, out_date, source FROM market_membership
        ON CONFLICT DO NOTHING;
        DROP TABLE market_membership;
    END IF;
END $$;

-- Primary keys that gained a dimension.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
        WHERE i.indrelid = 'factor_ic_metrics'::regclass AND i.indisprimary AND a.attname = 'market'
    ) THEN
        ALTER TABLE factor_ic_metrics DROP CONSTRAINT IF EXISTS factor_ic_metrics_pkey;
        ALTER TABLE factor_ic_metrics ADD PRIMARY KEY (factor_name, market, universe);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
        WHERE i.indrelid = 'factor_ic_timeseries'::regclass AND i.indisprimary AND a.attname = 'market'
    ) THEN
        ALTER TABLE factor_ic_timeseries DROP CONSTRAINT IF EXISTS factor_ic_timeseries_pkey;
        ALTER TABLE factor_ic_timeseries ADD PRIMARY KEY (factor_name, market, universe, date);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
        WHERE i.indrelid = 'factor_analysis_cache'::regclass AND i.indisprimary AND a.attname = 'market'
    ) THEN
        -- Cached payloads embed the old key; regenerating is cheaper than rewriting.
        TRUNCATE factor_analysis_cache;
        ALTER TABLE factor_analysis_cache DROP CONSTRAINT IF EXISTS factor_analysis_cache_pkey;
        ALTER TABLE factor_analysis_cache ADD PRIMARY KEY
            (factor_name, market, universe, forward_period, window_start, window_end);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
        WHERE i.indrelid = 'trade_positions'::regclass AND i.indisprimary AND a.attname = 'market'
    ) THEN
        ALTER TABLE trade_positions DROP CONSTRAINT IF EXISTS trade_positions_pkey;
        ALTER TABLE trade_positions ADD PRIMARY KEY (account_id, market, symbol);
    END IF;
END $$;

-- Integer share counts cannot express crypto or forex quantities.
ALTER TABLE backtest_trades ALTER COLUMN shares TYPE NUMERIC(20, 8);
ALTER TABLE trade_positions ALTER COLUMN shares TYPE NUMERIC(20, 8);
ALTER TABLE trade_orders    ALTER COLUMN shares TYPE NUMERIC(20, 8);

-- ── TradingView community library (imported reference scripts) ──────────────
-- A snapshot of the desktop client's two ranked lists. Pine source is stored
-- as-is; these rows are browsed, never computed by the indicator engine.

CREATE TABLE IF NOT EXISTS tradingview_scripts (
    script_key     TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    title          TEXT NOT NULL DEFAULT '',
    short_name     TEXT NOT NULL DEFAULT '',
    author         TEXT NOT NULL DEFAULT '',
    likes          INTEGER NOT NULL DEFAULT 0,
    kind           TEXT NOT NULL DEFAULT 'study',
    is_strategy    BOOLEAN NOT NULL DEFAULT FALSE,
    access         TEXT,
    script_id      TEXT NOT NULL,
    version        TEXT NOT NULL DEFAULT '',
    image_id       TEXT NOT NULL DEFAULT '',
    url            TEXT NOT NULL DEFAULT '',
    catalog_kind   TEXT NOT NULL DEFAULT 'community',
    top_rank       INTEGER,
    trending_rank  INTEGER,
    builtin_rank   INTEGER,
    captured_at    DATE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Older installations only had the community columns.
ALTER TABLE tradingview_scripts ADD COLUMN IF NOT EXISTS short_name   TEXT NOT NULL DEFAULT '';
ALTER TABLE tradingview_scripts ADD COLUMN IF NOT EXISTS is_strategy  BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tradingview_scripts ADD COLUMN IF NOT EXISTS catalog_kind TEXT NOT NULL DEFAULT 'community';
ALTER TABLE tradingview_scripts ADD COLUMN IF NOT EXISTS builtin_rank INTEGER;
ALTER TABLE tradingview_scripts ALTER COLUMN access TYPE TEXT USING access::text;
ALTER TABLE tradingview_scripts DROP COLUMN IF EXISTS pine_source;

-- ── User-authored Python indicators and strategies ──────────────────────────
-- Source is stored per version; only an `active` version is ever executed, and
-- execution happens in an isolated worker (backend/runtime/sandbox.py).

CREATE TABLE IF NOT EXISTS python_scripts (
    script_key     TEXT PRIMARY KEY,
    kind           TEXT NOT NULL DEFAULT 'indicator',
    name           TEXT NOT NULL,
    source         TEXT NOT NULL,
    source_hash    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'draft',
    version        INTEGER NOT NULL DEFAULT 1,
    author         TEXT NOT NULL DEFAULT '',
    requires       JSONB NOT NULL DEFAULT '[]'::jsonb,
    meta           JSONB NOT NULL DEFAULT '{}'::jsonb,
    inputs_schema  JSONB NOT NULL DEFAULT '[]'::jsonb,
    outputs_schema JSONB NOT NULL DEFAULT '[]'::jsonb,
    error          TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE python_scripts ADD COLUMN IF NOT EXISTS meta JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS python_script_versions (
    script_key  TEXT NOT NULL REFERENCES python_scripts(script_key) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    source      TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (script_key, version)
);

CREATE TABLE IF NOT EXISTS script_alerts (
    id          BIGSERIAL PRIMARY KEY,
    script_key  TEXT NOT NULL,
    version     INTEGER NOT NULL,
    bar_index   INTEGER NOT NULL DEFAULT 0,
    bar_time    TEXT NOT NULL DEFAULT '',
    message     TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS script_runs (
    id          BIGSERIAL PRIMARY KEY,
    script_key  TEXT NOT NULL,
    version     INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued',
    market      TEXT NOT NULL DEFAULT '',
    symbol      TEXT NOT NULL DEFAULT '',
    started_at  TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    duration_ms INTEGER,
    error       TEXT NOT NULL DEFAULT '',
    stats       JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- ── Indexes ────────────────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_factor_registry_status     ON factor_registry (status);
CREATE INDEX IF NOT EXISTS idx_factor_registry_type       ON factor_registry (factor_type);
CREATE INDEX IF NOT EXISTS idx_factor_registry_deleted    ON factor_registry (deleted_at) WHERE deleted_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_factor_registry_batch      ON factor_registry (batch_id) WHERE batch_id <> '';
CREATE INDEX IF NOT EXISTS idx_factor_registry_mined_by   ON factor_registry (mined_by) WHERE mined_by <> '';
CREATE INDEX IF NOT EXISTS idx_ic_metrics_lookup          ON factor_ic_metrics (factor_name, market, universe);
CREATE INDEX IF NOT EXISTS idx_ic_metrics_abs_ic          ON factor_ic_metrics ((ABS(ic_mean)));
CREATE INDEX IF NOT EXISTS idx_ic_metrics_batch           ON factor_ic_metrics (ingest_batch_id) WHERE ingest_batch_id <> '';
CREATE INDEX IF NOT EXISTS idx_ic_timeseries_lookup       ON factor_ic_timeseries (factor_name, market, universe, date);
CREATE INDEX IF NOT EXISTS idx_change_log_factor          ON factor_change_log (factor_name, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_analysis_cache_lookup      ON factor_analysis_cache (factor_name, market, universe, computed_at DESC);
CREATE INDEX IF NOT EXISTS idx_monitoring_log_factor      ON factor_monitoring_log (factor_name, market, universe, check_date DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_active              ON factor_alerts (factor_name, created_at DESC) WHERE acknowledged = FALSE;
CREATE INDEX IF NOT EXISTS idx_api_tokens_project         ON api_tokens (project_name);
CREATE INDEX IF NOT EXISTS idx_data_sync_runs_dataset     ON data_sync_runs (dataset, id DESC);
CREATE INDEX IF NOT EXISTS idx_universe_membership_lookup ON universe_membership (market, universe, symbol, in_date);
CREATE INDEX IF NOT EXISTS idx_compute_jobs_status        ON compute_jobs (status, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_compute_logs_job           ON compute_job_logs (job_id, id);
CREATE INDEX IF NOT EXISTS idx_strategies_status        ON strategies (status);
CREATE INDEX IF NOT EXISTS idx_backtest_runs_created    ON backtest_runs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backtest_trades_run      ON backtest_trades (run_id, trade_date);
CREATE INDEX IF NOT EXISTS idx_trade_orders_account     ON trade_orders (account_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_trade_audit_account      ON trade_audit (account_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_broker_accounts_status ON broker_accounts (status);
CREATE INDEX IF NOT EXISTS idx_market_bars_scan ON market_bars (interval, ts);
CREATE INDEX IF NOT EXISTS idx_market_instruments_symbol ON market_instruments (market, symbol);

-- ── Strategy source versions ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS strategy_source_versions (
    strategy_id TEXT NOT NULL,
    version     INTEGER NOT NULL,
    code        TEXT NOT NULL DEFAULT '',
    code_hash   TEXT NOT NULL DEFAULT '',
    manifest    JSONB NOT NULL DEFAULT '{}'::jsonb,
    params      JSONB NOT NULL DEFAULT '{}'::jsonb,
    spec        JSONB NOT NULL DEFAULT '{}'::jsonb,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (strategy_id, version)
);
ALTER TABLE strategy_source_versions
    ADD COLUMN IF NOT EXISTS spec JSONB NOT NULL DEFAULT '{}'::jsonb;

-- ── Strategy activity (logs + notifications) ────────────────────────────────
CREATE TABLE IF NOT EXISTS strategy_logs (
    id          BIGSERIAL PRIMARY KEY,
    strategy_id TEXT NOT NULL DEFAULT '',
    scope       TEXT NOT NULL DEFAULT '',
    ref_id      TEXT NOT NULL DEFAULT '',
    level       TEXT NOT NULL DEFAULT 'info',
    message     TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_strategy_logs_strategy ON strategy_logs (strategy_id, created_at DESC);

CREATE TABLE IF NOT EXISTS strategy_notifications (
    id          BIGSERIAL PRIMARY KEY,
    strategy_id TEXT NOT NULL DEFAULT '',
    account_id  TEXT NOT NULL DEFAULT '',
    kind        TEXT NOT NULL DEFAULT 'info',
    title       TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '',
    is_read     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_strategy_notifications_unread ON strategy_notifications (is_read, created_at DESC);

-- ── Strategy equity snapshots (paper/live) ──────────────────────────────────
CREATE TABLE IF NOT EXISTS strategy_equity_snapshots (
    account_id   TEXT NOT NULL,
    trade_date   DATE NOT NULL,
    equity       DOUBLE PRECISION NOT NULL DEFAULT 0,
    cash         DOUBLE PRECISION NOT NULL DEFAULT 0,
    market_value DOUBLE PRECISION NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, trade_date)
);

-- ── Watchlist ───────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS watchlist (
    id         BIGSERIAL PRIMARY KEY,
    market     TEXT NOT NULL DEFAULT 'cn_a',
    symbol     TEXT NOT NULL,
    name       TEXT NOT NULL DEFAULT '',
    note       TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (market, symbol)
);

-- ── Indicator signal alerts ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS indicator_alerts (
    alert_id         TEXT PRIMARY KEY,
    indicator_key    TEXT NOT NULL,
    market           TEXT NOT NULL DEFAULT 'cn_a',
    symbol           TEXT NOT NULL DEFAULT '',
    universe         TEXT NOT NULL DEFAULT '',
    params           JSONB NOT NULL DEFAULT '{}'::jsonb,
    rule             JSONB NOT NULL DEFAULT '{}'::jsonb,
    status           TEXT NOT NULL DEFAULT 'running',
    last_checked_at  TIMESTAMPTZ,
    last_fingerprint TEXT NOT NULL DEFAULT '',
    trigger_count    INTEGER NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS indicator_alert_events (
    id          BIGSERIAL PRIMARY KEY,
    alert_id    TEXT NOT NULL REFERENCES indicator_alerts (alert_id) ON DELETE CASCADE,
    symbol      TEXT NOT NULL,
    signal_key  TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    message     TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_indicator_alert_events_alert ON indicator_alert_events (alert_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_indicator_alert_event_fingerprint
    ON indicator_alert_events (alert_id, fingerprint);

-- ── Portfolio rebalance plans ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rebalance_plans (
    plan_id        TEXT PRIMARY KEY,
    account_id     TEXT NOT NULL,
    strategy_id    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'planned',
    execution_mode TEXT NOT NULL DEFAULT 'notify_only',
    trade_date     DATE NOT NULL,
    target         JSONB NOT NULL DEFAULT '{}'::jsonb,
    orders         JSONB NOT NULL DEFAULT '[]'::jsonb,
    note           TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_rebalance_plans_account ON rebalance_plans (account_id, created_at DESC);

-- ── Idempotency keys ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS idempotency_keys (
    project      TEXT NOT NULL DEFAULT '',
    scope        TEXT NOT NULL,
    key          TEXT NOT NULL,
    request_hash TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'pending',
    response     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project, scope, key)
);
ALTER TABLE idempotency_keys ADD COLUMN IF NOT EXISTS project TEXT NOT NULL DEFAULT '';
ALTER TABLE idempotency_keys ADD COLUMN IF NOT EXISTS request_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE idempotency_keys ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'completed';
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        WHERE t.relname = 'idempotency_keys'
          AND c.contype = 'p'
          AND pg_get_constraintdef(c.oid) NOT LIKE '%project%'
    ) THEN
        ALTER TABLE idempotency_keys DROP CONSTRAINT IF EXISTS idempotency_keys_pkey;
        ALTER TABLE idempotency_keys ADD PRIMARY KEY (project, scope, key);
    END IF;
END $$;
CREATE INDEX IF NOT EXISTS idx_idempotency_created ON idempotency_keys (created_at);

-- ── Position reservations (manual inventory protection) ─────────────────────
CREATE TABLE IF NOT EXISTS position_reservations (
    reservation_id TEXT PRIMARY KEY,
    account_id     TEXT NOT NULL,
    symbol         TEXT NOT NULL,
    reserved_qty   DOUBLE PRECISION NOT NULL DEFAULT 0,
    note           TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (account_id, symbol)
);

-- ── Event outbox ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS event_log (
    id         BIGSERIAL PRIMARY KEY,
    topic      TEXT NOT NULL,
    payload    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_event_log_topic ON event_log (topic, id DESC);

-- ── Production operations ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS schema_migrations (
    name       TEXT PRIMARY KEY,
    version    INTEGER NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS worker_heartbeats (
    worker_id    TEXT PRIMARY KEY,
    role         TEXT NOT NULL DEFAULT 'backtest',
    last_poll_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    meta         JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS rate_limit_counters (
    bucket       TEXT NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    count        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (bucket, window_start)
);
CREATE INDEX IF NOT EXISTS idx_rate_limit_window ON rate_limit_counters (window_start);

ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_api_tokens_expiry ON api_tokens (expires_at);

-- ── QuantDinger-aligned domain: sources → instances → orders/fills ─────────
CREATE TABLE IF NOT EXISTS strategy_instances (
    instance_id    TEXT PRIMARY KEY,
    source_id      TEXT NOT NULL REFERENCES strategies (strategy_id) ON DELETE CASCADE,
    source_version INTEGER NOT NULL DEFAULT 1,
    name           TEXT NOT NULL UNIQUE,
    market         TEXT NOT NULL DEFAULT 'cn_a',
    universe       TEXT NOT NULL DEFAULT 'stocks',
    interval       TEXT NOT NULL DEFAULT '1d',
    execution_mode TEXT NOT NULL DEFAULT 'paper',
    status         TEXT NOT NULL DEFAULT 'stopped',
    account_id     TEXT NOT NULL DEFAULT '',
    params         JSONB NOT NULL DEFAULT '{}'::jsonb,
    config         JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_run_at    TIMESTAMPTZ,
    next_run_at    TIMESTAMPTZ,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_strategy_instances_source ON strategy_instances (source_id);
CREATE INDEX IF NOT EXISTS idx_strategy_instances_due ON strategy_instances (status, next_run_at);

ALTER TABLE trade_accounts ADD COLUMN IF NOT EXISTS instance_id TEXT NOT NULL DEFAULT '';
ALTER TABLE backtest_runs ADD COLUMN IF NOT EXISTS instance_id TEXT NOT NULL DEFAULT '';
ALTER TABLE backtest_runs ADD COLUMN IF NOT EXISTS source_id TEXT NOT NULL DEFAULT '';
ALTER TABLE backtest_runs ADD COLUMN IF NOT EXISTS source_version INTEGER;
ALTER TABLE strategy_equity_snapshots ADD COLUMN IF NOT EXISTS instance_id TEXT NOT NULL DEFAULT '';
ALTER TABLE rebalance_plans ADD COLUMN IF NOT EXISTS instance_id TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS trade_order_intents (
    intent_id     TEXT PRIMARY KEY,
    instance_id   TEXT NOT NULL DEFAULT '',
    account_id    TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'strategy',
    symbol        TEXT NOT NULL,
    side          TEXT NOT NULL,
    target_weight DOUBLE PRECISION,
    quantity      DOUBLE PRECISION,
    order_type    TEXT NOT NULL DEFAULT 'market',
    limit_price   DOUBLE PRECISION,
    stop_price    DOUBLE PRECISION,
    status        TEXT NOT NULL DEFAULT 'pending',
    reason        TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_order_intents_account ON trade_order_intents (account_id, created_at DESC);

ALTER TABLE trade_orders ADD COLUMN IF NOT EXISTS intent_id TEXT NOT NULL DEFAULT '';
ALTER TABLE trade_orders ADD COLUMN IF NOT EXISTS limit_price DOUBLE PRECISION;
ALTER TABLE trade_orders ADD COLUMN IF NOT EXISTS stop_price DOUBLE PRECISION;
ALTER TABLE trade_order_intents ADD COLUMN IF NOT EXISTS stop_price DOUBLE PRECISION;
ALTER TABLE trade_orders ADD COLUMN IF NOT EXISTS instance_id TEXT NOT NULL DEFAULT '';
ALTER TABLE trade_orders ADD COLUMN IF NOT EXISTS filled_quantity DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE trade_orders ADD COLUMN IF NOT EXISTS avg_fill_price DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE trade_orders ADD COLUMN IF NOT EXISTS limit_price DOUBLE PRECISION;

CREATE TABLE IF NOT EXISTS trade_fills (
    fill_id    BIGSERIAL PRIMARY KEY,
    order_id   TEXT NOT NULL REFERENCES trade_orders (order_id) ON DELETE CASCADE,
    intent_id  TEXT NOT NULL DEFAULT '',
    quantity   DOUBLE PRECISION NOT NULL,
    price      DOUBLE PRECISION NOT NULL,
    fee        DOUBLE PRECISION NOT NULL DEFAULT 0,
    filled_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_trade_fills_order ON trade_fills (order_id);

CREATE TABLE IF NOT EXISTS strategy_positions (
    instance_id    TEXT NOT NULL,
    symbol         TEXT NOT NULL,
    side           TEXT NOT NULL DEFAULT 'long',
    size           DOUBLE PRECISION NOT NULL DEFAULT 0,
    entry_price    DOUBLE PRECISION NOT NULL DEFAULT 0,
    current_price  DOUBLE PRECISION NOT NULL DEFAULT 0,
    unrealized_pnl DOUBLE PRECISION NOT NULL DEFAULT 0,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (instance_id, symbol, side)
);

-- Indicator definitions get versions; alerts bind to one version.
CREATE TABLE IF NOT EXISTS custom_indicator_versions (
    indicator_key TEXT NOT NULL REFERENCES custom_indicators (indicator_key) ON DELETE CASCADE,
    version       INTEGER NOT NULL,
    formula       TEXT NOT NULL,
    note          TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (indicator_key, version)
);
ALTER TABLE indicator_alerts ADD COLUMN IF NOT EXISTS indicator_version INTEGER;
ALTER TABLE indicator_alerts ADD COLUMN IF NOT EXISTS next_check_at TIMESTAMPTZ;
ALTER TABLE indicator_alerts ADD COLUMN IF NOT EXISTS channels JSONB NOT NULL DEFAULT '["browser"]'::jsonb;
ALTER TABLE indicator_alerts ADD COLUMN IF NOT EXISTS interval_seconds INTEGER NOT NULL DEFAULT 300;

CREATE TABLE IF NOT EXISTS rebalance_plan_orders (
    plan_id        TEXT NOT NULL REFERENCES rebalance_plans (plan_id) ON DELETE CASCADE,
    seq            INTEGER NOT NULL,
    symbol         TEXT NOT NULL,
    side           TEXT NOT NULL,
    quantity       DOUBLE PRECISION NOT NULL DEFAULT 0,
    reference_price DOUBLE PRECISION NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'planned',
    order_id       TEXT NOT NULL DEFAULT '',
    actual_quantity DOUBLE PRECISION NOT NULL DEFAULT 0,
    actual_price   DOUBLE PRECISION NOT NULL DEFAULT 0,
    error          TEXT NOT NULL DEFAULT '',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (plan_id, seq)
);

-- Backfill: one paper instance per existing account-owning strategy.
INSERT INTO strategy_instances
    (instance_id, source_id, source_version, name, market, universe, interval,
     execution_mode, status, account_id)
SELECT 'inst-' || substr(md5(a.account_id), 1, 10), a.strategy_id,
       COALESCE((SELECT max(version) FROM strategy_source_versions v
                 WHERE v.strategy_id = a.strategy_id), 1),
       a.name || ' instance', a.market, 'stocks', '1d', 'paper',
       CASE WHEN a.status = 'active' THEN 'running' ELSE 'stopped' END, a.account_id
FROM trade_accounts a
WHERE a.strategy_id <> '' AND a.instance_id = ''
  AND a.strategy_id NOT LIKE 'python:%'
ON CONFLICT DO NOTHING;
UPDATE trade_accounts a SET instance_id = i.instance_id
FROM strategy_instances i
WHERE i.account_id = a.account_id AND a.instance_id = '';
UPDATE trade_orders o SET instance_id = a.instance_id
FROM trade_accounts a
WHERE o.account_id = a.account_id AND o.instance_id = '';
UPDATE strategy_equity_snapshots s SET instance_id = a.instance_id
FROM trade_accounts a
WHERE s.account_id = a.account_id AND s.instance_id = '';

INSERT INTO custom_indicator_versions (indicator_key, version, formula, note)
SELECT indicator_key, 1, formula, 'migrated' FROM custom_indicators
ON CONFLICT DO NOTHING;
UPDATE indicator_alerts SET next_check_at = NOW() WHERE next_check_at IS NULL;

-- ── Portfolio plans (multi-account / multi-instance) ───────────────────────
CREATE TABLE IF NOT EXISTS portfolio_plans (
    portfolio_plan_id TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'planned',
    execution_mode    TEXT NOT NULL DEFAULT 'notify_only',
    note              TEXT NOT NULL DEFAULT '',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE rebalance_plans ADD COLUMN IF NOT EXISTS portfolio_plan_id TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_rebalance_plans_portfolio ON rebalance_plans (portfolio_plan_id);

CREATE TABLE IF NOT EXISTS portfolio_plan_legs (
    portfolio_plan_id TEXT NOT NULL REFERENCES portfolio_plans (portfolio_plan_id) ON DELETE CASCADE,
    account_id        TEXT NOT NULL,
    plan_id           TEXT NOT NULL DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'planned',
    error             TEXT NOT NULL DEFAULT '',
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (portfolio_plan_id, account_id)
);

-- Backfill instance → account links and schedules for pre-runtime rows.
UPDATE strategy_instances i
SET account_id = a.account_id, updated_at = NOW()
FROM trade_accounts a
WHERE a.instance_id = i.instance_id AND (i.account_id = '' OR i.account_id IS NULL);
UPDATE strategy_instances
SET next_run_at = NOW(), updated_at = NOW()
WHERE status = 'running' AND next_run_at IS NULL;

-- Python strategies bind to accounts directly, never through a registry instance.
UPDATE trade_accounts SET instance_id = '' WHERE strategy_id LIKE 'python:%';
DELETE FROM strategy_instances WHERE source_id LIKE 'python:%';

-- ── Job queue v6: multi-lane durable queue ─────────────────────────────────
-- One active job per slot is gone; concurrency is now a per-type worker
-- capacity (see backend/core/jobs.py). ``slot`` stays for compatibility only.

ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS priority SMALLINT NOT NULL DEFAULT 100;
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS attempts SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS max_attempts SMALLINT NOT NULL DEFAULT 1;
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS available_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS dedupe_key TEXT NOT NULL DEFAULT '';
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS parent_id TEXT NOT NULL DEFAULT '';
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS project TEXT NOT NULL DEFAULT '';
ALTER TABLE compute_jobs ADD COLUMN IF NOT EXISTS result JSONB NOT NULL DEFAULT '{}'::jsonb;

DROP INDEX IF EXISTS uq_compute_active_job;
CREATE UNIQUE INDEX IF NOT EXISTS uq_compute_job_dedupe
    ON compute_jobs (dedupe_key)
    WHERE status IN ('queued', 'running') AND dedupe_key <> '';
CREATE INDEX IF NOT EXISTS idx_compute_jobs_claim
    ON compute_jobs (job_type, priority, available_at, created_at) WHERE status='queued';
CREATE INDEX IF NOT EXISTS idx_compute_jobs_running
    ON compute_jobs (job_type) WHERE status='running';
CREATE INDEX IF NOT EXISTS idx_compute_jobs_parent
    ON compute_jobs (parent_id) WHERE parent_id <> '';
CREATE INDEX IF NOT EXISTS idx_compute_jobs_project
    ON compute_jobs (project, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_compute_jobs_params
    ON compute_jobs USING GIN (params jsonb_path_ops);

CREATE TABLE IF NOT EXISTS job_batches (
    batch_id   TEXT PRIMARY KEY,
    job_type   TEXT NOT NULL,
    label      TEXT NOT NULL DEFAULT '',
    project    TEXT NOT NULL DEFAULT '',
    total      INTEGER NOT NULL DEFAULT 0,
    params     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE worker_heartbeats ADD COLUMN IF NOT EXISTS types TEXT NOT NULL DEFAULT '';
ALTER TABLE worker_heartbeats ADD COLUMN IF NOT EXISTS concurrency SMALLINT NOT NULL DEFAULT 1;
CREATE INDEX IF NOT EXISTS idx_worker_heartbeats_poll ON worker_heartbeats (last_poll_at DESC);

-- ── Backtest batches ───────────────────────────────────────────────────────
ALTER TABLE backtest_runs ADD COLUMN IF NOT EXISTS batch_id TEXT NOT NULL DEFAULT '';
ALTER TABLE backtest_runs ADD COLUMN IF NOT EXISTS params JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE backtest_runs ADD COLUMN IF NOT EXISTS job_id TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_backtest_runs_strategy
    ON backtest_runs (strategy_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backtest_runs_instance
    ON backtest_runs (instance_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backtest_runs_batch
    ON backtest_runs (batch_id) WHERE batch_id <> '';

-- ── Strategy compile cache ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS strategy_compile_cache (
    cache_key  TEXT PRIMARY KEY,
    code_hash  TEXT NOT NULL DEFAULT '',
    manifest   JSONB NOT NULL DEFAULT '{}'::jsonb,
    errors     JSONB NOT NULL DEFAULT '[]'::jsonb,
    warnings   JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Trading account version (optimistic lock outside the row lock) ─────────
ALTER TABLE trade_accounts ADD COLUMN IF NOT EXISTS version BIGINT NOT NULL DEFAULT 0;

-- ── Paper fill bar date (T+1 locks use the bar, not the wall clock) ────────
ALTER TABLE trade_fills ADD COLUMN IF NOT EXISTS bar_date DATE;
CREATE INDEX IF NOT EXISTS idx_trade_fills_bar ON trade_fills (bar_date);

-- Legacy sources predate versioning; record their current definition as v1 so
-- instances that pin version 1 resolve and the UI can list it.
INSERT INTO strategy_source_versions
    (strategy_id, version, code, code_hash, manifest, params, note)
SELECT s.strategy_id, 1,
       CASE WHEN s.engine = 'code' THEN s.code ELSE s.expression END,
       s.code_hash, s.manifest, s.params, 'backfill'
FROM strategies s
WHERE NOT EXISTS (
    SELECT 1 FROM strategy_source_versions v WHERE v.strategy_id = s.strategy_id
)
ON CONFLICT DO NOTHING;

-- ── Large-list indexes (entity browsers, task search) ─────────────────────
CREATE INDEX IF NOT EXISTS idx_strategies_updated      ON strategies (updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_strategies_market_status ON strategies (market, status);
CREATE INDEX IF NOT EXISTS idx_custom_indicators_created ON custom_indicators (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_compute_jobs_created     ON compute_jobs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backtest_runs_status_created ON backtest_runs (status, created_at DESC);

-- ═══════════════════════════════════════════════════════════════════════════
-- Experiment ledger — one row per backtest run, across projects
-- ═══════════════════════════════════════════════════════════════════════════
-- `source` distinguishes locally produced runs (`alphaforge`) from runs pushed
-- by remote workspaces. `verdict` and `notes` are human fields: the collector
-- never overwrites them.

CREATE TABLE IF NOT EXISTS experiment_ledger (
    run_id           TEXT PRIMARY KEY,
    source           TEXT NOT NULL DEFAULT 'alphaforge',
    workspace        TEXT NOT NULL DEFAULT '',
    agent_session    TEXT NOT NULL DEFAULT '',
    strategy         TEXT NOT NULL DEFAULT '',
    strategy_commit  TEXT NOT NULL DEFAULT '',
    symbol           TEXT NOT NULL DEFAULT '',
    timeframe        TEXT NOT NULL DEFAULT '',
    params           JSONB NOT NULL DEFAULT '{}'::jsonb,
    start_date       DATE,
    end_date         DATE,
    bars_count       INTEGER NOT NULL DEFAULT 0,
    tick_model       TEXT NOT NULL DEFAULT '',
    costs            JSONB NOT NULL DEFAULT '{}'::jsonb,
    net_profit       NUMERIC,
    profit_factor    NUMERIC,
    max_dd_pct       NUMERIC,
    sharpe           NUMERIC,
    trades_count     INTEGER NOT NULL DEFAULT 0,
    win_rate         NUMERIC,
    is_out_of_sample BOOLEAN DEFAULT FALSE,
    oos_window       TEXT NOT NULL DEFAULT '',
    segments_tested  INTEGER NOT NULL DEFAULT 0,
    batch_id         TEXT NOT NULL DEFAULT '',
    stage            TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'running',
    duration_sec     INTEGER,
    run_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    verdict          TEXT NOT NULL DEFAULT 'pending',
    notes            TEXT NOT NULL DEFAULT '',
    ingested_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_experiment_ledger_run_at
    ON experiment_ledger (run_at DESC);
-- NULL means "the source did not say"; the collector then keeps a manual flag.
ALTER TABLE experiment_ledger ALTER COLUMN is_out_of_sample DROP NOT NULL;
CREATE INDEX IF NOT EXISTS idx_experiment_ledger_strategy
    ON experiment_ledger (strategy, run_at DESC);
CREATE INDEX IF NOT EXISTS idx_experiment_ledger_batch
    ON experiment_ledger (batch_id) WHERE batch_id <> '';
CREATE INDEX IF NOT EXISTS idx_experiment_ledger_status
    ON experiment_ledger (status);

-- The mapping lives in one place: the collector copies these rows into the
-- table above, so new backtests enter the ledger on the next collect/summary.
-- `to_jsonb(br)->'...'` deliberately reads columns that may be added later
-- (batch_id/params/stage) without breaking on databases that lack them yet.
CREATE OR REPLACE VIEW experiment_ledger_source AS
SELECT
    br.run_id,
    'alphaforge'::text AS source,
    'alphaforge'::text AS workspace,
    ''::text AS agent_session,
    COALESCE(
        NULLIF(s.strategy_name, ''),
        NULLIF(br.spec->>'name', ''),
        NULLIF(br.strategy_id, ''),
        ''
    ) AS strategy,
    ''::text AS strategy_commit,
    COALESCE(NULLIF(br.spec->>'symbol', ''), '') AS symbol,
    br.interval AS timeframe,
    COALESCE(
        NULLIF(to_jsonb(br)->'params', '{}'::jsonb),
        NULLIF(br.spec, '{}'::jsonb),
        '{}'::jsonb
    ) AS params,
    br.start_date,
    br.end_date,
    COALESCE((SELECT COUNT(*) FROM backtest_equity e WHERE e.run_id = br.run_id), 0)::int
        AS bars_count,
    COALESCE(NULLIF(br.spec->>'tick_model', ''), '') AS tick_model,
    COALESCE(br.spec->'cost_model', '{}'::jsonb) AS costs,
    CASE
        WHEN br.metrics ? 'end_value' AND br.metrics ? 'start_value'
            THEN (br.metrics->>'end_value')::numeric - (br.metrics->>'start_value')::numeric
        WHEN br.metrics ? 'net_profit'
            THEN (br.metrics->>'net_profit')::numeric
        ELSE NULL
    END AS net_profit,
    NULLIF(br.metrics->>'profit_factor', '')::numeric AS profit_factor,
    CASE WHEN br.metrics ? 'max_drawdown'
         THEN ABS((br.metrics->>'max_drawdown')::numeric) * 100
         ELSE NULL
    END AS max_dd_pct,
    NULLIF(br.metrics->>'sharpe', '')::numeric AS sharpe,
    COALESCE(NULLIF(br.metrics->>'trade_count', '')::int, 0) AS trades_count,
    NULLIF(br.metrics->>'win_rate', '')::numeric AS win_rate,
    NULLIF(br.spec->>'is_out_of_sample', '')::boolean AS is_out_of_sample,
    COALESCE(NULLIF(br.spec->>'oos_window', ''), '') AS oos_window,
    COALESCE(NULLIF(br.spec->>'segments_tested', '')::int, 0) AS segments_tested,
    COALESCE(NULLIF(to_jsonb(br)->>'batch_id', ''), NULLIF(br.spec->>'batch_id', ''), '')
        AS batch_id,
    COALESCE(NULLIF(to_jsonb(br)->>'stage', ''), NULLIF(br.spec->>'stage', ''), '')
        AS stage,
    CASE br.status
        WHEN 'completed' THEN 'done'
        WHEN 'cancelled' THEN 'aborted'
        WHEN 'queued'    THEN 'running'
        ELSE br.status
    END AS status,
    CASE WHEN br.finished_at IS NOT NULL
         THEN EXTRACT(EPOCH FROM (br.finished_at - br.created_at))::int
         ELSE NULL
    END AS duration_sec,
    br.created_at AS run_at
FROM backtest_runs br
LEFT JOIN strategies s ON s.strategy_id = br.strategy_id;
CREATE INDEX IF NOT EXISTS idx_tv_scripts_top      ON tradingview_scripts (top_rank) WHERE top_rank IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_tv_scripts_trending ON tradingview_scripts (trending_rank) WHERE trending_rank IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_tv_scripts_builtin  ON tradingview_scripts (catalog_kind, builtin_rank) WHERE builtin_rank IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_python_scripts_status ON python_scripts (kind, status);
CREATE INDEX IF NOT EXISTS idx_script_runs_script  ON script_runs (script_key, id DESC);
CREATE INDEX IF NOT EXISTS idx_script_alerts_key   ON script_alerts (script_key, id DESC);
