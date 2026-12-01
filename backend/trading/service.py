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
MODES = ("paper", "live")


class TradingError(ValueError):
    """Raised when an account or position request is invalid."""


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def new_client_order_id() -> str:
    """Idempotency key sent to a venue; query by it after a timeout."""
    return new_id("coid")


# ── accounts ───────────────────────────────────────────────────────────


def _decorate_account(row: dict | None) -> dict | None:
    """Derive executable/mode from the connection's adapter capability."""
    if not row:
        return row
    from backend.trading.adapters import describe_broker

    capabilities = describe_broker(
        {
            "broker": row.get("broker"),
            "environment": row.get("environment"),
            "adapter_key": row.get("adapter_key"),
            "status": row.get("connection_status"),
            "credential_env": row.get("credential_env"),
            "environment_source": row.get("environment_source"),
        }
    )
    return {
        **row,
        "mode": capabilities["mode"],
        "environment": capabilities["environment"],
        "executable": bool(capabilities["trading_ok"]),
        "trading_ok": bool(capabilities["trading_ok"]),
        "data_ok": bool(capabilities["data_ok"]),
        "adapter_installed": bool(capabilities["installed"]),
        "live": bool(capabilities["live"]),
    }


def list_accounts() -> list[dict]:
    rows = query("SELECT * FROM trade_accounts_view ORDER BY created_at DESC")
    return [_decorate_account(row) or {} for row in rows]


def get_account(account_id: str) -> dict | None:
    return _decorate_account(
        execute_one("SELECT * FROM trade_accounts_view WHERE account_id=%s", (account_id,))
    )


def _has_history(account_id: str) -> bool:
    row = execute_one(
        "SELECT (EXISTS (SELECT 1 FROM trade_positions WHERE account_id=%s) "
        "     OR EXISTS (SELECT 1 FROM trade_fills f JOIN trade_orders o "
        "                ON o.order_id=f.order_id WHERE o.account_id=%s) "
        "     OR EXISTS (SELECT 1 FROM trade_orders WHERE account_id=%s "
        "                AND status IN ('pending','partial'))) AS present",
        (account_id, account_id, account_id),
    )
    return bool(row and row["present"])


def _connection_for_account(broker_id: str, market: str) -> dict:
    from backend.trading import connections

    connection = connections.get_broker(broker_id) if broker_id else connections.ensure_paper()
    if not connection:
        raise TradingError(f"unknown broker connection '{broker_id}'")
    if connection["status"] != "active":
        raise TradingError(f"broker connection '{connection['name']}' is disabled")
    if (
        connection["environment"] != "paper"
        and str(connection.get("market") or "") != str(market)
    ):
        raise TradingError(
            f"broker connection '{connection['name']}' serves "
            f"{connection.get('market')}, not {market}"
        )
    capabilities = connection.get("capabilities") or {}
    if connection["environment"] == "paper" and not capabilities.get("trading_ok"):
        raise TradingError(
            f"broker connection '{connection['name']}' cannot trade: "
            f"{capabilities.get('detail') or 'no execution adapter'}"
        )
    return connection


def create_account(
    name: str,
    *,
    initial_cash: float = 1_000_000.0,
    strategy_id: str = "",
    instance_id: str = "",
    market: str = "cn_a",
    max_order_value: float = 100_000.0,
    max_positions: int = 20,
    broker_id: str = "",
    quote_feed_id: str = "",
) -> dict:
    if get_account_by_name(name):
        raise TradingError(f"an account named '{name}' already exists")
    quote_feed_id = _validate_quote_feed(market, quote_feed_id)
    connection = _connection_for_account(broker_id, market)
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
    with transaction():
        if connection["environment"] != "paper":
            # One broker account backs one local book. Serialise the check per
            # connection so two concurrent creates cannot both pass.
            execute_one(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (f"broker:{connection['broker_id']}",),
            )
            existing = execute_one(
                "SELECT account_id FROM trade_accounts WHERE broker_id=%s",
                (connection["broker_id"],),
            )
            if existing:
                raise TradingError(
                    f"broker connection '{connection['name']}' is already used by "
                    f"account '{existing['account_id']}'"
                )
            # The broker is the ledger for demo/live accounts. Until an adapter
            # can synchronise it, the local book starts empty and the account is
            # marked non-executable by the view.
            initial_cash = 0.0
        execute(
            "INSERT INTO trade_accounts (account_id, name, market, initial_cash, cash, "
            "status, strategy_id, instance_id, max_order_value, max_positions, broker_id, "
            "quote_feed_id) "
            "VALUES (%s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s)",
            (
                account_id,
                name,
                market,
                float(initial_cash),
                float(initial_cash),
                strategy_id,
                instance_id,
                float(max_order_value),
                int(max_positions),
                connection["broker_id"],
                quote_feed_id,
            ),
        )
        if instance_id:
            execute(
                "UPDATE strategy_instances SET account_id=%s, updated_at=NOW() "
                "WHERE instance_id=%s",
                (account_id, instance_id),
            )
    return get_account(account_id) or {}


