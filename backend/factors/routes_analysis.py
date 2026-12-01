"""Factor analysis routes — IC, decay, long/short and risk.

Analysis is expensive, so reports are persisted in `factor_analysis_cache`
(see `engine/analysis_cache.py`) and served from there on the next request.
The in-process cache in front of it only avoids the extra DB round trip.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import date

from fastapi import APIRouter, HTTPException, Query

from backend.core.db import execute_one
from backend.core.market_db import MarketDataError as CoreMarketDataError
from backend.core.market_db import init_market_pool, is_available
from backend.factors.engine import analysis_cache
from backend.factors.engine.ast import fields, forward_lookahead, lookback
from backend.factors.engine.errors import ExpressionError, MarketDataError, UniverseError
from backend.factors.engine.evaluation import (
    DEFAULT_DECAY_PERIODS,
    decay,
    report,
)
from backend.factors.engine.evaluator import evaluate_frame
from backend.factors.engine.neutralize import neutralize_values
from backend.factors.engine.neutralize import normalize_mode as normalize_neutralize
from backend.factors.engine.panel import load_panel
from backend.factors.engine.parser import compile_expression
from backend.factors.engine.processors import apply_processors
from backend.factors.engine.serialization import sanitize
from backend.markets import spec as market_spec

logger = logging.getLogger(__name__)
router = APIRouter()

_CACHE_TTL = float(os.getenv("ANALYSIS_CACHE_TTL", "600"))
_MIN_SYMBOLS = int(os.getenv("ANALYSIS_MIN_SYMBOLS", "20"))
_MIN_DATES = int(os.getenv("ANALYSIS_MIN_DATES", "20"))


def _require_sample(symbols: int, dates: int) -> None:
    if symbols < _MIN_SYMBOLS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"analysis needs at least {_MIN_SYMBOLS} symbols; "
                f"the selected universe has {symbols}"
            ),
        )
    if dates < _MIN_DATES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"analysis needs at least {_MIN_DATES} trading days; "
                f"the selected window has {dates}"
            ),
        )
_ANALYSIS_SEMAPHORE = threading.BoundedSemaphore(int(os.getenv("ANALYSIS_CONCURRENCY", "2")))
_cache_lock = threading.Lock()
_report_cache: dict[tuple, tuple[float, dict]] = {}


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date: {value!r}") from None


def _factor(factor_name: str) -> dict:
    row = execute_one(
        "SELECT factor_name, expression, processors, category, description, factor_type, "
        "forward_period FROM factor_registry WHERE factor_name=%s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not row:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")
    if not (row.get("expression") or "").strip():
        raise HTTPException(status_code=400, detail=f"Factor '{factor_name}' has no expression")
    return row


def _processors(row: dict) -> list[str]:
    value = row.get("processors") or []
    if isinstance(value, str):
        import json

        try:
            value = json.loads(value)
        except ValueError:
            return []
    return [str(v) for v in value] if isinstance(value, list) else []


def _ensure_market_ready() -> None:
    try:
        init_market_pool()
        if not is_available():
            raise HTTPException(status_code=503, detail="market database is not reachable")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"market database error: {exc}") from None


def _check_market(market: str, interval: str) -> None:
    try:
        market_spec.check_interval(market_spec.get_market(market).key, interval)
    except market_spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _models(
    factor_row: dict,
    market: str,
    universe: str,
    interval: str,
    start: date,
    end: date,
    forward_period: int,
    neutralize_mode: str = "none",
):
    _ensure_market_ready()
    _check_market(market, interval)
    expression = factor_row["expression"].strip()
    ast = compile_expression(expression)
    load_fields = set(fields(ast)) | {"close"}
    if neutralize_mode in ("size", "both"):
        load_fields.add("factor")
    warmup = lookback(ast)
    lookahead = forward_lookahead(ast)
    try:
        panel = load_panel(
            market,
            universe,
            interval,
            start=start,
            end=end,
            fields=load_fields,
            lookback=warmup,
            forward=max(forward_period, lookahead, max(DEFAULT_DECAY_PERIODS), 1),
        )
    except UniverseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except MarketDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    values = panel.slice(evaluate_frame(ast, panel))
    values = apply_processors(values, _processors(factor_row))
    if neutralize_mode != "none":
        values = neutralize_values(values, panel, neutralize_mode)
    return panel, values, expression


def _cache_key(
    factor_name: str,
    expression_hash: str,
    processors_hash: str,
    market: str,
    universe: str,
    interval: str,
    forward_period: int,
    start: date,
    end: date,
) -> tuple:
    return (
        factor_name,
        expression_hash,
        processors_hash,
        market,
        universe,
        interval,
        int(forward_period),
        start.isoformat(),
        end.isoformat(),
    )


def _with_metadata(payload: dict, row: dict, factor_name: str) -> dict:
    """Overlay current factor metadata on a cached report."""
    from backend.factors.services import _infer_category

    merged = dict(payload)
    merged["category"] = row.get("category") or _infer_category(factor_name)
    merged["description"] = row.get("description") or ""
    merged["factor_type"] = row.get("factor_type") or "time_series"
    return merged


@router.get("/analysis")
def analyze(
    factor_name: str = Query(...),
    market: str = market_spec.DEFAULT_MARKET,
    universe: str = "all",
    interval: str = "1d",
    neutralize: str = "none",
    forward_period: int | None = None,
    start_date: str = "",
    end_date: str = "",
    recompute: bool = False,
):
    start = _parse_date(start_date)
    end = _parse_date(end_date)
    _ensure_market_ready()
    row = _factor(factor_name)
    try:
        neutral = normalize_neutralize(neutralize)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    # The factor's declared horizon is the default; an explicit query parameter
    # overrides it. This keeps the detail chart aligned with the stored IC,
    # which compute writes at the same declared horizon.
    period = int(forward_period if forward_period is not None else (row.get("forward_period") or 1))
    period = max(1, min(period, 60))
    processors = _processors(row)
    expression_hash = analysis_cache.hash_parts(row["expression"].strip())
    processors_hash = analysis_cache.hash_parts(
        ",".join(processors) + ("" if neutral == "none" else f"|neutralize:{neutral}")
    )

    _check_market(market, interval)
    try:
        start, end = analysis_cache.resolve_window(market, interval, start, end)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except (CoreMarketDataError, MarketDataError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None

    key = _cache_key(
        factor_name,
        expression_hash,
        processors_hash,
        market,
        universe,
        interval,
        period,
        start,
        end,
    )

    if not recompute:
        with _cache_lock:
            hit = _report_cache.get(key)
            if hit and time.time() - hit[0] < _CACHE_TTL:
                return hit[1]

        cached = analysis_cache.get_report(
            factor_name,
            market,
            universe,
            interval,
            period,
            start,
            end,
            expression_hash,
            processors_hash,
        )
        if cached is not None:
            _require_sample(
                int(cached.get("symbol_count") or 0),
                int(cached.get("date_count") or 0),
            )
            payload = _with_metadata(cached, row, factor_name)
            payload["neutralize"] = neutral
            with _cache_lock:
                _report_cache[key] = (time.time(), payload)
            return payload

    try:
        with _ANALYSIS_SEMAPHORE:
            panel, values, expression = _models(
                row, market, universe, interval, start, end, period, neutral
            )
            payload = report(
                factor=values,
                close=panel.close(),
                forward_period=period,
                bars_per_year=market_spec.periods_per_year(market, interval),
            )
            _require_sample(len(panel.columns), int(payload.get("stats", {}).get("total_dates") or 0))
    except ExpressionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except (MarketDataError, UniverseError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None

    payload = analysis_cache.build_payload(
        factor_name,
        market,
        universe,
        period,
        row,
        expression,
        payload,
        len(panel.columns),
        interval=interval,
    )
    payload["neutralize"] = neutral
    with _cache_lock:
        _report_cache[key] = (time.time(), payload)
        while len(_report_cache) > 32:
            _report_cache.pop(next(iter(_report_cache)))
    analysis_cache.store_report(
        factor_name,
        market,
        universe,
        interval,
        period,
        start,
        end,
        expression_hash,
        processors_hash,
        payload,
    )
    return payload


@router.get("/{factor_name}/decay-history")
def decay_history(
    factor_name: str,
    market: str = market_spec.DEFAULT_MARKET,
    universe: str = "all",
    interval: str = "1d",
    neutralize: str = "none",
    start_date: str = "",
    end_date: str = "",
):
    start = _parse_date(start_date)
    end = _parse_date(end_date)
    _ensure_market_ready()
    row = _factor(factor_name)
    try:
        neutral = normalize_neutralize(neutralize)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    processors = _processors(row)
    expression_hash = analysis_cache.hash_parts(row["expression"].strip())
    processors_hash = analysis_cache.hash_parts(
        ",".join(processors) + ("" if neutral == "none" else f"|neutralize:{neutral}")
    )
    _check_market(market, interval)
    try:
        start, end = analysis_cache.resolve_window(market, interval, start, end)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except (CoreMarketDataError, MarketDataError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None

    cached = analysis_cache.get_report(
        factor_name,
        market,
        universe,
        interval,
        max(1, int(row.get("forward_period") or 1)),
        start,
        end,
        expression_hash,
        processors_hash,
    )
    if cached is not None and cached.get("decay_rows"):
        return sanitize(
            {
                "factor_name": factor_name,
                "market": market,
                "universe": universe,
                "interval": interval,
                "neutralize": neutral,
                "decay": cached["decay_rows"],
                "periods": list(DEFAULT_DECAY_PERIODS),
            }
        )

    try:
        with _ANALYSIS_SEMAPHORE:
            panel, values, _ = _models(
                row,
                market,
                universe,
                interval,
                start,
                end,
                max(DEFAULT_DECAY_PERIODS),
                neutral,
            )
            rows = decay(values, panel.close(), DEFAULT_DECAY_PERIODS)
    except ExpressionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except (MarketDataError, UniverseError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return sanitize(
        {
            "factor_name": factor_name,
            "market": market,
            "universe": universe,
            "interval": interval,
            "neutralize": neutral,
            "decay": rows,
            "periods": list(DEFAULT_DECAY_PERIODS),
        }
    )
