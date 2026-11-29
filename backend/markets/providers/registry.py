"""One registry for every market-data provider.

Before this module, "which provider can serve which market" was copied into
``quotes.MARKET_PROVIDERS``, ``history.MARKET_PROVIDERS``, ``MarketSpec.providers``
and the sync script — adding a provider meant editing all of them (Exness
touched five modules in one day). The tuples below are now the single source:
``quote_markets()`` / ``history_markets()`` derive the per-market maps, and
``MarketSpec.providers`` reads ``history_markets()`` at import time.

This registry stays declarative and imports no provider module, so
``markets.spec`` can read it without a cycle. Credential *values* never live
here — only the environment variable names (see also trading/brokers.py,
which registers execution-only brokers).

The two feed tables stay separate by design: ``history_feeds`` (queued,
reproducible bulk syncs into ``market_bars``) and ``quote_feeds`` (3-second
cached snapshots, never stored) have different mechanics even when they point
at the same provider.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    key: str
    label: str
    quote_markets: tuple[str, ...] = ()
    history_markets: tuple[str, ...] = ()
    credential_env: tuple[str, ...] = ()
    note: str = ""


PROVIDERS: dict[str, Provider] = {
    provider.key: provider
    for provider in (
        Provider(
            key="eastmoney",
            label="Eastmoney",
            quote_markets=("cn_a", "us", "hk", "forex", "futures"),
            history_markets=("us", "hk", "forex", "futures"),
            note="unofficial public endpoint; cn_a history goes through the Data module instead",
        ),
        Provider(
            key="sina",
            label="Sina",
            quote_markets=("cn_a",),
            note="also used at runtime as a US/FX quote fallback",
        ),
        Provider(
            key="tencent",
            label="Tencent",
            quote_markets=("cn_a",),
            note="also used at runtime as a US quote fallback",
        ),
        Provider(
            key="baostock",
            label="BaoStock",
            history_markets=("cn_a",),
            note="serves the Data module's dataset sync, not history_feeds directly",
        ),
        Provider(
            key="tushare",
            label="TuShare",
            history_markets=("cn_a",),
            note="serves the Data module's dataset sync, not history_feeds directly",
        ),
        Provider(
            key="binance",
            label="Binance",
            quote_markets=("crypto",),
            history_markets=("crypto",),
            note="public market-data host data-api.binance.vision; no API key",
        ),
        Provider(
            key="gate",
            label="Gate.io",
            quote_markets=("crypto",),
            history_markets=("crypto",),
            note="fallback when Binance fails",
        ),
        Provider(
            key="exness",
            label="Exness (FX/CFD)",
            quote_markets=("forex",),
            history_markets=("forex",),
            credential_env=("EXNESS_API_KEY", "EXNESS_PRIVATE_KEY", "EXNESS_ACCOUNT_ID"),
            note="signed Ed25519 Trader API; market data only, no execution adapter",
        ),
    )
}


def _by_market(attribute: str) -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {}
    for provider in PROVIDERS.values():
        for market in getattr(provider, attribute):
            names = out.setdefault(market, [])
            if provider.key not in names:
                names.append(provider.key)
    return {market: tuple(names) for market, names in out.items()}


def quote_markets() -> dict[str, tuple[str, ...]]:
    """{market: providers that can be configured as its realtime quote feed}."""
    return _by_market("quote_markets")


def history_markets() -> dict[str, tuple[str, ...]]:
    """{market: providers that can fill its stored bar history}."""
    return _by_market("history_markets")


def history_for(market: str) -> tuple[str, ...]:
    return history_markets().get(market, ())


def provider(key: str) -> Provider | None:
    return PROVIDERS.get(key)


__all__ = ["PROVIDERS", "Provider", "history_for", "history_markets", "provider", "quote_markets"]
