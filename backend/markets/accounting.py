"""One portfolio accounting model, shared by the backtest and paper trading.

A position is a signed quantity (negative = short), a unit cost basis, and the
instrument's rules. The model has two kinds of instrument:

* **cash** (equities, crypto spot): buying pays the full notional, a short sale
  posts collateral equal to its notional, and equity includes the signed market
  value.
* **margin** (futures/FX): opening only costs the fee plus a margin reservation
  (``notional × margin_rate``); equity includes the unrealized PnL, never the
  notional.

Both engines call `apply_fill` for every execution and `summarize` for every
valuation, so cash, margin and PnL cannot drift apart between them.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from backend.markets.rules import RuleSet, TradingRules

EPS = 1e-9


def _finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def required_capital(notional: float, rules: TradingRules) -> float:
    """Capital locked by a position of ``notional`` (absolute)."""
    ratio = rules.margin_rate if rules.is_margin else 1.0
    return abs(float(notional)) * ratio


def position_notional(quantity: float, price: float, rules: TradingRules) -> float:
    return float(quantity) * float(price) * float(rules.multiplier)


@dataclass(frozen=True)
class PortfolioSummary:
    cash: float
    equity: float
    market_value: float
    unrealized: float
    margin_used: float
    maintenance_margin: float
    short_collateral: float
    gross_exposure: float

    @property
    def free_cash(self) -> float:
        return self.cash - self.short_collateral

    @property
    def position_value(self) -> float:
        """What the positions contribute to equity (equity − cash)."""
        return self.market_value + self.unrealized

    @property
    def margin_call(self) -> bool:
        return self.equity < self.maintenance_margin - EPS


def summarize(
    holdings: Mapping[str, float],
    avg_cost: Mapping[str, float],
    cash: float,
    prices: Mapping[str, float],
    ruleset: RuleSet,
    *,
    short_collateral_rate: float = 1.0,
) -> PortfolioSummary:
    market_value = 0.0
    unrealized = 0.0
    margin_used = 0.0
    maintenance = 0.0
    collateral = 0.0
    gross = 0.0
    for symbol, quantity in holdings.items():
        q = float(quantity)
        if abs(q) < EPS:
            continue
        rules = ruleset.for_symbol(str(symbol))
        price = prices.get(str(symbol))
        if price is None or not _finite(price) or price <= 0:
            price = avg_cost.get(str(symbol), 0.0)
        mark = float(price or 0.0)
        notional = position_notional(q, mark, rules)
        gross += abs(notional)
        if rules.is_margin:
            cost = float(avg_cost.get(str(symbol), mark) or 0.0)
            unrealized += (mark - cost) * q * rules.multiplier
            margin_used += abs(notional) * rules.margin_rate
            maintenance += abs(notional) * max(rules.margin_rate, rules.maintenance_margin_rate)
        else:
            market_value += notional
            if q < 0:
                collateral += abs(notional) * short_collateral_rate
    equity = cash + market_value + unrealized
    return PortfolioSummary(
        cash=float(cash),
        equity=float(equity),
        market_value=float(market_value),
        unrealized=float(unrealized),
        margin_used=float(margin_used),
        maintenance_margin=float(maintenance),
        short_collateral=float(collateral),
        gross_exposure=float(gross),
    )


def buying_power(summary: PortfolioSummary, rules: TradingRules) -> float:
    """Notional this instrument may still open, in its own units."""
    if rules.is_margin:
        if rules.margin_rate <= 0:
            return max(0.0, summary.free_cash)
        return max(0.0, summary.equity - summary.margin_used) / rules.margin_rate
    return max(0.0, summary.free_cash)


def can_increase(
    summary: PortfolioSummary,
    rules: TradingRules,
    notional: float,
    *,
    opening_short: bool = False,
) -> tuple[bool, str]:
    """Admission for a risk-increasing fill."""
    notional = abs(float(notional))
    if opening_short and not rules.is_margin:
        # The sale proceeds post the collateral; no additional cash is needed.
        return True, ""
    if rules.is_margin:
        room = summary.equity - summary.margin_used
        if room - notional * rules.margin_rate >= -EPS:
            return True, ""
        return False, "insufficient margin"
    if summary.free_cash - notional >= -EPS:
        return True, ""
    return False, "no cash"


@dataclass(frozen=True)
class FillResult:
    quantity: float
    avg_cost: float
    realized_pnl: float
    cash_delta: float
    position_effect: str


def apply_fill(
    *,
    quantity: float,
    avg_cost: float,
    delta: float,
    price: float,
    fee: float,
    rules: TradingRules,
) -> FillResult:
    """Apply one signed fill to a position.

    ``delta`` is signed (positive buys, negative sells). Fees are split pro rata
    between the closed and the opened part so a flip never charges the same fee
    twice. ``cash_delta`` is the only cash movement the caller must apply:
    the full notional for a cash instrument, and only the settlement PnL (plus
    the fee) for a margin instrument.
    """
    old = float(quantity)
    change = float(delta)
    if abs(change) < EPS:
        return FillResult(old, float(avg_cost), 0.0, 0.0, "none")

    price = float(price)
    multiplier = float(rules.multiplier)
    fee = float(fee)
    changed = abs(change)
    closed = 0.0
    if old != 0 and change * old < 0:
        closed = min(changed, abs(old))
    opened = changed - closed
    close_fee = fee * (closed / changed) if changed else 0.0
    open_fee = fee - close_fee

    sign_old = 0.0 if old == 0 else (1.0 if old > 0 else -1.0)
    gross_realized = (price - float(avg_cost)) * closed * multiplier * sign_old
    realized = gross_realized - close_fee

    new_quantity = old + change
    if abs(new_quantity) < EPS:
        new_quantity = 0.0
    if closed <= EPS:
        new_avg = (float(avg_cost) * abs(old) + price * changed + open_fee / multiplier) / (
            abs(old) + changed
        )
    elif opened <= EPS:
        new_avg = float(avg_cost)
    else:
        new_avg = price + open_fee / (opened * multiplier)
    if new_quantity == 0:
        new_avg = 0.0

    cash_delta = gross_realized - fee if rules.is_margin else -change * price * multiplier - fee

    if opened > EPS and closed > EPS:
        effect = "flip"
    elif closed > EPS and new_quantity == 0:
        effect = "close"
    elif closed > EPS:
        effect = "reduce"
    elif old == 0:
        effect = "open"
    else:
        effect = "add"

    return FillResult(new_quantity, new_avg, realized, cash_delta, effect)


def affordable_quantity(
    available: float,
    price: float,
    rules: TradingRules,
    cost_model,
    factor: float = 1.0,
) -> float:
    """Largest quantity whose capital plus commission fits ``available``.

    ``price`` may be adjusted; ``factor`` converts the lot check to raw shares
    so the returned quantity is a valid real-world order size.
    """
    if available <= 0 or price <= 0:
        return 0.0
    ratio = rules.margin_rate if rules.is_margin else 1.0
    budget = float(available) / max(ratio, EPS)
    rate = float(cost_model.commission_bps) / 10_000.0
    min_commission = float(cost_model.min_commission)
    cap = budget / (1.0 + rate)
    if cap * rate < min_commission:
        cap = budget - min_commission
    if cap <= 0:
        return 0.0
    return rules.floor_adjusted_qty(cap / (float(price) * rules.multiplier), factor)


__all__ = [
    "EPS",
    "FillResult",
    "PortfolioSummary",
    "affordable_quantity",
    "apply_fill",
    "buying_power",
    "can_increase",
    "position_notional",
    "required_capital",
    "summarize",
]
