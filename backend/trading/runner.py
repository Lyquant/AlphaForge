"""Paper-trading runner.

One step of a paper account: read the strategy's target weights for the latest
trade date, compare them with the current positions, and place the difference
as orders. Fills happen at that day's close with the strategy's slippage and
commission model.

Guardrails (the ones that matter before any real broker is involved):
- paper mode only — a live adapter would have to be written explicitly
- the account must be active
- per-order notional is capped by ``max_order_value``
- the number of positions is capped by ``max_positions``
- every decision is written to the audit trail
"""

from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

import pandas as pd

from backend.backtest.engine import PortfolioState, affordable_quantity
from backend.core import activity, events
from backend.core.db import execute_one, transaction
from backend.markets import bars as market_bars
from backend.markets import spec as market_spec
from backend.runtime import registry as script_registry
from backend.runtime import strategy_service as python_strategy_service
from backend.strategies import service as strategy_service
from backend.strategies.spec import CostModel
from backend.trading import reservations, service, snapshots
from backend.trading.service import TradingError

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 120


@dataclass
class Bar:
    symbol: str
    close: float
    open: float
    limit_up: bool
    limit_down: bool
    suspended: bool


def _bars_with_source(
    market: str, trade_date, symbols: list[str]
) -> tuple[dict[str, Bar], str, str | None]:
    # Paper fills must use the price a broker would quote, so this reads the raw
    # (unadjusted) series; the adjusted one is for return research only.
    raw = market_bars.raw_bars(market, trade_date, symbols)
    bars = {
        symbol: Bar(
            symbol=symbol,
            close=bar.close,
            open=bar.open,
            limit_up=bar.limit_up,
            limit_down=bar.limit_down,
            suspended=bar.suspended,
        )
        for symbol, bar in raw.items()
    }
    source = "close" if bars else "stored"
    as_of = str(trade_date) if bars else None
    # A configured realtime feed turns "rebalance now" into a quote-priced
    # action; without one, the latest daily close is the fallback. Tradability
    # flags still come from the daily bar.
    from backend.markets import quotes

    live = quotes.snapshot(market, list(bars))
    quoted = False
    stamps: list[float] = []
    for symbol, quote in live.items():
        price = quote.get("price")
        bar = bars.get(symbol)
        if bar is not None and price is not None and float(price) > 0:
            bar.close = float(price)
            quoted = True
            stamp = quote.get("as_of")
            if stamp:
                with contextlib.suppress(TypeError, ValueError):
                    stamps.append(float(stamp))
    if quoted:
        source = "quote"
        if stamps:
            as_of = datetime.fromtimestamp(max(stamps), UTC).isoformat()
    return bars, source, as_of


def _bars(market: str, trade_date, symbols: list[str]) -> dict[str, Bar]:
    bars, _source, _as_of = _bars_with_source(market, trade_date, symbols)
    return bars


def account_snapshot(account: dict) -> dict:
    """Cash, positions and market value of an account."""
    positions = service.list_positions(account["account_id"])
    account_market = account.get("market") or "cn_a"
    trade_date = market_bars.latest_bar_date(account_market)
    codes = [p["symbol"] for p in positions]
    bars, price_source, as_of = _bars_with_source(account_market, trade_date, codes)
    market_value = 0.0
    enriched = []
    for position in positions:
        bar = bars.get(position["symbol"])
        price = bar.close if bar and bar.close == bar.close else position["last_price"]
        value = position["shares"] * (price or 0.0)
        market_value += value
        enriched.append(
            {
                **position,
                "price": price,
                "market_value": value,
                "unrealized_pnl": (price - position["avg_cost"]) * position["shares"]
                if price
                else 0.0,
            }
        )
    realized = service.realized_pnl(account["account_id"])
    unrealized = sum(item["unrealized_pnl"] for item in enriched)
    equity = float(account["cash"]) + market_value
    deposits = service.net_deposits(account["account_id"])
    base = float(account.get("initial_cash") or 0.0) + deposits
    return {
        "account": account,
        "positions": enriched,
        "market_value": market_value,
        "equity": equity,
        "realized_pnl": realized,
        "unrealized_pnl": unrealized,
        "total_pnl": realized + unrealized,
        "net_deposits": deposits,
        "return_pct": (equity - base) / base if base > 0 else 0.0,
        "trade_date": trade_date,
        "price_source": price_source,
        "as_of": as_of,
    }


