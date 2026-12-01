"""Market catalog API — what the frontend builds its selectors from."""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.auth_tokens import SCOPE_DATA, SCOPE_READ, SCOPE_REGISTER, require_scope
from backend.markets import (
    bars,
    health,
    history,
    instruments,
    quotes,
    spec,
    ticks,
    universes,
    watchlist,
)
from backend.markets import rules as trading_rules

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/markets", tags=["markets"])


def _market(key: str) -> spec.MarketSpec:
    try:
        return spec.get_market(key)
    except spec.MarketError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/catalog", dependencies=[Depends(require_scope(SCOPE_READ))])
def catalog():
    """Every market, its universes, intervals and current data coverage."""
    counts = instruments.count_by_market()
    payload = []
    for market_spec in spec.REGISTRY.values():
        entry = market_spec.as_dict()
        entry["instruments"] = counts.get(market_spec.key, 0)
        entry["coverage"] = []
        for interval in market_spec.available_intervals:
            try:
                entry["coverage"].append(bars.coverage(market_spec.key, interval))
            except Exception as exc:  # pragma: no cover - unpopulated market
                logger.debug("coverage unavailable for %s/%s: %s", market_spec.key, interval, exc)
        entry["universes_detail"] = universes.list_universes(market_spec.key)
        payload.append(entry)
    return {
        "markets": payload,
        "intervals": list(spec.INTERVALS),
        "market_types": list(spec.MARKET_TYPES),
        "default_market": spec.DEFAULT_MARKET,
    }


class FeedBody(BaseModel):
    name: str
    market: str
    provider: str = "eastmoney"
    interval: str = "snapshot"
    endpoint: str = ""
    credential_env: str = ""
    enabled: bool = True


class FeedUpdate(BaseModel):
    name: str | None = None
    market: str | None = None
    provider: str | None = None
    interval: str | None = None
    endpoint: str | None = None
    credential_env: str | None = None
    enabled: bool | None = None


