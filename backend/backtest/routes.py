"""ML Pipeline API routes — experiment management, model registry, training."""

import os
import logging

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.backtest.experiment.store import ExperimentDB
from backend.backtest.experiment.comparator import RunComparator
from backend.backtest.model_registry import ModelRegistry
from backend.backtest.pipeline import TrainingPipeline

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ml", tags=["ml"])

# Global instances
_db: ExperimentDB | None = None
registry = ModelRegistry()
pipeline = TrainingPipeline()


def get_db() -> ExperimentDB:
    global _db
    if _db is None:
        _db = ExperimentDB()
    return _db


# ── Request models ──

class TrainingRequest(BaseModel):
    model_name: str
    model_type: str = "selection"
    config: dict = {}


class PipelineRunRequest(BaseModel):
    pipeline_type: str = "full"
    model_type: str = "selection"
    config: dict = {}


class CompareRequest(BaseModel):
    run_ids: list[str]


class SearchRequest(BaseModel):
    model_type: str = "selection"
    metric: str = ""
    direction: str = "max"
    tag_filter: list[str] = []
    limit: int = 50


# ── Experiments ──

@router.get("/experiments")
def list_experiments():
    """List all experiments."""
    db = get_db()
    return {"experiments": db.list_experiments()}


@router.post("/experiments")
def create_experiment(name: str, description: str = ""):
    """Create a new experiment."""
    db = get_db()
    eid = db.create_experiment(name, description)
    return {"experiment_id": eid, "name": name}


# ── Runs ──

@router.get("/runs")
def list_runs(model_type: str = "", status: str = "", experiment_id: str = "", limit: int = 50):
    """List training runs with filters."""
    db = get_db()
    runs = db.list_runs(
        experiment_id=experiment_id if experiment_id else None,
        model_type=model_type if model_type else None,
        status=status if status else None,
        limit=limit,
    )
    return {"runs": runs}


@router.get("/runs/search")
def search_runs(
    model_type: str = "selection",
    metric: str = "",
    direction: str = "max",
    tag: str = "",
    limit: int = 50,
):
    """Advanced run search."""
    db = get_db()
    filters = {}
    if metric:
        filters["metric_filter"] = {f"{metric} >": 0}
    if tag:
        filters["tag_filter"] = [tag]
    runs = db.search_runs(model_type, limit=limit, **filters)
    return {"runs": runs}


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    """Get run details."""
    db = get_db()
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"run": run}


@router.get("/runs/{run_id}/curves")
def get_run_curves(run_id: str):
    """Get training curves."""
    db = get_db()
    curves = db.get_training_curves(run_id)
    return {"run_id": run_id, "curves": curves}


@router.post("/runs/{run_id}/tag")
def add_tag(run_id: str, tag: str):
    """Add a tag to a run."""
    db = get_db()
    try:
        db.add_tag(run_id, tag)
        return {"status": "ok", "tag": tag}
    except KeyError:
        raise HTTPException(status_code=404, detail="Run not found")


@router.post("/runs/{run_id}/notes")
def add_notes(run_id: str, notes: str):
    """Add notes to a run."""
    db = get_db()
    db.add_notes(run_id, notes)
    return {"status": "ok"}


@router.delete("/runs/{run_id}")
def delete_run(run_id: str):
    """Delete a run."""
    from backend.core.db import execute
    execute("DELETE FROM run_metrics WHERE run_id = %s", (run_id,))
    execute("DELETE FROM runs WHERE id = %s", (run_id,))
    return {"status": "deleted"}


# ── Comparison ──

@router.post("/compare")
def compare_runs(req: CompareRequest):
    """Compare multiple runs side-by-side."""
    db = get_db()
    comp = RunComparator(db)
    return comp.compare(req.run_ids)


@router.get("/compare/config/{run_id_a}/{run_id_b}")
def compare_configs(run_id_a: str, run_id_b: str):
    """Config diff between two runs."""
    db = get_db()
    comp = RunComparator(db)
    return comp.compare_configs(run_id_a, run_id_b)


@router.get("/ranking/{model_type}/{metric}")
def metric_ranking(model_type: str, metric: str, top_n: int = 10, direction: str = "max"):
    """Rank runs by a metric."""
    db = get_db()
    comp = RunComparator(db)
    return {"ranking": comp.metric_ranking(model_type, metric, top_n, direction)}


