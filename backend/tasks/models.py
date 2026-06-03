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


class TaskDetailResponse(TaskResponse):
    results: dict | None = None