def get_account_by_name(name: str) -> dict | None:
    return _decorate_account(
        execute_one("SELECT * FROM trade_accounts_view WHERE name=%s", (name,))
    )


def attach_connection(account: dict | None) -> dict | None:
    """Add the derived connection fields to a row locked from the base table."""
    if not account:
        return account
    row = execute_one(
        "SELECT * FROM trade_accounts_view WHERE account_id=%s",
        (account["account_id"],),
    )
    if not row:
        return account
    return _decorate_account({**account, **row})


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
    current = get_account(account_id)
    if not current:
        return None
    requested_feed = fields.get("quote_feed_id")
    if requested_feed is not None:
        if fields.get("market"):
            account_market = str(fields["market"])
        else:
            account_market = str(current.get("market") or "")
        fields["quote_feed_id"] = _validate_quote_feed(account_market, requested_feed)
    requested_broker = fields.get("broker_id")
    if requested_broker is not None:
        requested_market = str(fields.get("market") or current.get("market") or "")
        if (
            str(requested_broker) != str(current.get("broker_id") or "")
            and _has_history(account_id)
        ):
            raise TradingError(
                "cannot change the broker connection of an account with positions, fills "
                "or pending orders; create a new account instead"
            )
        connection = _connection_for_account(str(requested_broker), requested_market)
        if connection["environment"] != "paper":
            if str(current.get("environment") or "paper") != connection["environment"]:
                raise TradingError(
                    "create a new account for a different execution environment; "
                    "an existing account cannot become demo/live"
                )
            other = execute_one(
                "SELECT account_id FROM trade_accounts WHERE broker_id=%s AND account_id<>%s",
                (connection["broker_id"], account_id),
            )
            if other:
                raise TradingError(
                    f"broker connection '{connection['name']}' is already used by "
                    f"account '{other['account_id']}'"
                )
        fields["broker_id"] = connection["broker_id"]
    if fields.get("market") is not None and str(fields["market"]) != str(current.get("market") or ""):
        if _has_history(account_id):
            raise TradingError(
                "cannot change the market of an account with positions, fills or pending orders"
            )
        _connection_for_account(
            str(fields.get("broker_id") or current.get("broker_id") or ""),
            str(fields["market"]),
        )
    if fields.get("cash") is not None and str(current.get("ledger_source") or "local") != "local":
        raise TradingError(
            "cash on a broker-backed account is mirrored from the broker; "
            "adjust it at the broker, not locally"
        )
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
    connection_id: str = "",
    execution_environment: str = "",
    client_order_id: str = "",
    broker_order_id: str = "",
    broker_status: str = "",
    status: str = "pending",
    raw_payload: dict | None = None,
) -> str:
    order_id = new_id("ord")
    if not connection_id or not execution_environment:
        row = execute_one(
            "SELECT broker_id, environment FROM trade_accounts_view WHERE account_id=%s",
            (account_id,),
        ) or {}
        connection_id = connection_id or str(row.get("broker_id") or "")
        execution_environment = execution_environment or str(row.get("environment") or "paper")
    client_order_id = client_order_id or new_client_order_id()
    execute(
        "INSERT INTO trade_orders "
        "(order_id, account_id, strategy_id, instance_id, intent_id, market, trade_date, "
        "symbol, side, order_type, shares, price, limit_price, stop_price, status, reason, "
        "multiplier, position_effect, connection_id, execution_environment, client_order_id, "
        "broker_order_id, broker_status, raw_payload) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
        "%s, %s, %s, %s, %s, %s)",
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
            status,
            reason,
            float(multiplier),
            str(position_effect or ""),
            connection_id,
            execution_environment,
            client_order_id,
            broker_order_id,
            broker_status,
            Jsonb(raw_payload or {}),
        ),
    )
    return order_id


