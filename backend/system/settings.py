"""System Settings API — centralized configuration management.

Provides GET/PUT for the platform-wide settings stored in the
`system_settings` table. Sections:
- factor: compute pool, analysis defaults, monitoring, notifications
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
    "feature_flags": {
        "enable_industry_neutral": True,
        "enable_sse_notifications": True,
    },
    "monitoring": {
        "lookback_days": 60,
        "alert_threshold_warning": 0.5,
        "alert_threshold_critical": 1.0,
    },
    "multiple_testing": {
        "alpha": 0.05,
        "method": "bh",
    },
    "notifications": {
        "max_notifications": 200,
        "poll_interval_seconds": 2,
    },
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
    "factor": _DEFAULT_FACTOR,
    "system": _DEFAULT_SYSTEM,
}

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class FeatureFlags(BaseModel):
    enable_industry_neutral: bool = True
    enable_sse_notifications: bool = True


class FactorSettings(BaseModel):
    compute_pool_workers: int = Field(default=2, ge=1, le=8)
    analysis_pool_workers: int = Field(default=3, ge=1, le=8)
    compute_job_timeout_seconds: int = Field(default=1800, ge=60, le=7200)
    defaults: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["defaults"]))
    feature_flags: FeatureFlags = Field(default_factory=FeatureFlags)
    monitoring: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["monitoring"]))
    multiple_testing: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["multiple_testing"]))
    notifications: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["notifications"]))


class CleanupPolicies(BaseModel):
    compute_log_retention_days: int = 30
    analysis_job_retention_days: int = 90
    minute_data_retention_days: int = 90
    daily_data_retention_days: int = 3650


class SystemSettings(BaseModel):
    compute_job_timeout_seconds: int = Field(default=1800, ge=60, le=7200)
    cleanup_policies: CleanupPolicies = Field(default_factory=CleanupPolicies)


class AllSettings(BaseModel):
    factor: FactorSettings
    system: SystemSettings


class SettingsUpdate(BaseModel):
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
    """Return all settings sections."""
    return AllSettings(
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
    updated = {
        "factor": body.factor is not None,
        "system": body.system is not None,
    }
    if body.factor is not None:
        _save_section("factor", body.factor.model_dump())
    if body.system is not None:
        _save_section("system", body.system.model_dump())

    logger.info("System settings updated: %s", {k: v for k, v in updated.items() if v})

    return AllSettings(
        factor=_get_section("factor"),
        system=_get_section("system"),
    )


@router.put("/{section}")
async def update_section(section: str, body: dict):
    """Update a single settings section with a raw JSON body."""
    if section not in _DEFAULTS:
        raise HTTPException(status_code=404, detail=f"Unknown section: {section}")
    merged = _deep_merge(_DEFAULTS[section], body)
    _save_section(section, merged)
    logger.info("Settings section '%s' updated", section)
    return merged
