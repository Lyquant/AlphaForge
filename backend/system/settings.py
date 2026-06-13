"""System Settings API — centralized configuration management.

Provides GET/PUT for all module-level settings stored in the
`system_settings` table. Settings are grouped by section:
- data:   QMT URL, sync schedules, retention, data source routing
- factor: thread pools, analysis defaults, mining/portfolio/risk params, feature flags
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
    "qmt_url": "http://localhost:9000",
    "frequencies": {
        "daily":   {"auto_sync": True, "retention_days": 730},
        "minute":  {"auto_sync": True, "retention_days": 90},
        "tick":    {"auto_sync": False, "retention_days": 30},
    },
    "sources": {
        "daily_bars":  {"primary": "qmt", "fallbacks": ["akshare", "baostock"]},
        "minute_bars": {"primary": "qmt", "fallbacks": []},
        "fundamental": {"primary": "akshare", "fallbacks": ["baostock"]},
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
    "mining": {
        "min_abs_ic": 0.02,
        "min_ir": 0.3,
        "min_symbols": 50,
        "train_ratio": 0.7,
        "max_mine_candidates": 200,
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
        "enable_genetic_programming": True,
        "enable_sse_notifications": True,
    },
}

_DEFAULT_SYSTEM: dict[str, Any] = {
    "compute_job_timeout_seconds": 1800,
    "heartbeat_timeout_seconds": 120,
    "poll_error_max": 20,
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
    "system": _DEFAULT_SYSTEM,
}

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class FreqConfig(BaseModel):
    auto_sync: bool = True
    retention_days: int = 365

class SourceConfig(BaseModel):
    primary: str = "qmt"
    fallbacks: list[str] = Field(default_factory=list)

class DataSettings(BaseModel):
    qmt_url: str = "http://localhost:9000"
    frequencies: dict[str, FreqConfig] = Field(default_factory=lambda: {
        "daily": FreqConfig(retention_days=730, auto_sync=True),
        "minute": FreqConfig(retention_days=90, auto_sync=True),
        "tick": FreqConfig(retention_days=30, auto_sync=False),
    })
    sources: dict[str, SourceConfig] = Field(default_factory=lambda: {
        "daily_bars": SourceConfig(primary="qmt", fallbacks=["akshare", "baostock"]),
        "minute_bars": SourceConfig(primary="qmt", fallbacks=[]),
        "fundamental": SourceConfig(primary="akshare", fallbacks=["baostock"]),
    })

class FeatureFlags(BaseModel):
    enable_industry_neutral: bool = True
    enable_genetic_programming: bool = True
    enable_sse_notifications: bool = True

class FactorSettings(BaseModel):
    compute_pool_workers: int = Field(default=2, ge=1, le=8)
    analysis_pool_workers: int = Field(default=3, ge=1, le=8)
    compute_job_timeout_seconds: int = Field(default=1800, ge=60, le=7200)
    defaults: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["defaults"]))
    mining: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["mining"]))
    portfolio: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["portfolio"]))
    risk: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["risk"]))
    walk_forward: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["walk_forward"]))
    feature_flags: FeatureFlags = Field(default_factory=FeatureFlags)

class CleanupPolicies(BaseModel):
    compute_log_retention_days: int = 30
    analysis_job_retention_days: int = 90
    minute_data_retention_days: int = 90
    daily_data_retention_days: int = 3650

class SystemSettings(BaseModel):
    compute_job_timeout_seconds: int = Field(default=1800, ge=60, le=7200)
    heartbeat_timeout_seconds: int = Field(default=120, ge=30, le=600)
    poll_error_max: int = Field(default=20, ge=1, le=100)
    cleanup_policies: CleanupPolicies = Field(default_factory=CleanupPolicies)

class AllSettings(BaseModel):
    data: DataSettings
    factor: FactorSettings
    system: SystemSettings

class SettingsUpdate(BaseModel):
    data: DataSettings | None = None
    factor: FactorSettings | None = None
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
    """Return all settings sections (data + factor + system)."""
    return AllSettings(
        data=_get_section("data"),
        factor=_get_section("factor"),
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
    if body.data is not None:
        _save_section("data", body.data.model_dump())

    if body.factor is not None:
        f = body.factor.model_dump()
        # Convert nested dicts that Pydantic serialised
        _save_section("factor", f)

    if body.system is not None:
        _save_section("system", body.system.model_dump())

    logger.info("System settings updated: data=%s factor=%s system=%s",
                body.data is not None, body.factor is not None, body.system is not None)

    # Return fresh state (in case partial update)
    return AllSettings(
        data=_get_section("data"),
        factor=_get_section("factor"),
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
