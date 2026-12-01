"""Market catalog API — what the frontend builds its selectors from."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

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
from backend.markets import calendar as market_calendar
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


@router.get(
    "/{market}/instruments/{symbol}/quality",
    dependencies=[Depends(require_scope(SCOPE_READ))],
)
def instrument_quality(
    market: str,
    symbol: str,
    interval: str = "1d",
    days: int = Query(120, ge=7, le=730),
):
    """Missing sessions, staleness and bad rows for one instrument."""
    market_spec = _market(market)
    try:
        code = spec.normalize_symbol(market_spec.key, symbol)
        spec.check_interval(market_spec.key, interval)
    except spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    try:
        return market_calendar.instrument_quality(market_spec.key, code, interval, days)
    except Exception as exc:  # noqa: BLE001 - one instrument must not 500 the page
        logger.warning("quality failed for %s/%s: %s", market_spec.key, code, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc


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


_SERIES_RANGE_DAYS = {"1y": 365, "3y": 365 * 3, "5y": 365 * 5, "10y": 365 * 10, "all": 0}


def _series_labels(index, interval: str, timezone: str):
    from zoneinfo import ZoneInfo

    if interval in ("1d", "1w"):
        return [stamp.strftime("%Y-%m-%d") for stamp in index], [
            int(stamp.tz_localize("UTC").value // 1_000_000)
            if getattr(stamp, "tzinfo", None) is None
            else int(stamp.value // 1_000_000)
            for stamp in index
        ]
    utc = (
        index.tz_localize("UTC")
        if getattr(index, "tz", None) is None
        else index.tz_convert("UTC")
    )
    return (
        [stamp.strftime("%Y-%m-%d %H:%M") for stamp in utc.tz_convert(ZoneInfo(timezone))],
        [int(stamp.value // 1_000_000) for stamp in utc],
    )


def _series_aggregate(columns: dict[str, list], points: int) -> dict[str, Any]:
    length = len(columns.get("close") or [])
    if not points or length <= points:
        return {**columns, "downsampled": False}
    step = max(1, (length + points - 1) // points)
    buckets = [(i, min(i + step, length)) for i in range(0, length, step)]

    def first(values, a, b):
        for i in range(a, b):
            if i < len(values) and values[i] is not None:
                return values[i]
        return None

    def last(values, a, b):
        for i in range(b - 1, a - 1, -1):
            if i < len(values) and values[i] is not None:
                return values[i]
        return None

    def total(field, values, a, b):
        seen = [values[i] for i in range(a, min(b, len(values))) if values[i] is not None]
        return sum(seen) if seen else None

    out: dict[str, Any] = {}
    for field, values in columns.items():
        base = field[4:] if field.startswith("raw_") else field
        if base == "open":
            out[field] = [first(values, a, b) for a, b in buckets]
        elif base == "high":
            out[field] = [max((values[i] for i in range(a, min(b, len(values))) if values[i] is not None), default=None) for a, b in buckets]
        elif base == "low":
            out[field] = [min((values[i] for i in range(a, min(b, len(values))) if values[i] is not None), default=None) for a, b in buckets]
        elif base in ("volume", "amount"):
            out[field] = [total(field, values, a, b) for a, b in buckets]
        else:
            out[field] = [last(values, a, b) for a, b in buckets]
    out["downsampled"] = True
    return out


@router.get("/{market}/series", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_series(
    market: str,
    symbol: str = Query(..., min_length=1),
    interval: str = "1d",
    window: str | None = Query(None, alias="range"),
    start: str | None = None,
    end: str | None = None,
    points: int = Query(1200, ge=50, le=4000),
):
    """One instrument's bars with no indicator: comparison overlays and exports."""
    market_spec = _market(market)
    try:
        code = spec.normalize_symbol(market_spec.key, symbol)
        spec.check_interval(market_spec.key, interval)
    except spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    end_date = _parse_date(end)
    if end_date is None:
        try:
            end_date = bars.latest_bar_date(market_spec.key, interval)
        except Exception:  # noqa: BLE001 - an empty market still answers
            end_date = date.today()
    start_date = _parse_date(start)
    if start_date is None:
        days = _SERIES_RANGE_DAYS.get(str(window or "").strip().lower())
        if days is None:
            start_date = end_date - timedelta(days=400)
        elif days == 0:
            start_date = date(1990, 1, 1)
        else:
            start_date = end_date - timedelta(days=days)
    fields: list[str] = [
        field
        for field in ("open", "high", "low", "close", "volume", "amount", "factor")
        if field in spec.available_fields(market_spec.key, interval)
    ]
    try:
        frame = bars.load_frame(market_spec.key, [code], interval, start_date, end_date, fields)
    except Exception as exc:  # noqa: BLE001
        logger.warning("series failed for %s/%s: %s", market_spec.key, code, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc
    if frame.empty:
        raise HTTPException(status_code=404, detail=f"no bars for '{code}' in that window")
    frame = frame.rename(columns={"trade_date": "ts"}).set_index("ts").sort_index()
    frame = frame.drop(columns=["symbol"])
    frame = frame.astype(float).tail(12000)
    dates, times = _series_labels(frame.index, interval, market_spec.timezone)

    def clean(series):
        return [None if value != value else float(value) for value in series.tolist()]

    columns: dict[str, list] = {str(field): clean(frame[field]) for field in fields}
    factors = columns.get("factor") or [None] * len(frame)
    for field in ("open", "high", "low", "close"):
        if field in columns:
            columns[f"raw_{field}"] = [
                None
                if value is None or not factors[i] or factors[i] <= 0
                else value / factors[i]
                for i, value in enumerate(columns[field])
            ]
    aggregated = _series_aggregate(columns, points)
    downsampled = bool(aggregated.pop("downsampled", False))
    if downsampled:
        length = len(dates)
        step = max(1, (length + points - 1) // points)
        buckets = [(i, min(i + step, length)) for i in range(0, length, step)]
        dates = [dates[b - 1] for _a, b in buckets]
        times = [times[b - 1] for _a, b in buckets]
    return {
        "market": market_spec.key,
        "symbol": code,
        "interval": interval,
        "dates": dates,
        "times": times,
        "bars": aggregated,
        "downsampled": downsampled,
        "source_points": int(len(frame)),
    }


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
