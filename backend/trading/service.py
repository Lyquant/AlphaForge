"""Trading module: accounts, positions, orders and the audit trail."""

from __future__ import annotations

import logging
import time
import uuid
from datetime import date, datetime

import psycopg
from psycopg.types.json import Jsonb

from backend.core.db import execute, execute_one, query, transaction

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
    instance_id: str = "",
    mode: str = "paper",
    market: str = "cn_a",
    max_order_value: float = 100_000.0,
    max_positions: int = 20,
    broker_id: str = "",
    quote_feed_id: str = "",
) -> dict:
    if get_account_by_name(name):
        raise TradingError(f"an account named '{name}' already exists")
    if mode not in ("paper", "live"):
        raise TradingError("mode must be 'paper' or 'live'")
    if mode == "live":
        raise TradingError("no live broker adapter is installed; create a paper account")
    quote_feed_id = _validate_quote_feed(market, quote_feed_id)
    if instance_id:
        instance = execute_one(
            "SELECT account_id FROM strategy_instances WHERE instance_id=%s",
            (instance_id,),
        )
        if not instance:
            raise TradingError(f"unknown instance '{instance_id}'")
        owner = str(instance.get("account_id") or "")
        if owner:
            raise TradingError(
                f"instance '{instance_id}' is already attached to account '{owner}'; "
                "detach or reassign it before creating another account"
            )
    account_id = new_id("acc")
    execute(
        "INSERT INTO trade_accounts (account_id, name, mode, broker, market, initial_cash, cash, "
        "status, strategy_id, instance_id, max_order_value, max_positions, broker_id, quote_feed_id) "
        "VALUES (%s, %s, %s, 'paper', %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s)",
        (
            account_id,
            name,
            mode,
            market,
            float(initial_cash),
            float(initial_cash),
            strategy_id,
            instance_id,
            float(max_order_value),
            int(max_positions),
            broker_id,
            quote_feed_id,
        ),
    )
    if instance_id:
        execute(
            "UPDATE strategy_instances SET account_id=%s, updated_at=NOW() WHERE instance_id=%s",
            (account_id, instance_id),
        )
    return get_account(account_id) or {}


def get_account_by_name(name: str) -> dict | None:
    return execute_one("SELECT * FROM trade_accounts WHERE name=%s", (name,))


def _validate_quote_feed(market: str, quote_feed_id: str) -> str:
    from backend.markets import quotes as quote_feeds

    feed_id = str(quote_feed_id or "").strip()
    if not feed_id:
        return ""
    feed = quote_feeds.get_feed(feed_id)
    if not feed:
        raise TradingError(f"unknown quote feed '{feed_id}'")
    market_key = str(feed["market"])
    if market_key != market:
        raise TradingError(f"quote feed '{feed_id}' serves market '{market_key}', not '{market}'")
    return feed_id


def update_account(account_id: str, **fields) -> dict | None:
    allowed = {
        "name",
        "status",
        "cash",
        "strategy_id",
        "instance_id",
        "max_order_value",
        "max_positions",
        "broker_id",
        "market",
        "quote_feed_id",
    }
    requested_feed = fields.get("quote_feed_id")
    if requested_feed is not None:
        if fields.get("market"):
            account_market = str(fields["market"])
        else:
            current = get_account(account_id)
            account_market = str((current or {}).get("market") or "")
        fields["quote_feed_id"] = _validate_quote_feed(account_market, requested_feed)
    requested_instance = fields.get("instance_id")
    if requested_instance:
        instance = execute_one(
            "SELECT account_id FROM strategy_instances WHERE instance_id=%s",
            (requested_instance,),
        )
        if not instance:
            raise TradingError(f"unknown instance '{requested_instance}'")
        owner = str(instance.get("account_id") or "")
        if owner and owner != account_id:
            raise TradingError(
                f"instance '{requested_instance}' is already attached to account '{owner}'"
            )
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
    with transaction():
        execute(
            f"UPDATE trade_accounts SET {', '.join(sets)}, version=version+1, "
            "updated_at=NOW() WHERE account_id=%s",
            tuple(params),
        )
        if requested_instance:
            execute(
                "UPDATE strategy_instances SET account_id='' WHERE account_id=%s "
                "AND instance_id <> %s",
                (account_id, requested_instance),
            )
            execute(
                "UPDATE strategy_instances SET account_id=%s, updated_at=NOW() "
                "WHERE instance_id=%s",
                (account_id, requested_instance),
            )
        elif "instance_id" in fields:
            execute(
                "UPDATE strategy_instances SET account_id='' WHERE account_id=%s",
                (account_id,),
            )
    return get_account(account_id)


