"""Backtest jobs: queue a run, simulate it, persist the results."""

from __future__ import annotations

import itertools
import logging
import os
import uuid
from datetime import date, datetime
from typing import Any

import pandas as pd
from psycopg.types.json import Jsonb

from backend.backtest.engine import simulate
from backend.core import activity, events, jobs, worker
from backend.core.db import Array, execute, execute_values, query
from backend.markets import bars as market_bars
from backend.markets import rules as trading_rules
from backend.markets import spec as market_spec
from backend.markets.calendar import bar_label
from backend.strategies import service, signals
from backend.strategies.spec import StrategyError

logger = logging.getLogger(__name__)

DEFAULT_INITIAL_CASH = 1_000_000.0
BATCH_MAX_RUNS = int(os.getenv("BATCH_MAX_RUNS", "1000"))
# A sweep above this is split into child batches so one batch row never has to
# carry thousands of jobs; the root batch aggregates them.
BATCH_CHUNK_SIZE = max(1, int(os.getenv("BATCH_CHUNK_SIZE", "500")))


def enqueue(
    strategy_id: str,
    *,
    instance_id: str = "",
    start_date=None,
    end_date=None,
    name: str = "",
    initial_cash: float = DEFAULT_INITIAL_CASH,
    overrides: dict | None = None,
    parent_id: str = "",
    batch_id: str = "",
    priority: int = 50,
    origin: str = "ui",
    actor: str = "",
) -> dict:
    """Queue a backtest for a strategy instance (or a source's latest version)."""
    from backend.strategies import instances

    if instance_id:
        instance = instances.get(instance_id)
        if not instance:
            raise StrategyError(f"unknown instance '{instance_id}'")
        source_id = instance["source_id"]
        source_version = int(instance["source_version"])
        market = instance["market"]
        universe = instance["universe"]
        interval = instance["interval"]
        label = instance_id
    else:
        strategy = service.get_strategy(strategy_id)
        if not strategy:
            raise StrategyError(f"unknown strategy '{strategy_id}'")
        source_id = strategy_id
        source_version = instances.latest_source_version(strategy_id)
        market = strategy["market"]
        universe = strategy.get("universe") or "stocks"
        interval = strategy.get("interval") or "1d"
        label = source_id
    jobs.reclaim_stale_jobs(job_types=["backtest"])
    job_id = jobs.new_job_id("bt")
    run_id = f"bt-{uuid.uuid4().hex[:10]}"
    result = jobs.enqueue_job(
        job_id,
        "backtest",
        factor_name=label,
        market=market,
        start_date=start_date,
        end_date=end_date,
        params={
            "run_id": run_id,
            "strategy_id": source_id,
            "source_id": source_id,
            "source_version": source_version,
            "instance_id": instance_id,
            "name": name or "",
            "initial_cash": float(initial_cash),
            "universe": universe,
            "interval": interval,
            "overrides": dict(overrides or {}),
            "batch_id": batch_id,
            "origin": origin,
            "actor": actor,
        },
        priority=priority,
        parent_id=parent_id,
    )
    worker.submit(job_id)
    return {**result, "run_id": run_id}


def expand_grid(grid: dict | None, max_runs: int = BATCH_MAX_RUNS) -> list[dict]:
    """Cartesian product of ``{key: [values]}``; rejects empty or oversized grids."""
    grid = dict(grid or {})
    if not grid:
        return [{}]
    keys: list[str] = []
    columns: list[list] = []
    for key, value in grid.items():
        values = value if isinstance(value, list) else [value]
        if not values:
            raise StrategyError(f"grid '{key}' has no values")
        keys.append(str(key))
        columns.append(values)
    total = 1
    for values in columns:
        total *= len(values)
    if total > max_runs:
        raise StrategyError(f"grid expands to {total} runs; the limit is {max_runs}")
    return [dict(zip(keys, combo, strict=True)) for combo in itertools.product(*columns)]