def adjust_cash(account_id: str, amount: float, note: str = "") -> dict:
    """Deposit (positive) or withdraw (negative) cash from a paper account."""
    value = float(amount)
    if value == 0:
        raise TradingError("cash adjustment must not be zero")
    preview = get_account(account_id)
    if not preview:
        raise TradingError(f"unknown account '{account_id}'")
    if str(preview.get("ledger_source") or "local") != "local":
        raise TradingError(
            "cash on a broker-backed account is mirrored from the broker; "
            "adjust it at the broker, not locally"
        )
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
    return get_account(account_id) or {}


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
    broker_order_id: str = "",
    broker_fill_id: str = "",
    raw_payload: dict | None = None,
) -> dict:
    order = execute_one("SELECT * FROM trade_orders WHERE order_id=%s", (order_id,))
    if not order:
        raise TradingError(f"unknown order '{order_id}'")
    if order["status"] in ("cancelled", "rejected"):
        raise TradingError(f"order is {order['status']}")
    execute(
        "INSERT INTO trade_fills "
        "(order_id, intent_id, quantity, price, fee, bar_date, multiplier, position_effect, "
        "connection_id, execution_environment, broker_order_id, broker_fill_id, raw_payload) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            order_id,
            order.get("intent_id") or "",
            float(quantity),
            float(price),
            float(fee),
            trade_date or order.get("trade_date"),
            float(order.get("multiplier") or 1.0),
            str(order.get("position_effect") or ""),
            str(order.get("connection_id") or ""),
            str(order.get("execution_environment") or ""),
            broker_order_id or str(order.get("broker_order_id") or ""),
            broker_fill_id,
            Jsonb(raw_payload or {}),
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


def get_order_by_client_id(client_order_id: str) -> dict | None:
    if not client_order_id:
        return None
    return execute_one(
        "SELECT * FROM trade_orders WHERE client_order_id=%s", (client_order_id,)
    )


def ack_order(
    order_id: str,
    *,
    broker_order_id: str,
    status: str,
    raw_payload: dict | None = None,
) -> dict | None:
    return execute_one(
        "UPDATE trade_orders SET broker_order_id=%s, broker_status=%s, status=%s, "
        "submitted_at=COALESCE(submitted_at, NOW()), ack_at=NOW(), "
        "last_sync_at=NOW(), raw_payload=%s WHERE order_id=%s RETURNING *",
        (broker_order_id, status, status, Jsonb(raw_payload or {}), order_id),
    )


def mark_rejected(order_id: str, reason: str, raw_payload: dict | None = None) -> dict | None:
    return execute_one(
        "UPDATE trade_orders SET status='rejected', broker_status='rejected', "
        "reason=%s, last_sync_at=NOW(), raw_payload=%s WHERE order_id=%s RETURNING *",
        (str(reason)[:500], Jsonb(raw_payload or {}), order_id),
    )


def mark_unknown(order_id: str, raw_payload: dict | None = None) -> dict | None:
    return execute_one(
        "UPDATE trade_orders SET status='unknown', broker_status='unknown', "
        "last_sync_at=NOW(), raw_payload=%s WHERE order_id=%s RETURNING *",
        (Jsonb(raw_payload or {}), order_id),
    )


def list_fills_since(account_id: str, since=None) -> list[dict]:
    if since is None:
        return query(
            "SELECT f.* FROM trade_fills f JOIN trade_orders o ON o.order_id=f.order_id "
            "WHERE o.account_id=%s ORDER BY f.fill_id",
            (account_id,),
        )
    return query(
        "SELECT f.* FROM trade_fills f JOIN trade_orders o ON o.order_id=f.order_id "
        "WHERE o.account_id=%s AND f.filled_at >= %s ORDER BY f.fill_id",
        (account_id, since),
    )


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
    snapshot = execute_one(
        "SELECT broker_id, environment FROM trade_accounts_view WHERE account_id=%s",
        (account_id,),
    ) or {}
    execute(
        "INSERT INTO trade_orders (order_id, account_id, strategy_id, market, trade_date, symbol, "
        "side, order_type, shares, price, filled_price, status, cost, reason, "
        "connection_id, execution_environment) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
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
            str(snapshot.get("broker_id") or ""),
            str(snapshot.get("environment") or "paper"),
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
    "attach_connection",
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
    "ack_order",
    "get_order",
    "get_order_by_client_id",
    "list_accounts",
    "list_fills_since",
    "mark_rejected",
    "mark_unknown",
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
