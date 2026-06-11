"""Training environment registry — DB-backed config for worker code sync.

PostgreSQL only. Actual env code lives on the training worker.
"""

from __future__ import annotations

import json
import logging

from backend.core.db import execute, execute_one, query

logger = logging.getLogger(__name__)


class EnvConfig:
    """Configuration for a single training environment — metadata pushed to workers."""

    def __init__(
        self,
        *,
        name: str,
        env_type: str,
        description: str = "",
        params_schema: dict | None = None,
        requires_gpu: bool = False,
        enabled: bool = True,
        tags: list[str] | None = None,
    ):
        self.name = name
        self.env_type = env_type
        self.description = description
        self.params_schema = params_schema or {}
        self.requires_gpu = requires_gpu
        self.enabled = enabled
        self.tags = tags or []

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "env_type": self.env_type,
            "description": self.description,
            "params_schema": self.params_schema,
            "requires_gpu": self.requires_gpu,
            "enabled": self.enabled,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, data: dict) -> EnvConfig:
        return cls(
            name=data["name"], env_type=data["env_type"],
            description=data.get("description", ""),
            params_schema=data.get("params_schema", {}),
            requires_gpu=data.get("requires_gpu", False),
            enabled=data.get("enabled", True),
            tags=data.get("tags", []),
        )

    @classmethod
    def from_row(cls, row: dict) -> EnvConfig:
        return cls(
            name=row["name"], env_type=row["env_type"],
            description=row.get("description", ""),
            params_schema=json.loads(row["params_schema"]) if isinstance(row.get("params_schema"), str) else (row.get("params_schema") or {}),
            requires_gpu=row.get("requires_gpu", False),
            enabled=row.get("enabled", True),
            tags=json.loads(row["tags"]) if isinstance(row.get("tags"), str) else (row.get("tags") or []),
        )


# ---------------------------------------------------------------------------
# Default env metadata (no code — workers have the implementations)
# ---------------------------------------------------------------------------

_DEFAULT_ENVS = [
    EnvConfig(name="rl", env_type="rl", description="RL training via stable-baselines3 (PPO/A2C/DQN)", requires_gpu=True, tags=["reinforcement-learning"]),
    EnvConfig(name="qlib", env_type="qlib", description="Qlib-based model training", tags=["quant"]),
    EnvConfig(name="optuna", env_type="optuna", description="Hyperparameter optimization via Optuna", tags=["hyperparameter"]),
    EnvConfig(name="factor", env_type="factor", description="Factor mining and computation", tags=["factor"]),
]


def seed_defaults() -> None:
    """Seed default env configs into PostgreSQL on first startup."""
    existing = query("SELECT COUNT(*) as c FROM environments")[0].get("c", 0)
    if existing > 0:
        return
    for env in _DEFAULT_ENVS:
        execute(
            """INSERT INTO environments
            (name, env_type, class_path, description, requires_gpu, enabled, tags, params_schema)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                env.name, env.env_type, "", env.description,
                env.requires_gpu, env.enabled,
                json.dumps(env.tags), json.dumps(env.params_schema),
            ),
        )
    logger.info("Seeded %d default environment configs", len(_DEFAULT_ENVS))


def list_envs() -> list[EnvConfig]:
    rows = query("SELECT * FROM environments")
    return [EnvConfig.from_row(r) for r in rows]


def get_env(name: str) -> EnvConfig | None:
    row = execute_one("SELECT * FROM environments WHERE name = %s", (name,))
    return EnvConfig.from_row(row) if row else None


def add_env(config: EnvConfig) -> EnvConfig:
    execute(
        """INSERT INTO environments
        (name, env_type, class_path, description, requires_gpu, enabled, tags, params_schema)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (name) DO UPDATE SET
        env_type=EXCLUDED.env_type, description=EXCLUDED.description,
        class_path=EXCLUDED.class_path, requires_gpu=EXCLUDED.requires_gpu, enabled=EXCLUDED.enabled,
        tags=EXCLUDED.tags, params_schema=EXCLUDED.params_schema""",
        (
            config.name, config.env_type, "", config.description,
            config.requires_gpu, config.enabled,
            json.dumps(config.tags), json.dumps(config.params_schema),
        ),
    )
    return config


# Columns that can be dynamically updated via the API.
# Kept in sync with the environments table schema.
_ALLOWED_UPDATE_COLUMNS = frozenset({
    "description", "params_schema", "requires_gpu", "tags",
})


def update_env(name: str, updates: dict) -> EnvConfig | None:
    if not updates:
        return get_env(name)
    # Whitelist column names to prevent SQL injection via f-string
    sets, vals = [], []
    for key, val in updates.items():
        if key not in _ALLOWED_UPDATE_COLUMNS:
            logger.warning(f"update_env: rejecting unknown column '{key}'")
            continue
        sets.append(f"{key} = %s")
        vals.append(json.dumps(val) if key in ("params_schema", "tags") else val)
    if not sets:
        return get_env(name)
    vals.append(name)
    execute(f"UPDATE environments SET {', '.join(sets)} WHERE name = %s", tuple(vals))
    return get_env(name)


def remove_env(name: str) -> bool:
    execute("DELETE FROM environments WHERE name = %s", (name,))
    return True


def enable_env(name: str) -> EnvConfig | None:
    execute("UPDATE environments SET enabled = TRUE WHERE name = %s", (name,))
    return get_env(name)


def disable_env(name: str) -> EnvConfig | None:
    execute("UPDATE environments SET enabled = FALSE WHERE name = %s", (name,))
    return get_env(name)
