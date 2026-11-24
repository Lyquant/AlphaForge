"""Registry and route tests for code-authored strategies."""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.strategies import service
from backend.strategies.spec import StrategySpec

CODE = '''
def initialize(context):
    context.set_universe(["600000.SH", "600001.SH"])
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(5)

def handle_data(context, data):
    order_target_percent("600000.SH", 0.5, reason="test")
'''


@pytest.fixture
def client():
    os.environ.pop("REQUIRE_API_TOKEN", None)
    os.environ.pop("ALPHAFORGE_API_TOKEN", None)
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _spec(name: str) -> StrategySpec:
    return StrategySpec.from_dict(
        {
            "name": name,
            "engine": "code",
            "code": CODE,
            "market": "cn_a",
            "interval": "1d",
            "params": {"lookback": 20},
        }
    )


def test_code_strategy_round_trips_through_the_registry():
    name = f"code_runtime_{uuid.uuid4().hex[:8]}"
    row = service.create_strategy(_spec(name))
    try:
        assert row["engine"] == "code"
        assert row["code"] == CODE
        assert row["code_hash"] == service.code_runtime.hash_code(CODE)
        assert row["manifest"]["universe"] == ["600000.SH", "600001.SH"]
        assert row["params"] == {"lookback": 20}

        loaded = service.load_spec(row["strategy_id"])
        assert loaded.engine == "code"
        assert loaded.code_hash == row["code_hash"]
        assert loaded.manifest["warmup"] == 5
    finally:
        service.delete_strategy(row["strategy_id"])


def test_editing_code_changes_the_hash():
    name = f"code_runtime_{uuid.uuid4().hex[:8]}"
    row = service.create_strategy(_spec(name))
    try:
        updated = _spec(name)
        updated.code = CODE.replace("0.5", "0.4")
        service.update_strategy(row["strategy_id"], updated)
        reloaded = service.get_strategy(row["strategy_id"])
        assert reloaded["code_hash"] != row["code_hash"]
        assert reloaded["code_hash"] == service.code_runtime.hash_code(updated.code)
    finally:
        service.delete_strategy(row["strategy_id"])


def test_legacy_rows_default_to_the_expression_engine():
    spec = service.row_to_spec(
        {
            "strategy_name": "legacy",
            "description": "",
            "market": "cn_a",
            "expression": "close",
            "factor_name": "",
            "direction": "higher_is_long",
            "rebalance": "weekly",
            "weighting": "equal",
        }
    )
    assert spec.engine == "expression"
    assert spec.code == ""


def test_validate_route_returns_an_envelope_for_good_and_bad_code(client: TestClient):
    good = client.post(
        "/api/strategy/validate",
        json={"code": CODE, "market": "cn_a", "interval": "1d", "params": {}},
    )
    assert good.status_code == 200
    payload = good.json()
    assert payload["valid"] is True
    assert payload["manifest"]["universe"] == ["600000.SH", "600001.SH"]

    bad = client.post(
        "/api/strategy/validate",
        json={"code": "import os\n", "market": "cn_a", "interval": "1d", "params": {}},
    )
    assert bad.status_code == 200
    payload = bad.json()
    assert payload["valid"] is False
    assert payload["errors"]