def delete_account(account_id: str) -> bool:
    for attempt in range(3):
        try:
            with transaction():
                execute(
                    "UPDATE strategy_instances SET account_id='' WHERE account_id=%s",
                    (account_id,),
                )
                execute("DELETE FROM strategy_equity_snapshots WHERE account_id=%s", (account_id,))
                execute("DELETE FROM trade_audit WHERE account_id=%s", (account_id,))
                execute("DELETE FROM strategy_notifications WHERE account_id=%s", (account_id,))
                execute("DELETE FROM trade_order_intents WHERE account_id=%s", (account_id,))
                execute(
                    "DELETE FROM rebalance_plans WHERE account_id=%s",
                    (account_id,),
                )
                deleted = execute("DELETE FROM trade_accounts WHERE account_id=%s", (account_id,))
            return deleted > 0
        except psycopg.errors.DeadlockDetected:
            if attempt == 2:
                raise
            time.sleep(0.1 * (attempt + 1))
    return False


# ── positions ──────────────────────────────────────────────────────────


def same_day_net_buys(account_id: str, trade_date) -> dict[str, float]:
    """Shares bought minus sold on a bar date, for T+1 sell locks."""
    rows = query(
        "SELECT o.symbol, "
        "SUM(CASE WHEN o.side='buy' THEN f.quantity ELSE -f.quantity END) AS net "
        "FROM trade_fills f JOIN trade_orders o ON o.order_id = f.order_id "
        "WHERE o.account_id=%s AND COALESCE(f.bar_date, f.filled_at::date) = %s::date "
        "GROUP BY o.symbol",
        (account_id, trade_date),
    )
    return {str(row["symbol"]): float(row["net"] or 0.0) for row in rows}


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


def get_position(account_id: str, market: str, symbol: str) -> dict | None:
    row = execute_one(
        "SELECT * FROM trade_positions WHERE account_id=%s AND market=%s AND symbol=%s",
        (account_id, market, symbol),
    )
    if not row:
        return None
    row["shares"] = float(row["shares"] or 0)
    row["avg_cost"] = float(row["avg_cost"] or 0)
    if row.get("last_price") is not None:
        row["last_price"] = float(row["last_price"])
    return row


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


def create_intent(
    *,
    instance_id: str,
    account_id: str,
    symbol: str,
    side: str,
    quantity: float,
    target_weight: float | None = None,
    source: str = "strategy",
    order_type: str = "market",
    limit_price: float | None = None,
    stop_price: float | None = None,
    reason: str = "",
) -> dict:
    intent_id = new_id("int")
    execute(
        "INSERT INTO trade_order_intents "
        "(intent_id, instance_id, account_id, source, symbol, side, target_weight, "
        "quantity, order_type, limit_price, stop_price, reason) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            intent_id,
            instance_id,
            account_id,
            source,
            symbol,
            side,
            target_weight,
            float(quantity),
            order_type,
            limit_price,
            stop_price,
            reason,
        ),
    )
    return execute_one("SELECT * FROM trade_order_intents WHERE intent_id=%s", (intent_id,)) or {}


def create_pending_order(
    account_id: str,
    *,
    intent_id: str,
    instance_id: str,
    strategy_id: str,
    market: str,
    trade_date: date,
    symbol: str,
    side: str,
    shares: float,
    price: float | None = None,
    order_type: str = "market",
    limit_price: float | None = None,
    stop_price: float | None = None,
    reason: str = "",
    multiplier: float = 1.0,
    position_effect: str = "",
) -> str:
    order_id = new_id("ord")
    execute(
        "INSERT INTO trade_orders "
        "(order_id, account_id, strategy_id, instance_id, intent_id, market, trade_date, "
        "symbol, side, order_type, shares, price, limit_price, stop_price, status, reason, "
        "multiplier, position_effect) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s, %s)",
        (
            order_id,
            account_id,
            strategy_id,
            instance_id,
            intent_id,
            market,
            trade_date,
            symbol,
            side,
            order_type,
            float(shares),
            float(price) if price is not None else None,
            limit_price,
            stop_price,
            reason,
            float(multiplier),
            str(position_effect or ""),
        ),
    )
    return order_id


