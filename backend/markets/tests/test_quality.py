"""Shared bar validation used by every market writer."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from backend.markets import quality


def _row(**overrides):
    row = {
        "instrument_id": "crypto:BTC/USDT",
        "symbol": "BTC/USDT",
        "interval": "1d",
        "ts": datetime(2026, 1, 2, 13, 45, tzinfo=UTC),
        "open": 100.0,
        "high": 110.0,
        "low": 90.0,
        "close": 105.0,
        "volume": 10.0,
        "amount": 1000.0,
        "factor": 1.0,
        "pre_close": 100.0,
    }
    row.update(overrides)
    return row


def test_daily_timestamp_is_normalized_to_utc_midnight():
    rows, skipped = quality.prepare_rows([_row()])
    assert skipped == 0
    assert rows[0]["ts"] == datetime(2026, 1, 2, tzinfo=UTC)


def test_empty_suspended_row_is_skipped():
    rows, skipped = quality.prepare_rows(
        [_row(open=None, high=None, low=None, close=None)]
    )
    assert rows == []
    assert skipped == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"high": 80.0},
        {"high": 106.0, "open": 107.0},
        {"low": 108.0},
        {"close": 0.0},
        {"volume": -1.0},
        {"amount": -1.0},
        {"factor": 0.0},
        {"pre_close": 0.0},
    ],
)
def test_invalid_bars_are_rejected(overrides):
    with pytest.raises(quality.BarValidationError):
        quality.prepare_rows([_row(**overrides)])


def test_duplicate_key_keeps_the_last_row():
    rows, _ = quality.prepare_rows([_row(close=105.0), _row(close=106.0, high=110.0)])
    assert len(rows) == 1
    assert rows[0]["close"] == pytest.approx(106.0)


def test_non_strict_drops_the_bad_row_and_keeps_the_series():
    rows, skipped = quality.prepare_rows(
        [
            _row(),
            _row(ts=datetime(2026, 1, 3, tzinfo=UTC), close=105.0, high=99.0),
            _row(ts=datetime(2026, 1, 5, tzinfo=UTC)),
        ],
        strict=False,
    )
    assert skipped == 0
    assert [row["ts"].day for row in rows] == [2, 5]
