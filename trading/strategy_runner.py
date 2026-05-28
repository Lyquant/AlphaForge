"""Strategy Runner — 加载并执行策略/模型，统一输出 Signal 格式。

支持三种策略类型：
- FactorRunner: 因子排名选股
- MLRunner (RL): .pt 模型推理
- RuleRunner: Python 策略脚本
"""

import importlib.util
import logging
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import numpy as np

from trading.shared import OrderDirection, OrderPriceType, Signal
from trading.signal_store import SignalStore

logger = logging.getLogger(__name__)


class StrategyInfo:
    """策略元数据。"""

    def __init__(self, strategy_id: str, name: str, strategy_type: str, config: dict,
                 execution_mode: str = "both"):
        self.strategy_id = strategy_id
        self.name = name
        self.strategy_type = strategy_type  # "factor", "ml", "rule"
        self.config = config
        self.execution_mode = execution_mode  # "live", "paper", "both"
        self.universe: list[str] = config.get("universe", [])
        self.enabled: bool = config.get("enabled", True)
        self.last_run: Optional[str] = None
        self.last_error: Optional[str] = None
        self.run_count: int = 0

    def should_run_on_engine(self, account_type: str) -> bool:
        """判断此策略是否应该在指定引擎上运行。"""
        if self.execution_mode == "both":
            return True
        return self.execution_mode == account_type


