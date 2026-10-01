"""Tests for compute gating — routes mounted/unmounted based on COMPUTE_ENABLED.

The env var is read once at module import time (routes.py uses
`is_compute_enabled()` to decide which sub-routers to include). Tests therefore
have to import the module fresh after setting the env var, since Python caches
modules.

Covers:
- Default behavior (env unset) is COMPUTE_ENABLED=true → compute routes present
- COMPUTE_ENABLED=false omits compute routes from the OpenAPI schema
- QlibStoreUnavailable is raised consistently when QLIB_PROVIDER_URI is unset
- provider_uri() has no machine-specific fallback (intentional — local dev
  must export the env var explicitly)
"""

from __future__ import annotations

import importlib
import os
import sys

import pytest


def _reload_factors_routes():
    """Re-import backend.factors.routes so it re-reads env vars at import time."""
    for mod in [
        "backend.factors.routes",
        "backend.factors.routes_core",
        "backend.factors.routes_compute",
        "backend.factors.routes_analysis",
        "backend.factors.routes_advanced",
        "backend.factors.routes_ingest",
        "backend.factors.routes_management",
        "backend.factors.routes_notifications",
        "backend.dashboard.app",
    ]:
        if mod in sys.modules:
            importlib.reload(sys.modules[mod])
        else:
            importlib.import_module(mod)


@pytest.fixture
def clean_env(monkeypatch):
    monkeypatch.delenv("COMPUTE_ENABLED", raising=False)
    monkeypatch.delenv("QLIB_PROVIDER_URI", raising=False)
    monkeypatch.delenv("REQUIRE_API_TOKEN", raising=False)
    monkeypatch.delenv("ALPHAFORGE_API_TOKEN", raising=False)


class TestProviderUriFallback:
    def test_no_env_var_raises(self, monkeypatch):
        monkeypatch.delenv("QLIB_PROVIDER_URI", raising=False)
        from backend.factors import market_data

        with pytest.raises(market_data.QlibStoreUnavailable) as exc_info:
            market_data.provider_uri()
        assert "QLIB_PROVIDER_URI" in str(exc_info.value)

    def test_with_env_var_returns_path(self, monkeypatch, tmp_path):
        monkeypatch.setenv("QLIB_PROVIDER_URI", str(tmp_path))
        from backend.factors import market_data

        assert market_data.provider_uri() == str(tmp_path)

    def test_tilde_is_expanded(self, monkeypatch):
        monkeypatch.setenv("QLIB_PROVIDER_URI", "~/qlib")
        from backend.factors import market_data

        result = market_data.provider_uri()
        assert "~" not in result, "tilde should be expanded"


class TestStoreFields:
    def test_returns_empty_when_qlib_unavailable(self, monkeypatch):
        monkeypatch.delenv("QLIB_PROVIDER_URI", raising=False)
        from backend.factors import market_data

        # Cloud deployment: store_fields gracefully returns [] so registration
        # can proceed without Qlib.
        assert market_data.store_fields() == []

    def test_unknown_fields_short_circuits_when_store_unreadable(self, monkeypatch):
        monkeypatch.delenv("QLIB_PROVIDER_URI", raising=False)
        from backend.factors import market_data

        assert market_data.unknown_fields("$close/Ref($close,20)-1") == []


class TestIsComputeEnabled:
    def test_default_true(self, monkeypatch):
        monkeypatch.delenv("COMPUTE_ENABLED", raising=False)
        from backend.factors import market_data

        assert market_data.is_compute_enabled() is True

    def test_explicit_false(self, monkeypatch):
        monkeypatch.setenv("COMPUTE_ENABLED", "false")
        from backend.factors import market_data

        assert market_data.is_compute_enabled() is False

    def test_explicit_true(self, monkeypatch):
        monkeypatch.setenv("COMPUTE_ENABLED", "true")
        from backend.factors import market_data

        assert market_data.is_compute_enabled() is True

    def test_truthy_variants(self, monkeypatch):
        from backend.factors import market_data

        for val in ("1", "yes", "TRUE", "True"):
            monkeypatch.setenv("COMPUTE_ENABLED", val)
            assert market_data.is_compute_enabled() is True, val

        for val in ("0", "no", "FALSE"):
            monkeypatch.setenv("COMPUTE_ENABLED", val)
            assert market_data.is_compute_enabled() is False, val


class TestRouteMounting:
    def test_compute_on_mounts_compute_routes(self, monkeypatch):
        monkeypatch.setenv("COMPUTE_ENABLED", "true")
        _reload_factors_routes()
        from backend.dashboard.app import app

        schema = app.openapi()
        paths = schema.get("paths", {})
        # /api/factor/compute/* should be in the schema when compute is on.
        compute_paths = [p for p in paths if "/compute" in p.lower()]
        assert any("compute" in p.lower() for p in paths), (
            f"expected compute routes, got: {[p for p in paths if 'compute' in p.lower()]}"
        )
        assert compute_paths, "expected /api/factor/compute/* in the schema"

    def test_compute_off_omits_compute_routes(self, monkeypatch):
        monkeypatch.setenv("COMPUTE_ENABLED", "false")
        _reload_factors_routes()
        from backend.dashboard.app import app

        schema = app.openapi()
        paths = set(schema.get("paths", {}).keys())
        # No /api/factor/compute/* and no /api/factor/analysis/* routes.
        assert not any("/compute" in p for p in paths), (
            f"compute routes should NOT be mounted when COMPUTE_ENABLED=false: "
            f"{[p for p in paths if '/compute' in p]}"
        )
        assert not any(p.endswith("/analysis") or "/decay-history" in p for p in paths), (
            "analysis routes should NOT be mounted when COMPUTE_ENABLED=false"
        )

    def test_ingest_routes_present_in_both_modes(self, monkeypatch):
        # /api/factor/batch and /api/factor/{name}/ic must be available in
        # BOTH local and cloud deployments — they are the cross-project
        # ingest surface.
        for mode in ("true", "false"):
            monkeypatch.setenv("COMPUTE_ENABLED", mode)
            _reload_factors_routes()
            from backend.dashboard.app import app

            schema = app.openapi()
            paths = set(schema.get("paths", {}).keys())
            assert "/api/factor/batch" in paths, f"missing /batch in mode={mode}"
            assert "/api/factor/{factor_name}/ic" in paths, (
                f"missing /ic in mode={mode}"
            )
