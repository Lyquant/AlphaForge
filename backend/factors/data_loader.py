"""Shared data loading utilities for factor routes.

Extracted from routes_analysis.py to reduce code duplication:
- _build_forward_returns: load daily_bars and compute forward returns
- _get_factor_instruments: get limited instrument list for a factor
- _load_factors_pivot: load factor values and pivot
- _check_data_freshness: check if daily_bars data is recent enough
"""

import logging
from datetime import datetime, timedelta

import pandas as pd

logger = logging.getLogger(__name__)


def _check_data_freshness(
    symbols: list[str],
    max_age_days: int = 7,
) -> dict:
    """Check if daily bars data is recent enough for factor computation.

    Args:
        symbols: List of stock symbols to check
        max_age_days: Maximum acceptable age of latest data

    Returns:
        Dict with freshness info: {fresh, latest_date, age_days, symbol_count}
    """
    from backend.core.db import query

    if not symbols:
        return {"fresh": False, "latest_date": None, "age_days": None, "symbol_count": 0, "message": "No symbols"}

    rows = query(
        "SELECT MAX(date) as latest_date, COUNT(DISTINCT symbol) as cnt "
        "FROM daily_bars WHERE symbol = ANY(%s)",
        (symbols,),
    )
    if not rows or not rows[0]["latest_date"]:
        return {"fresh": False, "latest_date": None, "age_days": None, "symbol_count": 0, "message": "No daily bars data"}

    latest = rows[0]["latest_date"]
    if isinstance(latest, str):
        latest = datetime.strptime(latest, "%Y-%m-%d")
    age = (datetime.now() - latest).days

    return {
        "fresh": age <= max_age_days,
        "latest_date": str(latest.date()) if hasattr(latest, 'date') else str(latest),
        "age_days": age,
        "symbol_count": rows[0]["cnt"],
        "message": f"Data {age} days old ({rows[0]['cnt']} symbols)",
    }


def _build_forward_returns(
    symbols: list[str],
    start_date: str = "",
    end_date: str = "",
) -> pd.Series:
    """Load daily bars and compute forward returns.

    This pattern was duplicated 70+ times across routes files.

    Args:
        symbols: List of stock symbols
        start_date: Optional start date filter
        end_date: Optional end date filter

    Returns:
        Series with (date, symbol) index and forward_return values
    """
    from backend.core.db import query

    where = "WHERE symbol = ANY(%s)"
    params: list = [symbols]
    if start_date:
        where += " AND date >= %s"
        params.append(start_date)
    if end_date:
        where += " AND date <= %s"
        params.append(end_date)

    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars {where} ORDER BY symbol, date",
        tuple(params),
    )
    if not bar_rows:
        return pd.Series(dtype=float)

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    return bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]


def _get_factor_instruments(
    factor_name: str,
    limit: int = 100,
) -> list[str]:
    """Get top N instruments for a factor (for interactive analysis speed).

    Args:
        factor_name: Factor name
        limit: Max instruments to return (default 100)

    Returns:
        List of instrument symbols
    """
    from backend.core.db import query

    rows = query(
        "SELECT DISTINCT instrument FROM factor_values "
        "WHERE factor_name = %s ORDER BY instrument LIMIT %s",
        (factor_name, limit),
    )
    return [r["instrument"] for r in (rows or [])]


def _load_factors_pivot(
    factor_names: list[str],
    instruments: list[str] = None,
    start_date: str = "",
    end_date: str = "",
) -> pd.DataFrame:
    """Load factor values and pivot to (date, instrument) x factor_name format.

    Args:
        factor_names: List of factor names
        instruments: Optional instrument filter (defaults to first factor's instruments)
        start_date: Optional start date
        end_date: Optional end date

    Returns:
        Pivoted DataFrame
    """
    from backend.core.db import query

    if not instruments:
        instruments = _get_factor_instruments(factor_names[0])

    where = "WHERE factor_name = ANY(%s) AND instrument = ANY(%s)"
    params: list = [factor_names, instruments]
    if start_date:
        where += " AND date >= %s"
        params.append(start_date)
    if end_date:
        where += " AND date <= %s"
        params.append(end_date)

    rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values {where}",
        tuple(params),
    )
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    return df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")


def _resolve_stock_pool_symbols(stock_pool: str) -> list[str]:
    """Resolve stock pool name to symbol list.

    Args:
        stock_pool: Pool name or ID

    Returns:
        List of symbols (empty if pool not found)
    """
    from backend.core.db import query
    import json

    if not stock_pool:
        return []

    rows = query(
        "SELECT symbols FROM stock_pools WHERE id = %s OR name = %s",
        (stock_pool, stock_pool),
    )
    if not rows:
        return []

    syms = rows[0]["symbols"]
    if isinstance(syms, str):
        try:
            syms = json.loads(syms)
        except Exception:
            return []
    if isinstance(syms, list):
        return syms
    return []


def _get_fresh_symbols(
    factor_name: str,
    limit: int = 100,
    max_data_age_days: int = 7,
) -> tuple[list[str], dict]:
    """Get instruments for a factor with freshness check.

    Args:
        factor_name: Factor name
        limit: Max instruments to return
        max_data_age_days: Max acceptable age of daily bars

    Returns:
        (instruments, freshness_info)
    """
    instruments = _get_factor_instruments(factor_name, limit)
    freshness = _check_data_freshness(instruments, max_data_age_days)
    return instruments, freshness
