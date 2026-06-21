"""Factor module configuration constants.

All values read from system_settings table (key='factor') at import time,
falling back to these code defaults. The _get_factor_setting() helper
supports runtime re-reads for callers that need live values.
"""

import json
import logging

logger = logging.getLogger(__name__)


def _get_factor_setting(key: str, default=None):
    """Read a factor setting from DB, falling back to code default.

    Navigates nested keys via dot notation (e.g. "mining.min_abs_ic").
    Returns the code default if DB is unavailable or the key is missing.
    """
    try:
        from backend.core.db import query
        rows = query("SELECT value FROM system_settings WHERE key = 'factor'")
        if rows:
            val = rows[0]["value"]
            if isinstance(val, str):
                val = json.loads(val)
            parts = key.split(".")
            cur = val
            for p in parts:
                if isinstance(cur, dict) and p in cur:
                    cur = cur[p]
                else:
                    return default
            return cur
    except Exception:
        pass
    return default


def get_factor_setting(key: str, default=None):
    """Public API for runtime re-reads (e.g. inside a request handler)."""
    return _get_factor_setting(key, default)


# ── Data Loading Limits ──
MAX_SYMBOLS_PER_POOL = _get_factor_setting("defaults.max_symbols_per_pool", 5000)
MAX_FACTORS_PER_QUERY = _get_factor_setting("defaults.max_factors_per_query", 50)
MAX_ANALYSIS_SYMBOLS = _get_factor_setting("defaults.max_analysis_symbols", 100)
DEFAULT_LOOKBACK_YEARS = _get_factor_setting("defaults.default_lookback_years", 2)
DEFAULT_FACTOR_LIMIT = _get_factor_setting("defaults.default_factor_limit", 200)

# ── Analysis Defaults ──
DEFAULT_STOCK_POOL = _get_factor_setting("defaults.default_stock_pool", "")
DEFAULT_FORWARD_PERIOD = _get_factor_setting("defaults.default_forward_period", 1)
DEFAULT_PERIODS = _get_factor_setting("defaults.default_periods", "1M,3M,6M,1Y")
DEFAULT_IC_BINS = _get_factor_setting("defaults.default_ic_bins", 12)
DEFAULT_IC_BIN_RANGE = _get_factor_setting("defaults.default_ic_bin_range", (-0.1, 0.1))
DEFAULT_N_GROUPS = _get_factor_setting("defaults.default_n_groups", 5)
DEFAULT_COMMUNITY_TOP_N = _get_factor_setting("defaults.default_community_top_n", 30)

# ── Portfolio Defaults ──
DEFAULT_INITIAL_CAPITAL = _get_factor_setting("portfolio.initial_capital", 1_000_000)
DEFAULT_TOP_N = _get_factor_setting("portfolio.top_n", 30)
DEFAULT_CASH_BUFFER = _get_factor_setting("portfolio.cash_buffer", 0.05)
DEFAULT_REBALANCE_FREQ = _get_factor_setting("portfolio.rebalance_freq", "daily")
DEFAULT_COMMISSION_RATE = _get_factor_setting("portfolio.commission_rate", 0.0003)
DEFAULT_STAMP_DUTY_RATE = _get_factor_setting("portfolio.stamp_duty_rate", 0.0005)
DEFAULT_SLIPPAGE_BPS = _get_factor_setting("portfolio.slippage_bps", 3.0)
DEFAULT_MARKET_IMPACT_COEFF = _get_factor_setting("portfolio.market_impact_coeff", 0.1)

# ── Risk Defaults ──
DEFAULT_MAX_DRAWDOWN_PCT = _get_factor_setting("risk.max_drawdown_pct", 0.15)
DEFAULT_MAX_SINGLE_WEIGHT = _get_factor_setting("risk.max_single_weight", 0.10)
DEFAULT_VAR_CONFIDENCE = _get_factor_setting("risk.var_confidence", 0.95)
DEFAULT_RISK_AVERSION = _get_factor_setting("risk.risk_aversion", 3.0)
DEFAULT_MAX_WEIGHT = _get_factor_setting("risk.max_weight", 0.5)

