"""Transaction cost model for A-share market

Handles:
- Commission (broker fee): typically 0.025% (min 5 CNY)
- Stamp duty: 0.05% (sell only, as of 2023-08-28)
- Transfer fee: 0.001% (both sides)
- Slippage: market impact model

Cost parameters are read from system_settings (key='backtest', path='cost'),
falling back to these code defaults.
"""

from dataclasses import dataclass


def _get_backtest_setting(key: str, default=None):
    """Read a backtest setting from DB, falling back to code default."""
    try:
        from backend.system.settings import get_backtest_settings
        bs = get_backtest_settings()
        parts = key.split(".")
        cur = bs
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                return default
        return cur
    except Exception:
        return default


def get_cost_model() -> "CostModel":
    """Create a CostModel from settings, falling back to code defaults."""
    return CostModel(
        commission_rate=_get_backtest_setting("cost.commission_rate", 0.00025),
        commission_min=_get_backtest_setting("cost.commission_min", 5.0),
        stamp_duty_rate=_get_backtest_setting("cost.stamp_duty_rate", 0.0005),
        transfer_fee_rate=_get_backtest_setting("cost.transfer_fee_rate", 0.00001),
        slippage_rate=_get_backtest_setting("cost.slippage_rate", 0.001),
    )


@dataclass
class CostModel:
    """A-share transaction cost model.

    Attributes:
        commission_rate: Broker commission rate (default 0.00025 = 0.025%)
        commission_min: Minimum commission per trade (default 5 CNY)
        stamp_duty_rate: Stamp duty on sell only (default 0.0005 = 0.05%)
        transfer_fee_rate: Transfer fee both sides (default 0.00001 = 0.001%)
        slippage_rate: Fixed slippage as fraction of price (default 0.001 = 0.1%)
    """

    commission_rate: float = 0.00025
    commission_min: float = 5.0
    stamp_duty_rate: float = 0.0005
    transfer_fee_rate: float = 0.00001
    slippage_rate: float = 0.001

    def buy_cost(self, price: float, quantity: int) -> dict:
        """Compute total cost for a buy order.

        Returns:
            Dict with cost breakdown and effective price
        """
        amount = price * quantity

        # Commission (min 5 CNY)
        commission = max(amount * self.commission_rate, self.commission_min)

        # Transfer fee
        transfer_fee = amount * self.transfer_fee_rate

        # Slippage (buy at slightly higher price)
        slippage_cost = amount * self.slippage_rate

        # No stamp duty on buy
        total_cost = commission + transfer_fee + slippage_cost
        effective_price = price * (1 + self.slippage_rate)

        return {
            "amount": amount,
            "commission": commission,
            "stamp_duty": 0.0,
            "transfer_fee": transfer_fee,
            "slippage_cost": slippage_cost,
            "total_cost": total_cost,
            "effective_price": effective_price,
            "cost_rate": total_cost / amount,
        }

    def sell_cost(self, price: float, quantity: int) -> dict:
        """Compute total cost for a sell order.

        Returns:
            Dict with cost breakdown and effective price
        """
        amount = price * quantity

        # Commission (min 5 CNY)
        commission = max(amount * self.commission_rate, self.commission_min)

        # Stamp duty (sell only)
        stamp_duty = amount * self.stamp_duty_rate

        # Transfer fee
        transfer_fee = amount * self.transfer_fee_rate

        # Slippage (sell at slightly lower price)
        slippage_cost = amount * self.slippage_rate

        total_cost = commission + stamp_duty + transfer_fee + slippage_cost
        effective_price = price * (1 - self.slippage_rate)

        return {
            "amount": amount,
            "commission": commission,
            "stamp_duty": stamp_duty,
            "transfer_fee": transfer_fee,
            "slippage_cost": slippage_cost,
            "total_cost": total_cost,
            "effective_price": effective_price,
            "cost_rate": total_cost / amount,
        }
