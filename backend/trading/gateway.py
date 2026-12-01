"""Execution gateway: adapter DTOs → local ledger.

Adapters talk to the venue; this module is the only place that writes broker
results into ``trade_orders`` / ``trade_fills``. It also owns the client order
id and the unknown-state rule (query, never retry).
"""

from __future__ import annotations

import logging
from datetime import date, datetime

from backend.core.db import execute_one
from backend.trading import service
from backend.trading.brokers import registry
from backend.trading.brokers.base import (
    BrokerAuthError,
    BrokerError,
    BrokerOrderRequest,
    BrokerRejected,
    BrokerUnavailable,
    BrokerUnknownState,
)
from backend.trading.connections import get_broker

logger = logging.getLogger(__name__)


class GatewayError(BrokerError):
    pass


def _connection(account: dict) -> dict:
    broker_id = str(account.get("broker_id") or "")
    connection = get_broker(broker_id) if broker_id else None
    if not connection:
        raise GatewayError(f"unknown broker connection '{broker_id}'")
    return {**connection, "account_id": account.get("account_id") or ""}


def _adapter(account: dict):
    connection = _connection(account)
    return registry.adapter_for(connection), connection


def record_fill(
    order_id: str,
    *,
    quantity: float,
    price: float,
    fee: float,
    trade_date: date | None = None,
    broker_order_id: str = "",
    broker_fill_id: str = "",
    raw_payload: dict | None = None,
) -> dict:
    """Persist one fill against an existing local order."""
    return service.fill_order(
        order_id,
        quantity=quantity,
        price=price,
        fee=fee,
        trade_date=trade_date,
        broker_order_id=broker_order_id,
        broker_fill_id=broker_fill_id,
        raw_payload=raw_payload,
    )


def submit(
    account: dict,
    *,
    intent_id: str,
    instance_id: str,
    strategy_id: str,
    market: str,
    trade_date: date,
    symbol: str,
    side: str,
    shares: float,
    order_type: str = "market",
    limit_price: float | None = None,
    stop_price: float | None = None,
    reason: str = "",
    multiplier: float = 1.0,
    position_effect: str = "",
    reference_price: float | None = None,
) -> dict:
    """Create the local order, submit it, and persist the venue acknowledgement."""
    adapter, connection = _adapter(account)
    client_order_id = service.new_client_order_id()
    order_id = service.create_pending_order(
        account["account_id"],
        intent_id=intent_id,
        instance_id=instance_id,
        strategy_id=strategy_id,
        market=market,
        trade_date=trade_date,
        symbol=symbol,
        side=side,
        shares=shares,
        price=reference_price,
        order_type=order_type,
        limit_price=limit_price,
        stop_price=stop_price,
        reason=reason,
        multiplier=multiplier,
        position_effect=position_effect,
        client_order_id=client_order_id,
        status="submitting",
        connection_id=str(account.get("broker_id") or ""),
        execution_environment=str(account.get("environment") or "paper"),
    )
    request = BrokerOrderRequest(
        client_order_id=client_order_id,
        symbol=symbol,
        side=side,
        quantity=float(shares),
        order_type=order_type,
        limit_price=limit_price,
        stop_price=stop_price,
        position_effect=position_effect,
        reference_price=reference_price,
    )
    try:
        ack = adapter.submit(connection, request)
    except BrokerRejected as exc:
        service.mark_rejected(order_id, str(exc))
        raise
    except BrokerUnknownState as exc:
        service.mark_unknown(order_id)
        raise
    except (BrokerAuthError, BrokerUnavailable, BrokerError) as exc:
        service.mark_rejected(order_id, str(exc))
        raise
    if ack.status == "rejected":
        service.mark_rejected(order_id, "venue rejected the order", ack.raw)
        raise BrokerRejected("venue rejected the order")
    service.ack_order(
        order_id,
        broker_order_id=ack.broker_order_id,
        status=ack.status or "accepted",
        raw_payload=ack.raw,
    )
    for fill in ack.fills:
        record_fill(
            order_id,
            quantity=fill.quantity,
            price=fill.price,
            fee=fill.fee,
            trade_date=trade_date,
            broker_order_id=ack.broker_order_id,
            broker_fill_id=fill.broker_fill_id,
            raw_payload=fill.raw,
        )
    return service.get_order(order_id) or {}


def cancel(account: dict, order_id: str) -> dict:
    adapter, connection = _adapter(account)
    order = service.get_order(order_id)
    if not order:
        raise GatewayError(f"unknown order '{order_id}'")
    broker_order_id = str(order.get("broker_order_id") or order_id)
    ack = adapter.cancel(connection, broker_order_id)
    if ack.status in ("cancelled", "filled", "rejected"):
        service.ack_order(
            order_id,
            broker_order_id=ack.broker_order_id,
            status=ack.status,
            raw_payload=ack.raw,
        )
    return service.get_order(order_id) or {}


def sync_fills(account: dict, since: datetime | None = None) -> list[dict]:
    """Pull fills from the venue and persist any that are not stored yet."""
    adapter, connection = _adapter(account)
    written: list[dict] = []
    for fill in adapter.fills(connection, since):
        order = None
        if fill.broker_order_id:
            order = execute_one(
                "SELECT * FROM trade_orders WHERE broker_order_id=%s "
                "ORDER BY created_at DESC LIMIT 1",
                (fill.broker_order_id,),
            )
        if not order:
            logger.warning("fill for unknown broker order %s", fill.broker_order_id)
            continue
        if fill.broker_fill_id and execute_one(
            "SELECT 1 FROM trade_fills WHERE broker_fill_id=%s", (fill.broker_fill_id,)
        ):
            continue
        written.append(
            record_fill(
                str(order["order_id"]),
                quantity=fill.quantity,
                price=fill.price,
                fee=fill.fee,
                broker_order_id=fill.broker_order_id,
                broker_fill_id=fill.broker_fill_id,
                raw_payload=fill.raw,
            )
        )
    return written


def account_snapshot(account: dict):
    adapter, connection = _adapter(account)
    return adapter.account(connection), adapter.positions(connection)


__all__ = [
    "GatewayError",
    "account_snapshot",
    "cancel",
    "record_fill",
    "submit",
    "sync_fills",
]
