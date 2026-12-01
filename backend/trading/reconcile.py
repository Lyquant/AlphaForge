"""Broker-vs-local reconciliation.

For a broker-backed account the venue is the source of truth. This module
compares the venue snapshot with the local mirror and writes an audit row for
every difference; ``apply=True`` updates the local mirror from the venue.
Paper accounts reconcile against themselves (no-op).
"""

from __future__ import annotations

from backend.core.db import execute
from backend.trading import service
from backend.trading.brokers import registry
from backend.trading.connections import get_broker

TOLERANCE = 1e-6


def _connection(account: dict) -> dict:
    connection = get_broker(str(account.get("broker_id") or ""))
    if not connection:
        raise ValueError(f"unknown broker connection '{account.get('broker_id')}'")
    return {**connection, "account_id": account["account_id"]}


def reconcile_account(account_id: str, *, apply: bool = False) -> dict:
    account = service.get_account(account_id)
    if not account:
        raise ValueError(f"unknown account '{account_id}'")
    connection = _connection(account)
    adapter = registry.adapter_for(connection)
    snapshot = adapter.account(connection)
    broker_positions = adapter.positions(connection)
    local_positions = {p["symbol"]: p for p in service.list_positions(account_id)}

    cash_diff = round(float(account["cash"]) - float(snapshot.cash), 6)
    differences: list[dict] = []
    if abs(cash_diff) > TOLERANCE:
        differences.append(
            {"kind": "cash", "local": float(account["cash"]), "broker": float(snapshot.cash)}
        )

    seen: set[str] = set()
    for position in broker_positions:
        seen.add(position.symbol)
        local = local_positions.get(position.symbol)
        local_qty = float(local["shares"]) if local else 0.0
        local_cost = float(local["avg_cost"]) if local else 0.0
        if (
            abs(local_qty - position.quantity) > TOLERANCE
            or abs(local_cost - position.avg_cost) > 1e-4
        ):
            differences.append(
                {
                    "kind": "position",
                    "symbol": position.symbol,
                    "local_quantity": local_qty,
                    "broker_quantity": position.quantity,
                    "local_avg_cost": local_cost,
                    "broker_avg_cost": position.avg_cost,
                }
            )
    for symbol, local in local_positions.items():
        if symbol not in seen and abs(float(local["shares"])) > TOLERANCE:
            differences.append(
                {
                    "kind": "position_missing_at_broker",
                    "symbol": symbol,
                    "local_quantity": float(local["shares"]),
                }
            )

    applied = False
    if differences:
        service.audit(
            account_id,
            "reconcile_mismatch",
            {
                "broker_account": snapshot.account_ref,
                "differences": differences,
                "applied": bool(apply),
            },
        )
        if apply and str(account.get("ledger_source") or "local") == "broker":
            execute(
                "UPDATE trade_accounts SET cash=%s, version=version+1, updated_at=NOW() "
                "WHERE account_id=%s",
                (float(snapshot.cash), account_id),
            )
            broker_symbols = {p.symbol for p in broker_positions}
            for position in broker_positions:
                last_price = (
                    position.market_value / position.quantity
                    if position.quantity
                    else position.avg_cost
                )
                service.set_position(
                    account_id,
                    str(account.get("market") or "cn_a"),
                    position.symbol,
                    position.quantity,
                    position.avg_cost,
                    last_price,
                )
            for symbol in local_positions:
                if symbol not in broker_symbols:
                    service.remove_position(
                        account_id, str(account.get("market") or "cn_a"), symbol
                    )
            applied = True
            service.audit(
                account_id,
                "reconcile_applied",
                {"broker_account": snapshot.account_ref, "differences": differences},
            )

    return {
        "account_id": account_id,
        "broker_account": snapshot.account_ref,
        "cash": {"local": float(account["cash"]), "broker": float(snapshot.cash)},
        "positions": len(broker_positions),
        "differences": differences,
        "applied": applied,
    }


__all__ = ["reconcile_account"]
