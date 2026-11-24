"""Indicators API — the technical-indicator library and its values."""

from __future__ import annotations

import json
import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.auth_tokens import SCOPE_READ, SCOPE_REGISTER, require_scope
from backend.indicators import catalog, compute, tradingview, tradingview_ports
from backend.markets import spec as market_spec
from backend.runtime import registry as script_registry
from backend.runtime import sandbox as script_sandbox
from backend.runtime import service as script_service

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
    """Every indicator definition, including active user-authored Python ones."""
    try:
        scripts = [
            script_service.definition(row)
            for row in script_registry.list_scripts("indicator")
            if row.get("status") == "active"
        ]
    except Exception as exc:
        logger.warning("user script catalog unavailable: %s", exc)
        scripts = []
    categories = [{"key": key, "label": label} for key, label in catalog.CATEGORIES]
    if scripts:
        categories.append({"key": "custom", "label": "Custom (Python)"})
    return {
        "indicators": catalog.all_indicators() + scripts,
        "categories": categories,
    }


@router.get("/sandbox", dependencies=[Depends(require_scope(SCOPE_READ))])
def sandbox_status():
    """The isolation mode and quotas applied to user-authored scripts."""
    return script_sandbox.info()


class SandboxTestRequest(BaseModel):
    workers: int = 4
    bars: int = 160


@router.post("/sandbox/test", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def sandbox_test(body: SandboxTestRequest):
    """Run a short concurrency probe through the real limiter."""
    try:
        return script_sandbox.benchmark(workers=body.workers, bars=body.bars)
    except script_sandbox.SandboxBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except script_sandbox.SandboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/symbols", dependencies=[Depends(require_scope(SCOPE_READ))])
def symbols(
    q: str = "",
    market: str = market_spec.DEFAULT_MARKET,
    limit: int = Query(50, ge=1, le=500),
):
    """Search tradable instruments for the picker."""
    try:
        return {"symbols": compute.symbol_search(q, limit, market=market)}
    except Exception as exc:
        logger.warning("symbol search failed: %s", exc)
        raise HTTPException(status_code=503, detail="market database unavailable") from exc


@router.get("/values", dependencies=[Depends(require_scope(SCOPE_READ))])
def indicator_values(
    indicator: str,
    symbol: str,
    market: str = market_spec.DEFAULT_MARKET,
    interval: str = "1d",
    start: str | None = None,
    end: str | None = None,
    params: str | None = None,
):
    """Indicator values for one instrument, with the bars they were computed from."""
    definition = catalog.get(indicator)
    imported = None
    if definition is None:
        imported = tradingview.get(indicator)
        port_key = (
            tradingview_ports.resolve(
                imported["key"], imported["name"], imported.get("catalog_kind", "")
            )
            if imported
            else None
        )
        if port_key is not None:
            definition = catalog.get(port_key)
    script = None
    if definition is None:
        script = script_registry.active_script(indicator)
    if definition is None and script is None:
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
        market_spec.check_interval(market_spec.get_market(market).key, interval)
        frame = compute.load_bars(symbol, start_date, end_date, market=market, interval=interval)
        if script is not None:
            result = script_service.run_indicator(
                script,
                frame,
                symbol=symbol,
                market=market,
                interval=interval,
                input_values=parsed,
            )
            symbol_info = compute.symbol_info(symbol, market=market)
            script_payload = script_service.payload(
                script,
                frame,
                result,
                market=market,
                symbol=symbol,
                interval=interval,
                name=symbol_info.get("name") or "",
            )
            try:
                script_registry.record_alerts(
                    script["script_key"], int(script["version"]), script_payload["alerts"]
                )
            except Exception as exc:
                logger.warning("alert persistence failed (%s): %s", indicator, exc)
            return script_payload
        assert definition is not None
        series_map = compute.compute(definition.key, frame, parsed)
    except script_sandbox.SandboxBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except script_sandbox.SandboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except compute.IndicatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("indicator compute failed (%s/%s): %s", indicator, symbol, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc

    if frame.empty:
        raise HTTPException(status_code=404, detail=f"no bars for '{symbol}' in that window")

    info = compute.symbol_info(symbol, market=market)
    dates = [d.strftime("%Y-%m-%d") for d in frame.index]
    payload = {
        "indicator": definition.as_dict(),
        "market": market,
        "symbol": symbol,
        "interval": interval,
        "name": info.get("name") or "",
        "dates": dates,
        "bars": {
            "open": _clean(frame["open"]),
            "high": _clean(frame["high"]),
            "low": _clean(frame["low"]),
            "close": _clean(frame["close"]),
            "volume": _clean(frame["volume"]) if "volume" in frame else [],
        },
        "series": {name: _clean(values) for name, values in series_map.items()},
        "resolved_params": compute.resolve_params(definition, parsed),
    }
    return payload


@router.get("/tradingview", dependencies=[Depends(require_scope(SCOPE_READ))])
def tradingview_catalog():
    """The captured TradingView community library, ranked and reference only."""
    return tradingview.catalog()


@router.get("/tradingview/{key}", dependencies=[Depends(require_scope(SCOPE_READ))])
def tradingview_script(key: str):
    """One imported script with its Pine source."""
    script = tradingview.get(key)
    if script is None:
        raise HTTPException(status_code=404, detail=f"unknown TradingView script '{key}'")
    return script
