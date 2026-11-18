"""Runtime settings for the data module.

Values live in the `system_settings` table under the `data` key, with code
defaults as fallback (same pattern as `factors/config.py`). Secrets never
live here — tokens stay in the environment.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

DEFAULTS: dict = {
    "providers": {
        "primary": "baostock",
        "fallback": "tushare",
        "enabled": ["baostock", "tushare"],
    },
    "schedule": {
        "enabled": True,
        "time": "18:20",
        "max_concurrency": 1,
    },
    "sync": {
        "lookback_days": 30,
        "batch_size": 200,
        "overlap_days": 30,
        "datasets": ["daily", "adj_factor", "daily_basic", "trade_cal", "stock_basic",
                     "namechange", "index_daily"],
    },
    "market": {
        "benchmark": "000300.SH",
        "universes": ["all", "stocks", "csi300"],
    },
}


def get_data_setting(key: str, default=None):
    """Read a data setting by dot path, falling back to the code default."""
    try:
        from backend.core.db import query

        rows = query("SELECT value FROM system_settings WHERE key = 'data'")
        if rows:
            value = rows[0]["value"]
            if isinstance(value, str):
                value = json.loads(value)
            current = value
            for part in key.split("."):
                if isinstance(current, dict) and part in current:
                    current = current[part]
                else:
                    return default
            return current
    except Exception:
        logger.debug("data settings unavailable, using default for %s", key)
    return default


__all__ = ["DEFAULTS", "get_data_setting"]
