"""External worker mode: enqueue in the API, execute in poll_once."""

from __future__ import annotations

import uuid

from backend.backtest import runner
from backend.core import jobs
from backend.strategies import instances
from backend.strategies import service as strategy_service
from backend.strategies.spec import StrategySpec


def test_external_worker_claims_and_completes_a_backtest(monkeypatch):
    monkeypatch.setenv("WORKER_MODE", "external")
    name = f"worker_{uuid.uuid4().hex[:8]}"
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
    instance = instances.create(
        row["strategy_id"], f"{name}_inst", execution_mode="paper", status="stopped"
    )
    try:
        queued = runner.enqueue(
            "",
            instance_id=instance["instance_id"],
            start_date=None,
            end_date=None,
            name="worker smoke",
            initial_cash=100_000.0,
        )
        job = jobs.job_row(queued["id"])
        assert job and job["status"] == "queued"

        assert runner.poll_once() >= 1
        finished = jobs.job_row(queued["id"])
        assert finished and finished["status"] == "completed"
        run = runner.get_run(queued["run_id"])
        assert run and run["status"] == "completed"
        assert run["instance_id"] == instance["instance_id"]
        assert run["source_version"] == 1
        assert run["metrics"]
    finally:
        instances.delete(instance["instance_id"])
        strategy_service.delete_strategy(row["strategy_id"])


def test_run_records_the_pinned_version_not_the_latest(monkeypatch):
    import uuid

    monkeypatch.setenv("WORKER_MODE", "external")
    name = f"pinned_{uuid.uuid4().hex[:8]}"
    first = StrategySpec.from_dict(
        {
            "name": name,
            "expression": "Mean($close, 5)",
            "market": "cn_a",
            "universe": "stocks",
            "selection": {"mode": "top_n", "top_n": 3},
            "constraints": {"max_weight": 0.3, "max_holdings": 3},
        }
    )
    row = strategy_service.create_strategy(first)
    instance = instances.create(
        row["strategy_id"], f"{name}_inst", execution_mode="paper", status="stopped"
    )
    try:
        second = StrategySpec.from_dict({**first.to_dict(), "expression": "Mean($close, 20)"})
        strategy_service.update_strategy(row["strategy_id"], second)
        queued = runner.enqueue("", instance_id=instance["instance_id"], initial_cash=100_000.0)
        assert runner.poll_once() >= 1
        run = runner.get_run(queued["run_id"])
        assert run and run["status"] == "completed"
        assert run["source_version"] == 1
    finally:
        instances.delete(instance["instance_id"])
        strategy_service.delete_strategy(row["strategy_id"])
