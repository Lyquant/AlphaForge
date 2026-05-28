"""Trading engine — 实盘/模拟盘统一交易执行 via xtquant xttrade。

实盘和模拟盘使用同一套 xtquant API，区别仅在于 MiniQMT 客户端路径和 account_id。
- 实盘：连接实盘版 MiniQMT（路径不含"模拟"字样）
- 模拟盘：连接模拟版 MiniQMT（路径含"模拟"字样或 MINI_QMT_PAPER_PATH）
miniQMT 终端内部根据账号类型决定走实盘通道还是模拟撮合。
"""

import logging
import time
from datetime import datetime
from typing import Optional

from trading.shared import AccountInfo, AccountType, Order, OrderDirection, OrderPriceType, OrderStatus, Position, Signal

logger = logging.getLogger(__name__)

_xttrade_available = False

try:
    from xtquant import xtconstant as _xtconstant
    from xtquant.xttrader import XtQuantTrader as _XtQuantTrader
    from xtquant.xttype import StockAccount as _StockAccount
    _xttrade_available = True
except ImportError:
    logger.warning("xtquant xttrade not available — running in stub mode")

_XT_ORDER_MAP = {
    OrderPriceType.LIMIT: 1101,   # 限价委托
    OrderPriceType.MARKET: 1102,  # 市价委托（上证）/ 最优五档（深证）
}

_XT_DIRECTION_MAP = {
    OrderDirection.BUY: 23,   # 买入
    OrderDirection.SELL: 24,  # 卖出
}


