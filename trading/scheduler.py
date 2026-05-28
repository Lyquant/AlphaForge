"""Strategy Scheduler — 基于时间表的策略调度器。

支持触发条件：
- daily: 每日指定时间（如 09:25 开盘前）
- minute: 每分钟/5分钟触发
- manual: 手动触发
"""

import logging
import threading
import time
from datetime import datetime
from typing import Callable, Optional

from trading.strategy_runner import StrategyRunner

logger = logging.getLogger(__name__)


class ScheduleEntry:
    """单个策略调度条目。"""

    def __init__(self, strategy_id: str, trigger_type: str, trigger_config: dict):
        self.strategy_id = strategy_id
        self.trigger_type = trigger_type  # "daily", "minute", "manual"
        self.trigger_config = trigger_config  # e.g. {"time": "09:25", "interval_minutes": 5}
        self.enabled = True
        self.last_run: Optional[str] = None
        self.run_count = 0


class StrategyScheduler:
    """策略调度器。"""

    def __init__(self, strategy_runner: StrategyRunner):
        self.runner = strategy_runner
        self.schedules: list[ScheduleEntry] = []
        self._running = False
        self._lock = threading.Lock()

    def add_schedule(self, strategy_id: str, trigger_type: str, trigger_config: dict):
        entry = ScheduleEntry(strategy_id, trigger_type, trigger_config)
        with self._lock:
            self.schedules.append(entry)
        logger.info(f"Scheduler: added {trigger_type} schedule for {strategy_id}")

    def remove_schedule(self, strategy_id: str):
        with self._lock:
            self.schedules = [s for s in self.schedules if s.strategy_id != strategy_id]
        logger.info(f"Scheduler: removed schedule for {strategy_id}")

    def start(self):
        self._running = True
        t = threading.Thread(target=self._schedule_loop, daemon=True)
        t.start()
        logger.info("StrategyScheduler started")

    def stop(self):
        self._running = False
        logger.info("StrategyScheduler stopped")

    def trigger_manual(self, strategy_id: str) -> int:
        """手动触发指定策略。"""
        signals = self.runner.run_strategy(strategy_id)
        with self._lock:
            for s in self.schedules:
                if s.strategy_id == strategy_id:
                    s.last_run = datetime.now().isoformat()
                    s.run_count += 1
                    break
        return len(signals)

    def _schedule_loop(self):
        """主调度循环，每分钟检查一次。"""
        last_minute = ""
        while self._running:
            now = datetime.now()
            current_minute = now.strftime("%H:%M")

            if current_minute != last_minute:
                last_minute = current_minute
                if self._is_trading_time(now):
                    self._check_schedules(now, current_minute)
                else:
                    logger.debug(f"Scheduler: outside trading hours ({current_minute})")

            time.sleep(30)  # 每 30 秒检查一次

    def _is_trading_time(self, now: datetime) -> bool:
        """判断是否在交易时段。"""
        weekday = now.weekday()  # 0=Mon, 6=Sun
        if weekday >= 5:
            return False
        hhmm = now.hour * 100 + now.minute
        if 915 <= hhmm <= 1135 or 1250 <= hhmm <= 1505:
            return True
        return False

    def _check_schedules(self, now: datetime, current_minute: str):
        with self._lock:
            entries = list(self.schedules)

        for entry in entries:
            if not entry.enabled:
                continue

            should_run = False

            if entry.trigger_type == "daily":
                scheduled_time = entry.trigger_config.get("time", "09:25")
                if current_minute == scheduled_time:
                    should_run = True

            elif entry.trigger_type == "minute":
                interval = entry.trigger_config.get("interval_minutes", 5)
                hour_min = now.hour * 60 + now.minute
                if hour_min % interval == 0:
                    should_run = True

            if should_run:
                try:
                    signals = self.runner.run_strategy(entry.strategy_id)
                    entry.last_run = now.isoformat()
                    entry.run_count += 1
                    logger.info(f"Scheduler: {entry.strategy_id} triggered, {len(signals)} signals")
                except Exception as e:
                    logger.error(f"Scheduler: {entry.strategy_id} failed: {e}")

    def get_schedule_status(self) -> list[dict]:
        with self._lock:
            entries = list(self.schedules)
        return [
            {
                "strategy_id": s.strategy_id,
                "trigger_type": s.trigger_type,
                "trigger_config": s.trigger_config,
                "enabled": s.enabled,
                "last_run": s.last_run,
                "run_count": s.run_count,
            }
            for s in entries
        ]
