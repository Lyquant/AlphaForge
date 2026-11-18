"""Indicators API — the technical-indicator library and its values."""

from __future__ import annotations

import json
import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.auth_tokens import SCOPE_READ, require_scope
from backend.indicators import catalog, compute

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/indicator", tags=["indicator"])


def _clean(series) -> list[float | None]:
    return [None if v is None or v != v else float(v) for v in series.tolist()]


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


@router.get("/catalog", dependencies=[Depends(require_scope(SCOPE_READ))])
def indicator_catalog():
    """Every indicator definition with its parameters and formula."""
    return {
        "indicators": catalog.all_indicators(),
        "categories": [{"key": key, "label": label} for key, label in catalog.CATEGORIES],
    }


@router.get("/symbols", dependencies=[Depends(require_scope(SCOPE_READ))])
def symbols(q: str = "", limit: int = Query(50, ge=1, le=500)):
    """Search tradable instruments for the picker."""
    try:
        return {"symbols": compute.symbol_search(q, limit)}
    except Exception as exc:
        logger.warning("symbol search failed: %s", exc)
        raise HTTPException(status_code=503, detail="market database unavailable") from exc


@router.get("/values", dependencies=[Depends(require_scope(SCOPE_READ))])
def indicator_values(
    indicator: str,
    ts_code: str,
    start: str | None = None,
    end: str | None = None,
    params: str | None = None,
):
    """Indicator values for one instrument, with the bars they were computed from."""
    definition = catalog.get(indicator)
    if definition is None:
        raise HTTPException(status_code=404, detail=f"unknown indicator '{indicator}'")

    parsed: dict = {}
    if params:
        try:
            parsed = json.loads(params)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="params must be a JSON object") from None
        if not isinstance(parsed, dict):
            raise HTTPException(status_code=400, detail="params must be a JSON object")

    start_date = _parse_date(start)
    end_date = _parse_date(end)

    try:
        frame = compute.load_bars(ts_code, start_date, end_date)
        series_map = compute.compute(indicator, frame, parsed)
    except compute.IndicatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("indicator compute failed (%s/%s): %s", indicator, ts_code, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc

    if frame.empty:
        raise HTTPException(status_code=404, detail=f"no bars for '{ts_code}' in that window")

    info = compute.symbol_info(ts_code)
    dates = [d.strftime("%Y-%m-%d") for d in frame.index]
    payload = {
        "indicator": definition.as_dict(),
        "ts_code": ts_code,
        "name": info.get("name") or "",
        "dates": dates,
        "bars": {
            "open": _clean(frame["open"]),
            "high": _clean(frame["high"]),
            "low": _clean(frame["low"]),
            "close": _clean(frame["close"]),
            "volume": _clean(frame["volume"]),
        },
        "series": {name: _clean(values) for name, values in series_map.items()},
        "resolved_params": compute.resolve_params(definition, parsed),
    }
    return payload
