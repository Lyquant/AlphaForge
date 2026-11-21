"""Tests for the experiment ledger — mapping, idempotency, summary maths."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from backend.core.db import execute, query
from backend.ledger.collector import collect
from backend.ledger.summary import render, summarize

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
DAY = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _clean_ledger():
    execute("DELETE FROM experiment_ledger")
    yield
    execute("DELETE FROM experiment_ledger")


def add_strategy(strategy_id: str, name: str) -> None:
    execute(
        "INSERT INTO strategies (strategy_id, strategy_name) VALUES (%s, %s)",
        (strategy_id, name),
    )


def add_run(
    run_id: str,
    *,
    status: str = "completed",
    metrics: dict | None = None,
    spec: dict | None = None,
    strategy_id: str = "",
    created_at: datetime = DAY,
    finished_at: datetime | None = None,
    equity_days: int = 3,
) -> None:
    execute(
        "INSERT INTO backtest_runs (run_id, strategy_id, name, market, universe, interval, "
        "start_date, end_date, status, metrics, spec, created_at, finished_at) "
        "VALUES (%s, %s, %s, 'cn_a', 'stocks', '1d', '2025-01-01', '2026-06-30', "
        "%s, %s, %s, %s, %s)",
        (
            run_id,
            strategy_id,
            f"run {run_id}",
            status,
            metrics or {},
            spec or {},
            created_at,
            finished_at,
        ),
    )
    for offset in range(equity_days):
        execute(
            "INSERT INTO backtest_equity (run_id, trade_date, equity) VALUES (%s, %s, %s)",
            (run_id, f"2026-06-{offset + 1:02d}", 1_000_000.0 + offset),
        )


def ledger_row(run_id: str) -> dict:
    rows = query("SELECT * FROM experiment_ledger WHERE run_id=%s", (run_id,))
    assert rows, f"no ledger row for {run_id}"
    return rows[0]


# ── mapping ───────────────────────────────────────────────────────────────


def test_collect_maps_backtest_run_into_ledger():
    add_strategy("s1", "joined-name")
    add_run(
        "bt-1",
        strategy_id="s1",
        metrics={
            "total_return": 0.12,
            "start_value": 1_000_000.0,
            "end_value": 1_120_000.0,
            "max_drawdown": -0.082,
            "sharpe": 1.4,
            "win_rate": 0.55,
            "trade_count": 42,
        },
        spec={
            "name": "spec-name",
            "batch_id": "batch-a",
            "stage": "combo",
            "is_out_of_sample": True,
            "oos_window": "2026-01..2026-06",
            "segments_tested": 4,
            "tick_model": "ohlc",
            "cost_model": {"commission_bps": 5, "slippage_bps": 2},
        },
        created_at=datetime(2026, 11, 20, 9, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 20, 9, 30, tzinfo=UTC),
    )

    result = collect()
    assert result == {"inserted": 1, "updated": 0, "total": 1}

    row = ledger_row("bt-1")
    assert row["source"] == "alphaforge"
    assert row["workspace"] == "alphaforge"
    assert row["strategy"] == "joined-name"
    assert row["timeframe"] == "1d"
    assert row["symbol"] == ""
    assert float(row["net_profit"]) == 120_000.0
    assert float(row["max_dd_pct"]) == pytest.approx(8.2)
    assert float(row["sharpe"]) == pytest.approx(1.4)
    assert float(row["win_rate"]) == pytest.approx(0.55)
    assert row["trades_count"] == 42
    assert row["status"] == "done"
    assert row["bars_count"] == 3
    assert row["is_out_of_sample"] is True
    assert row["oos_window"] == "2026-01..2026-06"
    assert row["segments_tested"] == 4
    assert row["batch_id"] == "batch-a"
    assert row["stage"] == "combo"
    assert row["duration_sec"] == 1800
    assert row["params"]["batch_id"] == "batch-a"
    assert row["costs"]["commission_bps"] == 5


def test_strategy_falls_back_to_spec_name_without_a_strategy_row():
    add_run("bt-2", spec={"name": "mined-strategy"})
    collect(run_id="bt-2")
    assert ledger_row("bt-2")["strategy"] == "mined-strategy"


def test_status_mapping_and_empty_batch():
    add_run("bt-done", status="completed")
    add_run("bt-failed", status="failed")
    add_run("bt-cancelled", status="cancelled")
    add_run("bt-queued", status="queued")
    add_run("bt-running", status="running")

    collect()

    assert ledger_row("bt-done")["status"] == "done"
    assert ledger_row("bt-failed")["status"] == "failed"
    assert ledger_row("bt-cancelled")["status"] == "aborted"
    assert ledger_row("bt-queued")["status"] == "running"
    assert ledger_row("bt-running")["status"] == "running"
    assert ledger_row("bt-done")["batch_id"] == ""


# ── idempotency ───────────────────────────────────────────────────────────


def test_collect_is_idempotent_and_refreshes_metrics():
    add_run(
        "bt-3",
        metrics={"start_value": 1_000_000.0, "end_value": 1_100_000.0, "max_drawdown": -0.05},
    )

    assert collect()["inserted"] == 1
    assert collect() == {"inserted": 0, "updated": 1, "total": 1}
    assert query("SELECT count(*) AS n FROM experiment_ledger")[0]["n"] == 1

    execute(
        "UPDATE backtest_runs SET metrics=%s WHERE run_id='bt-3'",
        ({"start_value": 1_000_000.0, "end_value": 1_200_000.0, "max_drawdown": -0.03},),
    )
    collect()
    row = ledger_row("bt-3")
    assert float(row["net_profit"]) == 200_000.0
    assert float(row["max_dd_pct"]) == pytest.approx(3.0)


def test_collect_preserves_human_fields_and_manual_oos_flag():
    add_run("bt-4", metrics={"start_value": 100.0, "end_value": 120.0, "max_drawdown": -0.01})
    collect()
    execute(
        "UPDATE experiment_ledger SET verdict='keep', notes='looks stable', "
        "is_out_of_sample=TRUE, oos_window='manual' WHERE run_id='bt-4'"
    )

    collect()

    row = ledger_row("bt-4")
    assert row["verdict"] == "keep"
    assert row["notes"] == "looks stable"
    assert row["is_out_of_sample"] is True
    assert row["oos_window"] == "manual"


def test_collect_filters_by_run_id_and_since():
    add_run("bt-old", created_at=datetime(2026, 11, 1, 8, 0, tzinfo=UTC))
    add_run("bt-new", created_at=datetime(2026, 11, 20, 8, 0, tzinfo=UTC))

    assert collect(since=datetime(2026, 11, 10, tzinfo=UTC)) == {
        "inserted": 1,
        "updated": 0,
        "total": 1,
    }
    assert collect(run_id="bt-old")["inserted"] == 1
    assert query("SELECT count(*) AS n FROM experiment_ledger")[0]["n"] == 2


# ── summary ───────────────────────────────────────────────────────────────


def row(**overrides) -> dict:
    payload = {
        "run_id": "r",
        "source": "alphaforge",
        "workspace": "alphaforge",
        "strategy": "trend",
        "symbol": "",
        "timeframe": "1d",
        "batch_id": "",
        "stage": "",
        "status": "done",
        "net_profit": 1000.0,
        "max_dd_pct": 10.0,
        "sharpe": 1.0,
        "is_out_of_sample": True,
        "oos_window": "",
        "verdict": "pending",
        "notes": "",
        "run_at": DAY,
    }
    payload.update(overrides)
    return payload


def test_summary_counts_yesterday_and_completed_batches():
    rows = [
        row(run_id="r1", batch_id="batch-a"),
        row(run_id="r2", batch_id="batch-a"),
        row(run_id="r3", batch_id="batch-b", run_at=datetime(2026, 11, 19, 10, tzinfo=UTC)),
        row(run_id="r4", status="failed", batch_id="batch-c"),
    ]

    report = summarize(rows, now=NOW)

    assert report["day"] == "2026-11-20"
    assert report["new_runs"] == 3
    assert report["new_batches"] == ["batch-a", "batch-c"]
    assert report["completed_batches"] == [{"batch_id": "batch-a", "runs": 2}]


def test_summary_picks_best_per_strategy_under_both_gates():
    rows = [
        row(run_id="r1", net_profit=1000.0, max_dd_pct=10.0, sharpe=1.0),
        row(run_id="r2", net_profit=5000.0, max_dd_pct=45.0, sharpe=2.0),  # too deep
        row(run_id="r3", net_profit=1500.0, max_dd_pct=20.0, sharpe=1.2),
        row(run_id="r4", strategy="flat", net_profit=500.0, max_dd_pct=60.0),
        row(run_id="r5", status="failed", net_profit=9000.0, max_dd_pct=1.0),
    ]

    report = summarize(rows, now=NOW, min_net_profit=0.0, max_dd_pct=30.0)

    assert [entry["run_id"] for entry in report["best"]] == ["r3"]

    stricter = summarize(rows, now=NOW, min_net_profit=1600.0, max_dd_pct=30.0)
    assert stricter["best"] == []

    deep = summarize(rows, now=NOW, min_net_profit=0.0, max_dd_pct=50.0)
    assert [entry["run_id"] for entry in deep["best"]] == ["r2"]


def test_summary_flags_conclusions_without_out_of_sample_evidence():
    rows = [
        row(run_id="keep-no-oos", verdict="keep", is_out_of_sample=False),
        row(run_id="noted-no-oos", notes="stable across months", is_out_of_sample=False),
        row(run_id="keep-with-oos", verdict="keep", is_out_of_sample=True),
        row(run_id="pending-no-oos", verdict="pending", is_out_of_sample=False),
    ]

    report = summarize(rows, now=NOW)

    assert {entry["run_id"] for entry in report["unsupported"]} == {
        "keep-no-oos",
        "noted-no-oos",
    }


def test_summary_reports_stalled_and_recent_failures():
    rows = [
        row(run_id="stalled", status="running", run_at=NOW - timedelta(hours=3)),
        row(run_id="fresh", status="running", run_at=NOW - timedelta(minutes=30)),
        row(run_id="failed-recent", status="failed", run_at=NOW - timedelta(days=2)),
        row(
            run_id="failed-old",
            status="failed",
            run_at=NOW - timedelta(days=10),
        ),
        row(run_id="failed-batch", status="failed", run_at=NOW, batch_id="batch-x"),
    ]

    report = summarize(rows, now=NOW, stagnant_hours=2.0, failed_lookback_days=7)

    assert [entry["run_id"] for entry in report["stalled"]] == ["stalled"]
    assert {entry["run_id"] for entry in report["failed"]} == {
        "failed-recent",
        "failed-batch",
    }
    assert report["failed_batches"] == ["batch-x"]


def test_render_marks_missing_oos_and_shows_totals():
    rows = [
        row(run_id="r1", net_profit=2000.0, max_dd_pct=8.0, is_out_of_sample=False),
        row(run_id="r2", verdict="keep", is_out_of_sample=False),
    ]

    text = render(summarize(rows, now=NOW), color=False)

    assert "实验台账 2026-11-20" in text
    assert "昨日新增: 2 组" in text
    assert "无样本外" in text
    assert "未做样本外验证即下结论" in text
    assert "!!" in text
