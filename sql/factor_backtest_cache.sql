-- factor_backtest_cache: cached group-return backtest results per factor+pool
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
