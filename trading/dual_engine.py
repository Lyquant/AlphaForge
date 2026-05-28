"""Multi-account engine management — N live + N paper accounts.

Each account connects to its own MiniQMT instance, runs strategies independently,
and reports data separately.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from trading.config import ALL_ACCOUNTS
from trading.signal_store import SignalStore
from trading.strategy_runner import StrategyInfo, StrategyRunner
from trading.trading_engine import TradingEngine

logger = logging.getLogger(__name__)


@dataclass
class EngineSlot:
    """A single trading engine and its associated components."""
    account_id: str
    account_type: str  # "live" or "paper"
    name: str
    engine: TradingEngine
    signal_store: SignalStore
    runner: StrategyRunner
    scheduler: Optional["StrategyScheduler"] = field(default=None)  # type: ignore[name-defined]

    def start_scheduler(self):
        if self.scheduler:
            self.scheduler.start()
            logger.info(f"EngineSlot [{self.account_id}]: scheduler started")

    def stop_all(self):
        if self.scheduler:
            self.scheduler.stop()
        self.engine.stop_polling()
        logger.info(f"EngineSlot [{self.account_id}]: stopped")


class EngineManager:
    """Manages multiple trading engine slots.

    Usage:
        manager = EngineManager()
        manager.initialize(deploy_dir="/data/deployed")
        for slot in manager.slots.values():
            slot.start_scheduler()
    """

    def __init__(self):
        self.slots: dict[str, EngineSlot] = {}  # keyed by account_id

    def initialize(self, deploy_dir: str, base_session_id: int = 123456, xt_data=None, accounts: list[dict] | None = None):
        """Create EngineSlots from account config.

        If no accounts are explicitly configured, auto-detect MiniQMT live trading.
        """
        if accounts is None:
            accounts = ALL_ACCOUNTS

        # Auto-detect MiniQMT live trading when no accounts configured
        if not accounts:
            accounts = self._detect_miniqmt(xt_data)
            if not accounts:
                logger.warning("No accounts configured and MiniQMT not detected")
                return

        for i, acct in enumerate(accounts):
            account_id = acct["account_id"]
            account_type = acct.get("account_type", "live")
            qmt_path = acct.get("qmt_path") or None
            name = acct.get("name", account_id)

            self._create_slot(
                account_id=account_id,
                account_type=account_type,
                name=name,
                qmt_path=qmt_path,
                deploy_dir=deploy_dir,
                session_id=base_session_id + i,
                xt_data=xt_data,
            )

        logger.info(f"EngineManager: initialized {len(self.slots)} account(s)")

    @staticmethod
    def _detect_miniqmt(xt_data=None) -> list[dict]:
        """Auto-detect MiniQMT live trading session.

        Tries common MiniQMT installation paths and attempts to connect.
        Returns a list with one live account dict on success, empty list on failure.
        """
        import os

        common_paths = [
            r"C:\国金QMT_mini",
            r"C:\国金证券QMT交易终端",
            r"D:\国金QMT_mini",
            r"D:\国金证券QMT交易终端",
        ]
        qmt_path = None
        for p in common_paths:
            if os.path.isdir(p):
                qmt_path = p
                break

        if not qmt_path:
            logger.info("MiniQMT auto-detect: no common installation path found")
            return []

        # Try to connect with auto-detected path
        engine = TradingEngine(
            account_type="live",
            account_id="",  # MiniQMT uses default logged-in account
            session_id=88888,
            qmt_path=qmt_path,
        )
        if engine.connect():
            # Query account to get the actual account ID
            account_info = engine.query_account()
            acct_id = account_info.account_id if account_info else "live_miniqmt"
            name = f"MiniQMT Live ({qmt_path})"
            logger.info(f"MiniQMT auto-detected: {name}, account_id={acct_id}")
            return [{"account_id": acct_id, "account_type": "live", "qmt_path": qmt_path, "enabled": True, "name": name}]

        logger.info(f"MiniQMT auto-detect: connection failed for path {qmt_path}")
        return []

    def _create_slot(self, account_id: str, account_type: str, name: str,
                     qmt_path: str | None, deploy_dir: str, session_id: int, xt_data=None):
        """Create an EngineSlot for a single account."""
        signal_db = str(Path(deploy_dir).parent / f"signals_{account_id}.db")

        engine = TradingEngine(
            account_type=account_type,
            account_id=account_id,
            session_id=session_id,
            qmt_path=qmt_path,
        )
        connected = engine.connect()
        if not connected:
            logger.warning(f"TradingEngine ({account_id}) connect failed")

        signal_store = SignalStore(db_path=signal_db)
        runner = StrategyRunner(trading_engine=engine, signal_store=signal_store, xt_data=xt_data)

        from trading.scheduler import StrategyScheduler
        scheduler = StrategyScheduler(runner)

        # Load previously deployed strategies for this account
        runner.load_deployed_strategies(str(Path(deploy_dir) / account_id))

        # Load schedules from existing meta.json files
        self._load_schedules_from_deployed(str(Path(deploy_dir) / account_id), scheduler)

        slot = EngineSlot(
            account_id=account_id,
            account_type=account_type,
            name=name,
            engine=engine,
            signal_store=signal_store,
            runner=runner,
            scheduler=scheduler,
        )
        self.slots[account_id] = slot
        logger.info(f"EngineSlot [{account_id}] ({account_type}) created (connected={connected})")

    def get_slot(self, account_id: str) -> Optional[EngineSlot]:
        return self.slots.get(account_id)

    def get_slots_by_type(self, account_type: str) -> list[EngineSlot]:
        return [s for s in self.slots.values() if s.account_type == account_type]

    def get_slots_for_mode(self, execution_mode: str) -> list[EngineSlot]:
        """Return slots matching execution_mode. 'both' = all slots."""
        if execution_mode == "both":
            return list(self.slots.values())
        return self.get_slots_by_type(execution_mode)

    def get_slots_for_ids(self, account_ids: list[str]) -> list[EngineSlot]:
        """Return slots matching the given account IDs."""
        return [self.slots[aid] for aid in account_ids if aid in self.slots]

    def deploy_strategy(self, strategy_id: str, name: str, strategy_type: str,
                        config: dict, account_ids: list[str] | None = None,
                        execution_mode: str = "both", model_path: str = "") -> bool:
        """Deploy a strategy to specific accounts.

        Args:
            account_ids: explicit list of account IDs to deploy to.
                If None, falls back to execution_mode filter.
            execution_mode: "live"/"paper"/"both" — used when account_ids is None.
        """
        import json

        if model_path:
            config["model_path"] = model_path

        deploy_base = str(Path(__file__).resolve().parent.parent / "data" / "deployed")

        if account_ids:
            slots = self.get_slots_for_ids(account_ids)
        else:
            slots = self.get_slots_for_mode(execution_mode)

        any_ok = False
        for slot in slots:
            engine_deploy_dir = str(Path(deploy_base) / slot.account_id)
            target_dir = Path(engine_deploy_dir) / strategy_id
            target_dir.mkdir(parents=True, exist_ok=True)

            meta = {
                "strategy_id": strategy_id,
                "name": name,
                "strategy_type": strategy_type,
                "config": config,
                "account_id": slot.account_id,
                "deployed_at": __import__("datetime").datetime.now().isoformat(),
            }
            meta_path = target_dir / "meta.json"
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)

            info = StrategyInfo(strategy_id, name, strategy_type, config)
            slot.runner.register_strategy(info)

            # Auto-create schedule if schedule_config provided
            schedule_cfg = config.get("schedule")
            if schedule_cfg:
                trigger_type = schedule_cfg.get("type", "daily")
                slot.scheduler.add_schedule(strategy_id, trigger_type, schedule_cfg)
                logger.info(f"Scheduler: auto-created {trigger_type} schedule for {strategy_id}")

            logger.info(f"Deployed {name} ({strategy_type}) to {slot.account_id}")
            any_ok = True

        return any_ok

    def trigger_strategy(self, strategy_id: str, account_id: str | None = None) -> list[dict]:
        """Trigger strategy execution.

        If account_id is specified, run on that account only.
        Otherwise run on all accounts that have the strategy.
        """
        if account_id and account_id not in self.slots:
            logger.warning(f"trigger_strategy: account '{account_id}' not found")
            return []

        results = []
        targets = [self.slots[account_id]] if account_id else self.slots.values()

        for slot in targets:
            if strategy_id in slot.runner.strategies:
                signals = slot.runner.run_strategy(strategy_id)
                results.append({
                    "account_id": slot.account_id,
                    "strategy_id": strategy_id,
                    "signals_generated": len(signals),
                })
        return results

    def all_strategies(self, account_id: str | None = None) -> list[dict]:
        """Get strategy status across all accounts (or specific account)."""
        all_strategies = []
        targets = [self.slots[account_id]] if account_id and account_id in self.slots else self.slots.values()

        for slot in targets:
            for s in slot.runner.get_strategy_status():
                s["account_id"] = slot.account_id
                s["account_type"] = slot.account_type
                all_strategies.append(s)
        return all_strategies

    def switch_strategy_mode(self, strategy_id: str, new_mode: str) -> bool:
        """Switch execution mode for a strategy across all slots."""
        switched = False
        for slot in self.slots.values():
            if slot.runner.switch_strategy_mode(strategy_id, new_mode):
                switched = True
        return switched

    def all_schedules(self, account_id: str | None = None) -> list[dict]:
        """Get schedule status across all accounts."""
        all_schedules = []
        targets = [self.slots[account_id]] if account_id and account_id in self.slots else self.slots.values()

        for slot in targets:
            if slot.scheduler:
                for s in slot.scheduler.get_schedule_status():
                    s["account_id"] = slot.account_id
                    all_schedules.append(s)
        return all_schedules

    def query_signals(self, strategy_id: str = "", symbol: str = "",
                      account_id: str | None = None, limit: int = 100) -> list[dict]:
        """Query signals across accounts."""
        all_signals = []
        targets = [self.slots[account_id]] if account_id and account_id in self.slots else self.slots.values()

        for slot in targets:
            signals = slot.signal_store.query(
                strategy_id=strategy_id if strategy_id else None,
                symbol=symbol if symbol else None,
                limit=limit,
            )
            for s in signals:
                s["account_id"] = slot.account_id
            all_signals.extend(signals)
        return all_signals

    def list_accounts(self) -> list[dict]:
        """List all configured accounts with their status."""
        result = []
        for slot in self.slots.values():
            connected = slot.engine.connected
            pos_count = 0
            strat_count = len(slot.runner.strategies)
            if connected:
                try:
                    pos_count = len(slot.engine.query_positions())
                except Exception:
                    pos_count = 0
            result.append({
                "account_id": slot.account_id,
                "account_type": slot.account_type,
                "name": slot.name,
                "connected": connected,
                "strategy_count": strat_count,
                "position_count": pos_count,
            })
        return result

    @staticmethod
    def _load_schedules_from_deployed(deploy_dir: str, scheduler):
        """Load schedule entries from existing deployed meta.json files."""
        import json
        base = Path(deploy_dir)
        if not base.exists():
            return
        for meta_file in base.glob("*/meta.json"):
            try:
                with open(meta_file, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                schedule_cfg = meta.get("config", {}).get("schedule")
                if schedule_cfg:
                    strategy_id = meta["strategy_id"]
                    trigger_type = schedule_cfg.get("type", "daily")
                    scheduler.add_schedule(strategy_id, trigger_type, schedule_cfg)
                    logger.info(f"Schedule restored for {strategy_id} from {meta_file}")
            except Exception as e:
                logger.warning(f"Failed to load schedule from {meta_file}: {e}")

    def stop_all(self):
        for slot in self.slots.values():
            slot.stop_all()
        logger.info(f"EngineManager: stopped all {len(self.slots)} engine(s)")
