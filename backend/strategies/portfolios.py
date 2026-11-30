"""Saved research portfolios: weighted combinations of completed backtests.

This is the Strategies → Portfolios layer. It does not rerun strategies; it
aligns the stored equity curves of selected runs, normalizes each to 1 at the
first common date and reports the weighted portfolio. That makes it cheap to
compare allocations after a sweep without duplicating the backtest engine.
"""

from __future__ import annotations

import uuid

import pandas as pd

from backend.backtest import metrics as backtest_metrics
from backend.core.db import execute, query, transaction
from backend.markets import spec as market_spec


class PortfolioError(ValueError):
    """Raised for an invalid portfolio or an unevaluable member set."""


def _normalise_members(members: list[dict]) -> list[dict]:
    cleaned: list[dict] = []
    seen: set[str] = set()
    for item in members:
        run_id = str(item.get("run_id") or "").strip()
        if not run_id:
            raise PortfolioError("each member needs a run_id")
        if run_id in seen:
            raise PortfolioError(f"run '{run_id}' appears twice")
        seen.add(run_id)
        try:
            weight = float(item.get("weight", 1.0))
        except (TypeError, ValueError) as exc:
            raise PortfolioError("member weight must be numeric") from exc
        if weight <= 0:
            raise PortfolioError("member weight must be positive")
        cleaned.append({"run_id": run_id, "weight": weight})
    if not cleaned:
        raise PortfolioError("a portfolio needs at least one backtest")
    return cleaned


def _check_members(members: list[dict]) -> list[dict]:
    run_ids = [item["run_id"] for item in members]
    placeholders = ",".join(["%s"] * len(run_ids))
    rows = query(
        "SELECT run_id, name, strategy_id, market, interval, status, metrics "
        "FROM backtest_runs "
        f"WHERE run_id IN ({placeholders})",
        tuple(run_ids),
    )
    by_id = {str(row["run_id"]): row for row in rows}
    out: list[dict] = []
    for item in members:
        row = by_id.get(item["run_id"])
        if not row:
            raise PortfolioError(f"unknown backtest run '{item['run_id']}'")
        if row["status"] != "completed":
            raise PortfolioError(f"run '{item['run_id']}' is {row['status']}, not completed")
        out.append(
            {
                "run_id": item["run_id"],
                "weight": item["weight"],
                "name": row.get("name") or item["run_id"],
                "strategy_id": row.get("strategy_id") or "",
                "market": row.get("market") or "cn_a",
                "interval": row.get("interval") or "1d",
                "metrics": row.get("metrics") or {},
            }
        )
    return out


def create(name: str, description: str, members: list[dict]) -> dict:
    name = name.strip()
    if not name:
        raise PortfolioError("portfolio name must not be empty")
    cleaned = _normalise_members(members)
    checked = _check_members(cleaned)
    portfolio_id = f"pf-{uuid.uuid4().hex[:10]}"
    with transaction():
        if query("SELECT 1 FROM strategy_portfolios WHERE name=%s", (name,)):
            raise PortfolioError(f"a portfolio named '{name}' already exists")
        execute(
            "INSERT INTO strategy_portfolios (portfolio_id, name, description) VALUES (%s, %s, %s)",
            (portfolio_id, name, description or ""),
        )
        for item in checked:
            execute(
                "INSERT INTO strategy_portfolio_members (portfolio_id, run_id, weight) "
                "VALUES (%s, %s, %s)",
                (portfolio_id, item["run_id"], item["weight"]),
            )
    return get(portfolio_id) or {}


def list_portfolios() -> list[dict]:
    return query(
        "SELECT p.portfolio_id, p.name, p.description, p.created_at, p.updated_at, "
        "       count(m.run_id) AS member_count "
        "FROM strategy_portfolios p "
        "LEFT JOIN strategy_portfolio_members m ON m.portfolio_id=p.portfolio_id "
        "GROUP BY p.portfolio_id ORDER BY p.updated_at DESC, p.name"
    )


def get(portfolio_id: str) -> dict | None:
    rows = query("SELECT * FROM strategy_portfolios WHERE portfolio_id=%s", (portfolio_id,))
    if not rows:
        return None
    portfolio = dict(rows[0])
    portfolio["members"] = query(
        "SELECT m.run_id, m.weight, r.name, r.strategy_id, r.market, r.interval, "
        "r.status, r.metrics "
        "FROM strategy_portfolio_members m "
        "LEFT JOIN backtest_runs r ON r.run_id=m.run_id "
        "WHERE m.portfolio_id=%s ORDER BY m.weight DESC, m.run_id",
        (portfolio_id,),
    )
    return portfolio


