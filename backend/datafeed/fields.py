"""Field semantics for the market-data layer.

Ported verbatim from the Qlib project's `scripts/market_fields.py` — this is
the **single implementation** of the 17 adjusted-bar fields. Both providers
(baostock, tushare) funnel through here so the same factor never gets two
different algorithms.

    raw daily bars (unadjusted) + factor + list_date + ST + float_share
        ↓ build_fields_from_daily()
    17 adjusted fields + raw_* unadjusted prices → PostgreSQL → .bin

Factor chain:

    factor(t) = factor(t-1) × raw_close(t-1) / raw_pre_close(t)

The chain anchors on the previous trading day's (factor, raw_close) read from
the database; a new listing starts at factor = 1.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# Fields written to the adjusted bar table (order matters).
FIELDS = [
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "volume",
    "amount",
    "turn",
    "factor",
    "vwap",
    "pct_chg",
    "is_st",
    "is_suspended",
    "limit_up_price",
    "limit_down_price",
    "is_limit_up",
    "is_limit_down",
]

# Unadjusted prices: the factor chain and reconciliation both need them.
RAW_COLS = ["raw_open", "raw_high", "raw_low", "raw_close", "raw_pre_close"]


def round2(x: float) -> float:
    """Round to fen.

    `np.round` (round-half-to-even) instead of Python's round / Decimal's
    HALF_UP: the historical .bin stores 9.45×1.1=10.395 as 10.40 and
    9.55×1.1=10.505 as 10.50 — only np.round reproduces every trading day.
    """
    return float(np.round(float(x), 2))


def limit_mult(code: str, is_st: float, date: str, list_date: str) -> tuple[float, float]:
    """Limit-price multipliers (up, down) relative to the previous close.

    Rules follow each exchange's history and match the existing .bin row by row:

    - **First listing day** (first row date == listing date):
      - Main board: ±44% (lower bound is issue price × 0.64, i.e. -36%).
        Listings after 2024-01-11 use ±10%.
      - ChiNext before the 2020-08-24 reform: ±44%; STAR and later ChiNext: 20%
    - ChiNext 300/301: 10% before 2020-08-24, 20% after (ST also 20%)
    - STAR 688/689: 20%
    - Shanghai/Shenzhen main board: 10%; main-board ST: 5%

    Dates are normalised to YYYYMMDD before comparison — comparing
    "20200102" < "2020-08-24" is always False because '0' > '-'.
    """
    date = str(date).replace("-", "")
    list_date = str(list_date).replace("-", "")
    is_ipo_day = bool(list_date) and date == list_date
    if code.startswith(("300", "301")):  # ChiNext
        if is_ipo_day and date < "20200824":
            return 1.44, 0.64  # legacy ChiNext IPO day
        pct = 0.10 if date < "20200824" else 0.20
        return 1 + pct, 1 - pct
    if code.startswith(("688", "689")):  # STAR
        return 1.20, 0.80
    if is_ipo_day:
        return (1.44, 0.64) if date <= "20240111" else (1.10, 0.90)
    if is_st == 1:  # main board ST
        return 1.05, 0.95
    return 1.10, 0.90


def factor_chain(
    raw_close: np.ndarray,
    raw_pre_close: np.ndarray,
    anchor: tuple[float, float] | None,
) -> np.ndarray:
    """Derive the back-adjustment factor for each day.

    anchor = (previous trading day's factor, previous trading day's raw_close);
    a new listing has no anchor and starts at factor = 1.
    """
    n = len(raw_close)
    fac = np.full(n, np.nan)
    if anchor is not None:
        f_prev, c_prev = anchor
    else:
        f_prev, c_prev = 1.0, np.nan
    for i in range(n):
        if i == 0 and anchor is None:
            fac[i] = 1.0
        else:
            pc = raw_pre_close[i]
            if pd.notna(f_prev) and pd.notna(c_prev) and pd.notna(pc) and pc:
                fac[i] = f_prev * c_prev / pc
        # The window must advance on day one too, otherwise every later row
        # misses the previous close and the whole chain stays NaN.
        c_prev = raw_close[i]
        f_prev = fac[i]
    return fac


def build_fields_from_daily(
    df: pd.DataFrame,
    code: str,
    list_date: str = "",
    is_st: np.ndarray | None = None,
    float_share: float | None = None,
    anchor: tuple[float, float] | None = None,
    factor: np.ndarray | None = None,
    turn: np.ndarray | None = None,
    suspended: np.ndarray | None = None,
) -> pd.DataFrame:
    """Raw daily bars → 17 fields + raw_* unadjusted prices.

    df columns follow the tushare `daily` shape: ts_code, trade_date, open,
    high, low, close, pre_close, pct_chg, vol (lots), amount (thousand yuan).
    Rows must be sorted ascending by date.
    """
    df = df.sort_values("trade_date").reset_index(drop=True)
    raw_open = pd.to_numeric(df["open"], errors="coerce").to_numpy()
    raw_high = pd.to_numeric(df["high"], errors="coerce").to_numpy()
    raw_low = pd.to_numeric(df["low"], errors="coerce").to_numpy()
    raw_close = pd.to_numeric(df["close"], errors="coerce").to_numpy()
    raw_pre = pd.to_numeric(df["pre_close"], errors="coerce").to_numpy()
    vol = pd.to_numeric(df["vol"], errors="coerce").to_numpy() * 100.0  # lots → shares
    amt = pd.to_numeric(df["amount"], errors="coerce").to_numpy() * 1000.0  # kyuan → yuan

    fac = factor if factor is not None else factor_chain(raw_close, raw_pre, anchor)

    out = pd.DataFrame(index=df.index)
    out["factor"] = fac
    out["open"] = raw_open * fac
    out["high"] = raw_high * fac
    out["low"] = raw_low * fac
    out["close"] = raw_close * fac
    out["pre_close"] = raw_pre * fac
    out["volume"] = vol
    out["amount"] = amt * fac
    out["vwap"] = np.where(vol > 0, out["amount"] / np.where(vol > 0, vol, np.nan), np.nan)
    out["turn"] = (
        turn
        if turn is not None
        else (vol / float_share * 100.0)
        if float_share
        else np.nan
    )
    out["pct_chg"] = pd.to_numeric(df["pct_chg"], errors="coerce").to_numpy()

    if is_st is None:
        is_st = np.zeros(len(df))
    out["is_st"] = np.asarray(is_st, dtype="float64")
    out["is_suspended"] = (
        np.asarray(suspended, dtype="float64") if suspended is not None else np.zeros(len(df))
    )

    dates = df["trade_date"].astype(str).str.replace("-", "", regex=False).tolist()
    ups, downs = [], []
    for i, d in enumerate(dates):
        mu, md = limit_mult(code, out["is_st"].iloc[i], d, list_date)
        base = raw_pre[i]
        ups.append(round2(base * mu) if pd.notna(base) else np.nan)
        downs.append(round2(base * md) if pd.notna(base) else np.nan)
    out["limit_up_price"] = ups
    out["limit_down_price"] = downs
    out["is_limit_up"] = np.where(
        out["limit_up_price"].isna(),
        np.nan,
        (np.abs(raw_close - out["limit_up_price"].to_numpy()) < 1e-6).astype(float),
    )
    out["is_limit_down"] = np.where(
        out["limit_down_price"].isna(),
        np.nan,
        (np.abs(raw_close - out["limit_down_price"].to_numpy()) < 1e-6).astype(float),
    )

    out["raw_open"] = raw_open
    out["raw_high"] = raw_high
    out["raw_low"] = raw_low
    out["raw_close"] = raw_close
    out["raw_pre_close"] = raw_pre
    return out


__all__ = ["FIELDS", "RAW_COLS", "build_fields_from_daily", "factor_chain", "limit_mult", "round2"]
