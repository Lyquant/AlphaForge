"""Live trading repository layer — SQL operations only."""
import json

from backend.core.db import execute, query


def upsert_position(pos: dict) -> None:
    execute(
        """INSERT INTO live_positions (symbol, account_type, account_id, data, updated_at)
           VALUES (%s,%s,%s,%s,NOW())
           ON CONFLICT (symbol, account_type, account_id) DO UPDATE SET data=EXCLUDED.data, updated_at=NOW()""",
        (pos.get("symbol", ""), pos.get("account_type", "live"), pos.get("account_id", ""), json.dumps(pos)),
    )


def insert_order(order: dict) -> None:
    """Upsert order by (order_id, account_type, account_id) to avoid duplicates
    from repeated fetcher polling."""
    execute(
        """INSERT INTO live_orders (order_id, symbol, account_type, account_id, data, created_at)
           VALUES (%s,%s,%s,%s,%s,NOW())
           ON CONFLICT (order_id, account_type, account_id)
           DO UPDATE SET data=EXCLUDED.data, updated_at=NOW()""",
        (order.get("order_id", ""), order.get("symbol", ""), order.get("account_type", "live"), order.get("account_id", ""), json.dumps(order)),
    )
    execute("DELETE FROM live_orders WHERE id NOT IN (SELECT id FROM live_orders ORDER BY id DESC LIMIT 5000)")


def insert_pnl(data: dict) -> None:
    execute(
        """INSERT INTO live_pnl (account_type, account_id, data, created_at)
           VALUES (%s,%s,%s,NOW())""",
        (data.get("account_type", "live"), data.get("account_id", ""), json.dumps(data)),
    )
    execute("DELETE FROM live_pnl WHERE id NOT IN (SELECT id FROM live_pnl ORDER BY id DESC LIMIT 10000)")


def insert_account(data: dict) -> None:
    execute(
        """INSERT INTO live_accounts (account_type, account_id, data, created_at)
           VALUES (%s,%s,%s,NOW())""",
        (data.get("account_type", "live"), data.get("account_id", ""), json.dumps(data)),
    )
    execute("DELETE FROM live_accounts WHERE id NOT IN (SELECT id FROM live_accounts ORDER BY id DESC LIMIT 1000)")


def _build_where(account_type: str | None, account_id: str | None) -> tuple:
    conds = []
    params = []
    if account_type:
        conds.append("account_type = %s")
        params.append(account_type)
    if account_id:
        conds.append("account_id = %s")
        params.append(account_id)
    where = "WHERE " + " AND ".join(conds) if conds else ""
    return where, tuple(params)


def get_positions(account_type: str | None = None, account_id: str | None = None) -> list:
    where, params = _build_where(account_type, account_id)
    rows = query(f"SELECT data FROM live_positions {where}", params)
    return [json.loads(r["data"]) for r in rows]


def get_orders(limit: int = 100, account_type: str | None = None, account_id: str | None = None) -> list:
    where, params = _build_where(account_type, account_id)
    rows = query(f"SELECT data FROM live_orders {where} ORDER BY id DESC LIMIT %s", params + (limit,))
    return [json.loads(r["data"]) for r in reversed(rows)]


def get_pnl(limit: int = 500, account_type: str | None = None, account_id: str | None = None) -> list:
    where, params = _build_where(account_type, account_id)
    rows = query(f"SELECT data FROM live_pnl {where} ORDER BY id DESC LIMIT %s", params + (limit,))
    return [json.loads(r["data"]) for r in reversed(rows)]


def get_account(account_type: str | None = None, account_id: str | None = None) -> tuple:
    where, params = _build_where(account_type, account_id)
    rows = query(f"SELECT data FROM live_accounts {where} ORDER BY id DESC LIMIT 1", params)
    history_rows = query(f"SELECT COUNT(*) as c FROM live_accounts {where}", params)
    history_count = history_rows[0]["c"] if history_rows else 0
    if not rows or not rows[0]:
        return None, history_count
    return json.loads(rows[0]["data"]), history_count
