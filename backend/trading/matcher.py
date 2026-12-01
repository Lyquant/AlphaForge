"""Paper pending-order matcher.

Orders created by plans or manual submission sit in ``trade_orders`` with
status ``pending``. This module fills them on the first bar **after** the
order's trade date, at the open (or a limit price), with slippage, lot rules,
reservations, a participation cap on volume, and expiry.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, date, datetime, timedelta

from backend.core.db import execute_one, query, transaction
from backend.markets import accounting
from backend.markets import bars as market_bars
from backend.markets import spec as market_spec
from backend.strategies.spec import CostModel
from backend.trading import execution, reservations, service, snapshots

logger = logging.getLogger(__name__)

MAX_PENDING_DAYS = int(os.getenv("PAPER_MAX_PENDING_DAYS", "5"))
PARTICIPATION_RATE = float(os.getenv("PAPER_PARTICIPATION_RATE", "0.1"))


class MatchError(ValueError):
    pass


def pending_orders(account_id: str = "") -> list[dict]:
    if account_id:
        return query(
            "SELECT * FROM trade_orders WHERE account_id=%s "
            "AND status IN ('pending','partial') ORDER BY created_at",
            (account_id,),
        )
    return query(
        "SELECT * FROM trade_orders WHERE status IN ('pending','partial') ORDER BY created_at"
    )


def _round_qty(raw: float, lot: float, fractional: bool) -> float:
    if fractional:
        return round(float(raw), 6)
    return int(float(raw) / max(lot, 1e-9)) * lot


def _cost_model(account: dict) -> CostModel:
    instance_id = account.get("instance_id") or ""
    try:
        if instance_id:
            from backend.strategies import instances

            spec, _version = instances.resolve_spec(instance_id)
            return spec.cost_model
        if account.get("strategy_id"):
            from backend.strategies import service as strategy_service

            return strategy_service.load_spec(account["strategy_id"]).cost_model
    except Exception:  # noqa: BLE001 - fall back to the market default
        logger.debug("cost model lookup failed for %s", account.get("account_id"))
    return CostModel(**market_spec.get_market(account.get("market") or "cn_a").default_cost_model)


def pending_wait(order: dict, next_bar_date=None) -> dict:
    """Why a pending order has not filled yet, and when it might."""
    if next_bar_date is None:
        market = order.get("market") or "cn_a"
        if order.get("symbol") and order.get("trade_date"):
            try:
                nxt = market_bars.next_bar_after(market, str(order["symbol"]), order["trade_date"])
            except Exception:  # noqa: BLE001 - a missing bar must not break the list
                nxt = None
            if nxt:
                next_bar_date = str(nxt[0])
    expires_on = None
    created = order.get("created_at")
    if isinstance(created, datetime):
        expires_on = str((created + timedelta(days=MAX_PENDING_DAYS + 1)).date())
    limit_price = order.get("limit_price")
    stop_price = order.get("stop_price")
    return {
        "next_bar_date": str(next_bar_date) if next_bar_date else None,
        "expires_on": expires_on,
        "limit_price": float(limit_price) if limit_price is not None else None,
        "stop_price": float(stop_price) if stop_price is not None else None,
        "order_type": order.get("order_type") or "market",
    }


def annotate_waiting(orders: list[dict]) -> list[dict]:
    pending = [order for order in orders if order.get("status") in ("pending", "partial")]
    by_market: dict[str, list[tuple[str, date]]] = {}
    for order in pending:
        if not order.get("symbol") or not order.get("trade_date"):
            continue
        market = order.get("market") or "cn_a"
        by_market.setdefault(market, []).append((str(order["symbol"]), order["trade_date"]))
    next_bar: dict[tuple[object, str, object], date] = {}
    for market, pairs in by_market.items():
        try:
            resolved = market_bars.next_bars_after(market, pairs)
        except Exception:  # noqa: BLE001 - a missing bar must not break the list
            resolved = {}
        for (symbol, trade_date), (bar_date, _bar) in resolved.items():
            next_bar[(market, symbol, trade_date)] = bar_date
    for order in pending:
        market = order.get("market") or "cn_a"
        key = (market, str(order.get("symbol") or ""), order.get("trade_date"))
        order["waiting"] = pending_wait(order, next_bar.get(key))
    return orders


def _next_bar_map(
    orders: list[dict], market: str
) -> dict[tuple[object, str, object], tuple[date, market_bars.RawBar]]:
    by_market: dict[str, list[tuple[str, date]]] = {}
    for order in orders:
        if order.get("symbol") and order.get("trade_date"):
            order_market = order.get("market") or market
            by_market.setdefault(order_market, []).append(
                (str(order["symbol"]), order["trade_date"])
            )
    resolved_map: dict[tuple[object, str, object], tuple[date, market_bars.RawBar]] = {}
    for order_market, pairs in by_market.items():
        try:
            resolved = market_bars.next_bars_after(order_market, pairs)
        except Exception:  # noqa: BLE001 - one bad symbol must not stop matching
            resolved = {}
        for (symbol, trade_date), value in resolved.items():
            resolved_map[(order_market, symbol, trade_date)] = value
    return resolved_map


def match_account(account_id: str, *, trade_date: date | None = None) -> dict:
    """Fill every due pending order for one paper account."""
    from backend.markets import quotes

    preview = service.get_account(account_id)
    if not preview:
        raise MatchError(f"unknown account '{account_id}'")
    if str(preview.get("environment") or "paper") != "paper":
        raise MatchError("only internal paper accounts can match orders")
    if preview["status"] != "active":
        raise MatchError(f"account is {preview['status']}; resume it before matching orders")
    market_hint = preview.get("market") or "cn_a"
    preview_orders = pending_orders(account_id)
    next_bar_map = _next_bar_map(preview_orders, market_hint)
    live = quotes.snapshot_for(
        quotes.resolve_feed(
            market_hint,
            str(preview.get("quote_feed_id") or ""),
            broker_id=str(preview.get("broker_id") or ""),
        ),
        [str(p["symbol"]) for p in service.list_positions(account_id)],
    )

    with transaction():
        account = execute_one(
            "SELECT * FROM trade_accounts WHERE account_id=%s FOR UPDATE",
            (account_id,),
        )
        if not account:
            raise MatchError(f"unknown account '{account_id}'")
        account = service.attach_connection(account) or account
        if str(account.get("environment") or "paper") != "paper":
            raise MatchError("only internal paper accounts can match orders")
        if account["status"] != "active":
            raise MatchError(f"account is {account['status']}; resume it before matching orders")

        market = account.get("market") or "cn_a"
        cost_model = _cost_model(account)
        instance_id = account.get("instance_id") or ""
        positions = {p["symbol"]: p for p in service.list_positions(account_id)}
        cash = float(account["cash"])
        filled: list[dict] = []
        skipped: list[dict] = []
        expired: list[str] = []
        pending = pending_orders(account_id)
        ruleset = execution.ruleset_for(
            account,
            [str(order["symbol"]) for order in pending]
            + [str(position["symbol"]) for position in positions.values()],
        )
        missing = [
            order
            for order in pending
            if (
                order.get("market") or market,
                str(order.get("symbol") or ""),
                order.get("trade_date"),
            )
            not in next_bar_map
        ]
        if missing:
            next_bar_map.update(_next_bar_map(missing, market))
        max_positions = int(account.get("max_positions") or 20)
        max_order_value = float(account.get("max_order_value") or 0.0)
        locked_cache: dict[date, dict[str, float]] = {}

        def _locked(bar_date: date) -> dict[str, float]:
            if bar_date not in locked_cache:
                try:
                    locked_cache[bar_date] = service.same_day_net_buys(account_id, bar_date)
                except Exception:  # noqa: BLE001 - a lock lookup must not stop matching
                    locked_cache[bar_date] = {}
            return locked_cache[bar_date]

        orders_by_id = {order["order_id"]: order for order in pending}
        for order in pending:
            status = str(order["status"])
            if status not in ("pending", "partial"):
                continue
            created = order.get("created_at")
            if created and (datetime.now(UTC) - created).days > MAX_PENDING_DAYS:
                service.cancel_order(order["order_id"])
                expired.append(order["order_id"])
                continue

            next_bar = next_bar_map.get(
                (order.get("market") or market, order["symbol"], order["trade_date"])
            )
            if next_bar is None:
                skipped.append({"order_id": order["order_id"], "reason": "no next bar"})
                continue
            bar_date, bar = next_bar
            side = str(order["side"])
            symbol = str(order["symbol"])
            symbol_rules = ruleset.for_symbol(symbol)
            limit_price = order.get("limit_price")
            stop_price = order.get("stop_price")
            order_type = str(order.get("order_type") or "market")
            raw_price = bar.open if bar.open == bar.open and bar.open > 0 else bar.close
            if not (raw_price == raw_price and raw_price > 0):
                skipped.append({"order_id": order["order_id"], "reason": "no price"})
                continue
            blocked = execution.limit_blocked(symbol_rules, bar, side, float(raw_price))
            if blocked:
                skipped.append({"order_id": order["order_id"], "reason": blocked})
                continue

            if order_type == "limit" and limit_price:
                if side == "buy" and bar.low > float(limit_price):
                    skipped.append({"order_id": order["order_id"], "reason": "limit not reached"})
                    continue
                if side == "sell" and bar.high < float(limit_price):
                    skipped.append({"order_id": order["order_id"], "reason": "limit not reached"})
                    continue

            base_price = float(raw_price)
            if order_type in ("stop", "stop_limit"):
                if not stop_price:
                    skipped.append({"order_id": order["order_id"], "reason": "missing stop price"})
                    continue
                stop = float(stop_price)
                triggered = bar.high >= stop if side == "buy" else bar.low <= stop
                if not triggered:
                    continue
                base_price = max(base_price, stop) if side == "buy" else min(base_price, stop)
                if order_type == "stop_limit" and limit_price:
                    if side == "buy" and bar.low > float(limit_price):
                        skipped.append(
                            {"order_id": order["order_id"], "reason": "limit not reached"}
                        )
                        continue
                    if side == "sell" and bar.high < float(limit_price):
                        skipped.append(
                            {"order_id": order["order_id"], "reason": "limit not reached"}
                        )
                        continue

            price = base_price
            if side == "buy":
                price *= 1.0 + cost_model.slippage_bps / 10_000.0
                if limit_price and order_type in ("limit", "stop_limit"):
                    price = min(price, float(limit_price))
            else:
                price *= 1.0 - cost_model.slippage_bps / 10_000.0
                if limit_price and order_type in ("limit", "stop_limit"):
                    price = max(price, float(limit_price))
            price = symbol_rules.round_price(price)

            remaining = float(order["shares"]) - float(order.get("filled_quantity") or 0.0)
            multiplier = float(order.get("multiplier") or symbol_rules.multiplier)
            cap = bar.volume * PARTICIPATION_RATE
            quantity = min(remaining, cap) if cap > 0 else remaining
            quantity = symbol_rules.round_qty(quantity)
            if max_order_value > 0:
                value_cap = symbol_rules.floor_qty(max_order_value / (price * multiplier))
                quantity = min(quantity, value_cap)
            if quantity <= 0:
                skipped.append({"order_id": order["order_id"], "reason": "no liquidity"})
                continue

            current = positions.get(symbol)
            current_qty = float(current["shares"]) if current else 0.0
            notional = quantity * price * multiplier

            if side == "buy" and current_qty >= -accounting.EPS:
                if current is None and len(positions) >= max_positions:
                    skipped.append({"order_id": order["order_id"], "reason": "max positions"})
                    continue
                prices_now = {
                    str(key): float(value.get("last_price") or 0.0)
                    for key, value in positions.items()
                }
                summary = execution.summarize(positions, cash, prices_now, ruleset)
                capital = (
                    summary.equity - summary.margin_used
                    if symbol_rules.is_margin
                    else summary.free_cash
                )
                affordable = accounting.affordable_quantity(
                    capital, price, symbol_rules, cost_model
                )
                quantity = min(quantity, affordable)
                if quantity <= 0:
                    reason = "insufficient margin" if symbol_rules.is_margin else "no cash"
                    skipped.append({"order_id": order["order_id"], "reason": reason})
                    continue
                notional = quantity * price * multiplier
            elif side == "sell" and current_qty <= accounting.EPS:
                if not symbol_rules.shortable:
                    skipped.append({"order_id": order["order_id"], "reason": "short not allowed"})
                    continue
            elif side == "buy" and current_qty < -accounting.EPS and not symbol_rules.is_margin:
                cover_cap = symbol_rules.floor_qty(
                    max(cash, 0.0) / (price * max(multiplier, accounting.EPS))
                )
                quantity = min(quantity, cover_cap)
                if quantity <= 0:
                    skipped.append({"order_id": order["order_id"], "reason": "no cash"})
                    continue
                notional = quantity * price * multiplier
            elif side == "sell" and current_qty > 0:
                locked = (
                    max(0.0, _locked(bar_date).get(symbol, 0.0)) if symbol_rules.t_plus_one else 0.0
                )
                available = current_qty - reservations.reserved_qty(account_id, symbol) - locked
                quantity = min(quantity, max(0.0, available))
                if quantity <= 0:
                    reason = "T+1 lock" if locked > 0 else "reserved"
                    skipped.append({"order_id": order["order_id"], "reason": reason})
                    continue
                notional = quantity * price * multiplier

            fee = (
                cost_model.sell_cost(notional) if side == "sell" else cost_model.buy_cost(notional)
            )
            delta = quantity if side == "buy" else -quantity
            fill = execution.apply_db_fill(
                account_id,
                market,
                symbol,
                delta=delta,
                price=price,
                fee=fee,
                rules=symbol_rules,
            )
            cash += fill.cash_delta
            if abs(fill.quantity) < accounting.EPS:
                positions.pop(symbol, None)
            else:
                entry = positions.get(symbol) or {
                    "symbol": symbol,
                    "shares": 0.0,
                    "avg_cost": 0.0,
                }
                entry.update(
                    {
                        "shares": fill.quantity,
                        "avg_cost": fill.avg_cost,
                        "last_price": price,
                    }
                )
                positions[symbol] = entry
            if side == "buy" and current_qty >= 0:
                _locked(bar_date)[symbol] = _locked(bar_date).get(symbol, 0.0) + quantity
            elif side == "sell" and current_qty > 0:
                _locked(bar_date)[symbol] = _locked(bar_date).get(symbol, 0.0) - quantity

            from backend.trading import gateway

            gateway.record_fill(
                order["order_id"],
                quantity=quantity,
                price=price,
                fee=fee,
                trade_date=bar_date,
                broker_order_id=str(order.get("broker_order_id") or order["order_id"]),
            )
            if instance_id:
                current = positions.get(order["symbol"])
                if current:
                    service.sync_strategy_position(
                        instance_id,
                        order["symbol"],
                        size=float(current["shares"]),
                        entry_price=float(current["avg_cost"]),
                        current_price=price,
                    )
                else:
                    service.remove_strategy_position(instance_id, order["symbol"])
            service.audit(
                account_id,
                f"match_{side}",
                {"shares": quantity, "price": price, "fee": fee, "bar_date": str(bar_date)},
                order["symbol"],
                market,
            )
            filled.append(
                {
                    "order_id": order["order_id"],
                    "symbol": order["symbol"],
                    "side": side,
                    "shares": quantity,
                    "price": price,
                    "bar_date": str(bar_date),
                }
            )

        for item in skipped:
            order = orders_by_id.get(item["order_id"]) or {}
            service.audit(
                account_id,
                "match_skipped",
                item,
                str(order.get("symbol") or ""),
                str(order.get("market") or market),
            )
        for order_id in expired:
            service.audit(account_id, "match_expired", {"order_id": order_id})

        service.update_account(account_id, cash=cash)
        snapshot_date = trade_date or market_bars.latest_bar_date(market)
        marks = market_bars.raw_bars(
            market, snapshot_date, [str(p["symbol"]) for p in positions.values()]
        )
        for position in positions.values():
            symbol = str(position["symbol"])
            mark = marks.get(symbol)
            quote = live.get(symbol) or {}
            live_price = quote.get("price")
            if live_price is not None and float(live_price) <= 0:
                live_price = None
            if live_price is None and mark is not None and mark.close == mark.close:
                live_price = float(mark.close)
            if live_price is not None:
                position["last_price"] = float(live_price)
                service.set_position(
                    account_id,
                    market,
                    symbol,
                    float(position["shares"]),
                    float(position["avg_cost"]),
                    float(live_price),
                )
        final_prices = {
            str(p["symbol"]): float(p.get("last_price") or 0.0) for p in positions.values()
        }
        summary = execution.summarize(positions, cash, final_prices, ruleset)
        snapshots.record(
            account_id,
            snapshot_date,
            equity=summary.equity,
            cash=cash,
            market_value=summary.market_value,
            margin_used=summary.margin_used,
            instance_id=instance_id,
        )
        return {
            "account_id": account_id,
            "filled": filled,
            "skipped": skipped,
            "expired": expired,
            "cash": cash,
        }


def match_all() -> dict:
    accounts = query(
        "SELECT DISTINCT account_id FROM trade_orders "
        "WHERE status IN ('pending','partial') ORDER BY account_id"
    )
    results = []
    for row in accounts:
        try:
            results.append(match_account(row["account_id"]))
        except Exception as exc:  # noqa: BLE001 - one account must not stop the rest
            logger.exception("matching failed for %s", row["account_id"])
            results.append({"account_id": row["account_id"], "error": str(exc)})
    return {"accounts": results}


def submit_manual_order(
    account_id: str,
    *,
    symbol: str,
    side: str,
    shares: float,
    order_type: str = "market",
    limit_price: float | None = None,
    stop_price: float | None = None,
    reason: str = "manual",
) -> dict:
    account = service.get_account(account_id)
    if not account:
        raise MatchError(f"unknown account '{account_id}'")
    if str(account.get("environment") or "paper") != "paper":
        raise MatchError("only internal paper accounts accept manual orders")
    if account["status"] != "active":
        raise MatchError(f"account is {account['status']}; resume it before ordering")
    if side not in ("buy", "sell"):
        raise MatchError("side must be buy or sell")
    if float(shares) <= 0:
        raise MatchError("shares must be positive")
    if order_type not in ("market", "limit", "stop", "stop_limit"):
        raise MatchError("order_type must be market, limit, stop or stop_limit")
    if order_type in ("limit", "stop_limit") and not limit_price:
        raise MatchError("limit orders need a limit_price")
    if order_type in ("stop", "stop_limit") and not stop_price:
        raise MatchError("stop orders need a stop_price")
    market = account.get("market") or "cn_a"
    trade_date = market_bars.latest_bar_date(market)
    intent = service.create_intent(
        instance_id=account.get("instance_id") or "",
        account_id=account_id,
        symbol=symbol,
        side=side,
        quantity=float(shares),
        source="manual",
        order_type=order_type,
        limit_price=limit_price,
        stop_price=stop_price,
        reason=reason,
    )
    order_id = service.create_pending_order(
        account_id,
        intent_id=intent["intent_id"],
        instance_id=account.get("instance_id") or "",
        strategy_id=account.get("strategy_id") or "",
        market=market,
        trade_date=trade_date,
        symbol=symbol,
        side=side,
        shares=float(shares),
        order_type=order_type,
        limit_price=limit_price,
        stop_price=stop_price,
        reason=reason,
    )
    return service.get_order(order_id) or {}


__all__ = [
    "MAX_PENDING_DAYS",
    "PARTICIPATION_RATE",
    "MatchError",
    "annotate_waiting",
    "match_account",
    "match_all",
    "pending_orders",
    "pending_wait",
    "submit_manual_order",
]
