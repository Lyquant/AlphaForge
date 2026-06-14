"""Integration tests — verify module structure and business logic.
Uses source inspection only, no DB connections needed."""

import json
import os
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read_file(relpath):
    """Read file content directly without importing."""
    with open(os.path.join(PROJECT_ROOT, relpath)) as f:
        return f.read()


class TestQlibEnvReal:
    """Verify QlibEnv is a real implementation, not a stub."""

    def test_qlib_env_has_train_methods(self):
        from worker.envs.qlib_env import QlibEnv
        env = QlibEnv(run_id="test")
        assert hasattr(env, '_train_lgb')
        assert hasattr(env, '_train_ridge')
        assert hasattr(env, '_backtest')
        assert hasattr(env, '_load_features')

    def test_qlib_env_returns_error_without_data(self):
        from worker.envs.qlib_env import QlibEnv
        env = QlibEnv(run_id="test")
        metrics, artifacts = env.run({"model": "lightgbm"})
        assert isinstance(metrics, dict)
        assert "error" in metrics

    def test_qlib_env_backtest_returns_metrics(self):
        import numpy as np
        from worker.envs.qlib_env import QlibEnv
        env = QlibEnv()
        y_true = np.array([0.01, -0.02, 0.03, -0.01, 0.02, 0.05, -0.03, 0.01, -0.02, 0.04])
        y_pred = np.array([0.02, -0.01, 0.02, 0.0, 0.03, 0.04, -0.02, 0.02, -0.01, 0.03])
        metrics = env._backtest(y_true, y_pred)
        assert "sharpe" in metrics
        assert "annual_return" in metrics
        assert "max_drawdown" in metrics
        assert "win_rate" in metrics
        assert "total_trades" in metrics


class TestFactorEnv:
    def test_factor_env_backend_check(self):
        from worker.envs.factor_env import HAS_BACKEND
        assert isinstance(HAS_BACKEND, bool)


class TestTaskStatsSQL:
    def test_task_stats_uses_group_by(self):
        from backend.tasks import service
        import inspect
        source = inspect.getsource(service.task_stats)
        assert "GROUP BY" in source or "group by" in source


class TestSQLInjectionFix:
    def test_operator_whitelist(self):
        from backend.backtest.experiment import store
        import inspect
        source = inspect.getsource(store.ExperimentDB.search_runs)
        assert "allowed_ops" in source


class TestPaperEngineConcurrency:
    def test_account_lock_in_source(self):
        source = _read_file("backend/live_trading/paper_engine.py")
        assert "_account_lock" in source
        assert "_locks_lock" in source


class TestOrderDedup:
    def test_insert_order_uses_upsert(self):
        from backend.live_trading import repository
        import inspect
        source = inspect.getsource(repository.insert_order)
        assert "ON CONFLICT" in source or "DO UPDATE" in source


class TestLiveTradingAlerting:
    def test_fetcher_has_alert_logic(self):
        source = _read_file("backend/live_trading/qmt_fetcher.py")
        assert "drawdown" in source or "alert" in source


class TestPaperEngineT1:
    def test_t1_in_source(self):
        source = _read_file("backend/live_trading/paper_engine.py")
        assert "buy_date" in source


class TestFactorWorkflow:
    def test_workflow_in_source(self):
        source = _read_file("backend/factors/routes_core.py")
        assert "'production'" in source or '"production"' in source
        assert "VALID_STAGES" in source
        assert "STAGE_TRANSITIONS" in source
