"""Sync engine — fetch from a provider, write the mirror, derive adjusted bars.

A sync run touches three places:

1. the mirror database (TuShare-shaped tables),
2. the adjusted database (the 17-field back-adjusted bars the factor engine
   and the ``.bin`` exporter read),
3. the metadata database (per-dataset watermark and run history).
"""

from __future__ import annotations

import datetime as dt
import logging

import numpy as np
import pandas as pd

from backend.core import jobs, worker
from backend.core.db import execute, execute_one, query
from backend.datafeed import store
from backend.datafeed.fields import FIELDS, RAW_COLS, build_fields_from_daily, factor_chain

logger = logging.getLogger(__name__)

JOB_TYPE = "sync"


# ── State and history ────────────────────────────────────────────────


def dataset_state(dataset: str) -> dict:
    row = execute_one(
        "SELECT dataset, source, watermark, last_run_at, last_status, last_error, rows_loaded "
        "FROM data_sync_state WHERE dataset=%s",
        (dataset,),
    )
    if not row:
        return {
            "dataset": dataset,
            "source": "",
            "watermark": None,
            "last_run_at": None,
            "last_status": "never",
            "last_error": None,
            "rows_loaded": 0,
        }
    return {
        "dataset": row["dataset"],
        "source": row["source"] or "",
        "watermark": str(row["watermark"]) if row["watermark"] else None,
        "last_run_at": str(row["last_run_at"]) if row["last_run_at"] else None,
        "last_status": row["last_status"] or "never",
        "last_error": row["last_error"],
        "rows_loaded": int(row["rows_loaded"] or 0),
    }


def set_state(dataset: str, **fields) -> None:
    payload = {
        "source": fields.get("source", ""),
        "watermark": fields.get("watermark"),
        "last_run_at": fields.get("last_run_at"),
        "last_status": fields.get("last_status", "never"),
        "last_error": fields.get("last_error"),
        "rows_loaded": int(fields.get("rows_loaded", 0)),
    }
    execute(
        "INSERT INTO data_sync_state "
        "(dataset, source, watermark, last_run_at, last_status, last_error, rows_loaded) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (dataset) DO UPDATE SET source=EXCLUDED.source, "
        "watermark=EXCLUDED.watermark, last_run_at=EXCLUDED.last_run_at, "
        "last_status=EXCLUDED.last_status, last_error=EXCLUDED.last_error, "
        "rows_loaded=EXCLUDED.rows_loaded",
        (
            dataset,
            payload["source"],
            payload["watermark"],
            payload["last_run_at"],
            payload["last_status"],
            payload["last_error"],
            payload["rows_loaded"],
        ),
    )


def start_run(dataset: str, source: str, mode: str) -> int:
    row = execute_one(
        "INSERT INTO data_sync_runs (dataset, source, mode, status, started_at) "
        "VALUES (%s, %s, %s, 'running', NOW()) RETURNING id",
        (dataset, source, mode),
    )
    return int(row["id"]) if row else 0


def finish_run(
    run_id: int,
    status: str,
    rows: int,
    error: str | None = None,
    note: str = "",
    source: str = "",
) -> None:
    execute(
        "UPDATE data_sync_runs SET status=%s, finished_at=NOW(), rows_loaded=%s, error=%s, "
        "note=%s, source=COALESCE(NULLIF(%s, ''), source) WHERE id=%s",
        (status, int(rows), error, note, source, int(run_id)),
    )


def run_history(limit: int = 50, dataset: str = "") -> list[dict]:
    if dataset:
        rows = query(
            "SELECT * FROM data_sync_runs WHERE dataset=%s ORDER BY id DESC LIMIT %s",
            (dataset, int(limit)),
        )
    else:
        rows = query("SELECT * FROM data_sync_runs ORDER BY id DESC LIMIT %s", (int(limit),))
    return [
        {
            "id": int(r["id"]),
            "dataset": r["dataset"],
            "source": r["source"],
            "mode": r["mode"],
            "status": r["status"],
            "started_at": str(r["started_at"]) if r["started_at"] else None,
            "finished_at": str(r["finished_at"]) if r["finished_at"] else None,
            "rows_loaded": int(r["rows_loaded"] or 0),
            "error": r["error"],
            "note": r["note"] or "",
        }
        for r in rows
    ]


# ── Universe ─────────────────────────────────────────────────────────


