"""Generate factor portfolio strategy code from user config."""

import json
import logging
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

STRATEGIES_DIR = Path(__file__).parent / "factor_strategies"
STRATEGIES_DIR.mkdir(parents=True, exist_ok=True)

# Strategy template
TEMPLATE_PATH = STRATEGIES_DIR / "template.py"


def generate_strategy_code(
    name: str,
    factors: list[str],
    method: str = "equal_weight",
    top_n: int = 3,
    stock_pool: str = "",
    initial_capital: float = 1_000_000.0,
) -> tuple[str, str]:
    """Generate factor portfolio strategy Python code.

    Args:
        name: Strategy name (used for filename)
        factors: List of factor names
        method: Combination method (equal_weight / ic_weight / ir_weight)
        top_n: Number of stocks to hold
        stock_pool: Stock pool name or ID
        initial_capital: Initial capital

    Returns:
        (strategy_id, generated_code)
    """
    # Generate strategy ID
    strategy_id = f"factor_{uuid.uuid4().hex[:8]}"

    # Read template
    if TEMPLATE_PATH.exists():
        template = TEMPLATE_PATH.read_text()
    else:
        template = _get_inline_template()

    # Fill placeholders
    config = {
        "name": name,
        "factors": factors,
        "method": method,
        "top_n": top_n,
        "stock_pool": stock_pool,
        "initial_capital": initial_capital,
    }

    code = template.format(
        name=name,
        deployed_at=datetime.now().isoformat(),
        config_json=json.dumps(config, indent=2, ensure_ascii=False),
        factors=factors,
        method=method,
        top_n=top_n,
        stock_pool=stock_pool,
        initial_capital=initial_capital,
    )

    return strategy_id, code


def save_strategy(
    strategy_id: str,
    code: str,
    config: dict,
) -> Path:
    """Save strategy code to file.

    Args:
        strategy_id: Unique strategy ID
        code: Generated Python code
        config: Strategy configuration

    Returns:
        Path to saved file
    """
    # Save code
    code_path = STRATEGIES_DIR / f"{strategy_id}.py"
    code_path.write_text(code, encoding="utf-8")

    # Save config
    config_path = STRATEGIES_DIR / f"{strategy_id}.json"
    config["code_path"] = str(code_path)
    config["created_at"] = datetime.now().isoformat()
    config_path.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")

    logger.info(f"Saved factor strategy {strategy_id} to {code_path}")
    return code_path


def load_strategy_code(strategy_id: str) -> Optional[str]:
    """Load strategy code by ID."""
    code_path = STRATEGIES_DIR / f"{strategy_id}.py"
    if code_path.exists():
        return code_path.read_text(encoding="utf-8")
    return None


def load_strategy_config(strategy_id: str) -> Optional[dict]:
    """Load strategy config by ID."""
    config_path = STRATEGIES_DIR / f"{strategy_id}.json"
    if config_path.exists():
        return json.loads(config_path.read_text(encoding="utf-8"))
    return None


def list_strategies() -> list[dict]:
    """List all saved factor strategies."""
    strategies = []
    for config_path in STRATEGIES_DIR.glob("factor_*.json"):
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            strategy_id = config_path.stem
            strategies.append({
                "id": strategy_id,
                "name": config.get("name", ""),
                "factors": config.get("factors", []),
                "method": config.get("method", "equal_weight"),
                "top_n": config.get("top_n", 3),
                "stock_pool": config.get("stock_pool", ""),
                "initial_capital": config.get("initial_capital", 1000000),
                "created_at": config.get("created_at", ""),
            })
        except Exception as e:
            logger.warning(f"Failed to load strategy config {config_path}: {e}")
    return sorted(strategies, key=lambda x: x.get("created_at", ""), reverse=True)


def delete_strategy(strategy_id: str) -> bool:
    """Delete a strategy and its files."""
    code_path = STRATEGIES_DIR / f"{strategy_id}.py"
    config_path = STRATEGIES_DIR / f"{strategy_id}.json"

    deleted = False
    if code_path.exists():
        code_path.unlink()
        deleted = True
    if config_path.exists():
        config_path.unlink()
        deleted = True

    return deleted


