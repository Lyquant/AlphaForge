"""A small cross-market watchlist."""

from __future__ import annotations

from backend.core.db import execute, execute_one, query


def add(market: str, symbol: str, name: str = "", note: str = "") -> dict:
    execute(
        "INSERT INTO watchlist (market, symbol, name, note) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (market, symbol) DO UPDATE SET name=EXCLUDED.name, note=EXCLUDED.note",
        (market, symbol, name, note),
    )
    return execute_one(
        "SELECT * FROM watchlist WHERE market=%s AND symbol=%s", (market, symbol)
    ) or {}


def list_items(market: str = "") -> list[dict]:
    if market:
        return query(
            "SELECT * FROM watchlist WHERE market=%s ORDER BY created_at DESC", (market,)
        )
    return query("SELECT * FROM watchlist ORDER BY created_at DESC")


def remove(item_id: int) -> bool:
    return execute("DELETE FROM watchlist WHERE id=%s", (item_id,)) > 0


__all__ = ["add", "list_items", "remove"]
