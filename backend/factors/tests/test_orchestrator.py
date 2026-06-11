"""Tests for factor orchestrator — factor portfolio pipeline."""

import pytest


class TestOrchestrator:
    def test_orchestrator_module_exists(self):
        from backend.factors import orchestrator
        assert orchestrator is not None

    def test_orchestrator_has_portfolio_config(self):
        """Orchestrator should have PortfolioConfig class."""
        from backend.factors.orchestrator import PortfolioConfig
        assert PortfolioConfig is not None

    def test_orchestrator_has_portfolio_result(self):
        """Orchestrator should have PortfolioResult class."""
        from backend.factors.orchestrator import PortfolioResult
        assert PortfolioResult is not None

    def test_orchestrator_has_orchestrator_class(self):
        """Orchestrator should have FactorPortfolioOrchestrator class."""
        from backend.factors.orchestrator import FactorPortfolioOrchestrator
        assert FactorPortfolioOrchestrator is not None

    def test_orchestrator_can_be_instantiated(self):
        """Should be able to create an orchestrator instance."""
        from backend.factors.orchestrator import FactorPortfolioOrchestrator
        orch = FactorPortfolioOrchestrator()
        assert orch is not None


class TestOrchestratorConfig:
    def test_portfolio_config_defaults(self):
        from backend.factors.orchestrator import PortfolioConfig
        cfg = PortfolioConfig(factors=['momentum'])
        assert cfg.method == "equal_weight"
        assert cfg.top_n == 30
        assert cfg.initial_capital == 1_000_000.0
        assert cfg.commission_rate == 0.0003

    def test_portfolio_config_custom_values(self):
        from backend.factors.orchestrator import PortfolioConfig
        cfg = PortfolioConfig(
            factors=['momentum', 'value'],
            method='ic_weight',
            top_n=50,
            max_drawdown_pct=0.2,
        )
        assert cfg.method == 'ic_weight'
        assert cfg.top_n == 50
        assert cfg.max_drawdown_pct == 0.2
