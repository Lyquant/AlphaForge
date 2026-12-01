"""Public Eastmoney data connection.

This is the shared default data source: no credentials, no trading. It exists
as a broker connection so the resolver has one uniform rule — a market's
configured broker wins, otherwise this default serves quotes and bars.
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
    BrokerUnavailable,
    CredentialField,
)

EASTMONEY = "eastmoney"

_PROBE = {
    "cn_a": "600000.SH",
    "us": "AAPL",
    "hk": "00700.HK",
    "forex": "EURUSD",
    "futures": "GC00Y",
}


class EastmoneyAdapter:
    key = EASTMONEY
    capabilities = BrokerCapabilities(
        markets=("cn_a", "us", "hk", "forex", "futures"),
        environments=("demo", "live"),
        order_types=(),
        time_in_force=(),
        quotes=True,
        bars=True,
        bar_intervals=spec.EASTMONEY_INTERVALS,
        history_days=0,
        venue="external",
        live=False,
        data_only=True,
    )
    credential_fields: tuple[CredentialField, ...] = (
        CredentialField(
            "EASTMONEY_API_KEY",
            "API key (optional; public endpoint works without it)",
            required=False,
        ),
    )

    def _secid(self, market: str, symbol: str) -> str:
        from backend.markets import instruments
        from backend.markets.providers import eastmoney

        record = instruments.get_instrument(market, symbol) or {}
        return eastmoney.secid_for(
            market,
            symbol,
            exchange_id=str(record.get("exchange_id") or ""),
            meta=record.get("meta") or {},
        )

    def probe(self, connection: dict) -> BrokerHealth:
        market = str(connection.get("market") or "cn_a")
        symbol = _PROBE.get(market)
        if not symbol:
            return BrokerHealth(
                ok=False,
                data_ok=False,
                trading_ok=False,
                verified=False,
                detail=f"no Eastmoney probe symbol for {market}",
            )
        try:
            from backend.markets.providers import eastmoney

            eastmoney.fetch_quote(self._secid(market, symbol))
        except Exception as exc:  # noqa: BLE001 - reported, never raised
            return BrokerHealth(
                ok=False,
                data_ok=False,
                trading_ok=False,
                verified=False,
                detail=f"Eastmoney quote failed: {exc}",
            )
        return BrokerHealth(
            ok=True,
            data_ok=True,
            trading_ok=False,
            verified=True,
            detail="public Eastmoney data source; trading is not supported",
        )

    def quote(self, connection: dict, symbols: list[str]) -> list[dict]:
        from backend.markets import instruments
        from backend.markets.providers import eastmoney

        market = str(connection.get("market") or "cn_a")
        out: list[dict] = []
        for symbol in symbols:
            record = instruments.get_instrument(market, symbol) or {}
            secid = eastmoney.secid_for(
                market,
                symbol,
                exchange_id=str(record.get("exchange_id") or ""),
                meta=record.get("meta") or {},
            )
            try:
                quote = eastmoney.fetch_quote(secid)
            except Exception:  # noqa: BLE001 - one symbol must not stop the batch
                continue
            quote["symbol"] = symbol
            quote["source"] = EASTMONEY
            out.append(quote)
        return out

    def bars(self, connection: dict, request) -> pd.DataFrame:
        from backend.markets.providers import adjusted, eastmoney

        secid = self._secid(request.market, request.symbol)
        if request.interval == "1d":
            return eastmoney.fetch_daily(secid, request.start, request.end)
        return adjusted.fetch_eastmoney_intraday(
            request.market,
            request.symbol,
            secid,
            request.interval,
            request.start,
            request.end,
        )

    def instruments(self, connection: dict, market: str) -> list[dict]:
        from backend.markets.providers import eastmoney

        return eastmoney.list_instruments(market, limit=5000)

    def account(self, connection: dict) -> BrokerAccount:
        raise BrokerUnavailable("Eastmoney is a public data source only")

    def positions(self, connection: dict) -> list[BrokerPosition]:
        raise BrokerUnavailable("Eastmoney is a public data source only")

    def submit(self, connection: dict, request: BrokerOrderRequest) -> BrokerOrder:
        raise BrokerUnavailable("Eastmoney is a public data source only")

    def cancel(self, connection: dict, broker_order_id: str) -> BrokerOrder:
        raise BrokerUnavailable("Eastmoney is a public data source only")

    def query(self, connection: dict, client_order_id: str) -> BrokerOrder | None:
        raise BrokerUnavailable("Eastmoney is a public data source only")

    def fills(self, connection: dict, since: datetime | None = None) -> list[BrokerFill]:
        raise BrokerUnavailable("Eastmoney is a public data source only")


__all__ = ["EASTMONEY", "EastmoneyAdapter"]
