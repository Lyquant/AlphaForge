-- System settings table — centralized configuration store.
-- Key-value JSON storage, one row per section (data, factor, system).

CREATE TABLE IF NOT EXISTS system_settings (
    key         TEXT PRIMARY KEY,
    value       JSONB NOT NULL DEFAULT '{}',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Initialize with default values derived from hardcoded config constants.
INSERT INTO system_settings (key, value) VALUES
('data', '{
    "frequencies": {
        "daily":    {"auto_sync": true,  "retention_days": 730},
        "minute":   {"auto_sync": true,  "retention_days": 90},
        "tick":     {"auto_sync": false, "retention_days": 30}
    },
    "sources": {
        "daily_bars":    {"primary": "baostock", "fallbacks": ["akshare"]},
        "fundamental":   {"primary": "akshare",  "fallbacks": ["baostock"]},
        "stock_info":    {"primary": "baostock", "fallbacks": ["akshare"]}
    },
    "validation": {
        "enabled": true,
        "source": "tushare",
        "sample_pct": 0.1,
        "sample_max_symbols": 20,
        "close_tolerance": 0.001,
        "volume_tolerance": 0.001
    }
}'::jsonb),
('factor', '{
    "compute_pool_workers": 2,
    "analysis_pool_workers": 3,
    "compute_job_timeout_seconds": 1800,
    "defaults": {
        "max_symbols_per_pool": 5000,
        "max_factors_per_query": 50,
        "max_analysis_symbols": 100,
        "default_lookback_years": 2,
        "default_factor_limit": 200,
        "default_stock_pool": "",
        "default_forward_period": 1,
        "default_periods": "1M,3M,6M,1Y",
        "default_ic_bins": 12,
        "default_ic_bin_range": [-0.1, 0.1],
        "default_n_groups": 5,
        "default_community_top_n": 30
    },
    "mining": {
        "min_abs_ic": 0.02,
        "min_ir": 0.3,
        "min_symbols": 50,
        "train_ratio": 0.7,
        "max_mine_candidates": 200
    },
    "portfolio": {
        "initial_capital": 1000000,
        "top_n": 30,
        "cash_buffer": 0.05,
        "rebalance_freq": "daily",
        "commission_rate": 0.0003,
        "stamp_duty_rate": 0.0005,
        "slippage_bps": 3.0,
        "market_impact_coeff": 0.1
    },
    "risk": {
        "max_drawdown_pct": 0.15,
        "max_single_weight": 0.10,
        "var_confidence": 0.95,
        "risk_aversion": 3.0,
        "max_weight": 0.5
    },
    "walk_forward": {
        "scheme": "expanding",
        "train_months": 12,
        "test_months": 3,
        "embargo_days": 5
    },
    "feature_flags": {
        "enable_industry_neutral": true,
        "enable_genetic_programming": true,
        "enable_sse_notifications": true
    }
}'::jsonb),
('system', '{
    "compute_job_timeout_seconds": 1800,
    "heartbeat_timeout_seconds": 120,
    "poll_error_max": 20,
    "cleanup_policies": {
        "compute_log_retention_days": 30,
        "analysis_job_retention_days": 90,
        "minute_data_retention_days": 90,
        "daily_data_retention_days": 3650
    }
}'::jsonb)
ON CONFLICT (key) DO NOTHING;
