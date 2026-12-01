"""Tests for the PostgreSQL access layer — pooling, transactions, JSONB, bulk writes."""

from __future__ import annotations

from datetime import date

import pytest


def test_query_returns_dict_rows():
    from backend.core.db import query

    rows = query("SELECT 1 AS answer, 'ok' AS status")
    assert rows == [{"answer": 1, "status": "ok"}]


def test_jsonb_round_trip():
    from backend.core.db import execute, execute_one

    execute(
        "INSERT INTO factor_filter_presets (id, name, filters) VALUES (%s, %s, %s)",
        ("preset-1", "trend", {"category": ["mom", "rev"], "min_ic": 0.02}),
    )
    row = execute_one("SELECT filters FROM factor_filter_presets WHERE id = %s", ("preset-1",))
    assert row is not None
    assert row["filters"]["category"] == ["mom", "rev"]
    assert row["filters"]["min_ic"] == 0.02


def test_transaction_rolls_back_on_exception():
    from backend.core.db import execute_one, transaction

    with pytest.raises(RuntimeError), transaction():
        from backend.core.db import execute

        execute(
            "INSERT INTO factor_filter_presets (id, name, filters) VALUES (%s, %s, %s)",
            ("preset-rollback", "x", {}),
        )
        raise RuntimeError("boom")

    assert execute_one("SELECT id FROM factor_filter_presets WHERE id = %s", ("preset-rollback",)) is None


def test_nested_execute_joins_transaction_and_does_not_commit_early():
    from backend.core.db import execute, execute_one, transaction

    with transaction():
        execute(
            "INSERT INTO factor_filter_presets (id, name, filters) VALUES (%s, %s, %s)",
            ("preset-atomic", "x", {}),
        )
        # A separate connection would not see this row; the ContextVar reuses
        # the transaction's connection.
        assert execute_one("SELECT id FROM factor_filter_presets WHERE id = %s", ("preset-atomic",))

    assert execute_one("SELECT id FROM factor_filter_presets WHERE id = %s", ("preset-atomic",))


def test_execute_values_upsert():
    from backend.core.db import execute_values, query, transaction

    rows = [
        ("f1", "cn_a", "all", "1d", date(2026, 1, 2), 0.01),
        ("f1", "cn_a", "all", "1d", date(2026, 1, 3), 0.02),
    ]
    with transaction() as conn:
        execute_values(
            conn.cursor(),
            "INSERT INTO factor_ic_timeseries "
            "(factor_name, market, universe, interval, date, ic_value) "
            "VALUES %s ON CONFLICT (factor_name, market, universe, interval, date) "
            "DO UPDATE SET ic_value=EXCLUDED.ic_value",
            rows,
        )

    rows2 = [("f1", "cn_a", "all", "1d", date(2026, 1, 2), 0.05)]
    with transaction() as conn:
        execute_values(
            conn.cursor(),
            "INSERT INTO factor_ic_timeseries "
            "(factor_name, market, universe, interval, date, ic_value) "
            "VALUES %s ON CONFLICT (factor_name, market, universe, interval, date) "
            "DO UPDATE SET ic_value=EXCLUDED.ic_value",
            rows2,
        )

    result = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s ORDER BY date",
        ("f1",),
    )
    assert [r["ic_value"] for r in result] == [0.05, 0.02]


def test_init_schema_is_idempotent():
    from backend.core.db import init_schema

    assert init_schema()
    assert init_schema()


def test_is_available():
    from backend.core.db import is_available

    assert is_available()
