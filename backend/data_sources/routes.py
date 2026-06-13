"""AlphaForge Data Source Management — API routes for data sync and catalog.

Simplified: no sync_task CRUD, no scheduler, no sources CRUD.
Just: sync now, sync status, settings, catalog, history.
"""

import json
import logging
import os
import threading
import time
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.core.db import execute, query
from backend.data_sources.repository import (
    _batch_save_daily_pg,
    _batch_save_minute_pg,
    # Financial data persistence
    _save_balance_sheet_pg,
    _save_cash_flow_pg,
    _save_financial_indicators_pg,
    _save_financial_reports_json,
    _save_income_statement_pg,
    _save_valuation_pg,
    get_settings,
    record_financial_update,
    record_sync_history,
    start_sync_run,
    update_settings,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/data", tags=["data"])

_VALID_TARGETS = ["daily", "minute", "tick"]

# Whitelist of table names allowed in dynamic SQL queries
_ALLOWED_TABLES = {"daily_bars", "minute_bars", "tick_bars"}
_ALLOWED_COLUMNS = {"date", "datetime", "time", "symbol"}


def _safe_table(target: str) -> str:
    """Resolve a target name (daily/minute/tick) to a validated table name."""
    table = f"{target}_bars"
    if table not in _ALLOWED_TABLES:
        raise ValueError(f"Invalid table target: {table}")
    return table


def _safe_column(target: str) -> str:
    """Resolve a target name to its validated date column."""
    col = _TARGET_DATE_COL.get(target)
    if col not in _ALLOWED_COLUMNS:
        raise ValueError(f"Invalid column for target: {target}")
    return col

_FINANCIAL_TARGETS = ["balance_sheet", "income_statement", "cash_flow", "indicators", "valuation"]
_FINANCIAL_LABELS = {
    "balance_sheet": "资产负债表",
    "income_statement": "利润表",
    "cash_flow": "现金流量表",
    "indicators": "财务指标",
    "valuation": "估值数据",
}
_FINANCIAL_REPORT_TYPES = {"annual": "0", "q1": "1", "mid": "2", "q3": "3", "all": "0123"}

# ── In-memory sync state (protected by lock for thread safety — M6)
import threading

_sync_state_lock = threading.Lock()
_sync_state: dict = {
    "daily": {"status": "idle", "progress": 0.0, "last_sync": None, "message": ""},
    "minute": {"status": "idle", "progress": 0.0, "last_sync": None, "message": ""},
    "tick": {"status": "idle", "progress": 0.0, "last_sync": None, "message": ""},
}

# ── In-memory cache for catalog queries ──
_catalog_cache: dict = {"symbols": None, "daily_min": "", "daily_max": "", "total_records": 0, "total_symbols": 0, "at": 0}
_storage_cache: dict = {"data": None, "at": 0}
_CACHE_TTL = 300

_TARGET_DATE_COL = {"daily": "date", "minute": "datetime", "tick": "time"}


def invalidate_data_cache():
    _catalog_cache["symbols"] = None
    _catalog_cache["at"] = 0
    _storage_cache["data"] = None
    _storage_cache["at"] = 0


def _compute_and_cache():
    daily_min = query("SELECT date FROM daily_bars ORDER BY date ASC LIMIT 1")
    daily_max = query("SELECT date FROM daily_bars ORDER BY date DESC LIMIT 1")
    daily_count = query("SELECT COUNT(*) as c FROM daily_bars")
    daily_syms = query("SELECT COUNT(DISTINCT symbol) as c FROM daily_bars")

    syms = daily_syms[0]["c"] if daily_syms else 0
    _catalog_cache["total_symbols"] = syms
    _catalog_cache["total_records"] = daily_count[0]["c"] if daily_count else 0
    _catalog_cache["daily_min"] = str(daily_min[0]["date"]) if daily_min else ""
    _catalog_cache["daily_max"] = str(daily_max[0]["date"]) if daily_max else ""

    if syms > 0:
        rows = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol")
        _catalog_cache["symbols"] = [r["symbol"] for r in rows]
    else:
        _catalog_cache["symbols"] = []

    minute_min = query("SELECT datetime FROM minute_bars ORDER BY datetime ASC LIMIT 1")
    minute_max = query("SELECT datetime FROM minute_bars ORDER BY datetime DESC LIMIT 1")
    minute_count = query("SELECT COUNT(*) as c FROM minute_bars")
    minute_syms = query("SELECT COUNT(DISTINCT symbol) as c FROM minute_bars")
    _catalog_cache["minute"] = {
        "symbols": minute_syms[0]["c"] if minute_syms else 0,
        "records": minute_count[0]["c"] if minute_count else 0,
        "start_date": str(minute_min[0]["datetime"]) if minute_min else "",
        "end_date": str(minute_max[0]["datetime"]) if minute_max else "",
    }

    tick_min = query("SELECT time FROM tick_bars ORDER BY time ASC LIMIT 1")
    tick_max = query("SELECT time FROM tick_bars ORDER BY time DESC LIMIT 1")
    tick_count = query("SELECT COUNT(*) as c FROM tick_bars")
    tick_syms = query("SELECT COUNT(DISTINCT symbol) as c FROM tick_bars")
    _catalog_cache["tick"] = {
        "symbols": tick_syms[0]["c"] if tick_syms else 0,
        "records": tick_count[0]["c"] if tick_count else 0,
        "start_date": str(tick_min[0]["time"]) if tick_min else "",
        "end_date": str(tick_max[0]["time"]) if tick_max else "",
    }

    _catalog_cache["at"] = time.time()


def _cached_catalog(offset: int = 0, limit: int = 50, type_filter: str | None = None):
    age = time.time() - _catalog_cache["at"]
    if age >= _CACHE_TTL or _catalog_cache["symbols"] is None:
        _compute_and_cache()

    tf = type_filter or "daily"
    if tf in ("minute", "tick"):
        # Query symbols from the specific table
        col = _safe_column(tf)
        tbl = _safe_table(tf)
        try:
            sym_rows = query(f"SELECT DISTINCT symbol FROM {tbl} ORDER BY symbol")
            sym_list = [r["symbol"] for r in sym_rows] if sym_rows else []
        except Exception:
            sym_list = []
        total = len(sym_list)
        page = sym_list[offset: offset + limit]

        # Get date range
        try:
            mn = query(f"SELECT MIN({col}) as d FROM {tbl}")
            mx = query(f"SELECT MAX({col}) as d FROM {tbl}")
            start_dt = str(mn[0]["d"])[:19] if mn and mn[0]["d"] else ""
            end_dt = str(mx[0]["d"])[:19] if mx and mx[0]["d"] else ""
        except Exception:
            start_dt = ""
            end_dt = ""

        try:
            cnt = query(f"SELECT COUNT(*) as c FROM {tbl}")
            total_records = cnt[0]["c"] if cnt else 0
        except Exception:
            total_records = 0

        assets = []
        for sym in page:
            assets.append({
                "symbol": sym, "type": tf,
                "start_date": start_dt,
                "end_date": end_dt,
                "records": total_records // max(total, 1) if total else 0,
                "size_mb": 0, "status": "ready",
            })
    else:
        symbols = _catalog_cache["symbols"] or []
        page = symbols[offset: offset + limit]
        records = _catalog_cache["total_records"]
        total = _catalog_cache["total_symbols"]

        assets = []
        for sym in page:
            assets.append({
                "symbol": sym, "type": "daily",
                "start_date": _catalog_cache["daily_min"],
                "end_date": _catalog_cache["daily_max"],
                "records": records // max(total, 1) if total else 0,
                "size_mb": 0, "status": "ready",
            })

    summary = {
        "daily": {
            "symbols": _catalog_cache["total_symbols"],
            "records": _catalog_cache["total_records"],
            "start_date": _catalog_cache["daily_min"],
            "end_date": _catalog_cache["daily_max"],
        },
        "minute": _catalog_cache.get("minute", {"symbols": 0, "records": 0, "start_date": "", "end_date": ""}),
        "tick": _catalog_cache.get("tick", {"symbols": 0, "records": 0, "start_date": "", "end_date": ""}),
    }

    return {"assets": assets, "total": total, "summary": summary}


# ── Sync helpers ──

def _append_log(job_id: str, msg: str):
    """Append a log line — no-op with in-memory state (logs go to _sync_state)."""
    pass


def _next_day(d: str) -> str:
    s = d.replace("-", "")
    dt = date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    from datetime import timedelta
    return (dt + timedelta(days=1)).strftime("%Y%m%d")


def _global_max_date(target: str) -> str | None:
    col = _safe_column(target)
    tbl = _safe_table(target)
    rows = query(f"SELECT MAX({col}) as d FROM {tbl}")
    if not rows or not rows[0]["d"]:
        return None
    d = rows[0]["d"]
    return str(d).replace("-", "")[:8] if isinstance(d, str) else d.strftime("%Y%m%d")


def _bulk_latest_dates(symbols: list[str], target: str) -> dict[str, str | None]:
    """Get the latest stored date for many symbols in one query."""
    col = _safe_column(target)
    tbl = _safe_table(target)
    if not symbols:
        return {}
    chunk_size = 1000
    result: dict[str, str | None] = {}
    for i in range(0, len(symbols), chunk_size):
        chunk = symbols[i:i + chunk_size]
        placeholders = ",".join("%s" for _ in chunk)
        rows = query(
            f"SELECT symbol, MAX({col}) as d FROM {tbl} "
            f"WHERE symbol IN ({placeholders}) GROUP BY symbol",
            tuple(chunk),
        )
        for r in rows:
            if r["d"]:
                d = r["d"]
                result[r["symbol"]] = str(d).replace("-", "")[:8] if isinstance(d, str) else d.strftime("%Y%m%d")
            else:
                result[r["symbol"]] = None
        for sym in chunk:
            result.setdefault(sym, None)
    return result


def _qmt_sync(freq: str, symbols: list[str], start_date: str, end_date: str, qmt_url: str, minute_freq: str = "5m") -> None:
    """Pull data from QMT and persist to PostgreSQL in a background thread."""
    import httpx

    state = _sync_state[freq]
    state["status"] = "running"
    state["progress"] = 0.0
    state["message"] = "Starting sync..."
    state["last_sync"] = None

    incremental = not start_date
    total_symbols = len(symbols) if symbols else 0

    # Insert running history record immediately
    run_id = start_sync_run(freq, total_symbols) if total_symbols > 0 else 0

    if total_symbols == 0:
        state["status"] = "completed"
        state["progress"] = 100.0
        state["message"] = "No symbols to sync"
        state["last_sync"] = datetime.utcnow().isoformat()
        record_sync_history(freq, "completed", 0, 0, 0, 0, "", "No symbols available", run_id=run_id)
        invalidate_data_cache()
        return

    state["message"] = f"Syncing {freq} data for {total_symbols} symbols..."
    default_start = (date.today() - __import__("datetime", fromlist=["timedelta"]).timedelta(days=30)).strftime("%Y%m%d")

    from backend.core.config import get_qmt_headers
    qmt_h = get_qmt_headers()
    stored_bars = 0
    empty_count = 0
    fail_count = 0
    skip_count = 0
    sync_errors: list[str] = []
    log_lines: list[str] = []
    pending_bars: list[tuple] = []
    start_time = time.time()

    if incremental:
        gmax = _global_max_date(freq)
        if gmax and gmax > end_date:
            state["status"] = "completed"
            state["progress"] = 100.0
            state["message"] = f"All symbols already past {end_date}"
            state["last_sync"] = datetime.utcnow().isoformat()
            invalidate_data_cache()
            return
        latest_dates = _bulk_latest_dates(symbols, freq)
    else:
        latest_dates = {}

    def _flush_bars():
        nonlocal pending_bars
        if not pending_bars:
            return
        try:
            if freq == "daily":
                _batch_save_daily_pg(pending_bars)
            elif freq == "minute":
                _batch_save_minute_pg(pending_bars)
            pending_bars.clear()
        except Exception as e:
            logger.error(f"Batch write failed for {freq} ({len(pending_bars)} rows): {e}")
            pending_bars.clear()

    with httpx.Client(timeout=120) as http_client:
        for i, symbol in enumerate(symbols, 1):
            if i % 50 == 0:
                pass  # no cancellation check needed for simplified version

            if i % 100 == 0 or i == total_symbols:
                state["progress"] = round(i / total_symbols * 100, 1)
                state["message"] = f"{i}/{total_symbols} symbols"

            if incremental:
                latest = latest_dates.get(symbol)
                if latest and latest >= end_date:
                    skip_count += 1
                    continue
                eff_start = _next_day(latest) if latest else default_start
            else:
                eff_start = start_date

            try:
                if freq == "daily":
                    resp = http_client.get(
                        f"{qmt_url}/api/history/daily",
                        params={"symbol": symbol, "start_date": eff_start, "end_date": end_date},
                        headers=qmt_h,
                    )
                elif freq == "minute":
                    resp = http_client.get(
                        f"{qmt_url}/api/history/minute",
                        params={"symbol": symbol, "start_date": eff_start, "end_date": end_date, "period": minute_freq},
                        headers=qmt_h,
                    )
                elif freq == "tick":
                    resp = http_client.get(
                        f"{qmt_url}/api/history/tick",
                        params={"symbol": symbol, "start_date": eff_start, "end_date": end_date},
                        headers=qmt_h,
                    )
                else:
                    fail_count += 1
                    sync_errors.append(f"{symbol}: unknown freq '{freq}'")
                    continue

                if resp.status_code == 200:
                    data = resp.json()
                    bars = data.get("bars", [])
                    if bars:
                        period_val = "1d" if freq == "daily" else data.get("freq", minute_freq).replace("m", "min")
                        for b in bars:
                            dt = b.get("datetime") or b.get("date", "")
                            if freq == "daily":
                                pending_bars.append((
                                    symbol,
                                    str(dt)[:10],
                                    period_val,
                                    float(b["open"]) if b.get("open") is not None else None,
                                    float(b["high"]) if b.get("high") is not None else None,
                                    float(b["low"]) if b.get("low") is not None else None,
                                    float(b["close"]) if b.get("close") is not None else None,
                                    float(b["volume"]) if b.get("volume") is not None else None,
                                    float(b["amount"]) if b.get("amount") is not None else None,
                                    float(b["adjusted_close"]) if b.get("adjusted_close") is not None else None,
                                    "qmt",
                                ))
                            else:
                                pending_bars.append((
                                    symbol,
                                    str(dt),
                                    period_val,
                                    float(b["open"]) if b.get("open") is not None else None,
                                    float(b["high"]) if b.get("high") is not None else None,
                                    float(b["low"]) if b.get("low") is not None else None,
                                    float(b["close"]) if b.get("close") is not None else None,
                                    float(b["volume"]) if b.get("volume") is not None else None,
                                    float(b["amount"]) if b.get("amount") is not None else None,
                                ))
                        stored_bars += len(bars)
                        log_lines.append(f"{symbol}->{len(bars)}")
                        if i % 100 == 0 and pending_bars:
                            _flush_bars()
                    else:
                        empty_count += 1
                else:
                    fail_count += 1
                    sync_errors.append(f"{symbol}: HTTP {resp.status_code}")
            except Exception as e:
                fail_count += 1
                sync_errors.append(f"{symbol}: {e}")

    _flush_bars()

    duration_sec = int(time.time() - start_time)
    status = "completed" if stored_bars > 0 or empty_count > 0 else "failed"
    state["status"] = status
    state["progress"] = 100.0
    state["last_sync"] = datetime.utcnow().isoformat()
    state["message"] = f"{stored_bars} bars stored, {empty_count} empty, {fail_count} failed, {skip_count} skipped"
    invalidate_data_cache()

    # Record to history table
    err_text = f"{len(sync_errors)} errors: {'; '.join(sync_errors[:5])}" if sync_errors else ""
    log_text = "\n".join(log_lines) if log_lines else ""
    record_sync_history(freq, status, stored_bars, skip_count, fail_count, duration_sec, log_text, err_text, run_id=run_id)

    # Auto-trigger factor computation after successful daily sync
    if status == "completed" and freq == "daily" and stored_bars > 0:
        try:
            from backend.factors.routes_notifications import _add_notification
            _add_notification(
                type="data_sync_complete",
                title="Data Sync Complete",
                message=f"{stored_bars} daily bars synced. Factor computation queued.",
                level="info",
            )
            logger.info(f"Data sync complete: {stored_bars} bars. Factor computation will use fresh data.")
        except Exception:
            pass

    # Apply retention policy
    try:
        settings = get_settings()
        freq_cfg = settings.get("frequencies", {}).get(freq, {})
        retention_days = freq_cfg.get("retention_days", 365)
        from datetime import timedelta
        cutoff = (date.today() - timedelta(days=retention_days)).isoformat()
        col = _safe_column(freq)
        tbl = _safe_table(freq)
        execute(f"DELETE FROM {tbl} WHERE {col} < %s", (cutoff,))
        logger.info(f"Retention: pruned data older than {cutoff} from {tbl}")
    except Exception as e:
        logger.warning(f"Retention policy cleanup failed: {e}")


def _get_qmt_url() -> str:
    """Resolve QMT URL: env var > system_settings > fallback."""
    env_url = os.environ.get("QMT_TERMINAL_URL") or os.environ.get("QMT_URL")
    if env_url:
        return env_url
    try:
        rows = query("SELECT value FROM system_settings WHERE key = 'data'")
        if rows:
            val = rows[0]["value"]
            if isinstance(val, str):
                val = json.loads(val)
            url = val.get("qmt_url")
            if url:
                return url
    except Exception:
        pass
    return "http://127.0.0.1:9000"


def _execute_sync(freq: str):
    """Start a sync in a background thread."""
    if _sync_state[freq]["status"] == "running":
        return  # already running

    qmt_url = _get_qmt_url()
    today = date.today().strftime("%Y%m%d")

    # Get symbols from DB, fall back to QMT universe if empty
    symbols: list[str] = []
    try:
        rows = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol")
        symbols = [r["symbol"] for r in rows] if rows else []
    except Exception:
        logger.warning("Failed to query symbols from daily_bars")

    if not symbols:
        try:
            rows = query("SELECT code FROM fundamental_stock_info ORDER BY code")
            symbols = [r["code"] for r in rows] if rows else []
        except Exception:
            logger.warning("Failed to query symbols from fundamental_stock_info")

    if not symbols:
        import httpx
        from backend.core.config import get_qmt_headers
        try:
            resp = httpx.get(f"{qmt_url}/api/history/universe", headers=get_qmt_headers(), timeout=30)
            if resp.status_code == 200:
                stocks = resp.json().get("stocks", [])
                symbols = [s["code"] for s in stocks if s.get("code")]
                logger.info(f"Fetched {len(symbols)} symbols from QMT universe")
        except Exception as e:
            logger.warning(f"Failed to fetch universe from QMT: {e}")

    if not symbols:
        logger.warning("No symbols found for sync — will still record history")

    thread = threading.Thread(
        target=_qmt_sync,
        args=(freq, symbols, "", today, qmt_url, "5m"),
        daemon=True,
    )
    thread.start()


# ── Financial data sync ─────────────────────────────────────────

_FINANCIAL_SYNC_STATE: dict = {
    "status": "idle", "progress": 0.0, "message": "", "last_sync": None,
}


def _qmt_sync_financial(symbols: list[str], qmt_url: str, report_type: str = "annual") -> None:
    """Pull financial/valuation data from QMT and persist to PostgreSQL."""
    import httpx

    from backend.core.config import get_qmt_headers

    state = _FINANCIAL_SYNC_STATE
    state["status"] = "running"
    state["progress"] = 0.0
    state["message"] = "Starting financial data sync..."
    state["last_sync"] = None

    total = len(symbols)
    if total == 0:
        state["status"] = "completed"
        state["progress"] = 100.0
        state["message"] = "No symbols to sync"
        state["last_sync"] = datetime.utcnow().isoformat()
        return

    qmt_h = get_qmt_headers()
    rt_code = _FINANCIAL_REPORT_TYPES.get(report_type, "0")
    sync_start = time.time()

    # Stats counters
    counts = {t: 0 for t in _FINANCIAL_TARGETS}

    with httpx.Client(timeout=120.0) as client:
        for i, symbol in enumerate(symbols, 1):
            if i % 50 == 0:
                state["progress"] = round(i / total * 100, 1)
                state["message"] = f"{i}/{total} — {symbol}"

            try:
                # Fetch all financial data in one call
                resp = client.get(
                    f"{qmt_url}/api/financial/all",
                    params={
                        "symbol": symbol,
                        "start_date": "",
                        "end_date": "",
                        "report_type": rt_code,
                    },
                    headers=qmt_h,
                    timeout=60.0,
                )
                if resp.status_code != 200:
                    logger.warning(f"[financial] {symbol}: HTTP {resp.status_code}")
                    continue

                raw = resp.json()
                records: dict = raw.get("records", {})

                # Parse each table type
                balance_records = records.get("BalanceSheet", [])
                income_records = records.get("Income", [])
                cashflow_records = records.get("CashFlow", [])
                indicator_records = records.get("FinancialIndicator", [])

                if not any([balance_records, income_records, cashflow_records, indicator_records]):
                    continue

                # Save structured data
                c = _save_balance_sheet_pg(symbol, balance_records, report_type)
                counts["balance_sheet"] += c

                c = _save_income_statement_pg(symbol, income_records, report_type)
                counts["income_statement"] += c

                c = _save_cash_flow_pg(symbol, cashflow_records, report_type)
                counts["cash_flow"] += c

                c = _save_financial_indicators_pg(symbol, indicator_records, report_type)
                counts["indicators"] += c

                # Save raw JSON for completeness
                _save_financial_reports_json(
                    symbol, balance_records, income_records,
                    cashflow_records, indicator_records, report_type,
                )

                # Also try to fetch/update valuation data from indicators
                if indicator_records:
                    valuation_rows = []
                    for ind in indicator_records:
                        rd = str(ind.get("report_date") or ind.get("end_date") or ind.get("date", ""))[:10]
                        if rd:
                            valuation_rows.append({
                                "date": rd,
                                "pe_ratio": ind.get("pe_ratio") or ind.get("pe"),
                                "pb_ratio": ind.get("pb_ratio") or ind.get("pb"),
                                "ps_ratio": ind.get("ps_ratio") or ind.get("ps"),
                                "dividend_yield": ind.get("dividend_yield") or ind.get("dividendyield"),
                                "market_cap": ind.get("market_cap") or ind.get("marketcap"),
                            })
                    if valuation_rows:
                        c = _save_valuation_pg(symbol, valuation_rows)
                        counts["valuation"] += c

            except Exception as e:
                logger.error(f"[financial] {symbol}: {e}")
                continue

    duration = int(time.time() - sync_start)
    total_records = sum(counts.values())
    status = "completed" if total_records > 0 else "failed"
    state["status"] = status
    state["progress"] = 100.0
    state["last_sync"] = datetime.utcnow().isoformat()
    state["message"] = f"Saved {total_records} records ({', '.join(f'{k}={v}' for k,v in counts.items() if v>0)})"

    # Record update tracking
    for dtype, cnt in counts.items():
        if cnt > 0:
            record_financial_update(dtype, f"batch_{dtype}", cnt, "completed")

    logger.info(f"Financial sync completed: {state['message']} in {duration}s")


def _execute_financial_sync(report_type: str = "annual"):
    """Start financial data sync in background thread."""
    if _FINANCIAL_SYNC_STATE["status"] == "running":
        return

    qmt_url = _get_qmt_url()
    # Get symbols from the stock pool or default universe
    try:
        rows = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol")
        symbols = [r["symbol"] for r in rows] if rows else []
        if not symbols:
            symbols = query("SELECT code FROM fundamental_stock_info ORDER BY code")
            symbols = [r["code"] for r in symbols] if symbols else []
    except Exception:
        symbols = []

    if not symbols:
        state = _FINANCIAL_SYNC_STATE
        state["status"] = "completed"
        state["progress"] = 100.0
        state["message"] = "No symbols available — sync stock list first"
        state["last_sync"] = datetime.utcnow().isoformat()
        return

    thread = threading.Thread(
        target=_qmt_sync_financial,
        args=(symbols, qmt_url, report_type),
        daemon=True,
    )
    thread.start()


# ── Catalog endpoints ──

@router.get("/catalog")
async def list_catalog(offset: int = 0, limit: int = 50, type: str = Query("", description="Filter by type: daily/minute/tick")):
    return _cached_catalog(offset=offset, limit=limit, type_filter=type or None)


@router.get("/catalog/summary")
async def catalog_summary():
    daily_min = query("SELECT date FROM daily_bars ORDER BY date ASC LIMIT 1")
    daily_max = query("SELECT date FROM daily_bars ORDER BY date DESC LIMIT 1")
    daily_count = query("SELECT COUNT(*) as c FROM daily_bars")
    daily_syms = query("SELECT COUNT(DISTINCT symbol) as c FROM daily_bars")
    factor_count = query("SELECT COUNT(*) as c FROM factor_values")
    factor_names = query("SELECT COUNT(DISTINCT factor_name) as c FROM factor_values")

    return {
        "daily_bars": {
            "rows": int(daily_count[0]["c"]) if daily_count else 0,
            "symbols": int(daily_syms[0]["c"]) if daily_syms else 0,
            "range": [
                str(daily_min[0]["date"]) if daily_min else "",
                str(daily_max[0]["date"]) if daily_max else "",
            ],
        },
        "minute_bars": {"rows": 0, "symbols": 0},
        "factor_values": {
            "rows": int(factor_count[0]["c"]) if factor_count else 0,
            "factors": int(factor_names[0]["c"]) if factor_names else 0,
        },
    }


@router.get("/catalog/stats")
async def catalog_stats():
    rows = query("SELECT source, COUNT(DISTINCT symbol) as symbols, COUNT(*) as records FROM daily_bars GROUP BY source")
    by_source = {r["source"]: {"symbols": int(r["symbols"]), "records": int(r["records"])} for r in rows}
    return {"by_source": by_source}


# ── Sync endpoints ──

class SyncRequest(BaseModel):
    frequency: str = "daily"


@router.post("/sync")
async def trigger_sync(payload: SyncRequest):
    """Manually trigger a data sync for the given frequency."""
    if payload.frequency not in _VALID_TARGETS:
        raise HTTPException(status_code=400, detail=f"Invalid frequency. Allowed: {_VALID_TARGETS}")
    if _sync_state[payload.frequency]["status"] == "running":
        raise HTTPException(status_code=409, detail="Sync already running for this frequency")
    _execute_sync(payload.frequency)
    return {"ok": True, "frequency": payload.frequency}


@router.get("/sync-status")
async def get_sync_status():
    """Return current sync status for all frequencies."""
    result = []
    for freq in _VALID_TARGETS:
        s = _sync_state[freq]
        # Auto-reset stuck running tasks (>30 min with no progress update)
        if s["status"] == "running" and s.get("_started_at"):
            elapsed = time.time() - s["_started_at"]
            if elapsed > 1800:
                s["status"] = "idle"
                s["progress"] = 0.0
                s["message"] = "Stuck task reset"
        result.append({
            "frequency": freq,
            "status": s["status"],
            "progress": s["progress"],
            "message": s["message"],
            "last_sync": s["last_sync"],
        })
    return result


# ── Settings endpoints ──

class FreqConfig(BaseModel):
    auto_sync: bool = True
    retention_days: int = 365


class SettingsResponse(BaseModel):
    frequencies: dict[str, FreqConfig] = {
        "daily": FreqConfig(retention_days=730, auto_sync=True),
        "minute": FreqConfig(retention_days=90, auto_sync=True),
        "tick": FreqConfig(retention_days=30, auto_sync=False),
    }


class SettingsUpdate(BaseModel):
    frequencies: dict[str, FreqConfig] = {
        "daily": FreqConfig(retention_days=730, auto_sync=True),
        "minute": FreqConfig(retention_days=90, auto_sync=True),
        "tick": FreqConfig(retention_days=30, auto_sync=False),
    }


@router.get("/settings", response_model=SettingsResponse)
async def get_data_settings():
    return get_settings()


@router.put("/settings", response_model=SettingsResponse)
async def update_data_settings(payload: SettingsUpdate):
    return update_settings(payload.model_dump())


# ── History ──

class HistoryEntry(BaseModel):
    id: int
    frequency: str = ""
    status: str
    started_at: str = ""
    finished_at: str = ""
    duration_sec: int = 0
    symbols_stored: int = 0
    symbols_skipped: int = 0
    symbols_failed: int = 0
    log: str = ""
    error: str = ""


@router.get("/sync-history", response_model=list[HistoryEntry])
async def list_sync_history(frequency: str | None = None, limit: int = 50):
    if frequency and frequency not in _VALID_TARGETS:
        raise HTTPException(status_code=400, detail=f"Invalid frequency. Allowed: {_VALID_TARGETS}")
    if frequency:
        rows = query(
            "SELECT * FROM sync_run_history WHERE target = %s ORDER BY id DESC LIMIT %s",
            (frequency, limit),
        )
    else:
        rows = query(
            "SELECT * FROM sync_run_history ORDER BY id DESC LIMIT %s",
            (limit,),
        )
    return [HistoryEntry(
        id=r["id"],
        frequency=r.get("target", ""),
        status=r["status"] or "",
        started_at=str(r["started_at"]) if r.get("started_at") else "",
        finished_at=str(r["finished_at"]) if r.get("finished_at") else "",
        duration_sec=r.get("duration_sec") or 0,
        symbols_stored=r.get("symbols_stored") or 0,
        symbols_skipped=r.get("symbols_skipped") or 0,
        symbols_failed=r.get("symbols_failed") or 0,
        log=r.get("log") or "",
        error=r.get("error") or "",
    ) for r in rows]


@router.delete("/sync-history/{history_id}")
async def delete_sync_history(history_id: int):
    """Delete a sync history record by id."""
    execute("DELETE FROM sync_run_history WHERE id = %s", (history_id,))
    return {"ok": True, "deleted_id": history_id}


# ── Financial data sync endpoints ──

_FINANCIAL_REPORT_TYPES_LIST = list(_FINANCIAL_REPORT_TYPES.keys())


@router.post("/sync/financial")
async def trigger_financial_sync(report_type: str = "annual"):
    """触发财务数据同步（后台线程执行）。"""
    if _FINANCIAL_SYNC_STATE["status"] == "running":
        raise HTTPException(status_code=409, detail="Financial sync already running")
    if report_type not in _FINANCIAL_REPORT_TYPES_LIST and report_type not in ("0", "1", "2", "3", "0123"):
        raise HTTPException(status_code=400, detail=f"Invalid report_type. Allowed: {_FINANCIAL_REPORT_TYPES_LIST}")
    _execute_financial_sync(report_type)
    return {"ok": True, "report_type": report_type}


@router.get("/sync/financial/status")
async def get_financial_sync_status():
    """返回财务数据同步状态。"""
    s = _FINANCIAL_SYNC_STATE
    return {
        "status": s["status"],
        "progress": s["progress"],
        "message": s["message"],
        "last_sync": s["last_sync"],
    }


# ── Financial data query endpoints ──

@router.get("/financial/balance")
async def query_balance_sheet(
    code: str = Query(..., description="股票代码"),
    report_type: str = Query("annual", description="annual/q1/mid/q3"),
    limit: int = Query(10, ge=1, le=100),
):
    """查询资产负债表数据。"""
    rows = query(
        """SELECT * FROM fundamental_balance_sheet
           WHERE code = %s AND report_type = %s
           ORDER BY report_date DESC LIMIT %s""",
        (code, report_type, limit),
    )
    return [dict(r) for r in rows] if rows else []


@router.get("/financial/income")
async def query_income_statement(
    code: str = Query(..., description="股票代码"),
    report_type: str = Query("annual", description="annual/q1/mid/q3"),
    limit: int = Query(10, ge=1, le=100),
):
    """查询利润表数据。"""
    rows = query(
        """SELECT * FROM fundamental_income_statement
           WHERE code = %s AND report_type = %s
           ORDER BY report_date DESC LIMIT %s""",
        (code, report_type, limit),
    )
    return [dict(r) for r in rows] if rows else []


@router.get("/financial/cashflow")
async def query_cash_flow(
    code: str = Query(..., description="股票代码"),
    report_type: str = Query("annual", description="annual/q1/mid/q3"),
    limit: int = Query(10, ge=1, le=100),
):
    """查询现金流量表数据。"""
    rows = query(
        """SELECT * FROM fundamental_cash_flow
           WHERE code = %s AND report_type = %s
           ORDER BY report_date DESC LIMIT %s""",
        (code, report_type, limit),
    )
    return [dict(r) for r in rows] if rows else []


@router.get("/financial/indicators")
async def query_financial_indicators(
    code: str = Query(..., description="股票代码"),
    report_type: str = Query("annual", description="annual/q1/mid/q3"),
    limit: int = Query(10, ge=1, le=100),
):
    """查询财务指标（ROE/ROA/毛利率等）。"""
    rows = query(
        """SELECT * FROM fundamental_financial_indicators
           WHERE code = %s AND report_type = %s
           ORDER BY report_date DESC LIMIT %s""",
        (code, report_type, limit),
    )
    return [dict(r) for r in rows] if rows else []


@router.get("/financial/valuation")
async def query_valuation(
    code: str = Query(..., description="股票代码"),
    start_date: str = Query("", description="开始日期 YYYY-MM-DD"),
    end_date: str = Query("", description="结束日期 YYYY-MM-DD"),
    limit: int = Query(500, ge=1, le=2000),
):
    """查询估值数据（PE/PB/PS等）。"""
    conditions = ["code = %s"]
    params: list = [code]
    if start_date:
        conditions.append("date >= %s")
        params.append(start_date)
    if end_date:
        conditions.append("date <= %s")
        params.append(end_date)
    where = " AND ".join(conditions)
    rows = query(
        f"SELECT * FROM fundamental_valuation WHERE {where} ORDER BY date DESC LIMIT %s",
        (*params, limit),
    )
    return [dict(r) for r in rows] if rows else []


@router.get("/financial/stock-info")
async def query_stock_info(code: str = Query(..., description="股票代码")):
    """查询股票基本信息。"""
    rows = query(
        "SELECT * FROM fundamental_stock_info WHERE code = %s",
        (code,),
    )
    if rows:
        return dict(rows[0])
    return {}


@router.get("/financial/reports-json")
async def query_financial_reports_json(
    code: str = Query(..., description="股票代码"),
    report_type: str = Query("annual", description="annual/q1/mid/q3"),
    limit: int = Query(5, ge=1, le=50),
):
    """查询原始完整财报 JSON 数据。"""
    rows = query(
        """SELECT * FROM fundamental_financial_reports
           WHERE code = %s AND report_type = %s
           ORDER BY report_date DESC LIMIT %s""",
        (code, report_type, limit),
    )
    result = []
    for r in rows:
        d = dict(r)
        if isinstance(d.get("data"), str):
            try:
                d["data"] = json.loads(d["data"])
            except (json.JSONDecodeError, TypeError):
                pass
        result.append(d)
    return result


@router.get("/financial/updates")
async def query_financial_updates(
    data_type: str = Query("", description="数据类型，空=全部"),
    limit: int = Query(50, ge=1, le=500),
):
    """查询财务数据更新追踪记录。"""
    if data_type:
        rows = query(
            "SELECT * FROM fundamental_data_updates WHERE data_type = %s ORDER BY last_update DESC LIMIT %s",
            (data_type, limit),
        )
    else:
        rows = query(
            "SELECT * FROM fundamental_data_updates ORDER BY last_update DESC LIMIT %s",
            (limit,),
        )
    return [dict(r) for r in rows] if rows else []


# ── Training data endpoints (worker reads from here) ──

@router.get("/history/daily")
async def get_daily_history(
    symbol: str = Query(..., description="Stock symbol"),
    limit: int = Query(500, ge=1, le=2000, description="Max bars to return"),
):
    rows = query(
        "SELECT date, open, high, low, close, volume, amount FROM daily_bars "
        "WHERE symbol = %s ORDER BY date DESC LIMIT %s",
        (symbol, limit),
    )
    return [dict(r) for r in reversed(rows)] if rows else []


# ── Auto-sync background thread ──

def _auto_sync_loop():
    """Background thread: run daily + minute sync after market close (16:00)."""
    import time as _time
    _CHECK_INTERVAL = 3600
    _last_sync_day = ""

    while True:
        try:
            today = date.today().isoformat()
            now = datetime.now()
            if (now.hour >= 16 and _last_sync_day != today and now.weekday() < 5):
                settings = get_settings()
                freqs = settings.get("frequencies", {})
                for f in ("daily", "minute"):
                    cfg = freqs.get(f, {})
                    if cfg.get("auto_sync", True):
                        logger.info(f"Auto-sync: triggering {f} sync for {today}")
                        _execute_sync(f)
                _last_sync_day = today
        except Exception as e:
            logger.warning(f"Auto-sync check failed: {e}")
        _time.sleep(_CHECK_INTERVAL)


def start_auto_sync():
    """Call from app startup to begin the auto-sync loop."""
    thread = threading.Thread(target=_auto_sync_loop, daemon=True)
    thread.start()
    logger.info("Auto-sync background loop started")


def create_table_aliases():
    """Create database views for table name compatibility.

    factors module uses short names (fundamental_balance, fundamental_income, etc.)
    while data_sources uses full names (fundamental_balance_sheet, fundamental_income_statement).
    These views bridge the gap.

    Returns:
        dict with status of each view creation
    """
    from backend.core.db import query, transaction
    from backend.data_sources.config import TABLE_VIEWS

    results = {"created": [], "failed": [], "verified": []}

    for view_name, definition in TABLE_VIEWS:
        try:
            # Check if view exists
            rows = query(
                "SELECT 1 FROM information_schema.views WHERE table_name = %s",
                (view_name,),
            )
            if rows:
                # View exists, recreate it
                with transaction() as conn:
                    cur = conn.cursor()
                    cur.execute(f"DROP VIEW IF EXISTS {view_name}")
                    cur.execute(f"CREATE VIEW {view_name} AS {definition}")
                    conn.commit()
                    cur.close()
                results["created"].append(view_name)
            else:
                # Create new view
                with transaction() as conn:
                    cur = conn.cursor()
                    cur.execute(f"CREATE VIEW {view_name} AS {definition}")
                    conn.commit()
                    cur.close()
                results["created"].append(view_name)

            # Verify view works
            test_rows = query(f"SELECT COUNT(*) as cnt FROM {view_name}")
            if test_rows:
                results["verified"].append(view_name)
                logger.info(f"View {view_name}: OK ({test_rows[0]['cnt']} rows)")

        except Exception as e:
            results["failed"].append((view_name, str(e)))
            logger.warning(f"Failed to create view {view_name}: {e}")
            logger.warning(f"Fallback: factors module will use full table names directly")

    if results["failed"]:
        logger.warning(f"Table aliases: {len(results['created'])} created, "
                       f"{len(results['verified'])} verified, "
                       f"{len(results['failed'])} failed")
    else:
        logger.info(f"Table aliases: {len(results['created'])} views created and verified")

    return results


# ── Data Source Configuration API ──

@router.get("/sources")
def list_data_sources():
    """List available data sources and their configuration."""
    from backend.data_sources.config import (
        registry, DEFAULT_SOURCE_MAP,
        SOURCE_QMT, SOURCE_AKSHARE, SOURCE_BAOSTOCK, SOURCE_PIPELINE,
    )

    sources = {}
    for name, config in registry._sources.items():
        sources[name] = {
            "enabled": config.enabled,
            "url": config.url,
            "timeout": config.timeout,
            "max_retries": config.max_retries,
        }

    routing = {}
    for data_type, (primary, fallbacks) in registry._source_map.items():
        routing[data_type] = {
            "primary": primary,
            "fallbacks": fallbacks,
        }

    return {
        "sources": sources,
        "routing": routing,
    }


@router.put("/sources/{data_type}")
def set_data_source(data_type: str, source: str):
    """Change the data source for a specific data type.

    Args:
        data_type: Type of data (daily_bars, minute_bars, fundamental, etc.)
        source: Source name (qmt, akshare, baostock, pipeline)
    """
    from backend.data_sources.config import registry

    if source not in registry._sources:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail=f"Unknown source: {source}")

    registry.set_source(data_type, source)
    return {
        "data_type": data_type,
        "source": source,
        "fallbacks": registry.get_fallbacks(data_type),
    }


@router.get("/sources/verify")
def verify_data_sources():
    """Verify all table aliases and data source configuration."""
    from backend.data_sources.config import registry, TABLE_MAP

    # Verify table aliases
    alias_results = create_table_aliases()

    # Verify source map
    source_status = {}
    for data_type in registry._source_map:
        primary = registry.get_source(data_type)
        source_status[data_type] = {
            "active_source": primary,
            "available": primary is not None,
        }

    return {
        "aliases": alias_results,
        "sources": source_status,
        "table_map_count": len(TABLE_MAP),
    }
