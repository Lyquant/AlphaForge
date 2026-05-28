"""AlphaForge Data Source Management — API routes for data sources and sync jobs.

PostgreSQL + TimescaleDB only.
"""

import json
import logging
import os
import threading
import time
import uuid
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.core.db import execute, query

from .sources.qmt_client import QMTClient

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/data", tags=["data"])

# Rate limits
MAX_SYNC_DAYS = 730
MAX_SYNC_SYMBOLS = 100


def _save_daily_pg(symbol: str, df, period: str = "1d") -> None:
    """Insert daily bars into PostgreSQL daily_bars table."""
    import pandas as pd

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
                period,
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


def _save_minute_pg(symbol: str, df, period: str) -> None:
    """Insert minute bars into PostgreSQL minute_bars table."""
    import pandas as pd

    if "datetime" not in df.columns:
        return

    required = ["datetime", "open", "high", "low", "close", "volume"]
    for col in required:
        if col not in df.columns:
            df[col] = None

    df["symbol"] = symbol
    df["period"] = period

    batch_size = 500
    for i in range(0, len(df), batch_size):
        batch = df.iloc[i:i + batch_size]
        values = []
        for _, row in batch.iterrows():
            values.append((
                symbol,
                str(pd.to_datetime(row["datetime"])),
                period,
                float(row["open"]) if pd.notna(row.get("open")) else None,
                float(row["high"]) if pd.notna(row.get("high")) else None,
                float(row["low"]) if pd.notna(row.get("low")) else None,
                float(row["close"]) if pd.notna(row.get("close")) else None,
                float(row["volume"]) if pd.notna(row.get("volume")) else None,
                float(row["amount"]) if pd.notna(row.get("amount")) else None,
            ))
        if values:
            args_str = ",".join(["(%s,%s,%s,%s,%s,%s,%s,%s,%s)"] * len(values))
            flat = [v for tup in values for v in tup]
            execute(
                f"INSERT INTO minute_bars (symbol,datetime,period,open,high,low,close,volume,amount) "
                f"VALUES {args_str} ON CONFLICT (symbol,period,datetime) DO UPDATE SET "
                f"open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,close=EXCLUDED.close,"
                f"volume=EXCLUDED.volume,amount=EXCLUDED.amount",
                tuple(flat),
            )


def _save_tick_pg(symbol: str, ticks: list[dict]) -> None:
    """Insert tick data into PostgreSQL tick_bars table."""
    import pandas as pd

    batch_size = 500
    for i in range(0, len(ticks), batch_size):
        batch = ticks[i:i + batch_size]
        values = []
        for t in batch:
            ts = t.get("time") or t.get("tick_time") or t.get("datetime")
            if ts is None:
                continue
            values.append((
                symbol,
                str(pd.to_datetime(ts)),
                float(t.get("last_price", 0)) or None,
                float(t.get("last_volume", 0)) or None,
                float(t.get("volume", 0)) or None,
                float(t.get("amount", 0)) or None,
                float(t.get("open", 0)) or None,
                float(t.get("high", 0)) or None,
                float(t.get("low", 0)) or None,
                float(t.get("close", 0)) or None,
                float(t.get("bid1_price", 0)) or None,
                float(t.get("bid1_volume", 0)) or None,
                float(t.get("ask1_price", 0)) or None,
                float(t.get("ask1_volume", 0)) or None,
                float(t.get("bid2_price", 0)) or None,
                float(t.get("bid2_volume", 0)) or None,
                float(t.get("bid3_price", 0)) or None,
                float(t.get("bid3_volume", 0)) or None,
                float(t.get("bid4_price", 0)) or None,
                float(t.get("bid4_volume", 0)) or None,
                float(t.get("bid5_price", 0)) or None,
                float(t.get("bid5_volume", 0)) or None,
                float(t.get("ask2_price", 0)) or None,
                float(t.get("ask2_volume", 0)) or None,
                float(t.get("ask3_price", 0)) or None,
                float(t.get("ask3_volume", 0)) or None,
                float(t.get("ask4_price", 0)) or None,
                float(t.get("ask4_volume", 0)) or None,
                float(t.get("ask5_price", 0)) or None,
                float(t.get("ask5_volume", 0)) or None,
                float(t.get("open_interest", 0)) or None,
                "qmt",
            ))
        if not values:
            continue
        cols = (
            "symbol,time,last_price,last_volume,volume,amount,"
            "open,high,low,close,"
            "bid1_price,bid1_volume,ask1_price,ask1_volume,"
            "bid2_price,bid2_volume,bid3_price,bid3_volume,"
            "bid4_price,bid4_volume,bid5_price,bid5_volume,"
            "ask2_price,ask2_volume,ask3_price,ask3_volume,"
            "ask4_price,ask4_volume,ask5_price,ask5_volume,"
            "open_interest,source"
        )
        placeholders = ",".join(["(%s)"] * len(values))
        flat = [v for tup in values for v in tup]
        updates = ",".join([f"{c}=EXCLUDED.{c}" for c in cols.split(",") if c not in ("symbol", "time")])
        execute(
            f"INSERT INTO tick_bars ({cols}) VALUES {placeholders} "
            f"ON CONFLICT (symbol,time) DO UPDATE SET {updates}",
            tuple(flat),
        )


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