def enqueue_batch(
    strategy_id: str,
    *,
    instance_id: str = "",
    grid: dict | None = None,
    start_date=None,
    end_date=None,
    name: str = "",
    initial_cash: float = DEFAULT_INITIAL_CASH,
    max_runs: int = BATCH_MAX_RUNS,
    origin: str = "ui",
    actor: str = "",
) -> dict:
    """Queue one backtest per grid combination under a shared batch id."""
    from backend.strategies import instances

    if instance_id:
        spec, _version = instances.resolve_spec(instance_id)
        label = instance_id
    else:
        spec = service.load_spec(strategy_id)
        label = strategy_id
    combos = expand_grid(grid, max_runs)
    for combo in combos:
        spec.with_overrides(combo)

    batch_id = f"btb-{uuid.uuid4().hex[:10]}"
    chunks = [
        combos[index : index + BATCH_CHUNK_SIZE]
        for index in range(0, len(combos), BATCH_CHUNK_SIZE)
    ] or [[]]
    jobs.create_batch(
        batch_id,
        "backtest",
        label=name or label,
        total=len(combos),
        params={
            "grid": grid or {},
            "strategy_id": strategy_id,
            "instance_id": instance_id,
            "chunks": len(chunks) if len(combos) > BATCH_CHUNK_SIZE else 0,
        },
    )
    job_ids: list[str] = []
    child_ids: list[str] = []
    try:
        for number, chunk in enumerate(chunks, start=1):
            owner = batch_id
            if len(chunks) > 1:
                owner = f"{batch_id}-{number}"
                child_ids.append(owner)
                jobs.create_batch(
                    owner,
                    "backtest",
                    label=f"{name or label} [{number}/{len(chunks)}]",
                    total=len(chunk),
                    params={"grid": grid or {}, "parent_batch_id": batch_id, "part": number},
                    parent_batch_id=batch_id,
                )
            for combo in chunk:
                suffix = ", ".join(f"{key}={value}" for key, value in combo.items())
                child_name = f"{name or spec.name} [{suffix}]" if suffix else name
                result = enqueue(
                    strategy_id,
                    instance_id=instance_id,
                    start_date=start_date,
                    end_date=end_date,
                    name=child_name,
                    initial_cash=initial_cash,
                    overrides=combo,
                    parent_id=owner,
                    batch_id=owner,
                    priority=150,
                    origin=origin,
                    actor=actor,
                )
                job_ids.append(str(result["id"]))
    except Exception:
        jobs.cancel_batch(batch_id)
        raise
    return {
        "batch_id": batch_id,
        "total": len(combos),
        "chunks": child_ids,
        "job_ids": job_ids,
        "label": name or label,
    }


def _run_job(job_id: str) -> None:
    """Claim and run one backtest (inline executor / tests)."""
    worker.execute_job(job_id)


