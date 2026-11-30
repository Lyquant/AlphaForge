"""Daily backtest simulation.

The portfolio is re-formed on the strategy's rebalance dates: the signal is
read at the close of the rebalance day and the orders are executed at the open
of the next trading day. A-share realities are enforced while executing:
lots of 100, T+1 (positions bought today are not sold today), ±10% price
limits, suspensions, commission, stamp duty and slippage.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from backend.backtest.metrics import compute_metrics, drawdown_series
from backend.factors.engine.panel import Panel
from backend.markets import accounting
from backend.markets import rules as trading_rules
from backend.markets import spec as market_spec
from backend.markets.calendar import bar_label, session_index
from backend.markets.rules import RuleSet, TradingRules
from backend.strategies import signals
from backend.strategies.spec import StrategyError, StrategySpec

logger = logging.getLogger(__name__)

PARTICIPATION_RATE = float(os.getenv("BACKTEST_PARTICIPATION_RATE", "0.1"))
# An order that cannot fill (suspended, at the limit, out of liquidity) stays
# pending for this many further bars, the same way the paper matcher retries.
PENDING_DAYS = int(os.getenv("BACKTEST_PENDING_DAYS", os.getenv("PAPER_MAX_PENDING_DAYS", "5")))
# A holding whose symbol has produced no bar for this many sessions is called
# out in the run warnings instead of being silently valued at a stale close.
STALE_WARN_BARS = int(os.getenv("BACKTEST_STALE_BARS", "20"))
MARGIN_CALL_LIQUIDATION = os.getenv("MARGIN_CALL_LIQUIDATION", "true").strip().lower() not in (
    "0",
    "false",
    "no",
)
# Panels are float32 and limit prices are rounded to fen before scaling, so an
# open "at" the limit is compared with a relative tolerance.
LIMIT_EPS = 1e-6


@dataclass
class BacktestResult:
    """The outcome of one simulation."""

    equity: pd.DataFrame
    trades: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    targets: pd.DataFrame = field(default_factory=pd.DataFrame)
    warnings: list[str] = field(default_factory=list)


@dataclass
class PortfolioState:
    """Portfolio snapshot handed to a code strategy at a decision date."""

    signal_date: pd.Timestamp
    pos: int
    cash: float
    holdings: dict[str, float]
    avg_cost: dict[str, float]
    prices: dict[str, float]
    portfolio_value: float


@dataclass
class TargetDecision:
    """Target weights returned by a code strategy."""

    weights: pd.Series
    reasons: dict[str, str] = field(default_factory=dict)


def _benchmark_from_series(close: pd.Series, initial_cash: float) -> pd.Series | None:
    series = close.dropna()
    if series.empty:
        return None
    return series / float(series.iloc[0]) * float(initial_cash)


def _field(panel: Panel, name: str) -> pd.DataFrame | None:
    return panel.fields.get(name)


def _finite(value) -> bool:
    return value is not None and value == value and np.isfinite(value)


def _benchmark(close: pd.DataFrame, initial_cash: float) -> pd.Series:
    """Equal-weight universe index over the panel's dates."""
    returns = close.pct_change()
    daily = returns.mean(axis=1).fillna(0.0)
    return (1.0 + daily).cumprod() * initial_cash


def _round_qty(raw: float, lot: float, fractional: bool) -> float:
    if fractional:
        return round(float(raw), 6)
    lot = max(lot, 1e-9)
    return int(float(raw) / lot) * lot


def _floor_qty(raw: float, lot: float, fractional: bool) -> float:
    """Round down so a cost-checked quantity can never exceed the cap."""
    if fractional:
        return math.floor(float(raw) * 1_000_000) / 1_000_000
    lot = max(lot, 1e-9)
    return int(float(raw) / lot) * lot


def affordable_quantity(
    cash: float,
    price: float,
    lot: float,
    fractional: bool,
    cost_model,
) -> float:
    """Legacy shim; new callers use ``accounting.affordable_quantity``."""
    rules = TradingRules(market="", symbol="", lot_size=float(lot), fractional=bool(fractional))
    return accounting.affordable_quantity(cash, price, rules, cost_model)