def known_symbols() -> list[str]:
    """Symbols the mirror already knows about."""
    try:
        with store.mirror_pool().connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT DISTINCT ts_code FROM daily ORDER BY ts_code")
            return [r[0] for r in cur.fetchall()]
    except Exception as exc:
        logger.debug("no mirror symbols yet: %s", exc)
        return []


def _watermark(dataset: str) -> dt.date | None:
    coverage = store.mirror_coverage(dataset)
    if not coverage or not coverage.get("max_date"):
        return None
    try:
        return dt.date.fromisoformat(str(coverage["max_date"]))
    except ValueError:
        return None


# ── Derivation ───────────────────────────────────────────────────────


def _is_st(code: str, day: str, st_map: dict) -> float:
    for start, end in st_map.get(code, []):
        if start <= day <= end:
            return 1.0
    return 0.0


def derive_adjusted(daily: pd.DataFrame) -> pd.DataFrame:
    """Build the 17-field adjusted bars from raw daily rows."""
    if daily is None or daily.empty:
        return pd.DataFrame()
    list_dates, float_shares, st_map = store.load_ref()
    codes = sorted(daily["ts_code"].unique())
    first_day = str(daily["trade_date"].min())
    anchors = store.anchor_map(codes, first_day)

    frames = []
    for code in codes:
        g = daily[daily["ts_code"] == code].sort_values("trade_date").reset_index(drop=True)
        if g.empty:
            continue
        raw_close = pd.to_numeric(g["close"], errors="coerce").to_numpy()
        raw_pre = pd.to_numeric(g["pre_close"], errors="coerce").to_numpy()
        anchor = anchors.get(code)
        factor = factor_chain(raw_close, raw_pre, anchor)
        days = g["trade_date"].astype(str).str.replace("-", "", regex=False).tolist()
        if "is_st" in g.columns:
            is_st = pd.to_numeric(g["is_st"], errors="coerce").fillna(0).to_numpy()
        else:
            is_st = np.array([_is_st(code, d, st_map) for d in days])
        turn = (
            pd.to_numeric(g["turn"], errors="coerce").to_numpy() if "turn" in g.columns else None
        )
        out = build_fields_from_daily(
            g,
            code,
            list_date=list_dates.get(code, ""),
            is_st=is_st,
            float_share=float_shares.get(code),
            factor=factor,
            turn=turn,
        )
        rec = pd.DataFrame(
            {
                "ts_code": code,
                "trade_date": pd.to_datetime(g["trade_date"]).dt.strftime("%Y-%m-%d"),
            }
        )
        for field in FIELDS:
            rec[field] = pd.to_numeric(out[field], errors="coerce").to_numpy()
        for field in RAW_COLS:
            rec[field] = pd.to_numeric(out[field], errors="coerce").to_numpy()
        frames.append(rec)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


# ── Dataset sync ─────────────────────────────────────────────────────


