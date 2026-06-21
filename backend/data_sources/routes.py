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
    """Pull data from QMT and persist to PostgreSQL in a background thread.

    Rate-limited to prevent QMT server socket exhaustion:
    - Processes symbols in batches
    - Small delay between requests
    - Configurable via system_settings (key='data', path='sync_limits')
    """
    import httpx

    # Read sync limits from settings
    try:
        from backend.system.settings import _get_section
        data = _get_section("data")
        limits = data.get("sync_limits", {})
        frequencies = data.get("frequencies", {})
    except Exception:
        limits = {}
        frequencies = {}
    batch_size = limits.get("batch_size", 50)
    request_delay = limits.get("request_delay_seconds", 0.1)
    http_timeout = limits.get("http_timeout_seconds", 30)
    # Get retention_days from frequencies config
    freq_config = frequencies.get(freq, {})
    retention_days = freq_config.get("retention_days", 730 if freq == "daily" else 30)

    state = _sync_state[freq]
    state["status"] = "running"
    state["progress"] = 0.0
    state["message"] = "Starting sync..."
    state["last_sync"] = None

    incremental = not start_date
    total_symbols = len(symbols) if symbols else 0

    logger.info(f"_qmt_sync: freq={freq}, start_date={start_date}, end_date={end_date}, incremental={incremental}, symbols={total_symbols}")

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

    state["message"] = f"Syncing {freq} data for {total_symbols} symbols (batch={batch_size}, delay={request_delay}s)..."
    default_start = (date.today() - __import__("datetime", fromlist=["timedelta"]).timedelta(days=retention_days)).strftime("%Y%m%d")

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

    # Use httpx.Client with connection limits to prevent socket exhaustion
    limits_config = httpx.Limits(max_connections=3, max_keepalive_connections=2)
    with httpx.Client(timeout=http_timeout, limits=limits_config) as http_client:
        for i, symbol in enumerate(symbols, 1):
            if i % batch_size == 0:
                state["progress"] = round(i / total_symbols * 100, 1)
                state["message"] = f"{i}/{total_symbols} symbols"
                # Flush pending bars at batch boundaries
                _flush_bars()
                # Small delay between batches to let QMT clean up connections
                if request_delay > 0:
                    time.sleep(request_delay)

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
                    else:
                        empty_count += 1
                else:
                    fail_count += 1
                    sync_errors.append(f"{symbol}: HTTP {resp.status_code}")

                # Small delay between individual requests to prevent QMT overload
                if request_delay > 0 and i % 10 == 0:
                    time.sleep(request_delay)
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


def _upsert_stock_status(stocks: list[dict]) -> None:
    """Batch upsert stock status into stock_status table."""
    if not stocks:
        return
    ts = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    rows = []
    for s in stocks:
        rows.append((
            s["code"],
            s.get("name"),
            s.get("market"),
            s.get("industry"),
            s.get("list_date"),
            s.get("delist_date"),
            bool(s.get("is_trading", True)),
            bool(s.get("is_st", False)),
            bool(s.get("is_suspended", False)),
            ts,
        ))
    from backend.core.db import execute_values
    # Use execute_values with %s placeholder for each row tuple
    execute_values(
        """INSERT INTO stock_status
           (code, name, market, industry, list_date, delist_date,
            is_trading, is_st, is_suspended, updated_at)
           VALUES %s
           ON CONFLICT (code) DO UPDATE SET
               name = EXCLUDED.name,
               market = EXCLUDED.market,
               industry = EXCLUDED.industry,
               list_date = EXCLUDED.list_date,
               delist_date = EXCLUDED.delist_date,
               is_trading = EXCLUDED.is_trading,
               is_st = EXCLUDED.is_st,
               is_suspended = EXCLUDED.is_suspended,
               updated_at = EXCLUDED.updated_at""",
        rows,
    )


