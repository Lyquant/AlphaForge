"""Indicator signal alerts: CRUD and threshold crossings."""

from __future__ import annotations

import pytest

from backend.indicators import alerts, compute, custom


def _ma_rule() -> tuple[float, str]:
    frame = compute.load_bars("600000.SH", None, None)
    values = compute.compute("ma", frame, {"window": 5})["ma"].dropna()
    previous, latest = float(values.iloc[-2]), float(values.iloc[-1])
    operator = "above" if latest > previous else "below"
    return (previous + latest) / 2.0, operator


def test_alert_crud_and_crossing():
    threshold, operator = _ma_rule()
    alert = alerts.create(
        "ma",
        "600000.SH",
        params={"window": 5},
        rule={"output": "ma", "operator": operator, "threshold": threshold},
    )
    try:
        assert alert["status"] == "running"
        assert alerts.list_alerts("running")[0]["alert_id"] == alert["alert_id"]

        result = alerts.check(alert["alert_id"])
        assert result["triggered"]
        assert alerts.events(alert["alert_id"])

        # The same bar cannot fire twice.
        again = alerts.check(alert["alert_id"])
        assert again["triggered"] == []

        updated = alerts.update(alert["alert_id"], status="paused")
        assert updated["status"] == "paused"
        assert alerts.check(alert["alert_id"])["triggered"] == []
    finally:
        alerts.delete(alert["alert_id"])


def test_due_alerts_are_leased_once():
    alert = alerts.create(
        "ma",
        "600000.SH",
        params={"window": 5},
        rule={"output": "ma", "operator": "above", "threshold": 1.0},
        interval_seconds=60,
    )
    try:
        first = alerts.claim_due(10)
        assert [row["alert_id"] for row in first] == [alert["alert_id"]]
        second = alerts.claim_due(10)
        assert alert["alert_id"] not in [row["alert_id"] for row in second]
    finally:
        alerts.delete(alert["alert_id"])


def test_alert_rejects_unknown_indicator():
    with pytest.raises(alerts.AlertError):
        alerts.create("nope", "600000.SH", rule={"operator": "above", "threshold": 1})


def test_alert_rejects_bad_operator():
    with pytest.raises(alerts.AlertError):
        alerts.create("ma", "600000.SH", rule={"operator": "sideways", "threshold": 1})


def test_custom_indicator_versions_and_alert_binding():
    row = custom.create_custom("AlertVerProbe", "CLOSE", panel="subpanel")
    key = row["indicator_key"]
    try:
        assert custom.latest_version(key) == 1
        custom.update_custom(key, "CLOSE * 2", note="v2")
        assert custom.latest_version(key) == 2
        output = key.split(":", 1)[-1]
        alert = alerts.create(
            key,
            "600000.SH",
            rule={"output": output, "operator": "above", "threshold": 0},
        )
        try:
            assert alert["indicator_version"] == 2
            assert alerts.due_alerts()
        finally:
            alerts.delete(alert["alert_id"])
    finally:
        custom.delete_custom(key)


def test_alert_accepts_compound_conditions():
    alert = alerts.create(
        "macd",
        "600000.SH",
        params={"fast": 12, "slow": 26, "signal": 9},
        rule={
            "logic": "and",
            "conditions": [
                {"output": "dif", "operator": "above", "threshold": -100.0},
                {"output": "dea", "operator": "above", "threshold": -100.0},
            ],
        },
    )
    try:
        stored = alerts.get(alert["alert_id"])
        assert stored["rule"]["logic"] == "and"
        assert len(stored["rule"]["conditions"]) == 2
    finally:
        alerts.delete(alert["alert_id"])


def test_alert_rejects_bad_compound_logic():
    with pytest.raises(alerts.AlertError):
        alerts.create(
            "ma",
            "600000.SH",
            params={"window": 5},
            rule={
                "logic": "xor",
                "conditions": [{"output": "ma", "operator": "above", "threshold": 1.0}],
            },
        )