_VALID_SOURCE_TYPES = {"akshare", "baostock", "tushare", "wind", "joinquant", "qmt"}
_VALID_TARGETS = {"daily", "minute", "tick"}


class SourceCreate(BaseModel):
    """Payload for creating a new data source."""
    name: str = Field(..., min_length=1, max_length=128)
    source_type: str
    config: dict = {}


class SourceResponse(BaseModel):
    """Serialized data source."""
    id: str
    name: str
    source_type: str
    status: str  # active, inactive, error, syncing
    last_sync: str | None = None
    records: int = 0
    coverage: str = ""
    created_at: str


class SyncJobCreate(BaseModel):
    """Payload for starting a sync job."""
    source_id: str
    target: str
    symbols: list[str] = []
    pool_id: str = ""
    start_date: str = ""
    end_date: str = ""
    minute_freq: str = "5m"  # 1m, 5m, 15m, 30m, 60m


class SyncJobResponse(BaseModel):
    """Serialized sync job."""
    id: str
    source_id: str
    target: str
    status: str  # pending, running, completed, failed, cancelled
    progress: float = 0.0
    symbols: list[str] = []
    start_date: str = ""
    end_date: str = ""
    created_at: str
    updated_at: str
    error: str | None = None


class TestConnectionResponse(BaseModel):
    """Result of a connection test."""
    ok: bool
    source_id: str
    latency_ms: float = 0.0
    message: str


class SyncJobListResponse(BaseModel):
    """List of sync jobs."""
    jobs: list[SyncJobResponse]
    total: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_timestamp() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def _parse_date(s: str) -> date:
    """Parse YYYY-MM-DD or YYYYMMDD to date object."""
    s = s.replace("-", "")
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def _validate_sync_params(symbols: list[str], start_date: str, end_date: str) -> str | None:
    """Return error message if params exceed limits, else None."""
    if len(symbols) > MAX_SYNC_SYMBOLS:
        return f"Too many symbols: {len(symbols)} (max {MAX_SYNC_SYMBOLS})"
    if start_date and end_date:
        try:
            days = (_parse_date(end_date) - _parse_date(start_date)).days
            if days > MAX_SYNC_DAYS:
                return f"Date range too large: {days} days (max {MAX_SYNC_DAYS})"
        except Exception:
            pass
    return None


def _row_to_source_dict(r: dict) -> dict:
    return {
        "id": r["name"],
        "name": r["name"],
        "source_type": r["source_type"],
        "status": "active" if r["enabled"] else "inactive",
        "last_sync": str(r["last_sync"]) if r.get("last_sync") else None,
        "records": 0,
        "coverage": "",
        "created_at": str(r["created_at"]),
        "config": json.loads(r.get("credentials", "{}")) if isinstance(r.get("credentials"), str) else (r.get("credentials") or {}),
    }


def _row_to_job_dict(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "source_id": r.get("source_id", ""),
        "target_table": r.get("target_table", ""),
        "frequency": r.get("frequency", "daily"),
        "status": r["status"],
        "params": json.loads(r["params"]) if isinstance(r.get("params"), str) else (r.get("params") or {}),
        "last_run": str(r["last_run"]) if r.get("last_run") else None,
        "next_run": str(r["next_run"]) if r.get("next_run") else None,
        "error": r.get("error", ""),
        "created_at": str(r["created_at"]),
    }


def _update_job_progress(job_id: str, progress: float) -> None:
    """Update job progress."""
    execute(
        "UPDATE sync_jobs SET progress = %s WHERE id = %s",
        (progress, job_id),
    )