def adjust_cash(account_id: str, amount: float, note: str = "") -> dict:
    """Deposit (positive) or withdraw (negative) cash from a paper account."""
    value = float(amount)
    if value == 0:
        raise TradingError("cash adjustment must not be zero")
    with transaction():
        account = execute_one(
            "SELECT * FROM trade_accounts WHERE account_id=%s FOR UPDATE", (account_id,)
        )
        if not account:
            raise TradingError(f"unknown account '{account_id}'")
        new_cash = float(account["cash"]) + value
        if new_cash < 0:
            raise TradingError("withdrawal exceeds available cash")
        execute(
            "UPDATE trade_accounts SET cash=%s, version=version+1, updated_at=NOW() "
            "WHERE account_id=%s",
            (new_cash, account_id),
        )
        execute(
            "INSERT INTO trade_cash_flows (account_id, amount, note) VALUES (%s, %s, %s)",
            (account_id, value, str(note)[:500]),
        )
        audit(account_id, "cash_adjustment", {"amount": value, "note": note})
    return execute_one("SELECT * FROM trade_accounts WHERE account_id=%s", (account_id,)) or {}


def net_deposits(account_id: str) -> float:
    row = execute_one(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM trade_cash_flows WHERE account_id=%s",
        (account_id,),
    )
    return float(row["total"]) if row else 0.0


def statement_rows(account_id: str) -> list[dict]:
    """Chronological cash and trade transactions for one account."""
    rows = query(
        "SELECT f.filled_at AS at, 'trade' AS kind, o.symbol, o.side, "
        "f.quantity, f.price, f.fee, "
        "CASE WHEN o.side='buy' THEN -(f.quantity * f.price + f.fee) "
        "ELSE f.quantity * f.price - f.fee END AS cash_flow "
        "FROM trade_fills f JOIN trade_orders o ON o.order_id=f.order_id "
        "WHERE o.account_id=%s",
        (account_id,),
    )
    flows = query(
        "SELECT created_at AS at, 'cash' AS kind, '' AS symbol, "
        "CASE WHEN amount >= 0 THEN 'deposit' ELSE 'withdraw' END AS side, "
        "NULL AS quantity, NULL AS price, 0 AS fee, amount AS cash_flow "
        "FROM trade_cash_flows WHERE account_id=%s",
        (account_id,),
    )
    return sorted(rows + flows, key=lambda row: row.get("at") or datetime.min)


def realized_pnl(account_id: str) -> float:
    """Replay fills to compute realized P&L; no separate ledger to drift."""
    from backend.markets import accounting
    from backend.markets.rules import TradingRules

    rows = query(
        "SELECT o.symbol, o.side, f.quantity, f.price, f.fee, "
        "COALESCE(f.multiplier, 1) AS multiplier "
        "FROM trade_fills f JOIN trade_orders o ON o.order_id = f.order_id "
        "WHERE o.account_id=%s ORDER BY f.fill_id",
        (account_id,),
    )
    state: dict[str, dict[str, float]] = {}
    realized = 0.0
    for row in rows:
        symbol = str(row["symbol"])
        quantity = float(row["quantity"])
        price = float(row["price"])
        fee = float(row["fee"])
        rules = TradingRules(
            market="",
            symbol=symbol,
            fractional=True,
            multiplier=float(row.get("multiplier") or 1.0),
        )
        book = state.setdefault(symbol, {"shares": 0.0, "cost": 0.0})
        delta = quantity if str(row["side"]) == "buy" else -quantity
        fill = accounting.apply_fill(
            quantity=book["shares"],
            avg_cost=book["cost"],
            delta=delta,
            price=price,
            fee=fee,
            rules=rules,
        )
        realized += fill.realized_pnl
        book["shares"] = fill.quantity
        book["cost"] = fill.avg_cost
    return round(realized, 6)


