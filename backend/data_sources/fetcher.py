"""Data readiness checker — checks data sufficiency and auto-fetches from QMT terminal."""

import logging
import os
from datetime import date, datetime, timedelta

import httpx
import pandas as pd

from backend.core.db import execute, query

logger = logging.getLogger(__name__)

_QMT_TIMEOUT = 10  # seconds per symbol request
_DEFAULT_QMT_URL = "http://127.0.0.1:9000"
_MIN_SYMBOLS = 5
_MAX_AGE_DAYS = 1
_DEFAULT_START = "2020-01-01"
_MAX_FETCH_SYMBOLS = 20  # cap auto-fetch to avoid runaway (>20 takes >40s)


def get_qmt_url() -> str:
    """Resolve QMT terminal URL: env > default."""
    return os.environ.get("QMT_TERMINAL_URL") or os.environ.get("QMT_URL", _DEFAULT_QMT_URL)


def check_data_sufficiency(
    symbols: list[str],
    max_age_days: int = _MAX_AGE_DAYS,
    min_symbols: int = _MIN_SYMBOLS,
) -> dict:
    """Check if daily_bars table has sufficient data for the given symbols.

    Returns { sufficient: bool, reason: str, latest_date: str, symbol_count: int,
              missing_symbols: list[str] }
    """
    if not symbols:
        return {
            "sufficient": False,
            "reason": "No symbols provided",
            "latest_date": None,
            "symbol_count": 0,
            "missing_symbols": [],
        }

    # 1. Overall: how many of the requested symbols have data?
    placeholders = ",".join(["%s"] * len(symbols))
    rows = query(
        f"SELECT symbol, MAX(date) as latest "
        f"FROM daily_bars WHERE symbol IN ({placeholders}) "
        f"GROUP BY symbol",
        tuple(symbols),
    )
    db_map = {r["symbol"]: r["latest"] for r in rows} if rows else {}
    symbol_count = len(db_map)
    missing_symbols = [s for s in symbols if s not in db_map]

    # 2. Latest date across all symbols
    latest_rows = query(
        f"SELECT MAX(date) as latest FROM daily_bars WHERE symbol IN ({placeholders})",
        tuple(symbols),
    )
    latest_date = str(latest_rows[0]["latest"]) if latest_rows and latest_rows[0]["latest"] else None

    # 3. Staleness check
    is_stale = False
    if latest_date:
        try:
            latest_dt = datetime.strptime(latest_date[:10], "%Y-%m-%d").date()
            if (date.today() - latest_dt).days > max_age_days:
                is_stale = True
        except (ValueError, TypeError):
            pass

    # 4. Determine sufficiency
    reasons = []
    if symbol_count < min_symbols:
        reasons.append(f"Only {symbol_count}/{min_symbols} symbols have data")
    if missing_symbols:
        reasons.append(f"{len(missing_symbols)} symbols missing from DB")
    if is_stale:
        reasons.append(f"Data stale (latest: {latest_date}, >{max_age_days} days old)")

    return {
        "sufficient": len(reasons) == 0,
        "reason": "; ".join(reasons) if reasons else "Data sufficient",
        "latest_date": latest_date,
        "symbol_count": symbol_count,
        "missing_symbols": missing_symbols,
    }