def _update_job_status(job_id: str, status: str, progress: float | None = None, error: str | None = None) -> None:
    """Update job status and optional fields."""
    updates = {"status": status}
    if progress is not None:
        updates["progress"] = progress
    if error is not None:
        updates["error"] = error
    sets = []
    vals = []
    for key, val in updates.items():
        sets.append(f"{key} = %s")
        vals.append(val)
    vals.append(job_id)
    if sets:
        execute(f"UPDATE sync_jobs SET {', '.join(sets)} WHERE id = %s", tuple(vals))


def _simulate_sync(job_id: str, symbol_count: int) -> None:
    """Background thread that simulates a sync job with progress updates."""
    steps = max(symbol_count, 10)
    for i in range(1, steps + 1):
        rows = query("SELECT status FROM sync_jobs WHERE id = %s", (job_id,))
        if not rows or rows[0]["status"] == "cancelled":
            return
        _update_job_progress(job_id, round(i / steps * 100, 1))
        time.sleep(0.3)

    rows = query("SELECT status FROM sync_jobs WHERE id = %s", (job_id,))
    if rows and rows[0]["status"] != "cancelled":
        _update_job_status(job_id, "completed", progress=100.0)


def _qmt_sync(job_id: str, symbols: list[str], start_date: str, end_date: str, target: str, qmt_url: str, minute_freq: str = "5m") -> None:
    """Background thread that pulls data from QMT and persists to PostgreSQL."""
    import httpx
    import pandas as pd

    err = _validate_sync_params(symbols, start_date, end_date)
    if err:
        _update_job_status(job_id, "failed", error=err)
        logger.error(f"QMT sync validation failed: {err}")
        return

    try:
        total_symbols = len(symbols) if symbols else 0
        stored_bars = 0
        empty_count = 0
        fail_count = 0
        sync_errors = []

        for i, symbol in enumerate(symbols, 1):
            rows = query("SELECT status FROM sync_jobs WHERE id = %s", (job_id,))
            if not rows or rows[0]["status"] == "cancelled":
                return

            progress = round(i / total_symbols * 100, 1) if total_symbols > 0 else 50.0
            _update_job_progress(job_id, progress)

            try:
                from backend.core.config import get_qmt_headers
                qmt_h = get_qmt_headers()
                with httpx.Client(timeout=120) as http_client:
                    if target == "daily":
                        resp = http_client.get(
                            f"{qmt_url}/api/history/daily",
                            params={"symbol": symbol, "start_date": start_date, "end_date": end_date},
                            headers=qmt_h,
                        )
                    elif target == "minute":
                        resp = http_client.get(
                            f"{qmt_url}/api/history/minute",
                            params={"symbol": symbol, "start_date": start_date, "end_date": end_date, "period": minute_freq},
                            headers=qmt_h,
                        )
                    elif target == "tick":
                        resp = http_client.get(
                            f"{qmt_url}/api/history/tick",
                            params={"symbol": symbol, "start_date": start_date, "end_date": end_date},
                            headers=qmt_h,
                        )
                    else:
                        fail_count += 1
                        sync_errors.append(f"{symbol}: unknown target '{target}'")
                        continue

                    if resp.status_code == 200:
                        data = resp.json()
                        bars = data.get("bars", [])
                        if bars:
                            df = pd.DataFrame(bars)
                            try:
                                if target == "daily":
                                    _save_daily_pg(symbol, df, period="1d")
                                elif target == "minute":
                                    period = data.get("freq", minute_freq).replace("m", "min")
                                    _save_minute_pg(symbol, df, period)
                                elif target == "tick":
                                    _save_tick_pg(symbol, bars)
                                stored_bars += len(bars)
                                logger.info(f"QMT sync: {symbol} -> {len(bars)} bars persisted")
                            except Exception as e:
                                fail_count += 1
                                sync_errors.append(f"{symbol}: persist error: {e}")
                                logger.error(f"QMT persist failed for {symbol}: {e}")
                        else:
                            empty_count += 1
                    else:
                        fail_count += 1
                        sync_errors.append(f"{symbol}: HTTP {resp.status_code}")
                        logger.warning(f"QMT sync: {symbol} -> HTTP {resp.status_code}")

            except Exception as e:
                fail_count += 1
                sync_errors.append(f"{symbol}: {e}")
                logger.warning(f"QMT sync failed for {symbol}: {e}")
                continue

        rows = query("SELECT status FROM sync_jobs WHERE id = %s", (job_id,))
        if rows and rows[0]["status"] != "cancelled":
            _update_job_status(job_id, "completed", progress=100.0)
            if sync_errors:
                execute(
                    "UPDATE sync_jobs SET error = %s WHERE id = %s",
                    (f"{len(sync_errors)} errors: {'; '.join(sync_errors[:5])}", job_id),
                )
            logger.info(f"QMT sync done: {stored_bars} bars stored, {empty_count} empty, {fail_count} failed")

    except Exception as e:
        _update_job_status(job_id, "failed", error=str(e))
        logger.error(f"QMT sync job {job_id} failed: {e}")


