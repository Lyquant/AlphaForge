"""Task Pydantic models."""
from __future__ import annotations

from pydantic import BaseModel, Field


class TaskCreate(BaseModel):
    name: str
    type: str = Field(..., description="Task type: training, backtest, hpo, factor_mining, factor_testing, factor_compute")
    params: dict = Field(default_factory=dict)
    env: str | None = Field(default=None, description="Training env name: rl, qlib, optuna, factor. Auto-inferred from type if not set.")
    priority: int = Field(default=0, ge=-10, le=10)


class TaskResponse(BaseModel):
    id: str
    name: str
    type: str
    env: str | None = None
    status: str
    progress: float
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    duration_seconds: float | None = None
    priority: int = 0
    params: dict = Field(default_factory=dict)
    metrics: dict | None = None
    error: str | None = None
    results: dict | None = None
    node_id: str | None = Field(default=None, description="Worker node ID executing the task")
    worker_name: str | None = Field(default=None, description="Worker node display name")
    # Structured progress info (during execution)
    progress_detail: TaskProgressDetail | None = None
    # Type-specific metrics views (after completion)
    rl_metrics: dict | None = None
    factor_metrics: dict | None = None


class TaskStatsByType(BaseModel):
    type: str
    total: int
    running: int
    completed: int
    failed: int


class TaskStats(BaseModel):
    total_tasks: int
    by_type: list[TaskStatsByType]
    by_status: dict[str, int]
    recent_completed: int
    avg_duration_by_type: dict[str, float]


class TaskProgressDetail(BaseModel):
    """Structured progress detail - common across all task types."""
    stage: str = ""              # "Data Loading", "Training", "IC Evaluation", "Mining"
    stage_progress: float = 0    # 0–100 within current stage
    detail: str = ""             # Human-readable: "Training 3/5 factors..."
    eta_seconds: float = 0       # Estimated remaining
    worker: dict | None = None   # {"cpu_pct": ..., "memory_pct": ...}


class TaskRLMetrics(BaseModel):
    """Training-specific metrics (RL task detail)."""
    algorithm: str = ""
    timesteps: int = 0
    obs_dim: int = 0
    action_dim: int = 0
    training_steps: int = 0
    loss_curve: list = Field(default_factory=list)
    reward_curve: list = Field(default_factory=list)
    total_return: float | None = None
    sharpe: float | None = None
    test_return: float | None = None
    test_sharpe: float | None = None


class TaskFactorMetrics(BaseModel):
    """Mining/testing-specific metrics (factor task detail)."""
    candidates_count: int = 0
    ic_mean: float | None = None
    ic_ir: float | None = None
    factors_processed: int = 0
    total_factors: int = 0


class TaskDetailResponse(TaskResponse):
    results: dict | None = None
    # Structured progress info (set during execution)
    progress_detail: TaskProgressDetail | None = None
    # Type-specific metrics views (set on completion)
    rl_metrics: TaskRLMetrics | None = None
    factor_metrics: TaskFactorMetrics | None = None