def fill_order(
    order_id: str,
    *,
    quantity: float,
    price: float,
    fee: float,
    trade_date: date | None = None,
) -> dict:
    order = execute_one("SELECT * FROM trade_orders WHERE order_id=%s", (order_id,))
    if not order:
        raise TradingError(f"unknown order '{order_id}'")
    if order["status"] in ("cancelled", "rejected"):
        raise TradingError(f"order is {order['status']}")
    execute(
        "INSERT INTO trade_fills "
        "(order_id, intent_id, quantity, price, fee, bar_date, multiplier, position_effect) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            order_id,
            order.get("intent_id") or "",
            float(quantity),
            float(price),
            float(fee),
            trade_date or order.get("trade_date"),
            float(order.get("multiplier") or 1.0),
            str(order.get("position_effect") or ""),
        ),
    )
    filled = float(order.get("filled_quantity") or 0.0) + float(quantity)
    requested = float(order.get("shares") or 0.0)
    avg = float(price)
    if filled > 0 and order.get("avg_fill_price"):
        prior = max(0.0, filled - float(quantity))
        avg = (float(order["avg_fill_price"]) * prior + float(price) * float(quantity)) / filled
    status = "filled" if filled >= requested - 1e-9 else "partial"
    execute(
        "UPDATE trade_orders SET filled_quantity=%s, avg_fill_price=%s, "
        "filled_price=%s, price=%s, status=%s, cost=COALESCE(cost, 0) + %s "
        "WHERE order_id=%s",
        (
            filled,
            avg,
            avg,
            float(price),
            status,
            float(fee),
            order_id,
        ),
    )
    if status == "partial" and trade_date:
        execute(
            "UPDATE trade_orders SET trade_date=%s WHERE order_id=%s",
            (trade_date, order_id),
        )
    if order.get("intent_id"):
        execute(
            "UPDATE trade_order_intents SET status=%s, updated_at=NOW() WHERE intent_id=%s",
            ("filled" if status == "filled" else "partial", order["intent_id"]),
        )
    return execute_one("SELECT * FROM trade_orders WHERE order_id=%s", (order_id,)) or {}


def cancel_order(order_id: str) -> dict:
    row = execute_one(
        "UPDATE trade_orders SET status='cancelled' "
        "WHERE order_id=%s AND status IN ('pending','partial') RETURNING *",
        (order_id,),
    )
    if not row:
        existing = execute_one("SELECT * FROM trade_orders WHERE order_id=%s", (order_id,))
        if not existing:
            raise TradingError(f"unknown order '{order_id}'")
        raise TradingError(f"order is {existing['status']} and cannot be cancelled")
    if row.get("intent_id"):
        execute(
            "UPDATE trade_order_intents SET status='cancelled', updated_at=NOW() "
            "WHERE intent_id=%s",
            (row["intent_id"],),
        )
    audit(
        row["account_id"],
        "order_cancelled",
        {"order_id": order_id, "shares": float(row["shares"] or 0.0)},
        str(row.get("symbol") or ""),
        str(row.get("market") or "cn_a"),
    )
    return row


def list_fills(order_id: str, limit: int = 500, offset: int = 0) -> list[dict]:
    return query(
        "SELECT * FROM trade_fills WHERE order_id=%s ORDER BY fill_id LIMIT %s OFFSET %s",
        (order_id, int(limit), int(offset)),
    )


def count_fills(order_id: str) -> int:
    row = execute_one("SELECT count(*) AS n FROM trade_fills WHERE order_id=%s", (order_id,))
    return int(row["n"]) if row else 0


def get_order(order_id: str) -> dict | None:
    return execute_one("SELECT * FROM trade_orders WHERE order_id=%s", (order_id,))


def get_intent(intent_id: str) -> dict | None:
    return execute_one("SELECT * FROM trade_order_intents WHERE intent_id=%s", (intent_id,))


def list_strategy_positions(instance_id: str) -> list[dict]:
    return query(
        "SELECT * FROM strategy_positions WHERE instance_id=%s ORDER BY symbol",
        (instance_id,),
    )


