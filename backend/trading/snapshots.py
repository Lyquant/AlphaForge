"""Equity snapshots for paper accounts."""

from __future__ import annotations

from datetime import date

from backend.core.db import execute, query


def record(
    account_id: str,
    trade_date: date,
    *,
    equity: float,
    cash: float,
    market_value: float,
    margin_used: float = 0.0,
    instance_id: str = "",
) -> None:
    execute(
        "INSERT INTO strategy_equity_snapshots "
        "(account_id, trade_date, equity, cash, market_value, margin_used, instance_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (account_id, trade_date) DO UPDATE SET "
        "equity=EXCLUDED.equity, cash=EXCLUDED.cash, "
        "market_value=EXCLUDED.market_value, margin_used=EXCLUDED.margin_used, "
        "instance_id=EXCLUDED.instance_id",
        (
            account_id,
            trade_date,
            float(equity),
            float(cash),
            float(market_value),
            float(margin_used),
            instance_id,
        ),
    )


def series(account_id: str, limit: int = 500, offset: int = 0) -> list[dict]:
    return query(
        "SELECT account_id, instance_id, trade_date, equity, cash, market_value, margin_used "
        "FROM strategy_equity_snapshots WHERE account_id=%s "
        "ORDER BY trade_date DESC LIMIT %s OFFSET %s",
        (account_id, int(limit), int(offset)),
    )[::-1]


def count(account_id: str) -> int:
    rows = query(
        "SELECT count(*) AS n FROM strategy_equity_snapshots WHERE account_id=%s",
        (account_id,),
    )
    return int(rows[0]["n"]) if rows else 0


__all__ = ["count", "record", "series"]
