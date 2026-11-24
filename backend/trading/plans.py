"""Portfolio rebalance plans: compute → review → execute.

The plan separates *deciding* from *trading*: a plan records the target
weights and the orders they imply, then a human approves it. ``notify_only``
stop at an audit record; ``paper`` executes through the existing paper step.
"""

from __future__ import annotations

import uuid

from psycopg.types.json import Jsonb

from backend.backtest.engine import affordable_quantity
from backend.core import activity, events
from backend.core.db import execute, execute_one, query, transaction
from backend.markets import bars as market_bars
from backend.markets import spec as market_spec
from backend.markets.errors import MarketDataError
from backend.strategies import service as strategy_service
from backend.trading import reservations, service, snapshots

MODES = ("notify_only", "paper", "paper_pending")


class PlanError(ValueError):
    pass


class NotRebalanceDay(PlanError):
    """The account's strategy is not scheduled to decide on this bar."""


class PlanExists(PlanError):
    """An active plan already exists for this account, date and mode."""


def _round_qty(raw: float, lot: float, fractional: bool) -> float:
    if fractional:
        return round(float(raw), 6)
    return int(float(raw) / max(lot, 1e-9)) * lot


def _plan_orders(account: dict, spec, target: dict, day) -> tuple[list[dict], float, int]:
    from backend.trading.runner import _bars

    market = account.get("market") or spec.market
    positions = {p["symbol"]: p for p in service.list_positions(account["account_id"])}
    symbols = sorted(set(target) | set(positions))
    bars = _bars(market, day, symbols)
    rules = market_spec.get_market(market)

    equity = float(account["cash"])
    for symbol, position in positions.items():
        bar = bars.get(symbol)
        price = bar.close if bar and bar.close == bar.close else position["last_price"]
        equity += float(position["shares"]) * float(price or 0.0)
    max_order_value = float(account.get("max_order_value") or 0.0)
    max_positions = int(account.get("max_positions") or 20)

    orders: list[dict] = []
    tradable = 0
    for symbol, position in positions.items():
        price = position["last_price"]
        bar = bars.get(symbol)
        if bar and bar.close == bar.close:
            price = bar.close
        if not price:
            continue
        weight = float(target.get(symbol, 0.0))
        desired = _round_qty(equity * weight / float(price), rules.lot_size, rules.fractional)
        quantity = float(position["shares"]) - desired
        reserved = reservations.reserved_qty(account["account_id"], symbol)
        if reserved > 0:
            quantity = min(quantity, max(0.0, float(position["shares"]) - reserved))
        if max_order_value > 0:
            quantity = min(
                quantity,
                _round_qty(max_order_value / float(price), rules.lot_size, rules.fractional),
            )
        if quantity > 0:
            orders.append(
                {
                    "market": market,
                    "symbol": symbol,
                    "side": "sell",
                    "shares": quantity,
                    "price": float(price),
                    "target_weight": weight,
                }
            )
    slots = max(0, max_positions - len(positions))
    for symbol, weight in sorted(target.items(), key=lambda item: float(item[1]), reverse=True):
        if weight <= 0:
            continue
        bar = bars.get(symbol)
        if not bar or bar.close != bar.close:
            continue
        tradable += 1
        current = positions.get(symbol)
        if current is None and slots <= 0:
            continue
        desired = _round_qty(
            equity * float(weight) / float(bar.close), rules.lot_size, rules.fractional
        )
        quantity = desired - (float(current["shares"]) if current else 0.0)
        if max_order_value > 0:
            quantity = min(
                quantity,
                _round_qty(
                    max_order_value / float(bar.close), rules.lot_size, rules.fractional
                ),
            )
        if quantity > 0:
            if current is None:
                slots -= 1
            orders.append(
                {
                    "market": market,
                    "symbol": symbol,
                    "side": "buy",
                    "shares": quantity,
                    "price": float(bar.close),
                    "target_weight": float(weight),
                }
            )
    return orders, equity, tradable


def _resolve_trade_day(market: str, target: dict, dates):
    """Most recent signal date on which every target actually has a bar.

    A panel's last date can be later than some instruments' latest bar (a
    suspension, a stale feed). Planning on that date would silently produce no
    orders, so walk back a few sessions instead.
    """
    from backend.trading.runner import _bars

    symbols = [str(symbol) for symbol in target]
    if not symbols:
        return None
    for stamp in reversed(list(dates)[-5:]):
        day = stamp.date() if hasattr(stamp, "date") else stamp
        bars = _bars(market, day, symbols)
        if all(symbol in bars and bars[symbol].close == bars[symbol].close for symbol in symbols):
            return day
    return None


