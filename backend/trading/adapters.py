"""Broker adapters — the execution boundary.

Paper is the only implementation today. A live adapter must implement the same
interface explicitly; it is never enabled by a flag. This keeps the trading
runner independent of the execution venue and makes the live gap visible.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.trading import service


class BrokerAdapterError(RuntimeError):
    pass


@dataclass(frozen=True)
class AdapterCapabilities:
    broker: str
    mode: str
    live: bool
    supports_cancel: bool
    supports_partial_fills: bool


class BrokerAdapter:
    name = "base"
    live = False

    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(
            broker=self.name,
            mode="paper" if not self.live else "live",
            live=self.live,
            supports_cancel=False,
            supports_partial_fills=False,
        )

    def fill(self, order_id: str, *, quantity: float, price: float, fee: float) -> dict:
        raise NotImplementedError

    def cancel(self, order_id: str) -> dict:
        raise NotImplementedError

    def positions(self, account_id: str) -> list[dict]:
        return service.list_positions(account_id)


class PaperAdapter(BrokerAdapter):
    name = "paper"
    live = False

    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(
            broker="paper",
            mode="paper",
            live=False,
            supports_cancel=True,
            supports_partial_fills=True,
        )

    def fill(self, order_id: str, *, quantity: float, price: float, fee: float) -> dict:
        return service.fill_order(order_id, quantity=quantity, price=price, fee=fee)

    def cancel(self, order_id: str) -> dict:
        return service.cancel_order(order_id)


def adapter_for(account: dict) -> BrokerAdapter:
    """Resolve the execution adapter for an account.

    Live/third-party brokers are deliberately not installed: a misconfigured
    account must fail loudly rather than silently fall back to paper.
    """
    mode = str(account.get("mode") or "paper")
    broker_id = str(account.get("broker_id") or "")
    if mode == "paper" and (not broker_id or broker_id == "paper"):
        return PaperAdapter()
    raise BrokerAdapterError(
        "no live broker adapter is installed; paper accounts use the internal paper adapter"
    )


def describe_broker(broker: dict) -> dict:
    """Capabilities for a configured broker connection (never a secret)."""
    name = str(broker.get("broker") or "paper")
    mode = str(broker.get("mode") or "paper")
    if name == "paper" or mode == "paper":
        capabilities = PaperAdapter().capabilities()
        return {
            "broker": name,
            "mode": "paper",
            "live": False,
            "installed": True,
            "supports_cancel": capabilities.supports_cancel,
            "supports_partial_fills": capabilities.supports_partial_fills,
        }
    return {
        "broker": name,
        "mode": mode,
        "live": True,
        "installed": False,
        "supports_cancel": False,
        "supports_partial_fills": False,
        "message": "no live adapter is installed; this connection cannot place orders",
    }


__all__ = [
    "AdapterCapabilities",
    "BrokerAdapter",
    "BrokerAdapterError",
    "describe_broker",
    "PaperAdapter",
    "adapter_for",
]
