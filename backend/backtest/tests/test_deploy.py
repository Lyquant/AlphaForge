"""Deploying a completed run pins its version and carries its sweep overrides."""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from backend.core.db import execute
from backend.strategies import instances, service
from backend.strategies.spec import StrategySpec


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _insert_run(run_id: str, strategy_id: str) -> None:
    execute(
        "INSERT INTO backtest_runs "
        "(run_id, strategy_id, source_id, source_version, name, market, universe, interval, "
        " start_date, end_date, status, metrics, spec, params) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            run_id,
            strategy_id,
            strategy_id,
            1,
            "sweep run",
            "cn_a",
            "stocks",
            "1d",
            date(2026, 1, 5),
            date(2026, 3, 5),
            "completed",
            Jsonb({"sharpe": 1.2}),
            Jsonb({"market": "cn_a", "universe": "stocks", "interval": "1d"}),
            Jsonb({"top_n": 7}),
        ),
    )


def test_deploy_reproduces_the_run_without_editing_the_strategy(client: TestClient):
    name = f"deploy_{uuid.uuid4().hex[:8]}"
    run_id = f"bt-deploy-{uuid.uuid4().hex[:8]}"
    source = service.create_strategy(
        StrategySpec.from_dict({"name": name, "expression": "Mean($close, 5)", "market": "cn_a"})
    )
    try:
        changed = StrategySpec.from_dict(
            {"name": name, "expression": "Mean($close, 5)", "market": "cn_a"}
        )
        changed.selection.top_n = 3
        service.update_strategy(source["strategy_id"], changed)
        _insert_run(run_id, source["strategy_id"])

        response = client.post(f"/api/backtest/runs/{run_id}/deploy", json={"status": "stopped"})
        assert response.status_code == 200, response.text
        instance = response.json()["instance"]
        assert instance["source_version"] == 1
        assert instance["config"]["deployed_from_run"] == run_id
        assert instance["config"]["overrides"] == {"top_n": 7}

        spec, version = instances.resolve_spec(instance["instance_id"])
        assert version == 1
        assert spec.selection.top_n == 7

        again = client.post(f"/api/backtest/runs/{run_id}/deploy", json={"status": "stopped"})
        assert again.status_code == 200
        assert again.json()["existing"] is True
        assert again.json()["instance"]["instance_id"] == instance["instance_id"]
    finally:
        execute("DELETE FROM backtest_runs WHERE run_id=%s", (run_id,))
        for row in instances.list_instances(source["strategy_id"]):
            instances.delete(row["instance_id"])
        service.delete_strategy(source["strategy_id"])


def test_deploy_rejects_an_unfinished_run(client: TestClient):
    name = f"deploy_{uuid.uuid4().hex[:8]}"
    run_id = f"bt-deploy-{uuid.uuid4().hex[:8]}"
    source = service.create_strategy(
        StrategySpec.from_dict({"name": name, "expression": "Mean($close, 5)", "market": "cn_a"})
    )
    try:
        _insert_run(run_id, source["strategy_id"])
        execute("UPDATE backtest_runs SET status='running' WHERE run_id=%s", (run_id,))
        response = client.post(f"/api/backtest/runs/{run_id}/deploy", json={})
        assert response.status_code == 409
    finally:
        execute("DELETE FROM backtest_runs WHERE run_id=%s", (run_id,))
        service.delete_strategy(source["strategy_id"])
