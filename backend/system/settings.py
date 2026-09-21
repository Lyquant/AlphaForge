"""System Settings API — centralized configuration management.

Provides GET/PUT for all module-level settings stored in the
`system_settings` table. Settings are grouped by section:
- data:   sync schedules, retention, data source routing
- factor: thread pools, analysis defaults, portfolio/risk params, feature flags
- system: timeouts, cleanup policies

All settings merge DB-stored values with code defaults as fallback.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.db import execute, query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/system/settings", tags=["system-settings"])

# ---------------------------------------------------------------------------
# Code defaults (fallback when DB row is missing)
# ---------------------------------------------------------------------------

_DEFAULT_DATA: dict[str, Any] = {
    "stock_pool": "沪深A股",     # Default stock pool for data sync
    "frequencies": {
        "daily":   {"auto_sync": True, "retention_days": 730},
        "minute":  {"auto_sync": True, "retention_days": 90},
        "tick":    {"auto_sync": False, "retention_days": 30},
    },
    "sources": {
        "daily_bars":  {"primary": "baostock", "fallbacks": ["akshare"]},
        "fundamental": {"primary": "akshare", "fallbacks": ["baostock"]},
        "stock_info":  {"primary": "baostock", "fallbacks": ["akshare"]},
    },
    "validation": {
        "enabled": True,
        "source": "tushare",
        "sample_pct": 0.1,            # Fraction of symbols cross-checked per sync
        "sample_max_symbols": 20,     # Hard cap to stay inside TuShare rate limits
        "close_tolerance": 1e-3,      # Relative tolerance for close price
        "volume_tolerance": 1e-3,     # Relative tolerance for volume
    },
    "schedule": {
        "sync_time_utc": "08:00",   # 16:00 CST = 08:00 UTC
        "sync_on_weekend": False,
        "sync_on_startup": True,    # Run sync once on startup
    },
    "sync_limits": {
        "batch_size": 50,           # Symbols per batch
        "request_delay_seconds": 0.1,  # Delay between requests
        "max_concurrent_requests": 5,  # Max parallel HTTP requests
        "http_timeout_seconds": 30,    # Per-request timeout
    },
}

_DEFAULT_FACTOR: dict[str, Any] = {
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
        "default_community_top_n": 30,
    },
    "portfolio": {
        "initial_capital": 1_000_000,
        "top_n": 30,
        "cash_buffer": 0.05,
        "rebalance_freq": "daily",
        "commission_rate": 0.0003,
        "stamp_duty_rate": 0.0005,
        "slippage_bps": 3.0,
        "market_impact_coeff": 0.1,
    },
    "risk": {
        "max_drawdown_pct": 0.15,
        "max_single_weight": 0.10,
        "var_confidence": 0.95,
        "risk_aversion": 3.0,
        "max_weight": 0.5,
    },
    "walk_forward": {
        "scheme": "expanding",
        "train_months": 12,
        "test_months": 3,
        "embargo_days": 5,
    },
    "feature_flags": {
        "enable_industry_neutral": True,
        "enable_sse_notifications": True,
    },
    "data_retention": {
        "factor_values_years": 2,
        "factor_ic_timeseries_years": 1,
        "factor_compression_months": 6,
        "live_factor_ic_days": 30,
        "factor_monitoring_log_days": 30,
        "factor_alerts_days": 90,
    },
    "monitoring": {
        "lookback_days": 60,
        "alert_threshold_warning": 0.5,
        "alert_threshold_critical": 1.0,
    },
    "fama_macbeth": {
        "winsorize_pct": 1.0,
        "max_factors_per_regression": 20,
    },
    "multiple_testing": {
        "alpha": 0.05,
        "method": "bh",
    },
    "synthesis": {
        "evolution_generations": 20,
        "evolution_population": 50,
        "mutation_rate": 0.1,
        "crossover_rate": 0.7,
    },
    "notifications": {
        "max_notifications": 200,
        "poll_interval_seconds": 2,
    },
}

_DEFAULT_BACKTEST: dict[str, Any] = {
    "initial_capital": 1_000_000.0,
    "cost": {
        "commission_rate": 0.00025,
        "commission_min": 5.0,
        "stamp_duty_rate": 0.0005,
        "transfer_fee_rate": 0.00001,
        "slippage_rate": 0.001,
    },
    "engine": {
        "top_n": 30,
        "benchmark": "000300",
    },
}

_DEFAULT_AUTH: dict[str, Any] = {
    "token_expiry_hours": 24,
    "token_expiry_remember_days": 7,
    "rate_limit_max": 10,
    "rate_limit_window_seconds": 60,
    "bcrypt_rounds": 12,
}

_DEFAULT_SYSTEM: dict[str, Any] = {
    "compute_job_timeout_seconds": 1800,
    "cleanup_policies": {
        "compute_log_retention_days": 30,
        "analysis_job_retention_days": 90,
        "minute_data_retention_days": 90,
        "daily_data_retention_days": 3650,
    },
}

_DEFAULTS = {
    "data": _DEFAULT_DATA,
    "factor": _DEFAULT_FACTOR,
    "backtest": _DEFAULT_BACKTEST,
    "auth": _DEFAULT_AUTH,
    "system": _DEFAULT_SYSTEM,
}

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class FreqConfig(BaseModel):
    auto_sync: bool = True
    retention_days: int = 365

class SourceConfig(BaseModel):
    primary: str = "baostock"
    fallbacks: list[str] = Field(default_factory=list)

class ValidationSettings(BaseModel):
    enabled: bool = True
    source: str = "tushare"
    sample_pct: float = Field(default=0.1, ge=0, le=1)
    sample_max_symbols: int = Field(default=20, ge=0, le=500)
    close_tolerance: float = Field(default=1e-3, ge=0, le=1)
    volume_tolerance: float = Field(default=1e-3, ge=0, le=1)

class SyncLimits(BaseModel):
    batch_size: int = Field(default=50, ge=1, le=500)
    request_delay_seconds: float = Field(default=0.1, ge=0, le=10)
    max_concurrent_requests: int = Field(default=5, ge=1, le=50)
    http_timeout_seconds: int = Field(default=30, ge=5, le=120)

class DataSettings(BaseModel):
    stock_pool: str = "沪深A股"
    frequencies: dict[str, FreqConfig] = Field(default_factory=lambda: {
        "daily": FreqConfig(retention_days=730, auto_sync=True),
        "minute": FreqConfig(retention_days=90, auto_sync=True),
        "tick": FreqConfig(retention_days=30, auto_sync=False),
    })
    sources: dict[str, SourceConfig] = Field(default_factory=lambda: {
        "daily_bars": SourceConfig(primary="baostock", fallbacks=["akshare"]),
        "fundamental": SourceConfig(primary="akshare", fallbacks=["baostock"]),
        "stock_info": SourceConfig(primary="baostock", fallbacks=["akshare"]),
    })
    validation: ValidationSettings = Field(default_factory=ValidationSettings)
    schedule: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_DATA["schedule"]))
    sync_limits: SyncLimits = Field(default_factory=SyncLimits)

class FeatureFlags(BaseModel):
    enable_industry_neutral: bool = True
    enable_sse_notifications: bool = True

class FactorSettings(BaseModel):
    compute_pool_workers: int = Field(default=2, ge=1, le=8)
    analysis_pool_workers: int = Field(default=3, ge=1, le=8)
    compute_job_timeout_seconds: int = Field(default=1800, ge=60, le=7200)
    defaults: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["defaults"]))
    portfolio: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["portfolio"]))
    risk: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["risk"]))
    walk_forward: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["walk_forward"]))
    feature_flags: FeatureFlags = Field(default_factory=FeatureFlags)
    data_retention: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["data_retention"]))
    monitoring: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["monitoring"]))
    fama_macbeth: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["fama_macbeth"]))
    multiple_testing: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["multiple_testing"]))
    synthesis: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["synthesis"]))
    notifications: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["notifications"]))

class CostSettings(BaseModel):
    commission_rate: float = Field(default=0.00025, ge=0, le=0.01)
    commission_min: float = Field(default=5.0, ge=0)
    stamp_duty_rate: float = Field(default=0.0005, ge=0, le=0.01)
    transfer_fee_rate: float = Field(default=0.00001, ge=0, le=0.001)
    slippage_rate: float = Field(default=0.001, ge=0, le=0.05)

class EngineSettings(BaseModel):
    top_n: int = Field(default=30, ge=1, le=200)
    benchmark: str = "000300"

class BacktestSettings(BaseModel):
    initial_capital: float = Field(default=1_000_000.0, ge=10000)
    cost: CostSettings = Field(default_factory=CostSettings)
    engine: EngineSettings = Field(default_factory=EngineSettings)

class AuthSettings(BaseModel):
    token_expiry_hours: int = Field(default=24, ge=1, le=168)
    token_expiry_remember_days: int = Field(default=7, ge=1, le=30)
    rate_limit_max: int = Field(default=10, ge=1, le=100)
    rate_limit_window_seconds: int = Field(default=60, ge=10, le=600)
    bcrypt_rounds: int = Field(default=12, ge=4, le=16)

class CleanupPolicies(BaseModel):
    compute_log_retention_days: int = 30
    analysis_job_retention_days: int = 90
    minute_data_retention_days: int = 90
    daily_data_retention_days: int = 3650

class SystemSettings(BaseModel):
    compute_job_timeout_seconds: int = Field(default=1800, ge=60, le=7200)
    cleanup_policies: CleanupPolicies = Field(default_factory=CleanupPolicies)

class AllSettings(BaseModel):
    data: DataSettings
    factor: FactorSettings
    backtest: BacktestSettings
    auth: AuthSettings
    system: SystemSettings

class SettingsUpdate(BaseModel):
    data: DataSettings | None = None
    factor: FactorSettings | None = None
    backtest: BacktestSettings | None = None
    auth: AuthSettings | None = None
    system: SystemSettings | None = None

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ts():
    return datetime.now(UTC)


def _get_section(key: str) -> dict:
    """Read a section from DB, falling back to code defaults."""
    rows = query("SELECT value FROM system_settings WHERE key = %s", (key,))
    if not rows:
        return dict(_DEFAULTS[key])
    val = rows[0]["value"]
    if isinstance(val, str):
        val = json.loads(val)
    # Deep-merge defaults for missing keys
    default = _DEFAULTS[key]
    result = _deep_merge(default, val)
    return result


def get_factor_retention() -> dict:
    """Return factor data retention settings."""
    factor = _get_section("factor")
    return factor.get("data_retention", dict(_DEFAULT_FACTOR["data_retention"]))


def get_backtest_settings() -> dict:
    """Return backtest settings."""
    return _get_section("backtest")


def get_auth_settings() -> dict:
    """Return auth settings."""
    return _get_section("auth")


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base (base values as fallback)."""
    result = dict(base)
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def _save_section(key: str, value: dict) -> None:
    """Persist a section to the system_settings table."""
    execute(
        "INSERT INTO system_settings (key, value, updated_at) "
        "VALUES (%s, %s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at",
        (key, json.dumps(value), _ts()),
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("", response_model=AllSettings)
async def get_settings():
    """Return all settings sections."""
    return AllSettings(
        data=_get_section("data"),
        factor=_get_section("factor"),
        backtest=_get_section("backtest"),
        auth=_get_section("auth"),
        system=_get_section("system"),
    )


@router.get("/{section}")
async def get_section(section: str):
    """Return a single settings section."""
    if section not in _DEFAULTS:
        raise HTTPException(status_code=404, detail=f"Unknown section: {section}")
    return _get_section(section)


@router.put("", response_model=AllSettings)
async def update_settings(body: SettingsUpdate):
    """Update one or more settings sections. Only provided sections are modified."""
    updated = {
        "data": body.data is not None,
        "factor": body.factor is not None,
        "backtest": body.backtest is not None,
        "auth": body.auth is not None,
        "system": body.system is not None,
    }
    if body.data is not None:
        _save_section("data", body.data.model_dump())
    if body.factor is not None:
        _save_section("factor", body.factor.model_dump())
    if body.backtest is not None:
        _save_section("backtest", body.backtest.model_dump())
    if body.auth is not None:
        _save_section("auth", body.auth.model_dump())
    if body.system is not None:
        _save_section("system", body.system.model_dump())

    logger.info("System settings updated: %s", {k: v for k, v in updated.items() if v})

    # Return fresh state
    return AllSettings(
        data=_get_section("data"),
        factor=_get_section("factor"),
        backtest=_get_section("backtest"),
        auth=_get_section("auth"),
        system=_get_section("system"),
    )


@router.put("/{section}")
async def update_section(section: str, body: dict):
    """Update a single settings section with a raw JSON body."""
    if section not in _DEFAULTS:
        raise HTTPException(status_code=404, detail=f"Unknown section: {section}")
    # Validate against code defaults structure
    merged = _deep_merge(_DEFAULTS[section], body)
    _save_section(section, merged)
    logger.info("Settings section '%s' updated", section)
    return merged
