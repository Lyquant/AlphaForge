"""训练流水线 — 端到端训练编排

流水线: 数据更新 → 因子重算 → 模型训练 → 模型评估 → 模型注册 → 信号生成
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

logger = logging.getLogger(__name__)


@dataclass
class PipelineStep:
    """流水线步骤"""

    name: str
    status: str = "pending"  # pending | running | completed | failed | skipped
    started_at: str | None = None
    completed_at: str | None = None
    error: str | None = None
    metadata: dict = field(default_factory=dict)


@dataclass
class PipelineRun:
    """一次完整的流水线执行"""

    id: str
    name: str
    pipeline_type: str  # "full" | "incremental"
    status: str = "pending"
    steps: list[PipelineStep] = field(default_factory=list)
    started_at: str | None = None
    completed_at: str | None = None
    error: str | None = None

    @property
    def progress(self) -> float:
        if not self.steps:
            return 0.0
        done = sum(1 for s in self.steps if s.status in ("completed", "skipped"))
        return round(done / len(self.steps) * 100, 1)


class TrainingPipeline:
    """训练流水线编排器"""

    def __init__(self):
        self._runs: list[PipelineRun] = []
        self._step_handlers: dict[str, Callable] = {}

        # 注册默认步骤
        self._register_default_steps()

    def _register_default_steps(self):
        """注册默认流水线步骤"""
        defaults = [
            "data_check",
            "data_update",
            "factor_recalc",
            "model_training",
            "model_evaluation",
            "model_registration",
            "signal_generation",
        ]
        for name in defaults:
            self._step_handlers[name] = None

    def register_handler(self, step_name: str, handler: Callable):
        """注册步骤处理器"""
        if step_name not in self._step_handlers:
            raise KeyError(f"Unknown step: {step_name}")
        self._step_handlers[step_name] = handler

    def run(
        self,
        pipeline_type: str = "full",
        model_type: str = "selection",
        config: dict | None = None,
    ) -> str:
        """运行训练流水线"""
        run_id = str(uuid.uuid4())[:8]
        run = PipelineRun(
            id=run_id,
            name=f"{pipeline_type}_{model_type}_{datetime.now().strftime('%Y%m%d_%H%M')}",
            pipeline_type=pipeline_type,
            status="running",
            started_at=datetime.now().isoformat(),
            steps=[PipelineStep(name=n) for n in self._step_handlers],
        )

        self._runs.append(run)
        logger.info(f"Pipeline run started: {run.name} ({run_id})")

        # Resolve default handlers for unregistered steps
        resolved = dict(self._step_handlers)
        if resolved.get("model_training") is None:
            resolved["model_training"] = self._default_training_handler
        if resolved.get("model_evaluation") is None:
            resolved["model_evaluation"] = self._default_evaluation_handler
        if resolved.get("model_registration") is None:
            resolved["model_registration"] = self._default_registration_handler
        # data_update and factor_recalc stay skipped if no handler

        # Shared state passed between default handlers via mutable config dict
        _step_results: dict[str, dict] = {}

        try:
            for step in run.steps:
                step.status = "running"
                step.started_at = datetime.now().isoformat()
                logger.info(f"  Step: {step.name}")

                handler = resolved.get(step.name)
                if handler is None:
                    step.status = "skipped"
                    step.completed_at = datetime.now().isoformat()
                    step.metadata["reason"] = "No handler registered"
                    continue

                # Merge shared step results into config for default handlers
                call_config = {**(config or {}), "_step_results": _step_results}
                result = handler(
                    pipeline_type=pipeline_type,
                    model_type=model_type,
                    config=call_config,
                )
                step.status = "completed"
                step.completed_at = datetime.now().isoformat()
                if result:
                    step.metadata = result if isinstance(result, dict) else {"result": result}
                    _step_results[step.name] = result

            run.status = "completed"

        except Exception as e:
            run.status = "failed"
            run.error = str(e)
            for step in run.steps:
                if step.status == "pending":
                    step.status = "skipped"
            logger.error(f"Pipeline run failed: {run.name} — {e}")

        finally:
            run.completed_at = datetime.now().isoformat()

        return run_id

    @staticmethod
    def _default_training_handler(pipeline_type: str, model_type: str, config: dict) -> dict:
        """Create a training task on the queue and return run metadata."""
        run_id = str(uuid.uuid4())[:8]
        # Training is dispatched to the worker via the task queue — no local execution
        task = {
            "id": f"PIPE-{run_id}",
            "name": f"pipeline-{pipeline_type}-{model_type}",
            "type": "training",
            "env": "rl",
            "status": "queued",
            "progress": 0,
            "priority": 0,
            "params": config.get("training_params", {}),
            "created_at": datetime.now().isoformat(),
            "started_at": None,
            "completed_at": None,
            "duration_seconds": None,
            "metrics": None,
            "error": None,
        }
        from backend.tasks.repository import insert_task_row
        insert_task_row(task)

        return {"run_id": run_id, "metrics": {"status": "queued"}, "artifacts": [], "task_id": task["id"]}

    @staticmethod
    def _default_evaluation_handler(pipeline_type: str, model_type: str, config: dict) -> dict:
        """Evaluate the trained model using backtest engine.

        Creates a backtest task in the queue for worker execution.
        The actual evaluation happens asynchronously on the worker.
        """
        from backend.tasks.service import create_task
        from backend.tasks.models import TaskCreate

        step_results = config.get("_step_results", {})
        training_result = step_results.get("model_training", {})
        model_path = training_result.get("artifacts", [""])[0] if training_result.get("artifacts") else ""
        training_metrics = training_result.get("metrics", {})

        if not model_path:
            return {"status": "skipped", "reason": "No model artifacts to evaluate"}

        # Create a backtest task for the worker to evaluate the trained model
        try:
            bt_task = create_task(TaskCreate(
                name=f"eval-{model_type}-{training_result.get('run_id', 'unknown')}",
                type="backtest",
                env="qlib" if model_type == "qlib" else "rl",
                params={
                    "model_path": model_path,
                    "model_type": model_type,
                    "training_metrics": training_metrics,
                    "action": "evaluate_model",
                },
                priority=0,
            ))
            return {
                "status": "queued",
                "metrics": {"status": "evaluation_queued"},
                "signal_count": 0,
                "backtest_task_id": bt_task.id,
            }
        except Exception as e:
            return {"status": "failed", "error": str(e)}

    @staticmethod
    def _default_registration_handler(pipeline_type: str, model_type: str, config: dict) -> dict:
        """Register trained model into ModelRegistry."""
        from backend.backtest.model_registry import get_registry

        registry = get_registry()
        model_name = config.get("model_name", f"model-{model_type}")

        # Pull metrics/artifacts from training step results
        step_results = config.get("_step_results", {})
        training_result = step_results.get("model_training", {})
        metrics = training_result.get("metrics", {})
        artifacts = training_result.get("artifacts", [])
        model_path = artifacts[0] if artifacts else ""
        run_id = training_result.get("run_id", str(uuid.uuid4())[:8])

        if not model_path:
            return {"status": "skipped", "reason": "No model artifacts from training"}

        model_id = registry.register_model(
            model_id=run_id,
            name=model_name,
            model_type=model_type,
            version="1.0",
            qlib_config={},
            metrics=metrics,
            path=model_path,
        )
        return {"model_id": model_id["id"] if isinstance(model_id, dict) else model_id.id}

    def get_run(self, run_id: str) -> dict | None:
        """获取流水线运行状态"""
        for run in self._runs:
            if run.id == run_id:
                return {
                    "id": run.id,
                    "name": run.name,
                    "pipeline_type": run.pipeline_type,
                    "status": run.status,
                    "progress": run.progress,
                    "started_at": run.started_at,
                    "completed_at": run.completed_at,
                    "error": run.error,
                    "steps": [
                        {
                            "name": s.name,
                            "status": s.status,
                            "started_at": s.started_at,
                            "completed_at": s.completed_at,
                            "error": s.error,
                            "metadata": s.metadata,
                        }
                        for s in run.steps
                    ],
                }
        return None

    def list_runs(self, limit: int = 20) -> list[dict]:
        """列出流水线运行"""
        result = []
        for run in reversed(self._runs):
            if len(result) >= limit:
                break
            result.append({
                "id": run.id,
                "name": run.name,
                "pipeline_type": run.pipeline_type,
                "status": run.status,
                "progress": run.progress,
                "started_at": run.started_at,
                "completed_at": run.completed_at,
            })
        return result
