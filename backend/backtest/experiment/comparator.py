"""Run Comparator — compare multiple experiment runs side-by-side.

Usage:
    from backend.backtest.experiment.comparator import RunComparator
    comp = RunComparator(db)
    report = comp.compare(["run_id_1", "run_id_2", "run_id_3"])
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


class RunComparator:
    """Compare multiple training runs."""

    def __init__(self, db):
        """
        Args:
            db: ExperimentDB instance
        """
        self.db = db

    def compare(self, run_ids: list[str]) -> dict:
        """Compare multiple runs side-by-side.

        Returns:
            {
                "runs": [run_data, ...],
                "param_diff": {param_name: [values_per_run]},
                "metric_comparison": {metric_name: [values_per_run]},
                "curves": {metric_name: {run_name: {step: value}}},
                "summary": "best run by each metric"
            }
        """
        runs = []
        for rid in run_ids:
            run = self.db.get_run(rid)
            if run:
                runs.append(run)

        if len(runs) < 2:
            return {"error": "Need at least 2 runs to compare", "runs": runs}

        # Collect all parameter and metric keys
        all_param_keys = set()
        all_metric_keys = set()
        for run in runs:
            all_param_keys.update(run.get("params", {}).keys())
            all_metric_keys.update(run.get("metrics", {}).keys())

        # Build comparison tables
        param_diff = {}
        for key in sorted(all_param_keys):
            values = []
            for run in runs:
                values.append(run.get("params", {}).get(key, "—"))
            # Only include if values differ
            if len(set(str(v) for v in values)) > 1:
                param_diff[key] = values

        metric_comparison = {}
        for key in sorted(all_metric_keys):
            values = []
            for run in runs:
                val = run.get("metrics", {}).get(key)
                values.append(round(val, 4) if isinstance(val, float) else val)
            metric_comparison[key] = values

        # Build training curves comparison
        curves = {}
        for run in runs:
            run_curves = self.db.get_training_curves(run["id"])
            for metric_name, steps in run_curves.items():
                if metric_name not in curves:
                    curves[metric_name] = {}
                curves[metric_name][run["run_name"]] = steps

        # Summary: best run per metric
        summary = {}
        for metric in all_metric_keys:
            best_run = None
            best_val = None
            for run in runs:
                val = run.get("metrics", {}).get(metric)
                if val is None:
                    continue
                if best_val is None:
                    best_val = val
                    best_run = run["run_name"]
                else:
                    # Higher is better for most metrics
                    if val > best_val:
                        best_val = val
                        best_run = run["run_name"]
            if best_run:
                summary[metric] = {"best": best_run, "value": round(best_val, 4)}

        return {
            "runs": [{
                "id": r["id"],
                "run_name": r["run_name"],
                "status": r["status"],
                "model_type": r["model_type"],
                "started_at": r["started_at"],
                "duration_seconds": r.get("duration_seconds", 0),
            } for r in runs],
            "param_diff": param_diff,
            "metric_comparison": metric_comparison,
            "curves": curves,
            "summary": summary,
        }

    def compare_configs(self, run_id_a: str, run_id_b: str) -> dict:
        """Detailed config diff between two runs."""
        return self.db.config_diff(run_id_a, run_id_b)

    def metric_ranking(
        self,
        model_type: str,
        metric: str,
        top_n: int = 10,
        direction: str = "max",
    ) -> list[dict]:
        """Rank runs by a specific metric.

        Returns list of {rank, run_name, metric_value, params_summary}.
        """
        runs = self.db.search_runs(
            model_type=model_type,
            order_by="started_at",
            limit=200,
        )

        ranked = []
        for run in runs:
            val = run.get("metrics", {}).get(metric)
            if val is not None and isinstance(val, (int, float)):
                ranked.append({
                    "run_id": run["id"],
                    "run_name": run["run_name"],
                    "status": run["status"],
                    metric: round(val, 4),
                    "params": {k: v for k, v in list(run.get("params", {}).items())[:5]},
                })

        reverse = direction == "max"
        ranked.sort(key=lambda x: x[metric], reverse=reverse)

        for i, r in enumerate(ranked[:top_n]):
            r["rank"] = i + 1

        return ranked[:top_n]

    def parameter_sensitivity(
        self,
        model_type: str,
        param_name: str,
        metric: str,
    ) -> list[dict]:
        """Analyze how a parameter affects a metric across runs.

        Returns [{param_value, avg_metric, run_count, best_metric}].
        """
        runs = self.db.search_runs(
            model_type=model_type,
            order_by="started_at",
            limit=200,
        )

        groups = {}
        for run in runs:
            val = run.get("params", {}).get(param_name)
            mval = run.get("metrics", {}).get(metric)
            if val is None or mval is None:
                continue

            key = str(val)
            if key not in groups:
                groups[key] = []
            groups[key].append(mval)

        results = []
        for param_val, metrics in groups.items():
            if len(metrics) < 1:
                continue
            results.append({
                "param_value": param_val,
                "avg_metric": round(sum(metrics) / len(metrics), 4),
                "run_count": len(metrics),
                "best_metric": round(max(metrics), 4),
                "worst_metric": round(min(metrics), 4),
            })

        results.sort(key=lambda x: x["avg_metric"], reverse=True)
        return results