class FactorPortfolioRunner:
    """因子组合策略：从后端拉取今日目标股票 → 对比持仓 → 生成调仓信号。

    工作流程：
    1. 调用后端 GET /api/paper/accounts/{id}/signals 获取今日目标股票
    2. 对比当前持仓，卖出不在目标中的股票
    3. 买入目标股票，按等权重分配资金
    """

    def __init__(self, backend_url: str = "", api_token: str = ""):
        self.backend_url = backend_url.rstrip("/")
        self.api_token = api_token

    def run(self, strategy: StrategyInfo, current_positions: Optional[dict] = None,
            xt_data=None) -> list[Signal]:
        """执行因子组合策略调仓。

        Args:
            strategy: 策略配置（需含 account_id, backend_url, api_token, stock_pool_id）
            current_positions: {symbol: position} 当前真实持仓
            xt_data: XtDataWrapper（用于获取实时价格）

        Returns:
            Signal 列表
        """
        config = strategy.config
        account_id = config.get("account_id", "")
        backend_url = config.get("backend_url", self.backend_url)
        api_token = config.get("api_token", self.api_token)
        stock_pool_id = config.get("stock_pool_id", "")

        if not account_id:
            logger.warning("FactorPortfolioRunner: no account_id configured")
            return []

        if not backend_url:
            logger.warning("FactorPortfolioRunner: no backend_url configured")
            return []

        # 1. 从后端拉取今日信号（后端已根据 stock_pool 过滤）
        import requests
        url = f"{backend_url}/api/paper/accounts/{account_id}/signals"
        if stock_pool_id:
            url += f"?stock_pool={stock_pool_id}"
        try:
            resp = requests.get(
                url,
                headers={"X-Api-Token": api_token} if api_token else {},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            logger.error(f"FactorPortfolioRunner: failed to fetch signals: {e}")
            return []

        if data.get("status") != "ok":
            logger.warning(f"FactorPortfolioRunner: backend returned status={data.get('status')}")
            return []

        targets = data.get("targets", [])
        if not targets:
            logger.info("FactorPortfolioRunner: no target stocks, sell all positions")
            target_symbols = set()
        else:
            target_symbols = {t["symbol"] for t in targets}

        signals = []
        now = datetime.now()

        # 2. 卖出不在目标中的持仓
        if current_positions:
            for symbol, pos in current_positions.items():
                if symbol not in target_symbols:
                    vol = getattr(pos, "volume", 0) if hasattr(pos, "volume") else pos.get("volume", 0)
                    if vol > 0:
                        signals.append(Signal(
                            strategy_id=strategy.strategy_id,
                            symbol=symbol,
                            direction=OrderDirection.SELL,
                            price_type=OrderPriceType.MARKET,
                            volume=vol,
                            timestamp=now,
                        ))

        # 3. 买入目标股票（等权重资金分配）
        if target_symbols:
            # 估算可用资金：从持仓和策略配置获取
            volume_per_stock = int(config.get("volume_per_stock", 0))
            cash_budget = config.get("cash_budget", 0)

            if volume_per_stock > 0:
                # 固定股数模式
                for sym in target_symbols:
                    signals.append(Signal(
                        strategy_id=strategy.strategy_id,
                        symbol=sym,
                        direction=OrderDirection.BUY,
                        price_type=OrderPriceType.MARKET,
                        volume=volume_per_stock,
                        timestamp=now,
                    ))
            elif cash_budget > 0:
                # 资金预算模式：需要实时价格来计算股数
                per_stock = cash_budget / len(target_symbols)
                price_map = data.get("prices", {})

                for sym in target_symbols:
                    price = price_map.get(sym, 0)
                    if price > 0:
                        vol = int(per_stock / price / 100) * 100  # 整手
                        if vol > 0:
                            signals.append(Signal(
                                strategy_id=strategy.strategy_id,
                                symbol=sym,
                                direction=OrderDirection.BUY,
                                price_type=OrderPriceType.MARKET,
                                volume=vol,
                                timestamp=now,
                            ))
                    else:
                        # 没有价格时使用默认股数
                        signals.append(Signal(
                            strategy_id=strategy.strategy_id,
                            symbol=sym,
                            direction=OrderDirection.BUY,
                            price_type=OrderPriceType.MARKET,
                            volume=100,
                            timestamp=now,
                        ))
            else:
                # 默认模式：每只 100 股
                for sym in target_symbols:
                    signals.append(Signal(
                        strategy_id=strategy.strategy_id,
                        symbol=sym,
                        direction=OrderDirection.BUY,
                        price_type=OrderPriceType.MARKET,
                        volume=100,
                        timestamp=now,
                    ))

        logger.info(f"FactorPortfolioRunner [{strategy.name}]: generated {len(signals)} signals, targets={target_symbols}")
        return signals


class FactorRunner:
    """因子策略：加载因子数据 → 排名选股 → 生成信号。"""

    def run(self, strategy: StrategyInfo, current_positions: Optional[dict] = None, data_path: Optional[str] = None) -> list[Signal]:
        """执行因子策略。

        Args:
            strategy: 策略配置
            current_positions: {symbol: position} 当前持仓，用于生成卖出信号
            data_path: 因子数据路径（Parquet）

        Returns:
            Signal 列表（含买入和卖出）
        """
        import pandas as pd

        config = strategy.config
        factor_file = config.get("factor_file", "")
        top_n = config.get("top_n", 10)
        direction = config.get("direction", "long")

        # Resolve stock_pool → symbols for filtering
        stock_pool_id = config.get("stock_pool_id", "")
        pool_symbols: list[str] = []
        if stock_pool_id:
            try:
                import requests
                backend_url = config.get("backend_url", "http://localhost:8200")
                resp = requests.get(f"{backend_url}/api/data/pools/{stock_pool_id}", timeout=5)
                if resp.status_code == 200:
                    pool_symbols = resp.json().get("symbols", [])
            except Exception:
                pass

        if not factor_file or not Path(factor_file).exists():
            logger.warning(f"FactorRunner: factor file not found at {factor_file}")
            return []

        df = pd.read_parquet(factor_file)
        df["date"] = pd.to_datetime(df["date"])

        # Filter by stock pool if resolved
        if pool_symbols:
            df = df[df["instrument"].isin(pool_symbols)]
            logger.info(f"FactorRunner [{strategy.name}]: filtered to {len(pool_symbols)} stocks from pool {stock_pool_id}")

        if not factor_file or not Path(factor_file).exists():
            logger.warning(f"FactorRunner: factor file not found at {factor_file}")
            return []

        df = pd.read_parquet(factor_file)
        df["date"] = pd.to_datetime(df["date"])
        today = datetime.now().date()
        latest = df[df["date"].dt.date == today]

        if latest.empty:
            logger.info(f"FactorRunner: no factor data for {today}, using latest available")
            latest = df.sort_values("date").tail(1)

        if latest.empty:
            return []

        signals = []
        scores_col = config.get("score_column", "momentum_20d")
        if scores_col not in latest.columns:
            numeric_cols = latest.select_dtypes(include=[np.number]).columns.tolist()
            scores_col = numeric_cols[0] if numeric_cols else None

        if scores_col and not latest[scores_col].isna().all():
            latest = latest.sort_values(scores_col, ascending=(direction == "long"))
            selected = latest.head(top_n)

            for _, row in selected.iterrows():
                signals.append(Signal(
                    strategy_id=strategy.strategy_id,
                    symbol=row["instrument"],
                    direction=OrderDirection.BUY,
                    price_type=OrderPriceType.LIMIT,
                    price=None,
                    volume=int(config.get("volume_per_stock", 100)),
                    timestamp=datetime.now(),
                ))

        # Generate SELL signals for positions no longer selected
        if current_positions:
            selected_symbols = set(selected["instrument"].tolist()) if not latest.empty else set()
            for symbol in current_positions:
                if symbol not in selected_symbols:
                    signals.append(Signal(
                        strategy_id=strategy.strategy_id,
                        symbol=symbol,
                        direction=OrderDirection.SELL,
                        price_type=OrderPriceType.LIMIT,
                        price=None,
                        volume=current_positions[symbol].get("volume", 100),
                        timestamp=datetime.now(),
                    ))

        logger.info(f"FactorRunner [{strategy.name}]: generated {len(signals)} signals")
        return signals


class MLRunner:
    """ML 策略（RL）：加载 .pt 模型 → actor 推理 → 生成信号。"""

    def __init__(self):
        self._models: dict[str, dict] = {}  # strategy_id -> {actor, config, ...}

    def set_data_source(self, xt_data_wrapper):
        """注入行情数据源。"""
        self.xt = xt_data_wrapper

    def load_model(self, strategy: StrategyInfo) -> bool:
        """加载 PyTorch 模型文件。"""
        import torch

        model_path = strategy.config.get("model_path", "")
        if not model_path or not Path(model_path).exists():
            logger.warning(f"MLRunner: model file not found at {model_path}")
            return False

        try:
            checkpoint = torch.load(model_path, map_location="cpu", weights_only=True)
            actor_state = checkpoint.get("actor", checkpoint)

            obs_dim = strategy.config.get("obs_dim", 60)
            action_dim = strategy.config.get("action_dim", 50)

            # Build actor network
            actor = torch.nn.Sequential(
                torch.nn.Linear(obs_dim, 128),
                torch.nn.ReLU(),
                torch.nn.Linear(128, 128),
                torch.nn.ReLU(),
                torch.nn.Linear(128, action_dim),
                torch.nn.Sigmoid(),
            )
            actor.load_state_dict(actor_state)
            actor.eval()

            self._models[strategy.strategy_id] = {
                "actor": actor,
                "config": strategy.config,
                "strategy": strategy,
            }
            logger.info(f"MLRunner: loaded model for {strategy.name}")
            return True
        except Exception as e:
            logger.error(f"MLRunner: failed to load model: {e}")
            return False

    def run(self, strategy: StrategyInfo, price_data: Optional[dict] = None) -> list[Signal]:
        """执行 ML 策略推理。

        Args:
            strategy: 策略配置
            price_data: 价格数据（用于构建 observation）

        Returns:
            Signal 列表
        """
        import torch

        if strategy.strategy_id not in self._models:
            if not self.load_model(strategy):
                return []

        model_data = self._models[strategy.strategy_id]
        actor = model_data["actor"]
        config = model_data["config"]

        top_n = config.get("top_n", 10)
        universe = strategy.universe

        # If no universe, try resolving stock_pool_id from config
        if not universe:
            stock_pool_id = config.get("stock_pool_id", "")
            if stock_pool_id:
                try:
                    import requests
                    backend_url = config.get("backend_url", "http://localhost:8200")
                    resp = requests.get(f"{backend_url}/api/data/pools/{stock_pool_id}", timeout=5)
                    if resp.status_code == 200:
                        universe = resp.json().get("symbols", [])
                        logger.info(f"MLRunner [{strategy.name}]: resolved {len(universe)} stocks from pool {stock_pool_id}")
                except Exception:
                    pass
        if not universe:
            logger.warning(f"MLRunner [{strategy.name}]: no universe configured")
            return []

        try:
            obs = self._build_observation(universe, config)
            if obs is None:
                logger.warning(f"MLRunner [{strategy.name}]: observation build failed")
                return []

            obs_t = torch.FloatTensor(obs)

            with torch.no_grad():
                action = actor(obs_t).numpy()

            # Select top N by action score
            indices = np.argsort(action)[-top_n:]
            signals = []
            for idx in indices:
                signals.append(Signal(
                    strategy_id=strategy.strategy_id,
                    symbol=universe[idx],
                    direction=OrderDirection.BUY,
                    price_type=OrderPriceType.LIMIT,
                    price=None,
                    volume=int(config.get("volume_per_stock", 100)),
                    timestamp=datetime.now(),
                ))

            logger.info(f"MLRunner [{strategy.name}]: generated {len(signals)} signals")
            return signals
        except Exception as e:
            logger.error(f"MLRunner [{strategy.name}]: inference failed: {e}")
            strategy.last_error = str(e)
            return []

    def _build_observation(self, universe: list[str], config: dict) -> Optional[np.ndarray]:
        """构建模型输入 observation。

        每只股票 N 维特征 + M 维市场全局特征：
        - 个股特征: 最近 N 日收益率序列、波动率、换手率等
        - 全局特征: 指数收益率、市场情绪、持仓特征等
        """
        n_features = config.get("obs_dim_per_stock", 5)
        market_dim = config.get("market_dim", 8)
        obs_dim = config.get("obs_dim", len(universe) * n_features + market_dim)

        features = []
        if hasattr(self, "xt") and self.xt and self.xt.connected:
            from datetime import datetime, timedelta
            end = datetime.now().strftime("%Y%m%d")
            start = (datetime.now() - timedelta(days=60)).strftime("%Y%m%d")
            for sym in universe:
                try:
                    bars = self.xt.get_daily(sym, start, end, adjust="front")
                    if bars and len(bars) >= 10:
                        closes = [b["close"] for b in bars[-30:]]
                        returns = [(closes[i] - closes[i - 1]) / closes[i - 1] for i in range(1, len(closes))]
                        vol = np.std(returns) * np.sqrt(252) if len(returns) > 1 else 0
                        vol_avg = np.mean([b.get("volume", 0) for b in bars[-10:]])
                        features.extend([
                            returns[-1] if returns else 0,  # 1日收益
                            np.mean(returns[-5:]) if len(returns) >= 5 else 0,  # 5日均收益
                            np.mean(returns[-20:]) if len(returns) >= 20 else 0,  # 20日均收益
                            float(vol),  # 年化波动率
                            float(vol_avg / 1e6) if vol_avg > 0 else 0,  # 归一化成交量
                        ])
                    else:
                        features.extend([0] * n_features)
                except Exception:
                    features.extend([0] * n_features)
        else:
            features = [0] * (len(universe) * n_features)

        # 全局市场特征（占位，后续可从指数数据填充）
        market_features = [0.0] * market_dim

        combined = features + market_features
        if len(combined) < obs_dim:
            combined += [0] * (obs_dim - len(combined))
        return np.array(combined[:obs_dim], dtype=np.float32)


class RuleRunner:
    """规则策略：加载并执行 Python 策略脚本，带路径验证和沙箱。"""

    _ALLOWED_DIR = Path(__file__).parent.parent / "data" / "strategies"

    def run(self, strategy: StrategyInfo) -> list[Signal]:
        script_path = strategy.config.get("script_path", "")
        if not script_path:
            logger.warning(f"RuleRunner: no script_path configured for {strategy.name}")
            return []

        script = Path(script_path).resolve()
        # Prevent path traversal: script must be within allowed directory
        if not str(script).startswith(str(self._ALLOWED_DIR.resolve())):
            logger.error(f"RuleRunner: script {script_path} is outside allowed directory")
            return []
        if not script.exists():
            logger.warning(f"RuleRunner: script not found at {script_path}")
            return []

        try:
            source = script.read_text()
            code_obj = compile(source, str(script), "exec")
            safe_globals = {
                "__builtins__": {
                    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
                    "enumerate": enumerate, "float": float, "int": int, "len": len,
                    "list": list, "map": map, "max": max, "min": min, "range": range,
                    "round": round, "set": set, "sorted": sorted, "str": str, "sum": sum,
                    "tuple": tuple, "zip": zip, "True": True, "False": False,
                    "None": None, "print": print,
                },
            }
            import numpy as np
            import pandas as pd
            safe_globals["np"] = np
            safe_globals["pd"] = pd

            local_ns = {}
            exec(code_obj, safe_globals, local_ns)

            if not hasattr(local_ns.get("run"), "__call__"):
                logger.error(f"RuleRunner: {strategy.name} has no run() function")
                return []

            result = local_ns["run"]({}, {}, {})

            signals = []
            raw_signals = result.get("signals", [])
            for sig in raw_signals:
                if isinstance(sig, Signal):
                    signals.append(sig)
                elif isinstance(sig, tuple) and len(sig) >= 2:
                    date, weights = sig[0], sig[1]
                    if isinstance(weights, dict):
                        for symbol, weight in weights.items():
                            if weight > 0:
                                signals.append(Signal(
                                    strategy_id=strategy.strategy_id,
                                    symbol=symbol,
                                    direction=OrderDirection.BUY,
                                    price_type=OrderPriceType.LIMIT,
                                    volume=int(strategy.config.get("volume_per_stock", 100)),
                                    timestamp=datetime.now(),
                                ))
            logger.info(f"RuleRunner [{strategy.name}]: generated {len(signals)} signals")
            return signals
        except Exception as e:
            logger.error(f"RuleRunner [{strategy.name}]: execution failed: {e}\n{traceback.format_exc()}")
            strategy.last_error = str(e)
            return []


class StrategyRunner:
    """统一策略运行入口。"""

    def __init__(self, trading_engine=None, signal_store: Optional[SignalStore] = None, xt_data=None):
        self.trading_engine = trading_engine
        self.signal_store = signal_store or SignalStore()
        self.strategies: dict[str, StrategyInfo] = {}
        self.deploy_dir: Optional[str] = None  # set by load_deployed_strategies()
        self.runners = {
            "factor": FactorRunner(),
            "factor_portfolio": FactorPortfolioRunner(),
            "ml": MLRunner(),
            "rule": RuleRunner(),
        }
        self.runners["ml"].set_data_source(xt_data)
        from trading.risk_control import RiskControl
        self.risk_control = RiskControl()

    def register_strategy(self, strategy: StrategyInfo):
        self.strategies[strategy.strategy_id] = strategy
        logger.info(f"StrategyRunner: registered {strategy.name} ({strategy.strategy_type})")

    def run_strategy(self, strategy_id: str) -> list[Signal]:
        """运行指定策略。"""
        if strategy_id not in self.strategies:
            logger.warning(f"StrategyRunner: strategy {strategy_id} not found")
            return []

        strategy = self.strategies[strategy_id]
        if not strategy.enabled:
            return []

        runner = self.runners.get(strategy.strategy_type)
        if runner is None:
            logger.error(f"StrategyRunner: unknown strategy type {strategy.strategy_type}")
            return []

        start = datetime.now()
        try:
            # factor_portfolio needs current positions for sell logic
            if strategy.strategy_type == "factor_portfolio" and self.trading_engine:
                try:
                    positions = self.trading_engine.query_positions()
                    pos_dict = {p.symbol: {"volume": p.volume} for p in positions}
                except Exception:
                    pos_dict = {}
                signals = runner.run(strategy, current_positions=pos_dict, xt_data=self.runners.get("ml").xt)
            else:
                signals = runner.run(strategy)
            strategy.last_run = datetime.now().isoformat()
            strategy.run_count += 1

            # 执行信号
            for sig in signals:
                self.signal_store.add_signal(
                    strategy_id=strategy.strategy_id,
                    symbol=sig.symbol,
                    direction=sig.direction.value,
                    price=sig.price,
                    price_type=sig.price_type.value,
                    volume=sig.volume,
                    status="generated",
                )

                if self.trading_engine and self.trading_engine.connected:
                    # 风控检查
                    account = self.trading_engine.query_account()
                    positions = self.trading_engine.query_positions()
                    pos_dict = {p.symbol: {"volume": p.volume, "current_price": p.current_price} for p in positions}
                    total_assets = account.total_assets if account else 0.0
                    # 用当前价格估算，如果信号没有价格
                    est_price = sig.price or 0.0
                    allowed, reason = self.risk_control.check(
                        symbol=sig.symbol,
                        direction=sig.direction.value,
                        price=est_price,
                        volume=sig.volume,
                        total_assets=total_assets,
                        positions=pos_dict,
                    )
                    if not allowed:
                        logger.warning(f"Risk control blocked order: {sig.symbol} — {reason}")
                        self.signal_store.add_signal(
                            strategy_id=strategy.strategy_id,
                            symbol=sig.symbol,
                            direction=sig.direction.value,
                            price=est_price,
                            price_type=sig.price_type.value,
                            volume=sig.volume,
                            status=f"blocked: {reason}",
                        )
                        continue

                    order_id = self.trading_engine.place_order(sig)
                    self.signal_store.add_signal(
                        strategy_id=strategy.strategy_id,
                        symbol=sig.symbol,
                        direction=sig.direction.value,
                        price=sig.price,
                        price_type=sig.price_type.value,
                        volume=sig.volume,
                        order_id=order_id,
                        status="executed" if order_id else "failed",
                    )

            elapsed = (datetime.now() - start).total_seconds()
            logger.info(f"StrategyRunner [{strategy.name}]: {len(signals)} signals in {elapsed:.2f}s")
            return signals
        except Exception as e:
            strategy.last_error = str(e)
            logger.error(f"StrategyRunner [{strategy.name}]: failed: {e}")
            return []

    def run_all(self) -> int:
        """运行所有已启用的策略。"""
        total = 0
        for sid, strategy in self.strategies.items():
            if strategy.enabled:
                signals = self.run_strategy(sid)
                total += len(signals)
        return total

    def get_strategy_status(self) -> list[dict]:
        return [
            {
                "strategy_id": s.strategy_id,
                "name": s.name,
                "strategy_type": s.strategy_type,
                "execution_mode": s.execution_mode,
                "enabled": s.enabled,
                "last_run": s.last_run,
                "last_error": s.last_error,
                "run_count": s.run_count,
            }
            for s in self.strategies.values()
        ]

    def deploy_strategy(self, strategy_id: str, name: str, strategy_type: str,
                        config: dict, deploy_dir: str,
                        execution_mode: str = "both") -> bool:
        """部署策略：保存配置到本地并注册。

        Args:
            strategy_id: 策略 ID
            name: 策略名称
            strategy_type: 策略类型 (factor/ml/rule)
            config: 策略配置 dict
            deploy_dir: 根部署目录（如 C:\\AlphaForge\\data\\deployed）
            execution_mode: 运行引擎 ("live", "paper", "both")

        Returns:
            是否部署成功
        """
        import json
        target_dir = Path(deploy_dir) / strategy_id
        target_dir.mkdir(parents=True, exist_ok=True)

        # 保存策略元信息
        meta = {
            "strategy_id": strategy_id,
            "name": name,
            "strategy_type": strategy_type,
            "config": config,
            "execution_mode": execution_mode,
            "deployed_at": datetime.now().isoformat(),
        }
        meta_path = target_dir / "meta.json"
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

        # 注册到运行时
        info = StrategyInfo(strategy_id, name, strategy_type, config, execution_mode=execution_mode)
        self.register_strategy(info)
        logger.info(f"StrategyRunner: deployed {name} ({strategy_type}, mode={execution_mode}) to {target_dir}")
        return True

    def load_deployed_strategies(self, deploy_dir: str):
        """从本地部署目录加载所有已部署策略。"""
        self.deploy_dir = deploy_dir
        import json
        base = Path(deploy_dir)
        if not base.exists():
            return
        for meta_file in base.glob("*/meta.json"):
            try:
                with open(meta_file, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                info = StrategyInfo(
                    strategy_id=meta["strategy_id"],
                    name=meta["name"],
                    strategy_type=meta["strategy_type"],
                    config=meta.get("config", {}),
                    execution_mode=meta.get("execution_mode", "both"),
                )
                self.register_strategy(info)
            except Exception as e:
                logger.warning(f"Failed to load deployed strategy from {meta_file}: {e}")

    def switch_strategy_mode(self, strategy_id: str, new_mode: str) -> bool:
        """Switch execution mode for a deployed strategy."""
        if strategy_id not in self.strategies:
            return False
        self.strategies[strategy_id].execution_mode = new_mode
        target_dir = Path(self.deploy_dir) / strategy_id / "meta.json"
        if target_dir.exists():
            import json
            with open(target_dir, "r", encoding="utf-8") as f:
                meta = json.load(f)
            meta["execution_mode"] = new_mode
            with open(target_dir, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
        logger.info(f"Strategy {strategy_id} mode switched to {new_mode}")
        return True
