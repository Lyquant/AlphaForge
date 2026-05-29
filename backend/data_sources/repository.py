"""Data source repository layer — SQL operations and bar data persistence."""
from __future__ import annotations

import json

from backend.core.db import execute, query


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


# ── Data sources CRUD ───────────────────────────────────────────────

def get_sources() -> list[dict]:
    rows = query("SELECT id, name, source_type, status, last_sync, params, created_at FROM data_sources ORDER BY name")
    return [_row_to_source_dict(r) for r in rows] if rows else []


def get_source(source_id: str) -> dict | None:
    row = query("SELECT id, name, source_type, status, last_sync, params, created_at FROM data_sources WHERE id = %s", (source_id,))
    return _row_to_source_dict(row[0]) if row else None


def create_source(name: str, source_type: str, config: dict = None) -> dict:
    source_id = f"src-{uuid.uuid4().hex[:6]}"
    execute(
        "INSERT INTO data_sources (id, name, source_type, params, status, created_at) VALUES (%s,%s,%s,%s,%s,NOW())",
        (source_id, name, source_type, json.dumps(config or {}), "active"),
    )
    return get_source(source_id)


def delete_source(source_id: str) -> bool:
    execute("DELETE FROM data_sources WHERE id = %s", (source_id,))
    return True


# ── Sync jobs ──────────────────────────────────────────────────────

def list_sync_jobs(status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM sync_jobs ORDER BY created_at DESC"
    params = []
    if status:
        sql = "SELECT * FROM sync_jobs WHERE status = %s ORDER BY created_at DESC"
        params = [status]
    rows = query(sql, tuple(params))
    return [_row_to_job_dict(r) for r in rows] if rows else []


def get_sync_job(job_id: str) -> dict | None:
    row = query("SELECT * FROM sync_jobs WHERE id = %s", (job_id,))
    return _row_to_job_dict(row[0]) if row else None


def update_job_progress(job_id: str, progress: float) -> None:
    execute("UPDATE sync_jobs SET progress = %s WHERE id = %s", (progress, job_id))


def update_job_status(job_id: str, status: str, progress: float | None = None, error: str | None = None) -> None:
    if progress is not None and error is not None:
        execute("UPDATE sync_jobs SET status = %s, progress = %s, error = %s WHERE id = %s",
                (status, progress, error, job_id))
    elif progress is not None:
        execute("UPDATE sync_jobs SET status = %s, progress = %s WHERE id = %s",
                (status, progress, job_id))
    else:
        execute("UPDATE sync_jobs SET status = %s WHERE id = %s", (status, job_id))


def cancel_sync_job(job_id: str) -> bool:
    update_job_status(job_id, "cancelled")
    return True


def _row_to_source_dict(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "source_type": r["source_type"],
        "status": r.get("status", "active"),
        "last_sync": str(r["last_sync"]) if r.get("last_sync") else None,
        "records": 0,
        "coverage": "",
        "created_at": str(r["created_at"]) if r.get("created_at") else None,
    }


def _row_to_job_dict(r: dict) -> dict:
    params = json.loads(r["params"]) if isinstance(r.get("params"), str) else (r.get("params") or {})
    return {
        "id": r["id"],
        "name": r["name"],
        "source_id": r.get("source_id", ""),
        "target": r.get("target_table", ""),
        "status": r.get("status", "pending"),
        "progress": r.get("progress", 0),
        "error": r.get("error"),
        "last_run": str(r["last_run"]) if r.get("last_run") else None,
        "next_run": str(r["next_run"]) if r.get("next_run") else None,
        "params": params,
        "created_at": str(r["created_at"]) if r.get("created_at") else None,
    }

import uuid
