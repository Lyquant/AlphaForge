"""Broker connections as market-data sources.

A configured broker with quote/bar capability is preferred over the default
vendor feeds for its market. Before a broker is configured (or when it lacks a
capability) the existing ``quote_feeds`` / ``history_feeds`` path is used.
"""

from __future__ import annotations

import logging

from backend.core.db import query
from backend.markets import spec
from backend.trading.brokers import registry

logger = logging.getLogger(__name__)


def _connection_markets(row: dict) -> tuple[str, ...]:
    stored = row.get("markets") or []
    if isinstance(stored, str):
        stored = [item for item in stored.split(",") if item]
    if stored:
        return tuple(str(item) for item in stored)
    provider = registry.get(str(row.get("adapter_key") or row.get("broker") or ""))
    return provider.markets if provider else ()


def _candidates(
    market: str,
    capability: str,
    *,
    interval: str = "1d",
    broker_id: str = "",
    include_default: bool = True,
) -> list[dict]:
    key = spec.get_market(market).key
    rows = query(
        "SELECT * FROM broker_accounts "
        "WHERE status='active' AND use_for_data "
        "AND (environment <> 'paper' OR is_default) "
        "ORDER BY data_priority DESC, created_at ASC"
    )
    out: list[dict] = []
    for row in rows:
        if row.get("is_default") and not include_default:
            continue
        if broker_id and str(row["broker_id"]) != broker_id:
            continue
        if key not in _connection_markets(row):
            continue
        provider = registry.get(str(row.get("adapter_key") or row.get("broker") or ""))
        if provider is None or provider.adapter is None:
            continue
        if not getattr(provider.capabilities, capability, False):
            continue
        if capability == "bars" and interval not in provider.capabilities.bar_intervals:
            continue
        out.append(row)
    if broker_id:
        preferred = [row for row in out if str(row["broker_id"]) == broker_id]
        if preferred:
            return preferred
    return out


def quote_source(
    market: str, broker_id: str = "", *, include_default: bool = True
) -> dict | None:
    """A broker pseudo-feed for realtime quotes, or ``None`` for the vendor feed."""
    rows = _candidates(
        market, "quotes", broker_id=broker_id, include_default=include_default
    )
    if not rows:
        return None
    row = rows[0]
    return {
        "feed_id": f"broker:{row['broker_id']}",
        "name": str(row.get("name") or row["broker_id"]),
        "market": spec.get_market(market).key,
        "provider": "broker",
        "broker_id": str(row["broker_id"]),
        "is_default": bool(row.get("is_default")),
        "enabled": True,
    }


def bar_source(
    market: str,
    interval: str = "1d",
    broker_id: str = "",
    *,
    include_default: bool = True,
) -> dict | None:
    """A broker pseudo-provider for historical bars, or ``None``."""
    rows = _candidates(
        market,
        "bars",
        interval=interval,
        broker_id=broker_id,
        include_default=include_default,
    )
    if not rows:
        return None
    row = rows[0]
    return {
        "provider": "broker",
        "broker_id": str(row["broker_id"]),
        "market": spec.get_market(market).key,
        "interval": interval,
        "is_default": bool(row.get("is_default")),
    }


def fetch_quote(feed: dict, symbol: str) -> dict:
    from backend.trading import connections

    broker_id = str(feed.get("broker_id") or "")
    connection = connections.get_broker(broker_id)
    if not connection:
        raise ValueError(f"unknown broker connection '{broker_id}'")
    adapter = registry.adapter_for(connection)
    quotes = adapter.quote(
        {**connection, "market": str(feed.get("market") or connection.get("market") or "cn_a")},
        [symbol],
    )
    if not quotes:
        raise ValueError(f"broker '{connection['broker']}' returned no quote for {symbol}")
    quote = dict(quotes[0])
    quote["symbol"] = symbol
    quote["source"] = str(connection.get("adapter_key") or connection.get("broker") or "broker")
    quote["feed_id"] = str(feed.get("feed_id") or f"broker:{broker_id}")
    return quote


def fetch_bars(
    market: str,
    symbol: str,
    start,
    end,
    interval: str = "1d",
    *,
    broker_id: str = "",
):
    from backend.trading import connections
    from backend.trading.brokers.base import BrokerBarRequest

    connection = connections.get_broker(broker_id) if broker_id else None
    if not connection:
        rows = _candidates(market, "bars", interval=interval)
        if not rows:
            raise ValueError(f"no broker bar source for {market}")
        connection = connections.get_broker(str(rows[0]["broker_id"]))
    if not connection:
        raise ValueError(f"unknown broker connection '{broker_id}'")
    adapter = registry.adapter_for(connection)
    return adapter.bars(
        connection,
        BrokerBarRequest(
            market=market,
            symbol=symbol,
            start=start,
            end=end,
            interval=interval,
        ),
    )


def list_instruments(market: str, limit: int = 500, *, broker_id: str = "") -> list[dict]:
    from backend.trading import connections

    rows = _candidates(market, "bars", broker_id=broker_id) or _candidates(
        market, "quotes", broker_id=broker_id
    )
    if not rows:
        return []
    connection = connections.get_broker(str(rows[0]["broker_id"]))
    if not connection:
        return []
    adapter = registry.adapter_for(connection)
    return adapter.instruments(connection, market)[:limit]


def capabilities(market: str) -> dict:
    return {
        "quotes": quote_source(market) is not None,
        "bars": bar_source(market) is not None,
        "source": (quote_source(market) or {}).get("name"),
    }


__all__ = [
    "bar_source",
    "capabilities",
    "fetch_bars",
    "fetch_quote",
    "list_instruments",
    "quote_source",
]
