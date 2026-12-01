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

from backend.backtest.engine import PortfolioState
from backend.core import activity, events
from backend.core.db import execute_one, transaction
from backend.markets import bars as market_bars
from backend.markets import spec as market_spec
from backend.runtime import registry as script_registry
from backend.runtime import strategy_service as python_strategy_service
from backend.strategies import service as strategy_service
from backend.strategies.spec import CostModel
from backend.trading import execution, reservations, service, snapshots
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


def account_feed(account: dict) -> dict | None:
    """The account's bound quote feed, else the market's global feed."""
    from backend.markets import quotes

    market = str(account.get("market") or "cn_a")
    try:
        return quotes.resolve_feed(
            market,
            str(account.get("quote_feed_id") or ""),
            broker_id=str(account.get("broker_id") or ""),
        )
    except Exception:  # noqa: BLE001 - valuation falls back to the close
        return None


def _bars_with_source(
    market: str,
    trade_date,
    symbols: list[str],
    feed: dict | None = None,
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

    live = quotes.snapshot_for(feed, list(bars)) if feed else quotes.snapshot(market, list(bars))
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


def _bars(market: str, trade_date, symbols: list[str], feed: dict | None = None) -> dict[str, Bar]:
    bars, _source, _as_of = _bars_with_source(market, trade_date, symbols, feed=feed)
    return bars


def account_snapshot(account: dict) -> dict:
    """Cash, positions and market value of an account."""
    positions = service.list_positions(account["account_id"])
    account_market = account.get("market") or "cn_a"
    trade_date = market_bars.latest_bar_date(account_market)
    codes = [p["symbol"] for p in positions]
    bars, price_source, as_of = _bars_with_source(
        account_market, trade_date, codes, feed=account_feed(account)
    )
    ruleset = execution.ruleset_for(account, codes)
    prices = execution.price_map({p["symbol"]: p for p in positions}, bars)
    summary = execution.summarize(
        {p["symbol"]: p for p in positions}, float(account["cash"]), prices, ruleset
    )
    enriched = []
    for position in positions:
        symbol = str(position["symbol"])
        rules = ruleset.for_symbol(symbol)
        price = prices.get(symbol)
        value = (
            float(position["shares"]) * float(price or 0.0) * rules.multiplier
            if not rules.is_margin
            else (float(price or 0.0) - float(position["avg_cost"]))
            * float(position["shares"])
            * rules.multiplier
        )
        enriched.append(
            {
                **position,
                "price": price,
                "market_value": value,
                "unrealized_pnl": (
                    (float(price) - float(position["avg_cost"]))
                    * float(position["shares"])
                    * rules.multiplier
                    if price
                    else 0.0
                ),
            }
        )
    realized = service.realized_pnl(account["account_id"])
    unrealized = summary.unrealized
    equity = summary.equity
    deposits = service.net_deposits(account["account_id"])
    base = float(account.get("initial_cash") or 0.0) + deposits
    return {
        "account": account,
        "positions": enriched,
        "market_value": summary.market_value,
        "margin_used": summary.margin_used,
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
    held_bars = _bars(market, day, list(positions), feed=account_feed(account))
    prices: dict[str, float] = {}
    for symbol, position in positions.items():
        bar = held_bars.get(symbol)
        price = bar.close if bar and bar.close == bar.close else position["last_price"]
        prices[symbol] = float(price or 0.0)
    ruleset = execution.ruleset_for(account, list(positions))
    summary = execution.summarize(positions, float(account["cash"]), prices, ruleset)
    return PortfolioState(
        signal_date=pd.Timestamp(day),
        pos=0,
        cash=float(account["cash"]),
        holdings={s: float(p["shares"]) for s, p in positions.items()},
        avg_cost={s: float(p.get("avg_cost") or 0.0) for s, p in positions.items()},
        prices=prices,
        portfolio_value=summary.equity,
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
    multiplier: float = 1.0,
    position_effect: str = "",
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
        multiplier=float(multiplier),
        position_effect=str(position_effect or ""),
        connection_id=str(account.get("broker_id") or ""),
        execution_environment=str(account.get("environment") or "paper"),
    )
    from backend.trading import gateway

    return gateway.record_fill(
        order_id,
        quantity=quantity,
        price=price,
        fee=cost,
        trade_date=day,
        broker_order_id=order_id,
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
        locked = service.attach_connection(locked) or locked
        return _step_locked(locked, prepared)


def _prepare_step(account: dict, trade_date=None) -> dict:
    account_id = account["account_id"]
    instance_id = account.get("instance_id") or ""
    if str(account.get("environment") or "paper") != "paper":
        raise TradingError("only internal paper accounts can be stepped")
    if not account.get("executable"):
        raise TradingError("the account's broker connection is not executable")
    if account["status"] != "active":
        raise TradingError(f"account is {account['status']}")
    if not instance_id and not account.get("strategy_id"):
        raise TradingError("the account has no strategy or instance attached")

    strategy_id = str(account.get("strategy_id") or "")
    python_key = strategy_id.split(":", 1)[1] if strategy_id.startswith("python:") else ""
    spec = None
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
    target = target[target.abs() > 1e-12]
    if target.empty:
        raise TradingError("the strategy produced no target holdings")

    candidates = sorted(set(target.index.tolist()) | set(positions.keys()))
    bars = _bars(account_market, day, candidates, feed=account_feed(account))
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
    if str(account.get("environment") or "paper") != "paper":
        raise TradingError("only internal paper accounts can be stepped")
    if not account.get("executable"):
        raise TradingError("the account's broker connection is not executable")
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
    symbols = sorted(set(target.keys()) | set(positions))
    ruleset = execution.ruleset_for(account, symbols)
    prices = execution.price_map(positions, bars)
    net_buys = service.same_day_net_buys(account_id, day)
    locked = {
        symbol: value
        for symbol, value in net_buys.items()
        if value > 0 and ruleset.for_symbol(symbol).t_plus_one
    }
    allow_short = bool(getattr(spec, "constraints", None) and spec.constraints.allow_short)
    orders, portfolio_value = execution.build_orders(
        target=target,
        bars=bars,
        ruleset=ruleset,
        positions=positions,
        cash=float(account["cash"]),
        prices=prices,
        cost_model=cost_model,
        allow_short=allow_short,
        max_positions=int(account.get("max_positions") or 20),
        max_order_value=float(account.get("max_order_value") or 0.0),
        reserved_qty=lambda symbol: reservations.reserved_qty(account_id, symbol),
        t_plus_one_locked=locked,
    )

    placed: list[dict] = []

    def record(order: dict, side: str, quantity: float, price: float, fee: float) -> None:
        placed.append(
            _place_fill(
                account,
                account_market,
                day,
                str(order["symbol"]),
                side,
                quantity,
                price,
                fee,
                float(order.get("target_weight") or 0.0),
                multiplier=float(order.get("multiplier") or 1.0),
                position_effect=str(order.get("position_effect") or ""),
            )
        )
        if instance_id:
            position = service.get_position(account_id, account_market, str(order["symbol"]))
            if position:
                service.sync_strategy_position(
                    instance_id,
                    str(order["symbol"]),
                    size=float(position["shares"]),
                    entry_price=float(position["avg_cost"]),
                    current_price=price,
                )
            else:
                service.remove_strategy_position(instance_id, str(order["symbol"]))

    result = execution.execute_orders(
        account=account,
        orders=orders,
        bars=bars,
        ruleset=ruleset,
        cost_model=cost_model,
        day=day,
        record=record,
    )
    cash = float(result["cash"])
    positions = {p["symbol"]: p for p in service.list_positions(account_id)}
    marks = execution.price_map(positions, bars)
    for symbol, position in positions.items():
        if symbol in marks:
            service.set_position(
                account_id,
                account_market,
                symbol,
                float(position["shares"]),
                float(position["avg_cost"]),
                marks[symbol],
            )
    summary = execution.summarize(positions, cash, marks, ruleset)
    snapshots.record(
        account_id,
        day,
        equity=summary.equity,
        cash=cash,
        market_value=summary.market_value,
        margin_used=summary.margin_used,
        instance_id=instance_id,
    )
    label = instance_id or account["strategy_id"]
    activity.log(
        label,
        f"paper step: {len(result['filled'])} orders, equity {summary.equity:.2f}",
        scope="paper",
        ref_id=account_id,
    )
    if result["filled"]:
        activity.notify(
            label,
            f"Paper rebalance: {len(result['filled'])} orders",
            body=f"cash {cash:.2f}, equity {summary.equity:.2f} on {day}",
            account_id=account_id,
            kind="fill",
        )
    events.emit(
        "trading.rebalanced",
        {
            "account_id": account_id,
            "strategy_id": account.get("strategy_id") or "",
            "instance_id": instance_id,
            "trade_date": str(day),
            "orders": len(result["filled"]),
            "equity": summary.equity,
        },
    )

    return {
        "account_id": account_id,
        "market": account_market,
        "trade_date": day,
        "orders": placed,
        "cash": cash,
        "positions": sum(
            1 for quantity in (p["shares"] for p in positions.values()) if abs(quantity) > 1e-9
        ),
        "equity": summary.equity,
    }


def _round_qty(raw: float, lot: float, fractional: bool) -> float:
    """Round a quantity to the market's trading unit."""
    if fractional:
        return round(float(raw), 6)
    lot = max(lot, 1e-9)
    return int(float(raw) / lot) * lot


__all__ = ["LOOKBACK_DAYS", "TradingError", "account_snapshot", "account_state", "step"]
