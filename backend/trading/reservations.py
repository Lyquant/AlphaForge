"""Position reservations for manually held inventory.

A reservation protects a quantity from being sold by the strategy. It is the
cheap precursor to QuantDinger's ``position_reservations`` (manual/live
coexistence); paper trading only needs the sell-side guard.
"""

from __future__ import annotations

import uuid

from backend.core.db import execute, execute_one, query


def upsert(account_id: str, symbol: str, quantity: float, note: str = "") -> dict:
    existing = execute_one(
        "SELECT reservation_id FROM position_reservations WHERE account_id=%s AND symbol=%s",
        (account_id, symbol),
    )
    if existing:
        execute(
            "UPDATE position_reservations SET reserved_qty=%s, note=%s, updated_at=NOW() "
            "WHERE reservation_id=%s",
            (float(quantity), note, existing["reservation_id"]),
        )
        return get(existing["reservation_id"]) or {}
    reservation_id = f"rsv-{uuid.uuid4().hex[:10]}"
    execute(
        "INSERT INTO position_reservations "
        "(reservation_id, account_id, symbol, reserved_qty, note) VALUES (%s, %s, %s, %s, %s)",
        (reservation_id, account_id, symbol, float(quantity), note),
    )
    return get(reservation_id) or {}


def get(reservation_id: str) -> dict | None:
    return execute_one(
        "SELECT * FROM position_reservations WHERE reservation_id=%s", (reservation_id,)
    )


def list_reservations(account_id: str = "") -> list[dict]:
    if account_id:
        return query(
            "SELECT * FROM position_reservations WHERE account_id=%s ORDER BY symbol",
            (account_id,),
        )
    return query("SELECT * FROM position_reservations ORDER BY account_id, symbol")


def delete(reservation_id: str) -> bool:
    return (
        execute("DELETE FROM position_reservations WHERE reservation_id=%s", (reservation_id,))
        > 0
    )


def reserved_qty(account_id: str, symbol: str) -> float:
    row = execute_one(
        "SELECT reserved_qty FROM position_reservations WHERE account_id=%s AND symbol=%s",
        (account_id, symbol),
    )
    return float(row["reserved_qty"]) if row else 0.0


__all__ = ["delete", "get", "list_reservations", "reserved_qty", "upsert"]
