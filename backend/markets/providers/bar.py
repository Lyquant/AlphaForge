"""Concrete BarProvider wrappers around the venue clients."""

from __future__ import annotations

import pandas as pd

from backend.markets import spec
from backend.markets.providers import adjusted, binance, eastmoney, exness, gate
from backend.markets.providers.base import BarRequest

EASTMONEY_MARKETS = ("us", "hk", "forex", "futures")


class EastmoneyBarProvider:
    key = "eastmoney"
    markets = EASTMONEY_MARKETS
    intervals = spec.EASTMONEY_INTERVALS

    def fetch_bars(self, request: BarRequest) -> pd.DataFrame:
        secid = str(
            request.meta.get("eastmoney_secid")
            or eastmoney.secid_for(
                request.market, request.symbol, request.exchange_id, request.meta
            )
        )
        if request.interval == "1d":
            return eastmoney.fetch_daily(secid, request.start, request.end)
        return adjusted.fetch_eastmoney_intraday(
            request.market, request.symbol, secid, request.interval, request.start, request.end
        )

    def list_instruments(self, market: str, limit: int) -> list[dict]:
        return eastmoney.list_instruments(market, limit=limit)


class BinanceBarProvider:
    key = "binance"
    markets = ("crypto",)
    intervals = spec.INTERVALS

    def fetch_bars(self, request: BarRequest) -> pd.DataFrame:
        return binance.fetch_daily(
            request.symbol, request.start, request.end, interval=request.interval
        )

    def list_instruments(self, market: str, limit: int) -> list[dict]:
        return binance.list_instruments(limit=limit)


class GateBarProvider:
    key = "gate"
    markets = ("crypto",)
    intervals = spec.INTERVALS

    def fetch_bars(self, request: BarRequest) -> pd.DataFrame:
        return gate.fetch_daily(
            request.symbol, request.start, request.end, interval=request.interval
        )

    def list_instruments(self, market: str, limit: int) -> list[dict]:
        return []


class BrokerBarProvider:
    key = "broker"
    markets = tuple(spec.REGISTRY)
    intervals = spec.INTERVALS

    def fetch_bars(self, request: BarRequest) -> pd.DataFrame:
        from backend.trading import broker_data

        return broker_data.fetch_bars(
            request.market,
            request.symbol,
            request.start,
            request.end,
            request.interval,
            broker_id=str(request.meta.get("broker_id") or ""),
        )

    def list_instruments(self, market: str, limit: int) -> list[dict]:
        from backend.trading import broker_data

        return broker_data.list_instruments(market, limit=limit)


class ExnessBarProvider:
    key = "exness"
    markets = ("forex",)
    intervals = spec.INTERVALS

    def fetch_bars(self, request: BarRequest) -> pd.DataFrame:
        return exness.fetch_daily(
            request.symbol, request.start, request.end, interval=request.interval
        )

    def list_instruments(self, market: str, limit: int) -> list[dict]:
        return exness.list_instruments(limit=limit, market=market)


BAR_PROVIDERS = {
    provider.key: provider
    for provider in (
        EastmoneyBarProvider(),
        BrokerBarProvider(),
        BinanceBarProvider(),
        GateBarProvider(),
        ExnessBarProvider(),
    )
}


def bar_provider(key: str):
    return BAR_PROVIDERS.get(str(key or ""))


def provider_status() -> list[dict]:
    return [
        {
            "key": provider.key,
            "markets": list(provider.markets),
            "intervals": list(provider.intervals),
        }
        for provider in BAR_PROVIDERS.values()
    ]


__all__ = [
    "BAR_PROVIDERS",
    "BinanceBarProvider",
    "BrokerBarProvider",
    "EastmoneyBarProvider",
    "ExnessBarProvider",
    "GateBarProvider",
    "bar_provider",
    "provider_status",
]