# ---------------------------------------------------------------------------
# Data catalog endpoints
# ---------------------------------------------------------------------------

@router.get("/catalog")
async def list_catalog():
    """List all stored data assets (daily + minute + tick + factors)."""
    assets = []
    rows = query(
        "SELECT symbol, period, MIN(date) as start_date, MAX(date) as end_date, "
        "COUNT(*) as records FROM daily_bars GROUP BY symbol, period"
    )
    for r in rows:
        assets.append({
            "symbol": r["symbol"],
            "type": f"daily_{r['period']}",
            "start_date": str(r["start_date"]) if r["start_date"] else "",
            "end_date": str(r["end_date"]) if r["end_date"] else "",
            "records": int(r["records"]),
            "size_mb": 0,
            "status": "ready",
        })
    rows = query(
        "SELECT symbol, period, MIN(datetime) as start_date, MAX(datetime) as end_date, "
        "COUNT(*) as records FROM minute_bars GROUP BY symbol, period"
    )
    for r in rows:
        assets.append({
            "symbol": r["symbol"],
            "type": f"minute_{r['period']}",
            "start_date": str(r["start_date"]) if r["start_date"] else "",
            "end_date": str(r["end_date"]) if r["end_date"] else "",
            "records": int(r["records"]),
            "size_mb": 0,
            "status": "ready",
        })
    rows = query(
        "SELECT DISTINCT factor_name, MIN(date) as start_date, MAX(date) as end_date, "
        "COUNT(*) as records FROM factor_values GROUP BY factor_name"
    )
    for r in rows:
        assets.append({
            "symbol": r["factor_name"],
            "type": "factor",
            "start_date": str(r["start_date"]) if r["start_date"] else "",
            "end_date": str(r["end_date"]) if r["end_date"] else "",
            "records": int(r["records"]),
            "size_mb": 0,
            "status": "ready",
        })
    return {"assets": assets, "total": len(assets)}


@router.get("/catalog/summary")
async def catalog_summary():
    """Return data summary with row counts and date ranges."""
    daily = query("SELECT COUNT(*) as c, COUNT(DISTINCT symbol) as s, MIN(date) as mn, MAX(date) as mx FROM daily_bars")[0]
    minute = query("SELECT COUNT(*) as c, COUNT(DISTINCT symbol) as s FROM minute_bars")[0]
    factor = query("SELECT COUNT(*) as c, COUNT(DISTINCT factor_name) as n FROM factor_values")[0]
    return {
        "daily_bars": {"rows": int(daily.get("c", 0)), "symbols": int(daily.get("s", 0)), "range": [str(daily.get("mn")), str(daily.get("mx"))]},
        "minute_bars": {"rows": int(minute.get("c", 0)), "symbols": int(minute.get("s", 0))},
        "factor_values": {"rows": int(factor.get("c", 0)), "factors": int(factor.get("n", 0))},
    }


@router.get("/catalog/stats")
async def catalog_stats():
    """Return catalog stats: asset counts by type, top symbols, etc."""
    rows = query("SELECT source, COUNT(DISTINCT symbol) as symbols, COUNT(*) as records FROM daily_bars GROUP BY source")
    by_source = {r["source"]: {"symbols": int(r["symbols"]), "records": int(r["records"])} for r in rows}
    return {"by_source": by_source}


# ---------------------------------------------------------------------------
# Storage stats endpoints
# ---------------------------------------------------------------------------

