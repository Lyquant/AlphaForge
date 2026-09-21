"""Additional tests for factor module — routes, data_loader, config."""

import numpy as np
import pandas as pd
import pytest

# ── Data Loader Tests ──

class TestDataLoader:
    def test_resolve_stock_pool_symbols_empty(self):
        from backend.factors.data_loader import _resolve_stock_pool_symbols
        result = _resolve_stock_pool_symbols("")
        assert result == []

    def test_resolve_stock_pool_symbols_not_found(self):
        from backend.factors.data_loader import _resolve_stock_pool_symbols
        result = _resolve_stock_pool_symbols("__nonexistent_pool__")
        assert result == []


# ── Config Tests ──

class TestConfig:
    def test_default_values(self):
        from backend.factors import config
        assert config.DEFAULT_TOP_N == 30
        assert config.DEFAULT_INITIAL_CAPITAL == 1_000_000
        assert config.DEFAULT_COMMISION_RATE == 0.0003
        assert config.MAX_NOTIFICATIONS == 200
        assert config.COMPUTE_POOL_WORKERS == 2
        assert config.ANALYSIS_POOL_WORKERS == 3

    def test_analysis_limits(self):
        from backend.factors import config
        assert config.MAX_ANALYSIS_SYMBOLS == 100
        assert config.MAX_FACTORS_PER_QUERY == 50
        assert config.DEFAULT_LOOKBACK_YEARS == 2


# ── Rate Limiter Tests ──

class TestRateLimiter:
    def test_basic_rate_limit(self):
        from backend.factors.rate_limiter import check_rate_limit
        # First request should be allowed
        allowed, info = check_rate_limit("test_ip_1", "/test", limit=5)
        assert allowed is True
        assert info["remaining"] == 4

    def test_rate_limit_exceeded(self):
        from backend.factors.rate_limiter import _rate_store, check_rate_limit
        # Clear state for this test
        _rate_store.clear()
        # Use up the limit
        for i in range(3):
            allowed, _ = check_rate_limit("test_ip_2", "/test2", limit=3)
            assert allowed is True
        # Next should be denied
        allowed, info = check_rate_limit("test_ip_2", "/test2", limit=3)
        assert allowed is False
        assert info["remaining"] == 0


# ── Routes Core Tests ──

class TestRoutesCore:
    def test_list_factors_returns_structure(self):
        """Test that list_factors returns the expected structure (may be empty)."""
        from backend.factors.routes_core import list_factors
        result = list_factors(limit=10)
        assert "factors" in result
        assert "total" in result
        assert isinstance(result["factors"], list)

    def test_get_factor_detail_not_found(self):
        """Test that getting a non-existent factor raises 404."""
        from fastapi import HTTPException

        from backend.factors.routes_core import get_factor_detail
        with pytest.raises(HTTPException) as exc_info:
            get_factor_detail("__nonexistent_factor__")
        assert exc_info.value.status_code == 404


# ── Notification Tests ──

class TestNotifications:
    def test_add_notification(self):
        from backend.factors.routes_notifications import _add_notification, _notifications
        _notifications.clear()
        notif = _add_notification("test", "Test", "Test message", "info")
        assert notif["type"] == "test"
        assert notif["title"] == "Test"
        assert len(_notifications) == 1

    def test_notification_store_limit(self):
        from backend.factors.routes_notifications import (
            _MAX_NOTIFICATIONS,
            _add_notification,
            _notifications,
        )
        _notifications.clear()
        # Add more than max
        for i in range(_MAX_NOTIFICATIONS + 10):
            _add_notification("test", f"Test {i}", "msg", "info")
        assert len(_notifications) <= _MAX_NOTIFICATIONS