@router.get("/feeds", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_quote_feeds(market: str = ""):
    """Realtime quote feeds (separate from broker connections)."""
    return {
        "feeds": quotes.list_feeds(market),
        "providers": list(quotes.PROVIDERS),
        "providers_by_market": {
            key: list(value) for key, value in quotes.MARKET_PROVIDERS.items()
        },
        "intervals": list(quotes.INTERVALS),
    }


@router.post("/feeds", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def create_quote_feed(body: FeedBody):
    try:
        return {
            "feed": quotes.create_feed(
                body.name,
                body.market,
                provider=body.provider,
                interval=body.interval,
                endpoint=body.endpoint,
                credential_env=body.credential_env,
                enabled=body.enabled,
            )
        }
    except quotes.QuoteError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.patch("/feeds/{feed_id}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def update_quote_feed(feed_id: str, body: FeedUpdate):
    try:
        return {"feed": quotes.update_feed(feed_id, **body.model_dump(exclude_unset=True))}
    except quotes.QuoteError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.delete("/feeds/{feed_id}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def delete_quote_feed(feed_id: str):
    if not quotes.delete_feed(feed_id):
        raise HTTPException(status_code=404, detail=f"unknown feed '{feed_id}'")
    return {"status": "deleted", "feed_id": feed_id}


@router.post("/feeds/{feed_id}/check", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def check_quote_feed(feed_id: str):
    try:
        return quotes.check_feed(feed_id)
    except quotes.QuoteError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/quote", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_quote(market: str = spec.DEFAULT_MARKET, symbols: str = ""):
    """Latest snapshots for a comma-separated symbol list."""
    _market(market)
    codes = [item.strip() for item in symbols.split(",") if item.strip()]
    if not codes:
        raise HTTPException(status_code=400, detail="symbols is required")
    if len(codes) > 100:
        raise HTTPException(status_code=400, detail="at most 100 symbols per request")
    data = quotes.snapshot(market, codes)
    return {"market": market, "quotes": data, "count": len(data)}


@router.get("/{market}/quality", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_quality(
    market: str,
    universe: str = "all",
    interval: str = "1d",
    days: int = Query(60, ge=10, le=250),
):
    try:
        return health.report(market, universe, interval, days)
    except Exception as exc:  # noqa: BLE001 - surface a market-data error
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{market}/instruments", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_instruments(
    market: str,
    q: str = "",
    limit: int = Query(50, ge=1, le=500),
):
    """Search one market's instruments, each with its effective trading rules."""
    market_spec = _market(market)
    if market_spec.key == "cn_a":
        from backend.indicators.compute import symbol_search

        rows = symbol_search(q, limit, market="cn_a")
    else:
        rows = [
            {
                "market": row["market"],
                "symbol": row["symbol"],
                "name": row["name"] or "",
                "exchange_id": row["exchange_id"] or "",
                "market_type": row["market_type"] or "",
                "currency": row["currency"] or "",
            }
            for row in instruments.search(market_spec.key, q, limit)
        ]
    rule_map = trading_rules.resolve_many(market_spec.key, [str(row["symbol"]) for row in rows])
    for row in rows:
        row["rules"] = rule_map.for_symbol(str(row["symbol"])).as_dict()
    return {"instruments": rows}


class RulesBody(BaseModel):
    lot_size: float | None = None
    tick_size: float | None = None
    price_limit_pct: float | None = None
    multiplier: float | None = None
    margin_rate: float | None = None
    maintenance_margin_rate: float | None = None
    t_plus_one: bool | None = None
    shortable: bool | None = None
    tradable: bool | None = None


@router.get("/{market}/instrument-rules", dependencies=[Depends(require_scope(SCOPE_READ))])
def read_instrument_rules(market: str, symbol: str = Query(..., min_length=1)):
    market_spec = _market(market)
    return {"rules": trading_rules.resolve(market_spec.key, symbol).as_dict()}


@router.put("/{market}/instrument-rules", dependencies=[Depends(require_scope(SCOPE_DATA))])
def write_instrument_rules(market: str, body: RulesBody, symbol: str = Query(..., min_length=1)):
    market_spec = _market(market)
    try:
        row = trading_rules.upsert_rules(market_spec.key, symbol, body.model_dump())
    except (ValueError, spec.MarketError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"rules": row.as_dict()}


@router.delete(
    "/{market}/instrument-rules", dependencies=[Depends(require_scope(SCOPE_DATA))]
)
def delete_instrument_rules(market: str, symbol: str = Query(..., min_length=1)):
    market_spec = _market(market)
    try:
        deleted = trading_rules.delete_rules(market_spec.key, symbol)
    except (ValueError, spec.MarketError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"no override for '{symbol}'")
    return {"deleted": True, "rules": trading_rules.resolve(market_spec.key, symbol).as_dict()}


@router.get("/{market}/rules", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_market_rules(
    market: str,
    q: str = "",
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Stored overrides (``*`` is the market-wide row) plus the code defaults."""
    market_spec = _market(market)
    try:
        return trading_rules.list_rules(market_spec.key, q=q, limit=limit, offset=offset)
    except spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{market}/ticks", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_ticks(
    market: str,
    symbol: str = Query(..., min_length=1),
    start: str = "",
    end: str = "",
    limit: int = Query(1_000, ge=1, le=ticks.MAX_READ_TICKS),
):
    """Raw prints for one instrument; ``start``/``end`` are inclusive dates."""
    market_spec = _market(market)
    for value in (start, end):
        if value and _parse_date(value) is None:
            raise HTTPException(status_code=400, detail=f"invalid date '{value}'")
    try:
        return {
            "market": market_spec.key,
            "symbol": symbol,
            "ticks": ticks.load_ticks(market_spec.key, symbol, start=start, end=end, limit=limit),
        }
    except spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/{market}/ticks/coverage", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_tick_coverage(market: str, symbol: str = Query(..., min_length=1)):
    """Imported tick months for one instrument."""
    market_spec = _market(market)
    try:
        return ticks.coverage(market_spec.key, symbol)
    except spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/{market}/data-source", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_data_source(market: str):
    """Which source currently serves this market's quotes and bars."""
    market_spec = _market(market)
    from backend.trading import broker_data

    broker = broker_data.capabilities(market_spec.key)
    return {
        "market": market_spec.key,
        "broker": broker,
        "quotes": "broker" if broker.get("quotes") else "vendor",
        "bars": "broker" if broker.get("bars") else "vendor",
    }


@router.get("/{market}/coverage", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_coverage(market: str, interval: str = "1d"):
    market_spec = _market(market)
    try:
        spec.check_interval(market_spec.key, interval)
    except spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    try:
        return bars.coverage(market_spec.key, interval)
    except Exception as exc:
        logger.warning("coverage failed for %s/%s: %s", market_spec.key, interval, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


@router.get(
    "/{market}/history",
    dependencies=[Depends(require_scope(SCOPE_READ))],
)
def instrument_history_status(
    market: str,
    symbol: str = Query(..., min_length=1, description="Instrument code, e.g. AAPL or LTC/USDT"),
    interval: str = "1d",
):
    """Whether an instrument already has stored bars (preflight for on-demand sync)."""
    market_spec = _market(market)
    try:
        symbol = spec.normalize_symbol(market_spec.key, symbol)
        spec.check_interval(market_spec.key, interval)
    except spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    try:
        return bars.instrument_history(market_spec.key, symbol, interval)
    except Exception as exc:  # noqa: BLE001 - surface a readable data-layer error
        logger.warning("instrument history failed for %s/%s: %s", market_spec.key, symbol, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc


@router.post(
    "/{market}/history",
    dependencies=[Depends(require_scope(SCOPE_DATA))],
)
def sync_instrument_history(
    market: str,
    symbol: str = Query(..., min_length=1, description="Instrument code, e.g. AAPL or LTC/USDT"),
    start: str | None = None,
    end: str | None = None,
    interval: str = "1d",
    force: bool = False,
):
    """Fetch and store history for one instrument that has no stored bars."""
    market_spec = _market(market)
    try:
        symbol = spec.normalize_symbol(market_spec.key, symbol)
        spec.check_interval(market_spec.key, interval)
    except spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if market_spec.key == "cn_a" and interval == "1d":
        raise HTTPException(
            status_code=409,
            detail="A-share daily history is maintained by the Data module; sync the dataset instead.",
        )
    try:
        info = bars.instrument_history(market_spec.key, symbol, interval)
    except Exception as exc:  # noqa: BLE001
        logger.warning("instrument history failed for %s/%s: %s", market_spec.key, symbol, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc
    if int(info.get("rows") or 0) > 0 and not force:
        return {"status": "ready", **info}
    if not market_spec.providers:
        raise HTTPException(
            status_code=409,
            detail=f"no history provider for market '{market_spec.key}'",
        )
    try:
        result = history.enqueue_symbols(
            market_spec.key, [symbol], _parse_date(start), _parse_date(end), interval
        )
    except history.HistoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return JSONResponse(status_code=202, content={**result, "status": "queued"})


@router.get("/{market}/universes", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_universes(market: str):
    market_spec = _market(market)
    return {"universes": universes.list_universes(market_spec.key)}


__all__ = ["router"]


class WatchlistBody(BaseModel):
    market: str = spec.DEFAULT_MARKET
    symbol: str
    name: str = ""
    note: str = ""


@router.get("/watchlist", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_watchlist(market: str = ""):
    return {"items": watchlist.list_items(market)}


@router.post("/watchlist", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def add_watchlist(body: WatchlistBody):
    _market(body.market)
    return {"item": watchlist.add(body.market, body.symbol, body.name, body.note)}


@router.delete("/watchlist/{item_id}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def delete_watchlist(item_id: int):
    if not watchlist.remove(item_id):
        raise HTTPException(status_code=404, detail=f"unknown watchlist item '{item_id}'")
    return {"status": "deleted", "id": item_id}