def run_claimed(job: dict, ctx: jobs.JobContext) -> None:
    """Handler entry point: ``job`` is already claimed by the worker."""
    job_id = str(job["id"])
    status = "completed"
    error = None
    params = job.get("params") or {}
    run_id = str(params.get("run_id") or "")
    strategy_id = ""
    instance_id = str(params.get("instance_id") or "")
    source_id = str(params.get("source_id") or params.get("strategy_id") or "")
    source_version = int(params.get("source_version") or 0) or None
    origin = str(params.get("origin") or "ui")
    actor = str(params.get("actor") or "")

    def should_stop() -> bool:
        if not jobs.throttle(f"cancel:{job_id}", 2.0):
            return False
        return ctx.cancel_requested()

    try:
        from backend.strategies import instances

        if instance_id:
            spec, source_version = instances.resolve_spec(instance_id)
            strategy_id = source_id or spec.name
        else:
            strategy_id = source_id or str(job.get("factor_name") or "")
            spec = service.load_spec(strategy_id)
        spec = spec.with_overrides(params.get("overrides") or {})
        title = instance_id or strategy_id
        activity.log(title, f"backtest {job_id} started", scope="backtest", ref_id=job_id)
        events.emit(
            "backtest.started",
            {
                "job_id": job_id,
                "run_id": run_id,
                "strategy_id": strategy_id,
                "origin": origin,
                "actor": actor,
            },
        )
        ctx.log(f"Loading signal for '{spec.name}' on {spec.market}")
        ctx.update(progress=10, current=spec.name)

        def _progress(pos: int, total: int) -> None:
            pct = 45 + int(45 * pos / max(total, 1))
            if not ctx.update(progress=pct):
                raise StrategyError("backtest cancelled")

        initial_cash = float(params.get("initial_cash") or DEFAULT_INITIAL_CASH)
        if spec.engine == "code":
            from backend.strategies import code_runtime

            panel = service.load_code_panel(
                spec, start=job.get("start_date"), end=job.get("end_date")
            )
            ruleset = trading_rules.resolve_many(spec.market, panel.columns)
            runtime = code_runtime.CodeRuntime(spec, panel, params=spec.params, rules=ruleset)

            def _sink(message: str) -> None:
                activity.log(strategy_id, message, scope="backtest", ref_id=job_id)

            def provider(state, callbacks):
                decision = runtime.decide(state, callbacks, log_sink=_sink)
                cap = float(spec.constraints.max_sector_weight)
                if decision is not None and cap < 1:
                    from backend.markets import sectors as sector_data

                    decision.weights = signals.cap_weights(
                        decision.weights,
                        sector_data.industry_map(spec.market),
                        cap,
                    )
                return decision

            try:
                decisions = code_runtime.scheduled_dates(
                    panel.index,
                    spec.manifest,
                    warmup=int((spec.manifest or {}).get("warmup") or 0),
                    start=panel.analysis_start,
                    end=panel.analysis_end,
                    market=spec.market,
                    interval=panel.interval,
                )
                benchmark = service.load_benchmark(spec, panel.analysis_start, panel.analysis_end)
                ctx.update(progress=45, current=spec.name)
                result = simulate(
                    spec,
                    panel,
                    None,
                    initial_cash=initial_cash,
                    target_provider=provider,
                    decision_dates=decisions,
                    benchmark_close=benchmark,
                    delist_dates=market_bars.delist_dates(spec.market, panel.columns),
                    rules=ruleset,
                    should_stop=should_stop,
                    progress_callback=_progress,
                )
            finally:
                runtime.close()
        else:
            signal = service.compute_signal(
                spec,
                start=job.get("start_date"),
                end=job.get("end_date"),
            )
            benchmark = service.load_benchmark(
                spec, signal.panel.analysis_start, signal.panel.analysis_end
            )
            ctx.update(progress=45, current=spec.name)
            result = simulate(
                spec,
                signal.panel,
                signal.weights,
                initial_cash=initial_cash,
                benchmark_close=benchmark,
                delist_dates=market_bars.delist_dates(spec.market, signal.panel.columns),
                rules=trading_rules.resolve_many(spec.market, signal.panel.columns),
                should_stop=should_stop,
                progress_callback=_progress,
            )
        ctx.update(progress=75, current=spec.name)

        if not ctx.alive():
            ctx.log("job ownership lost; results were not persisted", "warning")
            return
        if result.equity.empty:
            raise StrategyError("no market data in this window")

        _persist(
            run_id,
            job,
            spec,
            result,
            source_version=source_version or None,
        )
        activity.log(
            strategy_id,
            "backtest {run} completed: return {ret:.2%}, {trades} trades".format(
                run=run_id,
                ret=result.metrics.get("total_return", 0.0),
                trades=result.metrics.get("trade_count", 0),
            ),
            scope="backtest",
            ref_id=job_id,
        )
        activity.notify(
            strategy_id,
            f"Backtest {run_id} completed",
            body="return {ret:.2%}, {trades} trades".format(
                ret=result.metrics.get("total_return", 0.0),
                trades=result.metrics.get("trade_count", 0),
            ),
            kind="backtest",
        )
        events.emit(
            "backtest.completed",
            {
                "job_id": job_id,
                "run_id": run_id,
                "strategy_id": strategy_id,
                "total_return": result.metrics.get("total_return", 0.0),
                "origin": origin,
                "actor": actor,
            },
        )
        ctx.log(
            "Completed: return {ret:.2%}, {trades} trades".format(
                ret=result.metrics.get("total_return", 0.0),
                trades=result.metrics.get("trade_count", 0),
            )
        )
    except StrategyError as exc:
        status = "cancelled" if ctx.cancel_requested() else "failed"
        error = str(exc)
        _persist_failure(run_id, job, error, status, source_version=source_version)
        ctx.log(
            f"Backtest {status}: {exc}",
            "info" if status == "cancelled" else "error",
        )
        if status == "failed" and strategy_id:
            activity.log(
                strategy_id,
                f"backtest failed: {exc}",
                scope="backtest",
                ref_id=job_id,
                level="error",
            )
            activity.notify(strategy_id, f"Backtest {run_id} failed", body=str(exc), kind="risk")
    except Exception as exc:
        status = "failed"
        error = str(exc)
        _persist_failure(run_id, job, error, status, source_version=source_version)
        ctx.log(f"Backtest failed: {exc}", "error")
        logger.exception("backtest job failed")
        if strategy_id:
            activity.log(
                strategy_id,
                f"backtest failed: {exc}",
                scope="backtest",
                ref_id=job_id,
                level="error",
            )
            activity.notify(strategy_id, f"Backtest {run_id} failed", body=str(exc), kind="risk")
    finally:
        if run_id:
            execute(
                "UPDATE backtest_runs SET status=%s, error=%s, finished_at=NOW() WHERE run_id=%s",
                (status, error, run_id),
            )
        ctx.finish(status, error)


