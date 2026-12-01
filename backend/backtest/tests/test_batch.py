"""Parameter-grid batch backtests."""

from __future__ import annotations

import uuid

import pytest

from backend.backtest import runner
from backend.core import jobs
from backend.core.db import execute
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


def test_pool_strategy_can_sweep_its_pool_version():
    from backend.strategies.spec import StrategySpec

    spec = StrategySpec(
        name="pool sweep",
        expression="",
        engine="pool",
        factor_pool_id="pool-abc",
        factor_pool_version=1,
    )
    tuned = spec.with_overrides({"factor_pool_version": 3})
    assert tuned.factor_pool_version == 3
    assert spec.factor_pool_version == 1

    expression_spec = _strategy()[1]
    with pytest.raises(StrategyError):
        expression_spec.with_overrides({"factor_pool_version": 2})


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


def test_a_large_sweep_splits_into_child_batches(monkeypatch):
    monkeypatch.setenv("WORKER_MODE", "external")
    monkeypatch.setattr(runner, "BATCH_CHUNK_SIZE", 2)
    row, _ = _strategy()
    try:
        result = runner.enqueue_batch(
            row["strategy_id"],
            grid={"top_n": [3, 5], "max_weight": [0.1, 0.2]},
            name="chunked",
        )
        batch_id = result["batch_id"]
        assert result["total"] == 4
        assert result["chunks"] == [f"{batch_id}-1", f"{batch_id}-2"]
        assert len(result["job_ids"]) == 4
        batch = jobs.get_batch(batch_id)
        assert batch["total"] == 4 and batch["queued"] == 4
        assert jobs.batch_job_ids(batch_id) == [batch_id, f"{batch_id}-1", f"{batch_id}-2"]
        assert len(jobs.job_rows(parent_id=f"{batch_id}-1", limit=10)) == 2
        listed = {item["batch_id"] for item in jobs.list_batches(200, 0)}
        assert batch_id in listed
        assert f"{batch_id}-1" not in listed
    finally:
        strategy_service.delete_strategy(row["strategy_id"])


def test_batch_runs_are_collected_across_chunks():
    strategy_id = f"st-{uuid.uuid4().hex[:8]}"
    batch_id = f"btb-{uuid.uuid4().hex[:8]}"
    jobs.create_batch(batch_id, "backtest", total=2, params={"strategy_id": strategy_id})
    for part in (1, 2):
        jobs.create_batch(
            f"{batch_id}-{part}",
            "backtest",
            total=1,
            params={"parent_batch_id": batch_id},
            parent_batch_id=batch_id,
        )
        execute(
            "INSERT INTO backtest_runs (run_id, strategy_id, batch_id, status, params) "
            "VALUES (%s, %s, %s, 'completed', %s)",
            (
                f"bt-{uuid.uuid4().hex[:8]}",
                strategy_id,
                f"{batch_id}-{part}",
                {"params.lookback": 20 * part},
            ),
        )
    try:
        runs = runner.list_batch_runs(batch_id)
        assert len(runs) == 2
        assert sorted(key for run in runs for key in run["params"]) == [
            "params.lookback",
            "params.lookback",
        ]
    finally:
        execute("DELETE FROM backtest_runs WHERE batch_id LIKE %s", (f"{batch_id}%",))
        execute("DELETE FROM job_batches WHERE batch_id LIKE %s", (f"{batch_id}%",))


def test_a_failed_run_is_still_recorded():
    """A sweep must show its failures; a failed job leaves the run row behind."""
    strategy_id = f"st-{uuid.uuid4().hex[:8]}"
    batch_id = f"btb-{uuid.uuid4().hex[:8]}"
    run_id = f"bt-{uuid.uuid4().hex[:8]}"
    job = {
        "id": "job-probe",
        "params": {
            "source_id": strategy_id,
            "batch_id": batch_id,
            "name": "doomed",
            "overrides": {"params.lookback": 30},
        },
    }
    try:
        runner._persist_failure(run_id, job, "no market data in this window", "failed")
        saved = runner.get_run(run_id)
        assert saved["status"] == "failed"
        assert "no market data" in saved["error"]
        assert saved["batch_id"] == batch_id
        assert saved["params"] == {"params.lookback": 30}
        assert [run["run_id"] for run in runner.list_batch_runs(batch_id)] == [run_id]
    finally:
        execute("DELETE FROM backtest_runs WHERE run_id=%s", (run_id,))
