"""Backfill missing fill rows for legacy filled paper orders.

Older paper orders were marked filled without writing a ``trade_fills`` row.
The order row already carries shares, filled_price and cost, so the fill can be
reconstructed without inventing prices. Safe to re-run.

    PYTHONPATH=. .venv/bin/python scripts/backfill_trade_fills.py --apply
"""

from __future__ import annotations

import argparse

from backend.core.db import execute, query, transaction


def _missing() -> list[dict]:
    return query(
        "SELECT o.order_id, o.intent_id, o.shares, o.filled_price, o.cost, o.created_at "
        "FROM trade_orders o "
        "WHERE o.status='filled' AND COALESCE(o.filled_quantity, 0) = 0 "
        "  AND o.filled_price IS NOT NULL AND o.shares > 0 "
        "  AND NOT EXISTS (SELECT 1 FROM trade_fills f WHERE f.order_id=o.order_id) "
        "ORDER BY o.created_at"
    )


def _repair_aggregates() -> int:
    rows = query(
        "SELECT order_id, sum(quantity) AS qty, "
        "       sum(quantity * price) / NULLIF(sum(quantity), 0) AS avg_price, "
        "       sum(fee) AS fees "
        "FROM trade_fills GROUP BY order_id"
    )
    changed = 0
    for row in rows:
        changed += execute(
            "UPDATE trade_orders SET filled_quantity=%s, avg_fill_price=%s, cost=%s "
            "WHERE order_id=%s AND (COALESCE(filled_quantity,0)=0 OR avg_fill_price IS NULL)",
            (float(row["qty"] or 0), float(row["avg_price"] or 0), float(row["fees"] or 0), row["order_id"]),
        )
    return changed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="write the reconstructed fills")
    args = parser.parse_args()
    rows = _missing()
    print(f"legacy filled orders without fills: {len(rows)}")
    for row in rows[:10]:
        print(f"  {row['order_id']}  qty={row['shares']} price={row['filled_price']} fee={row['cost']}")
    if not args.apply:
        print("dry run; pass --apply to write")
        return 0
    with transaction():
        for row in rows:
            execute(
                "INSERT INTO trade_fills (order_id, intent_id, quantity, price, fee, filled_at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    row["order_id"],
                    row.get("intent_id") or "",
                    float(row["shares"]),
                    float(row["filled_price"]),
                    float(row.get("cost") or 0.0),
                    row["created_at"],
                ),
            )
            execute(
                "UPDATE trade_orders SET filled_quantity=%s, avg_fill_price=%s "
                "WHERE order_id=%s",
                (float(row["shares"]), float(row["filled_price"]), row["order_id"]),
            )
    repaired = _repair_aggregates()
    print(f"inserted {len(rows)} fills; repaired aggregates on {repaired} orders")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