def simulate(
    spec: StrategySpec,
    panel: Panel,
    weights: pd.DataFrame | None = None,
    *,
    initial_cash: float = 1_000_000.0,
    target_provider=None,
    decision_dates: dict[pd.Timestamp, list[str]] | set[pd.Timestamp] | None = None,
    benchmark_close: pd.Series | None = None,
    delist_dates: dict[str, object] | None = None,
    rules: RuleSet | None = None,
    should_stop=None,
    progress_callback=None,
) -> BacktestResult:
    """Replay the strategy over the panel and return equity, trades and metrics.

    Expression strategies pass ``weights``. Code strategies pass
    ``target_provider`` plus ``decision_dates``; the provider sees real
    holdings and returns target weights for the next open.

    ``delist_dates`` maps a symbol to the day its venue stopped trading it; a
    position still open after that day is closed at its last close instead of
    being carried at a stale price forever.
    """
    if target_provider is None and weights is None:
        raise StrategyError("simulate() needs either weights or a target provider")
    weights_frame = weights if weights is not None else pd.DataFrame()
    open_px = _field(panel, "open")
    if open_px is None:
        logger.warning(
            "panel for %s has no open field; fills fall back to the close and are no "
            "longer an opening-auction price",
            panel.market,
        )
        open_px = panel.close()
    close_px = panel.close()
    # Marks carry the last traded close forward. A symbol that is missing a bar
    # on a date the panel has (another venue's holiday, a stale feed) must not
    # be valued at zero: that turns a flat position into a -100% day and feeds
    # a broken portfolio value into the next rebalance.
    marks = close_px.ffill()
    limit_up = _field(panel, "is_limit_up")
    limit_down = _field(panel, "is_limit_down")
    limit_up_px = _field(panel, "limit_up_price")
    limit_down_px = _field(panel, "limit_down_price")
    factor = _field(panel, "factor")
    suspended = _field(panel, "is_suspended")
    volume = _field(panel, "volume")

    index = panel.index
    analysis_start = panel.analysis_start
    analysis_end = panel.analysis_end
    # PENDING_DAYS is expressed in trading days; on an intraday panel one day
    # is several bars, so an order keeps retrying for the same wall-clock span.
    daily_bars = max(1, market_spec.periods_per_year(panel.market, "1d"))
    periods_per_year = market_spec.periods_per_year(panel.market, panel.interval)
    pending_limit = max(
        1,
        PENDING_DAYS * max(1, round(periods_per_year / daily_bars)),
    )
    rebalance = (
        signals.rebalance_dates(
            index,
            spec.rebalance,
            start=analysis_start,
            market=panel.market,
            interval=panel.interval,
        )
        if target_provider is None
        else set()
    )
    slip = spec.cost_model.slippage_bps / 10_000.0

    cash = float(initial_cash)
    ruleset = rules or trading_rules.pure_ruleset(panel.market, list(panel.columns))
    allow_short = bool(spec.constraints.allow_short)
    holdings: dict[str, float] = {}
    avg_cost: dict[str, float] = {}
    delist_map = {str(code): pd.Timestamp(value) for code, value in (delist_dates or {}).items()}
    delisted: set[str] = set()
    # Shares bought on the current trading day, for T+1 markets. On a daily
    # panel this never binds; on an intraday panel it stops a same-day sell.
    t1_state: dict = {"day": None, "qty": {}}

    rows: list[dict] = []
    trades: list[dict] = []
    target_rows: list[tuple[pd.Timestamp, pd.Series]] = []
    warnings: list[str] = []
    # An order that could not fill stays pending and is retried on the next
    # bars, so a suspended or limit-locked name is not silently dropped.
    pending: dict[str, float] | None = None
    pending_reasons: dict[str, str] = {}
    pending_bars = 0
    margin_calls = 0

    def summary_at(at: pd.Timestamp) -> accounting.PortfolioSummary:
        return accounting.summarize(holdings, avg_cost, cash, _row(marks, at), ruleset)

    def run_orders(
        targets: dict[str, float],
        stamp: pd.Timestamp,
        previous: pd.Timestamp,
        *,
        scope: set[str] | None = None,
        reasons: dict[str, str] | None = None,
    ) -> float:
        nonlocal cash
        cash, moved = _execute(
            spec=spec,
            stamp=stamp,
            targets=targets,
            open_px=open_px,
            limit_up=limit_up,
            limit_down=limit_down,
            limit_up_px=limit_up_px,
            limit_down_px=limit_down_px,
            factor=factor,
            suspended=suspended,
            volume=volume,
            cash=cash,
            holdings=holdings,
            avg_cost=avg_cost,
            trades=trades,
            ruleset=ruleset,
            allow_short=allow_short,
            reasons=reasons if reasons is not None else pending_reasons,
            mark_prices=_row(marks, previous),
            delisted=delisted,
            scope=scope,
            market=panel.market,
            interval=panel.interval,
            t1_state=t1_state,
        )
        return moved

    for pos, stamp in enumerate(index):
        if stamp < analysis_start or stamp > analysis_end:
            continue
        if should_stop is not None and should_stop():
            raise StrategyError("backtest cancelled")
        if progress_callback is not None and pos % 20 == 0:
            progress_callback(pos, len(index))

        turnover_today = 0.0
        if pos > 0:
            previous = index[pos - 1]
            # Margin call: close the largest margin exposures at this open
            # until equity covers maintenance again.
            if MARGIN_CALL_LIQUIDATION and holdings:
                call = summary_at(previous)
                if call.margin_call:
                    margin_calls += 1
                    warnings.append(
                        f"margin call on {stamp.date()}: equity {call.equity:,.2f} "
                        f"below maintenance margin {call.maintenance_margin:,.2f}"
                    )
                    priced = _row(marks, previous)
                    queue = [code for code in holdings if ruleset.for_symbol(code).is_margin]
                    queue.sort(
                        key=lambda code: abs(
                            float(holdings.get(code, 0.0))
                            * float(priced.get(code, 0.0))
                            * ruleset.for_symbol(code).multiplier
                        ),
                        reverse=True,
                    )
                    for code in queue:
                        if abs(holdings.get(code, 0.0)) < accounting.EPS:
                            continue
                        turnover_today += run_orders(
                            {code: 0.0},
                            stamp,
                            previous,
                            scope={code},
                            reasons={code: "margin call"},
                        )
                        if not summary_at(previous).margin_call:
                            break

            signal_date = previous
            target_weights = None
            reasons = None
            if target_provider is not None:
                if decision_dates and signal_date in decision_dates:
                    callbacks = (
                        list(decision_dates[signal_date])
                        if isinstance(decision_dates, dict)
                        else []
                    )
                    # Marks are carried forward: a holding whose venue is shut
                    # (or whose feed is stale) is still worth its last close.
                    closes = _row(marks, signal_date)
                    prices = {code: float(closes.get(code, np.nan)) for code in holdings}
                    state = PortfolioState(
                        signal_date=signal_date,
                        pos=pos - 1,
                        cash=cash,
                        holdings=dict(holdings),
                        avg_cost=dict(avg_cost),
                        prices=prices,
                        portfolio_value=summary_at(signal_date).equity,
                    )
                    decision = target_provider(state, callbacks)
                    target_weights = decision.weights
                    reasons = decision.reasons
                    target_rows.append((signal_date, target_weights))
            elif signal_date in rebalance and signal_date in weights_frame.index:
                target_weights = weights_frame.loc[signal_date]
            if target_weights is not None:
                pending = _plan_targets(
                    weights=target_weights,
                    prices=_row(open_px, stamp),
                    marks=marks,
                    signal_date=signal_date,
                    holdings=holdings,
                    avg_cost=avg_cost,
                    cash=cash,
                    trades=trades,
                    stamp=stamp,
                    ruleset=ruleset,
                    allow_short=allow_short,
                    delisted=delisted,
                    factor=factor,
                )
                pending_reasons = reasons or {}
                pending_bars = 0
            if pending is not None and pending_bars <= pending_limit:
                turnover_today += run_orders(pending, stamp, previous)
                pending_bars += 1
                if pending_bars > pending_limit:
                    pending = None

        # A delisting is not a missing bar: the venue has said the instrument
        # will not trade again, so the position is closed at its last close
        # instead of being carried at a stale price to the end of the run.
        for code in list(holdings):
            delist_date = delist_map.get(code)
            if delist_date is None or stamp <= delist_date:
                continue
            price = _at(marks, stamp, code)
            if not _finite(price):
                continue
            rules_for_code = ruleset.for_symbol(code)
            factor_value = _factor_at(factor, stamp, code)
            price = rules_for_code.round_price(price, factor_value)
            quantity = float(holdings.get(code, 0.0))
            notional = abs(quantity) * price * rules_for_code.multiplier
            fee = spec.cost_model.sell_cost(notional)
            fill = accounting.apply_fill(
                quantity=quantity,
                avg_cost=avg_cost.get(code, 0.0),
                delta=-quantity,
                price=price,
                fee=fee,
                rules=rules_for_code,
            )
            cash += fill.cash_delta
            holdings.pop(code, None)
            avg_cost.pop(code, None)
            trades.append(
                _trade(
                    stamp,
                    code,
                    "buy" if quantity < 0 else "sell",
                    abs(quantity),
                    price,
                    fee,
                    "filled",
                    "delisted",
                    pnl=fill.realized_pnl,
                    multiplier=rules_for_code.multiplier,
                    position_effect=fill.position_effect,
                )
            )
            delisted.add(code)
            if pending is not None:
                pending.pop(code, None)
            warnings.append(
                f"{code} delisted on {delist_date.date()}; the position was closed "
                f"at its last close {price:.4f}"
            )

        if spec.cost_model.borrow_bps or spec.cost_model.financing_bps:
            short_notional = 0.0
            for code, quantity in holdings.items():
                if quantity >= 0:
                    continue
                price = _at(marks, stamp, code)
                if _finite(price):
                    short_notional += (
                        -quantity * float(price) * ruleset.for_symbol(code).multiplier
                    )
            summary_pre = summary_at(stamp)
            cash -= (
                short_notional * spec.cost_model.borrow_bps
                + summary_pre.margin_used * spec.cost_model.financing_bps
            ) / 10_000.0 / max(periods_per_year, 1)

        summary = summary_at(stamp)
        rows.append(
            {
                "trade_date": stamp,
                "equity": summary.equity,
                "cash": cash,
                "position_value": summary.position_value,
                "unrealized": summary.unrealized,
                "margin_used": summary.margin_used,
                "gross_exposure": summary.gross_exposure,
                "turnover": turnover_today,
                "holdings": sum(
                    1 for quantity in holdings.values() if abs(quantity) > accounting.EPS
                ),
            }
        )

    equity_frame = pd.DataFrame(rows).set_index("trade_date") if rows else pd.DataFrame()
    targets_frame = (
        pd.DataFrame({stamp: series for stamp, series in target_rows}).T
        if target_rows
        else pd.DataFrame()
    )
    if equity_frame.empty:
        return BacktestResult(
            equity=equity_frame,
            trades=trades,
            metrics={},
            targets=targets_frame,
            warnings=warnings,
        )

    # A holding with no bar for a long stretch is still valued at its last
    # close (there is nothing better to mark it with); say so rather than
    # letting a suspended or broken feed look like a flat, healthy position.
    for code in holdings:
        if code not in close_px.columns:
            continue
        seen = close_px[code].loc[analysis_start:analysis_end].dropna()
        if seen.empty:
            continue
        stale = int((equity_frame.index > seen.index[-1]).sum())
        if stale >= STALE_WARN_BARS:
            warnings.append(
                f"{code} has no bar since {seen.index[-1].date()} ({stale} sessions); "
                "it is valued at its last close"
            )

    equity_frame["drawdown"] = drawdown_series(equity_frame["equity"])
    if benchmark_close is not None:
        benchmark = _benchmark_from_series(
            benchmark_close.loc[analysis_start:analysis_end], float(initial_cash)
        )
    else:
        benchmark = None
    if benchmark is None:
        benchmark = _benchmark(close_px.loc[analysis_start:analysis_end], float(initial_cash))
    equity_frame["benchmark"] = benchmark.reindex(equity_frame.index).ffill().fillna(initial_cash)

    # Annualise over the span the equity curve actually covers. The requested
    # window can be longer than the stored data (a delisted universe, a feed
    # that stops early); using it would understate CAGR and Calmar.
    years = max(
        (equity_frame.index[-1] - equity_frame.index[0]).days / 365.25,
        1 / 365.25,
    )
    metrics = compute_metrics(
        equity_frame["equity"],
        equity_frame["benchmark"],
        trades,
        initial_cash=float(initial_cash),
        years=years,
        turnover=float(equity_frame["turnover"].sum()),
        avg_holdings=float(equity_frame["holdings"].mean()),
        periods_per_year=market_spec.periods_per_year(panel.market, panel.interval),
    )
    return BacktestResult(
        equity=equity_frame,
        trades=trades,
        metrics=metrics,
        targets=targets_frame,
        warnings=warnings,
    )