def sync_strategy_position(
    instance_id: str,
    symbol: str,
    *,
    size: float,
    entry_price: float,
    current_price: float,
) -> None:
    if not instance_id:
        return
    side = "short" if float(size) < 0 else "long"
    other = "long" if side == "short" else "short"
    unrealized = (float(current_price) - float(entry_price)) * float(size)
    execute(
        "DELETE FROM strategy_positions WHERE instance_id=%s AND symbol=%s AND side=%s",
        (instance_id, symbol, other),
    )
    execute(
        "INSERT INTO strategy_positions "
        "(instance_id, symbol, side, size, entry_price, current_price, unrealized_pnl) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (instance_id, symbol, side) DO UPDATE SET "
        "size=EXCLUDED.size, entry_price=EXCLUDED.entry_price, "
        "current_price=EXCLUDED.current_price, unrealized_pnl=EXCLUDED.unrealized_pnl, "
        "updated_at=NOW()",
        (
            instance_id,
            symbol,
            side,
            float(size),
            float(entry_price),
            float(current_price),
            unrealized,
        ),
    )


def remove_strategy_position(instance_id: str, symbol: str) -> None:
    if not instance_id:
        return
    execute(
        "DELETE FROM strategy_positions WHERE instance_id=%s AND symbol=%s",
        (instance_id, symbol),
    )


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


def list_orders(
    account_id: str = "",
    limit: int = 200,
    offset: int = 0,
    status: str = "",
    instance_id: str = "",
) -> list[dict]:
    clauses = []
    params: list = []
    if account_id:
        clauses.append("account_id=%s")
        params.append(account_id)
    if instance_id:
        clauses.append("instance_id=%s")
        params.append(instance_id)
    if status:
        clauses.append("status=%s")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.extend([int(limit), int(offset)])
    return query(
        f"SELECT * FROM trade_orders {where} ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(params),
    )


def count_orders(account_id: str = "", status: str = "", instance_id: str = "") -> int:
    clauses = []
    params: list = []
    if account_id:
        clauses.append("account_id=%s")
        params.append(account_id)
    if instance_id:
        clauses.append("instance_id=%s")
        params.append(instance_id)
    if status:
        clauses.append("status=%s")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    row = execute_one(f"SELECT count(*) AS n FROM trade_orders {where}", tuple(params))
    return int(row["n"]) if row else 0


# ── audit ──────────────────────────────────────────────────────────────


def audit(
    account_id: str,
    action: str,
    detail: dict | None = None,
    symbol: str = "",
    market: str = "cn_a",
) -> None:
    execute(
        "INSERT INTO trade_audit (account_id, instance_id, market, symbol, action, detail) "
        "VALUES (%s, COALESCE((SELECT instance_id FROM trade_accounts WHERE account_id=%s), ''), "
        "%s, %s, %s, %s)",
        (account_id, account_id, market, symbol, action, Jsonb(detail or {})),
    )


def list_audit(
    account_id: str = "",
    limit: int = 100,
    offset: int = 0,
    instance_id: str = "",
) -> list[dict]:
    clauses = []
    params: list = []
    if account_id:
        clauses.append("account_id=%s")
        params.append(account_id)
    if instance_id:
        clauses.append("instance_id=%s")
        params.append(instance_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.extend([int(limit), int(offset)])
    return query(
        f"SELECT * FROM trade_audit{where} ORDER BY id DESC LIMIT %s OFFSET %s",
        tuple(params),
    )


def count_audit(account_id: str = "", instance_id: str = "") -> int:
    clauses = []
    params: list = []
    if account_id:
        clauses.append("account_id=%s")
        params.append(account_id)
    if instance_id:
        clauses.append("instance_id=%s")
        params.append(instance_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    row = execute_one(f"SELECT count(*) AS n FROM trade_audit{where}", tuple(params))
    return int(row["n"]) if row else 0


__all__ = [
    "ACCOUNT_STATUSES",
    "MODES",
    "TradingError",
    "audit",
    "cancel_order",
    "create_account",
    "create_intent",
    "create_order",
    "create_pending_order",
    "delete_account",
    "fill_order",
    "get_account",
    "get_account_by_name",
    "get_intent",
    "get_order",
    "list_accounts",
    "list_audit",
    "list_fills",
    "list_orders",
    "list_positions",
    "list_strategy_positions",
    "new_id",
    "remove_position",
    "remove_strategy_position",
    "set_position",
    "sync_strategy_position",
    "update_account",
]
