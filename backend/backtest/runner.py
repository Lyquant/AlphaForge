"""Backtest jobs: queue a run, simulate it, persist the results."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from psycopg.types.json import Jsonb

from backend.backtest.engine import simulate
from backend.core import jobs
from backend.core.db import execute, execute_values, query
from backend.strategies import service
from backend.strategies.spec import StrategyError

logger = logging.getLogger(__name__)

_ADVISORY_LOCK = 847301
_SLOT = 2
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="backtest")
DEFAULT_INITIAL_CASH = 1_000_000.0


def enqueue(
    strategy_id: str,
    *,
    start_date=None,
    end_date=None,
    name: str = "",
    initial_cash: float = DEFAULT_INITIAL_CASH,
) -> dict:
    """Queue a backtest for a strategy."""
    strategy = service.get_strategy(strategy_id)
    if not strategy:
        raise StrategyError(f"unknown strategy '{strategy_id}'")
    jobs.reclaim_stale_jobs()
    job_id = jobs.new_job_id("bt")
    run_id = f"bt-{uuid.uuid4().hex[:10]}"
    result = jobs.enqueue_job(
        job_id,
        "backtest",
        advisory_lock=_ADVISORY_LOCK,
        factor_name=strategy_id,
        market=strategy["market"],
        start_date=start_date,
        end_date=end_date,
        params={
            "run_id": run_id,
            "strategy_id": strategy_id,
            "name": name or "",
            "initial_cash": float(initial_cash),
            "universe": strategy.get("universe") or "stocks",
            "interval": strategy.get("interval") or "1d",
        },
        slot=_SLOT,
    )
    _EXECUTOR.submit(_run_job, job_id)
    return {**result, "run_id": run_id}


def _log(job_id: str, message: str, level: str = "info") -> None:
    jobs.log_job(job_id, message, level)


def _run_job(job_id: str) -> None:
    worker_id = jobs.claim_job(job_id)
    if not worker_id:
        return
    job = jobs.job_row(job_id)
    if not job:
        return
    stop = threading.Event()
    heartbeat = threading.Thread(
        target=jobs.heartbeat_loop, args=(job_id, worker_id, stop), daemon=True
    )
    heartbeat.start()
    started = time.time()
    status = "completed"
    error = None
    params = job.get("params") or {}
    run_id = str(params.get("run_id") or "")
    try:
        strategy_id = str(params.get("strategy_id") or job.get("factor_name") or "")
        spec = service.load_spec(strategy_id)
        _log(job_id, f"Loading signal for '{spec.name}' on {spec.market}")
        jobs.update_job(job_id, worker_id, progress=10, current=spec.name)

        signal = service.compute_signal(
            spec,
            start=job.get("start_date"),
            end=job.get("end_date"),
        )
        jobs.update_job(job_id, worker_id, progress=45, current=spec.name)

        initial_cash = float(params.get("initial_cash") or DEFAULT_INITIAL_CASH)
        result = simulate(spec, signal.panel, signal.weights, initial_cash=initial_cash)
        jobs.update_job(job_id, worker_id, progress=75, current=spec.name)

        _persist(run_id, job, spec, result)
        _log(
            job_id,
            "Completed: return {ret:.2%}, {trades} trades".format(
                ret=result.metrics.get("total_return", 0.0),
                trades=result.metrics.get("trade_count", 0),
            ),
        )
    except StrategyError as exc:
        status = "failed"
        error = str(exc)
        _log(job_id, f"Backtest failed: {exc}", "error")
    except Exception as exc:
        status = "failed"
        error = str(exc)
        _log(job_id, f"Backtest failed: {exc}", "error")
        logger.exception("backtest job failed")
    finally:
        stop.set()
        if run_id:
            execute(
                "UPDATE backtest_runs SET status=%s, error=%s, finished_at=NOW() WHERE run_id=%s",
                (status, error, run_id),
            )
        jobs.finish_job(job_id, worker_id, status, error, time.time() - started)


def _as_date(value) -> str:
    return str(pd.Timestamp(value).date().isoformat())


def _persist(run_id: str, job: dict, spec, result) -> None:
    start = job.get("start_date")
    end = job.get("end_date")
    if not result.equity.empty:
        start = start or _as_date(result.equity.index[0])
        end = end or _as_date(result.equity.index[-1])
    name = (job.get("params") or {}).get("name") or f"{spec.name} {start}..{end}"
    execute(
        "INSERT INTO backtest_runs (run_id, strategy_id, name, market, universe, interval, "
        "start_date, end_date, status, metrics, spec) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'running', %s, %s) "
        "ON CONFLICT (run_id) DO UPDATE SET status='running', metrics=EXCLUDED.metrics, "
        "spec=EXCLUDED.spec",
        (
            run_id,
            job.get("factor_name") or "",
            name,
            spec.market,
            spec.universe,
            spec.interval,
            start,
            end,
            Jsonb(result.metrics),
            Jsonb(spec.to_dict()),
        ),
    )
    if not result.equity.empty:
        equity = result.equity
        execute_values(
            None,
            "INSERT INTO backtest_equity (run_id, trade_date, equity, cash, position_value, "
            "drawdown, benchmark, turnover, holdings) VALUES %s "
            "ON CONFLICT (run_id, trade_date) DO UPDATE SET equity=EXCLUDED.equity, "
            "cash=EXCLUDED.cash, position_value=EXCLUDED.position_value, "
            "drawdown=EXCLUDED.drawdown, benchmark=EXCLUDED.benchmark, "
            "turnover=EXCLUDED.turnover, holdings=EXCLUDED.holdings",
            [
                (
                    run_id,
                    stamp,
                    float(row["equity"]),
                    float(row["cash"]),
                    float(row["position_value"]),
                    float(row["drawdown"]),
                    float(row["benchmark"]),
                    float(row["turnover"]),
                    int(row["holdings"]),
                )
                for stamp, row in equity.iterrows()
            ],
        )
    if result.trades:
        execute_values(
            None,
            "INSERT INTO backtest_trades (run_id, market, trade_date, symbol, side, shares, price, "
            "amount, cost, status, reason) VALUES %s",
            [
                (
                    run_id,
                    spec.market,
                    trade["trade_date"],
                    trade["symbol"],
                    trade["side"],
                    float(trade["shares"]),
                    float(trade["price"]),
                    float(trade["amount"]),
                    float(trade["cost"]),
                    trade["status"],
                    trade["reason"],
                )
                for trade in result.trades
            ],
        )


def list_runs(limit: int = 50, strategy_id: str = "") -> list[dict]:
    if strategy_id:
        return query(
            "SELECT * FROM backtest_runs WHERE strategy_id=%s ORDER BY created_at DESC LIMIT %s",
            (strategy_id, int(limit)),
        )
    return query("SELECT * FROM backtest_runs ORDER BY created_at DESC LIMIT %s", (int(limit),))


def get_run(run_id: str) -> dict | None:
    rows = query("SELECT * FROM backtest_runs WHERE run_id=%s", (run_id,))
    return rows[0] if rows else None


def run_equity(run_id: str, limit: int = 5000) -> list[dict]:
    return query(
        "SELECT * FROM backtest_equity WHERE run_id=%s ORDER BY trade_date LIMIT %s",
        (run_id, int(limit)),
    )


def run_trades(run_id: str, limit: int = 500) -> list[dict]:
    return query(
        "SELECT * FROM backtest_trades WHERE run_id=%s ORDER BY trade_date, id LIMIT %s",
        (run_id, int(limit)),
    )


__all__ = [
    "DEFAULT_INITIAL_CASH",
    "enqueue",
    "get_run",
    "list_runs",
    "run_equity",
    "run_trades",
]
