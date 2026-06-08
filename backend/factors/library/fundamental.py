"""Fundamental / cross-sectional factor computation.

All factors are **cross-sectional**: computed per date across all stocks.
Values come from fundamental tables (valuation, financial indicators).

Functions accept:
- MultiIndex DataFrame with (date, symbol) index (OHLCV bars) → used to determine
  the date/symbol universe
- Returns Dict[str, pd.Series] with (date, instrument) MultiIndex

Design note: fundamental data is typically quarterly. We forward-fill
daily valuation data to match the bar date range.
"""

import logging
import numpy as np
import pandas as pd
from typing import Dict

from backend.core.db import query

logger = logging.getLogger(__name__)


def _is_grouped(df: pd.DataFrame) -> bool:
    """Check if df has MultiIndex with symbol level."""
    return isinstance(df.index, pd.MultiIndex) and "symbol" in df.index.names


# ── Data loaders ───────────────────────────────────────────────────────────

def _load_valuation(symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
    """Load daily valuation data, forward-filled from sparse updates."""
    placeholders = ",".join(["%s"] * len(symbols))
    rows = query(
        f"SELECT code, date, pe_ratio, pb_ratio, ps_ratio, "
        f"dividend_yield, market_cap "
        f"FROM fundamental_valuation WHERE code IN ({placeholders}) "
        f"AND date >= %s AND date <= %s "
        f"ORDER BY code, date",
        tuple(symbols) + (start_date, end_date),
    )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    return df


def _load_indicators(symbols: list[str]) -> pd.DataFrame:
    """Load quarterly financial indicators."""
    placeholders = ",".join(["%s"] * len(symbols))
    rows = query(
        f"SELECT code, report_date, roe, roa, gross_margin, net_margin, "
        f"debt_to_asset_ratio, current_ratio, quick_ratio, "
        f"revenue_growth, net_profit_growth, asset_turnover, "
        f"book_value_per_share "
        f"FROM fundamental_financial_indicators WHERE code IN ({placeholders}) "
        f"ORDER BY code, report_date DESC",
        tuple(symbols),
    )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["report_date"] = pd.to_datetime(df["report_date"])
    return df


def _build_fundamental_index(
    bar_dates: pd.DatetimeIndex,
    symbols: list[str],
    valuation: pd.DataFrame,
    indicators: pd.DataFrame,
) -> pd.DataFrame:
    """Merge valuation and indicators into a (date, symbol) indexed DataFrame.

    - Valuation data is daily → directly merged
    - Indicator data is quarterly → forward-filled to daily
    """
    # Create full index
    idx = pd.MultiIndex.from_product(
        [bar_dates, symbols], names=["date", "symbol"]
    )
    result = pd.DataFrame(index=idx)

    # Merge valuation data
    if not valuation.empty:
        val_pivot = valuation.set_index(["date", "code"])
        for col in ["pe_ratio", "pb_ratio", "ps_ratio", "dividend_yield", "market_cap"]:
            if col in val_pivot.columns:
                val_col = val_pivot[col]
                # Rename index level 'code' → 'symbol' to match
                val_col.index = val_col.index.rename("symbol", level=1)
                result[col] = val_col

    # Forward-fill quarterly indicators
    if not indicators.empty:
        for col in ["roe", "roa", "gross_margin", "net_margin",
                     "debt_to_asset_ratio", "current_ratio", "quick_ratio",
                     "revenue_growth", "net_profit_growth", "asset_turnover",
                     "book_value_per_share"]:
            if col not in indicators.columns:
                continue
            for sym in symbols:
                sym_data = indicators[indicators["code"] == sym].sort_values("report_date")
                if sym_data.empty:
                    continue
                sym_vals = sym_data.set_index("report_date")[col]
                # Forward-fill to all bar dates
                filled = sym_vals.reindex(bar_dates, method="ffill")
                for d, v in filled.items():
                    result.loc[(d, sym), col] = v

    return result


# ── Valuation factors ──────────────────────────────────────────────────────

def compute_valuation(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Valuation factors from fundamental_valuation table.

    Factors:
    - pe_ratio: P/E ratio (lower = cheaper, inverted for long-short)
    - pb_ratio: P/B ratio
    - ps_ratio: P/S ratio
    - dividend_yield: Dividend yield
    - inverse_pe: 1/PE (earnings yield, higher = cheaper)
    """
    factors = {}
    for col in ["pe_ratio", "pb_ratio", "ps_ratio", "dividend_yield"]:
        if col in df.columns:
            factors[col] = df[col]

    # Earnings yield = inverse PE (more intuitive for long-short: higher = better)
    if "pe_ratio" in df.columns:
        pe = df["pe_ratio"].copy()
        # Handle negative PE (unprofitable companies)
        pe_pos = pe.where(pe > 0, np.nan)
        factors["inverse_pe"] = 1.0 / (pe_pos + 1e-8)

    return factors


# ── Size factors ───────────────────────────────────────────────────────────

def compute_size(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Size factors from market capitalization.

    Factors:
    - market_cap: Raw market cap
    - ln_market_cap: Log market cap (more normally distributed)
    - market_cap_rank: Cross-sectional percentile rank (0-1)
    """
    factors = {}
    if "market_cap" not in df.columns:
        return factors

    mc = df["market_cap"].copy()
    factors["market_cap"] = mc

    # Log transform — handle NaN and zero
    mc_pos = mc.clip(lower=1e-6)
    factors["ln_market_cap"] = np.log(mc_pos)

    # Cross-sectional percentile rank per date
    if _is_grouped(df):
        factors["market_cap_rank"] = mc.groupby(level=0).rank(pct=True)
    else:
        # Single-stock path (not meaningful for cross-sectional)
        factors["market_cap_rank"] = mc.rank(pct=True)

    return factors


# ── Quality factors ────────────────────────────────────────────────────────

def compute_quality(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Quality factors from financial indicators.

    Factors:
    - roe: Return on equity
    - roa: Return on assets
    - gross_margin: Gross profit margin
    - net_margin: Net profit margin
    - asset_turnover: Asset turnover ratio
    """
    factors = {}
    for col in ["roe", "roa", "gross_margin", "net_margin", "asset_turnover"]:
        if col in df.columns:
            factors[col] = df[col]
    return factors


# ── Growth factors ─────────────────────────────────────────────────────────

def compute_growth(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Growth factors from financial indicators.

    Factors:
    - revenue_growth: Year-over-year revenue growth rate
    - net_profit_growth: Year-over-year net profit growth rate
    - roe_change: Change in ROE (latest - previous)
    """
    factors = {}
    for col in ["revenue_growth", "net_profit_growth"]:
        if col in df.columns:
            factors[col] = df[col]

    # ROE change (requires at least 2 data points per symbol)
    if "roe" in df.columns:
        if _is_grouped(df):
            factors["roe_change"] = df["roe"].groupby(level="symbol").diff(1)
        else:
            factors["roe_change"] = df["roe"].diff(1)

    return factors


# ── Leverage factors ───────────────────────────────────────────────────────

def compute_leverage(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Leverage / solvency factors from financial indicators.

    Factors:
    - debt_to_asset: Debt to asset ratio
    - current_ratio: Current ratio (liquidity)
    - quick_ratio: Quick ratio (liquidity excluding inventory)
    """
    factors = {}
    for col in ["debt_to_asset_ratio", "current_ratio", "quick_ratio"]:
        if col in df.columns:
            factors[col] = df[col]
    return factors


# ── Combined ───────────────────────────────────────────────────────────────

def compute_all_fundamental(
    symbols: list[str],
    start_date: str,
    end_date: str,
) -> pd.DataFrame:
    """Compute all fundamental/cross-sectional factors.

    Returns MultiIndex DataFrame (date, symbol) with all factor columns.
    """
    valuation = _load_valuation(symbols, start_date, end_date)
    indicators = _load_indicators(symbols)

    if valuation.empty:
        # Try to use bar date range anyway
        logger.warning("No valuation data found, returning empty DataFrame")
        return pd.DataFrame()

    # Determine date range
    bar_dates = valuation["date"].unique()
    if len(bar_dates) == 0:
        return pd.DataFrame()
    bar_dates = pd.DatetimeIndex(sorted(bar_dates))

    fund_idx = _build_fundamental_index(
        bar_dates, symbols, valuation, indicators
    )

    factors = {}
    factors.update(compute_valuation(fund_idx))
    factors.update(compute_size(fund_idx))
    factors.update(compute_quality(fund_idx))
    factors.update(compute_growth(fund_idx))
    factors.update(compute_leverage(fund_idx))

    return pd.DataFrame(factors, index=fund_idx.index)
