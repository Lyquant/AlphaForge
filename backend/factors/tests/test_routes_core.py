"""Factor registration validation and definition versions."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


def _register(client: TestClient, name: str, expression: str = "$close"):
    return client.post(
        "/api/factor/",
        params={"factor_name": name, "expression": expression},
    )


def test_registration_rejects_an_unparsable_expression(client: TestClient):
    resp = _register(client, "ver_bad", "NoSuchFunction($close, 5)")
    assert resp.status_code == 400
    assert "NoSuchFunction" in resp.text or "unknown" in resp.text.lower()


def test_registration_creates_version_one(client: TestClient):
    resp = _register(client, "ver_one")
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == 1

    payload = client.get("/api/factor/ver_one/versions").json()
    assert payload["current_version"] == 1
    assert [row["version"] for row in payload["versions"]] == [1]
    assert payload["versions"][0]["expression"] == "$close"


def test_expression_update_and_restore_append_versions(client: TestClient):
    _register(client, "ver_edit", "$close")

    updated = client.patch(
        "/api/factor/ver_edit/expression", json={"expression": "$open / $close"}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2

    restored = client.post("/api/factor/ver_edit/versions/1/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["changed"] is True
    assert restored.json()["version"] == 3

    detail = client.get("/api/factor/ver_edit").json()
    assert detail["factor"]["expression"] == "$close"
    assert detail["factor"]["current_version"] == 3

    versions = client.get("/api/factor/ver_edit/versions").json()["versions"]
    assert [row["version"] for row in versions] == [3, 2, 1]


def test_ic_rows_record_the_definition_that_produced_them(client: TestClient):
    _register(client, "ver_ic", "$close")
    pushed = client.put(
        "/api/factor/ver_ic/ic",
        json={"batch_id": "ver-ic-1", "universe": "all", "ic_mean": 0.03},
    )
    assert pushed.status_code == 200, pushed.text

    detail = client.get("/api/factor/ver_ic", params={"interval": "1d"}).json()
    library = detail["libraries"][0]
    assert library["version"] == 1
    assert library["ic_stale"] is False

    # Editing the definition does not rewrite the stored IC row; it is now
    # flagged as produced by an older definition.
    client.patch("/api/factor/ver_ic/expression", json={"expression": "$open"})
    detail = client.get("/api/factor/ver_ic", params={"interval": "1d"}).json()
    assert detail["libraries"][0]["ic_stale"] is True
