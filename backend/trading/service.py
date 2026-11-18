"""Trading module: accounts, positions, orders and the audit trail."""

from __future__ import annotations

import logging
import uuid
from datetime import date

from psycopg.types.json import Jsonb

from backend.core.db import execute, execute_one, query

logger = logging.getLogger(__name__)

ACCOUNT_STATUSES = ("active", "paused", "closed")
MODES = ("paper",)


class TradingError(ValueError):
    """Raised when an account or position request is invalid."""


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


# ── accounts ───────────────────────────────────────────────────────────


def list_accounts() -> list[dict]:
    return query("SELECT * FROM trade_accounts ORDER BY created_at DESC")


def get_account(account_id: str) -> dict | None:
    return execute_one("SELECT * FROM trade_accounts WHERE account_id=%s", (account_id,))


def create_account(
    name: str,
    *,
    initial_cash: float = 1_000_000.0,
    strategy_id: str = "",
    mode: str = "paper",
    market: str = "cn_a",
    max_order_value: float = 100_000.0,
    max_positions: int = 20,
    broker_id: str = "",
) -> dict:
    if get_account_by_name(name):
        raise TradingError(f"an account named '{name}' already exists")
    account_id = new_id("acc")
    execute(
        "INSERT INTO trade_accounts (account_id, name, mode, broker, market, initial_cash, cash, "
        "status, strategy_id, max_order_value, max_positions, broker_id) "
        "VALUES (%s, %s, %s, 'paper', %s, %s, %s, 'active', %s, %s, %s, %s)",
        (
            account_id,
            name,
            mode,
            market,
            float(initial_cash),
            float(initial_cash),
            strategy_id,
            float(max_order_value),
            int(max_positions),
            broker_id,
        ),
    )
    return get_account(account_id) or {}


def get_account_by_name(name: str) -> dict | None:
    return execute_one("SELECT * FROM trade_accounts WHERE name=%s", (name,))


def update_account(account_id: str, **fields) -> dict | None:
    allowed = {
        "name",
        "status",
        "cash",
        "strategy_id",
        "max_order_value",
        "max_positions",
        "broker_id",
        "market",
    }
    sets = []
    params: list = []
    for key, value in fields.items():
        if key not in allowed or value is None:
            continue
        sets.append(f"{key}=%s")
        params.append(value)
    if not sets:
        return get_account(account_id)
    params.append(account_id)
    execute(
        f"UPDATE trade_accounts SET {', '.join(sets)}, updated_at=NOW() WHERE account_id=%s",
        tuple(params),
    )
    return get_account(account_id)


def delete_account(account_id: str) -> bool:
    return execute("DELETE FROM trade_accounts WHERE account_id=%s", (account_id,)) > 0


# ── positions ──────────────────────────────────────────────────────────


def list_positions(account_id: str) -> list[dict]:
    rows = query(
        "SELECT * FROM trade_positions WHERE account_id=%s ORDER BY shares DESC, symbol",
        (account_id,),
    )
    # NUMERIC comes back as Decimal; every caller does float arithmetic.
    for row in rows:
        row["shares"] = float(row["shares"] or 0)
        row["avg_cost"] = float(row["avg_cost"] or 0)
        if row.get("last_price") is not None:
            row["last_price"] = float(row["last_price"])
    return rows


def set_position(
    account_id: str,
    market: str,
    symbol: str,
    shares: float,
    avg_cost: float,
    last_price,
) -> None:
    execute(
        "INSERT INTO trade_positions (account_id, market, symbol, shares, avg_cost, last_price, "
        "updated_at) VALUES (%s, %s, %s, %s, %s, %s, NOW()) "
        "ON CONFLICT (account_id, market, symbol) DO UPDATE SET shares=EXCLUDED.shares, "
        "avg_cost=EXCLUDED.avg_cost, last_price=EXCLUDED.last_price, updated_at=NOW()",
        (account_id, market, symbol, float(shares), float(avg_cost), last_price),
    )


def remove_position(account_id: str, market: str, symbol: str) -> None:
    execute(
        "DELETE FROM trade_positions WHERE account_id=%s AND market=%s AND symbol=%s",
        (account_id, market, symbol),
    )


# ── orders ─────────────────────────────────────────────────────────────


def create_order(
    account_id: str,
    *,
    strategy_id: str,
    market: str,
    trade_date: date,
    symbol: str,
    side: str,
    shares: float,
    price: float,
    cost: float,
    status: str = "filled",
    reason: str = "",
    order_type: str = "market",
) -> str:
    order_id = new_id("ord")
    execute(
        "INSERT INTO trade_orders (order_id, account_id, strategy_id, market, trade_date, symbol, "
        "side, order_type, shares, price, filled_price, status, cost, reason) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            order_id,
            account_id,
            strategy_id,
            market,
            trade_date,
            symbol,
            side,
            order_type,
            float(shares),
            float(price),
            float(price),
            status,
            float(cost),
            reason,
        ),
    )
    return order_id


def list_orders(account_id: str = "", limit: int = 200) -> list[dict]:
    if account_id:
        return query(
            "SELECT * FROM trade_orders WHERE account_id=%s ORDER BY created_at DESC LIMIT %s",
            (account_id, int(limit)),
        )
    return query("SELECT * FROM trade_orders ORDER BY created_at DESC LIMIT %s", (int(limit),))


# ── audit ──────────────────────────────────────────────────────────────


def audit(
    account_id: str,
    action: str,
    detail: dict | None = None,
    symbol: str = "",
    market: str = "cn_a",
) -> None:
    execute(
        "INSERT INTO trade_audit (account_id, market, symbol, action, detail) "
        "VALUES (%s, %s, %s, %s, %s)",
        (account_id, market, symbol, action, Jsonb(detail or {})),
    )


def list_audit(account_id: str = "", limit: int = 100) -> list[dict]:
    if account_id:
        return query(
            "SELECT * FROM trade_audit WHERE account_id=%s ORDER BY id DESC LIMIT %s",
            (account_id, int(limit)),
        )
    return query("SELECT * FROM trade_audit ORDER BY id DESC LIMIT %s", (int(limit),))


__all__ = [
    "ACCOUNT_STATUSES",
    "MODES",
    "TradingError",
    "audit",
    "create_account",
    "create_order",
    "delete_account",
    "get_account",
    "get_account_by_name",
    "list_accounts",
    "list_audit",
    "list_orders",
    "list_positions",
    "new_id",
    "remove_position",
    "set_position",
    "update_account",
]