def _as_date(value) -> str:
    return str(pd.Timestamp(value).date().isoformat())


def poll_once(limit: int = 10) -> int:
    """Run up to ``limit`` queued backtests (kept for scripts and tests)."""
    ran = 0
    for _ in range(max(1, int(limit))):
        if not worker.run_once(["backtest"]):
            break
        ran += 1
    return ran


def run_warnings(result, requested_end=None) -> list[str]:
    """Reasons a completed run may still be meaningless.

    A strategy that never traded produces a flat equity curve that looks like a
    legitimate 0% result, so the run has to say so itself.
    """
    warnings: list[str] = list(result.warnings)
    if not result.trades:
        warnings.append("no trades: the strategy never produced a target in this window")
    elif not any(trade.get("status") == "filled" for trade in result.trades):
        warnings.append("no fills: every order was skipped")
    equity = result.equity
    if (
        equity is not None
        and not equity.empty
        and "position_value" in equity
        and float(equity["position_value"].abs().max()) == 0.0
    ):
        warnings.append("always flat: every rebalance produced zero holdings")
    if requested_end is not None and equity is not None and not equity.empty:
        last = pd.Timestamp(equity.index[-1]).date()
        if last < pd.Timestamp(requested_end).date():
            warnings.append(
                f"data ends at {last}, before the requested end "
                f"({pd.Timestamp(requested_end).date()}); metrics cover the stored span only"
            )
    return warnings


def _persist_failure(
    run_id: str, job: dict, error: str, status: str, *, spec=None, source_version=None
) -> None:
    """Record a run that never reached a result, so a sweep shows its failures."""
    if not run_id:
        return
    params = job.get("params") or {}
    try:
        execute(
            """
            INSERT INTO backtest_runs
                (run_id, strategy_id, instance_id, source_id, source_version, name, market,
                 universe, interval, start_date, end_date, status, error, batch_id, params,
                 job_id, origin, actor, finished_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, NOW())
            ON CONFLICT (run_id) DO UPDATE SET
                status = EXCLUDED.status,
                error = EXCLUDED.error,
                finished_at = NOW()
            """,
            (
                run_id,
                str(params.get("source_id") or job.get("factor_name") or ""),
                str(params.get("instance_id") or ""),
                str(params.get("source_id") or job.get("factor_name") or ""),
                int(source_version or params.get("source_version") or 0) or None,
                str(params.get("name") or run_id),
                str(getattr(spec, "market", "") or "cn_a"),
                str(getattr(spec, "universe", "") or "stocks"),
                str(getattr(spec, "interval", "") or "1d"),
                job.get("start_date"),
                job.get("end_date"),
                status,
                error[:2000],
                str(params.get("batch_id") or ""),
                Jsonb(params.get("overrides") or {}),
                str(job.get("id") or ""),
                str(params.get("origin") or "ui"),
                str(params.get("actor") or ""),
            ),
        )
    except Exception:  # noqa: BLE001 - reporting must not mask the real failure
        logger.warning("could not record the failed run %s", run_id, exc_info=True)