def sync_daily(provider, start: str, end: str, symbols: list[str]) -> int:
    """Fetch raw bars, write the mirror, derive and write the adjusted layer."""
    daily = provider.fetch_daily(start, end, symbols or None)
    if daily is None or daily.empty:
        return 0
    daily = daily.copy()
    daily["trade_date"] = pd.to_datetime(daily["trade_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    daily = daily[~daily["ts_code"].astype(str).str.endswith(".BJ")]
    if daily.empty:
        return 0
    if "change" not in daily.columns:
        daily["change"] = pd.to_numeric(daily["close"], errors="coerce") - pd.to_numeric(
            daily["pre_close"], errors="coerce"
        )
    store.upsert_mirror("daily", daily)

    if "turn" in daily.columns:
        basic = pd.DataFrame(
            {
                "ts_code": daily["ts_code"],
                "trade_date": daily["trade_date"],
                "turnover_rate": pd.to_numeric(daily["turn"], errors="coerce"),
            }
        )
        store.upsert_mirror("daily_basic", basic)

    adjusted = derive_adjusted(daily)
    if not adjusted.empty:
        store.upsert_adjusted(adjusted)
        factors = adjusted[["ts_code", "trade_date", "factor"]].rename(
            columns={"factor": "adj_factor"}
        )
        store.upsert_mirror("adj_factor", factors)
    return len(daily)


def sync_stock_basic(provider) -> int:
    df = provider.fetch_stock_basic()
    if df is None or df.empty:
        return 0
    df = df.copy()
    for column in ("list_date", "delist_date"):
        if column in df.columns:
            df[column] = pd.to_datetime(df[column], errors="coerce").dt.strftime("%Y-%m-%d")
    return store.upsert_mirror("stock_basic", df)


def sync_namechange(provider) -> int:
    df = provider.fetch_namechange()
    if df is None or df.empty:
        return 0
    df = df.copy()
    for column in ("start_date", "end_date", "ann_date"):
        if column in df.columns:
            df[column] = pd.to_datetime(df[column], errors="coerce").dt.strftime("%Y-%m-%d")
    return store.upsert_mirror("namechange", df)


def sync_trade_cal(provider, start: str, end: str) -> int:
    df = provider.fetch_trade_cal(start, end)
    if df is None or df.empty:
        return 0
    df = df.copy()
    if "cal_date" in df.columns:
        df["cal_date"] = pd.to_datetime(df["cal_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    if "exchange" not in df.columns:
        df["exchange"] = "SSE"
    return store.upsert_mirror("trade_cal", df)


def sync_index_daily(provider, start: str, end: str, code: str) -> int:
    df = provider.fetch_index_daily(start, end, code)
    if df is None or df.empty:
        return 0
    df = df.copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    return store.upsert_mirror("index_daily", df)


# ── Orchestration ────────────────────────────────────────────────────


def _sync_daily_dataset(provider, mode: str, start: str | None, end: str | None) -> int:
    from backend.datafeed.config import get_data_setting

    symbols = known_symbols()
    watermark = _watermark("daily")
    if mode == "full":
        fetch_start = start or "2016-09-19"
    elif watermark is not None:
        overlap = int(get_data_setting("sync.overlap_days", 30))
        fetch_start = (watermark - dt.timedelta(days=overlap)).isoformat()
    else:
        fetch_start = start or "2016-09-19"
    fetch_end = end or dt.date.today().isoformat()
    return sync_daily(provider, fetch_start, fetch_end, symbols)


def _sync_stock_basic_dataset(provider, mode: str, start: str | None, end: str | None) -> int:
    return sync_stock_basic(provider)


def _sync_namechange_dataset(provider, mode: str, start: str | None, end: str | None) -> int:
    return sync_namechange(provider)


def _sync_trade_cal_dataset(provider, mode: str, start: str | None, end: str | None) -> int:
    fetch_start = start or (dt.date.today() - dt.timedelta(days=365)).isoformat()
    fetch_end = end or dt.date.today().isoformat()
    return sync_trade_cal(provider, fetch_start, fetch_end)


def _sync_index_daily_dataset(provider, mode: str, start: str | None, end: str | None) -> int:
    from backend.datafeed.config import get_data_setting

    code = get_data_setting("market.benchmark", "000300.SH")
    fetch_start = start or (dt.date.today() - dt.timedelta(days=365)).isoformat()
    fetch_end = end or dt.date.today().isoformat()
    return sync_index_daily(provider, fetch_start, fetch_end, code)


DATASET_SYNCERS = {
    "daily": _sync_daily_dataset,
    "stock_basic": _sync_stock_basic_dataset,
    "namechange": _sync_namechange_dataset,
    "trade_cal": _sync_trade_cal_dataset,
    "index_daily": _sync_index_daily_dataset,
}


def _run_dataset(dataset: str, provider, mode: str, start: str | None, end: str | None) -> int:
    handler = DATASET_SYNCERS.get(dataset)
    if handler is None:
        raise ValueError(f"dataset '{dataset}' has no sync implementation")
    return handler(provider, mode, start, end)


def run_sync(
    job_id: str,
    worker_id: str,
    datasets: list[str],
    source_chain: list[str],
    mode: str = "incremental",
    start: str | None = None,
    end: str | None = None,
) -> str:
    """Fetch every requested dataset, falling back to the next source on error."""
    from backend.datafeed.providers.registry import get_provider

    total = len(datasets)
    computed = 0
    skipped = 0
    error: str | None = None
    status = "completed"

    for index, dataset in enumerate(datasets):
        if not jobs.job_is_alive(job_id, worker_id) or jobs.cancel_requested(job_id):
            status = "cancelled"
            break
        jobs.update_job(
            job_id,
            worker_id,
            progress=int(100 * index / max(total, 1)),
            total=total,
            computed=computed,
            skipped=skipped,
            current=dataset,
        )
        run_id = start_run(dataset, source_chain[0] if source_chain else "", mode)
        rows = 0
        failure: str | None = None
        last_attempted = source_chain[0] if source_chain else ""
        for source in source_chain or ["baostock"]:
            last_attempted = source
            provider = get_provider(source)
            if provider is None:
                failure = f"unknown source '{source}'"
                continue
            try:
                rows = _run_dataset(dataset, provider, mode, start, end)
                if rows:
                    set_state(
                        dataset,
                        source=source,
                        watermark=end or dt.date.today().isoformat(),
                        last_run_at=dt.datetime.now(dt.UTC).isoformat(),
                        last_status="ok",
                        last_error=None,
                        rows_loaded=rows,
                    )
                    finish_run(run_id, "completed", rows, note=f"source={source}", source=source)
                    computed += 1
                    failure = None
                    break
                failure = f"{source} returned no rows"
            except Exception as exc:
                failure = f"{source}: {exc}"
                logger.warning("sync %s via %s failed: %s", dataset, source, exc)
        if failure:
            set_state(
                dataset,
                source=last_attempted,
                last_run_at=dt.datetime.now(dt.UTC).isoformat(),
                last_status="failed",
                last_error=failure,
            )
            finish_run(run_id, "failed", rows, error=failure, source=last_attempted)
            skipped += 1
            error = error or failure
        jobs.log_job(job_id, f"{dataset}: {rows} rows" if not failure else f"{dataset}: {failure}")

    jobs.update_job(
        job_id,
        worker_id,
        progress=100,
        total=total,
        computed=computed,
        skipped=skipped,
        current="",
    )
    if error and computed == 0:
        status = "failed"
    from backend.datafeed import completeness

    gaps = completeness.adjusted_gaps(days=30)
    if gaps.get("gaps"):
        jobs.log_job(
            job_id,
            f"daily completeness: {len(gaps['gaps'])} under-filled day(s)",
        )
    store.record_run(
        f"data-sync-{dt.datetime.now(dt.UTC).strftime('%Y%m%d-%H%M')}",
        computed,
        source_chain[0] if source_chain else "",
        f"datasets={len(datasets)} ok={computed} skipped={skipped} "
        f"daily_gaps={gaps.get('gap_count', 0)}",
    )
    logger.info("data sync finished: %d ok, %d skipped", computed, skipped)
    return status


def run_claimed(job: dict, ctx: jobs.JobContext) -> None:
    params = job.get("params") or {}
    start = str(job["start_date"]) if job.get("start_date") else None
    end = str(job["end_date"]) if job.get("end_date") else None
    try:
        status = run_sync(
            ctx.job_id,
            ctx.worker_id,
            list(params.get("datasets") or []),
            list(params.get("sources") or []),
            str(params.get("mode") or "incremental"),
            start,
            end,
        )
        error = None if status != "failed" else "one or more datasets failed"
    except Exception as exc:  # noqa: BLE001 - report the failure on the job
        status = "failed"
        error = str(exc)
        ctx.log(f"sync failed: {exc}", "error")
        logger.exception("data sync job failed")
    finally:
        ctx.finish(status, error)


def enqueue_sync(
    datasets: list[str],
    source_chain: list[str],
    mode: str = "incremental",
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """Queue a sync job; workers enforce the per-type concurrency limit."""
    job_id = jobs.new_job_id("cj-sync")
    result = jobs.enqueue_job(
        job_id,
        JOB_TYPE,
        factor_name=",".join(datasets)[:120],
        market=",".join(source_chain)[:60],
        total=len(datasets),
        start_date=start,
        end_date=end,
        params={"datasets": list(datasets), "sources": list(source_chain), "mode": mode},
        priority=200,
    )
    worker.submit(job_id)
    return result


def _sync_worker(
    job_id: str,
    datasets: list[str],
    source_chain: list[str],
    mode: str,
    start: str | None,
    end: str | None,
) -> None:
    """Legacy inline entry point; delegates to the shared worker."""
    worker.execute_job(job_id)


__all__ = [
    "DATASET_SYNCERS",
    "dataset_state",
    "enqueue_sync",
    "finish_run",
    "known_symbols",
    "run_claimed",
    "run_history",
    "run_sync",
    "set_state",
    "start_run",
    "sync_daily",
]