def create(
    account_id: str,
    *,
    note: str = "",
    execution_mode: str = "notify_only",
    require_rebalance: bool = False,
) -> dict:
    account = service.get_account(account_id)
    if not account:
        raise PlanError(f"unknown account '{account_id}'")
    if account["mode"] != "paper":
        raise PlanError("only paper accounts can create plans")
    if account["status"] != "active":
        raise PlanError(f"account is {account['status']}; resume it before planning")
    instance_id = account.get("instance_id") or ""
    if not instance_id and not account.get("strategy_id"):
        raise PlanError("the account has no strategy or instance attached")
    if execution_mode not in MODES:
        raise PlanError(f"execution_mode must be one of {list(MODES)}")
    if instance_id:
        from backend.strategies import instances as instances_service

        instance = instances_service.get(instance_id)
        if not instance:
            raise PlanError(f"unknown instance '{instance_id}'")
        source_id = instance["source_id"]
        if account.get("strategy_id") and account["strategy_id"] != source_id:
            raise PlanError(
                "the account's strategy does not match the attached instance; "
                "update the account before planning"
            )
        spec, _version = instances_service.resolve_spec(instance_id)
    else:
        source_id = account["strategy_id"]
        spec = strategy_service.load_spec(source_id)
    market = account.get("market") or spec.market
    if market != spec.market:
        raise PlanError(
            f"account market '{market}' does not match the strategy market '{spec.market}'"
        )
    try:
        day = market_bars.latest_bar_date(market)
    except MarketDataError as exc:
        raise PlanError(str(exc)) from exc

    if spec.engine == "code":
        from backend.trading.runner import account_state

        state = account_state(account, day, market)
        signal = strategy_service.compute_signal(spec, end=day, state=state)
    else:
        signal = strategy_service.compute_signal(spec, end=day)
    weights = signal.weights
    if weights.empty:
        raise PlanError("the strategy produced no weights")
    last = weights.index[-1]
    if require_rebalance and not strategy_service.is_rebalance_day(spec, signal.panel, last):
        raise NotRebalanceDay(
            f"{str(last)[:10]} is not a {spec.rebalance} rebalance date"
        )
    target = {
        str(symbol): float(weight)
        for symbol, weight in weights.loc[last].items()
        if float(weight) > 0
    }
    if not target:
        raise PlanError("the strategy produced no target holdings on the latest bar")
    trade_day = _resolve_trade_day(market, target, signal.panel.index)
    if trade_day is None:
        raise PlanError(
            f"no {market} bars for the strategy's targets near {day}; "
            "sync market data before planning"
        )
    duplicate = execute_one(
        "SELECT plan_id FROM rebalance_plans WHERE account_id=%s AND trade_date=%s "
        "AND execution_mode=%s "
        "AND status IN ('planned','approved','executing','submitted','executed') "
        "ORDER BY created_at DESC LIMIT 1",
        (account_id, trade_day, execution_mode),
    )
    if duplicate:
        raise PlanExists(
            f"a {execution_mode} plan for this account on {trade_day} already exists "
            f"({duplicate['plan_id']})"
        )
    orders, equity, tradable = _plan_orders(account, spec, target, trade_day)
    if not tradable:
        raise PlanError(
            f"no {market} bars for the strategy's targets on {trade_day}; "
            "sync market data before planning"
        )
    for seq, order in enumerate(orders):
        order["seq"] = seq
    plan_id = f"plan-{uuid.uuid4().hex[:10]}"
    instance_id = account.get("instance_id") or ""
    execute(
        "INSERT INTO rebalance_plans "
        "(plan_id, account_id, strategy_id, instance_id, execution_mode, trade_date, "
        "target, orders, note) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            plan_id,
            account_id,
            source_id,
            instance_id,
            execution_mode,
            trade_day,
            Jsonb(target),
            Jsonb(orders),
            note,
        ),
    )
    for seq, order in enumerate(orders):
        execute(
            "INSERT INTO rebalance_plan_orders "
            "(plan_id, seq, symbol, side, quantity, reference_price) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (
                plan_id,
                seq,
                order["symbol"],
                order["side"],
                float(order.get("shares") or 0.0),
                float(order.get("price") or 0.0),
            ),
        )
    activity.log(
        source_id,
        f"plan {plan_id}: {len(orders)} orders from {len(target)} targets",
        scope="plan",
        ref_id=plan_id,
    )
    events.emit(
        "plan.created",
        {
            "plan_id": plan_id,
            "account_id": account_id,
            "strategy_id": source_id,
            "instance_id": instance_id,
            "orders": len(orders),
            "equity": equity,
        },
    )
    return get(plan_id) or {}