def account_state(account: dict, day, market: str) -> PortfolioState:
    """Cash and positions as the runtime should see them."""
    positions = {p["symbol"]: p for p in service.list_positions(account["account_id"])}
    held_bars = _bars(market, day, list(positions))
    prices: dict[str, float] = {}
    for symbol, position in positions.items():
        bar = held_bars.get(symbol)
        price = bar.close if bar and bar.close == bar.close else position["last_price"]
        prices[symbol] = float(price or 0.0)
    market_value = sum(
        float(position["shares"]) * prices[symbol] for symbol, position in positions.items()
    )
    return PortfolioState(
        signal_date=pd.Timestamp(day),
        pos=0,
        cash=float(account["cash"]),
        holdings={s: float(p["shares"]) for s, p in positions.items()},
        avg_cost={s: float(p.get("avg_cost") or 0.0) for s, p in positions.items()},
        prices=prices,
        portfolio_value=float(account["cash"]) + market_value,
    )


def _place_fill(
    account: dict,
    market: str,
    day,
    code: str,
    side: str,
    quantity: float,
    price: float,
    cost: float,
    target_weight: float,
) -> dict:
    """Create intent → pending order → fill for one paper trade."""
    instance_id = account.get("instance_id") or ""
    intent = service.create_intent(
        instance_id=instance_id,
        account_id=account["account_id"],
        symbol=code,
        side=side,
        quantity=quantity,
        target_weight=target_weight,
        source="strategy",
        reason="rebalance",
    )
    order_id = service.create_pending_order(
        account["account_id"],
        intent_id=intent["intent_id"],
        instance_id=instance_id,
        strategy_id=account.get("strategy_id") or "",
        market=market,
        trade_date=day,
        symbol=code,
        side=side,
        shares=quantity,
        price=price,
        reason="rebalance",
    )
    from backend.trading.adapters import adapter_for

    return adapter_for(account).fill(
        order_id, quantity=quantity, price=price, fee=cost
    )


def step(account_id: str, *, trade_date=None) -> dict:
    """Re-form the portfolio once and record the resulting orders.

    Signal computation, bars and quotes happen outside the lock; the account
    row is locked only for the write phase. ``version`` is bumped on every
    update, so the booked cash/positions are always read fresh inside the lock.
    """
    account = service.get_account(account_id)
    if not account:
        raise TradingError(f"unknown account '{account_id}'")
    prepared = _prepare_step(account, trade_date)
    with transaction():
        locked = execute_one(
            "SELECT * FROM trade_accounts WHERE account_id=%s FOR UPDATE",
            (account_id,),
        )
        if not locked:
            raise TradingError(f"unknown account '{account_id}'")
        return _step_locked(locked, prepared)


def _prepare_step(account: dict, trade_date=None) -> dict:
    account_id = account["account_id"]
    instance_id = account.get("instance_id") or ""
    if account["mode"] != "paper":
        raise TradingError("only paper accounts can be stepped")
    if account["status"] != "active":
        raise TradingError(f"account is {account['status']}")
    if not instance_id and not account.get("strategy_id"):
        raise TradingError("the account has no strategy or instance attached")

    strategy_id = str(account.get("strategy_id") or "")
    python_key = strategy_id.split(":", 1)[1] if strategy_id.startswith("python:") else ""
    spec = None
    if not instance_id and python_key:
        script = script_registry.get_script(python_key)
        if script is None or script.get("kind") != "strategy":
            raise TradingError(f"unknown Python strategy '{python_key}'")
        if script.get("status") != "active":
            raise TradingError(f"Python strategy '{python_key}' is not active")
        meta = script.get("meta") or {}
        account_market = account.get("market") or meta.get("market") or "cn_a"
        day = trade_date or market_bars.latest_bar_date(account_market)
        try:
            weights = python_strategy_service.latest_weights(script, end=day)
        except Exception as exc:
            raise TradingError(f"Python strategy failed: {exc}") from exc
        cost_model = CostModel(**market_spec.get_market(account_market).default_cost_model)
    else:
        try:
            if instance_id:
                from backend.strategies import instances

                spec, _version = instances.resolve_spec(instance_id)
            else:
                spec = strategy_service.load_spec(account["strategy_id"])
        except Exception as exc:
            raise TradingError(str(exc)) from exc

        account_market = account.get("market") or spec.market
        if account.get("market") and account["market"] != spec.market:
            raise TradingError(
                f"account market '{account['market']}' does not match the strategy market "
                f"'{spec.market}'"
            )
        day = trade_date or market_bars.latest_bar_date(account_market)
        if spec.engine == "code":
            state = account_state(account, day, account_market)
            signal = strategy_service.compute_signal(spec, end=day, state=state)
        else:
            signal = strategy_service.compute_signal(spec, end=day)
        weights = signal.weights
        cost_model = spec.cost_model

    positions = {p["symbol"]: p for p in service.list_positions(account_id)}
    if weights.empty:
        raise TradingError("the strategy produced no weights")

    last_date = weights.index[-1]
    target = weights.loc[last_date]
    target = target[target > 0]
    if target.empty:
        raise TradingError("the strategy produced no target holdings")

    candidates = sorted(set(target.index.tolist()) | set(positions.keys()))
    bars = _bars(account_market, day, candidates)
    # A target without a bar today (suspended/delisted) is skipped by the buy
    # loop; a completely empty book is a no-op rather than a failed step.
    return {
        "spec": spec,
        "cost_model": cost_model,
        "market": account_market,
        "day": day,
        "target": target,
        "bars": bars,
        "version": int(account.get("version") or 0),
    }


