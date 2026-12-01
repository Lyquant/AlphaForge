"""Internal paper adapter — the local ledger is the venue.

Paper fills are simulated by ``trading.matcher`` and written through
``trading.gateway``; this adapter exposes the same read/probe surface as a real
venue so the rest of the system does not special-case paper.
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

PAPER = "paper"


def _account_id(connection: dict) -> str:
    account_id = str(connection.get("account_id") or "")
    if not account_id:
        raise BrokerUnavailable("paper adapter needs the local account_id")
    return account_id


class PaperAdapter:
    key = PAPER
    capabilities = BrokerCapabilities(
        markets=("cn_a", "us", "hk", "crypto", "forex", "futures"),
        environments=("paper",),
        order_types=("market", "limit", "stop", "stop_limit"),
        time_in_force=("day",),
        supports_cancel=True,
        supports_partial_fills=True,
        supports_account_query=True,
        supports_position_query=True,
        supports_short=True,
        fractional=True,
        quotes=False,
        bars=False,
        venue="internal",
        live=False,
    )
    credential_fields: tuple[CredentialField, ...] = ()

    def probe(self, connection: dict) -> BrokerHealth:
        active = str(connection.get("status") or "active") == "active"
        return BrokerHealth(
            ok=active,
            data_ok=active,
            trading_ok=active,
            verified=True,
            detail="paper fills are handled internally" if active else "connection is disabled",
            account_ref=str(connection.get("external_account_ref") or ""),
        )

    def quote(self, connection: dict, symbols: list[str]) -> list[dict]:
        raise BrokerUnavailable("the paper venue has no external market data")

    def bars(self, connection: dict, request) -> pd.DataFrame:
        raise BrokerUnavailable("the paper venue has no external market data")

    def instruments(self, connection: dict, market: str) -> list[dict]:
        return []

    def account(self, connection: dict) -> BrokerAccount:
        from backend.trading import service

        account = service.get_account(_account_id(connection))
        if not account:
            raise BrokerUnavailable("unknown paper account")
        positions = service.list_positions(account["account_id"])
        market_value = sum(
            float(p["shares"]) * float(p.get("last_price") or p.get("avg_cost") or 0.0)
            for p in positions
        )
        cash = float(account["cash"])
        return BrokerAccount(
            account_ref=account["account_id"],
            currency=str(account.get("market") or "cn_a"),
            cash=cash,
            buying_power=cash,
            equity=cash + market_value,
            raw={"market": account.get("market")},
        )

    def positions(self, connection: dict) -> list[BrokerPosition]:
        from backend.trading import service

        rows = service.list_positions(_account_id(connection))
        return [
            BrokerPosition(
                symbol=str(row["symbol"]),
                quantity=float(row["shares"]),
                avg_cost=float(row["avg_cost"]),
                market_value=float(row["shares"])
                * float(row.get("last_price") or row.get("avg_cost") or 0.0),
                side="short" if float(row["shares"]) < 0 else "long",
            )
            for row in rows
        ]

    def submit(self, connection: dict, request: BrokerOrderRequest) -> BrokerOrder:
        # Paper order execution is the matcher's job; submit only acknowledges.
        return BrokerOrder(
            client_order_id=request.client_order_id,
            broker_order_id=request.client_order_id,
            status="pending",
            raw={"venue": "paper"},
        )

    def cancel(self, connection: dict, broker_order_id: str) -> BrokerOrder:
        from backend.trading import service

        row = service.cancel_order(broker_order_id)
        return BrokerOrder(
            client_order_id=str(row.get("client_order_id") or ""),
            broker_order_id=broker_order_id,
            status=str(row.get("status") or "cancelled"),
            filled_quantity=float(row.get("filled_quantity") or 0.0),
            avg_fill_price=float(row.get("avg_fill_price") or 0.0),
        )

    def query(self, connection: dict, client_order_id: str) -> BrokerOrder | None:
        from backend.trading import service

        row = service.get_order_by_client_id(client_order_id)
        if not row:
            return None
        return BrokerOrder(
            client_order_id=client_order_id,
            broker_order_id=str(row.get("broker_order_id") or row["order_id"]),
            status=str(row.get("status") or "unknown"),
            filled_quantity=float(row.get("filled_quantity") or 0.0),
            avg_fill_price=float(row.get("avg_fill_price") or 0.0),
        )

    def fills(self, connection: dict, since: datetime | None = None) -> list[BrokerFill]:
        # The local ledger is the venue for paper; there is nothing external to
        # import. Returning [] keeps gateway.sync_fills a no-op.
        return []

__all__ = ["PAPER", "PaperAdapter"]