class TradingEngine:
    """Wraps xtquant xttrade for order execution and account queries."""

    def __init__(self, account_type: str = "live", account_id: str = "",
                 session_id: int = 123456, qmt_path: Optional[str] = None):
        self.account_type = AccountType(account_type)
        self.account_id = account_id
        self.session_id = session_id
        self.qmt_path = qmt_path  # explicit MiniQMT path override
        self.trader: Optional[object] = None
        self.xt_account = None
        self.connected = False
        self._polling = False
        self._poll_interval = 5
        self._callback: Optional[callable] = None

    def connect(self) -> bool:
        """Connect to MiniQMT trading instance.

        路径优先级：
        1. 构造时传入的 qmt_path
        2. config 中的 LIVE_QMT_PATH / PAPER_QMT_PATH
        3. config 中的 MINI_QMT_PATH（向后兼容）
        """
        if not _xttrade_available:
            logger.warning("xttrade not available, skipping connect")
            return False
        try:
            from trading.config import LIVE_QMT_PATH, PAPER_QMT_PATH, MINI_QMT_PATH

            if self.qmt_path:
                qmt_path = self.qmt_path
            elif self.account_type == AccountType.PAPER and PAPER_QMT_PATH:
                qmt_path = PAPER_QMT_PATH
            elif LIVE_QMT_PATH:
                qmt_path = LIVE_QMT_PATH
            else:
                qmt_path = MINI_QMT_PATH

            self.trader = _XtQuantTrader(qmt_path, self.session_id)
            self.trader.start()
            self.trader.connect()
            self.xt_account = _StockAccount(self.account_id)
            self.connected = True
            logger.info(f"TradingEngine connected (path={qmt_path}, account={self.account_type.value}, id={self.account_id})")
            return True
        except Exception as e:
            logger.error(f"Failed to connect trading engine: {e}")
            return False

    def place_order(self, signal: Signal) -> str:
        """Execute a trade based on strategy signal."""
        if not _xttrade_available or not self.connected:
            logger.warning("place_order: xttrade not available or not connected")
            return ""

        try:
            xt_order_type = _XT_ORDER_MAP.get(signal.price_type, 1101)
            xt_direction = _XT_DIRECTION_MAP.get(signal.direction, 23)

            order_id = self.trader.order_stock(
                self.xt_account,
                signal.symbol,
                xt_direction,
                xt_order_type,
                signal.volume,
                signal.price or 0,
                signal.strategy_id,
            )
            logger.info(f"Placed order: {signal.direction.value} {signal.volume} {signal.symbol} @ {signal.price or 0}, order_id={order_id}")
            return str(order_id)
        except Exception as e:
            logger.error(f"place_order failed: {e}")
            return ""

    def cancel_order(self, order_id: str) -> bool:
        """Cancel a pending order."""
        if not _xttrade_available or not self.connected:
            return False
        try:
            self.trader.cancel_order_stock(self.xt_account, order_id)
            logger.info(f"Cancelled order {order_id}")
            return True
        except Exception as e:
            logger.error(f"cancel_order failed: {e}")
            return False

    def query_positions(self) -> list[Position]:
        """Query current positions."""
        if not _xttrade_available or not self.connected:
            return []
        try:
            if self.trader is None:
                return []
            raw_positions = self.trader.query_stock_positions(self.xt_account)
            if not raw_positions or isinstance(raw_positions, str):
                return []
            if not isinstance(raw_positions, list):
                logger.warning(f"query_positions returned unexpected type: {type(raw_positions)}")
                return []
            positions = []
            now = datetime.now().isoformat()
            acct_type = self.account_type if isinstance(self.account_type, str) else self.account_type.value
            for pos in raw_positions:
                cost = float(pos.get("cost_price", 0))
                current = float(pos.get("last_price", 0))
                vol = int(pos.get("volume", 0))
                mv = current * vol
                pnl = (current - cost) * vol
                pnl_ratio = (current - cost) / cost if cost > 0 else 0.0
                positions.append(Position(
                    symbol=pos.get("stock_code", ""),
                    volume=vol,
                    available_volume=int(pos.get("can_use_volume", 0)),
                    cost_price=cost,
                    current_price=current,
                    market_value=mv,
                    pnl=round(pnl, 2),
                    pnl_ratio=round(pnl_ratio, 4),
                    account_type=acct_type,
                    timestamp=now,
                ))
            return positions
        except Exception as e:
            logger.error(f"query_positions failed: {e}")
            return []

    def query_orders(self) -> list[Order]:
        """Query recent orders."""
        if not _xttrade_available or not self.connected:
            return []
        try:
            if self.trader is None:
                return []
            raw_orders = self.trader.query_stock_orders(self.xt_account)
            if not raw_orders or isinstance(raw_orders, str):
                return []
            if not isinstance(raw_orders, list):
                logger.warning(f"query_orders returned unexpected type: {type(raw_orders)}")
                return []
            orders = []
            acct_type = self.account_type if isinstance(self.account_type, str) else self.account_type.value
            _status_map = {
                "已报": OrderStatus.SUBMITTED,
                "已报待撤": OrderStatus.CANCELLED,
                "部成": OrderStatus.PARTIAL,
                "已成": OrderStatus.FILLED,
                "已撤": OrderStatus.CANCELLED,
                "废单": OrderStatus.REJECTED,
            }
            for o in raw_orders:
                status_str = str(o.get("order_status", ""))
                status = _status_map.get(status_str, OrderStatus.SUBMITTED)
                orders.append(Order(
                    order_id=str(o.get("order_id", "")),
                    symbol=o.get("stock_code", ""),
                    direction=OrderDirection.BUY if o.get("order_type") == 23 else OrderDirection.SELL,
                    price_type=OrderPriceType.LIMIT,
                    order_price=float(o.get("price", 0)),
                    volume=int(o.get("order_volume", 0)),
                    traded_volume=int(o.get("traded_volume", 0)),
                    traded_price=float(o.get("traded_price", 0)) or None,
                    status=status,
                    account_type=acct_type,
                    created_at=o.get("created_at", datetime.now().isoformat()),
                    updated_at=o.get("updated_at", datetime.now().isoformat()),
                ))
            return orders
        except Exception as e:
            logger.error(f"query_orders failed: {e}")
            return []

    def query_account(self) -> Optional[AccountInfo]:
        """Query account summary."""
        if not _xttrade_available or not self.connected:
            return None
        try:
            asset = self.trader.query_stock_asset(self.xt_account)
            if not asset or isinstance(asset, str):
                return None
            acct_type = self.account_type if isinstance(self.account_type, str) else self.account_type.value
            total = float(asset.get("total_asset", 0))
            cash = float(asset.get("cash", 0))
            mv = float(asset.get("market_value", 0))
            today_pnl = float(asset.get("today_pnl", 0))
            total_pnl = float(asset.get("total_pnl", 0))
            return AccountInfo(
                account_type=acct_type,
                total_assets=total,
                cash=cash,
                market_value=mv,
                today_pnl=round(today_pnl, 2),
                total_pnl=round(total_pnl, 2),
                total_pnl_ratio=round(total_pnl / (total - total_pnl), 4) if (total - total_pnl) > 0 else 0.0,
                timestamp=datetime.now().isoformat(),
            )
        except Exception as e:
            logger.error(f"query_account failed: {e}")
            return None

    def start_polling(self, interval: int = 5, callback: Optional[callable] = None):
        """Start background polling for position/order/account changes."""
        import threading
        self._poll_interval = interval
        self._callback = callback
        self._polling = True
        t = threading.Thread(target=self._poll_loop, daemon=True)
        t.start()
        logger.info(f"TradingEngine polling started (interval={interval}s)")

    def stop_polling(self):
        """Stop background polling."""
        self._polling = False
        logger.info("TradingEngine polling stopped")

    def _poll_loop(self):
        last_positions_hash = ""
        last_orders_hash = ""
        reconnect_backoff = 1  # seconds, doubles on each failure
        max_backoff = 60
        while self._polling:
            try:
                positions = self.query_positions()
                orders = self.query_orders()
                account = self.query_account()

                pos_hash = str(positions)
                ord_hash = str(orders)

                if pos_hash != last_positions_hash or ord_hash != last_orders_hash:
                    last_positions_hash = pos_hash
                    last_orders_hash = ord_hash
                    if self._callback:
                        self._callback({
                            "positions": positions,
                            "orders": orders,
                            "account": account,
                        })
                # Reset backoff on successful poll
                reconnect_backoff = 1
            except Exception as e:
                logger.error(f"Poll loop error: {e}")
                if not self.connected:
                    # Attempt reconnection with exponential backoff
                    delay = min(reconnect_backoff, max_backoff)
                    logger.info("Attempting reconnection in %ds...", delay)
                    time.sleep(delay)
                    if self.connect():
                        logger.info("Reconnection successful")
                        reconnect_backoff = 1
                    else:
                        reconnect_backoff *= 2
                        logger.warning("Reconnection failed, next attempt in %ds", min(reconnect_backoff, max_backoff))
                    continue
            time.sleep(self._poll_interval)