def _at(frame: pd.DataFrame | None, stamp: pd.Timestamp, code: str) -> float:
    """One cell of an optional panel, NaN when the frame or symbol is absent."""
    if frame is None or stamp not in frame.index or code not in frame.columns:
        return float("nan")
    return float(frame.at[stamp, code])


def _flag(frame: pd.DataFrame | None, stamp: pd.Timestamp, code: str) -> bool:
    value = _at(frame, stamp, code)
    return _finite(value) and value > 0


def _adjusted_limit(
    limit_px: pd.DataFrame | None, factor: pd.DataFrame | None, stamp: pd.Timestamp, code: str
) -> float:
    """The day's limit price in the panel's adjusted units.

    Bars are back-adjusted (``open = raw_open × factor``) while the stored
    limit price is raw, so the two are only comparable after scaling.
    """
    base = _at(limit_px, stamp, code)
    scale = _at(factor, stamp, code)
    if not _finite(base) or not _finite(scale) or scale <= 0:
        return float("nan")
    return base * scale


def _factor_at(factor: pd.DataFrame | None, stamp: pd.Timestamp, code: str) -> float:
    value = _at(factor, stamp, code)
    return value if _finite(value) and value > 0 else 1.0


def _row(frame: pd.DataFrame | None, stamp: pd.Timestamp) -> pd.Series:
    if frame is None or stamp not in frame.index:
        return pd.Series(dtype=float)
    return frame.loc[stamp]


