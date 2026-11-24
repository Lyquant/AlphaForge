"""Parameter-grid batch backtests."""

from __future__ import annotations

import uuid

import pytest

from backend.backtest import runner
from backend.core import jobs
from backend.strategies import service as strategy_service
from backend.strategies.spec import StrategyError, StrategySpec


def _strategy() -> tuple[dict, StrategySpec]:
    name = f"batch_{uuid.uuid4().hex[:8]}"
    spec = StrategySpec.from_dict(
        {
            "name": name,
            "expression": "Mean($close, 5)",
            "market": "cn_a",
            "universe": "stocks",
            "selection": {"mode": "top_n", "top_n": 5},
            "constraints": {"max_weight": 0.2, "max_holdings": 5},
        }
    )
    row = strategy_service.create_strategy(spec)
    return row, spec


def test_grid_expands_and_respects_the_cap():
    combos = runner.expand_grid({"top_n": [10, 20], "max_weight": [0.1, 0.2]})
    assert len(combos) == 4
    assert {"top_n": 10, "max_weight": 0.1} in combos
    assert len(runner.expand_grid({})) == 1
    with pytest.raises(StrategyError):
        runner.expand_grid({"top_n": [1, 2, 3]}, max_runs=2)
    with pytest.raises(StrategyError):
        runner.expand_grid({"top_n": []})


def test_strategy_with_overrides_validates_values():
    _, spec = _strategy()
    tuned = spec.with_overrides({"top_n": 7, "max_weight": 0.25, "params.lookback": 20})
    assert tuned.selection.top_n == 7
    assert tuned.constraints.max_weight == 0.25
    assert tuned.params == {"lookback": 20}
    assert spec.selection.top_n == 5
    with pytest.raises(StrategyError):
        spec.with_overrides({"unknown": 1})
    with pytest.raises(StrategyError):
        spec.with_overrides({"max_weight": 0})


def test_enqueue_batch_creates_child_jobs(monkeypatch):
    monkeypatch.setenv("WORKER_MODE", "external")
    row, _ = _strategy()
    try:
        result = runner.enqueue_batch(
            row["strategy_id"],
            grid={"top_n": [3, 5], "max_weight": [0.1, 0.2]},
            name="grid smoke",
            initial_cash=100_000.0,
        )
        assert result["total"] == 4
        assert len(result["job_ids"]) == 4
        batch = jobs.get_batch(result["batch_id"])
        assert batch and batch["total"] == 4
        assert batch["queued"] == 4
        children = jobs.job_rows(parent_id=result["batch_id"], limit=10)
        assert len(children) == 4
        overrides = {(row["params"] or {}).get("overrides", {}).get("top_n") for row in children}
        assert overrides == {3, 5}
    finally:
        strategy_service.delete_strategy(row["strategy_id"])


def test_batch_rejects_an_invalid_override(monkeypatch):
    monkeypatch.setenv("WORKER_MODE", "external")
    row, _ = _strategy()
    try:
        with pytest.raises(StrategyError):
            runner.enqueue_batch(row["strategy_id"], grid={"max_weight": [0]})
    finally:
        strategy_service.delete_strategy(row["strategy_id"])
