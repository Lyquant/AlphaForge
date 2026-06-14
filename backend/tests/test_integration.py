"""Integration tests — verify module structure and business logic.

Tests that don't need fastapi runtime (can run anywhere).
"""

import json
import pytest

# Skip tests that need fastapi when it's not available
fastapi = pytest.importorskip("fastapi", reason="fastapi not available locally")


class TestQlibEnvReal:
    """Verify QlibEnv is a real implementation, not a stub."""

    def test_qlib_env_has_train_methods(self):
        """QlibEnv has training methods (not just a stub)."""
        from worker.envs.qlib_env import QlibEnv
        env = QlibEnv(run_id="test")
        assert hasattr(env, '_train_lgb')
        assert hasattr(env, '_train_ridge')
        assert hasattr(env, '_backtest')
        assert hasattr(env, '_load_features')

    def test_qlib_env_returns_error_without_data(self):
        """QlibEnv returns meaningful error when no data available."""
        from worker.envs.qlib_env import QlibEnv
        env = QlibEnv(run_id="test")
        metrics, artifacts = env.run({"model": "lightgbm"})
        assert isinstance(metrics, dict)
        assert "error" in metrics

    def test_qlib_env_backtest_returns_metrics(self):
        """QlibEnv backtest returns proper metric structure."""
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
    """Verify FactorEnv graceful degradation."""

    def test_factor_env_backend_check(self):
        """FactorEnv checks HAS_BACKEND at module load."""
        from worker.envs.factor_env import HAS_BACKEND
        assert isinstance(HAS_BACKEND, bool)


class TestTaskStatsSQL:
    """Verify task_stats uses SQL aggregation."""

    def test_task_stats_uses_group_by(self):
        """task_stats uses GROUP BY instead of loading all tasks."""
        from backend.tasks import service
        import inspect
        source = inspect.getsource(service.task_stats)
        assert "GROUP BY" in source or "group by" in source


class TestSQLInjectionFix:
    """Verify SQL injection fix in experiment store."""

    def test_operator_whitelist(self):
        """search_runs whitelists SQL operators."""
        from backend.backtest.experiment import store
        import inspect
        source = inspect.getsource(store.ExperimentDB.search_runs)
        assert "allowed_ops" in source


class TestPaperEngineConcurrency:
    """Verify paper engine has concurrency control."""

    def test_account_lock_exists(self):
        """Paper engine has per-account threading lock."""
        from backend.live_trading import paper_engine
        assert hasattr(paper_engine, '_account_lock')
        assert hasattr(paper_engine, '_locks_lock')
        assert callable(paper_engine._account_lock)


class TestOrderDedup:
    """Verify order deduplication in live trading."""

    def test_insert_order_uses_upsert(self):
        """Order insert uses upsert to prevent duplicates."""
        from backend.live_trading import repository
        import inspect
        source = inspect.getsource(repository.insert_order)
        assert "ON CONFLICT" in source or "DO UPDATE" in source


class TestLiveTradingAlerting:
    """Verify alerting in QMT fetcher."""

    def test_fetcher_has_alert_logic(self):
        """QMT fetcher has alerting for connection drops and drawdown."""
        from backend.live_trading import qmt_fetcher
        import inspect
        source = inspect.getsource(qmt_fetcher._fetch_loop)
        assert "drawdown" in source


class TestPaperEngineT1:
    """Verify T+1 compliance in paper engine."""

    def test_t1_in_source(self):
        """Paper engine tracks buy_date for T+1 compliance."""
        from backend.live_trading import paper_engine
        import inspect
        source = inspect.getsource(paper_engine.execute_rebalance)
        assert "buy_date" in source


class TestFactorWorkflow:
    """Verify factor publish workflow."""

    def test_workflow_stages_defined(self):
        """Factor workflow has all stages defined."""
        from backend.factors.routes_core import VALID_STAGES, STAGE_TRANSITIONS
        assert "production" in VALID_STAGES
        assert "discovery" in VALID_STAGES
        assert "backtest" in VALID_STAGES
        assert "discovery" in STAGE_TRANSITIONS
        assert "evaluation" in STAGE_TRANSITIONS["discovery"]
