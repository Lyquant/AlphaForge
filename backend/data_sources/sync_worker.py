"""Data source sync workers — background threads for QMT data synchronization."""
from __future__ import annotations

import json
import logging
import time
from datetime import date

logger = logging.getLogger(__name__)

MAX_SYNC_DAYS = 730
MAX_SYNC_SYMBOLS = 100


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


def _simulate_sync(job_id: str, symbol_count: int) -> None:
    """Background thread that simulates a sync job with progress updates."""
    from backend.core.db import query
    from backend.data_sources.repository import update_job_progress, update_job_status

    steps = max(symbol_count, 10)
    for i in range(1, steps + 1):
        rows = query("SELECT status FROM sync_jobs WHERE id = %s", (job_id,))
        if not rows or rows[0]["status"] == "cancelled":
            return
        update_job_progress(job_id, round(i / steps * 100, 1))
        time.sleep(0.3)

    rows = query("SELECT status FROM sync_jobs WHERE id = %s", (job_id,))
    if rows and rows[0]["status"] != "cancelled":
        update_job_status(job_id, "completed", progress=100.0)


def _qmt_sync(job_id: str, symbols: list[str], start_date: str, end_date: str, target: str, qmt_url: str, minute_freq: str = "5m") -> None:
    """Background thread that pulls data from QMT and persists to PostgreSQL."""
    import httpx
    import pandas as pd
    from backend.core.db import query
    from backend.data_sources.repository import _save_daily_pg, _save_minute_pg, _save_tick_pg

    from backend.data_sources.repository import update_job_status as _update_job_status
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
            from backend.data_sources.repository import update_job_progress
            update_job_progress(job_id, progress)

            try:
                if target == "daily":
                    params = {"symbol": symbol, "start_date": start_date, "end_date": end_date}
                    resp = httpx.get(f"{qmt_url}/api/history/daily", params=params, timeout=60)
                    if resp.status_code != 200 or not resp.json().get("data"):
                        empty_count += 1
                        continue
                    df = pd.DataFrame(resp.json()["data"])
                    _save_daily_pg(symbol, df)
                    stored_bars += len(df)

                elif target == "minute":
                    params = {"symbol": symbol, "start_date": start_date, "end_date": end_date, "frequency": minute_freq}
                    resp = httpx.get(f"{qmt_url}/api/history/minute", params=params, timeout=60)
                    if resp.status_code != 200 or not resp.json().get("data"):
                        empty_count += 1
                        continue
                    df = pd.DataFrame(resp.json()["data"])
                    _save_minute_pg(symbol, df, minute_freq)
                    stored_bars += len(df)

                elif target == "tick":
                    params = {"symbol": symbol, "start_date": start_date, "end_date": end_date}
                    resp = httpx.get(f"{qmt_url}/api/history/tick", params=params, timeout=60)
                    if resp.status_code != 200 or not resp.json().get("data"):
                        empty_count += 1
                        continue
                    ticks = resp.json()["data"]
                    _save_tick_pg(symbol, ticks)
                    stored_bars += len(ticks)

            except Exception as e:
                fail_count += 1
                sync_errors.append(f"{symbol}: {e}")
                if len(sync_errors) > 10:
                    break

        from backend.data_sources.repository import update_job_status
        if fail_count == 0 and stored_bars > 0:
            update_job_status(job_id, "completed", progress=100.0)
            logger.info(f"QMT sync {job_id} completed: {stored_bars} bars stored")
        else:
            status = "failed" if stored_bars == 0 else "completed"
            update_job_status(job_id, status, progress=100.0,
                            error=f"Empty: {empty_count}, Failed: {fail_count}. Errors: {sync_errors[:5]}")
    except Exception as e:
        from backend.data_sources.repository import update_job_status
        update_job_status(job_id, "failed", error=str(e))
        logger.exception(f"QMT sync {job_id} failed")
