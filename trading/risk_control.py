"""Risk Control — 下单前风控检查。"""

import logging
from datetime import date, datetime
from typing import Optional

logger = logging.getLogger(__name__)


class RiskControl:
    """下单前拦截检查。

    Singleton pattern — all callers (API endpoints, strategy runner, etc.)
    share the same instance so that daily_loss tracking works across requests.
    """

    _instance: Optional["RiskControl"] = None
    _initialized = False

    def __new__(cls, config: Optional[dict] = None):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, config: Optional[dict] = None):
        # Only initialize once — singleton pattern
        if RiskControl._initialized:
            return
        RiskControl._initialized = True
        config = config or {}
        self.max_order_amount = config.get("max_order_amount", 500_000)  # 单笔最大金额
        self.max_position_ratio = config.get("max_position_ratio", 0.10)  # 单股最大仓位占比
        self.max_daily_loss = config.get("max_daily_loss", 50_000)  # 日亏损上限
        self.max_positions = config.get("max_positions", 20)  # 最大持仓数量
        self.blacklist: set[str] = set(config.get("blacklist", []))  # 禁止交易的股票
        self._daily_loss = 0.0
        self._daily_loss_date = date.today()

    @classmethod
    def reset(cls):
        """Reset singleton for testing."""
        cls._instance = None
        cls._initialized = False

    def configure(self, config: dict):
        """Update configuration on the singleton (called at startup)."""
        self.max_order_amount = config.get("max_order_amount", self.max_order_amount)
        self.max_position_ratio = config.get("max_position_ratio", self.max_position_ratio)
        self.max_daily_loss = config.get("max_daily_loss", self.max_daily_loss)
        self.max_positions = config.get("max_positions", self.max_positions)
        if "blacklist" in config:
            self.blacklist = set(config["blacklist"])

    def _reset_daily(self):
        today = date.today()
        if today != self._daily_loss_date:
            self._daily_loss = 0.0
            self._daily_loss_date = today

    def check(self, symbol: str, direction: str, price: float, volume: int,
              total_assets: float, positions: dict) -> tuple[bool, Optional[str]]:
        """检查是否允许下单。

        Returns:
            (allowed, reason) — allowed=True 表示允许，reason 为拒绝原因
        """
        self._reset_daily()

        amount = price * volume

        # 黑名单检查
        if symbol in self.blacklist:
            return False, f"symbol {symbol} is in blacklist"

        # 单笔金额检查
        if amount > self.max_order_amount:
            return False, f"order amount {amount:.0f} exceeds max {self.max_order_amount}"

        # 持仓数量检查
        if direction == "buy" and len(positions) >= self.max_positions:
            return False, f"max positions {self.max_positions} reached"

        # 单股仓位占比检查（仅买入）
        if direction == "buy" and total_assets > 0:
            current_pos_value = 0.0
            if symbol in positions:
                current_pos_value = positions[symbol].get("current_price", price) * positions[symbol].get("volume", 0)
            new_ratio = (current_pos_value + amount) / total_assets
            if new_ratio > self.max_position_ratio:
                return False, f"position ratio {new_ratio:.2%} exceeds max {self.max_position_ratio:.2%}"

        # 日亏损上限检查
        if self._daily_loss >= self.max_daily_loss:
            return False, f"daily loss limit reached: {self._daily_loss:.0f}/{self.max_daily_loss}"

        return True, None

    def record_loss(self, amount: float):
        """记录亏损。"""
        self._daily_loss += abs(amount)

    def get_status(self) -> dict:
        self._reset_daily()
        return {
            "max_order_amount": self.max_order_amount,
            "max_position_ratio": self.max_position_ratio,
            "max_daily_loss": self.max_daily_loss,
            "max_positions": self.max_positions,
            "daily_loss_today": round(self._daily_loss, 2),
            "blacklist_count": len(self.blacklist),
        }
