"""Cleaning before A-share adjusted bars are written."""

from __future__ import annotations

import pandas as pd
import pytest

from backend.datafeed.store import _clean_adjusted


def _frame(**overrides):
    row = {
        "ts_code": "600000.SH",
        "trade_date": "2026-01-05",
        "open": 10.0,
        "high": 11.0,
        "low": 9.0,
        "close": 10.5,
        "volume": 100.0,
        "amount": 1000.0,
    }
    row.update(overrides)
    return pd.DataFrame([row])


def test_empty_no_trade_rows_are_dropped():
    frame = _frame(open=None, high=None, low=None, close=None)
    assert _clean_adjusted(frame).empty


def test_bad_ohlc_is_rejected():
    with pytest.raises(ValueError, match="invalid OHLC"):
        _clean_adjusted(_frame(high=8.0))


def test_non_positive_close_is_rejected():
    with pytest.raises(ValueError, match="invalid close"):
        _clean_adjusted(_frame(close=0.0))


def test_duplicate_rows_keep_the_last():
    frame = pd.concat([_frame(close=10.5), _frame(close=10.6)], ignore_index=True)
    cleaned = _clean_adjusted(frame)
    assert len(cleaned) == 1
    assert cleaned.iloc[0]["close"] == pytest.approx(10.6)
