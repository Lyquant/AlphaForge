"""Provider registry — which sources exist and which one to use."""

from __future__ import annotations

from backend.datafeed.providers.baostock import BaostockProvider
from backend.datafeed.providers.tushare import TushareProvider

_PROVIDERS: dict[str, type] = {
    "baostock": BaostockProvider,
    "tushare": TushareProvider,
}

DEFAULT_PRIMARY = "baostock"
DEFAULT_FALLBACK = "tushare"


def get_provider(name: str):
    """Instantiate a provider by name, or None when unknown."""
    cls = _PROVIDERS.get(name)
    return cls() if cls else None


def provider_names() -> list[str]:
    return list(_PROVIDERS)


def provider_status() -> list[dict]:
    """Status of every registered source — installed, configured, last error."""
    return [cls().status().as_dict() for cls in _PROVIDERS.values()]


def resolve_provider_chain(primary: str = "") -> list[str]:
    """Ordered source chain: the primary first, then the configured fallback."""
    from backend.datafeed.config import get_data_setting

    primary = primary or get_data_setting("providers.primary", DEFAULT_PRIMARY)
    fallback = get_data_setting("providers.fallback", DEFAULT_FALLBACK)
    chain = [primary]
    if fallback and fallback not in chain:
        chain.append(fallback)
    return chain


__all__ = [
    "DEFAULT_FALLBACK",
    "DEFAULT_PRIMARY",
    "get_provider",
    "provider_names",
    "provider_status",
    "resolve_provider_chain",
]
