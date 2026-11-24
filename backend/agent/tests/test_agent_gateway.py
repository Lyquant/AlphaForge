"""Agent Gateway v1 — contract, compile and read endpoints."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from backend.strategies import service

CODE = '''
def initialize(context):
    context.set_universe(["600000.SH"])
    context.set_warmup(5)

def handle_data(context, data):
    order_target_percent("600000.SH", 0.5, reason="agent")
'''


@pytest.fixture
def client():
    os.environ.pop("REQUIRE_API_TOKEN", None)
    os.environ.pop("ALPHAFORGE_API_TOKEN", None)
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def test_contract_lists_the_api_surface(client: TestClient):
    response = client.get("/api/agent/v1/authoring-contract")
    assert response.status_code == 200
    payload = response.json()
    assert payload["strategy"]["entrypoints"]["handle_data"]
    assert "get_history" in payload["strategy"]["functions"]
    assert payload["indicator"]["indicators"]


def test_compile_source_is_idempotent(client: TestClient):
    body = {"code": CODE, "market": "cn_a", "interval": "1d", "params": {}}
    first = client.post(
        "/api/agent/v1/strategy-sources/compile",
        json=body,
        headers={"Idempotency-Key": "compile-1"},
    )
    assert first.status_code == 200
    assert first.json()["valid"] is True
    second = client.post(
        "/api/agent/v1/strategy-sources/compile",
        json=body,
        headers={"Idempotency-Key": "compile-1"},
    )
    assert second.json().get("idempotent_replay") is True


def test_save_source_and_list(client: TestClient):
    name = "agent_gateway_test"
    response = client.post(
        "/api/agent/v1/strategy-sources",
        json={"name": name, "code": CODE, "market": "cn_a", "interval": "1d", "params": {}},
    )
    assert response.status_code == 200
    row = response.json()["strategy"]
    try:
        assert row["engine"] == "code"
        listed = client.get("/api/agent/v1/strategies").json()
        assert any(item["strategy_id"] == row["strategy_id"] for item in listed["strategies"])
    finally:
        service.delete_strategy(row["strategy_id"])


def test_unknown_job_is_404(client: TestClient):
    assert client.get("/api/agent/v1/jobs/nope").status_code == 404
