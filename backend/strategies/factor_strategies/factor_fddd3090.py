"""Factor Portfolio Strategy — auto-generated from user config.

Generated at: 2026-06-08T09:26:46.321942
Config: {
  "name": "跨类别反向+正向混合策略 (2026-06)",
  "factors": [
    "mine_vol_ma_60",
    "kdj_d",
    "mine_rev_15",
    "mine_bb_60_2.0_pct_b"
  ],
  "method": "composite_score",
  "top_n": 30,
  "stock_pool": "",
  "initial_capital": 1000000.0
}
"""

import logging
from datetime import datetime, date
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ── Strategy Configuration ──────────────────────────────────────────
FACTOR_NAMES = ['mine_vol_ma_60', 'kdj_d', 'mine_rev_15', 'mine_bb_60_2.0_pct_b']
COMBINATION_METHOD = "composite_score"  # equal_weight / ic_weight / ir_weight
TOP_N = 30
STOCK_POOL = ""
INITIAL_CAPITAL = 1000000.0
COST_RATE = 0.001  # 0.1% round-trip transaction cost
LOT_SIZE = 100     # A-share lot size


class FactorPortfolioStrategy:
    """Factor portfolio strategy — daily rebalance with top-N stock selection.

    Workflow:
        1. Load factor values for all configured factors from DB
        2. Cross-sectionally normalize each factor (Z-score)
        3. Combine factors into composite signal (equal / IC / IR weighted)
        4. Select top-N stocks by composite score
        5. Rebalance portfolio: sell non-targets, buy targets
        6. Record orders, positions, PnL

    A-share rules enforced:
        - T+1: cannot sell shares bought today
        - Lot size: must buy in multiples of 100
        - 10% price limit (enforced by price data)
    """

    def __init__(self, account_id: str):
        self.account_id = account_id
        self.name = "跨类别反向+正向混合策略 (2026-06)"
        self.positions = dict()      # symbol -> dict(qty, avg_cost, buy_date)
        self.cash = INITIAL_CAPITAL
        self.trade_count = 0
        self.last_trade_date = None

    # ── Signal Computation ──────────────────────────────────────────────

    def compute_signals(self, target_date: date) -> dict:
        """Compute factor composite signals for the given date.

        Returns:
            Dict of symbol -> composite_score for all available stocks
        """
        from backend.core.db import query
        from backend.factors.combiner import combine_factors

        # 1. Resolve stock pool
        symbols = self._resolve_stock_pool()

        # 2. Load factor values
        placeholders = ",".join(["%s"] * len(FACTOR_NAMES))
        sql = (
            "SELECT instrument, date, factor_name, factor_value "
            "FROM factor_values "
            f"WHERE factor_name IN ({placeholders}) AND date = %s"
        )
        params = list(FACTOR_NAMES) + [target_date.isoformat()]

        if symbols:
            sym_ph = ",".join(["%s"] * len(symbols))
            sql += f" AND instrument IN ({sym_ph})"
            params.extend(symbols)

        rows = query(sql, tuple(params))
        if not rows:
            return dict()

        df = pd.DataFrame(rows)
        pivot = df.pivot_table(
            index=["date", "instrument"],
            columns="factor_name",
            values="factor_value",
        )

        # 3. Compute IC scores for weighting (if not equal weight)
        ic_scores = self._compute_ic_scores(pivot) if COMBINATION_METHOD != "equal_weight" else dict()

        # 4. Combine factors
        available = [c for c in FACTOR_NAMES if c in pivot.columns]
        if not available:
            return dict()

        composite = combine_factors(pivot[available], ic_scores=ic_scores, method=COMBINATION_METHOD)

        # 5. Get signals for target date
        signals = composite.loc[target_date].dropna() if target_date in composite.index.get_level_values(0) else pd.Series(dtype=float)

        return dict(signals)

    def _compute_ic_scores(self, pivot: pd.DataFrame) -> dict:
        """Compute IC scores for factor weighting."""
        from backend.core.db import query
        from backend.factors.evaluator import FactorEvaluator

        # Load bar data for forward returns
        bar_rows = query(
            "SELECT symbol, date, close FROM daily_bars WHERE date < %s ORDER BY symbol, date",
            (datetime.now().date().isoformat(),),
        )
        if not bar_rows:
            return dict()

        bar_df = pd.DataFrame(bar_rows)
        bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
        bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

        ic_scores = dict()
        evaluator = FactorEvaluator()
        for fname in FACTOR_NAMES:
            if fname not in pivot.columns:
                continue
            col_data = pivot[[fname]].dropna()
            if col_data.empty or fwd.empty:
                continue
            try:
                results = evaluator.evaluate(col_data, fwd.to_frame())
                if results:
                    fm = results[0]
                    ic_scores[fname] = abs(float(fm.ir if COMBINATION_METHOD == "ir_weight" else fm.ic_mean))
            except Exception:
                ic_scores[fname] = 0.0

        return ic_scores

    # ── Stock Pool Resolution ───────────────────────────────────────────

    def _resolve_stock_pool(self) -> list:
        """Resolve stock pool reference to symbol list."""
        if not STOCK_POOL:
            return []

        from backend.core.db import query
        import json

        rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (STOCK_POOL, STOCK_POOL))
        if rows:
            symbols = rows[0]["symbols"]
            if isinstance(symbols, str):
                symbols = json.loads(symbols)
            return symbols
        return []

    # ── Portfolio Rebalancing ───────────────────────────────────────────

    def rebalance(self, target_stocks: dict, price_map: dict, trade_date: str) -> list:
        """Rebalance portfolio to target stock weights.

        Args:
            target_stocks: symbol -> score — stocks to hold
            price_map: symbol -> price — current prices
            trade_date: trade date string

        Returns:
            List of executed orders
        """
        target_symbols = set(target_stocks.keys())
        orders = []

        # 1. Sell positions not in target
        for symbol in list(self.positions.keys()):
            pos = self.positions[symbol]
            if symbol not in target_symbols and pos["qty"] > 0:
                # T+1: cannot sell shares bought today
                if pos.get("buy_date") != trade_date:
                    price = price_map.get(symbol, 0)
                    if price > 0:
                        proceeds = pos["qty"] * price * (1 - COST_RATE)
                        self.cash += proceeds
                        orders.append(dict(
                            date=trade_date,
                            symbol=symbol,
                            side="sell",
                            qty=pos["qty"],
                            price=price,
                            proceeds=round(proceeds, 2),
                            cost=round(pos["qty"] * price * COST_RATE, 2),
                            pnl=round((price - pos["avg_cost"]) * pos["qty"] - pos["qty"] * price * COST_RATE, 2),
                        ))
                        del self.positions[symbol]
                        self.trade_count += 1

        # 2. Buy target stocks with equal dollar allocation
        if target_symbols:
            alloc_capital = self.cash * 0.95  # 5% cash buffer
            per_stock = alloc_capital / len(target_symbols)
            for symbol in target_symbols:
                price = price_map.get(symbol, 0)
                if price > 0:
                    qty = (int(per_stock / price) // LOT_SIZE) * LOT_SIZE
                    if qty > 0:
                        cost = qty * price * (1 + COST_RATE)
                        if cost <= self.cash:
                            self.cash -= cost
                            if symbol in self.positions:
                                old = self.positions[symbol]
                                total_qty = old["qty"] + qty
                                old["avg_cost"] = (old["qty"] * old["avg_cost"] + qty * price) / total_qty
                                old["qty"] = total_qty
                            else:
                                self.positions[symbol] = dict(qty=qty, avg_cost=price, buy_date=trade_date)
                            orders.append(dict(
                                date=trade_date,
                                symbol=symbol,
                                side="buy",
                                qty=qty,
                                price=price,
                                cost=round(qty * price * COST_RATE, 2),
                                amount=round(qty * price, 2),
                            ))
                            self.trade_count += 1

        self.last_trade_date = trade_date
        return orders

    # ── Account State ──────────────────────────────────────────────────

    def get_total_value(self, price_map: dict) -> float:
        """Compute total account value (cash + positions)."""
        value = self.cash
        for symbol, pos in self.positions.items():
            current_price = price_map.get(symbol, pos["avg_cost"])
            value += pos["qty"] * current_price
        return value

    def get_positions_list(self, price_map: dict) -> list:
        """Get current positions as list."""
        result = []
        for symbol, pos in self.positions.items():
            current_price = price_map.get(symbol, pos["avg_cost"])
            result.append(dict(
                symbol=symbol,
                qty=pos["qty"],
                avg_cost=round(pos["avg_cost"], 4),
                current_price=current_price,
                market_value=round(pos["qty"] * current_price, 2),
                unrealized_pnl=round((current_price - pos["avg_cost"]) * pos["qty"], 2),
            ))
        return result
