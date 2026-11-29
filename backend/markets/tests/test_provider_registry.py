"""The provider registry is the single source for per-market provider maps."""

from __future__ import annotations

from backend.markets import spec
from backend.markets.providers import registry


def test_quote_markets_match_the_configurable_sets():
    assert registry.quote_markets() == {
        "cn_a": ("eastmoney", "sina", "tencent"),
        "us": ("eastmoney",),
        "hk": ("eastmoney",),
        "forex": ("eastmoney", "exness"),
        "futures": ("eastmoney",),
        "crypto": ("binance", "gate"),
    }


def test_history_markets_match_the_stored_bar_sources():
    assert registry.history_markets() == {
        "us": ("eastmoney",),
        "hk": ("eastmoney",),
        "forex": ("eastmoney", "exness"),
        "futures": ("eastmoney",),
        "cn_a": ("baostock", "tushare"),
        "crypto": ("binance", "gate"),
    }


def test_market_spec_providers_are_derived_from_the_registry():
    for market in spec.REGISTRY.values():
        assert market.providers == registry.history_for(market.key), market.key


def test_exness_declares_its_credential_variables():
    item = registry.provider("exness")
    assert item is not None
    assert item.credential_env == ("EXNESS_API_KEY", "EXNESS_PRIVATE_KEY", "EXNESS_ACCOUNT_ID")


def test_every_registry_provider_has_a_label_and_at_least_one_market():
    for item in registry.PROVIDERS.values():
        assert item.label
        assert item.quote_markets or item.history_markets
