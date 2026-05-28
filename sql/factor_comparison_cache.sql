-- factor_comparison_cache: cached comparison results per stock_pool
CREATE TABLE IF NOT EXISTS factor_comparison_cache (
    stock_pool   TEXT NOT NULL DEFAULT '',
    results      JSONB,
    n_factors    INTEGER,
    universe_size INTEGER,
    computed_at  TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (stock_pool)
);