@router.get("/sensitivity/{model_type}/{param_name}/{metric}")
def param_sensitivity(model_type: str, param_name: str, metric: str):
    """Parameter sensitivity analysis."""
    db = get_db()
    comp = RunComparator(db)
    return {"sensitivity": comp.parameter_sensitivity(model_type, param_name, metric)}


@router.get("/best/{model_type}/{metric}")
def best_run(model_type: str, metric: str, direction: str = "max"):
    """Get the best run by a metric."""
    db = get_db()
    run = db.best_run(model_type, metric, direction)
    return {"best": run}


# ── Model Registry ──

@router.get("/models")
def list_models(model_type: str = "", status: str = ""):
    """List registered models."""
    models = registry.list_models(
        model_type=model_type if model_type else None,
        status=status if status else None,
    )
    result = []
    for m in models:
        d = dict(m) if isinstance(m, dict) else m.__dict__
        created = d.get("created_at")
        result.append({
            "id": d["id"], "name": d["name"], "model_type": d["model_type"],
            "version": d["version"], "status": d["status"], "metrics": d["metrics"],
            "path": d["path"], "description": d.get("notes", ""),
            "created_at": created.isoformat() if hasattr(created, "isoformat") else str(created) if created else "",
        })
    return {"models": result}


@router.get("/models/active")
def get_active_model(model_type: str = ""):
    """Get currently active model."""
    model = registry.get_active_model(model_type=model_type if model_type else None)
    if not model:
        return {"active_model": None}
    d = dict(model) if isinstance(model, dict) else model.__dict__
    return {"active_model": {
        "id": d["id"], "name": d["name"],
        "version": d["version"], "metrics": d["metrics"],
    }}


@router.post("/models/{model_id}/activate")
def activate_model(model_id: str, model_type: str):
    """Activate a model."""
    try:
        registry.set_active_model(model_id, model_type)
        return {"status": "activated", "model_id": model_id}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/models/{model_id}")
def get_model(model_id: str):
    """Get model details."""
    model = registry.get_model(model_id)
    if not model:
        raise HTTPException(status_code=404, detail="Model not found")
    d = dict(model) if isinstance(model, dict) else model.__dict__
    created = d.get("created_at")
    return {
        "id": d["id"], "name": d["name"], "model_type": d["model_type"],
        "version": d["version"], "status": d["status"], "metrics": d["metrics"],
        "path": d["path"], "description": d.get("notes", ""),
        "created_at": created.isoformat() if hasattr(created, "isoformat") else str(created) if created else "",
    }


@router.get("/models/{model_id}/download")
async def download_model(model_id: str):
    """下载模型文件 (.pt)。"""
    model = registry.get_model(model_id)
    if not model:
        raise HTTPException(status_code=404, detail="Model not found")

    model_path = model.path
    if not model_path or not os.path.exists(model_path):
        alt = os.path.join("data", "models", f"{model.id}.pt")
        if os.path.exists(alt):
            model_path = alt
        else:
            raise HTTPException(status_code=404, detail=f"Model file not found at {model_path}")

    return FileResponse(model_path, filename=f"{model_id}.pt", media_type="application/octet-stream")


@router.delete("/models/{model_id}")
def delete_model(model_id: str):
    """Delete a model."""
    try:
        registry.delete_model(model_id)
        return {"status": "deleted", "model_id": model_id}
    except KeyError:
        raise HTTPException(status_code=404, detail="Model not found") from None


# ── Training Pipeline ──

@router.post("/pipeline/run")
def pipeline_run(req: PipelineRunRequest):
    """Run the training pipeline."""
    run_id = pipeline.run(
        pipeline_type=req.pipeline_type,
        model_type=req.model_type,
        config=req.config,
    )
    return {"run_id": run_id, "status": "started"}


@router.get("/pipeline/runs/{run_id}")
def pipeline_get_run(run_id: str):
    """Get pipeline run status."""
    run = pipeline.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Pipeline run not found")
    return {"run": run}


@router.get("/pipeline/runs")
def pipeline_list_runs(limit: int = 20):
    """List pipeline runs."""
    return {"runs": pipeline.list_runs(limit=limit)}