# ── Mining Defaults ──
DEFAULT_MIN_ABS_IC = _get_factor_setting("mining.min_abs_ic", 0.02)
DEFAULT_MIN_IR = _get_factor_setting("mining.min_ir", 0.3)
DEFAULT_MIN_SYMBOLS = _get_factor_setting("mining.min_symbols", 50)
DEFAULT_TRAIN_RATIO = _get_factor_setting("mining.train_ratio", 0.7)
DEFAULT_MAX_MINE_CANDIDATES = _get_factor_setting("mining.max_mine_candidates", 200)

# ── Walk-Forward Defaults ──
DEFAULT_WF_SCHEME = _get_factor_setting("walk_forward.scheme", "expanding")
DEFAULT_WF_TRAIN_MONTHS = _get_factor_setting("walk_forward.train_months", 12)
DEFAULT_WF_TEST_MONTHS = _get_factor_setting("walk_forward.test_months", 3)
DEFAULT_WF_EMBARGO_DAYS = _get_factor_setting("walk_forward.embargo_days", 5)

# ── Monitoring Defaults ──
DEFAULT_LOOKBACK_DAYS = _get_factor_setting("monitoring.lookback_days", 60)
DEFAULT_ALERT_THRESHOLD_WARNING = _get_factor_setting("monitoring.alert_threshold_warning", 0.5)
DEFAULT_ALERT_THRESHOLD_CRITICAL = _get_factor_setting("monitoring.alert_threshold_critical", 1.0)

# ── Fama-MacBeth Defaults ──
DEFAULT_WINSORIZE_PCT = _get_factor_setting("fama_macbeth.winsorize_pct", 1.0)
MAX_FACTORS_PER_REGRESSION = _get_factor_setting("fama_macbeth.max_factors_per_regression", 20)

# ── Multiple Testing Defaults ──
DEFAULT_MT_ALPHA = _get_factor_setting("multiple_testing.alpha", 0.05)
DEFAULT_MT_METHOD = _get_factor_setting("multiple_testing.method", "bh")

# ── Synthesis Defaults ──
DEFAULT_EVOLUTION_GENERATIONS = _get_factor_setting("synthesis.evolution_generations", 20)
DEFAULT_EVOLUTION_POPULATION = _get_factor_setting("synthesis.evolution_population", 50)
DEFAULT_MUTATION_RATE = _get_factor_setting("synthesis.mutation_rate", 0.1)
DEFAULT_CROSSOVER_RATE = _get_factor_setting("synthesis.crossover_rate", 0.7)

# ── Notification Limits ──
MAX_NOTIFICATIONS = _get_factor_setting("notifications.max_notifications", 200)
NOTIFICATION_POLL_INTERVAL = _get_factor_setting("notifications.poll_interval_seconds", 2)

# ── Thread Pool Sizes ──
COMPUTE_POOL_WORKERS = _get_factor_setting("compute_pool_workers", 2)
ANALYSIS_POOL_WORKERS = _get_factor_setting("analysis_pool_workers", 3)

# ── Cleanup Policies ──
COMPUTE_LOG_RETENTION_DAYS = _get_factor_setting("data_retention.compute_log_retention_days", 30)
ANALYSIS_JOB_RETENTION_DAYS = _get_factor_setting("data_retention.analysis_job_retention_days", 90)

# ── Feature Flags ──
ENABLE_INDUSTRY_NEUTRAL = _get_factor_setting("feature_flags.enable_industry_neutral", True)
ENABLE_GENETIC_PROGRAMMING = _get_factor_setting("feature_flags.enable_genetic_programming", True)
ENABLE_SSE_NOTIFICATIONS = _get_factor_setting("feature_flags.enable_sse_notifications", True)