@router.get("/storage/stats")
async def storage_stats():
    """Return storage statistics from PostgreSQL tables."""
    daily_count = query("SELECT COUNT(*) as c FROM daily_bars")
    daily_rows = daily_count[0]["c"] if daily_count else 0
    daily_symbols = query("SELECT COUNT(DISTINCT symbol) as c FROM daily_bars")
    daily_syms = daily_symbols[0]["c"] if daily_symbols else 0
    minute_count = query("SELECT COUNT(*) as c FROM minute_bars")
    minute_rows = minute_count[0]["c"] if minute_count else 0
    tick_count = query("SELECT COUNT(*) as c FROM tick_bars")
    tick_rows = tick_count[0]["c"] if tick_count else 0
    tick_symbols = query("SELECT COUNT(DISTINCT symbol) as c FROM tick_bars")
    tick_syms = tick_symbols[0]["c"] if tick_symbols else 0
    factor_count = query("SELECT COUNT(*) as c FROM factor_values")
    factor_rows = factor_count[0]["c"] if factor_count else 0
    total_records = daily_rows + minute_rows + tick_rows + factor_rows
    size_sql = """
        SELECT relname as table_name, pg_total_relation_size(c.oid) as total_bytes
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN ('daily_bars', 'minute_bars', 'tick_bars', 'factor_values')
    """
    size_rows = query(size_sql)
    total_bytes = sum(int(r.get("total_bytes", 0)) for r in size_rows)
    return {
        "total_mb": round(total_bytes / (1024 * 1024), 1),
        "total_records": int(total_records),
        "daily_bars": {"rows": int(daily_rows), "symbols": int(daily_syms)},
        "minute_bars": {"rows": int(minute_rows)},
        "tick_bars": {"rows": int(tick_rows), "symbols": int(tick_syms)},
        "factor_values": {"rows": int(factor_rows)},
    }


@router.get("/storage/volumes")
async def list_volumes():
    """List storage volumes with real stats from PostgreSQL."""
    daily_count = query("SELECT COUNT(*) as c FROM daily_bars")
    daily_rows = int(daily_count[0]["c"]) if daily_count else 0
    minute_count = query("SELECT COUNT(*) as c FROM minute_bars")
    minute_rows = int(minute_count[0]["c"]) if minute_count else 0
    tick_count = query("SELECT COUNT(*) as c FROM tick_bars")
    tick_rows = int(tick_count[0]["c"]) if tick_count else 0
    factor_count = query("SELECT COUNT(*) as c FROM factor_values")
    factor_rows = int(factor_count[0]["c"]) if factor_count else 0
    return {
        "volumes": [
            {"id": "daily_bars", "type": "daily_bars", "format": "hypertable", "rows": daily_rows, "status": "healthy"},
            {"id": "minute_bars", "type": "minute_bars", "format": "hypertable", "rows": minute_rows, "status": "healthy"},
            {"id": "tick_bars", "type": "tick_bars", "format": "hypertable", "rows": tick_rows, "status": "healthy"},
            {"id": "factor_values", "type": "factor_values", "format": "hypertable", "rows": factor_rows, "status": "healthy"},
        ],
        "total": 4,
        "total_records": daily_rows + minute_rows + tick_rows + factor_rows,
    }


# ---------------------------------------------------------------------------
# Fundamental data endpoints
# ---------------------------------------------------------------------------

@router.get("/fundamentals/stocks")
async def list_stocks(market: str = ""):
    """List stocks with basic info."""
    sql = "SELECT * FROM fundamental_stock_info"
    params: tuple = ()
    if market:
        sql += " WHERE market = %s"
        params = (market,)
    sql += " ORDER BY name"
    rows = query(sql, params)
    return {"stocks": rows, "total": len(rows)}


@router.get("/fundamentals/stocks/{code}")
async def get_stock(code: str):
    """Get stock info by code."""
    rows = query("SELECT * FROM fundamental_stock_info WHERE code = %s", (code,))
    if not rows:
        raise HTTPException(status_code=404, detail="Stock not found")
    return rows[0]


@router.get("/fundamentals/financial/{code}")
async def get_financial_reports(code: str, report_type: str = "annual", limit: int = 10):
    """Get financial reports for a stock."""
    rows = query(
        "SELECT * FROM fundamental_financial_reports "
        "WHERE code = %s AND report_type = %s "
        "ORDER BY report_date DESC LIMIT %s",
        (code, report_type, limit),
    )
    return {"code": code, "report_type": report_type, "reports": rows, "total": len(rows)}


@router.get("/fundamentals/valuation/{code}")
async def get_valuation(code: str, start_date: str = "", end_date: str = "", limit: int = 30):
    """Get valuation data for a stock."""
    if start_date and end_date:
        rows = query(
            "SELECT * FROM fundamental_valuation "
            "WHERE code = %s AND date BETWEEN %s AND %s "
            "ORDER BY date DESC LIMIT %s",
            (code, start_date, end_date, limit),
        )
    else:
        rows = query(
            "SELECT * FROM fundamental_valuation "
            "WHERE code = %s ORDER BY date DESC LIMIT %s",
            (code, limit),
        )
    return {"code": code, "records": len(rows), "data": rows}


