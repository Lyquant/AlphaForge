"""The shared default connection: Eastmoney/Binance data + internal paper fills.

One connection backs every paper trading account and all market data until a
real broker is configured. Market data delegates by asset class (Eastmoney for
cash markets, Binance/Gate for crypto); execution delegates to the internal
paper ledger.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd

from backend.markets import spec
from backend.trading.brokers.base import (
    BrokerAccount,
    BrokerCapabilities,
    BrokerFill,
    BrokerHealth,
    BrokerOrder,
    BrokerOrderRequest,
    BrokerPosition,
    CredentialField,
)
from backend.trading.brokers.eastmoney import EastmoneyAdapter
from backend.trading.brokers.paper import PaperAdapter

DEFAULT = "default"


class DefaultAdapter:
    key = DEFAULT
    capabilities = BrokerCapabilities(
        markets=tuple(spec.REGISTRY),
        environments=("paper",),
        order_types=("market", "limit", "stop", "stop_limit"),
        time_in_force=("day",),
        supports_cancel=True,
        supports_partial_fills=True,
        supports_account_query=True,
        supports_position_query=True,
        supports_short=True,
        fractional=True,
        quotes=True,
        bars=True,
        bar_intervals=spec.INTERVALS,
        history_days=3650,
        venue="internal",
        live=False,
    )
    credential_fields: tuple[CredentialField, ...] = (
        CredentialField(
            "EASTMONEY_API_KEY",
            "API key (optional; public endpoint works without it)",
            required=False,
        ),
    )

    def __init__(self) -> None:
        self._eastmoney = EastmoneyAdapter()
        self._paper = PaperAdapter()

    def probe(self, connection: dict) -> BrokerHealth:
        try:
            health = self._eastmoney.probe({**connection, "market": "cn_a"})
        except Exception as exc:  # noqa: BLE001 - reported, never raised
            return BrokerHealth(
                ok=False,
                data_ok=False,
                trading_ok=True,
                verified=False,
                detail=f"default data probe failed: {exc}",
            )
        return BrokerHealth(
            ok=health.data_ok,
            data_ok=health.data_ok,
            trading_ok=True,
            verified=health.verified,
            detail=(
                "default connection: Eastmoney/Binance market data, internal paper fills"
                if health.data_ok
                else health.detail
            ),
        )

    def quote(self, connection: dict, symbols: list[str]) -> list[dict]:
        market = str(connection.get("market") or "cn_a")
        if market == "crypto":
            from backend.markets.providers import binance, gate

            out: list[dict] = []
            for symbol in symbols:
                quote = None
                for provider in (binance, gate):
                    try:
                        quote = provider.fetch_quote(symbol)
                        break
                    except Exception:  # noqa: BLE001 - try the next venue
                        quote = None
                if quote is None:
                    continue
                quote["symbol"] = symbol
                quote["source"] = "crypto"
                out.append(quote)
            return out
        return self._eastmoney.quote({**connection, "market": market}, symbols)

    def bars(self, connection: dict, request) -> pd.DataFrame:
        market = str(request.market)
        if market == "crypto":
            from backend.markets.providers import binance, gate

            try:
                return binance.fetch_daily(
                    request.symbol, request.start, request.end, interval=request.interval
                )
            except Exception:  # noqa: BLE001 - Gate is the free fallback
                return gate.fetch_daily(
                    request.symbol, request.start, request.end, interval=request.interval
                )
        return self._eastmoney.bars({**connection, "market": market}, request)

    def instruments(self, connection: dict, market: str) -> list[dict]:
        if market == "crypto":
            from backend.markets.providers import binance

            return binance.list_instruments(limit=5000)
        return self._eastmoney.instruments({**connection, "market": market}, market)

    def account(self, connection: dict) -> BrokerAccount:
        return self._paper.account(connection)

    def positions(self, connection: dict) -> list[BrokerPosition]:
        return self._paper.positions(connection)

    def submit(self, connection: dict, request: BrokerOrderRequest) -> BrokerOrder:
        return self._paper.submit(connection, request)

    def cancel(self, connection: dict, broker_order_id: str) -> BrokerOrder:
        return self._paper.cancel(connection, broker_order_id)

    def query(self, connection: dict, client_order_id: str) -> BrokerOrder | None:
        return self._paper.query(connection, client_order_id)

    def fills(self, connection: dict, since: datetime | None = None) -> list[BrokerFill]:
        return self._paper.fills(connection, since)


__all__ = ["DEFAULT", "DefaultAdapter"]
