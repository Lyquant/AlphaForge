"""Training environment config management API.

Manages env metadata in PostgreSQL — actual code lives on the training worker.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.env_registry.registry import (
    EnvConfig,
    add_env,
    disable_env,
    enable_env,
    get_env,
    list_envs,
    seed_defaults,
    remove_env,
    update_env,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/training/envs", tags=["training-envs"])

# Seed default env configs on startup
seed_defaults()


class EnvCreate(BaseModel):
    name: str
    env_type: str = Field(..., description="rl, qlib, optuna, factor")
    description: str = ""
    params_schema: dict = Field(default_factory=dict)
    requires_gpu: bool = False
    tags: list[str] = Field(default_factory=list)


class EnvUpdate(BaseModel):
    description: str | None = None
    params_schema: dict | None = None
    requires_gpu: bool | None = None
    tags: list[str] | None = None


@router.get("", response_model=list[dict])
async def api_list_envs(type: str | None = None, enabled_only: bool = False):
    envs = list_envs()
    if type:
        envs = [e for e in envs if e.env_type == type]
    if enabled_only:
        envs = [e for e in envs if e.enabled]
    return [e.to_dict() for e in envs]


@router.get("/{name}")
async def api_get_env(name: str):
    env = get_env(name)
    if not env:
        raise HTTPException(status_code=404, detail=f"Environment {name} not found")
    return env.to_dict()


@router.post("", response_model=dict, status_code=201)
async def api_create_env(body: EnvCreate):
    config = EnvConfig(
        name=body.name, env_type=body.env_type,
        description=body.description,
        params_schema=body.params_schema,
        requires_gpu=body.requires_gpu,
        tags=body.tags,
    )
    add_env(config)
    return config.to_dict()


@router.put("/{name}")
async def api_update_env(name: str, body: EnvUpdate):
    updates = {k: v for k, v in body.model_dump(exclude_unset=True).items()}
    env = update_env(name, updates)
    if not env:
        raise HTTPException(status_code=404, detail=f"Environment {name} not found")
    return env.to_dict()


@router.delete("/{name}")
async def api_delete_env(name: str):
    if not remove_env(name):
        raise HTTPException(status_code=404, detail=f"Environment {name} not found")
    return {"status": "deleted", "name": name}


@router.post("/{name}/enable")
async def api_enable_env(name: str):
    env = enable_env(name)
    if not env:
        raise HTTPException(status_code=404, detail=f"Environment {name} not found")
    return env.to_dict()


@router.post("/{name}/disable")
async def api_disable_env(name: str):
    env = disable_env(name)
    if not env:
        raise HTTPException(status_code=404, detail=f"Environment {name} not found")
    return env.to_dict()


@router.post("/{name}/test")
async def api_test_env(name: str):
    """Test an environment by importing its module and checking dependencies."""
    env = get_env(name)
    if not env:
        raise HTTPException(status_code=404, detail=f"Environment {name} not found")

    result = {"name": name, "enabled": env.enabled, "status": "ok", "issues": []}

    # Check if module can be imported
    if env.module_path:
        try:
            import importlib
            mod = importlib.import_module(env.module_path)
            result["module"] = "loaded"
        except ImportError as e:
            result["module"] = "failed"
            result["issues"].append(f"Cannot import {env.module_path}: {e}")

    # Check dependencies
    for dep in (env.dependencies or []):
        try:
            import importlib
            importlib.import_module(dep)
        except ImportError:
            result["issues"].append(f"Missing dependency: {dep}")

    if result["issues"]:
        result["status"] = "warning"

    return result
