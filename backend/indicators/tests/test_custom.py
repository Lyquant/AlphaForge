"""Custom indicators: the formula language, its guards and its storage."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.indicators import custom
from backend.indicators.compute import IndicatorError


@pytest.fixture
def bars() -> pd.DataFrame:
    index = pd.date_range("2026-01-01", periods=30, freq="B")
    close = pd.Series(np.linspace(10, 40, 30), index=index)
    return pd.DataFrame(
        {
            "open": close - 0.5,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": pd.Series(np.arange(30) + 100, index=index, dtype=float),
        },
        index=index,
    )


def test_arithmetic_over_fields(bars):
    out = custom.evaluate("(HIGH + LOW) / 2", bars)
    assert out.iloc[-1] == pytest.approx((bars["high"].iloc[-1] + bars["low"].iloc[-1]) / 2)


def test_moving_average_matches_the_builtin(bars):
    out = custom.evaluate("MA(CLOSE,5)", bars)
    assert out.iloc[-1] == pytest.approx(bars["close"].tail(5).mean())
    # min_periods=1, like every rolling operator in this module
    assert out.iloc[0] == pytest.approx(bars["close"].iloc[0])


def test_ema_difference_is_zero_at_the_start(bars):
    out = custom.evaluate("EMA(CLOSE,5)-EMA(CLOSE,10)", bars)
    assert out.iloc[0] == pytest.approx(0.0)
    assert out.iloc[-1] != pytest.approx(0.0)


def test_tdx_sma_uses_recursive_smoothing(bars):
    out = custom.evaluate("SMA(CLOSE,5,2)", bars)
    expected = bars["close"].ewm(alpha=2 / 5, adjust=False).mean()
    assert out.iloc[-1] == pytest.approx(expected.iloc[-1])


def test_ref_shifts_the_series(bars):
    out = custom.evaluate("CLOSE-REF(CLOSE,1)", bars)
    assert np.isnan(out.iloc[0])
    assert out.iloc[1] == pytest.approx((40 - 10) / 29)


@pytest.mark.parametrize(
    "formula",
    ["", "FOO(CLOSE)", "CLOSE+NOPE", "MA(CLOSE,0)", "MA(CLOSE,999)", "(CLOSE", "CLOSE +",
     "SMA(CLOSE,5)", "SUM(CLOSE,5,2)"],
)
def test_invalid_formulas_are_rejected(formula):
    with pytest.raises(IndicatorError):
        custom.parse(formula)


def test_sma_rejects_m_greater_than_n(bars):
    with pytest.raises(IndicatorError):
        custom.evaluate("SMA(CLOSE,5,9)", bars)


def test_division_by_zero_is_not_an_exception(bars):
    out = custom.evaluate("CLOSE / (HIGH - HIGH)", bars)
    assert out.isna().all()


def test_create_list_and_delete():
    row = custom.create_custom("Dual EMA spread", "EMA(CLOSE,12)-EMA(CLOSE,26)", panel="subpanel")
    try:
        assert row["indicator_key"].startswith("custom:")
        listed = [custom.as_definition(r) for r in custom.list_custom()]
        match = [item for item in listed if item["key"] == row["indicator_key"]]
        assert match and match[0]["label"] == "Dual EMA spread"
        assert match[0]["panel"] == "subpanel"
        assert match[0]["custom"] is True
    finally:
        assert custom.delete_custom(row["indicator_key"]) is True


def test_duplicate_names_get_distinct_keys():
    first = custom.create_custom("Same name", "MA(CLOSE,5)")
    second = custom.create_custom("Same name", "MA(CLOSE,10)")
    try:
        assert first["indicator_key"] != second["indicator_key"]
    finally:
        custom.delete_custom(first["indicator_key"])
        custom.delete_custom(second["indicator_key"])


def test_panel_must_be_known():
    with pytest.raises(IndicatorError):
        custom.create_custom("Bad panel", "MA(CLOSE,5)", panel="sideways")