def _plan_targets(
    *,
    weights: pd.Series,
    prices: pd.Series,
    marks: pd.DataFrame,
    signal_date: pd.Timestamp,
    holdings: dict[str, float],
    avg_cost: dict[str, float],
    cash: float,
    trades: list[dict],
    stamp: pd.Timestamp,
    ruleset: RuleSet,
    allow_short: bool,
    delisted: set[str],
    factor: pd.DataFrame | None = None,
) -> dict[str, float]:
    """Signed target quantities for the next open, fixed until the next decision.

    Orders keep their size across retries, the way the paper matcher keeps an
    order until it fills or expires. A name with no open is sized from its last
    close so it can still be attempted on a later bar. Negative targets are
    only produced when the strategy allows shorts and the instrument is
    shortable; absent names are exited by ``_execute`` (desired 0).
    """
    closes = _row(marks, signal_date)
    equity = accounting.summarize(holdings, avg_cost, cash, closes, ruleset).equity
    if equity <= 0:
        return {}

    target: dict[str, float] = {}
    for raw_code, weight in weights.items():
        code = str(raw_code)
        if code in delisted:
            continue
        rules = ruleset.for_symbol(code)
        if not rules.tradable:
            trades.append(_trade(stamp, code, "buy", 0, np.nan, 0.0, "skipped", "not tradable"))
            continue
        value = float(weight) if _finite(weight) else 0.0
        if abs(value) < accounting.EPS:
            continue
        side = "buy" if value > 0 else "sell"
        if value < 0 and (not allow_short or not rules.shortable):
            trades.append(_trade(stamp, code, side, 0, np.nan, 0.0, "skipped", "short not allowed"))
            continue
        price = prices.get(code, np.nan)
        if not _finite(price) or float(price) <= 0:
            price = closes.get(code, np.nan)
        if not _finite(price) or float(price) <= 0:
            trades.append(_trade(stamp, code, side, 0, np.nan, 0.0, "skipped", "no price"))
            continue
        quantity = rules.round_adjusted_qty(
            value * equity / (float(price) * rules.multiplier),
            _factor_at(factor, stamp, code),
        )
        if abs(quantity) < accounting.EPS:
            trades.append(_trade(stamp, code, side, 0, price, 0.0, "skipped", "below one lot"))
            continue
        target[code] = quantity
    return target


