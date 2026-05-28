"""Model registry — PostgreSQL + TimescaleDB only.

Manages trained model records: versioning, metrics, active model selection.
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from backend.core.db import execute, execute_one, query

logger = logging.getLogger(__name__)


class ModelRegistry:
    """Model registry backed by PostgreSQL."""

    def __init__(self, registry_path: Optional[Path] = None):
        if registry_path is None:
            registry_path = Path(__file__).parent.parent / "data" / "models"
        self.registry_path = registry_path
        self.registry_path.mkdir(parents=True, exist_ok=True)
        logger.info("ModelRegistry: using PostgreSQL")

    # ── Record helpers ─────────────────────────────────────────────────

    def _row_to_dict(self, row: dict) -> dict:
        """Convert DB row, parsing JSON fields and serializing datetimes."""
        for field in ("qlib_config", "rl_config", "metrics", "training_history"):
            val = row.get(field)
            if isinstance(val, str):
                row[field] = json.loads(val) if val else {}
            elif val is None:
                row[field] = {}
        # Serialize datetime fields to ISO format strings
        for dt_field in ("created_at",):
            val = row.get(dt_field)
            if val is not None and hasattr(val, "isoformat"):
                row[dt_field] = val.isoformat()
        return row

    def _dict_to_row(self, d: dict) -> dict:
        """Convert dict to DB row, serializing JSON fields."""
        for field in ("qlib_config", "rl_config", "metrics", "training_history"):
            val = d.get(field)
            if isinstance(val, dict):
                d[field] = json.dumps(val)
            elif val is None:
                d[field] = "{}"
        return d

    # ── Public API ─────────────────────────────────────────────────────

    def register_model(
        self,
        model_id: str,
        name: str,
        model_type: str,
        version: str,
        qlib_config: dict,
        metrics: dict,
        path: str,
        description: str = "",
        rl_config: dict = None,
        training_history: dict = None,
    ) -> dict:
        """Register a new model."""
        execute(
            """INSERT INTO models
            (id, name, model_type, version, qlib_config, metrics, status, path, notes, rl_config, training_history)
            VALUES (%s,%s,%s,%s,%s,%s,'ready',%s,%s,%s,%s) ON CONFLICT (id) DO UPDATE SET
                name=EXCLUDED.name, model_type=EXCLUDED.model_type, version=EXCLUDED.version,
                qlib_config=EXCLUDED.qlib_config, metrics=EXCLUDED.metrics, path=EXCLUDED.path,
                notes=EXCLUDED.notes, rl_config=EXCLUDED.rl_config,
                training_history=EXCLUDED.training_history, status=EXCLUDED.status""",
            (
                model_id, name, model_type, version,
                json.dumps(qlib_config), json.dumps(metrics), path, description,
                json.dumps(rl_config or {}),
                json.dumps(training_history or {}),
            ),
        )
        logger.info(f"Registered model: {model_id} ({name} v{version})")
        return self.get_model(model_id)

    def get_model(self, model_id: str) -> Optional[dict]:
        """Get model record."""
        row = execute_one("SELECT * FROM models WHERE id = %s", (model_id,))
        return self._row_to_dict(row) if row else None

    def list_models(
        self,
        model_type: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[dict]:
        """List models with optional filters."""
        sql = "SELECT * FROM models WHERE 1=1"
        params = []
        if model_type:
            sql += " AND model_type = %s"
            params.append(model_type)
        if status:
            sql += " AND status = %s"
            params.append(status)
        sql += " ORDER BY created_at DESC"
        rows = query(sql, tuple(params))
        return [self._row_to_dict(r) for r in rows]

    def get_active_model(self, model_type: Optional[str] = None) -> Optional[dict]:
        """Get the currently active model for a type."""
        if model_type:
            row = execute_one(
                """SELECT m.* FROM active_models a
                   JOIN models m ON m.id = a.model_id
                   WHERE a.model_type = %s""",
                (model_type,),
            )
        else:
            row = execute_one(
                "SELECT m.* FROM active_models a JOIN models m ON m.id = a.model_id LIMIT 1",
            )
        return self._row_to_dict(row) if row else None

    def set_active_model(self, model_id: str, model_type: str, activated_by: str = ""):
        """Set the active model for a type."""
        row = execute_one("SELECT id FROM models WHERE id = %s", (model_id,))
        if not row:
            raise ValueError(f"Model {model_id} not found")
        execute(
            """INSERT INTO active_models (model_type, model_id, activated_by)
               VALUES (%s, %s, %s)
               ON CONFLICT (model_type) DO UPDATE SET
               model_id=EXCLUDED.model_id, activated_at=NOW(), activated_by=EXCLUDED.activated_by""",
            (model_type, model_id, activated_by),
        )
        logger.info(f"Set active {model_type} model to {model_id}")

    def update_metrics(self, model_id: str, metrics: dict):
        """Update model metrics."""
        row = execute_one("SELECT metrics FROM models WHERE id = %s", (model_id,))
        if not row:
            raise ValueError(f"Model {model_id} not found")
        existing = json.loads(row["metrics"]) if row["metrics"] else {}
        existing.update(metrics)
        execute(
            "UPDATE models SET metrics = %s WHERE id = %s",
            (json.dumps(existing), model_id),
        )

    def update_status(self, model_id: str, status: str):
        """Update model status."""
        execute(
            "UPDATE models SET status = %s WHERE id = %s",
            (status, model_id),
        )

    def delete_model(self, model_id: str):
        """Delete a model."""
        execute("DELETE FROM active_models WHERE model_id = %s", (model_id,))
        execute("DELETE FROM models WHERE id = %s", (model_id,))
        logger.info(f"Deleted model: {model_id}")


_registry: Optional["ModelRegistry"] = None


def get_registry() -> "ModelRegistry":
    """Get or create the global ModelRegistry singleton."""
    global _registry
    if _registry is None:
        _registry = ModelRegistry()
    return _registry
