"""HistData tick archives and the tick table helpers."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime

from backend.markets import ticks
from backend.markets.providers import histdata


def _archive(rows: list[str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("DAT_ASCII_XAUUSD_T_202610.csv", "\n".join(rows) + "\n")
    return buffer.getvalue()


def test_parse_ticks_shifts_est_to_utc():
    payload = _archive(["20261001 000000000,4175.025,4175.815,0,1"])
    parsed = list(histdata.parse_ticks(payload))
    assert len(parsed) == 1
    ts, bid, ask, bid_volume, ask_volume = parsed[0]
    assert ts == datetime(2026, 10, 1, 5, 0, tzinfo=UTC)
    assert (bid, ask, bid_volume, ask_volume) == (4175.025, 4175.815, 0.0, 1.0)


def test_parse_ticks_keeps_milliseconds_and_drops_bad_rows():
    payload = _archive(
        [
            "20261001 000000123,4175.0,4175.8,0,0",
            "20261001 000000456,0,4175.8,0,0",
            "not-a-tick",
            "20261001 000000789,4176.0,4176.8,0,0",
        ]
    )
    stamps = [row[0] for row in histdata.parse_ticks(payload)]
    assert [stamp.microsecond for stamp in stamps] == [123000, 789000]


def test_month_bounds_follow_the_est_month():
    start, end = ticks.month_bounds(2026, 10)
    assert start == datetime(2026, 10, 1, 5, tzinfo=UTC)
    assert end == datetime(2026, 11, 1, 5, tzinfo=UTC)
    december_start, january_end = ticks.month_bounds(2026, 12)
    assert december_start == datetime(2026, 12, 1, 5, tzinfo=UTC)
    assert january_end == datetime(2027, 1, 1, 5, tzinfo=UTC)
