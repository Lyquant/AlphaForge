"""PostgreSQL-backed experiment store.

Drop-in replacement for the SQLite-based ExperimentStore with:
- Full SQL search/filter/sort
- Tag system for organizing experiments
- Parent-child relationships for ablation studies
- Config diff between runs
- Automatic data migration from old JSON store

Usage:
    db = ExperimentDB()
    run_id = db.start_run("selection", "baseline_v1", {"lr": 0.001})
    db.log_metrics(run_id, {"sharpe": 1.2, "return": 0.15})
    db.end_run(run_id, "completed")
    runs = db.search_runs("selection", min_metrics={"sharpe": 1.0})
"""

import json
import logging
import uuid
from datetime import datetime, UTC

from backend.core.db import execute, execute_one, query

logger = logging.getLogger(__name__)

# Experiment presets
EXPERIMENT_RL_SELECTION = "rl_daily_selection"
EXPERIMENT_RL_TIMING = "rl_minute_timing"
EXPERIMENT_RL_DUAL = "rl_dual_layer"
EXPERIMENT_ML_RANKING = "ml_ranking"

EXPERIMENT_PRESETS = {
    "selection": EXPERIMENT_RL_SELECTION,
    "timing": EXPERIMENT_RL_TIMING,
    "dual": EXPERIMENT_RL_DUAL,
    "ranking": EXPERIMENT_ML_RANKING,
}