def _get_inline_template() -> str:
    """Fallback inline template if template.py is missing."""
    return '''"""Factor Portfolio Strategy — auto-generated.

Generated at: {deployed_at}
Config: {config_json}
"""

import logging
from datetime import datetime, date
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ── Strategy Configuration ──────────────────────────────────────────
FACTOR_NAMES = {factors}
COMBINATION_METHOD = "{method}"
TOP_N = {top_n}
STOCK_POOL = "{stock_pool}"
INITIAL_CAPITAL = {initial_capital}

# Cost configuration (A-share defaults)
COMMISSION_RATE = 0.0003       # 万三
STAMP_DUTY_RATE = 0.0005       # 印花税 sell-side
SLIPPAGE_BPS = 3.0             # 滑点 3bps
LOT_SIZE = 100

# Risk configuration
MAX_DRAWDOWN_PCT = 0.15        # 回撤止损 15%
MAX_SINGLE_WEIGHT = 0.10       # 单票上限 10%
CASH_BUFFER = 0.05             # 现金缓冲 5%

# Price limit thresholds
LIMIT_PCT_MAIN = 0.099         # 主板 ~10%
LIMIT_PCT_CHINEXT = 0.199      # 创业板/科创板 ~20%


class FactorPortfolioStrategy:
    """Factor portfolio strategy — top-N stock selection with risk controls.

    Features:
    - Multi-factor combination (equal/IC/IR weight)
    - A-share trading rules (T+1, lot size, price limits)
    - Transaction cost modeling (commission + stamp duty + slippage)
    - Drawdown stop-loss monitoring
    - Suspension and price-limit filtering
    """

    def __init__(self, account_id: str):
        self.account_id = account_id
        self.name = "{name}"
        self.positions = {{}}
        self.cash = INITIAL_CAPITAL
        self.peak_value = INITIAL_CAPITAL
        self.current_drawdown = 0.0
        self.stop_loss_triggered = False
        self.trade_count = 0
        self.last_trade_date = None
        self._bar_cache = None  # Cached bar data for price limit detection
        self._bar_cache_date = None

    # ── Signal Computation ───────────────────────────────────────────

    def compute_signals(self, target_date: date) -> dict[str, float]:
        """Compute factor composite signals for the given date."""
        from backend.core.db import query
        from backend.factors.combiner import (
            combine_factors, cross_sectional_normalize, orthogonalize_factors,
        )

        symbols = self._resolve_stock_pool()
        placeholders = ",".join(["%s"] * len(FACTOR_NAMES))
        sql = (
            f"SELECT instrument, date, factor_name, factor_value "
            f"FROM factor_values "
            f"WHERE factor_name IN ({{{{placeholders}}}}) AND date = %s"
        )
        params = list(FACTOR_NAMES) + [target_date.isoformat()]
        if symbols:
            sym_ph = ",".join(["%s"] * len(symbols))
            sql += f" AND instrument IN ({{{{sym_ph}}}})"
            params.extend(symbols)

        rows = query(sql, tuple(params))
        if not rows:
            return {{}}

        df = pd.DataFrame(rows)
        pivot = df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")
        ic_scores = self._compute_ic_scores(pivot) if COMBINATION_METHOD != "equal_weight" else {{}}
        available = [c for c in FACTOR_NAMES if c in pivot.columns]
        if not available:
            return {{}}

        # Normalize and combine
        norm_data = cross_sectional_normalize(pivot[available])
        composite = combine_factors(norm_data, ic_scores=ic_scores, method=COMBINATION_METHOD)
        signals = composite.loc[target_date].dropna() if target_date in composite.index.get_level_values(0) else pd.Series(dtype=float)
        return dict(signals)

    def _compute_ic_scores(self, pivot):
        """Compute IC/IR scores from cached IC metrics (not real-time)."""
        from backend.core.db import query
        ic_scores = {{}}
        for fname in FACTOR_NAMES:
            if fname not in pivot.columns:
                continue
            # Use pre-computed IC metrics from factor_ic_metrics table
            rows = query(
                "SELECT ic_mean, ic_ir FROM factor_ic_metrics WHERE factor_name = %s LIMIT 1",
                (fname,),
            )
            if rows:
                r = rows[0]
                if COMBINATION_METHOD == "ir_weight":
                    ic_scores[fname] = abs(float(r.get("ic_ir", 0) or 0))
                else:
                    ic_scores[fname] = abs(float(r.get("ic_mean", 0) or 0))
            else:
                ic_scores[fname] = 0.0
        return ic_scores

    # ── Price Limit & Suspension Detection ───────────────────────────

    def _detect_price_limits(self, trade_date: str) -> tuple[set, set, set, dict]:
        """Detect suspended, limit-up, and limit-down stocks for the given date.

        Returns:
            (suspended_set, limit_up_set, limit_down_set, price_map)
        """
        from backend.core.db import query
        from datetime import datetime, timedelta

        all_symbols = list(self.positions.keys())
        if self._bar_cache_date != trade_date:
            symbols = list(set(all_symbols))
            if not symbols:
                return set(), set(), set(), {{}}

            # Load today's close and compute prev_close from yesterday's data
            ph = ",".join(["%s"] * len(symbols))
            rows = query(
                f"SELECT symbol, date, open, high, low, close, volume "
                f"FROM daily_bars WHERE date <= %s AND symbol IN ({{{{ph}}}}) "
                f"ORDER BY date DESC LIMIT %s",
                (trade_date,) + tuple(symbols) + (len(symbols) * 2,),
            )
            if not rows:
                self._bar_cache = pd.DataFrame()
                self._bar_cache_date = trade_date
                return set(), set(), set(), {{}}

            bar_df = pd.DataFrame(rows)
            bar_df["date"] = pd.to_datetime(bar_df["date"])
            # Compute prev_close as the previous row's close per symbol
            bar_df = bar_df.sort_values("date")
            bar_df["prev_close"] = bar_df.groupby("symbol")["close"].shift(1)
            # Keep only the latest row per symbol (the trade_date)
            latest = bar_df.groupby("symbol").last().reset_index()
            self._bar_cache = latest
            self._bar_cache_date = trade_date

        if self._bar_cache.empty:
            return set(), set(), set(), {{}}

        suspended = set()
        limit_up = set()
        limit_down = set()
        price_map = {{}}

        for _, row in self._bar_cache.iterrows():
            sym = row["symbol"]
            price = row["close"]
            vol = row.get("volume", 0)
            prev_close = row.get("prev_close", 0)

            price_map[sym] = price

            if vol is None or vol == 0:
                suspended.add(sym)
                continue

            if prev_close and prev_close > 0:
                change = (price - prev_close) / prev_close
                limit_pct = LIMIT_PCT_CHINEXT if sym.startswith(("30", "68")) else LIMIT_PCT_MAIN
                if change >= limit_pct:
                    limit_up.add(sym)
                if change <= -limit_pct:
                    limit_down.add(sym)

        return suspended, limit_up, limit_down, price_map

    # ── Cost Computation ─────────────────────────────────────────────

    def _compute_trade_cost(self, value: float, is_sell: bool = False) -> float:
        """Compute transaction cost for a single trade."""
        commission = value * COMMISSION_RATE
        commission = max(commission, 5.0)  # 最低收费 5 元
        slippage = value * SLIPPAGE_BPS / 1e4
        stamp_duty = value * STAMP_DUTY_RATE if is_sell else 0.0
        return commission + slippage + stamp_duty

    # ── Risk Monitoring ──────────────────────────────────────────────

    def check_drawdown_stop_loss(self) -> bool:
        """Check if drawdown stop-loss has been triggered."""
        total = self.get_total_value(self._get_cached_prices())
        if total > self.peak_value:
            self.peak_value = total
        if self.peak_value > 0:
            self.current_drawdown = (self.peak_value - total) / self.peak_value
        return self.current_drawdown >= MAX_DRAWDOWN_PCT

    def _get_cached_prices(self) -> dict:
        """Get latest known prices."""
        return getattr(self, '_last_price_map', {{}})

    # ── Stock Pool Resolution ────────────────────────────────────────

    def _resolve_stock_pool(self) -> list[str]:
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

    # ── Rebalance ────────────────────────────────────────────────────

    def rebalance(self, target_stocks: dict[str, float], price_map: dict[str, float], trade_date: str) -> list[dict]:
        """Rebalance portfolio to target stocks.

        Args:
            target_stocks: {{symbol: score}} from compute_signals
            price_map: {{symbol: price}} for current date
            trade_date: Current trading date

        Returns:
            List of executed orders
        """
        # Check drawdown stop-loss first
        self._last_price_map = price_map
        if self.check_drawdown_stop_loss() and not self.stop_loss_triggered:
            self.stop_loss_triggered = True
            logger.warning(f"[{{self.name}}] Drawdown stop-loss triggered on {{trade_date}} (DD={{self.current_drawdown:.2%}})")
            # Liquidate all positions
            return self._liquidate_all(price_map, trade_date)

        if self.stop_loss_triggered:
            return []  # Strategy is halted after stop-loss

        suspended, limit_up, limit_down, _ = self._detect_price_limits(trade_date)
        target_symbols = set(target_stocks.keys())

        orders = []

        # Sell positions not in target (respect T+1 and price limits)
        for symbol in list(self.positions.keys()):
            pos = self.positions[symbol]
            if symbol not in target_symbols and pos["qty"] > 0:
                if symbol in suspended or symbol in limit_down:
                    continue  # Cannot sell suspended or limit-down
                if pos.get("buy_date") == trade_date:
                    continue  # T+1: cannot sell today's purchase
                price = price_map.get(symbol, 0)
                if price > 0:
                    cost = self._compute_trade_cost(pos["qty"] * price, is_sell=True)
                    proceeds = pos["qty"] * price - cost
                    self.cash += proceeds
                    orders.append({{
                        "date": trade_date, "symbol": symbol, "side": "sell",
                        "qty": pos["qty"], "price": price, "cost": round(cost, 2),
                        "proceeds": round(proceeds, 2),
                    }})
                    del self.positions[symbol]
                    self.trade_count += 1

        # Buy target stocks with equal dollar allocation
        if target_symbols:
            alloc_capital = self.cash * (1 - CASH_BUFFER)
            per_stock = alloc_capital / len(target_symbols)
            for symbol, score in sorted(target_stocks.items(), key=lambda x: -x[1]):
                if len([s for s in self.positions if self.positions[s]["qty"] > 0]) >= TOP_N:
                    break
                if symbol in suspended or symbol in limit_up:
                    continue  # Cannot buy suspended or limit-up
                price = price_map.get(symbol, 0)
                if price <= 0:
                    continue
                qty = (int(per_stock / price) // LOT_SIZE) * LOT_SIZE
                if qty <= 0:
                    continue
                cost = self._compute_trade_cost(qty * price)
                total_cost = qty * price + cost
                if total_cost <= self.cash:
                    self.cash -= total_cost
                    self.positions[symbol] = {{"qty": qty, "avg_cost": price, "buy_date": trade_date}}
                    orders.append({{
                        "date": trade_date, "symbol": symbol, "side": "buy",
                        "qty": qty, "price": price, "cost": round(cost, 2),
                        "amount": round(qty * price, 2),
                    }})
                    self.trade_count += 1

        self.last_trade_date = trade_date
        return orders

    def _liquidate_all(self, price_map: dict[str, float], trade_date: str) -> list[dict]:
        """Liquidate all positions (stop-loss)."""
        suspended, limit_down, _, _ = self._detect_price_limits(trade_date)
        orders = []
        for symbol in list(self.positions.keys()):
            pos = self.positions[symbol]
            if pos["qty"] <= 0 or symbol in suspended or symbol in limit_down:
                continue
            price = price_map.get(symbol, 0)
            if price > 0:
                cost = self._compute_trade_cost(pos["qty"] * price, is_sell=True)
                proceeds = pos["qty"] * price - cost
                self.cash += proceeds
                orders.append({{
                    "date": trade_date, "symbol": symbol, "side": "sell",
                    "qty": pos["qty"], "price": price, "reason": "stop_loss",
                    "proceeds": round(proceeds, 2),
                }})
                del self.positions[symbol]
                self.trade_count += 1
        return orders

    # ── Portfolio Valuation ──────────────────────────────────────────

    def get_total_value(self, price_map: dict[str, float]) -> float:
        value = self.cash
        for symbol, pos in self.positions.items():
            current_price = price_map.get(symbol, pos["avg_cost"])
            value += pos["qty"] * current_price
        return value

    def get_positions_list(self, price_map: dict[str, float]) -> list[dict]:
        result = []
        for symbol, pos in self.positions.items():
            current_price = price_map.get(symbol, pos["avg_cost"])
            result.append({{
                "symbol": symbol, "qty": pos["qty"],
                "avg_cost": round(pos["avg_cost"], 4),
                "current_price": current_price,
                "market_value": round(pos["qty"] * current_price, 2),
                "unrealized_pnl": round((current_price - pos["avg_cost"]) * pos["qty"], 2),
                "buy_date": pos.get("buy_date", ""),
            }})
        return result
'''