def _persist(run_id: str, job: dict, spec, result, *, source_version: int | None = None) -> None:
    start = job.get("start_date")
    end = job.get("end_date")
    if not result.equity.empty:
        start = start or _as_date(result.equity.index[0])
        end = end or _as_date(result.equity.index[-1])
    name = (job.get("params") or {}).get("name") or f"{spec.name} {start}..{end}"
    params = job.get("params") or {}
    instance_id = str(params.get("instance_id") or "")
    source_id = str(params.get("source_id") or job.get("factor_name") or "")
    batch_id = str(params.get("batch_id") or "")
    origin = str(params.get("origin") or "ui")
    actor = str(params.get("actor") or "")
    spec_payload = {**spec.to_dict(), "source_version": source_version}
    spec_payload.pop("code", None)
    metrics = dict(result.metrics)
    warnings = run_warnings(result, requested_end=end)
    if warnings:
        metrics["warnings"] = warnings
    execute(
        "INSERT INTO backtest_runs "
        "(run_id, strategy_id, instance_id, source_id, source_version, name, market, "
        "universe, interval, start_date, end_date, status, metrics, spec, "
        "batch_id, params, job_id, origin, actor) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'running', %s, %s, "
        "        %s, %s, %s, %s, %s) "
        "ON CONFLICT (run_id) DO UPDATE SET status='running', metrics=EXCLUDED.metrics, "
        "spec=EXCLUDED.spec, batch_id=EXCLUDED.batch_id, params=EXCLUDED.params, "
        "job_id=EXCLUDED.job_id, origin=EXCLUDED.origin, actor=EXCLUDED.actor",
        (
            run_id,
            source_id,
            instance_id,
            source_id,
            source_version,
            name,
            spec.market,
            spec.universe,
            spec.interval,
            start,
            end,
            Jsonb(metrics),
            Jsonb(spec_payload),
            batch_id,
            Jsonb(params.get("overrides") or {}),
            str(job.get("id") or ""),
            origin,
            actor,
        ),
    )
    if not result.equity.empty:
        equity = result.equity
        execute_values(
            None,
            "INSERT INTO backtest_equity (run_id, trade_date, equity, cash, position_value, "
            "drawdown, benchmark, turnover, holdings, unrealized, margin_used, gross_exposure) "
            "VALUES %s "
            "ON CONFLICT (run_id, trade_date) DO UPDATE SET equity=EXCLUDED.equity, "
            "cash=EXCLUDED.cash, position_value=EXCLUDED.position_value, "
            "drawdown=EXCLUDED.drawdown, benchmark=EXCLUDED.benchmark, "
            "turnover=EXCLUDED.turnover, holdings=EXCLUDED.holdings, "
            "unrealized=EXCLUDED.unrealized, margin_used=EXCLUDED.margin_used, "
            "gross_exposure=EXCLUDED.gross_exposure",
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
                    float(row.get("unrealized", 0.0)),
                    float(row.get("margin_used", 0.0)),
                    float(row.get("gross_exposure", 0.0)),
                )
                for stamp, row in equity.iterrows()
            ],
        )
    if result.trades:
        execute_values(
            None,
            "INSERT INTO backtest_trades (run_id, market, trade_date, symbol, side, shares, price, "
            "amount, cost, status, reason, multiplier, position_effect) VALUES %s",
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
                    float(trade.get("multiplier", 1.0)),
                    str(trade.get("position_effect", "")),
                )
                for trade in result.trades
            ],
        )