def _step_locked(account: dict, prepared: dict) -> dict:
    account_id = account["account_id"]
    instance_id = account.get("instance_id") or ""
    if account["mode"] != "paper":
        raise TradingError("only paper accounts can be stepped")
    if account["status"] != "active":
        raise TradingError(f"account is {account['status']}")
    if prepared.get("version") != int(account.get("version") or 0):
        service.audit(
            account["account_id"],
            "step_rebased",
            {"from": prepared.get("version"), "to": int(account.get("version") or 0)},
        )
    spec = prepared["spec"]
    cost_model = prepared["cost_model"]
    account_market = prepared["market"]
    day = prepared["day"]
    target = prepared["target"]
    bars = prepared["bars"]
    positions = {p["symbol"]: p for p in service.list_positions(account_id)}

    cash = float(account["cash"])
    max_order_value = float(account["max_order_value"])
    max_positions = int(account["max_positions"])
    slippage = cost_model.slippage_bps / 10_000.0
    rules = market_spec.get_market(account_market)
    lot = rules.lot_size
    fractional = rules.fractional
    net_buys_today = (
        service.same_day_net_buys(account_id, day) if rules.t_plus_one else {}
    )

    portfolio_value = cash
    for code, position in positions.items():
        bar = bars.get(code)
        price = bar.close if bar and bar.close == bar.close else position["last_price"]
        if price:
            portfolio_value += position["shares"] * float(price)

    orders: list[dict] = []
    holdings = dict(positions)

    # Sells first.
    for code, position in list(holdings.items()):
        weight = float(target.get(code, 0.0))
        price = position["last_price"]
        bar = bars.get(code)
        if bar and bar.close == bar.close:
            price = bar.close
        if not price:
            continue
        desired_value = portfolio_value * weight
        desired_shares = _round_qty(desired_value / price, lot, fractional)
        quantity = position["shares"] - desired_shares
        reserved = reservations.reserved_qty(account_id, code)
        if reserved > 0:
            quantity = min(quantity, max(0.0, float(position["shares"]) - reserved))
        if rules.t_plus_one:
            locked = max(0.0, net_buys_today.get(code, 0.0))
            quantity = min(quantity, max(0.0, float(position["shares"]) - locked))
        if quantity <= 0:
            continue
        if bar and bar.suspended:
            service.audit(account_id, "order_skipped", {"reason": "suspended"}, code)
            continue
        if bar and bar.limit_down:
            service.audit(account_id, "order_skipped", {"reason": "limit down"}, code)
            continue
        affordable = _round_qty(max_order_value / price, lot, fractional)
        quantity = min(quantity, affordable)
        if quantity <= 0:
            continue
        fill_price = float(price) * (1.0 - slippage)
        amount = quantity * fill_price
        cost = cost_model.sell_cost(amount)
        cash += amount - cost
        remaining = position["shares"] - quantity
        if remaining > 0:
            service.set_position(
                account_id,
                account_market,
                code,
                remaining,
                position["avg_cost"],
                fill_price,
            )
            position["shares"] = remaining
            position["last_price"] = fill_price
            holdings[code] = position
        else:
            service.remove_position(account_id, account_market, code)
            holdings.pop(code, None)
        order = _place_fill(
            account, account_market, day, code, "sell", quantity, fill_price, cost, 0.0
        )
        if remaining > 0:
            service.sync_strategy_position(
                account.get("instance_id") or "",
                code,
                size=remaining,
                entry_price=position["avg_cost"],
                current_price=fill_price,
            )
        else:
            service.remove_strategy_position(account.get("instance_id") or "", code)
        service.audit(
            account_id,
            "sell",
            {"shares": quantity, "price": fill_price, "cost": cost},
            code,
            account_market,
        )
        orders.append(order)

    # Buys, largest target first, within the position cap.
    existing = len(holdings)
    ordered = sorted(target.items(), key=lambda item: float(item[1]), reverse=True)
    for code, weight in ordered:
        if existing >= max_positions and code not in holdings:
            break
        bar = bars.get(code)
        if not bar or bar.close != bar.close:
            continue
        if bar.suspended:
            service.audit(account_id, "order_skipped", {"reason": "suspended"}, code)
            continue
        if bar.limit_up:
            service.audit(account_id, "order_skipped", {"reason": "limit up"}, code)
            continue
        price = bar.close
        portfolio_value = cash + sum(
            p["shares"] * float(bars[p["symbol"]].close)
            for p in holdings.values()
            if p["symbol"] in bars and bars[p["symbol"]].close == bars[p["symbol"]].close
        )
        desired_value = portfolio_value * float(weight)
        desired_shares = _round_qty(desired_value / price, lot, fractional)
        current = holdings.get(code)
        quantity = desired_shares - (current["shares"] if current else 0)
        if quantity <= 0:
            continue
        fill_price = float(price) * (1.0 + slippage)
        affordable_shares = affordable_quantity(
            cash, fill_price, lot, fractional, cost_model
        )
        affordable_value = _round_qty(max_order_value / fill_price, lot, fractional)
        quantity = min(quantity, affordable_shares, affordable_value)
        if quantity <= 0:
            continue
        amount = quantity * fill_price
        cost = cost_model.buy_cost(amount)
        cash -= amount + cost
        if current:
            new_shares = current["shares"] + quantity
            avg = (current["avg_cost"] * current["shares"] + amount + cost) / new_shares
            service.set_position(account_id, account_market, code, new_shares, avg, price)
            current["shares"] = new_shares
            current["avg_cost"] = avg
            current["last_price"] = price
            holdings[code] = current
        else:
            avg = (amount + cost) / quantity
            service.set_position(account_id, account_market, code, quantity, avg, price)
            holdings[code] = {
                "symbol": code,
                "shares": quantity,
                "avg_cost": avg,
                "last_price": price,
            }
            existing += 1
        order = _place_fill(
            account, account_market, day, code, "buy", quantity, fill_price, cost, float(weight)
        )
        if account.get("instance_id"):
            service.sync_strategy_position(
                account["instance_id"],
                code,
                size=float(holdings[code]["shares"]),
                entry_price=float(holdings[code]["avg_cost"]),
                current_price=price,
            )
        service.audit(
            account_id,
            "buy",
            {"shares": quantity, "price": fill_price, "cost": cost},
            code,
            account_market,
        )
        orders.append(order)

    # Mark the remaining positions to the latest close.
    for code, position in holdings.items():
        bar = bars.get(code)
        if bar and bar.close == bar.close:
            service.set_position(
                account_id,
                account_market,
                code,
                position["shares"],
                position["avg_cost"],
                bar.close,
            )

    service.update_account(account_id, cash=cash)
    service.audit(
        account_id,
        "rebalance",
        {"orders": len(orders), "equity": portfolio_value},
        market=account_market,
    )

    final_positions = service.list_positions(account_id)
    market_value = sum(
        float(position["shares"]) * float(position.get("last_price") or 0.0)
        for position in final_positions
    )
    equity = cash + market_value
    snapshots.record(
        account_id,
        day,
        equity=equity,
        cash=cash,
        market_value=market_value,
        instance_id=account.get("instance_id") or "",
    )
    label = account.get("instance_id") or account["strategy_id"]
    activity.log(
        label,
        f"paper step: {len(orders)} orders, equity {equity:.2f}",
        scope="paper",
        ref_id=account_id,
    )
    if orders:
        activity.notify(
            label,
            f"Paper rebalance: {len(orders)} orders",
            body=f"cash {cash:.2f}, equity {equity:.2f} on {day}",
            account_id=account_id,
            kind="fill",
        )
    events.emit(
        "trading.rebalanced",
        {
            "account_id": account_id,
            "strategy_id": account.get("strategy_id") or "",
            "instance_id": account.get("instance_id") or "",
            "trade_date": str(day),
            "orders": len(orders),
            "equity": equity,
        },
    )

    return {
        "account_id": account_id,
        "market": account_market,
        "trade_date": day,
        "orders": orders,
        "cash": cash,
        "positions": len(holdings),
        "equity": equity,
    }


def _round_qty(raw: float, lot: float, fractional: bool) -> float:
    """Round a quantity to the market's trading unit."""
    if fractional:
        return round(float(raw), 6)
    lot = max(lot, 1e-9)
    return int(float(raw) / lot) * lot


__all__ = ["LOOKBACK_DAYS", "TradingError", "account_snapshot", "account_state", "step"]
