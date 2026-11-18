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

import logging
from dataclasses import dataclass

from backend.core.market_db import market_query
from backend.factors.engine.universe import latest_trade_date
from backend.strategies import service as strategy_service
from backend.strategies.spec import LOT_SIZE, StrategyError
from backend.trading import service
from backend.trading.service import TradingError

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 120


@dataclass
class Bar:
    ts_code: str
    close: float
    open: float
    limit_up: bool
    limit_down: bool
    suspended: bool


def _bars(trade_date, codes: list[str]) -> dict[str, Bar]:
    if not codes:
        return {}
    # Paper fills must use the price a broker would quote, so read the raw
    # (unadjusted) columns; the adjusted series is for return research only.
    rows = market_query(
        "SELECT ts_code, COALESCE(raw_close, close) AS close, "
        "COALESCE(raw_open, open) AS open, is_limit_up, is_limit_down, is_suspended "
        "FROM public.daily_bar WHERE trade_date=%s AND ts_code = ANY(%s)",
        (trade_date, list(codes)),
    )
    out: dict[str, Bar] = {}
    for row in rows:
        out[row["ts_code"]] = Bar(
            ts_code=row["ts_code"],
            close=float(row["close"]) if row["close"] is not None else float("nan"),
            open=float(row["open"]) if row["open"] is not None else float("nan"),
            limit_up=bool(row["is_limit_up"] or 0),
            limit_down=bool(row["is_limit_down"] or 0),
            suspended=bool(row["is_suspended"] or 0),
        )
    return out


def account_snapshot(account: dict) -> dict:
    """Cash, positions and market value of an account."""
    positions = service.list_positions(account["account_id"])
    trade_date = latest_trade_date()
    codes = [p["ts_code"] for p in positions]
    bars = _bars(trade_date, codes)
    market_value = 0.0
    enriched = []
    for position in positions:
        bar = bars.get(position["ts_code"])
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
    return {
        "account": account,
        "positions": enriched,
        "market_value": market_value,
        "equity": float(account["cash"]) + market_value,
        "trade_date": trade_date,
    }


def step(account_id: str, *, trade_date=None) -> dict:
    """Re-form the portfolio once and record the resulting orders."""
    account = service.get_account(account_id)
    if not account:
        raise TradingError(f"unknown account '{account_id}'")
    if account["mode"] != "paper":
        raise TradingError("only paper accounts can be stepped")
    if account["status"] != "active":
        raise TradingError(f"account is {account['status']}")
    if not account.get("strategy_id"):
        raise TradingError("the account has no strategy attached")

    try:
        spec = strategy_service.load_spec(account["strategy_id"])
    except StrategyError as exc:
        raise TradingError(str(exc)) from exc

    day = trade_date or latest_trade_date()
    signal = strategy_service.compute_signal(spec, end=day)
    weights = signal.weights
    if weights.empty:
        raise TradingError("the strategy produced no weights")

    last_date = weights.index[-1]
    target = weights.loc[last_date]
    target = target[target > 0]

    positions = {p["ts_code"]: p for p in service.list_positions(account_id)}
    candidates = sorted(set(target.index.tolist()) | set(positions.keys()))
    bars = _bars(day, candidates)

    cash = float(account["cash"])
    max_order_value = float(account["max_order_value"])
    max_positions = int(account["max_positions"])
    slippage = spec.cost_model.slippage_bps / 10_000.0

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
        desired_shares = int(desired_value / price / LOT_SIZE) * LOT_SIZE
        quantity = position["shares"] - desired_shares
        if quantity <= 0:
            continue
        if bar and bar.suspended:
            service.audit(account_id, "order_skipped", {"reason": "suspended"}, code)
            continue
        if bar and bar.limit_down:
            service.audit(account_id, "order_skipped", {"reason": "limit down"}, code)
            continue
        affordable = int(max_order_value / price / LOT_SIZE) * LOT_SIZE
        quantity = min(quantity, affordable)
        if quantity <= 0:
            continue
        fill_price = float(price) * (1.0 - slippage)
        amount = quantity * fill_price
        cost = spec.cost_model.sell_cost(amount)
        cash += amount - cost
        remaining = position["shares"] - quantity
        if remaining > 0:
            service.set_position(
                account_id, code, remaining, position["avg_cost"], position["last_price"]
            )
        else:
            service.remove_position(account_id, code)
        holdings.pop(code, None)
        service.create_order(
            account_id,
            strategy_id=account["strategy_id"],
            trade_date=day,
            ts_code=code,
            side="sell",
            shares=quantity,
            price=fill_price,
            cost=cost,
            reason="rebalance",
        )
        service.audit(
            account_id,
            "sell",
            {"shares": quantity, "price": fill_price, "cost": cost},
            code,
        )
        orders.append({"ts_code": code, "side": "sell", "shares": quantity, "price": fill_price})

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
            p["shares"] * float(bars[p["ts_code"]].close)
            for p in holdings.values()
            if p["ts_code"] in bars and bars[p["ts_code"]].close == bars[p["ts_code"]].close
        )
        desired_value = portfolio_value * float(weight)
        desired_shares = int(desired_value / price / LOT_SIZE) * LOT_SIZE
        current = holdings.get(code)
        quantity = desired_shares - (current["shares"] if current else 0)
        if quantity <= 0:
            continue
        affordable_shares = int(max(0.0, cash - spec.cost_model.min_commission) / price / LOT_SIZE) * LOT_SIZE
        affordable_value = int(max_order_value / price / LOT_SIZE) * LOT_SIZE
        quantity = min(quantity, affordable_shares, affordable_value)
        quantity = int(quantity / LOT_SIZE) * LOT_SIZE
        if quantity <= 0:
            continue
        fill_price = float(price) * (1.0 + slippage)
        amount = quantity * fill_price
        cost = spec.cost_model.buy_cost(amount)
        cash -= amount + cost
        if current:
            new_shares = current["shares"] + quantity
            avg = (current["avg_cost"] * current["shares"] + amount + cost) / new_shares
            service.set_position(account_id, code, new_shares, avg, price)
        else:
            service.set_position(account_id, code, quantity, (amount + cost) / quantity, price)
            existing += 1
        service.create_order(
            account_id,
            strategy_id=account["strategy_id"],
            trade_date=day,
            ts_code=code,
            side="buy",
            shares=quantity,
            price=fill_price,
            cost=cost,
            reason="rebalance",
        )
        service.audit(
            account_id,
            "buy",
            {"shares": quantity, "price": fill_price, "cost": cost},
            code,
        )
        orders.append({"ts_code": code, "side": "buy", "shares": quantity, "price": fill_price})

    # Mark the remaining positions to the latest close.
    for code, position in holdings.items():
        bar = bars.get(code)
        if bar and bar.close == bar.close:
            service.set_position(account_id, code, position["shares"], position["avg_cost"], bar.close)

    service.update_account(account_id, cash=cash)
    service.audit(account_id, "rebalance", {"orders": len(orders), "equity": portfolio_value})

    return {
        "account_id": account_id,
        "trade_date": day,
        "orders": orders,
        "cash": cash,
        "positions": len(holdings),
    }


__all__ = ["LOOKBACK_DAYS", "TradingError", "account_snapshot", "step"]