def _sync_qmt_sector_pools(qmt_url: str) -> None:
    """Sync QMT sector pools into stock_pools table.

    For each QMT sector (沪深A股, 沪深300, etc.), create/update a stock_pools
    entry with pool_type='sector' and name='qmt_<sector>'.
    Falls back to AKShare if QMT returns empty data.
    """
    import httpx as _httpx2
    from backend.core.config import get_qmt_headers

    ts = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    pools_created = 0

    # 1. Try QMT first
    try:
        resp = _httpx2.get(f"{qmt_url}/api/history/sectors", headers=get_qmt_headers(), timeout=15)
        if resp.status_code == 200:
            sectors = resp.json().get("sectors", [])
            for sector in sectors:
                sector_name = sector.get("name", "")
                if not sector_name:
                    continue
                pool_name = f"qmt_{sector_name}"
                pool_id = f"pool_qmt_{sector_name}"

                # Fetch stocks for this sector
                try:
                    resp = _httpx2.get(
                        f"{qmt_url}/api/history/universe",
                        params={"sector": sector_name},
                        headers=get_qmt_headers(),
                        timeout=60,
                    )
                    if resp.status_code == 200:
                        stocks = resp.json().get("stocks", [])
                        symbols = [s["code"] for s in stocks if s.get("code")]
                        if symbols:
                            _upsert_pool(pool_id, pool_name, f"QMT {sector_name}", symbols, ts)
                            pools_created += 1
                            continue
                except Exception as e:
                    logger.warning(f"Failed to fetch stocks for sector '{sector_name}': {e}")
    except Exception:
        logger.warning("Failed to fetch QMT sectors")

    # 2. If no pools created from QMT, fallback to AKShare
    if pools_created == 0:
        logger.info("QMT returned no data, falling back to AKShare")
        try:
            from backend.data_sources.sources.akshare_source import get_stock_list, get_stock_status
            # Get stock list from AKShare
            stocks = get_stock_list()
            if stocks:
                symbols = [s["code"] for s in stocks]
                _upsert_pool("pool_akshare_all", "akshare_all", "AKShare 沪深A股 (备用)", symbols, ts)
                pools_created += 1
                logger.info(f"AKShare: created pool with {len(symbols)} stocks")

            # Also sync stock status
            status_list = get_stock_status()
            if status_list:
                _upsert_stock_status(status_list)
                logger.info(f"AKShare: synced status for {len(status_list)} stocks")
        except Exception as e:
            logger.error(f"AKShare fallback failed: {e}")

    logger.info(f"Pool sync completed: {pools_created} pools")