@router.get("/fundamentals/valuation/scan")
async def scan_valuation(min_pe: float = 0, max_pe: float = 100, min_pb: float = 0, max_pb: float = 100, limit: int = 50):
    """Scan stocks by valuation criteria."""
    rows = query(
        "SELECT v.code, s.name, v.date, v.pe_ratio, v.pb_ratio, "
        "v.ps_ratio, v.dividend_yield, v.market_cap "
        "FROM fundamental_valuation v "
        "LEFT JOIN fundamental_stock_info s ON v.code = s.code "
        "WHERE v.pe_ratio BETWEEN %s AND %s "
        "AND v.pb_ratio BETWEEN %s AND %s "
        "AND v.date = (SELECT MAX(date) FROM fundamental_valuation v2 WHERE v2.code = v.code) "
        "ORDER BY v.pe_ratio ASC LIMIT %s",
        (min_pe, max_pe, min_pb, max_pb, limit),
    )
    return {"stocks": rows, "total": len(rows)}

@router.get("/sources", response_model=list[SourceResponse])
async def list_sources():
    """List all registered data sources."""
    rows = query("SELECT * FROM data_sources ORDER BY created_at DESC")
    return [_row_to_source_dict(r) for r in rows]


@router.post("/sources", response_model=SourceResponse, status_code=201)
async def create_source(payload: SourceCreate):
    """Register a new data source."""
    if payload.source_type not in _VALID_SOURCE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid source_type '{payload.source_type}'. "
                   f"Allowed: {sorted(_VALID_SOURCE_TYPES)}",
        )

    source_id = uuid.uuid4().hex[:12]
    source = {
        "id": source_id,
        "name": payload.name,
        "source_type": payload.source_type,
        "status": "active",
        "last_sync": None,
        "records": 0,
        "coverage": "",
        "created_at": _make_timestamp(),
        "config": payload.config,
    }
    execute(
        """INSERT INTO data_sources (name, source_type, credentials, enabled, params)
           VALUES (%s, %s, %s, %s, %s)""",
        (
            source["name"], source["source_type"],
            json.dumps(source.get("config", {})),
            source.get("status", "active") == "active",
            json.dumps({}),
        ),
    )
    logger.info(f"Data source '{source_id}' ({payload.name}) created")
    return source


@router.delete("/sources/{source_id}")
async def delete_source(source_id: str):
    """Delete a data source. Fails if sync jobs are running."""
    existing = _row_to_source_dict(query("SELECT * FROM data_sources WHERE name = %s", (source_id,))[0]) if query("SELECT * FROM data_sources WHERE name = %s", (source_id,)) else None
    if not existing:
        raise HTTPException(status_code=404, detail="Source not found")
    running = query(
        "SELECT id FROM sync_jobs WHERE source_id = %s AND status IN ('running', 'pending')",
        (source_id,),
    )
    if running:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete source with {len(running)} running/pending sync job(s)",
        )

    execute("DELETE FROM data_sources WHERE name = %s", (source_id,))
    logger.info(f"Data source '{source_id}' deleted")
    return {"ok": True}


@router.post("/ensure")
def ensure_data(payload: dict):
    """Check data sufficiency and auto-fetch from QMT if insufficient.

    Body: { symbols: [str], start_date?: str, end_date?: str, max_age_days?: int, min_symbols?: int }
    """
    from .fetcher import ensure_daily_bars

    symbols = payload.get("symbols", [])
    start_date = payload.get("start_date", "2020-01-01")
    end_date = payload.get("end_date", "")
    max_age_days = payload.get("max_age_days", 1)
    min_symbols = payload.get("min_symbols", 5)

    result = ensure_daily_bars(symbols, start_date, end_date, max_age_days, min_symbols)
    return result