def _fetch_symbol_from_qmt(qmt_url: str, symbol: str, start: str, end: str) -> list[dict]:
    """Fetch daily bars for one symbol from QMT terminal."""
    from backend.core.config import get_qmt_headers

    with httpx.Client(timeout=_QMT_TIMEOUT) as client:
        resp = client.get(
            f"{qmt_url}/api/history/daily",
            params={"symbol": symbol, "start_date": start, "end_date": end},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("bars", [])


def ensure_daily_bars(
    symbols: list[str],
    start_date: str = _DEFAULT_START,
    end_date: str = "",
    max_age_days: int = _MAX_AGE_DAYS,
    min_symbols: int = _MIN_SYMBOLS,
) -> dict:
    """Check data sufficiency and auto-fetch from QMT if insufficient.

    Synchronous blocking: fetches missing data before returning.
    Returns { fetched: int, already_ok: bool, reason: str }
    """
    if not symbols:
        # Try to get symbols from existing data
        all_rows = query("SELECT DISTINCT symbol FROM daily_bars")
        if not all_rows:
            return {"fetched": 0, "already_ok": False, "reason": "No symbols and no existing data"}
        symbols = [r["symbol"] for r in all_rows]
        if not symbols:
            return {"fetched": 0, "already_ok": False, "reason": "No symbols to fetch data for"}

    effective_end = end_date or str(date.today())

    suff = check_data_sufficiency(symbols, max_age_days, min_symbols)
    if suff["sufficient"]:
        return {"fetched": 0, "already_ok": True, "reason": suff["reason"]}

    logger.info(f"Data insufficient: {suff['reason']}. Fetching from QMT...")

    qmt_url = get_qmt_url()
    fetched_total = 0
    errors = []

    # Fetch only missing symbols (not all symbols)
    target_symbols = suff["missing_symbols"][:]

    # Only re-fetch ALL symbols if data is stale AND there are very few
    if suff["latest_date"] and suff["symbol_count"] < min_symbols:
        target_symbols = list(set(target_symbols + symbols))

    # Cap auto-fetch to avoid runaway on large pools
    if len(target_symbols) > _MAX_FETCH_SYMBOLS:
        logger.warning(
            f"Too many missing symbols ({len(target_symbols)}), capping to {_MAX_FETCH_SYMBOLS}"
        )
        target_symbols = target_symbols[:_MAX_FETCH_SYMBOLS]

    for symbol in target_symbols:
        try:
            bars = _fetch_symbol_from_qmt(qmt_url, symbol, start_date, effective_end)
            if bars:
                df = pd.DataFrame(bars)
                _save_daily_pg(symbol, df)
                fetched_total += len(bars)
            else:
                errors.append(f"{symbol}: no data returned")
        except httpx.HTTPError as e:
            errors.append(f"{symbol}: HTTP error: {e}")
            logger.warning(f"QMT fetch failed for {symbol}: {e}")
        except Exception as e:
            errors.append(f"{symbol}: {e}")
            logger.warning(f"QMT fetch failed for {symbol}: {e}")

    if errors:
        logger.warning(f"QMT auto-fetch completed with {len(errors)} errors")

    return {
        "fetched": fetched_total,
        "already_ok": False,
        "reason": f"Fetched {fetched_total} bars for {len(target_symbols)} symbols"
                  + (f", {len(errors)} errors" if errors else ""),
    }


def _save_daily_pg(symbol: str, df: pd.DataFrame) -> None:
    """Insert daily bars into PostgreSQL daily_bars table.

    Re-exported from routes.py pattern — standalone to avoid circular import.
    """
    if "datetime" in df.columns and "date" not in df.columns:
        df = df.rename(columns={"datetime": "date"})

    required = ["date", "open", "high", "low", "close", "volume"]
    for col in required:
        if col not in df.columns:
            df[col] = None

    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df["symbol"] = symbol

    batch_size = 500
    for i in range(0, len(df), batch_size):
        batch = df.iloc[i:i + batch_size]
        values = []
        for _, row in batch.iterrows():
            values.append((
                symbol,
                str(row["date"]),
                "1d",
                float(row["open"]) if pd.notna(row.get("open")) else None,
                float(row["high"]) if pd.notna(row.get("high")) else None,
                float(row["low"]) if pd.notna(row.get("low")) else None,
                float(row["close"]) if pd.notna(row.get("close")) else None,
                float(row["volume"]) if pd.notna(row.get("volume")) else None,
                float(row["amount"]) if pd.notna(row.get("amount")) else None,
                float(row["adjusted_close"]) if pd.notna(row.get("adjusted_close")) else None,
                "qmt",
            ))
        if values:
            args_str = ",".join(["(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"] * len(values))
            flat = [v for tup in values for v in tup]
            execute(
                f"INSERT INTO daily_bars (symbol,date,period,open,high,low,close,volume,amount,adjusted_close,source) "
                f"VALUES {args_str} ON CONFLICT (symbol,date,period) DO UPDATE SET "
                f"open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,close=EXCLUDED.close,"
                f"volume=EXCLUDED.volume,amount=EXCLUDED.amount,adjusted_close=EXCLUDED.adjusted_close,source=EXCLUDED.source",
                tuple(flat),
            )
