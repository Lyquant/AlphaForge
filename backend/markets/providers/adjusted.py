"""Intraday Eastmoney bars adjusted with the market's daily factor chain.

Kept outside ``eastmoney.py`` so the client stays a pure, DB-free HTTP adapter.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, timedelta

import pandas as pd

from backend.core.db import query
from backend.core.market_db import market_query
from backend.markets import spec
from backend.markets.providers import eastmoney


def daily_factors(market: str, symbol: str, start: date, end: date) -> dict[date, float]:
    key = spec.get_market(market).key
    if key == "cn_a":
        rows = market_query(
            "SELECT trade_date, factor FROM public.daily_bar "
            "WHERE ts_code=%s AND factor IS NOT NULL AND factor > 0 "
            "AND trade_date BETWEEN %s AND %s ORDER BY trade_date",
            (symbol, start, end),
        )
    else:
        rows = query(
            "SELECT (b.ts AT TIME ZONE 'UTC')::date AS trade_date, b.factor "
            "FROM market_bars b JOIN market_instruments i ON i.instrument_id = b.instrument_id "
            "WHERE i.market=%s AND i.symbol=%s AND b.interval='1d' AND b.factor > 0 "
            "AND b.ts >= %s::date AND b.ts < (%s::date + 1) ORDER BY b.ts",
            (key, symbol, start, end),
        )
    return {
        row["trade_date"]: float(row["factor"])
        for row in rows
        if row.get("trade_date") and row.get("factor")
    }


def fetch_eastmoney_intraday(
    market: str,
    symbol: str,
    secid: str,
    interval: str,
    start: date,
    end: date,
    factor_fn=None,
):
    """Raw intraday bars adjusted with the daily factor chain of that market."""
    raw = eastmoney.fetch_intraday(secid, start, end, interval, market)
    if raw.empty:
        raise eastmoney.ProviderError(f"eastmoney returned no {interval} bars for {symbol}")
    fetch_factors = factor_fn or daily_factors
    factors = fetch_factors(
        market, symbol, raw["trade_date"].min() - timedelta(days=10), raw["trade_date"].max()
    )
    days = sorted(factors)

    def factor_for(day: date) -> float:
        if not days:
            return 1.0
        position = bisect_right(days, day) - 1
        return factors[days[position if position >= 0 else 0]]

    factor = raw["trade_date"].map(factor_for)
    frame = pd.DataFrame(index=raw.index)
    frame["factor"] = factor
    for column in ("open", "high", "low", "close"):
        frame[column] = raw[column]
        frame[f"adj_{column}"] = raw[column] * factor
    frame["adjusted_close"] = raw["close"] * factor
    frame["volume"] = raw["volume"]
    frame["amount"] = raw["amount"] * factor
    frame["pre_close"] = frame["adjusted_close"].shift(1)
    frame["pct_chg"] = (frame["adjusted_close"] / frame["pre_close"] - 1.0) * 100.0
    return frame


__all__ = ["daily_factors", "fetch_eastmoney_intraday"]