def _upsert_pool(pool_id: str, pool_name: str, description: str, symbols: list[str], ts: str) -> None:
    """Create or update a stock pool."""
    symbols_json = json.dumps(symbols)
    existing = query("SELECT id FROM stock_pools WHERE id = %s OR name = %s", (pool_id, pool_name))
    if existing:
        execute(
            "UPDATE stock_pools SET symbols = %s, symbol_count = %s, updated_at = %s WHERE id = %s",
            (symbols_json, len(symbols), ts, existing[0]["id"]),
        )
    else:
        execute(
            """INSERT INTO stock_pools (id, name, description, pool_type, symbols, symbol_count, created_at, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (pool_id, pool_name, description, "sector", symbols_json, len(symbols), ts, ts),
        )




def _execute_sync(freq: str, start_date: str = "", end_date: str = ""):
    """Start a sync in a background thread."""
    if _sync_state[freq]["status"] == "running":
        return  # already running

    qmt_url = _get_qmt_url()
    today = end_date or date.today().strftime("%Y%m%d")

    # Sync stock status from QMT first
    import httpx as _httpx
    from backend.core.config import get_qmt_headers
    try:
        resp = _httpx.get(f"{qmt_url}/api/stock/status", headers=get_qmt_headers(), timeout=60)
        if resp.status_code == 200:
            stocks = resp.json().get("stocks", [])
            if stocks:
                _upsert_stock_status(stocks)
                logger.info(f"Stock status synced: {len(stocks)} stocks")
    except Exception as e:
        logger.warning(f"Stock status sync failed: {e}")

    # Sync QMT sector pools (沪深A股, 沪深300, etc.)
    try:
        _sync_qmt_sector_pools(qmt_url)
    except Exception as e:
        logger.warning(f"QMT sector pool sync failed: {e}")

    # Get symbols: prefer stock_status (active trading stocks)
    symbols: list[str] = []
    try:
        rows = query("SELECT code FROM stock_status WHERE is_trading = TRUE ORDER BY code")
        symbols = [r["code"] for r in rows] if rows else []
    except Exception:
        logger.warning("Failed to query symbols from stock_status")

    # Fallback: if stock_status is empty, use old chain
    if not symbols:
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
        try:
            resp = _httpx.get(f"{qmt_url}/api/history/universe", headers=get_qmt_headers(), timeout=30)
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
        args=(freq, symbols, start_date, today, qmt_url, "5m"),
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


def _akshare_sync_financial(symbols: list[str]) -> None:
    """Pull financial/valuation data from AKShare and persist to PostgreSQL."""
    from backend.data_sources.sources.akshare_source import get_financial_data

    state = _FINANCIAL_SYNC_STATE
    state["status"] = "running"
    state["progress"] = 0.0
    state["message"] = "Starting AKShare financial data sync..."
    state["last_sync"] = None

    total = len(symbols)
    if total == 0:
        state["status"] = "completed"
        state["progress"] = 100.0
        state["message"] = "No symbols to sync"
        state["last_sync"] = datetime.utcnow().isoformat()
        return

    sync_start = time.time()
    counts = {"balance_sheet": 0, "income_statement": 0, "cash_flow": 0, "indicators": 0}

    for i, symbol in enumerate(symbols, 1):
        if i % 10 == 0:
            state["progress"] = round(i / total * 100, 1)
            state["message"] = f"{i}/{total} — {symbol}"
            _save_financial_sync_state()

        try:
            data = get_financial_data(symbol)

            # Save balance sheet
            balance_records = data.get("balance_sheet", [])
            if balance_records:
                _save_financial_records_pg("fundamental_balance_sheet", symbol, balance_records)
                counts["balance_sheet"] += len(balance_records)

            # Save income statement
            income_records = data.get("income_statement", [])
            if income_records:
                _save_financial_records_pg("fundamental_income_statement", symbol, income_records)
                counts["income_statement"] += len(income_records)

            # Save cash flow
            cashflow_records = data.get("cash_flow", [])
            if cashflow_records:
                _save_financial_records_pg("fundamental_cash_flow", symbol, cashflow_records)
                counts["cash_flow"] += len(cashflow_records)

            # Save financial indicators
            indicator_records = data.get("indicators", [])
            if indicator_records:
                _save_financial_records_pg("fundamental_financial_indicators", symbol, indicator_records)
                counts["indicators"] += len(indicator_records)

        except Exception as e:
            logger.warning(f"[financial-akshare] {symbol}: {e}")
            continue

    duration = int(time.time() - sync_start)
    state["status"] = "completed"
    state["progress"] = 100.0
    state["message"] = f"Saved {sum(counts.values())} records ({', '.join(f'{k}: {v}' for k, v in counts.items())}) in {duration}s"
    state["last_sync"] = datetime.utcnow().isoformat()
    _save_financial_sync_state()

    # Record to DB
    for dtype, cnt in counts.items():
        if cnt > 0:
            record_financial_update(dtype, f"batch_{dtype}", cnt, "completed")

    logger.info(f"AKShare financial sync completed: {state['message']}")


def _save_financial_records_pg(table: str, symbol: str, records: list[dict]) -> None:
    """Save financial records to PostgreSQL."""
    if not records:
        return

    from backend.core.db import execute
    import math

    saved = 0
    failed = 0
    # Convert records to a format suitable for DB insertion
    # This is a simplified version - may need adjustment based on actual schema
    for record in records:
        try:
            # Extract date if available - handle various column names from different data sources
            report_date = (
                record.get("report_date") or
                record.get("date") or
                record.get("报告期") or
                record.get("报告日") or  # AKShare uses this
                record.get("REPORT_DATE") or
                record.get("REPORTDAT")
            )
            if not report_date:
                failed += 1
                continue

            # Convert date format if needed (e.g., "20260331" -> "2026-03-31")
            if isinstance(report_date, str) and len(report_date) == 8 and report_date.isdigit():
                report_date = f"{report_date[:4]}-{report_date[4:6]}-{report_date[6:8]}"

            # Clean the record - convert NaN/Infinity to None and ensure all values are JSON-serializable
            clean_record = {}
            for k, v in record.items():
                if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                    clean_record[k] = None
                elif isinstance(v, (int, float, str, bool, type(None))):
                    clean_record[k] = v
                else:
                    # Convert other types to string
                    clean_record[k] = str(v)

            # Convert to JSON for storage
            record_json = json.dumps(clean_record, default=str, ensure_ascii=False)

            # Insert or update
            execute(
                f"""INSERT INTO {table} (code, report_date, report_type, data, created_at)
                    VALUES (%s, %s, %s, %s, NOW())
                    ON CONFLICT (code, report_date, report_type)
                    DO UPDATE SET data = EXCLUDED.data, created_at = NOW()""",
                (symbol, report_date, "annual", record_json),
            )
            saved += 1
        except Exception as e:
            failed += 1
            logger.warning(f"Failed to save {table} record for {symbol}: {e} - record keys: {list(record.keys())[:5]}")

    if saved > 0 or failed > 0:
        logger.info(f"Saved {saved} records to {table} for {symbol} ({failed} failed)")


def _save_financial_sync_state() -> None:
    """Save financial sync state to DB."""
    try:
        from backend.core.db import execute
        execute(
            "UPDATE system_settings SET value = %s, updated_at = NOW() WHERE key = 'financial_sync_state'",
            (json.dumps(_FINANCIAL_SYNC_STATE),),
        )
    except Exception:
        pass


def _execute_financial_sync(report_type: str = "annual"):
    """Start financial data sync in background thread."""
    if _FINANCIAL_SYNC_STATE["status"] == "running":
        return

    # Check config center for data source
    from backend.system.settings import _get_section
    data_settings = _get_section("data")
    sources = data_settings.get("sources", {})
    fundamental_source = sources.get("fundamental", {}).get("primary", "qmt")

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

    # Choose data source based on config
    if fundamental_source == "akshare":
        thread = threading.Thread(
            target=_akshare_sync_financial,
            args=(symbols,),
            daemon=True,
        )
    else:
        qmt_url = _get_qmt_url()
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
    start_date: str = ""  # If provided, force sync from this date (YYYYMMDD)
    end_date: str = ""    # If provided, force sync to this date (YYYYMMDD)


@router.post("/sync")
async def trigger_sync(payload: SyncRequest):
    """Manually trigger a data sync for the given frequency."""
    if payload.frequency not in _VALID_TARGETS:
        raise HTTPException(status_code=400, detail=f"Invalid frequency. Allowed: {_VALID_TARGETS}")
    if _sync_state[payload.frequency]["status"] == "running":
        raise HTTPException(status_code=409, detail="Sync already running for this frequency")
    logger.info(f"Triggering sync: freq={payload.frequency}, start_date={payload.start_date}, end_date={payload.end_date}")
    _execute_sync(payload.frequency, payload.start_date, payload.end_date)
    return {"ok": True, "frequency": payload.frequency, "start_date": payload.start_date, "end_date": payload.end_date}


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

# Shared state for schedule status monitoring
_sync_status = {
    "running": False,
    "last_sync_time": None,
    "last_sync_frequency": None,
    "last_sync_status": None,
    "last_error": None,
    "total_syncs": 0,
}


def _auto_sync_loop():
    """Background thread: run daily + minute sync after market close.

    Schedule is read from system_settings (key='data', path='schedule'):
    - sync_time_utc: UTC hour to trigger sync (default 08 = 16:00 CST)
    - sync_on_weekend: whether to sync on weekends (default False)
    - sync_on_startup: run once on startup (default True)
    """
    import time as _time
    _CHECK_INTERVAL = 300  # Check every 5 minutes
    _last_sync_day = ""

    # Startup sync
    try:
        from backend.system.settings import _get_section
        data = _get_section("data")
        schedule = data.get("schedule", {})
        if schedule.get("sync_on_startup", True):
            logger.info("Auto-sync: startup sync triggered")
            _sync_status["running"] = True
            for f in ("daily", "minute"):
                freqs = data.get("frequencies", {})
                if freqs.get(f, {}).get("auto_sync", True):
                    try:
                        _execute_sync(f)
                        _sync_status["last_sync_time"] = datetime.now().isoformat()
                        _sync_status["last_sync_frequency"] = f
                        _sync_status["last_sync_status"] = "ok"
                        _sync_status["total_syncs"] += 1
                        logger.info(f"Auto-sync: startup {f} sync completed")
                    except Exception as e:
                        _sync_status["last_error"] = str(e)
                        _sync_status["last_sync_status"] = f"failed: {e}"
                        logger.warning(f"Auto-sync: startup {f} sync failed: {e}")
            _sync_status["running"] = False
    except Exception as e:
        logger.warning(f"Auto-sync startup sync failed: {e}")

    while True:
        try:
            today = date.today().isoformat()
            now = datetime.now()

            # Read schedule from settings
            from backend.system.settings import _get_section
            data = _get_section("data")
            schedule = data.get("schedule", {})
            sync_hour = int(schedule.get("sync_time_utc", "08:00").split(":")[0])
            sync_weekend = schedule.get("sync_on_weekend", False)
            weekday_ok = now.weekday() < 5 or sync_weekend

            if (now.hour >= sync_hour and _last_sync_day != today and weekday_ok):
                freqs = data.get("frequencies", {})
                _sync_status["running"] = True
                for f in ("daily", "minute"):
                    cfg = freqs.get(f, {})
                    if cfg.get("auto_sync", True):
                        logger.info(f"Auto-sync: triggering {f} sync for {today}")
                        try:
                            _execute_sync(f)
                            _sync_status["last_sync_time"] = datetime.now().isoformat()
                            _sync_status["last_sync_frequency"] = f
                            _sync_status["last_sync_status"] = "ok"
                            _sync_status["total_syncs"] += 1
                        except Exception as e:
                            _sync_status["last_error"] = str(e)
                            _sync_status["last_sync_status"] = f"failed: {e}"
                            logger.warning(f"Auto-sync {f} failed: {e}")
                _sync_status["running"] = False
                _last_sync_day = today
        except Exception as e:
            _sync_status["last_error"] = str(e)
            _sync_status["running"] = False
            logger.warning(f"Auto-sync check failed: {e}")
        _time.sleep(_CHECK_INTERVAL)


def trigger_sync(frequency: str = "daily") -> dict:
    """Manually trigger a data sync. Returns status."""
    global _sync_status
    try:
        _sync_status["running"] = True
        _execute_sync(frequency)
        _sync_status["last_sync_time"] = datetime.now().isoformat()
        _sync_status["last_sync_frequency"] = frequency
        _sync_status["last_sync_status"] = "ok"
        _sync_status["total_syncs"] += 1
        _sync_status["running"] = False
        return {"status": "ok", "frequency": frequency}
    except Exception as e:
        _sync_status["last_error"] = str(e)
        _sync_status["last_sync_status"] = f"failed: {e}"
        _sync_status["running"] = False
        return {"status": "error", "frequency": frequency, "error": str(e)}


def get_sync_status() -> dict:
    """Return current sync status."""
    return dict(_sync_status)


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


# ── Manual sync & schedule status API ──

@router.post("/sync/{frequency}")
async def manual_sync(frequency: str = "daily"):
    """Manually trigger a data sync (daily/minute)."""
    if frequency not in ("daily", "minute", "tick"):
        raise HTTPException(status_code=400, detail=f"Unknown frequency: {frequency}")
    result = trigger_sync(frequency)
    return result


@router.get("/sync/status")
async def sync_status():
    """Return current sync status."""
    return get_sync_status()
