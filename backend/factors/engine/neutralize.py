"""Cross-sectional industry / size neutralisation for factor analysis.

The transformed panel is an analysis view: it regresses each date's factor
values on industry dummies and/or log market cap and returns the residuals.
Stored IC metrics are not rewritten, so the UI must label a neutralised report
as a research view.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from backend.core.market_db import market_query
from backend.factors.engine.errors import MarketDataError
from backend.factors.engine.panel import Panel
from backend.markets import sectors

logger = logging.getLogger(__name__)

MODES = ("none", "industry", "size", "both")
_MIN_CROSS_SECTION = 10


def normalize_mode(mode: str | None) -> str:
    value = str(mode or "none").strip().lower()
    if value not in MODES:
        raise ValueError(f"neutralize must be one of {list(MODES)}")
    return value


def _industry_map(symbols: list[str]) -> dict[str, str]:
    try:
        mapping = sectors.industry_map("cn_a")
    except Exception as exc:  # noqa: BLE001 - report data unavailability plainly
        raise MarketDataError(f"industry data is unavailable: {exc}") from exc
    if not mapping:
        raise MarketDataError(
            "industry neutralisation needs stock_basic.industry, which is not available"
        )
    return {symbol: mapping.get(symbol) or "unknown" for symbol in symbols}


def _share_column() -> str | None:
    rows = market_query(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'stock_basic' "
        "AND column_name IN ('total_share', 'float_share')"
    )
    names = {row["column_name"] for row in rows}
    if "total_share" in names:
        return "total_share"
    if "float_share" in names:
        return "float_share"
    return None


def _size_panel(panel: Panel) -> pd.DataFrame | None:
    """Point-in-time market cap when daily_basic has it, else shares × raw close."""
    symbols = list(panel.columns)
    start = panel.analysis_start.date()
    end = panel.analysis_end.date()
    try:
        rows = market_query(
            "SELECT ts_code, trade_date, total_mv FROM public.daily_basic "
            "WHERE total_mv IS NOT NULL AND trade_date BETWEEN %s AND %s",
            (start, end),
        )
    except Exception:  # noqa: BLE001 - daily_basic is optional
        rows = []
    if rows:
        frame = pd.DataFrame(rows)
        frame["trade_date"] = pd.to_datetime(frame["trade_date"])
        wide = frame.pivot_table(
            index="trade_date", columns="ts_code", values="total_mv", aggfunc="last"
        )
        wide = wide.reindex(columns=symbols).sort_index()
        # Daily caps forward-fill onto intraday bar timestamps.
        return wide.reindex(index=panel.index, method="ffill")

    column = _share_column()
    if not column:
        return None
    shares_rows = market_query(
        f"SELECT ts_code, {column} AS shares FROM public.stock_basic "
        f"WHERE {column} IS NOT NULL"
    )
    shares = {
        str(row["ts_code"]): float(row["shares"])
        for row in shares_rows
        if row.get("shares")
    }
    if not shares:
        return None
    close = panel.close()
    factor = panel.fields.get("factor")
    raw_close = close.div(factor.replace(0, np.nan)) if factor is not None else close
    share_series = pd.Series(
        {symbol: shares.get(symbol, np.nan) for symbol in symbols}, dtype=float
    )
    return raw_close.mul(share_series, axis=1)


def neutralize_values(values: pd.DataFrame, panel: Panel, mode: str) -> pd.DataFrame:
    """Return residual factor values after industry/size regression per date."""
    mode = normalize_mode(mode)
    if mode == "none":
        return values
    if mode in ("industry", "both") and panel.market != "cn_a":
        raise MarketDataError("industry neutralisation is only available for A-shares")

    industry = _industry_map(list(panel.columns)) if mode in ("industry", "both") else None
    size = _size_panel(panel) if mode in ("size", "both") else None
    if mode in ("size", "both") and size is None:
        raise MarketDataError(
            "size neutralisation needs market-cap data (daily_basic.total_mv or "
            "stock_basic share counts), which is not available"
        )

    result = values.copy()
    for ts in values.index:
        row = values.loc[ts]
        valid = row.notna()
        size_row = None
        if size is not None and ts in size.index:
            size_row = np.log(size.loc[ts].where(size.loc[ts] > 0))
            valid = valid & size_row.notna()
        symbols = list(row.index[valid])
        if len(symbols) < _MIN_CROSS_SECTION:
            result.loc[ts] = np.nan
            continue

        columns = [np.ones(len(symbols), dtype=float)]
        if industry is not None:
            labels = [industry.get(symbol, "unknown") for symbol in symbols]
            categories = sorted(set(labels))
            for category in categories[1:]:
                columns.append(
                    np.array([1.0 if label == category else 0.0 for label in labels])
                )
        if size_row is not None:
            columns.append(size_row.loc[symbols].to_numpy(dtype=float))
        design = np.column_stack(columns)
        if design.shape[1] + 2 > len(symbols):
            result.loc[ts] = np.nan
            continue

        y = row.loc[symbols].to_numpy(dtype=float)
        beta, *_ = np.linalg.lstsq(design, y, rcond=None)
        residual = y - design @ beta
        result.loc[ts] = np.nan
        result.loc[ts, symbols] = residual
    return result


__all__ = ["MODES", "neutralize_values", "normalize_mode"]
