"""Tests for the membership seeder."""

from __future__ import annotations

from datetime import date

from backend.core.db import query
from scripts.seed_market_membership import parse_line, seed_rows


def test_parse_line_accepts_open_and_closed_intervals():
    assert parse_line("600000.SH\t2020-01-01") == ("600000.SH", date(2020, 1, 1), None)
    assert parse_line("600000.SH\t2020-01-01\t2024-01-01") == (
        "600000.SH",
        date(2020, 1, 1),
        date(2024, 1, 1),
    )
    assert parse_line("") is None


def test_seed_rows_writes_universe_membership():
    count = seed_rows(
        [("600000.SH", date(2020, 1, 1), None), ("000001.SZ", date(2020, 1, 1), None)],
        "csi300",
        "test",
    )
    assert count == 2
    rows = query(
        "SELECT symbol, market, universe, in_date FROM universe_membership "
        "WHERE universe='csi300' ORDER BY symbol"
    )
    assert [row["symbol"] for row in rows] == ["000001.SZ", "600000.SH"]
    assert all(row["market"] == "cn_a" for row in rows)