def update(portfolio_id: str, name: str, description: str, members: list[dict]) -> dict:
    if not query("SELECT 1 FROM strategy_portfolios WHERE portfolio_id=%s", (portfolio_id,)):
        raise PortfolioError(f"unknown portfolio '{portfolio_id}'")
    name = name.strip()
    if not name:
        raise PortfolioError("portfolio name must not be empty")
    checked = _check_members(_normalise_members(members))
    with transaction():
        clash = query(
            "SELECT 1 FROM strategy_portfolios WHERE name=%s AND portfolio_id<>%s",
            (name, portfolio_id),
        )
        if clash:
            raise PortfolioError(f"a portfolio named '{name}' already exists")
        execute(
            "UPDATE strategy_portfolios SET name=%s, description=%s, updated_at=NOW() "
            "WHERE portfolio_id=%s",
            (name, description or "", portfolio_id),
        )
        execute("DELETE FROM strategy_portfolio_members WHERE portfolio_id=%s", (portfolio_id,))
        for item in checked:
            execute(
                "INSERT INTO strategy_portfolio_members (portfolio_id, run_id, weight) "
                "VALUES (%s, %s, %s)",
                (portfolio_id, item["run_id"], item["weight"]),
            )
    return get(portfolio_id) or {}


def delete(portfolio_id: str) -> bool:
    return execute("DELETE FROM strategy_portfolios WHERE portfolio_id=%s", (portfolio_id,)) > 0


def _equity_series(run_id: str) -> tuple[pd.Series, pd.Series]:
    rows = query(
        "SELECT trade_date, equity, benchmark FROM backtest_equity "
        "WHERE run_id=%s ORDER BY trade_date",
        (run_id,),
    )
    if not rows:
        raise PortfolioError(f"run '{run_id}' has no equity rows")
    index = pd.to_datetime([row["trade_date"] for row in rows])
    equity = pd.Series([float(row["equity"]) for row in rows], index=index, dtype=float)
    benchmark = pd.Series(
        [float(row.get("benchmark") or 0.0) for row in rows], index=index, dtype=float
    )
    return equity, benchmark


def evaluate(portfolio_id: str, *, points: int = 600) -> dict:
    portfolio = get(portfolio_id)
    if not portfolio:
        raise PortfolioError(f"unknown portfolio '{portfolio_id}'")
    members = portfolio.get("members") or []
    if not members:
        raise PortfolioError("the portfolio has no members")
    curves: dict[str, pd.Series] = {}
    benchmarks: dict[str, pd.Series] = {}
    for member in members:
        try:
            equity, benchmark = _equity_series(str(member["run_id"]))
        except PortfolioError:
            raise
        curves[str(member["run_id"])] = equity
        benchmarks[str(member["run_id"])] = benchmark
    frame = pd.concat(curves, axis=1, join="inner").dropna(how="any")
    if len(frame) < 2:
        raise PortfolioError("the selected runs do not share enough trading dates")
    weights = {str(member["run_id"]): float(member["weight"]) for member in members}
    total_weight = sum(weights.values()) or 1.0
    normalized = frame.div(frame.iloc[0])
    combined = sum(
        normalized[run_id] * (weights[run_id] / total_weight) for run_id in frame.columns
    )
    bench_frame = pd.concat(benchmarks, axis=1, join="inner").reindex(frame.index)
    benchmark = None
    if not bench_frame.empty and (bench_frame.abs().sum().sum() > 0):
        bench_norm = bench_frame.div(bench_frame.iloc[0].replace(0, 1))
        benchmark = sum(
            bench_norm[run_id] * (weights[run_id] / total_weight) for run_id in bench_norm.columns
        )

    market = members[0].get("market") or "cn_a"
    intervals = {str(member.get("interval") or "1d") for member in members}
    if len(intervals) > 1:
        raise PortfolioError("portfolio members must run on the same bar interval")
    interval = next(iter(intervals))
    try:
        periods = market_spec.periods_per_year(market, interval)
    except Exception:  # noqa: BLE001 - mixed or unknown markets
        periods = 252
    result = backtest_metrics.compute_metrics(
        combined,
        benchmark,
        [],
        initial_cash=1.0,
        periods_per_year=periods,
    )
    member_rows = []
    for member in members:
        run_id = str(member["run_id"])
        series = curves[run_id]
        member_rows.append(
            {
                "run_id": run_id,
                "name": member.get("name") or run_id,
                "strategy_id": member.get("strategy_id") or "",
                "weight": float(member["weight"]),
                "total_return": float(series.iloc[-1] / series.iloc[0] - 1.0)
                if series.iloc[0]
                else 0.0,
                "sharpe": (member.get("metrics") or {}).get("sharpe"),
                "start": str(series.index[0].date()),
                "end": str(series.index[-1].date()),
            }
        )
    stride = max(1, len(combined) // max(1, int(points)))
    sampled = combined.iloc[::stride]
    if len(combined) and sampled.index[-1] != combined.index[-1]:
        sampled = pd.concat([sampled, combined.iloc[-1:]])
    series_out = [
        {
            "date": str(stamp.date()),
            "equity": float(value),
            "benchmark": float(benchmark.loc[stamp])
            if benchmark is not None and stamp in benchmark.index
            else None,
        }
        for stamp, value in sampled.items()
    ]
    return {
        "portfolio": portfolio,
        "members": member_rows,
        "metrics": result,
        "equity": series_out,
        "start": str(combined.index[0].date()),
        "end": str(combined.index[-1].date()),
    }


__all__ = [
    "PortfolioError",
    "create",
    "delete",
    "evaluate",
    "get",
    "list_portfolios",
    "update",
]
