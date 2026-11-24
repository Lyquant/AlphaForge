"""Indicators API — the technical-indicator library and its values."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_INDICATOR_WRITE, SCOPE_READ, require_scope
from backend.core import jobs, worker
from backend.indicators import alerts as alert_service
from backend.indicators import catalog, compute, custom
from backend.markets import spec as market_spec

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/indicator", tags=["indicator"])

_CACHE_TTL = 30.0
_CACHE_SIZE = 128
_cache: OrderedDict[str, tuple[float, dict]] = OrderedDict()
_cache_lock = threading.Lock()


def _cache_key(
    indicator: str,
    symbol: str,
    market: str,
    interval: str,
    params: dict,
    start: str | None,
    end: str | None,
    formula: str,
) -> str:
    return json.dumps(
        [indicator, symbol, market, interval, params, start, end, formula],
        sort_keys=True,
        default=str,
    )


def _cache_get(key: str) -> dict | None:
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _CACHE_TTL:
            _cache.move_to_end(key)
            return hit[1]
        if hit:
            _cache.pop(key, None)
    return None


def _cache_put(key: str, payload: dict) -> None:
    with _cache_lock:
        _cache[key] = (time.time(), payload)
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)


def _sample(payload: dict, points: int) -> dict:
    """Downsample the aligned arrays to at most ``points`` chart points."""
    dates = payload.get("dates") or []
    if not points or len(dates) <= points:
        return payload
    step = max(1, (len(dates) + points - 1) // points)
    indexes = list(range(0, len(dates), step))
    if indexes[-1] != len(dates) - 1:
        indexes.append(len(dates) - 1)
    sampled = dict(payload)
    sampled["dates"] = [dates[i] for i in indexes]
    sampled["bars"] = {
        key: [values[i] for i in indexes] for key, values in payload["bars"].items()
    }
    series_payload = payload.get("series")
    if isinstance(series_payload, dict):
        sampled["series"] = {
            key: [values[i] for i in indexes] for key, values in series_payload.items()
        }
    elif isinstance(series_payload, list):
        sampled["series"] = [
            {
                **row,
                "series": {
                    name: [values[i] for i in indexes]
                    for name, values in (row.get("series") or {}).items()
                },
            }
            for row in series_payload
        ]
    sampled["downsampled"] = True
    sampled["source_points"] = len(dates)
    return sampled


def _clean(series) -> list[float | None]:
    return [None if v is None or v != v else float(v) for v in series.tolist()]


def _date_labels(index, interval: str) -> list[str]:
    """Daily labels stay dates; intraday bars need their time to stay distinct."""
    fmt = "%Y-%m-%d" if interval in ("1d", "1w") else "%Y-%m-%d %H:%M"
    return [stamp.strftime(fmt) for stamp in index]


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


@router.get("/catalog", dependencies=[Depends(require_scope(SCOPE_READ))])
def indicator_catalog():
    """Built-in definitions plus the first page of custom indicators."""
    custom_rows = custom.list_custom(limit=200)
    definitions = catalog.all_indicators() + [
        custom.as_definition(row) for row in custom_rows
    ]
    categories = [{"key": key, "label": label} for key, label in catalog.CATEGORIES]
    if custom_rows:
        categories.append({"key": "custom", "label": "My indicators"})
    return {
        "indicators": definitions,
        "categories": categories,
        "custom_total": custom.count_custom(),
    }


class CustomIndicatorBody(BaseModel):
    name: str
    formula: str
    panel: str = "subpanel"
    description: str = ""


class CustomIndicatorUpdate(BaseModel):
    formula: str
    note: str = ""


@router.get("/custom", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_custom_indicators(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    q: str = "",
):
    return {
        "indicators": [
            custom.as_definition(row)
            for row in custom.list_custom(limit=limit, offset=offset, q=q)
        ],
        "total": custom.count_custom(q),
        "limit": limit,
        "offset": offset,
    }


@router.post("/custom", dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))])
def create_custom_indicator(body: CustomIndicatorBody):
    try:
        row = custom.create_custom(
            body.name, body.formula, panel=body.panel, description=body.description
        )
    except compute.IndicatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"indicator": custom.as_definition(row)}


@router.delete("/custom/{key}", dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))])
def delete_custom_indicator(key: str):
    if not key.startswith("custom:"):
        raise HTTPException(status_code=400, detail="only custom indicators can be deleted")
    if not custom.delete_custom(key):
        raise HTTPException(status_code=404, detail=f"unknown custom indicator '{key}'")
    return {"status": "deleted", "key": key}


@router.put("/custom/{key}", dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))])
def update_custom_indicator(key: str, body: CustomIndicatorUpdate):
    if not key.startswith("custom:"):
        raise HTTPException(status_code=400, detail="only custom indicators can be updated")
    try:
        row = custom.update_custom(key, body.formula, note=body.note)
    except compute.IndicatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown custom indicator '{key}'")
    return {"indicator": custom.as_definition(row)}


@router.get("/custom/{key}/versions", dependencies=[Depends(require_scope(SCOPE_READ))])
def custom_versions(
    key: str,
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return {
        "versions": custom.list_versions(key, limit, offset),
        "total": custom.count_versions(key),
    }


@router.get(
    "/custom/{key}/versions/{version}", dependencies=[Depends(require_scope(SCOPE_READ))]
)
def custom_version(key: str, version: int):
    row = custom.get_version(key, version)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown version {version} for '{key}'")
    return {"version": row}


@router.post(
    "/custom/{key}/versions/{version}/restore",
    dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))],
)
def restore_custom_version(key: str, version: int):
    row = custom.get_version(key, version)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown version {version} for '{key}'")
    try:
        updated = custom.update_custom(key, row["formula"], note=f"restored from v{version}")
    except compute.IndicatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"indicator": custom.as_definition(updated or {})}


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
    points: int = Query(800, ge=50, le=4000),
):
    """Indicator values for one instrument, with the bars they were computed from."""
    custom_row = custom.get_custom(indicator) if indicator.startswith("custom:") else None
    builtin = None if custom_row else catalog.get(indicator)
    if not custom_row and builtin is None:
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
    formula = str(custom_row["formula"]) if custom_row else ""
    cache_key = _cache_key(
        indicator, symbol, market, interval, parsed, start, end, formula
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return _sample(cached, points)

    try:
        market_spec.check_interval(market_spec.get_market(market).key, interval)
        frame = compute.load_bars(symbol, start_date, end_date, market=market, interval=interval)
        if custom_row:
            output = custom.evaluate(custom_row["formula"], frame)
            series_map = {custom.as_definition(custom_row)["outputs"][0]: output}
        else:
            assert builtin is not None
            series_map = compute.compute(indicator, frame, parsed)
    except (compute.IndicatorError, market_spec.MarketError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("indicator compute failed (%s/%s): %s", indicator, symbol, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc

    if frame.empty:
        raise HTTPException(status_code=404, detail=f"no bars for '{symbol}' in that window")

    info = compute.symbol_info(symbol, market=market)
    dates = _date_labels(frame.index, interval)
    definition_payload = (
        custom.as_definition(custom_row) if custom_row else builtin.as_dict()  # type: ignore[union-attr]
    )
    payload = {
        "indicator": definition_payload,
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
            "factor": _clean(frame["factor"]) if "factor" in frame else [],
        },
        "series": {name: _clean(values) for name, values in series_map.items()},
        "resolved_params": {} if custom_row else compute.resolve_params(builtin, parsed),  # type: ignore[arg-type]
    }
    _cache_put(cache_key, payload)
    return _sample(payload, points)


class BatchIndicatorItem(BaseModel):
    id: str = ""
    key: str
    params: dict = Field(default_factory=dict)


class BatchValuesBody(BaseModel):
    symbol: str
    market: str = market_spec.DEFAULT_MARKET
    interval: str = "1d"
    start: str | None = None
    end: str | None = None
    points: int = 800
    indicators: list[BatchIndicatorItem] = Field(default_factory=list)


MAX_BATCH_INDICATORS = 20


def _batch_signature(key: str, params: dict, formula: str) -> str:
    return json.dumps([key, params, formula], sort_keys=True, default=str)


def _resolve_definition(key: str):
    custom_row = custom.get_custom(key) if key.startswith("custom:") else None
    builtin = None if custom_row else catalog.get(key)
    if not custom_row and builtin is None:
        return None, None
    return custom_row, builtin


def _evaluate_indicator(key: str, frame, params: dict, custom_row, builtin):
    if custom_row is not None:
        output = custom.evaluate(custom_row["formula"], frame)
        definition = custom.as_definition(custom_row)
        return definition, {definition["outputs"][0]: output}, {}
    assert builtin is not None
    return builtin.as_dict(), compute.compute(key, frame, params), compute.resolve_params(builtin, params)


@router.post("/values/batch", dependencies=[Depends(require_scope(SCOPE_READ))])
def indicator_values_batch(body: BatchValuesBody):
    """Several indicators over one instrument, computed from one bar load.

    All overlays and subpanels share the exact same dates/bars after a single
    downsample pass, so the chart can align them without client-side joins.
    """
    entries = body.indicators or []
    if not entries:
        raise HTTPException(status_code=400, detail="at least one indicator is required")
    if len(entries) > MAX_BATCH_INDICATORS:
        raise HTTPException(
            status_code=400,
            detail=f"at most {MAX_BATCH_INDICATORS} indicators per batch",
        )

    definitions: dict[str, tuple] = {}
    first_index: dict[str, int] = {}
    resolved: list[tuple[BatchIndicatorItem, object, object, str]] = []
    for index, item in enumerate(entries):
        key = str(item.key or "").strip()
        if not key:
            raise HTTPException(status_code=400, detail=f"indicators[{index}]: key is required")
        if key not in definitions:
            definitions[key] = _resolve_definition(key)
        custom_row, builtin = definitions[key]
        if custom_row is None and builtin is None:
            raise HTTPException(
                status_code=400,
                detail=f"indicators[{index}]: unknown indicator '{key}'",
            )
        formula = str(custom_row["formula"]) if custom_row else ""
        resolved.append((item, custom_row, builtin, formula))
        first_index.setdefault(_batch_signature(key, item.params, formula), index)

    signatures = sorted(
        {_batch_signature(item.key, item.params, formula) for item, _c, _b, formula in resolved}
    )
    cache_key = json.dumps(
        [
            "batch",
            body.symbol,
            body.market,
            body.interval,
            body.start,
            body.end,
            signatures,
        ],
        sort_keys=True,
        default=str,
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return _sample(cached, body.points)

    try:
        market_spec.check_interval(market_spec.get_market(body.market).key, body.interval)
        frame = compute.load_bars(
            body.symbol,
            _parse_date(body.start),
            _parse_date(body.end),
            market=body.market,
            interval=body.interval,
        )
    except (compute.IndicatorError, market_spec.MarketError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.warning("indicator batch bars failed (%s): %s", body.symbol, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc

    if frame.empty:
        raise HTTPException(
            status_code=404,
            detail=f"no bars for '{body.symbol}' in that window",
        )

    computed: dict[str, tuple] = {}
    for item, custom_row, builtin, formula in resolved:
        signature = _batch_signature(item.key, item.params, formula)
        if signature in computed:
            continue
        try:
            computed[signature] = _evaluate_indicator(
                item.key, frame, item.params, custom_row, builtin
            )
        except compute.IndicatorError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"indicators[{first_index[signature]}]: {exc}",
            ) from exc
        except Exception as exc:  # noqa: BLE001
            logger.warning("indicator batch failed (%s): %s", item.key, exc)
            raise HTTPException(
                status_code=400,
                detail=f"indicators[{first_index[signature]}]: {exc}",
            ) from exc

    info = compute.symbol_info(body.symbol, market=body.market)
    dates = _date_labels(frame.index, body.interval)
    results = []
    for index, (item, _custom_row, _builtin, formula) in enumerate(resolved):
        signature = _batch_signature(item.key, item.params, formula)
        definition, series_map, resolved_params = computed[signature]
        results.append(
            {
                "id": item.id or f"i{index}",
                "key": item.key,
                "label": definition.get("label") or item.key,
                "category": definition.get("category") or "",
                "panel": definition.get("panel") or "subpanel",
                "formula": definition.get("formula") or formula,
                "custom": bool(definition.get("custom")),
                "outputs": definition.get("outputs") or list(series_map),
                "resolved_params": resolved_params,
                "series": {name: _clean(values) for name, values in series_map.items()},
            }
        )
    payload = {
        "market": body.market,
        "symbol": body.symbol,
        "interval": body.interval,
        "name": info.get("name") or "",
        "dates": dates,
        "bars": {
            "open": _clean(frame["open"]),
            "high": _clean(frame["high"]),
            "low": _clean(frame["low"]),
            "close": _clean(frame["close"]),
            "volume": _clean(frame["volume"]) if "volume" in frame else [],
            "factor": _clean(frame["factor"]) if "factor" in frame else [],
        },
        "series": results,
    }
    _cache_put(cache_key, payload)
    return _sample(payload, body.points)


class AlertBody(BaseModel):
    indicator_key: str
    symbol: str = ""
    market: str = market_spec.DEFAULT_MARKET
    universe: str = ""
    params: dict = {}
    rule: dict = {}
    channels: list[str] = ["browser"]
    interval_seconds: int = 300
    indicator_version: int | None = None


class AlertPatch(BaseModel):
    status: str | None = None
    params: dict | None = None
    rule: dict | None = None
    symbol: str | None = None
    universe: str | None = None
    market: str | None = None


@router.get("/alerts", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_alerts(
    status: str = "",
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return {
        "alerts": alert_service.list_alerts(status, limit, offset),
        "total": alert_service.count_alerts(status),
    }


@router.get("/alerts/events", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_alert_events(
    alert_id: str = "",
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return {
        "events": alert_service.events(alert_id, limit, offset),
        "total": alert_service.count_events(alert_id),
    }


@router.post("/alerts", dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))])
def create_alert(body: AlertBody):
    try:
        row = alert_service.create(
            body.indicator_key,
            body.symbol,
            market=body.market,
            universe=body.universe,
            params=body.params,
            rule=body.rule,
            channels=body.channels,
            interval_seconds=body.interval_seconds,
            indicator_version=body.indicator_version,
        )
    except alert_service.AlertError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"alert": row}


@router.post("/alerts/run", dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))])
def run_all_alerts(sync: bool = False):
    if sync:
        return {"triggered": alert_service.check_all()}
    job_id = jobs.new_job_id("cj-indicator")
    try:
        jobs.enqueue_job(
            job_id,
            "indicator_alerts",
            total=alert_service.count_alerts("running"),
            dedupe_key="indicator_alerts",
            priority=80,
        )
    except jobs.JobConflict as exc:
        return {"status": "queued", "job_id": exc.job_id, "deduplicated": True}
    worker.submit(job_id)
    return {"status": "queued", "job_id": job_id}


@router.post(
    "/alerts/{alert_id}/run", dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))]
)
def run_alert(alert_id: str):
    try:
        return alert_service.check(alert_id)
    except alert_service.AlertError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/alerts/{alert_id}", dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))])
def update_alert(alert_id: str, body: AlertPatch):
    row = alert_service.update(alert_id, **body.model_dump(exclude_none=True))
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown alert '{alert_id}'")
    return {"alert": row}


@router.delete("/alerts/{alert_id}", dependencies=[Depends(require_scope(SCOPE_INDICATOR_WRITE))])
def delete_alert(alert_id: str):
    if not alert_service.delete(alert_id):
        raise HTTPException(status_code=404, detail=f"unknown alert '{alert_id}'")
    return {"status": "deleted", "alert_id": alert_id}