def _execute(
    *,
    spec: StrategySpec,
    stamp: pd.Timestamp,
    targets: dict[str, float],
    open_px: pd.DataFrame,
    limit_up: pd.DataFrame | None,
    limit_down: pd.DataFrame | None,
    limit_up_px: pd.DataFrame | None = None,
    limit_down_px: pd.DataFrame | None = None,
    factor: pd.DataFrame | None = None,
    suspended: pd.DataFrame | None = None,
    volume: pd.DataFrame | None = None,
    cash: float,
    holdings: dict[str, float],
    avg_cost: dict[str, float],
    trades: list[dict],
    ruleset: RuleSet,
    allow_short: bool,
    reasons: dict[str, str] | None = None,
    mark_prices: pd.Series | None = None,
    delisted: set[str] | None = None,
    scope: set[str] | None = None,
    market: str = "cn_a",
    interval: str = "1d",
    t1_state: dict | None = None,
) -> tuple[float, float]:
    """Trade towards the pending signed targets at the open of ``stamp``.

    Risk-reducing orders run first (reduce longs, cover shorts), then the
    risk-increasing ones (open shorts, open longs). Every execution goes
    through ``accounting.apply_fill``, so cash, margin and realized PnL mean
    the same thing here and in paper trading.
    """
    reasons = reasons or {}
    delisted = delisted or set()
    state = t1_state if t1_state is not None else {"day": None, "qty": {}}
    session_day = session_index(pd.DatetimeIndex([stamp]), market, interval)[0].date()
    if state.get("day") != session_day:
        state["day"] = session_day
        state["qty"] = {}
    bought_today: dict[str, float] = state["qty"]
    prices = _row(open_px, stamp)
    marks = mark_prices if mark_prices is not None else prices
    summary = accounting.summarize(holdings, avg_cost, cash, marks, ruleset)
    portfolio_value = max(summary.equity, 1.0)

    if scope is not None:
        codes = [str(code) for code in scope]
    else:
        codes = list(dict.fromkeys([*holdings.keys(), *targets.keys()]))

    buckets: dict[str, list[tuple[str, float, TradingRules]]] = {
        "reduce": [],
        "cover": [],
        "short": [],
        "long": [],
    }
    for raw_code in codes:
        code = str(raw_code)
        if code in delisted:
            continue
        rules = ruleset.for_symbol(code)
        current = float(holdings.get(code, 0.0))
        desired = float(targets.get(code, 0.0)) if code in targets else 0.0
        if abs(desired - current) < accounting.EPS:
            continue
        if current > accounting.EPS:
            if desired >= -accounting.EPS:
                if desired > current + accounting.EPS:
                    buckets["long"].append((code, desired - current, rules))
                else:
                    buckets["reduce"].append((code, desired - current, rules))
            else:
                buckets["reduce"].append((code, -current, rules))
                buckets["short"].append((code, desired, rules))
        elif current < -accounting.EPS:
            if desired <= accounting.EPS:
                if desired < current - accounting.EPS:
                    buckets["short"].append((code, desired - current, rules))
                else:
                    buckets["cover"].append((code, desired - current, rules))
            else:
                buckets["cover"].append((code, -current, rules))
                buckets["long"].append((code, desired, rules))
        else:
            buckets["long" if desired > 0 else "short"].append((code, desired, rules))

    slip = spec.cost_model.slippage_bps / 10_000.0
    turnover = 0.0

    def bucket_scale(items: list[tuple[str, float, TradingRules]]) -> float:
        summary_now = accounting.summarize(holdings, avg_cost, cash, marks, ruleset)
        need_cash = 0.0
        need_margin = 0.0
        for code, delta, rules in items:
            price = prices.get(code, np.nan)
            if not _finite(price) or float(price) <= 0:
                continue
            notional = abs(delta) * float(price) * rules.multiplier
            if rules.is_margin:
                need_margin += notional * rules.margin_rate
            elif delta > 0:
                need_cash += notional
        scale = 1.0
        if need_cash > 0:
            scale = min(scale, max(summary_now.free_cash, 0.0) / need_cash)
        if need_margin > 0:
            room = max(summary_now.equity - summary_now.margin_used, 0.0)
            scale = min(scale, room / need_margin)
        return max(scale, 0.0)

    def attempt(
        code: str,
        delta: float,
        rules: TradingRules,
        increasing: bool,
        scale: float = 1.0,
    ) -> float:
        nonlocal cash, summary, turnover
        side = "buy" if delta > 0 else "sell"
        quantity = abs(delta)
        price = prices.get(code, np.nan)
        if not _finite(price) or float(price) <= 0:
            trades.append(_trade(stamp, code, side, quantity, np.nan, 0.0, "skipped", "no price"))
            return 0.0
        if _flag(suspended, stamp, code):
            trades.append(_trade(stamp, code, side, quantity, price, 0.0, "skipped", "suspended"))
            return 0.0
        factor_value = _factor_at(factor, stamp, code)
        if delta < 0 and rules.t_plus_one:
            locked = float(bought_today.get(code, 0.0))
            if locked > 0:
                sellable = max(0.0, float(holdings.get(code, 0.0)) - locked)
                quantity = min(quantity, rules.floor_adjusted_qty(sellable, factor_value))
                if quantity <= 0:
                    trades.append(
                        _trade(stamp, code, side, abs(delta), price, 0.0, "skipped", "t+1 lock")
                    )
                    return 0.0

        up_limit = _adjusted_limit(limit_up_px, factor, stamp, code)
        down_limit = _adjusted_limit(limit_down_px, factor, stamp, code)
        # Derive the band only when the venue supplied neither a limit price
        # nor a limit flag; a known flag is better evidence than a generic %.
        if rules.price_limit_pct and limit_up is None and limit_down is None:
            base = marks.get(code, np.nan)
            if _finite(base):
                derived_up, derived_down = rules.limit_prices(float(base), factor_value)
                if not _finite(up_limit):
                    up_limit = derived_up if derived_up is not None else up_limit
                if not _finite(down_limit):
                    down_limit = derived_down if derived_down is not None else down_limit
        if delta > 0:
            if _finite(up_limit):
                if float(price) >= up_limit * (1.0 - LIMIT_EPS):
                    trades.append(
                        _trade(stamp, code, side, quantity, price, 0.0, "skipped", "limit up")
                    )
                    return 0.0
            elif _flag(limit_up, stamp, code):
                trades.append(
                    _trade(stamp, code, side, quantity, price, 0.0, "skipped", "limit up")
                )
                return 0.0
        else:
            if _finite(down_limit):
                if float(price) <= down_limit * (1.0 + LIMIT_EPS):
                    trades.append(
                        _trade(stamp, code, side, quantity, price, 0.0, "skipped", "limit down")
                    )
                    return 0.0
            elif _flag(limit_down, stamp, code):
                trades.append(
                    _trade(stamp, code, side, quantity, price, 0.0, "skipped", "limit down")
                )
                return 0.0

        if volume is not None:
            available = _at(volume, stamp, code)
            if _finite(available) and available * PARTICIPATION_RATE > 0:
                cap = available * PARTICIPATION_RATE / factor_value
                quantity = min(quantity, rules.floor_adjusted_qty(cap, factor_value))
                if quantity <= 0:
                    trades.append(
                        _trade(stamp, code, side, 0, price, 0.0, "skipped", "no liquidity")
                    )
                    return 0.0

        if scale < 1.0:
            quantity = rules.floor_adjusted_qty(quantity * scale, factor_value)
            if quantity <= 0:
                why = "insufficient margin" if rules.is_margin else "no cash"
                trades.append(_trade(stamp, code, side, 0, price, 0.0, "skipped", why))
                return 0.0

        execution_price = float(price) * (1.0 + slip if delta > 0 else 1.0 - slip)
        execution_price = rules.round_price(execution_price, factor_value)
        notional = quantity * execution_price * rules.multiplier

        if not increasing and delta > 0 and not rules.is_margin:
            current_qty = float(holdings.get(code, 0.0))
            if current_qty < -accounting.EPS:
                cover_cap = rules.floor_adjusted_qty(
                    max(cash, 0.0) / (execution_price * max(rules.multiplier, accounting.EPS)),
                    factor_value,
                )
                quantity = min(quantity, cover_cap)
                if quantity <= 0:
                    trades.append(
                        _trade(stamp, code, side, 0, execution_price, 0.0, "skipped", "no cash")
                    )
                    return 0.0
                notional = quantity * execution_price * rules.multiplier

        if increasing:
            if delta < 0 and (not allow_short or not rules.shortable):
                trades.append(
                    _trade(
                        stamp,
                        code,
                        side,
                        quantity,
                        execution_price,
                        0.0,
                        "skipped",
                        "short not allowed",
                    )
                )
                return 0.0
            summary = accounting.summarize(holdings, avg_cost, cash, marks, ruleset)
            allowed, why = accounting.can_increase(
                summary, rules, notional, opening_short=delta < 0
            )
            if not allowed:
                trades.append(
                    _trade(stamp, code, side, quantity, execution_price, 0.0, "skipped", why)
                )
                return 0.0
            if rules.is_margin or delta > 0:
                capital = (
                    summary.equity - summary.margin_used if rules.is_margin else summary.free_cash
                )
                affordable = accounting.affordable_quantity(
                    capital, execution_price, rules, spec.cost_model, factor=factor_value
                )
                quantity = min(quantity, affordable)
                if quantity <= 0:
                    why = "insufficient margin" if rules.is_margin else "no cash"
                    trades.append(
                        _trade(stamp, code, side, 0, execution_price, 0.0, "skipped", why)
                    )
                    return 0.0
                notional = quantity * execution_price * rules.multiplier

        fee = (
            spec.cost_model.sell_cost(notional) if delta < 0 else spec.cost_model.buy_cost(notional)
        )
        fill = accounting.apply_fill(
            quantity=holdings.get(code, 0.0),
            avg_cost=avg_cost.get(code, 0.0),
            delta=quantity if delta > 0 else -quantity,
            price=execution_price,
            fee=fee,
            rules=rules,
        )
        cash += fill.cash_delta
        if abs(fill.quantity) < accounting.EPS:
            holdings.pop(code, None)
            avg_cost.pop(code, None)
        else:
            holdings[code] = fill.quantity
            avg_cost[code] = fill.avg_cost
        if delta > 0 and rules.t_plus_one and fill.position_effect in ("open", "add"):
            bought_today[code] = bought_today.get(code, 0.0) + quantity
        turnover += notional / portfolio_value
        trades.append(
            _trade(
                stamp,
                code,
                side,
                quantity,
                execution_price,
                fee,
                "filled",
                reasons.get(code, "rebalance"),
                pnl=fill.realized_pnl if not increasing else None,
                multiplier=rules.multiplier,
                position_effect=fill.position_effect,
            )
        )
        return notional

    for bucket, increasing in (
        ("reduce", False),
        ("cover", False),
        ("short", True),
        ("long", True),
    ):
        items = sorted(buckets[bucket], key=lambda item: abs(item[1]), reverse=True)
        scale = bucket_scale(items) if increasing else 1.0
        for code, delta, rules in items:
            attempt(code, delta, rules, increasing, scale)

    return cash, turnover


def _trade(
    stamp: pd.Timestamp,
    code: str,
    side: str,
    quantity: float,
    price: float,
    cost: float,
    status: str,
    reason: str,
    pnl: float | None = None,
    multiplier: float | None = None,
    position_effect: str | None = None,
) -> dict:
    amount = (quantity * price) if _finite(price) else 0.0
    trade = {
        "trade_date": bar_label(stamp),
        "symbol": code,
        "side": side,
        "shares": float(quantity),
        "price": float(price) if _finite(price) else 0.0,
        "amount": float(amount),
        "cost": float(cost),
        "status": status,
        "reason": reason,
    }
    if pnl is not None:
        trade["pnl"] = float(pnl)
    if multiplier is not None:
        trade["multiplier"] = float(multiplier)
        trade["amount"] = float(amount) * float(multiplier)
    if position_effect:
        trade["position_effect"] = position_effect
    return trade


__all__ = ["BacktestResult", "affordable_quantity", "simulate"]
