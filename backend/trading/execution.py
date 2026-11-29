"""Paper-trading execution helpers built on the shared accounting model.

Both the immediate rebalance path (`trading/runner.py`) and the plan path
(`trading/plans.py`) size, admit and fill orders through these functions, so a
multiplier, a margin rate or a short permission means the same thing wherever
the order was created.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from backend.core.db import execute_one
from backend.markets import accounting
from backend.markets import rules as trading_rules
from backend.markets.rules import RuleSet, TradingRules
from backend.trading import service

EPS = accounting.EPS


def ruleset_for(account: Mapping, symbols: Iterable[str]) -> RuleSet:
    market = account.get("market") or "cn_a"
    return trading_rules.resolve_many(market, [str(symbol) for symbol in symbols])


def book(positions: Mapping[str, Mapping]) -> tuple[dict[str, float], dict[str, float]]:
    holdings = {str(symbol): float(p["shares"]) for symbol, p in positions.items()}
    costs = {str(symbol): float(p.get("avg_cost") or 0.0) for symbol, p in positions.items()}
    return holdings, costs


def price_map(positions: Mapping[str, Mapping], bars: Mapping, live=None) -> dict[str, float]:
    prices: dict[str, float] = {}
    symbols = set(positions) | set(bars)
    for symbol in symbols:
        position = positions.get(symbol) or {}
        price = None
        quote = (live or {}).get(symbol) or {}
        if quote.get("price") is not None and float(quote["price"]) > 0:
            price = float(quote["price"])
        bar = bars.get(symbol)
        if price is None and bar is not None and bar.close == bar.close:
            price = float(bar.close)
        if price is None and position.get("last_price") is not None:
            price = float(position["last_price"])
        if price is not None and price > 0:
            prices[str(symbol)] = price
    return prices


def summarize(
    positions: Mapping[str, Mapping],
    cash: float,
    prices: Mapping[str, float],
    ruleset: RuleSet,
) -> accounting.PortfolioSummary:
    holdings, costs = book(positions)
    return accounting.summarize(holdings, costs, cash, prices, ruleset)


def apply_db_fill(
    account_id: str,
    market: str,
    symbol: str,
    *,
    delta: float,
    price: float,
    fee: float,
    rules: TradingRules,
) -> accounting.FillResult:
    row = execute_one(
        "SELECT * FROM trade_positions WHERE account_id=%s AND market=%s AND symbol=%s",
        (account_id, market, symbol),
    )
    quantity = float(row["shares"]) if row else 0.0
    cost = float(row["avg_cost"]) if row else 0.0
    fill = accounting.apply_fill(
        quantity=quantity,
        avg_cost=cost,
        delta=float(delta),
        price=float(price),
        fee=float(fee),
        rules=rules,
    )
    if abs(fill.quantity) < EPS:
        service.remove_position(account_id, market, symbol)
    else:
        service.set_position(account_id, market, symbol, fill.quantity, fill.avg_cost, float(price))
    return fill


def split_flip(current: float, desired: float) -> list[tuple[float, str]]:
    """Split a sign change into a close and an open; otherwise one delta."""
    if current > EPS and desired < -EPS:
        return [(-current, "close"), (desired, "open")]
    if current < -EPS and desired > EPS:
        return [(-current, "close"), (desired, "open")]
    delta = desired - current
    if abs(delta) < EPS:
        return []
    if abs(desired) < abs(current) and (desired == 0 or (desired > 0) == (current > 0)):
        return [(delta, "reduce")]
    if abs(current) < EPS:
        return [(delta, "open")]
    return [(delta, "add")]


def build_orders(
    *,
    target: Mapping[str, float],
    bars: Mapping,
    ruleset: RuleSet,
    positions: Mapping[str, Mapping],
    cash: float,
    prices: Mapping[str, float],
    cost_model,
    allow_short: bool,
    max_positions: int,
    max_order_value: float,
    reserved_qty: Callable[[str], float] | None = None,
    t_plus_one_locked: Mapping[str, float] | None = None,
) -> tuple[list[dict], float]:
    """Signed target weights → order rows (close/open split, guards applied)."""
    holdings, _costs = book(positions)
    summary = accounting.summarize(holdings, _costs, cash, prices, ruleset)
    equity = summary.equity
    orders: list[dict] = []
    opened = 0
    for raw_symbol in sorted(set(target.keys()) | set(holdings)):
        symbol = str(raw_symbol)
        rules = ruleset.for_symbol(symbol)
        if not rules.tradable:
            continue
        weight = float(target.get(symbol, 0.0))
        if weight < 0 and (not allow_short or not rules.shortable):
            continue
        price = prices.get(symbol)
        if not price or price <= 0:
            continue
        desired = rules.round_qty(weight * equity / (price * rules.multiplier))
        current = holdings.get(symbol, 0.0)
        if abs(desired - current) < EPS:
            continue
        if (
            abs(current) < EPS
            and len([q for q in holdings.values() if abs(q) > EPS]) + opened >= max_positions
        ):
            continue
        for delta, effect in split_flip(current, desired):
            quantity = abs(delta)
            if quantity <= 0:
                continue
            if max_order_value > 0:
                cap = rules.floor_qty(max_order_value / (price * rules.multiplier))
                quantity = min(quantity, cap)
            if quantity <= 0:
                continue
            side = "buy" if delta > 0 else "sell"
            if side == "sell" and current > EPS and effect in ("reduce", "close"):
                if reserved_qty is not None:
                    quantity = min(quantity, max(0.0, current - reserved_qty(symbol)))
                if t_plus_one_locked:
                    quantity = min(
                        quantity, max(0.0, current - float(t_plus_one_locked.get(symbol, 0.0)))
                    )
            if quantity <= 0:
                continue
            if effect == "open" and abs(current) < EPS:
                opened += 1
            orders.append(
                {
                    "market": rules.market,
                    "symbol": symbol,
                    "side": side,
                    "shares": float(quantity),
                    "price": float(price),
                    "target_weight": weight,
                    "multiplier": float(rules.multiplier),
                    "position_effect": effect,
                }
            )
    return orders, equity


def limit_blocked(rules: TradingRules, bar, side: str, price: float) -> str:
    """Why this side cannot trade on this bar, or an empty string."""
    if bar is None:
        return "no bar"
    if getattr(bar, "suspended", False):
        return "suspended"
    if side == "buy" and getattr(bar, "limit_up", False):
        return "limit up"
    if side == "sell" and getattr(bar, "limit_down", False):
        return "limit down"
    pct = rules.price_limit_pct
    if pct:
        pre_close = getattr(bar, "pre_close", None)
        if pre_close and pre_close == pre_close and pre_close > 0:
            up, down = rules.limit_prices(float(pre_close))
            if side == "buy" and up is not None and price >= up * (1.0 - 1e-6):
                return "limit up"
            if side == "sell" and down is not None and price <= down * (1.0 + 1e-6):
                return "limit down"
    return ""


def execute_orders(
    *,
    account: Mapping,
    orders: list[dict],
    bars: Mapping,
    ruleset: RuleSet,
    cost_model,
    day,
    on_filled: Callable[[dict, dict, accounting.FillResult], None] | None = None,
    on_skipped: Callable[[dict, str], None] | None = None,
    record: Callable[[dict, str, float, float, float], None] | None = None,
) -> dict:
    """Fill orders against today's bars, updating cash and positions.

    Sells run before buys. Every fill goes through ``apply_db_fill``; a buy that
    cannot be funded is scaled to what the capital covers.
    """
    account_id = account["account_id"]
    market = account.get("market") or "cn_a"
    slippage = cost_model.slippage_bps / 10_000.0
    cash = float(account["cash"])
    filled: list[dict] = []

    def positions() -> dict[str, dict]:
        return {p["symbol"]: p for p in service.list_positions(account_id)}

    def skip(order: dict, reason: str) -> None:
        if on_skipped:
            on_skipped(order, reason)
        service.audit(
            account_id,
            "order_skipped",
            {"reason": reason},
            str(order.get("symbol") or ""),
            market,
        )

    def run(order: dict) -> None:
        nonlocal cash
        symbol = str(order.get("symbol") or "")
        side = str(order.get("side") or "")
        rules = ruleset.for_symbol(symbol)
        bar = bars.get(symbol)
        if not bar or bar.close != bar.close:
            skip(order, "no price")
            return
        base_price = float(bar.close)
        price = base_price * (1.0 + slippage if side == "buy" else 1.0 - slippage)
        price = rules.round_price(price)
        reason = limit_blocked(rules, bar, side, base_price)
        if reason:
            skip(order, reason)
            return
        quantity = float(order.get("shares") or 0.0)
        if quantity <= 0:
            skip(order, "no quantity")
            return
        held = positions()
        current = float(held.get(symbol, {}).get("shares") or 0.0)
        if side == "buy" and current >= -EPS and not rules.is_margin:
            summary = summarize(held, cash, price_map(held, bars), ruleset)
            capital = summary.free_cash
            affordable = accounting.affordable_quantity(capital, price, rules, cost_model)
            quantity = min(quantity, affordable)
            if quantity <= 0:
                skip(order, "no cash")
                return
        elif side == "buy" and rules.is_margin:
            summary = summarize(held, cash, price_map(held, bars), ruleset)
            affordable = accounting.affordable_quantity(
                summary.equity - summary.margin_used, price, rules, cost_model
            )
            quantity = min(quantity, affordable)
            if quantity <= 0:
                skip(order, "insufficient margin")
                return
        elif side == "sell" and current <= EPS and not rules.shortable:
            skip(order, "short not allowed")
            return
        elif side == "buy" and current < -EPS and not rules.is_margin:
            # Covering a cash short uses the proceeds held in cash.
            cap = rules.floor_qty(max(cash, 0.0) / (price * max(rules.multiplier, EPS)))
            quantity = min(quantity, cap)
            if quantity <= 0:
                skip(order, "no cash")
                return

        notional = quantity * price * rules.multiplier
        fee = cost_model.sell_cost(notional) if side == "sell" else cost_model.buy_cost(notional)
        delta = quantity if side == "buy" else -quantity
        fill = apply_db_fill(
            account_id,
            market,
            symbol,
            delta=delta,
            price=price,
            fee=fee,
            rules=rules,
        )
        cash += fill.cash_delta
        if record:
            record(order, side, quantity, price, fee)
        if on_filled:
            on_filled(
                order, {"symbol": symbol, "side": side, "shares": quantity, "price": price}, fill
            )
        service.audit(
            account_id,
            side,
            {
                "shares": quantity,
                "price": price,
                "cost": fee,
                "effect": fill.position_effect,
            },
            symbol,
            market,
        )
        filled.append(
            {
                "symbol": symbol,
                "side": side,
                "shares": quantity,
                "price": price,
                "fee": fee,
                "effect": fill.position_effect,
            }
        )

    for order in orders:
        if str(order.get("side")) == "sell":
            run(order)
    for order in orders:
        if str(order.get("side")) != "sell":
            run(order)

    service.update_account(account_id, cash=cash)
    return {"filled": filled, "cash": cash}


__all__ = [
    "EPS",
    "apply_db_fill",
    "book",
    "build_orders",
    "execute_orders",
    "limit_blocked",
    "price_map",
    "ruleset_for",
    "split_flip",
    "summarize",
]
