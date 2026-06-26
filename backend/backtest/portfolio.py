"""Portfolio management for backtesting

Handles:
- Position tracking (per stock)
- Cash management
- Order execution simulation
- A-share specific rules (T+1, 100-share lot, price limits)
"""

from dataclasses import dataclass, field
from typing import Optional
import pandas as pd


@dataclass
class Position:
    """Single stock position."""

    symbol: str
    quantity: int = 0
    avg_cost: float = 0.0
    buy_date: Optional[str] = None
    # T+1: shares bought today cannot be sold today
    available_quantity: int = 0

    @property
    def market_value(self) -> float:
        return 0  # Updated externally

    @property
    def unrealized_pnl(self) -> float:
        return 0  # Updated externally

    def can_sell(self) -> bool:
        """Check if position can be sold (T+1 rule)."""
        return self.available_quantity > 0

    def update_for_new_day(self):
        """Call at start of each trading day: make yesterday's buys available."""
        self.available_quantity = self.quantity


@dataclass
class Order:
    """Trading order."""

    symbol: str
    side: str  # "buy" or "sell"
    quantity: int
    price: float
    order_type: str = "market"  # "market" or "limit"
    reason: str = ""


class Portfolio:
    """Portfolio manager for backtesting.

    Handles A-share specific rules:
    - T+1 settlement (buy today, sell tomorrow)
    - 100-share lot size
    - 10% price limit (涨跌停)
    - Cash management
    """

    def __init__(self, initial_capital: float = 1_000_000.0):
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.positions: dict[str, Position] = {}
        self.trade_log: list[dict] = []
        self.daily_values: list[tuple] = []  # (date, total_value)
        self.today_trades: set[str] = set()  # Track today's buys (T+1)

    def get_position(self, symbol: str) -> Position:
        if symbol not in self.positions:
            self.positions[symbol] = Position(symbol=symbol)
        return self.positions[symbol]

    def compute_market_value(self, price_map: dict[str, float]) -> float:
        """Compute total portfolio market value given current prices."""
        total = self.cash
        for symbol, pos in self.positions.items():
            price = price_map.get(symbol, 0)
            if pos.quantity > 0:
                total += pos.quantity * price
        return total

    def on_new_day(self, date: str):
        """Reset daily trading state. Call at start of each trading day."""
        for pos in self.positions.values():
            pos.update_for_new_day()
        self.today_trades = set()
        # Remove closed positions
        self.positions = {
            s: p for s, p in self.positions.items() if p.quantity > 0
        }

    def _round_lot(self, quantity: int) -> int:
        """Round down to nearest 100-share lot (A-share rule)."""
        return (quantity // 100) * 100

    def check_price_limit(self, price: float, prev_close: float, symbol: str) -> bool:
        """Check if price hits daily limit (涨跌停).

        Returns:
            True if trade is allowed (not at limit), False otherwise
        """
        if prev_close <= 0:
            return True
        change = (price - prev_close) / prev_close
        # Main board: 10%, ChiNext/STAR: 20%, ST: 5%
        # Simplified: use 10% as default
        limit = 0.099  # Slightly less than 0.10 for floating point safety
        if symbol.startswith("30") or symbol.startswith("68"):
            limit = 0.199  # ChiNext/STAR: 20%
        # Note: ST detection requires stock name lookup, not possible with symbol code alone.
        # ST stocks have 5% limit, but symbol codes (e.g. "000001") don't contain "ST".
        return abs(change) < limit

    def buy(self, symbol: str, quantity: int, price: float, cost: dict, date: str = "") -> bool:
        """Execute a buy order.

        Args:
            symbol: Stock code
            quantity: Number of shares (will be rounded to lot size)
            price: Market price
            cost: Cost model output dict (must have 'amount', 'total_cost')
            date: Trade date

        Returns:
            True if order filled, False otherwise
        """
        lot_size = self._round_lot(quantity)
        if lot_size <= 0:
            return False

        # Recompute cost for actual lot size
        amount = price * lot_size
        fees = cost.get("cost_rate", 0) * amount
        total_outflow = amount + fees

        if total_outflow > self.cash:
            # Reduce quantity to fit cash
            max_amount = self.cash / (1 + cost.get("cost_rate", 0))
            max_shares = self._round_lot(int(max_amount / price))
            if max_shares <= 0:
                return False
            lot_size = max_shares
            amount = price * lot_size
            fees = cost.get("cost_rate", 0) * amount
            total_outflow = amount + fees

        self.cash -= total_outflow

        pos = self.get_position(symbol)
        total_qty = pos.quantity + lot_size
        pos.avg_cost = (pos.quantity * pos.avg_cost + lot_size * price) / total_qty
        pos.quantity = total_qty
        pos.buy_date = date
        # T+1: not available today
        self.today_trades.add(symbol)

        self.trade_log.append({
            "date": date,
            "symbol": symbol,
            "side": "buy",
            "quantity": lot_size,
            "price": price,
            "cost": fees,
        })

        return True

    def sell(self, symbol: str, quantity: int, price: float, cost: dict, date: str = "") -> bool:
        """Execute a sell order.

        Args:
            symbol: Stock code
            quantity: Number of shares
            price: Market price
            cost: Cost model output dict (must have 'cost_rate')
            date: Trade date

        Returns:
            True if order filled, False otherwise
        """
        pos = self.get_position(symbol)
        if pos.quantity <= 0:
            return False

        sell_qty = min(self._round_lot(quantity), pos.available_quantity)
        if sell_qty <= 0:
            return False  # T+1 restriction

        amount = price * sell_qty
        fees = cost.get("cost_rate", 0) * amount
        net_proceeds = amount - fees
        pnl = sell_qty * (price - pos.avg_cost) - fees

        self.cash += net_proceeds
        pos.quantity -= sell_qty
        pos.available_quantity -= sell_qty

        # Compute actual holding period
        hold_days = 1
        if pos.buy_date and date:
            try:
                bd = pd.Timestamp(pos.buy_date)
                sd = pd.Timestamp(date)
                hold_days = max(1, (sd - bd).days)
            except Exception:
                pass

        self.trade_log.append({
            "date": date,
            "symbol": symbol,
            "side": "sell",
            "quantity": sell_qty,
            "price": price,
            "cost": fees,
            "pnl": pnl,
            "hold_days": hold_days,
        })

        return True

    def record_daily_value(self, date: str, value: float):
        """Record portfolio value for a trading day."""
        self.daily_values.append((date, value))

    def get_daily_values(self) -> pd.Series:
        """Get portfolio value time series."""
        if not self.daily_values:
            return pd.Series(dtype=float)
        dates, values = zip(*self.daily_values)
        return pd.Series(values, index=pd.DatetimeIndex(dates))
