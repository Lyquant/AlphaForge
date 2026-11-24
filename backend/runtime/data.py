"""Higher-timeframe alignment for ``ctx.security``.

The engine stores daily bars. Weekly and monthly requests are aggregated from
those bars and aligned to the daily index with no lookahead: a daily bar sees
the last *completed* higher-timeframe bar, never the developing one.
"""

from __future__ import annotations

import pandas as pd

AGGREGATIONS = {
    "open": "first",
    "high": "max",
    "low": "min",
    "close": "last",
    "volume": "sum",
    "amount": "sum",
}

RULES = {"1w": "W-FRI", "1M": "ME"}


class SecurityError(ValueError):
    """Raised when a higher-timeframe request cannot be served."""


def resample_frame(frame: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Aggregate an OHLCV frame to a weekly or monthly frame."""
    if timeframe == "1d":
        return frame
    rule = RULES.get(timeframe)
    if rule is None:
        raise SecurityError(
            f"timeframe '{timeframe}' is not available; supported: 1d, {', '.join(RULES)}"
        )
    columns = {name: AGGREGATIONS[name] for name in frame.columns if name in AGGREGATIONS}
    if "close" not in columns:
        raise SecurityError("the bar frame has no close column")
    aggregated = frame.resample(rule).agg(columns)
    return aggregated.dropna(subset=["close"])


def security_series(
    frame: pd.DataFrame,
    timeframe: str,
    field: str,
    *,
    lookahead: bool = False,
) -> list[float | None]:
    """One higher-timeframe field, aligned to the daily index."""
    if field not in frame.columns:
        raise SecurityError(f"unknown field '{field}'")
    if timeframe == "1d":
        values = frame[field].to_numpy(dtype=float)
    else:
        if lookahead:
            raise SecurityError("lookahead=True is not supported; request closed bars only")
        aggregated = resample_frame(frame, timeframe)
        aligned = aggregated[field].reindex(frame.index, method="ffill")
        values = aligned.to_numpy(dtype=float)
    return [None if value != value else float(value) for value in values]


def security_fields(
    frame: pd.DataFrame,
    timeframe: str,
    fields: tuple[str, ...] = ("open", "high", "low", "close", "volume"),
) -> dict[str, list[float | None]]:
    return {field: security_series(frame, timeframe, field) for field in fields}


__all__ = ["SecurityError", "resample_frame", "security_fields", "security_series"]
