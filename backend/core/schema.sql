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
-- external qlib_cn store until it is migrated here.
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

INSERT INTO market_universes (market, universe, display_name, kind, source) VALUES
    ('cn_a', 'all',    'All A-Shares',   'all',   'qlib_cn.stock_basic'),
    ('cn_a', 'stocks', 'Listed stocks',  'all',   'qlib_cn.stock_basic'),
    ('cn_a', 'csi300', 'CSI 300',        'index', 'qlib'),
    ('us',   'all',    'All US stocks',  'all',   'market_bars')
ON CONFLICT (market, universe) DO NOTHING;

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
    pine_source    TEXT NOT NULL DEFAULT '',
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
CREATE UNIQUE INDEX IF NOT EXISTS uq_compute_active_job    ON compute_jobs (slot) WHERE status IN ('queued', 'running');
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
CREATE INDEX IF NOT EXISTS idx_tv_scripts_top      ON tradingview_scripts (top_rank) WHERE top_rank IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_tv_scripts_trending ON tradingview_scripts (trending_rank) WHERE trending_rank IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_tv_scripts_builtin  ON tradingview_scripts (catalog_kind, builtin_rank) WHERE builtin_rank IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_python_scripts_status ON python_scripts (kind, status);
CREATE INDEX IF NOT EXISTS idx_script_runs_script  ON script_runs (script_key, id DESC);
CREATE INDEX IF NOT EXISTS idx_script_alerts_key   ON script_alerts (script_key, id DESC);
