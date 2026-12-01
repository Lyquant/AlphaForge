"""Chart window, downsample aggregation and alert rule extensions."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from backend.indicators import alerts, compute, routes


def test_sample_aggregates_ohlc_instead_of_striding():
    payload = {
        "dates": [f"2026-01-{day:02d}" for day in range(1, 11)],
        "times": list(range(10)),
        "bars": {
            "open": [1.0, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            "high": [2.0, 3, 4, 9, 6, 7, 8, 20, 10, 11],
            "low": [0.5, 1, 2, 0.1, 4, 5, 6, 7, 8, 9],
            "close": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5, 10.5],
            "volume": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            "factor": [1.0] * 10,
        },
        "series": [{"id": "i1", "series": {"ma": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]}}],
    }
    sampled = routes._sample(payload, 5)
    assert sampled["bucket"] == 2
    assert sampled["source_points"] == 10
    assert sampled["dates"] == [
        "2026-01-02",
        "2026-01-04",
        "2026-01-06",
        "2026-01-08",
        "2026-01-10",
    ]
    assert sampled["bars"]["open"] == [1.0, 3, 5, 7, 9]
    assert sampled["bars"]["high"] == [3.0, 9, 7, 20, 11]
    assert sampled["bars"]["low"] == [0.5, 0.1, 4, 6, 8]
    assert sampled["bars"]["close"] == [2.5, 4.5, 6.5, 8.5, 10.5]
    assert sampled["bars"]["volume"] == [3.0, 7, 11, 15, 19]
    assert sampled["series"][0]["series"]["ma"] == [2.0, 4, 6, 8, 10]


def test_warmup_scales_with_the_bar_interval():
    assert compute.warmup_days("1d") > 400
    assert compute.warmup_days("1w") > compute.warmup_days("1d")
    assert compute.warmup_days("1m") < 60


def test_window_plan_adds_warmup_before_explicit_start():
    start, lookback, warmup, trim = routes._window_plan(
        date(2026, 1, 1), None, None, "1d"
    )
    assert start == date(2026, 1, 1)
    assert lookback is None
    assert warmup > 0
    assert trim == date(2026, 1, 1)


def test_window_plan_range_and_all():
    start, lookback, warmup, trim = routes._window_plan(None, None, "3y", "1d")
    assert start is None and warmup == 0
    assert lookback and lookback > 3 * 365
    assert trim == ("range", 3 * 365)

    start, lookback, _warmup, trim = routes._window_plan(None, None, "all", "1d")
    assert start is None and lookback == 0 and trim is None


def test_trim_payload_keeps_the_tail():
    payload = {
        "dates": ["d1", "d2", "d3", "d4"],
        "times": [1, 2, 3, 4],
        "bars": {"close": [1, 2, 3, 4]},
        "series": [{"id": "i1", "series": {"ma": [1, 2, 3, 4]}}],
    }
    trimmed = routes._trim_payload(payload, 2)
    assert trimmed["dates"] == ["d3", "d4"]
    assert trimmed["times"] == [3, 4]
    assert trimmed["bars"]["close"] == [3, 4]
    assert trimmed["series"][0]["series"]["ma"] == [3, 4]


def test_cross_conditions_are_accepted_and_threshold_ones_still_work():
    rule = alerts.normalize_rule(
        {
            "logic": "and",
            "conditions": [
                {"output": "rsi", "operator": "cross_above", "reference": "price"},
                {"output": "rsi", "operator": "above", "threshold": 30},
            ],
        },
        ["rsi"],
    )
    assert rule["conditions"][0] == {
        "output": "rsi",
        "operator": "cross_above",
        "reference": "price",
    }
    assert rule["conditions"][1]["threshold"] == 30.0


def test_cross_conditions_reject_a_self_reference():
    with pytest.raises(alerts.AlertError):
        alerts.normalize_rule(
            {"output": "rsi", "operator": "cross_above", "reference": "rsi"}, ["rsi"]
        )


def test_lookahead_outputs_cannot_drive_an_alert():
    with pytest.raises(alerts.AlertError):
        alerts.normalize_rule(
            {"output": "chikou", "operator": "above", "threshold": 1},
            ["tenkan", "kijun", "senkou_a", "senkou_b", "chikou"],
            ("chikou",),
        )


def test_cross_above_fires_on_the_transition():
    index = pd.date_range("2026-01-01", periods=3, freq="D")
    frame = pd.DataFrame({"close": [10.0, 10.0, 12.0]}, index=index)
    values = {"ma": pd.Series([9.0, 9.0, 13.0], index=index)}

    class FakeExecute:
        def __init__(self):
            self.calls = []

        def __call__(self, sql, params=None):
            self.calls.append((sql, params))

    calls = FakeExecute()
    inserted: list[str] = []

    def fake_execute_one(sql, params=None):
        inserted.append(str(params[3]))
        return {"id": len(inserted)}

    original_one = alerts.execute_one
    original_execute = alerts.execute
    alerts.execute_one = fake_execute_one  # type: ignore[assignment]
    alerts.execute = calls  # type: ignore[assignment]
    try:
        alert = {
            "alert_id": "a1",
            "indicator_key": "ma",
            "symbol": "X",
            "rule": {"output": "ma", "operator": "cross_above", "reference": "price"},
        }
        fired = alerts._apply(alert, frame, values)
        assert len(fired) == 1
        assert "cross_above price" in fired[0]["message"]
        assert inserted[0].startswith("X:")
        assert len(calls.calls) == 1
    finally:
        alerts.execute_one = original_one
        alerts.execute = original_execute


def test_universe_fingerprint_includes_the_symbol():
    index = pd.date_range("2026-01-01", periods=2, freq="D")
    frame = pd.DataFrame({"close": [1.0, 2.0]}, index=index)
    values = {"rsi": pd.Series([10.0, 90.0], index=index)}
    inserted: list[str] = []

    def fake_execute_one(sql, params=None):
        inserted.append(str(params[3]))
        return {"id": len(inserted)}

    original_one = alerts.execute_one
    original_execute = alerts.execute
    alerts.execute_one = fake_execute_one  # type: ignore[assignment]
    alerts.execute = lambda *a, **k: None  # type: ignore[assignment]
    try:
        rule = {"output": "rsi", "operator": "above", "threshold": 70}
        first = alerts._apply(
            {"alert_id": "a", "indicator_key": "rsi", "symbol": "AAA", "rule": rule},
            frame,
            values,
        )
        second = alerts._apply(
            {"alert_id": "a", "indicator_key": "rsi", "symbol": "BBB", "rule": rule},
            frame,
            values,
        )
        assert len(first) == 1 and len(second) == 1
        assert inserted[0] != inserted[1]
        assert inserted[0].startswith("AAA:") and inserted[1].startswith("BBB:")
    finally:
        alerts.execute_one = original_one
        alerts.execute = original_execute


def test_alert_interval_is_validated():
    with pytest.raises(alerts.AlertError):
        alerts.create("ma", "AAPL", market="us", interval="7m")