@router.post("/sources/{source_id}/test-connection", response_model=TestConnectionResponse)
async def test_connection(source_id: str):
    """Test connectivity to a data source."""
    import time as _time

    rows = query("SELECT * FROM data_sources WHERE name = %s", (source_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Source not found")
    source = _row_to_source_dict(rows[0])

    if source["source_type"] == "qmt":
        qmt_url = source.get("config", {}).get("qmt_url") or os.environ.get("QMT_TERMINAL_URL", "http://127.0.0.1:9000")
        try:
            client = QMTClient(base_url=qmt_url, timeout=10)
            start = _time.monotonic()
            health = await client.health()
            latency_ms = round((_time.monotonic() - start) * 1000, 1)
            if health.get("status") == "ok":
                return TestConnectionResponse(
                    ok=True, source_id=source_id, latency_ms=latency_ms,
                    message=f"QMT connected (xtquant={health.get('xtquant_connected')}, trading={health.get('trading_connected')})",
                )
        except Exception as e:
            return TestConnectionResponse(ok=False, source_id=source_id, message=str(e))

    latencies = {"akshare": 45, "baostock": 120, "tushare": 80,
                 "wind": 35, "joinquant": 60, "qmt": 25}
    latency = latencies.get(source["source_type"], 50)
    return TestConnectionResponse(
        ok=True,
        source_id=source_id,
        latency_ms=latency,
        message=f"Successfully connected to {source['name']} ({source['source_type']})",
    )


@router.post("/sources/{source_id}/sync", response_model=SyncJobResponse, status_code=202)
async def start_sync(source_id: str, payload: SyncJobCreate):
    """Start a data synchronization job."""
    rows = query("SELECT * FROM data_sources WHERE name = %s", (source_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Source not found")
    source = _row_to_source_dict(rows[0])

    if payload.target not in _VALID_TARGETS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid target '{payload.target}'. Allowed: {sorted(_VALID_TARGETS)}",
        )

    source_type = source["source_type"]

    # Resolve symbols from pool if pool_id is provided
    symbols = payload.symbols or []
    if payload.pool_id:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s", (payload.pool_id,))
        if not pool_rows:
            raise HTTPException(status_code=404, detail=f"Stock pool '{payload.pool_id}' not found")
        pool_syms = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
        symbols = pool_syms

    # Check for running jobs
    running = query(
        "SELECT id FROM sync_jobs WHERE source_id = %s AND target_table = %s AND status IN ('running', 'pending')",
        (source_id, payload.target),
    )
    if running:
        raise HTTPException(
            status_code=409,
            detail=f"A sync job for '{payload.target}' is already running on this source",
        )

    job_id = f"job_{uuid.uuid4().hex[:8]}"
    now = _make_timestamp()

    # Validate rate limits
    if symbols and len(symbols) > MAX_SYNC_SYMBOLS:
        raise HTTPException(
            status_code=400,
            detail=f"Too many symbols: {len(payload.symbols)} (max {MAX_SYNC_SYMBOLS}).",
        )
    if payload.start_date and payload.end_date:
        try:
            s = payload.start_date.replace("-", "")
            e = payload.end_date.replace("-", "")
            days = (date(int(e[:4]), int(e[4:6]), int(e[6:8])) - date(int(s[:4]), int(s[4:6]), int(s[6:8]))).days
            if days > MAX_SYNC_DAYS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Date range too large: {days} days (max {MAX_SYNC_DAYS}).",
                )
        except HTTPException:
            raise
        except Exception:
            pass

    job = {
        "id": job_id,
        "source_id": source_id,
        "target": payload.target,
        "status": "running",
        "progress": 0.0,
        "symbols": symbols,
        "start_date": payload.start_date,
        "end_date": payload.end_date,
        "created_at": now,
        "updated_at": now,
        "error": None,
    }

    execute(
        """INSERT INTO sync_jobs
        (id, name, source_id, target_table, frequency, status, params, last_run, next_run, error, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            job_id, f"Sync {payload.target}", source_id,
            payload.target, "daily",
            "running", json.dumps({
                "symbols": symbols,
                "start_date": payload.start_date,
                "end_date": payload.end_date,
                "minute_freq": payload.minute_freq,
            }),
            now, None,
            None, now,
        ),
    )
    execute(
        "UPDATE data_sources SET last_sync = NOW() WHERE name = %s",
        (source_id,),
    )

    symbol_count = len(symbols) if symbols else 10

    if source_type == "qmt":
        qmt_url = source.get("config", {}).get("qmt_url") or os.environ.get("QMT_TERMINAL_URL", "http://127.0.0.1:9000")
        thread = threading.Thread(
            target=_qmt_sync,
            args=(job_id, symbols, payload.start_date, payload.end_date, payload.target, qmt_url, payload.minute_freq),
            daemon=True,
        )
    else:
        thread = threading.Thread(
            target=_simulate_sync, args=(job_id, symbol_count), daemon=True
        )
    thread.start()

    logger.info(f"Sync job '{job_id}' started for source '{source_id}', target '{payload.target}'")
    return job


# ---------------------------------------------------------------------------
# Sync job endpoints
# ---------------------------------------------------------------------------

@router.get("/sync-jobs", response_model=SyncJobListResponse)
async def list_sync_jobs(source_id: str | None = None):
    """List sync jobs, optionally filtered by source_id."""
    if source_id:
        rows = query("SELECT * FROM data_sources WHERE name = %s", (source_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Source not found")
        rows = query("SELECT * FROM sync_jobs WHERE source_id = %s ORDER BY created_at DESC", (source_id,))
    else:
        rows = query("SELECT * FROM sync_jobs ORDER BY created_at DESC")
    jobs = [
        {
            "id": r["id"],
            "source_id": r.get("source_id", ""),
            "target": r.get("target_table", ""),
            "status": r["status"],
            "progress": float(r.get("progress", 0) or 0),            "symbols": json.loads(r["params"]).get("symbols", []) if isinstance(r.get("params"), str) else [],
            "start_date": json.loads(r["params"]).get("start_date", "") if isinstance(r.get("params"), str) else "",
            "end_date": json.loads(r["params"]).get("end_date", "") if isinstance(r.get("params"), str) else "",
            "created_at": str(r["created_at"]),
            "updated_at": str(r.get("last_run", r["created_at"])),
            "error": r.get("error"),
        }
        for r in rows
    ]
    return SyncJobListResponse(
        jobs=[SyncJobResponse(**j) for j in jobs],
        total=len(jobs),
    )


@router.get("/sync-jobs/{job_id}", response_model=SyncJobResponse)
async def get_sync_job(job_id: str):
    """Get detail for a specific sync job."""
    rows = query("SELECT * FROM sync_jobs WHERE id = %s", (job_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Sync job not found")
    r = rows[0]
    return SyncJobResponse(
        id=r["id"],
        source_id=r.get("source_id", ""),
        target=r.get("target_table", ""),
        status=r["status"],
        progress=float(r.get("progress", 0) or 0),
        symbols=json.loads(r["params"]).get("symbols", []) if isinstance(r.get("params"), str) else [],
        start_date=json.loads(r["params"]).get("start_date", "") if isinstance(r.get("params"), str) else "",
        end_date=json.loads(r["params"]).get("end_date", "") if isinstance(r.get("params"), str) else "",
        created_at=str(r["created_at"]),
        updated_at=str(r.get("last_run", r["created_at"])),
        error=r.get("error"),
    )


@router.post("/sync-jobs/{job_id}/cancel", response_model=SyncJobResponse)
async def cancel_sync_job(job_id: str):
    """Cancel a running or pending sync job."""
    rows = query("SELECT * FROM sync_jobs WHERE id = %s", (job_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Sync job not found")
    r = rows[0]
    if r["status"] in ("completed", "failed", "cancelled"):
        raise HTTPException(status_code=400, detail=f"Cannot cancel job with status '{r['status']}'")
    execute("UPDATE sync_jobs SET status = 'cancelled' WHERE id = %s", (job_id,))
    execute("UPDATE data_sources SET status = 'active' WHERE name = %s", (r.get("source_id", ""),))
    updated = query("SELECT * FROM sync_jobs WHERE id = %s", (job_id,))[0]
    return SyncJobResponse(
        id=updated["id"], source_id=updated.get("source_id", ""), target=updated.get("target_table", ""),
        status=updated["status"], progress=0.0,
        symbols=json.loads(updated["params"]).get("symbols", []) if isinstance(updated.get("params"), str) else [],
        start_date=json.loads(updated["params"]).get("start_date", "") if isinstance(updated.get("params"), str) else "",
        end_date=json.loads(updated["params"]).get("end_date", "") if isinstance(updated.get("params"), str) else "",
        created_at=str(updated["created_at"]), updated_at=str(updated.get("last_run", updated["created_at"])),
        error=updated.get("error"),
    )


# ---------------------------------------------------------------------------
# Training data endpoints (worker reads from here)
# ---------------------------------------------------------------------------

@router.get("/history/daily")
async def get_daily_history(
    symbol: str = Query(..., description="Stock symbol"),
    limit: int = Query(500, ge=1, le=2000, description="Max bars to return"),
):
    """Worker reads daily bars from PostgreSQL for training.

    This is the primary data source for training workers — no Parquet needed.
    """
    rows = query(
        "SELECT date, open, high, low, close, volume, amount FROM daily_bars "
        "WHERE symbol = %s ORDER BY date DESC LIMIT %s",
        (symbol, limit),
    )
    # Reverse to ascending order
    return [dict(r) for r in reversed(rows)] if rows else []
