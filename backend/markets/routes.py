"""Market catalog API — what the frontend builds its selectors from."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.auth_tokens import SCOPE_READ, require_scope
from backend.markets import bars, instruments, spec, universes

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


@router.get("/{market}/instruments", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_instruments(
    market: str,
    q: str = "",
    limit: int = Query(50, ge=1, le=500),
):
    """Search one market's instruments."""
    market_spec = _market(market)
    if market_spec.key == "cn_a":
        from backend.indicators.compute import symbol_search

        return {"instruments": symbol_search(q, limit, market="cn_a")}
    rows = instruments.search(market_spec.key, q, limit)
    return {
        "instruments": [
            {
                "market": row["market"],
                "symbol": row["symbol"],
                "name": row["name"] or "",
                "exchange_id": row["exchange_id"] or "",
                "market_type": row["market_type"] or "",
                "currency": row["currency"] or "",
            }
            for row in rows
        ]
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


@router.get("/{market}/universes", dependencies=[Depends(require_scope(SCOPE_READ))])
def market_universes(market: str):
    market_spec = _market(market)
    return {"universes": universes.list_universes(market_spec.key)}


__all__ = ["router"]
