"""Copy mapped backtest runs into the experiment ledger.

The ``backtest_runs`` → ledger mapping lives in the
``experiment_ledger_source`` view (``backend/core/schema.sql``), so this module
is only an idempotent upsert keyed on ``run_id``. New runs enter the ledger the
next time collection runs; the summary command collects first by default.

Human fields (``verdict``, ``notes``) and an out-of-sample flag that a person
set are preserved on re-collection — the source only wins when it actually says
something.
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import date, datetime

from backend.core.db import query

logger = logging.getLogger(__name__)

_COLUMNS = (
    "run_id",
    "source",
    "workspace",
    "agent_session",
    "strategy",
    "strategy_commit",
    "symbol",
    "timeframe",
    "params",
    "start_date",
    "end_date",
    "bars_count",
    "tick_model",
    "costs",
    "net_profit",
    "profit_factor",
    "max_dd_pct",
    "sharpe",
    "trades_count",
    "win_rate",
    "is_out_of_sample",
    "oos_window",
    "segments_tested",
    "batch_id",
    "stage",
    "status",
    "duration_sec",
    "run_at",
)

# `run_id` is the key; oos fields get special handling; verdict/notes are human.
_UPDATE_COLUMNS = tuple(
    name for name in _COLUMNS if name not in {"run_id", "is_out_of_sample", "oos_window"}
)


def _column_list() -> str:
    return ", ".join(_COLUMNS)


def _update_clause() -> str:
    assignments = [f"{name} = EXCLUDED.{name}" for name in _UPDATE_COLUMNS]
    assignments.extend(
        [
            # A person may have marked a run OOS even when the spec is silent.
            "is_out_of_sample = COALESCE(EXCLUDED.is_out_of_sample, "
            "experiment_ledger.is_out_of_sample)",
            "oos_window = CASE WHEN EXCLUDED.oos_window <> '' "
            "THEN EXCLUDED.oos_window ELSE experiment_ledger.oos_window END",
            "updated_at = NOW()",
        ]
    )
    return ", ".join(assignments)


def collect(
    *,
    run_id: str | None = None,
    since: date | datetime | None = None,
    limit: int | None = None,
) -> dict:
    """Upsert mapped runs into ``experiment_ledger``.

    Returns ``{"inserted", "updated", "total"}``. Re-running is a no-op apart
    from refreshing machine-owned columns.
    """
    clauses: list[str] = []
    params: list = []
    if run_id:
        clauses.append("run_id = %s")
        params.append(str(run_id))
    if since is not None:
        clauses.append("run_at >= %s")
        params.append(since)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit_sql = ""
    if limit is not None:
        limit_sql = " LIMIT %s"
        params.append(int(limit))

    sql = (
        f"INSERT INTO experiment_ledger ({_column_list()}) "
        f"SELECT {_column_list()} FROM experiment_ledger_source {where} "
        f"ORDER BY run_at{limit_sql} "
        "ON CONFLICT (run_id) DO UPDATE SET "
        f"{_update_clause()} "
        "RETURNING (xmax = 0) AS inserted"
    )
    rows = query(sql, tuple(params))
    inserted = sum(1 for row in rows if row.get("inserted"))
    return {"inserted": inserted, "updated": len(rows) - inserted, "total": len(rows)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.ledger.collector",
        description="Map AlphaForge backtest runs into the experiment ledger.",
    )
    parser.add_argument("--run-id", default="", help="collect a single run")
    parser.add_argument("--since", default="", help="only runs created on/after YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=None, help="collect at most N runs")
    args = parser.parse_args(argv)

    since = date.fromisoformat(args.since) if args.since else None
    result = collect(run_id=args.run_id or None, since=since, limit=args.limit)
    logger.info("ledger collect: %s", result)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())


__all__ = ["collect", "main"]
