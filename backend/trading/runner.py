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

from backend.markets import bars as market_bars
from backend.markets import spec as market_spec
from backend.runtime import registry as script_registry
from backend.runtime import strategy_service as python_strategy_service
from backend.strategies import service as strategy_service
from backend.strategies.spec import CostModel, StrategyError
from backend.trading import service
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


def _bars(market: str, trade_date, symbols: list[str]) -> dict[str, Bar]:
    # Paper fills must use the price a broker would quote, so this reads the raw
    # (unadjusted) series; the adjusted one is for return research only.
    raw = market_bars.raw_bars(market, trade_date, symbols)
    return {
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


def account_snapshot(account: dict) -> dict:
    """Cash, positions and market value of an account."""
    positions = service.list_positions(account["account_id"])
    account_market = account.get("market") or "cn_a"
    trade_date = market_bars.latest_bar_date(account_market)
    codes = [p["symbol"] for p in positions]
    bars = _bars(account_market, trade_date, codes)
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

    strategy_id = str(account.get("strategy_id") or "")
    python_key = strategy_id.split(":", 1)[1] if strategy_id.startswith("python:") else ""
    if python_key:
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
            spec = strategy_service.load_spec(account["strategy_id"])
        except StrategyError as exc:
            raise TradingError(str(exc)) from exc
        account_market = account.get("market") or spec.market
        day = trade_date or market_bars.latest_bar_date(account_market)
        signal = strategy_service.compute_signal(spec, end=day)
        weights = signal.weights
        cost_model = spec.cost_model

    if weights.empty:
        raise TradingError("the strategy produced no weights")

    last_date = weights.index[-1]
    target = weights.loc[last_date]
    target = target[target > 0]

    positions = {p["symbol"]: p for p in service.list_positions(account_id)}
    candidates = sorted(set(target.index.tolist()) | set(positions.keys()))
    bars = _bars(account_market, day, candidates)

    cash = float(account["cash"])
    max_order_value = float(account["max_order_value"])
    max_positions = int(account["max_positions"])
    slippage = cost_model.slippage_bps / 10_000.0
    lot = market_spec.get_market(account_market).lot_size
    fractional = market_spec.get_market(account_market).fractional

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
                position["last_price"],
            )
        else:
            service.remove_position(account_id, account_market, code)
        holdings.pop(code, None)
        service.create_order(
            account_id,
            strategy_id=account["strategy_id"],
            market=account_market,
            trade_date=day,
            symbol=code,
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
            account_market,
        )
        orders.append(
            {
                "market": account_market,
                "symbol": code,
                "side": "sell",
                "shares": quantity,
                "price": fill_price,
            }
        )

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
        affordable_shares = _round_qty(
            max(0.0, cash - cost_model.min_commission) / price, lot, fractional
        )
        affordable_value = _round_qty(max_order_value / price, lot, fractional)
        quantity = min(quantity, affordable_shares, affordable_value)
        if quantity <= 0:
            continue
        fill_price = float(price) * (1.0 + slippage)
        amount = quantity * fill_price
        cost = cost_model.buy_cost(amount)
        cash -= amount + cost
        if current:
            new_shares = current["shares"] + quantity
            avg = (current["avg_cost"] * current["shares"] + amount + cost) / new_shares
            service.set_position(account_id, account_market, code, new_shares, avg, price)
        else:
            service.set_position(
                account_id, account_market, code, quantity, (amount + cost) / quantity, price
            )
            existing += 1
        service.create_order(
            account_id,
            strategy_id=account["strategy_id"],
            market=account_market,
            trade_date=day,
            symbol=code,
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
            account_market,
        )
        orders.append(
            {
                "market": account_market,
                "symbol": code,
                "side": "buy",
                "shares": quantity,
                "price": fill_price,
            }
        )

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

    return {
        "account_id": account_id,
        "market": account_market,
        "trade_date": day,
        "orders": orders,
        "cash": cash,
        "positions": len(holdings),
    }


def _round_qty(raw: float, lot: float, fractional: bool) -> float:
    """Round a quantity to the market's trading unit."""
    if fractional:
        return round(float(raw), 6)
    lot = max(lot, 1e-9)
    return int(float(raw) / lot) * lot


__all__ = ["LOOKBACK_DAYS", "TradingError", "account_snapshot", "step"]
