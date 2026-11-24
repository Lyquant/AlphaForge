"""System Settings API — centralized configuration management.

Provides GET/PUT for the platform-wide settings stored in the
`system_settings` table. Sections:
- factor: defaults, monitoring, notifications
- system: cleanup policies

All settings merge DB-stored values with code defaults as fallback.
"""

from __future__ import annotations

import json
import logging
import os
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
    "defaults": {
        "max_symbols_per_pool": 5000,
        "max_factors_per_query": 50,
        "default_lookback_years": 2,
        "default_factor_limit": 200,
        "default_stock_pool": "",
        "default_forward_period": 1,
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
    "cleanup_policies": {
        "minute_data_retention_days": 90,
        "daily_data_retention_days": 3650,
    },
}

_DEFAULT_DATA: dict[str, Any] = {
    "providers": {
        "primary": "baostock",
        "fallback": "tushare",
        "enabled": ["baostock", "tushare"],
    },
    "schedule": {"enabled": True, "time": "18:20", "max_concurrency": 1},
    "sync": {
        "datasets": ["daily", "adj_factor", "daily_basic", "trade_cal", "stock_basic",
                     "namechange", "index_daily"],
        "lookback_days": 30,
        "batch_size": 200,
        "overlap_days": 30,
    },
    "market": {
        "benchmark": "000300.SH",
        "universes": ["all", "stocks", "csi300"],
    },
}

_DEFAULT_RUNTIME: dict[str, Any] = {
    "scripts": {
        "max_concurrency": int(os.getenv("SCRIPT_MAX_CONCURRENCY", "6")),
        "queue_timeout_seconds": float(os.getenv("SCRIPT_QUEUE_TIMEOUT", "15")),
        "indicator_timeout_seconds": 10,
        "strategy_timeout_seconds": 30,
        "cpu_seconds": 5,
        "memory_mb": 1024,
        "max_points": 20000,
    },
}

_DEFAULTS = {
    "factor": _DEFAULT_FACTOR,
    "system": _DEFAULT_SYSTEM,
    "data": _DEFAULT_DATA,
    "runtime": _DEFAULT_RUNTIME,
}

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class FeatureFlags(BaseModel):
    enable_industry_neutral: bool = True
    enable_sse_notifications: bool = True


class FactorSettings(BaseModel):
    defaults: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["defaults"]))
    feature_flags: FeatureFlags = Field(default_factory=FeatureFlags)
    monitoring: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_FACTOR["monitoring"]))
    multiple_testing: dict[str, Any] = Field(
        default_factory=lambda: dict(_DEFAULT_FACTOR["multiple_testing"])
    )
    notifications: dict[str, Any] = Field(
        default_factory=lambda: dict(_DEFAULT_FACTOR["notifications"])
    )


class CleanupPolicies(BaseModel):
    minute_data_retention_days: int = 90
    daily_data_retention_days: int = 3650


class SystemSettings(BaseModel):
    cleanup_policies: CleanupPolicies = Field(default_factory=CleanupPolicies)


class AllSettings(BaseModel):
    factor: FactorSettings
    system: SystemSettings
    data: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_DATA))
    runtime: dict[str, Any] = Field(default_factory=lambda: dict(_DEFAULT_RUNTIME))


class SettingsUpdate(BaseModel):
    factor: FactorSettings | None = None
    system: SystemSettings | None = None
    data: dict[str, Any] | None = None
    runtime: dict[str, Any] | None = None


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
        (key, value, _ts()),
    )


def runtime_config() -> dict[str, Any]:
    """The merged runtime section, for startup configuration."""
    return _get_section("runtime")


def apply_runtime_settings() -> dict[str, Any]:
    """Push the stored runtime settings into the sandbox."""
    section = _get_section("runtime")
    try:
        from backend.runtime import sandbox

        sandbox.configure_from_settings(section)
    except Exception as exc:
        logger.warning("Could not apply runtime settings: %s", exc)
    return section


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("", response_model=AllSettings)
async def get_settings():
    """Return all settings sections."""
    return AllSettings(
        factor=FactorSettings(**_get_section("factor")),
        system=SystemSettings(**_get_section("system")),
        data=_get_section("data"),
        runtime=_get_section("runtime"),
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
    if body.data is not None:
        _save_section("data", body.data)

    logger.info("System settings updated: %s", {k: v for k, v in updated.items() if v})

    return AllSettings(
        factor=FactorSettings(**_get_section("factor")),
        system=SystemSettings(**_get_section("system")),
        data=_get_section("data"),
        runtime=_get_section("runtime"),
    )


@router.put("/{section}")
async def update_section(section: str, body: dict):
    """Update a single settings section with a raw JSON body."""
    if section not in _DEFAULTS:
        raise HTTPException(status_code=404, detail=f"Unknown section: {section}")
    merged = _deep_merge(_DEFAULTS[section], body)
    _save_section(section, merged)
    if section == "runtime":
        apply_runtime_settings()
    logger.info("Settings section '%s' updated", section)
    return merged