def get(plan_id: str) -> dict | None:
    row = execute_one("SELECT * FROM rebalance_plans WHERE plan_id=%s", (plan_id,))
    if row:
        row["order_rows"] = query(
            "SELECT * FROM rebalance_plan_orders WHERE plan_id=%s ORDER BY seq",
            (plan_id,),
        )
    return row


_ORDER_STATS = (
    "SELECT plan_id, count(*) AS order_count, "
    "count(*) FILTER (WHERE status <> 'planned') AS done_count, "
    "count(*) FILTER (WHERE status='filled') AS filled_count, "
    "count(*) FILTER (WHERE status='skipped') AS skipped_count, "
    "count(*) FILTER (WHERE status='submitted') AS submitted_count, "
    "count(*) FILTER (WHERE status='notified') AS notified_count "
    "FROM rebalance_plan_orders GROUP BY plan_id"
)

_STATS_COLUMNS = (
    "COALESCE(o.order_count, 0) AS order_count, "
    "COALESCE(o.done_count, 0) AS done_count, "
    "COALESCE(o.filled_count, 0) AS filled_count, "
    "COALESCE(o.skipped_count, 0) AS skipped_count, "
    "COALESCE(o.submitted_count, 0) AS submitted_count, "
    "COALESCE(o.notified_count, 0) AS notified_count"
)


def list_plans(
    account_id: str = "",
    limit: int = 50,
    offset: int = 0,
    instance_id: str = "",
) -> list[dict]:
    limit = max(1, min(500, int(limit)))
    offset = max(0, int(offset))
    clauses = []
    params: list = []
    if account_id:
        clauses.append("account_id=%s")
        params.append(account_id)
    if instance_id:
        clauses.append("instance_id=%s")
        params.append(instance_id)
    filters = ("WHERE " + " AND ".join(clauses) + " ") if clauses else ""
    params.extend([limit, offset])
    return query(
        f"WITH selected AS ("
        f"  SELECT * FROM rebalance_plans {filters}"
        "  ORDER BY created_at DESC LIMIT %s OFFSET %s"
        "), stats AS ("
        "  SELECT plan_id, count(*) AS order_count, "
        "  count(*) FILTER (WHERE status <> 'planned') AS done_count, "
        "  count(*) FILTER (WHERE status='filled') AS filled_count, "
        "  count(*) FILTER (WHERE status='skipped') AS skipped_count, "
        "  count(*) FILTER (WHERE status='submitted') AS submitted_count, "
        "  count(*) FILTER (WHERE status='notified') AS notified_count "
        "  FROM rebalance_plan_orders "
        "  WHERE plan_id IN (SELECT plan_id FROM selected) GROUP BY plan_id"
        ") "
        f"SELECT p.*, {_STATS_COLUMNS} FROM selected p "
        "LEFT JOIN stats o USING (plan_id) ORDER BY p.created_at DESC",
        tuple(params),
    )


