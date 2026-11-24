"""Saved strategy portfolios over completed backtest equity curves."""

from __future__ import annotations

import uuid

import pytest

from backend.core.db import execute
from backend.strategies import portfolios


def _run(run_id: str, name: str, values: list[float]) -> None:
    execute(
        "INSERT INTO backtest_runs (run_id, strategy_id, name, market, status, metrics) "
        "VALUES (%s, %s, %s, 'cn_a', 'completed', '{}'::jsonb)",
        (run_id, "", name),
    )
    for index, value in enumerate(values):
        execute(
            "INSERT INTO backtest_equity (run_id, trade_date, equity, benchmark) "
            "VALUES (%s, %s, %s, %s)",
            (run_id, f"2026-01-0{index + 1}", value, 1.0),
        )


def test_weighted_portfolio_aligns_and_combines_equity():
    suffix = uuid.uuid4().hex[:6]
    run_a = f"bt-th-{suffix}-a"
    run_b = f"bt-th-{suffix}-b"
    _run(run_a, "A", [1.0, 1.1, 1.2])
    _run(run_b, "B", [1.0, 0.95, 0.9])
    portfolio = portfolios.create(
        f"test-portfolio-{suffix}",
        "",
        [{"run_id": run_a, "weight": 0.5}, {"run_id": run_b, "weight": 0.5}],
    )
    try:
        result = portfolios.evaluate(portfolio["portfolio_id"])
        assert result["metrics"]["total_return"] == pytest.approx(0.05, abs=1e-6)
        assert len(result["equity"]) == 3
        assert len(result["members"]) == 2
        assert result["start"] == "2026-01-01"
        assert result["end"] == "2026-01-03"
    finally:
        portfolios.delete(portfolio["portfolio_id"])


def test_portfolio_rejects_unknown_run():
    with pytest.raises(portfolios.PortfolioError):
        portfolios.create("bad-portfolio", "", [{"run_id": "missing-run", "weight": 1}])
