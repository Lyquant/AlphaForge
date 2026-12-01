"""Exness market-data connection.

Exness credentials are verified against the real Trader API, but no trading
adapter is installed: orders are refused explicitly. This keeps the data
capability and the execution capability separate.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd

from backend.trading.brokers.base import (
    BrokerAccount,
    BrokerCapabilities,
    BrokerFill,
    BrokerHealth,
    BrokerOrder,
    BrokerOrderRequest,
    BrokerPosition,
    BrokerUnavailable,
    CredentialField,
)

EXNESS = "exness"


class ExnessAdapter:
    key = EXNESS
    capabilities = BrokerCapabilities(
        markets=("forex",),
        environments=("demo", "live"),
        order_types=(),
        time_in_force=(),
        supports_account_query=False,
        supports_position_query=False,
        quotes=True,
        bars=True,
        bar_intervals=("1m", "5m", "15m", "30m", "1H", "4H", "1d"),
        history_days=3650,
        venue="external",
        live=True,
        data_only=True,
    )
    credential_fields: tuple[CredentialField, ...] = (
        CredentialField("EXNESS_API_KEY", "API key"),
        CredentialField("EXNESS_PRIVATE_KEY", "Private signing key"),
        CredentialField("EXNESS_ACCOUNT_ID", "Account id"),
    )

    def probe(self, connection: dict) -> BrokerHealth:
        import os

        names = [
            item.strip()
            for item in str(connection.get("credential_env") or "").split(",")
            if item.strip()
        ]
        missing = [name for name in names if not os.environ.get(name)]
        if missing:
            return BrokerHealth(
                ok=False,
                data_ok=False,
                trading_ok=False,
                verified=False,
                detail="; ".join(f"${name} is not set" for name in missing),
            )
        try:
            from backend.markets.providers import exness

            _, _, account_id = exness.credentials()
            exness.access_point()
        except Exception as exc:  # noqa: BLE001 - reported, never raised
            return BrokerHealth(
                ok=False,
                data_ok=False,
                trading_ok=False,
                verified=False,
                detail=f"Exness API check failed: {exc}",
            )
        return BrokerHealth(
            ok=True,
            data_ok=True,
            trading_ok=False,
            verified=True,
            detail=(
                f"signed request accepted by Exness (account {account_id}); "
                "market-data connection only, no live trading adapter"
            ),
            account_ref=str(account_id),
        )

    def quote(self, connection: dict, symbols: list[str]) -> list[dict]:
        from backend.markets.providers import exness

        quotes: list[dict] = []
        for symbol in symbols:
            try:
                quote = exness.fetch_quote(symbol)
            except Exception:  # noqa: BLE001 - one symbol must not stop the batch
                continue
            quote["symbol"] = symbol
            quote["source"] = EXNESS
            quotes.append(quote)
        return quotes

    def bars(self, connection: dict, request) -> pd.DataFrame:
        from backend.markets.providers import exness

        return exness.fetch_daily(
            request.symbol, request.start, request.end, interval=request.interval
        )

    def instruments(self, connection: dict, market: str) -> list[dict]:
        from backend.markets.providers import exness

        return exness.list_instruments(limit=500, market=market)

    def account(self, connection: dict) -> BrokerAccount:
        raise BrokerUnavailable("Exness is configured for market data only")

    def positions(self, connection: dict) -> list[BrokerPosition]:
        raise BrokerUnavailable("Exness is configured for market data only")

    def submit(self, connection: dict, request: BrokerOrderRequest) -> BrokerOrder:
        raise BrokerUnavailable("no live trading adapter is installed for Exness")

    def cancel(self, connection: dict, broker_order_id: str) -> BrokerOrder:
        raise BrokerUnavailable("no live trading adapter is installed for Exness")

    def query(self, connection: dict, client_order_id: str) -> BrokerOrder | None:
        raise BrokerUnavailable("no live trading adapter is installed for Exness")

    def fills(self, connection: dict, since: datetime | None = None) -> list[BrokerFill]:
        raise BrokerUnavailable("no live trading adapter is installed for Exness")


__all__ = ["EXNESS", "ExnessAdapter"]
