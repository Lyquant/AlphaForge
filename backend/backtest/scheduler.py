"""训练调度器 — APScheduler 定时训练

支持：
- 每日收盘后定时训练
- 增量训练 vs 全量训练
- 训练依赖检查（数据就绪、因子更新）
- 训练失败告警
"""

import contextlib
import logging
import uuid
from collections.abc import Callable
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)


class TrainingJob:
    """训练任务记录"""

    __slots__ = (
        "id", "name", "model_type", "schedule_type",
        "cron_expr", "config_path", "last_run",
        "next_run", "status", "run_history", "enabled",
    )

    def __init__(
        self,
        name: str,
        model_type: str,
        schedule_type: str = "cron",
        cron_expr: str = "0 16 * * 1-5",  # 工作日 16:00
        config_path: str | None = None,
    ):
        self.id = str(uuid.uuid4())[:8]
        self.name = name
        self.model_type = model_type
        self.schedule_type = schedule_type
        self.cron_expr = cron_expr
        self.config_path = config_path
        self.last_run: dict | None = None
        self.next_run: str | None = None
        self.status = "idle"  # idle | running | completed | failed
        self.run_history: list[dict] = []
        self.enabled = True


class TrainingScheduler:
    """训练调度管理器"""

    def __init__(self):
        self._scheduler = BackgroundScheduler(daemon=True)
        self._jobs: dict[str, TrainingJob] = {}
        self._callbacks: dict[str, Callable] = {}
        self._data_check_fn: Callable | None = None

    def set_data_check(self, fn: Callable[[], bool]):
        """设置数据就绪检查函数"""
        self._data_check_fn = fn

    def check_data_ready(self) -> bool:
        """检查训练数据是否就绪"""
        if self._data_check_fn is None:
            return True  # Default: always ready
        return self._data_check_fn()

    def add_job(
        self,
        name: str,
        model_type: str,
        cron_expr: str = "0 16 * * 1-5",
        config_path: str | None = None,
        callback: Callable | None = None,
    ) -> TrainingJob:
        """添加定时训练任务"""
        job = TrainingJob(
            name=name,
            model_type=model_type,
            cron_expr=cron_expr,
            config_path=config_path,
        )
        self._jobs[job.id] = job
        if callback:
            self._callbacks[job.id] = callback

        # 解析 cron 表达式并注册到 APScheduler
        try:
            minute, hour, day, month, dow = cron_expr.split()
            trigger = CronTrigger(
                minute=minute,
                hour=hour,
                day=day,
                month=month,
                day_of_week=dow,
            )
            self._scheduler.add_job(
                self._execute_job,
                trigger,
                args=[job.id],
                id=f"training_{job.id}",
                replace_existing=True,
            )
            logger.info(f"Scheduled training job: {name} (cron: {cron_expr})")
        except (ValueError, Exception) as e:
            logger.warning(f"Failed to schedule {name}: {e}")

        return job

    def remove_job(self, job_id: str):
        """移除训练任务"""
        if job_id in self._jobs:
            del self._jobs[job_id]
        self._callbacks.pop(job_id, None)
        with contextlib.suppress(Exception):
            self._scheduler.remove_job(f"training_{job_id}")

    def toggle_job(self, job_id: str):
        """启用/禁用任务"""
        if job_id not in self._jobs:
            return
        job = self._jobs[job_id]
        job.enabled = not job.enabled
        if job.enabled:
            self._scheduler.resume_job(f"training_{job_id}")
        else:
            self._scheduler.pause_job(f"training_{job_id}")

    def trigger_now(self, job_id: str):
        """立即触发训练"""
        if job_id in self._jobs:
            self._execute_job(job_id)

    def _execute_job(self, job_id: str):
        """执行训练任务"""
        job = self._jobs.get(job_id)
        if not job or not job.enabled:
            return

        job.status = "running"
        run_start = datetime.now().isoformat()
        logger.info(f"Starting training job: {job.name} ({job.model_type})")

        # 1. 数据就绪检查
        if not self.check_data_ready():
            logger.warning(f"Data not ready, skipping job: {job.name}")
            job.status = "idle"
            job.last_run = {
                "started_at": run_start,
                "completed_at": datetime.now().isoformat(),
                "status": "skipped",
                "error": "Data not ready",
            }
            return

        try:
            # 2. 执行训练回调
            callback = self._callbacks.get(job_id)
            if callback:
                result = callback(
                    model_type=job.model_type,
                    config_path=job.config_path,
                )
                job.status = "completed"
                job.last_run = {
                    "started_at": run_start,
                    "completed_at": datetime.now().isoformat(),
                    "status": "completed",
                    "result": result,
                }
                job.run_history.append(job.last_run)
                logger.info(f"Training job completed: {job.name}")
            else:
                job.status = "idle"
                logger.warning(f"No callback for job: {job.name}")

        except Exception as e:
            job.status = "failed"
            job.last_run = {
                "started_at": run_start,
                "completed_at": datetime.now().isoformat(),
                "status": "failed",
                "error": str(e),
            }
            job.run_history.append(job.last_run)
            logger.error(f"Training job failed: {job.name} — {e}")

    def start(self):
        """启动调度器"""
        if not self._scheduler.running:
            self._scheduler.start()
            logger.info("Training scheduler started")

    def shutdown(self):
        """关闭调度器"""
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("Training scheduler stopped")

    def get_jobs(self) -> list[dict]:
        """获取所有任务状态"""
        result = []
        for job in self._jobs.values():
            result.append({
                "id": job.id,
                "name": job.name,
                "model_type": job.model_type,
                "cron_expr": job.cron_expr,
                "enabled": job.enabled,
                "status": job.status,
                "last_run": job.last_run,
                "run_count": len(job.run_history),
            })
        return result

    def get_job(self, job_id: str) -> dict | None:
        """获取单个任务"""
        job = self._jobs.get(job_id)
        if not job:
            return None
        return {
            "id": job.id,
            "name": job.name,
            "model_type": job.model_type,
            "cron_expr": job.cron_expr,
            "config_path": job.config_path,
            "enabled": job.enabled,
            "status": job.status,
            "last_run": job.last_run,
            "run_history": job.run_history[-10:],  # 最近10次
        }
