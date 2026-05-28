"""ML Experiment Management — SQLite-backed experiment tracking.

Replaces the JSON-based ExperimentStore with a SQLite database for:
- Fast search, filter, sort across thousands of runs
- Tag-based organization
- Parent-child run relationships (ablation tracking)
- Config diff between runs
- Artifact tracking with file paths
"""

from backend.backtest.experiment.store import ExperimentDB

__all__ = ["ExperimentDB"]
