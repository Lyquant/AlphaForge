"""Broker integration protocol and canonical DTOs.

Every integration (paper, CITIC, CTP, Exness, …) implements the same
``BrokerAdapter`` protocol. The adapter talks to the venue and returns these
DTOs; it never writes ``trade_orders`` / ``trade_fills`` directly. The
``trading.gateway`` translates the DTOs into the local ledger.

This is the execution-side counterpart of ``markets.providers``: the venue is
the source of truth, our database is the mirror/audit trail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

import pandas as pd


class BrokerError(RuntimeError):
    """Base class for every broker-integration failure."""


class BrokerAuthError(BrokerError):
    """Credentials are missing, invalid or expired."""


class BrokerUnavailable(BrokerError):
    """The venue is unreachable, closed or not configured for trading."""


class BrokerRejected(BrokerError):
    """The venue explicitly rejected the request."""


class BrokerRateLimited(BrokerError):
    """The venue asked us to slow down."""


class BrokerUnknownState(BrokerError):
    """The request may have reached the venue; query by client id, never retry."""


@dataclass(frozen=True)
class CredentialField:
    name: str
    label: str
    required: bool = True
    secret: bool = True


@dataclass(frozen=True)
class BrokerCapabilities:
    markets: tuple[str, ...]
    environments: tuple[str, ...] = ("paper", "demo", "live")
    order_types: tuple[str, ...] = ("market",)
    time_in_force: tuple[str, ...] = ("day",)
    supports_cancel: bool = False
    supports_replace: bool = False
    supports_partial_fills: bool = False
    supports_account_query: bool = False
    supports_position_query: bool = False
    supports_fill_stream: bool = False
    supports_short: bool = False
    fractional: bool = False
    quotes: bool = False
    bars: bool = False
    bar_intervals: tuple[str, ...] = ()
    history_days: int = 0
    venue: str = "external"
    live: bool = False
    data_only: bool = False


@dataclass(frozen=True)
class BrokerHealth:
    ok: bool
    data_ok: bool
    trading_ok: bool
    verified: bool
    detail: str
    account_ref: str = ""


@dataclass(frozen=True)
class BrokerAccount:
    account_ref: str
    currency: str
    cash: float
    buying_power: float
    equity: float
    margin_used: float = 0.0
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BrokerPosition:
    symbol: str
    quantity: float
    avg_cost: float
    market_value: float = 0.0
    side: str = "long"
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BrokerBarRequest:
    market: str
    symbol: str
    start: date
    end: date
    interval: str = "1d"


@dataclass(frozen=True)
class BrokerOrderRequest:
    client_order_id: str
    symbol: str
    side: str
    quantity: float
    order_type: str = "market"
    limit_price: float | None = None
    stop_price: float | None = None
    time_in_force: str = "day"
    position_effect: str = ""
    reference_price: float | None = None
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BrokerFill:
    fill_id: str
    quantity: float
    price: float
    fee: float = 0.0
    fee_currency: str = ""
    filled_at: datetime | None = None
    broker_fill_id: str = ""
    broker_order_id: str = ""
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BrokerOrder:
    client_order_id: str
    broker_order_id: str
    status: str
    filled_quantity: float = 0.0
    avg_fill_price: float = 0.0
    fills: tuple[BrokerFill, ...] = ()
    raw: dict = field(default_factory=dict)


class BrokerAdapter(Protocol):
    """One implementation per venue.

    ``probe`` is a health check, not an order. ``submit`` must be idempotent on
    ``client_order_id``; a timeout raises ``BrokerUnknownState`` and the caller
    queries instead of retrying.
    """

    key: str
    capabilities: BrokerCapabilities
    credential_fields: tuple[CredentialField, ...]

    def probe(self, connection: dict) -> BrokerHealth: ...

    def quote(self, connection: dict, symbols: list[str]) -> list[dict]: ...

    def bars(self, connection: dict, request: BrokerBarRequest) -> pd.DataFrame: ...

    def instruments(self, connection: dict, market: str) -> list[dict]: ...

    def account(self, connection: dict) -> BrokerAccount: ...

    def positions(self, connection: dict) -> list[BrokerPosition]: ...

    def submit(self, connection: dict, request: BrokerOrderRequest) -> BrokerOrder: ...

    def cancel(self, connection: dict, broker_order_id: str) -> BrokerOrder: ...

    def query(self, connection: dict, client_order_id: str) -> BrokerOrder | None: ...

    def fills(self, connection: dict, since: datetime | None = None) -> list[BrokerFill]: ...


__all__ = [
    "BrokerAccount",
    "BrokerAdapter",
    "BrokerAuthError",
    "BrokerBarRequest",
    "BrokerCapabilities",
    "BrokerError",
    "BrokerFill",
    "BrokerHealth",
    "BrokerOrder",
    "BrokerOrderRequest",
    "BrokerPosition",
    "BrokerRateLimited",
    "BrokerRejected",
    "BrokerUnavailable",
    "BrokerUnknownState",
    "CredentialField",
]