class ExperimentDB:
    """PostgreSQL-backed experiment store."""

    def __init__(self):
        logger.info("ExperimentDB: using PostgreSQL")

    # ── Experiment Management ──────────────────────────────────────────────

    def get_experiment_id(self, model_type: str) -> str:
        """Get experiment ID for a model type."""
        name = EXPERIMENT_PRESETS.get(model_type, EXPERIMENT_RL_SELECTION)

        row = execute_one("SELECT id FROM experiments WHERE name = %s", (name,))

        if row:
            return row["id"]
        # Create it
        eid = str(uuid.uuid4())[:8]
        execute(
            "INSERT INTO experiments (id, name, created_at) VALUES (%s, %s, %s)",
            (eid, name, datetime.now().isoformat())
        )
        return eid

    def create_experiment(self, name: str, description: str = "") -> str:
        """Create a new experiment."""
        eid = str(uuid.uuid4())[:8]
        execute(
            "INSERT INTO experiments (id, name, description, created_at) VALUES (%s, %s, %s, %s)",
            (eid, name, description, datetime.now().isoformat())
        )
        logger.info(f"Created experiment: {name} ({eid})")
        return eid

    def list_experiments(self) -> list[dict]:
        """List all experiments with run counts."""
        sql = """
            SELECT e.id, e.name, e.description, e.created_at,
                   COUNT(r.id) as run_count
            FROM experiments e LEFT JOIN runs r ON e.id = r.experiment_id
            GROUP BY e.id ORDER BY e.created_at DESC
        """
        return query(sql)

    def get_experiment(self, experiment_id: str = None, name: str = None) -> dict | None:
        """Get experiment by ID or name."""
        if experiment_id:
            row = execute_one("SELECT * FROM experiments WHERE id = %s", (experiment_id,))
        elif name:
            row = execute_one("SELECT * FROM experiments WHERE name = %s", (name,))
        else:
            return None
        return dict(row) if row else None

    # ── Run Management ─────────────────────────────────────────────────────

    def start_run(
        self,
        model_type: str,
        run_name: str,
        params: dict,
        tags: list[str] = None,
        parent_run_id: str = None,
        experiment_id: str = None,
    ) -> str:
        """Start a new training run."""
        if experiment_id:
            exp_id = experiment_id
            exp = self.get_experiment(experiment_id=exp_id)
            if not exp:
                exp_id = self.get_experiment_id(model_type)
                exp = self.get_experiment(experiment_id=exp_id)
        else:
            exp_id = self.get_experiment_id(model_type)
            exp = self.get_experiment(experiment_id=exp_id)
        run_id = str(uuid.uuid4())[:12]

        execute(
            """INSERT INTO runs
            (id, experiment_id, experiment_name, run_name, model_type, status,
             params_json, tags_json, parent_run_id, started_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (run_id, exp_id, exp["name"], run_name, model_type, "running",
             json.dumps(params), json.dumps(tags or []), parent_run_id,
             datetime.now().isoformat())
        )
        logger.info(f"Started run {run_id}: {run_name}")
        return run_id

    def log_metrics(self, run_id: str, metrics: dict, step: int = None):
        """Record metrics for a run."""
        row = execute_one(
            "SELECT metrics_json, curves_json FROM runs WHERE id = %s", (run_id,)
        )
        if not row:
            raise KeyError(f"Run {run_id} not found")

        existing = json.loads(row["metrics_json"])
        existing.update(metrics)

        execute(
            "UPDATE runs SET metrics_json = %s WHERE id = %s",
            (json.dumps(existing), run_id)
        )

        if step is not None:
            curves = json.loads(row["curves_json"]) if row["curves_json"] else {}
            for k, v in metrics.items():
                curves.setdefault(k, {})[str(step)] = v
            execute(
                "UPDATE runs SET curves_json = %s WHERE id = %s",
                (json.dumps(curves), run_id)
            )

    def log_artifact(self, run_id: str, path: str):
        """Record an artifact path."""
        row = execute_one(
            "SELECT artifacts_json FROM runs WHERE id = %s", (run_id,)
        )
        if not row:
            raise KeyError(f"Run {run_id} not found")
        artifacts = json.loads(row["artifacts_json"])
        artifacts.append(path)
        execute(
            "UPDATE runs SET artifacts_json = %s WHERE id = %s",
            (json.dumps(artifacts), run_id)
        )

    def end_run(self, run_id: str, status: str = "completed", error: str = ""):
        """End a run and populate run_metrics index."""
        row = execute_one(
            "SELECT started_at, metrics_json FROM runs WHERE id = %s", (run_id,)
        )
        if not row:
            return

        now = datetime.now(UTC)
        started = row["started_at"]
        if isinstance(started, str):
            started = datetime.fromisoformat(started)
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        duration = (now - started).total_seconds()

        execute(
            "UPDATE runs SET status = %s, completed_at = %s, error = %s, duration_seconds = %s WHERE id = %s",
            (status, now.isoformat(), error, duration, run_id)
        )

        # Populate run_metrics for fast searching
        metrics = json.loads(row["metrics_json"]) if row["metrics_json"] else {}
        for mname, mval in metrics.items():
            if isinstance(mval, (int, float)):
                execute(
                    "INSERT INTO run_metrics (run_id, metric_name, metric_value) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                    (run_id, mname, float(mval))
                )

        logger.info(f"Ended run {run_id}: {status} ({duration:.1f}s)")

    # ── Query Methods ──────────────────────────────────────────────────────

    def get_run(self, run_id: str) -> dict | None:
        """Get full run details."""
        row = execute_one("SELECT * FROM runs WHERE id = %s", (run_id,))
        if not row:
            return None
        return self._row_to_dict(row)

    def list_runs(
        self,
        experiment_id: str = None,
        model_type: str = None,
        status: str = None,
        limit: int = 50,
    ) -> list[dict]:
        """List runs with optional filters."""
        query_sql = "SELECT * FROM runs WHERE 1=1"
        params = []

        if experiment_id:
            query_sql += " AND experiment_id = %s"
            params.append(experiment_id)
        if model_type:
            query_sql += " AND model_type = %s"
            params.append(model_type)
        if status:
            query_sql += " AND status = %s"
            params.append(status)

        query_sql += " ORDER BY started_at DESC LIMIT %s"
        params.append(limit)

        return query(query_sql, tuple(params))

    def search_runs(
        self,
        model_type: str,
        metric_filter: dict = None,
        tag_filter: list[str] = None,
        name_pattern: str = None,
        min_metrics: dict = None,
        max_metrics: dict = None,
        order_by: str = "started_at",
        order_dir: str = "DESC",
        limit: int = 50,
    ) -> list[dict]:
        """Advanced search across runs."""
        query_sql = "SELECT r.* FROM runs r WHERE r.model_type = %s"
        params = [model_type]

        if name_pattern:
            query_sql += " AND r.run_name LIKE %s"
            params.append(f"%{name_pattern}%")

        if tag_filter:
            for tag in tag_filter:
                query_sql += " AND r.tags_json LIKE %s"
                params.append(f'%" {tag}"%')

        if metric_filter or min_metrics or max_metrics:
            conditions = []
            if min_metrics:
                for m, v in min_metrics.items():
                    conditions.append(
                        "EXISTS (SELECT 1 FROM run_metrics rm "
                        "WHERE rm.run_id = r.id AND rm.metric_name = %s AND rm.metric_value >= %s)"
                    )
                    params.extend([m, float(v)])
            if max_metrics:
                for m, v in max_metrics.items():
                    conditions.append(
                        "EXISTS (SELECT 1 FROM run_metrics rm "
                        "WHERE rm.run_id = r.id AND rm.metric_name = %s AND rm.metric_value <= %s)"
                    )
                    params.extend([m, float(v)])
            if metric_filter:
                for expr, v in metric_filter.items():
                    parts = expr.rsplit(" ", 1)
                    mname = parts[0] if len(parts) == 2 else expr
                    raw_op = parts[1] if len(parts) == 2 else "="
                    # Whitelist operators to prevent SQL injection
                    allowed_ops = {"=", ">", "<", ">=", "<=", "!="}
                    op = raw_op if raw_op in allowed_ops else "="
                    conditions.append(
                        f"EXISTS (SELECT 1 FROM run_metrics rm "
                        f"WHERE rm.run_id = r.id AND rm.metric_name = %s AND rm.metric_value {op} %s)"
                    )
                    params.extend([mname, float(v)])
            if conditions:
                query_sql += " AND " + " AND ".join(conditions)

        query_sql += f" ORDER BY r.{order_by} {order_dir} LIMIT %s"
        params.append(limit)

        return query(query_sql, tuple(params))

    def best_run(
        self,
        model_type: str,
        metric: str,
        direction: str = "max",
    ) -> dict | None:
        """Get the best run by a specific metric."""
        order = "DESC" if direction == "max" else "ASC"
        sql = f"""
            SELECT r.* FROM runs r
            JOIN run_metrics rm ON r.id = rm.run_id
            WHERE r.model_type = %s AND rm.metric_name = %s
            ORDER BY rm.metric_value {order} LIMIT 1
        """
        row = execute_one(sql, (model_type, metric))
        return self._row_to_dict(row) if row else None

    def config_diff(self, run_id_a: str, run_id_b: str) -> dict:
        """Compare parameters between two runs."""
        a = self.get_run(run_id_a)
        b = self.get_run(run_id_b)
        if not a or not b:
            return {}

        params_a = a.get("params", {})
        params_b = b.get("params", {})
        all_keys = set(params_a.keys()) | set(params_b.keys())

        diff = {"added": {}, "removed": {}, "changed": {}}
        for k in all_keys:
            if k not in params_a:
                diff["added"][k] = params_b[k]
            elif k not in params_b:
                diff["removed"][k] = params_a[k]
            elif params_a[k] != params_b[k]:
                diff["changed"][k] = {"before": params_a[k], "after": params_b[k]}

        return diff

    def add_tag(self, run_id: str, tag: str):
        """Add a tag to a run."""
        row = execute_one(
            "SELECT tags_json FROM runs WHERE id = %s", (run_id,)
        )
        if not row:
            raise KeyError(f"Run {run_id} not found")
        tags = json.loads(row["tags_json"])
        if tag not in tags:
            tags.append(tag)
            execute(
                "UPDATE runs SET tags_json = %s WHERE id = %s",
                (json.dumps(tags), run_id)
            )

    def remove_tag(self, run_id: str, tag: str):
        """Remove a tag from a run."""
        row = execute_one(
            "SELECT tags_json FROM runs WHERE id = %s", (run_id,)
        )
        if not row:
            return
        tags = json.loads(row["tags_json"])
        if tag in tags:
            tags.remove(tag)
            execute(
                "UPDATE runs SET tags_json = %s WHERE id = %s",
                (json.dumps(tags), run_id)
            )

    def add_notes(self, run_id: str, notes: str):
        """Add notes to a run (appends)."""
        row = execute_one(
            "SELECT notes FROM runs WHERE id = %s", (run_id,)
        )
        if not row:
            return
        existing = row["notes"]
        if existing:
            notes = existing + "\n---\n" + notes
        execute(
            "UPDATE runs SET notes = %s WHERE id = %s",
            (notes, run_id)
        )

    def get_training_curves(self, run_id: str) -> dict:
        """Get training curves (step -> metric -> value)."""
        row = execute_one(
            "SELECT curves_json FROM runs WHERE id = %s", (run_id,)
        )
        if not row:
            return {}
        return json.loads(row["curves_json"])

    # ── Utility ────────────────────────────────────────────────────────────

    def _row_to_dict(self, row) -> dict:
        """Convert row to dict, parsing JSON fields."""
        d = row  # already dict from PG
        for field in ("params_json", "metrics_json", "tags_json", "curves_json", "artifacts_json"):
            if d.get(field):
                d[field.replace("_json", "")] = json.loads(d[field])
            else:
                d[field.replace("_json", "")] = {}
            del d[field]
        return d
