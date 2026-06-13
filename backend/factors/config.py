"""Factor module configuration constants.

Extracted from hardcoded values across routes_*.py files.
All values support DB override via the system_settings table
(key='factor'), falling back to these code defaults.
"""

# ── DB settings accessor ──────────────────────────────────────────

def _get_factor_setting(key: str, default=None):
    """Read a factor setting from DB, falling back to code default."""
    try:
        from backend.core.db import query
        rows = query("SELECT value FROM system_settings WHERE key = 'factor'")
        if rows:
            import json
            val = rows[0]["value"]
            if isinstance(val, str):
                val = json.loads(val)
            # Navigate nested key (e.g. "defaults.max_symbols_per_pool")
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


# ── Data Loading Limits ──
MAX_SYMBOLS_PER_POOL = 5000
MAX_FACTORS_PER_QUERY = 50
MAX_ANALYSIS_SYMBOLS = 100  # Limit instruments for interactive analysis
DEFAULT_LOOKBACK_YEARS = 2
DEFAULT_FACTOR_LIMIT = 200

# ── Analysis Defaults ──
DEFAULT_STOCK_POOL = ""
DEFAULT_FORWARD_PERIOD = 1
DEFAULT_PERIODS = "1M,3M,6M,1Y"
DEFAULT_IC_BINS = 12
DEFAULT_IC_BIN_RANGE = (-0.1, 0.1)
DEFAULT_N_GROUPS = 5
DEFAULT_COMMUNITY_TOP_N = 30

# ── Portfolio Defaults ──
DEFAULT_INITIAL_CAPITAL = 1_000_000
DEFAULT_TOP_N = 30
DEFAULT_CASH_BUFFER = 0.05  # 5% cash buffer
DEFAULT_REBALANCE_FREQ = "daily"
DEFAULT_COMMISSION_RATE = 0.0003
DEFAULT_STAMP_DUTY_RATE = 0.0005
DEFAULT_SLIPPAGE_BPS = 3.0
DEFAULT_MARKET_IMPACT_COEFF = 0.1

# ── Risk Defaults ──
DEFAULT_MAX_DRAWDOWN_PCT = 0.15
DEFAULT_MAX_SINGLE_WEIGHT = 0.10
DEFAULT_VAR_CONFIDENCE = 0.95
DEFAULT_RISK_AVERSION = 3.0
DEFAULT_MAX_WEIGHT = 0.5

# ── Mining Defaults ──
DEFAULT_MIN_ABS_IC = 0.02
DEFAULT_MIN_IR = 0.3
DEFAULT_MIN_SYMBOLS = 50
DEFAULT_TRAIN_RATIO = 0.7
DEFAULT_MAX_MINE_CANDIDATES = 200

# ── Walk-Forward Defaults ──
DEFAULT_WF_SCHEME = "expanding"
DEFAULT_WF_TRAIN_MONTHS = 12
DEFAULT_WF_TEST_MONTHS = 3
DEFAULT_WF_EMBARGO_DAYS = 5

# ── Monitoring Defaults ──
DEFAULT_LOOKBACK_DAYS = 60
DEFAULT_ALERT_THRESHOLD_WARNING = 0.5  # 50% IC drift
DEFAULT_ALERT_THRESHOLD_CRITICAL = 1.0  # 100% IC drift

# ── Fama-MacBeth Defaults ──
DEFAULT_WINSORIZE_PCT = 1.0
MAX_FACTORS_PER_REGRESSION = 20

# ── Multiple Testing Defaults ──
DEFAULT_MT_ALPHA = 0.05
DEFAULT_MT_METHOD = "bh"  # benjamini-hochberg

# ── Synthesis Defaults ──
DEFAULT_EVOLUTION_GENERATIONS = 20
DEFAULT_EVOLUTION_POPULATION = 50
DEFAULT_MUTATION_RATE = 0.1
DEFAULT_CROSSOVER_RATE = 0.7

# ── Notification Limits ──
MAX_NOTIFICATIONS = 200
NOTIFICATION_POLL_INTERVAL = 2  # seconds for SSE

# ── Thread Pool Sizes ──
COMPUTE_POOL_WORKERS = 2
ANALYSIS_POOL_WORKERS = 3

# ── Cleanup Policies ──
COMPUTE_LOG_RETENTION_DAYS = 30
ANALYSIS_JOB_RETENTION_DAYS = 90

# ── Feature Flags ──
ENABLE_INDUSTRY_NEUTRAL = True
ENABLE_GENETIC_PROGRAMMING = True
ENABLE_SSE_NOTIFICATIONS = True
