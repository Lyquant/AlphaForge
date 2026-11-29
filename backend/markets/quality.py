"""Bar validation shared by every market writer.

Providers differ in units and calendars, but the stored row contract is the
same: positive OHLC, high/low bounds, non-negative volume/amount, a positive
adjustment factor, and (for daily bars) a UTC-midnight timestamp. Rows with no
prices at all are suspended/no-trade placeholders and are skipped.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import cast

import pandas as pd

logger = logging.getLogger(__name__)

PRICE_FIELDS = ("open", "high", "low", "close")
TOLERANCE = 1e-6


class BarValidationError(ValueError):
    pass


def _number(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result else None


def normalize_ts(interval: str, value) -> datetime:
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=UTC)
    elif isinstance(value, date):
        moment = datetime(value.year, value.month, value.day, tzinfo=UTC)
    else:
        parsed = pd.Timestamp(value)
        moment = parsed.to_pydatetime()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
    if interval == "1d":
        return datetime(moment.year, moment.month, moment.day, tzinfo=UTC)
    return moment


def prepare_rows(rows: list[dict], strict: bool = True) -> tuple[list[dict], int]:
    """Validate and normalize rows. Returns (accepted, skipped_empty).

    ``strict`` raises ``BarValidationError`` on the first structurally invalid
    row so a caller that must not write a partial series fails loudly. Market
    syncs pass ``strict=False``: one bad bar from an unofficial venue feed is
    dropped and logged rather than discarding a multi-year series.
    """
    accepted: list[dict] = []
    seen: dict[tuple, int] = {}
    skipped_empty = 0
    rejected: list[str] = []

    def reject(message: str) -> None:
        if strict:
            raise BarValidationError(message)
        rejected.append(message)

    for index, row in enumerate(rows):
        interval = str(row.get("interval") or "1d")
        prices = {name: _number(row.get(name)) for name in PRICE_FIELDS}
        if all(value is None for value in prices.values()):
            skipped_empty += 1
            continue
        key = (row.get("instrument_id"), interval, row.get("ts"))
        symbol = row.get("symbol") or row.get("instrument_id") or f"row {index}"

        # Close-only feeds (and manually inserted bars) are valid: the missing
        # OHLC fields collapse onto the close rather than inventing a range.
        if prices["close"] is not None:
            for name in ("open", "high", "low"):
                if prices[name] is None:
                    prices[name] = prices["close"]

        problem = ""
        for name, value in prices.items():
            if value is None or value <= 0:
                problem = f"{symbol} {row.get('ts')}: {name} must be positive"
                break

        if not problem:
            open_ = cast(float, prices["open"])
            high = cast(float, prices["high"])
            low = cast(float, prices["low"])
            close = cast(float, prices["close"])
            tolerance = max(TOLERANCE, abs(close) * TOLERANCE)
            if high < low - tolerance:
                problem = f"{symbol} {row.get('ts')}: high < low"
            elif high < max(open_, close) - tolerance:
                problem = f"{symbol} {row.get('ts')}: high below open/close"
            elif low > min(open_, close) + tolerance:
                problem = f"{symbol} {row.get('ts')}: low above open/close"

        volume = _number(row.get("volume"))
        amount = _number(row.get("amount"))
        if not problem and volume is not None and volume < 0:
            problem = f"{symbol} {row.get('ts')}: negative volume"
        if not problem and amount is not None and amount < 0:
            problem = f"{symbol} {row.get('ts')}: negative amount"
        raw_factor = _number(row.get("factor"))
        factor = 1.0 if raw_factor is None else raw_factor
        if not problem and factor <= 0:
            problem = f"{symbol} {row.get('ts')}: factor must be positive"
        pre_close = _number(row.get("pre_close"))
        if not problem and pre_close is not None and pre_close <= 0:
            problem = f"{symbol} {row.get('ts')}: pre_close must be positive"

        if problem:
            reject(problem)
            continue

        clean = dict(row)
        clean["interval"] = interval
        clean["ts"] = normalize_ts(interval, row.get("ts"))
        clean["factor"] = factor
        if key in seen:
            accepted[seen[key]] = clean
        else:
            seen[key] = len(accepted)
            accepted.append(clean)
    if rejected:
        preview = "; ".join(rejected[:5])
        logger.warning(
            "dropped %s invalid bar rows (first: %s)", len(rejected), preview
        )
    return accepted, skipped_empty


__all__ = ["BarValidationError", "normalize_ts", "prepare_rows"]
