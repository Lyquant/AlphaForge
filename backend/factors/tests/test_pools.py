"""Factor pools: scoped membership, immutable versions and combined signals."""

from __future__ import annotations

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.core.db import execute
from backend.factors import pools
from backend.factors.engine.panel import Panel
from backend.strategies import service as strategy_service
from backend.strategies.spec import StrategySpec


def _factor(name: str, expression: str) -> None:
    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, expression) "
        "VALUES (%s, %s, %s)",
        (f"fid-{name}", name, expression),
    )


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _body(**overrides):
    payload = {
        "name": "pool test",
        "description": "two factors",
        "market": "cn_a",
        "universe": "stocks",
        "interval": "1d",
        "weighting": "equal",
        "normalization": "cs_zscore",
        "members": [{"factor_name": "pool_f1"}, {"factor_name": "pool_f2"}],
    }
    payload.update(overrides)
    return payload


def test_pool_crud_versions_and_snapshots(client: TestClient):
    _factor("pool_f1", "$close/Ref($close,5)-1")
    _factor("pool_f2", "Std($close,10)")

    created = client.post("/api/factor/pools", json=_body(transform="orthogonalize_sequential"))
    assert created.status_code == 200, created.text
    pool = created.json()["pool"]
    pool_id = pool["pool_id"]
    assert pool["current_version"] == 1
    assert pool["transform"] == "orthogonalize_sequential"
    assert len(pool["members"]) == 2

    listed = client.get("/api/factor/pools")
    assert listed.status_code == 200
    assert [row["pool_id"] for row in listed.json()["pools"]] == [pool_id]

    updated = client.put(
        f"/api/factor/pools/{pool_id}",
        json={
            "weighting": "manual",
            "members": [
                {"factor_name": "pool_f1", "weight": 3},
                {"factor_name": "pool_f2", "weight": 1},
            ],
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["pool"]["current_version"] == 2
    assert updated.json()["pool"]["weighting"] == "manual"

    versions = client.get(f"/api/factor/pools/{pool_id}/versions").json()["versions"]
    assert [row["version"] for row in versions] == [2, 1]

    v1 = client.get(f"/api/factor/pools/{pool_id}?version=1").json()["pool"]
    assert v1["weighting"] == "equal"
    assert v1["transform"] == "orthogonalize_sequential"
    assert {row["factor_name"] for row in v1["members"]} == {"pool_f1", "pool_f2"}
    assert all(row.get("expression") for row in v1["members"])

    restored = client.post(f"/api/factor/pools/{pool_id}/restore/1")
    assert restored.status_code == 200, restored.text
    assert restored.json()["pool"]["current_version"] == 3
    assert restored.json()["pool"]["weighting"] == "equal"

    assert client.delete(f"/api/factor/pools/{pool_id}").status_code == 200
    assert client.get(f"/api/factor/pools/{pool_id}").status_code == 404


def test_pool_transform_orthogonalises_members(monkeypatch):
    index = pd.date_range("2026-01-01", periods=4, freq="B")
    columns = [f"s{i}" for i in range(12)]
    values = [[float(i + j) for i in range(12)] for j in range(4)]
    close = pd.DataFrame(values, index=index, columns=columns)
    panel = Panel(
        market="cn_a",
        fields={"close": close},
        index=index,
        columns=columns,
        analysis_start=index[0],
        analysis_end=index[-1],
        universe="stocks",
        interval="1d",
    )
    frames = [close.copy(), close.copy()]
    calls = {"n": 0}

    def fake_evaluate(_ast, _panel):
        frame = frames[calls["n"] % len(frames)]
        calls["n"] += 1
        return frame

    monkeypatch.setattr(pools, "load_panel", lambda *args, **kwargs: panel)
    monkeypatch.setattr(pools, "evaluate_frame", fake_evaluate)
    base = {
        "market": "cn_a",
        "universe": "stocks",
        "interval": "1d",
        "weighting": "equal",
        "normalization": "cs_zscore",
        "members": [
            {"factor_name": "a", "expression": "$close", "weight": 1, "direction": "higher_is_long"},
            {"factor_name": "b", "expression": "$close", "weight": 1, "direction": "higher_is_long"},
        ],
    }
    _p, raw = pools.compute_pool_signal({**base, "transform": "none"})
    calls["n"] = 0
    _p, transformed = pools.compute_pool_signal(
        {**base, "transform": "orthogonalize_sequential"}
    )
    assert not transformed.equals(raw)
    # Identical members: sequential residualisation removes the second one.
    assert transformed.abs().sum().sum() < raw.abs().sum().sum()


def test_pool_validation_errors(client: TestClient):
    _factor("pool_f1", "$close")
    bad = client.post("/api/factor/pools", json=_body(members=[]))
    assert bad.status_code == 400
    unknown = client.post(
        "/api/factor/pools",
        json=_body(members=[{"factor_name": "missing_factor"}]),
    )
    assert unknown.status_code == 400
    negative = client.post(
        "/api/factor/pools",
        json=_body(members=[{"factor_name": "pool_f1", "weight": -1}]),
    )
    assert negative.status_code == 400
    bad_universe = client.post(
        "/api/factor/pools", json=_body(universe="not_a_universe")
    )
    assert bad_universe.status_code == 400
    assert client.get("/api/factor/pools/pool-missing").status_code == 404


def _panel() -> Panel:
    index = pd.date_range("2026-01-01", periods=4, freq="B")
    columns = ["A", "B", "C"]
    close = pd.DataFrame(
        [
            [1.0, 2.0, 3.0],
            [2.0, 1.0, 3.0],
            [3.0, 3.0, 1.0],
            [1.0, 4.0, 2.0],
        ],
        index=index,
        columns=columns,
    )
    return Panel(
        market="cn_a",
        fields={"close": close},
        index=index,
        columns=columns,
        analysis_start=index[0],
        analysis_end=index[-1],
        universe="stocks",
        interval="1d",
    )


def test_compute_pool_signal_combines_normalised_members(monkeypatch):
    panel = _panel()
    frames = [panel.close().copy(), panel.close()[panel.columns[::-1]].copy()]
    calls = {"n": 0}

    def fake_evaluate(ast, _panel):
        frame = frames[calls["n"] % len(frames)]
        calls["n"] += 1
        return frame

    monkeypatch.setattr(pools, "load_panel", lambda *args, **kwargs: panel)
    monkeypatch.setattr(pools, "evaluate_frame", fake_evaluate)
    snapshot = {
        "market": "cn_a",
        "universe": "stocks",
        "interval": "1d",
        "weighting": "equal",
        "normalization": "cs_zscore",
        "members": [
            {"factor_name": "a", "expression": "$close", "weight": 1, "direction": "higher_is_long"},
            {"factor_name": "b", "expression": "$close", "weight": 1, "direction": "higher_is_long"},
        ],
    }
    _panel_result, values = pools.compute_pool_signal(snapshot)
    assert values.shape == panel.close().shape
    assert values.notna().any().any()
    # z-scoring each member first means opposite cross-sections cancel out;
    # the combined signal must not simply equal the raw close panel.
    assert not values.equals(panel.close())


def test_lower_is_long_flips_the_member(monkeypatch):
    panel = _panel()
    monkeypatch.setattr(pools, "load_panel", lambda *args, **kwargs: panel)
    monkeypatch.setattr(pools, "evaluate_frame", lambda ast, p: p.close().copy())
    base = {
        "market": "cn_a",
        "universe": "stocks",
        "interval": "1d",
        "weighting": "equal",
        "normalization": "cs_zscore",
    }
    high = {
        **base,
        "members": [
            {"factor_name": "a", "expression": "$close", "direction": "higher_is_long"}
        ],
    }
    low = {
        **base,
        "members": [
            {"factor_name": "a", "expression": "$close", "direction": "lower_is_long"}
        ],
    }
    _p1, v1 = pools.compute_pool_signal(high)
    _p2, v2 = pools.compute_pool_signal(low)
    assert (v1 + v2).abs().max().max() < 1e-9


@pytest.mark.market_integration
def test_pool_strategy_pins_the_version_and_dispatches(monkeypatch):
    _factor("pool_f1", "$close")
    pool = pools.create_pool(
        "strategy pool",
        market="cn_a",
        universe="stocks",
        interval="1d",
        members=[{"factor_name": "pool_f1"}],
    )
    spec = StrategySpec.from_dict(
        {
            "name": "pool strategy",
            "engine": "pool",
            "factor_pool_id": pool["pool_id"],
            "market": "cn_a",
            "universe": "stocks",
            "interval": "1d",
            "selection": {"mode": "top_n", "top_n": 2},
            "constraints": {"max_weight": 1.0, "max_holdings": 10},
        }
    )
    strategy_service._prepare_spec(spec)
    assert spec.factor_pool_version == 1

    panel = _panel()
    panel.fields["amount"] = panel.close() * 1000.0
    monkeypatch.setattr(
        pools,
        "compute_pool_signal",
        lambda snapshot, **kwargs: (panel, panel.close()),
    )
    result = strategy_service.compute_signal(spec)
    assert list(result.weights.columns) == panel.columns
    assert result.weights.shape[0] == panel.close().shape[0]
    assert (result.weights.sum(axis=1) <= 1.0 + 1e-9).all()
