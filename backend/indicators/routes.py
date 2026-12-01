"""Indicators API — the technical-indicator library and its values."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from datetime import date

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.auth_tokens import (
    SCOPE_INDICATOR_WRITE,
    SCOPE_READ,
    SCOPE_REGISTER,
    require_scope,
)
from backend.core import jobs, worker
from backend.indicators import alerts as alert_service
from backend.indicators import catalog, compute, custom, tradingview, tradingview_ports
from backend.markets import spec as market_spec
from backend.runtime import registry as script_registry
from backend.runtime import sandbox as script_sandbox
from backend.runtime import service as script_service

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
    """Downsample aligned arrays to at most ``points`` buckets.

    Bars are aggregated as OHLC (first open, max high, min low, last close,
    summed volume) rather than strided, so a long chart never invents or drops
    a candle's extremes. Indicator series take the bucket's last value, which
    is the value at the candle the bucket closes on.
    """
    dates = payload.get("dates") or []
    if not points or len(dates) <= points:
        return payload
    step = max(1, (len(dates) + points - 1) // points)
    buckets = [(i, min(i + step, len(dates))) for i in range(0, len(dates), step)]

    def first(values: list, a: int, b: int):
        for i in range(a, b):
            if i < len(values) and values[i] is not None:
                return values[i]
        return None

    def last(values: list, a: int, b: int):
        for i in range(b - 1, a - 1, -1):
            if i < len(values) and values[i] is not None:
                return values[i]
        return None

    def total(values: list, a: int, b: int):
        seen = [values[i] for i in range(a, min(b, len(values))) if values[i] is not None]
        return sum(seen) if seen else None

    def extreme(values: list, a: int, b: int, pick):
        seen = [values[i] for i in range(a, min(b, len(values))) if values[i] is not None]
        return pick(seen) if seen else None

    def aggregate(field: str, values: list, a: int, b: int):
        base = field[4:] if field.startswith("raw_") else field
        if base == "open":
            return first(values, a, b)
        if base == "high":
            return extreme(values, a, b, max)
        if base == "low":
            return extreme(values, a, b, min)
        if base in ("volume", "amount"):
            return total(values, a, b)
        return last(values, a, b)

    sampled = dict(payload)
    sampled["dates"] = [last(dates, a, b) or dates[b - 1] for a, b in buckets]
    if payload.get("times"):
        times = payload["times"]
        sampled["times"] = [last(times, a, b) for a, b in buckets]
    sampled["bars"] = {
        key: [aggregate(key, values, a, b) for a, b in buckets]
        for key, values in (payload.get("bars") or {}).items()
    }
    series_payload = payload.get("series")
    if isinstance(series_payload, dict):
        sampled["series"] = {
            key: [last(values, a, b) for a, b in buckets]
            for key, values in series_payload.items()
        }
    elif isinstance(series_payload, list):
        sampled["series"] = [
            {
                **row,
                "series": {
                    name: [last(values, a, b) for a, b in buckets]
                    for name, values in (row.get("series") or {}).items()
                },
            }
            for row in series_payload
        ]
    sampled["downsampled"] = True
    sampled["source_points"] = len(dates)
    sampled["bucket"] = step
    return sampled


def _clean(series) -> list[float | None]:
    return [None if v is None or v != v else float(v) for v in series.tolist()]


def _utc_index(index):
    if getattr(index, "tz", None) is not None:
        return index.tz_convert("UTC")
    return index.tz_localize("UTC")


def _date_labels(index, interval: str, market: str) -> list[str]:
    """Daily labels stay dates; intraday labels are market-local, not UTC."""
    if interval in ("1d", "1w"):
        return [stamp.strftime("%Y-%m-%d") for stamp in index]
    timezone = market_spec.get_market(market).timezone
    local = _utc_index(index).tz_convert(timezone)
    return [stamp.strftime("%Y-%m-%d %H:%M") for stamp in local]


def _epoch_ms(index) -> list[int]:
    return [int(stamp.value // 1_000_000) for stamp in _utc_index(index)]


_RANGE_DAYS = {"1y": 365, "3y": 365 * 3, "5y": 365 * 5, "10y": 365 * 10, "all": 0}


def _window_plan(start, end, range_name: str | None, interval: str):
    """Return (load_start, lookback_days, warmup_days, trim).

    ``trim`` is None, an explicit date, or ``("range", days)`` resolved against
    the last loaded bar so a preset never depends on the wall clock.
    """
    if start is not None:
        return start, None, compute.warmup_days(interval), start
    key = str(range_name or "").strip().lower()
    if key in _RANGE_DAYS:
        days = _RANGE_DAYS[key]
        if days == 0:
            return None, 0, 0, None
        return None, days + compute.warmup_days(interval), 0, ("range", days)
    return None, None, 0, None


def _trim_keep(frame, trim) -> int | None:
    if trim is None or frame.empty:
        return None
    if isinstance(trim, tuple):
        cutoff = frame.index[-1] - pd.Timedelta(days=trim[1])
    else:
        cutoff = pd.Timestamp(trim)
    return int((frame.index >= cutoff).sum())


def _trim_payload(payload: dict, keep: int | None) -> dict:
    dates = payload.get("dates") or []
    if keep is None or keep <= 0 or keep >= len(dates):
        return payload

    def tail(values):
        return values[-keep:] if isinstance(values, list) else values

    out = dict(payload)
    out["dates"] = tail(dates)
    if "times" in payload:
        out["times"] = tail(payload.get("times") or [])
    out["bars"] = {key: tail(values) for key, values in (payload.get("bars") or {}).items()}
    series = payload.get("series")
    if isinstance(series, dict):
        out["series"] = {key: tail(values) for key, values in series.items()}
    elif isinstance(series, list):
        out["series"] = [
            {**row, "series": {name: tail(values) for name, values in (row.get("series") or {}).items()}}
            for row in series
        ]
    return out


def _bar_payload(frame) -> dict:
    """Adjusted OHLCV plus raw prices derived from the row factor."""
    bars = {
        "open": _clean(frame["open"]),
        "high": _clean(frame["high"]),
        "low": _clean(frame["low"]),
        "close": _clean(frame["close"]),
        "volume": _clean(frame["volume"]) if "volume" in frame else [],
        "factor": _clean(frame["factor"]) if "factor" in frame else [],
    }

    def raw(values: list, factors: list) -> list[float | None]:
        out: list[float | None] = []
        for index, value in enumerate(values):
            factor = factors[index] if index < len(factors) else None
            if value is None or not factor or factor <= 0:
                out.append(None)
            else:
                out.append(value / factor)
        return out

    factors = bars["factor"]
    for field in ("open", "high", "low", "close"):
        bars[f"raw_{field}"] = raw(bars[field], factors)
    return bars


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


@router.get("/catalog", dependencies=[Depends(require_scope(SCOPE_READ))])
def indicator_catalog():
    """Built-in definitions plus custom formulas and active Python scripts."""
    custom_rows = custom.list_custom(limit=200)
    definitions = catalog.all_indicators() + [
        custom.as_definition(row) for row in custom_rows
    ]
    try:
        scripts = [
            script_service.definition(row)
            for row in script_registry.list_scripts("indicator")
            if row.get("status") == "active"
        ]
    except Exception as exc:  # noqa: BLE001 - the catalog must survive a runtime outage
        logger.warning("user script catalog unavailable: %s", exc)
        scripts = []
    definitions += scripts
    categories = [{"key": key, "label": label} for key, label in catalog.CATEGORIES]
    if custom_rows or scripts:
        categories.append({"key": "custom", "label": "My indicators"})
    return {
        "indicators": definitions,
        "categories": categories,
        "custom_total": custom.count_custom(),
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
    window: str | None = Query(None, alias="range"),
    params: str | None = None,
    points: int = Query(800, ge=50, le=4000),
):
    """Indicator values for one instrument, with the bars they were computed from."""
    custom_row = custom.get_custom(indicator) if indicator.startswith("custom:") else None
    builtin = None if custom_row else catalog.get(indicator)
    script = None
    if not custom_row and builtin is None:
        imported = tradingview.get(indicator)
        port_key = (
            tradingview_ports.resolve(
                imported["key"], imported["name"], imported.get("catalog_kind", "")
            )
            if imported
            else None
        )
        if port_key is not None:
            builtin = catalog.get(port_key)
        if builtin is None:
            script = script_registry.active_script(indicator)
    if not custom_row and builtin is None and script is None:
        raise HTTPException(status_code=404, detail=f"unknown indicator '{indicator}'")

    parsed: dict = {}
    if params:
        try:
            parsed = json.loads(params)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="params must be a JSON object") from None
        if not isinstance(parsed, dict):
            raise HTTPException(status_code=400, detail="params must be a JSON object")
    if builtin is not None and parsed:
        known = {param.name for param in builtin.params}
        unknown = sorted(set(parsed) - known)
        if unknown:
            # Silently falling back to the defaults hides a misspelled parameter
            # and returns a series the caller did not ask for.
            raise HTTPException(
                status_code=400,
                detail=f"unknown parameter(s) {unknown}; expected {sorted(known)}",
            )

    start_date = _parse_date(start)
    end_date = _parse_date(end)
    load_start, lookback, warmup, trim = _window_plan(start_date, end_date, window, interval)
    formula = str(custom_row["formula"]) if custom_row else ""
    cache_key = _cache_key(
        indicator, symbol, market, interval, parsed, start, end, f"{formula}|{window}|{warmup}"
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return _sample(cached, points)

    try:
        market_spec.check_interval(market_spec.get_market(market).key, interval)
        frame = compute.load_bars(
            symbol,
            load_start,
            end_date,
            market=market,
            interval=interval,
            lookback_days=lookback,
            warmup_days=warmup,
        )
        if script is not None:
            result = script_service.run_indicator(
                script,
                frame,
                symbol=symbol,
                market=market,
                interval=interval,
                input_values=parsed,
            )
            info = compute.symbol_info(symbol, market=market)
            script_payload = script_service.payload(
                script,
                frame,
                result,
                market=market,
                symbol=symbol,
                interval=interval,
                name=info.get("name") or "",
            )
            try:
                script_registry.record_alerts(
                    script["script_key"], int(script["version"]), script_payload["alerts"]
                )
            except Exception as exc:  # noqa: BLE001 - alerts must not fail the chart
                logger.warning("alert persistence failed (%s): %s", indicator, exc)
            script_payload = _trim_payload(script_payload, _trim_keep(frame, trim))
            _cache_put(cache_key, script_payload)
            return _sample(script_payload, points)
        if custom_row:
            definition = custom.as_definition(custom_row)
            series_map = custom.evaluate_outputs(
                custom_row["formula"], frame, default_name=definition["outputs"][0]
            )
        else:
            assert builtin is not None
            series_map = compute.compute(builtin.key, frame, parsed)
    except script_sandbox.SandboxBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except script_sandbox.SandboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except (compute.IndicatorError, market_spec.MarketError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("indicator compute failed (%s/%s): %s", indicator, symbol, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc

    if frame.empty:
        raise HTTPException(status_code=404, detail=f"no bars for '{symbol}' in that window")

    info = compute.symbol_info(symbol, market=market)
    definition_payload = (
        custom.as_definition(custom_row) if custom_row else builtin.as_dict()  # type: ignore[union-attr]
    )
    payload = {
        "indicator": definition_payload,
        "market": market,
        "symbol": symbol,
        "interval": interval,
        "name": info.get("name") or "",
        "dates": _date_labels(frame.index, interval, market),
        "times": _epoch_ms(frame.index),
        "bars": _bar_payload(frame),
        "series": {name: _clean(values) for name, values in series_map.items()},
        "resolved_params": {} if custom_row else compute.resolve_params(builtin, parsed),  # type: ignore[arg-type]
    }
    payload = _trim_payload(payload, _trim_keep(frame, trim))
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
    range: str | None = None
    points: int = 800
    indicators: list[BatchIndicatorItem] = Field(default_factory=list)


MAX_BATCH_INDICATORS = 40


def _batch_signature(key: str, params: dict, formula: str) -> str:
    return json.dumps([key, params, formula], sort_keys=True, default=str)


def _resolve_definition(key: str):
    custom_row = custom.get_custom(key) if key.startswith("custom:") else None
    builtin = None if custom_row else catalog.get(key)
    script = None
    if not custom_row and builtin is None:
        imported = tradingview.get(key)
        port_key = (
            tradingview_ports.resolve(
                imported["key"], imported["name"], imported.get("catalog_kind", "")
            )
            if imported
            else None
        )
        if port_key is not None:
            builtin = catalog.get(port_key)
        if builtin is None:
            script = script_registry.active_script(key)
    if not custom_row and builtin is None and script is None:
        return None, None, None
    return custom_row, builtin, script


def _evaluate_indicator(
    key: str,
    frame,
    params: dict,
    custom_row,
    builtin,
    script,
    *,
    market: str,
    symbol: str,
    interval: str,
):
    if script is not None:
        result = script_service.run_indicator(
            script,
            frame,
            symbol=symbol,
            market=market,
            interval=interval,
            input_values=params,
        )
        definition = script_service.definition(script)
        series_map = {
            name: values if isinstance(values, pd.Series) else pd.Series(values, index=frame.index)
            for name, values in (result.get("series") or {}).items()
        }
        try:
            script_registry.record_alerts(
                script["script_key"], int(script["version"]), result.get("alerts") or []
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("alert persistence failed (%s): %s", key, exc)
        return definition, series_map, result.get("inputs") or {}
    if custom_row is not None:
        definition = custom.as_definition(custom_row)
        series_map = custom.evaluate_outputs(
            custom_row["formula"], frame, default_name=definition["outputs"][0]
        )
        return definition, series_map, {}
    assert builtin is not None
    return builtin.as_dict(), compute.compute(builtin.key, frame, params), compute.resolve_params(builtin, params)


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
    resolved: list[tuple[BatchIndicatorItem, object, object, object, str]] = []
    for index, item in enumerate(entries):
        key = str(item.key or "").strip()
        if not key:
            raise HTTPException(status_code=400, detail=f"indicators[{index}]: key is required")
        if key not in definitions:
            definitions[key] = _resolve_definition(key)
        custom_row, builtin, script = definitions[key]
        if custom_row is None and builtin is None and script is None:
            raise HTTPException(
                status_code=400,
                detail=f"indicators[{index}]: unknown indicator '{key}'",
            )
        if builtin is not None and item.params:
            known = {param.name for param in builtin.params}
            unknown = sorted(set(item.params) - known)
            if unknown:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"indicators[{index}]: unknown parameter(s) {unknown}; "
                        f"expected {sorted(known)}"
                    ),
                )
        formula = (
            str(custom_row["formula"])
            if custom_row
            else f"python:{script['version']}" if script else ""
        )
        resolved.append((item, custom_row, builtin, script, formula))
        first_index.setdefault(_batch_signature(key, item.params, formula), index)

    signatures = sorted(
        {
            _batch_signature(item.key, item.params, formula)
            for item, _c, _b, _s, formula in resolved
        }
    )
    cache_key = json.dumps(
        [
            "batch",
            body.symbol,
            body.market,
            body.interval,
            body.start,
            body.end,
            body.range,
            signatures,
        ],
        sort_keys=True,
        default=str,
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return _sample(cached, body.points)

    start_date = _parse_date(body.start)
    end_date = _parse_date(body.end)
    load_start, lookback, warmup, trim = _window_plan(
        start_date, end_date, body.range, body.interval
    )
    try:
        market_spec.check_interval(market_spec.get_market(body.market).key, body.interval)
        frame = compute.load_bars(
            body.symbol,
            load_start,
            end_date,
            market=body.market,
            interval=body.interval,
            lookback_days=lookback,
            warmup_days=warmup,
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
    for item, custom_row, builtin, script, formula in resolved:
        signature = _batch_signature(item.key, item.params, formula)
        if signature in computed:
            continue
        try:
            computed[signature] = _evaluate_indicator(
                item.key,
                frame,
                item.params,
                custom_row,
                builtin,
                script,
                market=body.market,
                symbol=body.symbol,
                interval=body.interval,
            )
        except script_sandbox.SandboxBusy as exc:
            raise HTTPException(
                status_code=429,
                detail=f"indicators[{first_index[signature]}]: {exc}",
            ) from None
        except script_sandbox.SandboxError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"indicators[{first_index[signature]}]: {exc}",
            ) from None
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
    dates = _date_labels(frame.index, body.interval, body.market)
    results = []
    for index, (item, _custom_row, _builtin, _script, formula) in enumerate(resolved):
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
        "times": _epoch_ms(frame.index),
        "bars": _bar_payload(frame),
        "series": results,
    }
    payload = _trim_payload(payload, _trim_keep(frame, trim))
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
    interval: str = "1d"
    indicator_version: int | None = None


class AlertPatch(BaseModel):
    status: str | None = None
    params: dict | None = None
    rule: dict | None = None
    symbol: str | None = None
    universe: str | None = None
    market: str | None = None
    interval: str | None = None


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
            interval=body.interval,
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


@router.get("/tradingview", dependencies=[Depends(require_scope(SCOPE_READ))])
def tradingview_catalog():
    """The captured TradingView community library, ranked and reference only."""
    return tradingview.catalog()


@router.get("/tradingview/{key}", dependencies=[Depends(require_scope(SCOPE_READ))])
def tradingview_script(key: str):
    """One imported script's metadata (Pine source is not stored)."""
    script = tradingview.get(key)
    if script is None:
        raise HTTPException(status_code=404, detail=f"unknown TradingView script '{key}'")
    return script
