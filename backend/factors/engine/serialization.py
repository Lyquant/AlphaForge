"""JSON-safe conversion for engine output."""

from __future__ import annotations

import math
from datetime import date, datetime

import numpy as np
import pandas as pd


def sanitize(obj):
    """Convert numpy/pandas scalars and non-finite floats to JSON-safe values."""
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        value = float(obj)
        return value if math.isfinite(value) else None
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp, datetime, date)):
        return pd.Timestamp(obj).isoformat()
    if isinstance(obj, np.ndarray):
        return [sanitize(v) for v in obj.tolist()]
    return obj


__all__ = ["sanitize"]