def count_plans(account_id: str = "", instance_id: str = "") -> int:
    clauses = []
    params: list = []
    if account_id:
        clauses.append("account_id=%s")
        params.append(account_id)
    if instance_id:
        clauses.append("instance_id=%s")
        params.append(instance_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    row = execute_one(f"SELECT count(*) AS n FROM rebalance_plans{where}", tuple(params))
    return int(row["n"]) if row else 0


def approve(plan_id: str) -> dict:
    row = execute_one(
        "UPDATE rebalance_plans SET status='approved', updated_at=NOW() "
        "WHERE plan_id=%s AND status='planned' RETURNING *",
        (plan_id,),
    )
    if not row:
        plan = get(plan_id)
        if not plan:
            raise PlanError(f"unknown plan '{plan_id}'")
        raise PlanError(f"plan is {plan['status']}")
    activity.notify(
        row["strategy_id"],
        f"Plan {plan_id} approved",
        body=f"{len(row['orders'] or [])} orders on {row['trade_date']}",
        account_id=row["account_id"],
        kind="plan",
    )
    return get(plan_id) or {}


def _execute_stored_orders(account: dict, plan: dict) -> dict:
    """Place the orders recorded at plan time, re-checking current guards."""
    from backend.trading.runner import _bars, _round_qty

    account_id = account["account_id"]
    market = account.get("market") or "cn_a"
    day = plan["trade_date"]
    orders = list(plan.get("orders") or [])
    instance_id = plan.get("instance_id") or account.get("instance_id") or ""
    if instance_id:
        from backend.strategies import instances

        spec, _version = instances.resolve_spec(instance_id)
    else:
        spec = strategy_service.load_spec(plan["strategy_id"])
    rules = market_spec.get_market(market)
    net_buys_today = (
        service.same_day_net_buys(account_id, day) if rules.t_plus_one else {}
    )
    bars = _bars(market, day, sorted({str(o.get("symbol")) for o in orders}))
    positions = {p["symbol"]: p for p in service.list_positions(account_id)}
    cash = float(account["cash"])
    max_order_value = float(account["max_order_value"])
    max_positions = int(account["max_positions"])
    slippage = spec.cost_model.slippage_bps / 10_000.0
    filled: list[dict] = []

    def fill_order(order: dict, side: str, quantity: float, price: float, cost: float) -> None:
        intent = service.create_intent(
            instance_id=instance_id,
            account_id=account_id,
            symbol=str(order["symbol"]),
            side=side,
            quantity=quantity,
            target_weight=order.get("target_weight"),
            source="plan",
            reason="plan",
        )
        order_id = service.create_pending_order(
            account_id,
            intent_id=intent["intent_id"],
            instance_id=instance_id,
            strategy_id=plan["strategy_id"],
            market=market,
            trade_date=day,
            symbol=str(order["symbol"]),
            side=side,
            shares=quantity,
            price=price,
            reason="plan",
        )
        from backend.trading.adapters import adapter_for

        adapter_for(account).fill(order_id, quantity=quantity, price=price, fee=cost)
        execute(
            "UPDATE rebalance_plan_orders SET status='filled', order_id=%s, "
            "actual_quantity=%s, actual_price=%s, updated_at=NOW() "
            "WHERE plan_id=%s AND seq=%s",
            (order_id, quantity, price, plan["plan_id"], int(order.get("seq") or 0)),
        )

    def skip(order: dict, reason: str) -> None:
        execute(
            "UPDATE rebalance_plan_orders SET status='skipped', error=%s, updated_at=NOW() "
            "WHERE plan_id=%s AND seq=%s",
            (reason, plan["plan_id"], int(order.get("seq") or 0)),
        )

    for order in orders:
        if str(order.get("side")) != "sell":
            continue
        symbol = str(order.get("symbol") or "")
        position = positions.get(symbol)
        bar = bars.get(symbol)
        if not position or not bar or bar.close != bar.close:
            skip(order, "no position or price")
            continue
        if bar.suspended or bar.limit_down:
            service.audit(account_id, "order_skipped", {"reason": "not tradable"}, symbol, market)
            skip(order, "not tradable")
            continue
        reserved = reservations.reserved_qty(account_id, symbol)
        quantity = min(
            float(order.get("shares") or 0.0),
            max(0.0, float(position["shares"]) - reserved),
            _round_qty(
                max_order_value / float(bar.close), rules.lot_size, rules.fractional
            ),
        )
        if rules.t_plus_one:
            locked = max(0.0, net_buys_today.get(symbol, 0.0))
            quantity = min(quantity, max(0.0, float(position["shares"]) - locked))
        if quantity <= 0:
            skip(order, "no quantity")
            continue
        price = float(bar.close) * (1.0 - slippage)
        amount = quantity * price
        cost = spec.cost_model.sell_cost(amount)
        cash += amount - cost
        remaining = float(position["shares"]) - quantity
        if remaining > 0:
            service.set_position(
                account_id, market, symbol, remaining, position["avg_cost"], price
            )
            position["shares"] = remaining
            position["last_price"] = price
        else:
            service.remove_position(account_id, market, symbol)
            positions.pop(symbol, None)
        fill_order(order, "sell", quantity, price, cost)
        if instance_id:
            if remaining > 0:
                service.sync_strategy_position(
                    instance_id,
                    symbol,
                    size=remaining,
                    entry_price=float(position["avg_cost"]),
                    current_price=price,
                )
            else:
                service.remove_strategy_position(instance_id, symbol)
        service.audit(account_id, "sell", {"shares": quantity, "price": price, "cost": cost}, symbol, market)
        filled.append({"symbol": symbol, "side": "sell", "shares": quantity, "price": price})

    existing = len(positions)
    for order in orders:
        if str(order.get("side")) != "buy":
            continue
        symbol = str(order.get("symbol") or "")
        bar = bars.get(symbol)
        if not bar or bar.close != bar.close:
            skip(order, "no price")
            continue
        if bar.suspended or bar.limit_up:
            service.audit(account_id, "order_skipped", {"reason": "not tradable"}, symbol, market)
            skip(order, "not tradable")
            continue
        if existing >= max_positions and symbol not in positions:
            service.audit(account_id, "order_skipped", {"reason": "max positions"}, symbol, market)
            skip(order, "max positions")
            continue
        price = float(bar.close)
        fill_price = price * (1.0 + slippage)
        affordable = affordable_quantity(
            cash, fill_price, rules.lot_size, rules.fractional, spec.cost_model
        )
        capped = _round_qty(max_order_value / fill_price, rules.lot_size, rules.fractional)
        quantity = min(float(order.get("shares") or 0.0), affordable, capped)
        if quantity <= 0:
            skip(order, "no quantity")
            continue
        amount = quantity * fill_price
        cost = spec.cost_model.buy_cost(amount)
        cash -= amount + cost
        current = positions.get(symbol)
        if current:
            new_shares = float(current["shares"]) + quantity
            avg = (float(current["avg_cost"]) * float(current["shares"]) + amount + cost) / new_shares
            service.set_position(account_id, market, symbol, new_shares, avg, price)
            current["shares"] = new_shares
            current["avg_cost"] = avg
            current["last_price"] = price
        else:
            service.set_position(account_id, market, symbol, quantity, (amount + cost) / quantity, price)
            positions[symbol] = {
                "symbol": symbol,
                "shares": quantity,
                "avg_cost": (amount + cost) / quantity,
                "last_price": price,
            }
            existing += 1
        if instance_id:
            service.sync_strategy_position(
                instance_id,
                symbol,
                size=float(positions[symbol]["shares"]),
                entry_price=float(positions[symbol]["avg_cost"]),
                current_price=price,
            )
        fill_order(order, "buy", quantity, fill_price, cost)
        service.audit(account_id, "buy", {"shares": quantity, "price": fill_price, "cost": cost}, symbol, market)
        filled.append({"symbol": symbol, "side": "buy", "shares": quantity, "price": fill_price})

    service.update_account(account_id, cash=cash)
    marks = market_bars.raw_bars(
        market, day, [str(p["symbol"]) for p in positions.values()]
    )
    from backend.markets import quotes

    live = quotes.snapshot(market, [str(p["symbol"]) for p in positions.values()])
    for position in positions.values():
        symbol = str(position["symbol"])
        mark = marks.get(symbol)
        quote = live.get(symbol) or {}
        mark_price = quote.get("price")
        if mark_price is not None and float(mark_price) <= 0:
            mark_price = None
        if mark_price is None and mark is not None and mark.close == mark.close:
            mark_price = float(mark.close)
        if mark_price is not None:
            position["last_price"] = float(mark_price)
            service.set_position(
                account_id,
                market,
                symbol,
                float(position["shares"]),
                float(position["avg_cost"]),
                float(mark_price),
            )
    market_value = sum(
        float(p["shares"]) * float(p.get("last_price") or 0.0) for p in positions.values()
    )
    equity = cash + market_value
    snapshots.record(
        account_id,
        day,
        equity=equity,
        cash=cash,
        market_value=market_value,
        instance_id=instance_id,
    )
    return {"orders": filled, "cash": cash, "equity": equity}


def _submit_stored_orders(account: dict, plan: dict) -> list[dict]:
    """Create pending orders without touching cash or positions (matcher fills)."""
    instance_id = plan.get("instance_id") or account.get("instance_id") or ""
    market = account.get("market") or "cn_a"
    submitted: list[dict] = []
    for order in plan.get("orders") or []:
        symbol = str(order.get("symbol") or "")
        side = str(order.get("side") or "")
        quantity = float(order.get("shares") or 0.0)
        if not symbol or side not in ("buy", "sell") or quantity <= 0:
            continue
        intent = service.create_intent(
            instance_id=instance_id,
            account_id=account["account_id"],
            symbol=symbol,
            side=side,
            quantity=quantity,
            target_weight=order.get("target_weight"),
            source="plan",
            reason="plan",
        )
        order_id = service.create_pending_order(
            account["account_id"],
            intent_id=intent["intent_id"],
            instance_id=instance_id,
            strategy_id=plan["strategy_id"],
            market=market,
            trade_date=plan["trade_date"],
            symbol=symbol,
            side=side,
            shares=quantity,
            order_type="market",
            reason="plan",
        )
        execute(
            "UPDATE rebalance_plan_orders SET status='submitted', order_id=%s, "
            "updated_at=NOW() WHERE plan_id=%s AND seq=%s",
            (order_id, plan["plan_id"], int(order.get("seq") or 0)),
        )
        submitted.append({"order_id": order_id, "symbol": symbol, "side": side, "shares": quantity})
    return submitted


def execute_plan(plan_id: str) -> dict:
    plan = get(plan_id)
    if not plan:
        raise PlanError(f"unknown plan '{plan_id}'")
    if plan["status"] != "approved":
        raise PlanError(f"plan is {plan['status']}; approve it first")

    with transaction():
        claimed = execute_one(
            "UPDATE rebalance_plans SET status='executing', updated_at=NOW() "
            "WHERE plan_id=%s AND status='approved' RETURNING *",
            (plan_id,),
        )
        if not claimed:
            raise PlanError("plan is not approved or is already executing")
        result: dict = {
            "plan_id": plan_id,
            "orders": claimed["orders"],
            "execution_mode": claimed["execution_mode"],
            "executed": False,
        }
        account = execute_one(
            "SELECT * FROM trade_accounts WHERE account_id=%s FOR UPDATE",
            (claimed["account_id"],),
        )
        if not account:
            raise PlanError(f"unknown account '{claimed['account_id']}'")
        if account["status"] != "active":
            raise PlanError(
                f"account is {account['status']}; resume it before executing plans"
            )
        final_status = "executed"
        if claimed["execution_mode"] in ("paper", "paper_pending"):
            if claimed["execution_mode"] == "paper":
                result["step"] = _execute_stored_orders(account, claimed)
                result["executed"] = True
            else:
                result["submitted"] = _submit_stored_orders(account, claimed)
                final_status = "submitted"
        else:
            execute(
                "UPDATE rebalance_plan_orders SET status='notified', updated_at=NOW() "
                "WHERE plan_id=%s AND status='planned'",
                (plan_id,),
            )
        execute(
            "UPDATE rebalance_plans SET status=%s, updated_at=NOW() WHERE plan_id=%s",
            (final_status, plan_id),
        )
        result["plan_status"] = final_status
        activity.notify(
            claimed["strategy_id"],
            f"Plan {plan_id} executed",
            body=f"mode {claimed['execution_mode']}, {len(claimed['orders'] or [])} orders",
            account_id=claimed["account_id"],
            kind="plan",
        )
        events.emit("plan.executed", {"plan_id": plan_id, "mode": claimed["execution_mode"]})
    return result


def cancel(plan_id: str) -> dict:
    row = execute_one(
        "UPDATE rebalance_plans SET status='cancelled', updated_at=NOW() "
        "WHERE plan_id=%s AND status IN ('planned','approved') RETURNING *",
        (plan_id,),
    )
    if not row:
        plan = get(plan_id)
        if not plan:
            raise PlanError(f"unknown plan '{plan_id}'")
        raise PlanError(f"plan is {plan['status']} and cannot be cancelled")
    return get(plan_id) or {}


__all__ = [
    "MODES",
    "PlanError",
    "approve",
    "cancel",
    "create",
    "execute_plan",
    "get",
    "list_plans",
]