_RUN_COLUMNS = (
    "run_id, strategy_id, instance_id, source_id, source_version, name, market, "
    "universe, interval, start_date, end_date, status, metrics, batch_id, params, "
    "created_at, finished_at, error"
)


def _run_filters(
    strategy_id: str = "",
    *,
    batch_id: str = "",
    status: str = "",
    q: str = "",
    date_from=None,
    date_to=None,
    source_version: int | None = None,
) -> tuple[str, list]:
    clauses = []
    params: list = []
    if strategy_id:
        clauses.append("strategy_id=%s")
        params.append(strategy_id)
    if batch_id:
        # A chunked sweep stores its runs under child batch ids.
        ids = jobs.batch_job_ids(batch_id)
        clauses.append("batch_id = ANY(%s::text[])")
        params.append(Array(ids))
    if status:
        clauses.append("status=%s")
        params.append(status)
    if source_version is not None:
        clauses.append("source_version=%s")
        params.append(int(source_version))
    if q.strip():
        clauses.append("name ILIKE %s")
        params.append(f"%{q.strip()}%")
    if date_from:
        clauses.append("created_at >= %s")
        params.append(date_from)
    if date_to:
        clauses.append("created_at < (%s::date + 1)")
        params.append(date_to)
    return ("WHERE " + " AND ".join(clauses)) if clauses else "", params


def list_batch_runs(batch_id: str, limit: int = 2000) -> list[dict]:
    """Every run of a sweep, child chunks included, for the results table."""
    where, params = _run_filters("", batch_id=batch_id)
    params.append(max(1, min(5000, int(limit))))
    return query(
        f"SELECT {_RUN_COLUMNS} FROM backtest_runs {where} ORDER BY created_at DESC LIMIT %s",
        tuple(params),
    )


def list_runs(
    limit: int = 50,
    strategy_id: str = "",
    *,
    offset: int = 0,
    batch_id: str = "",
    status: str = "",
    q: str = "",
    date_from=None,
    date_to=None,
    source_version: int | None = None,
) -> list[dict]:
    where, params = _run_filters(
        strategy_id,
        batch_id=batch_id,
        status=status,
        q=q,
        date_from=date_from,
        date_to=date_to,
        source_version=source_version,
    )
    params.extend([max(1, min(500, int(limit))), max(0, int(offset))])
    return query(
        f"SELECT {_RUN_COLUMNS} FROM backtest_runs {where} "
        "ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(params),
    )


def count_runs(
    strategy_id: str = "",
    *,
    batch_id: str = "",
    status: str = "",
    q: str = "",
    date_from=None,
    date_to=None,
    source_version: int | None = None,
) -> int:
    where, params = _run_filters(
        strategy_id,
        batch_id=batch_id,
        status=status,
        q=q,
        date_from=date_from,
        date_to=date_to,
        source_version=source_version,
    )
    row = query(f"SELECT count(*) AS n FROM backtest_runs {where}", tuple(params))
    return int(row[0]["n"]) if row else 0


def get_run(run_id: str) -> dict | None:
    rows = query("SELECT * FROM backtest_runs WHERE run_id=%s", (run_id,))
    return rows[0] if rows else None


