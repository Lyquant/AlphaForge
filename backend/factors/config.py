"""Factor module settings helpers.

Values live in the system_settings table (key='factor'). Callers read them at
request time through get_factor_setting(), falling back to a code default when
the DB is unavailable or the key is missing.
"""

import json
import logging

logger = logging.getLogger(__name__)


def get_factor_setting(key: str, default=None):
    """Read a factor setting from DB, falling back to the given default.

    Navigates nested keys via dot notation (e.g. "monitoring.lookback_days").
    """
    try:
        from backend.core.db import query

        rows = query("SELECT value FROM system_settings WHERE key = 'factor'")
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
        pass
    return default
