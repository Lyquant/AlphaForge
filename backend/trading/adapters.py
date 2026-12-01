"""Compatibility facade for the execution boundary.

The protocol lives in ``trading.brokers.base``, the registry in
``trading.brokers.registry`` and the paper implementation in
``trading.brokers.paper``.
"""

from __future__ import annotations

from backend.trading.brokers.base import BrokerAdapter, BrokerError
from backend.trading.brokers.base import (
    BrokerCapabilities as AdapterCapabilities,
)
from backend.trading.brokers.paper import PaperAdapter
from backend.trading.brokers.registry import adapter_for as _adapter_for
from backend.trading.brokers.registry import describe_connection

BrokerAdapterError = BrokerError


def adapter_for(account: dict) -> BrokerAdapter:
    return _adapter_for(account)


def describe_broker(connection: dict) -> dict:
    return describe_connection(connection)


__all__ = [
    "AdapterCapabilities",
    "BrokerAdapter",
    "BrokerAdapterError",
    "BrokerError",
    "PaperAdapter",
    "adapter_for",
    "describe_broker",
]