def run_equity(run_id: str, limit: int = 5000, points: int = 0) -> list[dict]:
    rows = query(
        "SELECT trade_date, equity, cash, position_value, drawdown, benchmark, "
        "turnover, holdings FROM backtest_equity WHERE run_id=%s "
        "ORDER BY trade_date LIMIT %s",
        (run_id, int(limit)),
    )
    if points and len(rows) > points > 1:
        stride = max(1, len(rows) // points)
        sampled = rows[::stride]
        if sampled[-1] is not rows[-1]:
            sampled.append(rows[-1])
        rows = sampled
    for row in rows:
        row["trade_date"] = bar_label(row["trade_date"])
    return rows


def run_trades(run_id: str, limit: int = 500, offset: int = 0) -> list[dict]:
    rows = query(
        "SELECT * FROM backtest_trades WHERE run_id=%s ORDER BY trade_date, id LIMIT %s OFFSET %s",
        (run_id, max(1, int(limit)), max(0, int(offset))),
    )
    for row in rows:
        row["trade_date"] = bar_label(row["trade_date"])
    return rows


def count_trades(run_id: str) -> int:
    rows = query("SELECT count(*) AS n FROM backtest_trades WHERE run_id=%s", (run_id,))
    return int(rows[0]["n"]) if rows else 0


def count_trades_by_status(run_id: str) -> dict[str, int]:
    rows = query(
        "SELECT status, count(*) AS n FROM backtest_trades WHERE run_id=%s GROUP BY status",
        (run_id,),
    )
    counts = {str(row["status"]): int(row["n"]) for row in rows}
    counts["total"] = sum(counts.values())
    return counts


OVERLAY_RUN_COLUMNS = (
    "run_id",
    "name",
    "source_id",
    "source_version",
    "market",
    "universe",
    "interval",
    "start_date",
    "end_date",
    "status",
    "metrics",
    "created_at",
)


def _overlay_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _overlay_bars(market: str, symbol: str, interval: str, start, end, points: int) -> list[dict]:
    """OHLC for one symbol across the run window, downsampled for a chart."""
    first, last = _overlay_date(start), _overlay_date(end)
    if not first or not last:
        return []
    available = set(market_spec.available_fields(market, interval))
    fields: list[str] = [
        field for field in ("open", "high", "low", "close", "volume") if field in available
    ]
    if "close" not in fields:
        return []
    try:
        frame = market_bars.load_frame(market, [symbol], interval, first, last, fields)
    except Exception:
        logger.warning("overlay bars unavailable for %s %s", market, symbol, exc_info=True)
        return []
    if frame.empty:
        return []
    if points and len(frame) > points:
        frame = frame.iloc[:: max(1, len(frame) // points)]
    rows: list[dict] = []
    for item in frame.itertuples(index=False):
        row: dict[str, Any] = {"trade_date": bar_label(item.trade_date)}
        for field in fields:
            value = getattr(item, field)
            row[field] = None if pd.isna(value) else float(value)
        rows.append(row)
    return rows


def chart_overlay(run_id: str, symbol: str, points: int = 800) -> dict | None:
    """Compact run payload for the chart: equity, one symbol's fills and its bars."""
    run = get_run(run_id)
    if not run:
        return None
    markers = query(
        "SELECT trade_date, side, price, shares, reason FROM backtest_trades "
        "WHERE run_id=%s AND symbol=%s AND status='filled' AND side IN ('buy','sell') "
        "ORDER BY trade_date, id LIMIT 5000",
        (run_id, symbol),
    )
    counts = query(
        "SELECT side, count(*) AS n FROM backtest_trades "
        "WHERE run_id=%s AND symbol=%s AND status='filled' GROUP BY side",
        (run_id, symbol),
    )
    market = str(run.get("market") or "cn_a")
    interval = str(run.get("interval") or "1d")
    for marker in markers:
        marker["trade_date"] = bar_label(marker["trade_date"])
    return {
        "run": {key: run.get(key) for key in OVERLAY_RUN_COLUMNS},
        "symbol": symbol,
        "equity": run_equity(run_id, points=points),
        "markers": markers,
        "counts": {str(row["side"]): int(row["n"]) for row in counts},
        "bars": _overlay_bars(
            market, symbol, interval, run.get("start_date"), run.get("end_date"), points
        ),
    }


__all__ = [
    "BATCH_MAX_RUNS",
    "DEFAULT_INITIAL_CASH",
    "chart_overlay",
    "count_runs",
    "count_trades",
    "count_trades_by_status",
    "enqueue",
    "enqueue_batch",
    "expand_grid",
    "get_run",
    "list_runs",
    "poll_once",
    "run_claimed",
    "run_equity",
    "run_trades",
]
