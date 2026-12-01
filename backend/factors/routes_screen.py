"""Cross-sectional screener over one factor expression.

This is the Markets → Screener backend: evaluate one expression over the
selected market/universe and return the latest cross-section, ranked by value.
It is deliberately read-only; saving interesting rows belongs to factors or
strategies.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.auth_tokens import SCOPE_READ, require_scope
from backend.core.db import execute_one
from backend.factors.engine.ast import fields as expression_fields
from backend.factors.engine.ast import lookback as expression_lookback
from backend.factors.engine.errors import ExpressionError
from backend.factors.engine.evaluator import evaluate_frame
from backend.factors.engine.panel import load_panel
from backend.factors.engine.parser import compile_expression
from backend.factors.engine.processors import apply_processors
from backend.markets import bars as market_bars
from backend.markets import spec as market_spec

router = APIRouter()


class ScreenBody(BaseModel):
    market: str = "cn_a"
    universe: str = "all"
    interval: str = "1d"
    expression: str = ""
    factor_name: str = ""
    direction: str = "high"
    top_n: int = 50
    min_amount: float = 0.0
    min_value: float | None = None
    max_value: float | None = None


@router.post("/screen", dependencies=[Depends(require_scope(SCOPE_READ))])
def screen(body: ScreenBody):
    market = market_spec.get_market(body.market).key
    interval = market_spec.check_interval(market, body.interval)
    if body.direction not in ("high", "low"):
        raise HTTPException(status_code=400, detail="direction must be 'high' or 'low'")
    top_n = max(1, min(200, int(body.top_n)))

    expression = body.expression.strip()
    processors: list[str] = []
    if body.factor_name.strip():
        row = execute_one(
            "SELECT expression, processors FROM factor_registry "
            "WHERE factor_name=%s AND deleted_at IS NULL",
            (body.factor_name.strip(),),
        )
        if not row:
            raise HTTPException(status_code=404, detail=f"unknown factor '{body.factor_name}'")
        expression = str(row.get("expression") or "")
        processors = list(row.get("processors") or [])
    if not expression:
        raise HTTPException(status_code=400, detail="expression or factor_name is required")

    try:
        ast = compile_expression(expression)
    except ExpressionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    latest = market_bars.latest_bar_date(market, interval)
    if latest is None:
        raise HTTPException(status_code=404, detail=f"no bars stored for {market}/{interval}")
    end = latest if isinstance(latest, date) else date.fromisoformat(str(latest))
    start = end - timedelta(days=10)
    available = set(market_spec.available_fields(market))
    wanted = (set(expression_fields(ast)) | {"close", "amount", "pct_chg"}) & available
    try:
        panel = load_panel(
            market,
            body.universe,
            interval,
            start=start,
            end=end,
            fields=wanted,
            lookback=max(expression_lookback(ast), 20),
            forward=0,
        )
        frame = panel.slice(evaluate_frame(ast, panel))
        if processors:
            frame = apply_processors(frame, processors)
    except Exception as exc:  # noqa: BLE001 - report the market/expression failure
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if frame.empty or len(frame.index) == 0:
        return {"date": None, "expression": expression, "rows": [], "total": 0, "universe_size": 0}
    stamp = frame.index[-1]
    values = frame.iloc[-1]
    close = panel.close()
    close_row = close.loc[stamp] if stamp in close.index else None
    amount = panel.fields.get("amount")
    amount_row = amount.loc[stamp] if amount is not None and stamp in amount.index else None
    pct = panel.fields.get("pct_chg")
    pct_row = pct.loc[stamp] if pct is not None and stamp in pct.index else None

    rows: list[dict] = []
    for symbol, raw in values.items():
        value = float(raw) if raw == raw else None
        if value is None:
            continue
        if body.min_value is not None and value < body.min_value:
            continue
        if body.max_value is not None and value > body.max_value:
            continue
        traded = float(amount_row.get(symbol, 0.0)) if amount_row is not None else 0.0
        if body.min_amount > 0 and traded < body.min_amount:
            continue
        rows.append(
            {
                "symbol": str(symbol),
                "value": value,
                "close": float(close_row.get(symbol, 0.0)) if close_row is not None else None,
                "pct_chg": float(pct_row.get(symbol, 0.0)) if pct_row is not None else None,
                "amount": traded,
            }
        )
    rows.sort(key=lambda row: row["value"], reverse=body.direction == "high")
    total = len(rows)
    rows = rows[:top_n]
    for index, row in enumerate(rows, start=1):
        row["rank"] = index
    return {
        "date": str(stamp.date()) if hasattr(stamp, "date") else str(stamp),
        "expression": expression,
        "rows": rows,
        "total": total,
        "universe_size": len(values),
    }


_RANGE_DAYS = {"1y": 365, "3y": 365 * 3, "5y": 365 * 5, "10y": 365 * 10, "all": 0}


@router.get("/{factor_name}/series", dependencies=[Depends(require_scope(SCOPE_READ))])
def factor_series(
    factor_name: str,
    market: str = "cn_a",
    universe: str = "all",
    interval: str = "1d",
    symbol: str = Query(..., min_length=1),
    window: str | None = Query(None, alias="range"),
    start: str | None = None,
    end: str | None = None,
):
    """One factor's value for one symbol over time (chart overlay)."""
    row = execute_one(
        "SELECT expression, processors FROM factor_registry "
        "WHERE factor_name=%s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown factor '{factor_name}'")
    expression = str(row.get("expression") or "")
    processors = list(row.get("processors") or [])
    try:
        market_key = market_spec.get_market(market).key
        interval = market_spec.check_interval(market_key, interval)
        code = market_spec.normalize_symbol(market_key, symbol)
        ast = compile_expression(expression)
    except Exception as exc:  # noqa: BLE001 - bad market/symbol/expression is a 400
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        latest = market_bars.latest_bar_date(market_key, interval)
    except Exception:  # noqa: BLE001 - an empty market still answers with a range
        latest = None
    end_date = date.fromisoformat(end) if end else (
        latest if isinstance(latest, date) else date.fromisoformat(str(latest))
        if latest else date.today()
    )
    if start:
        start_date = date.fromisoformat(start)
    else:
        days = _RANGE_DAYS.get(str(window or "").strip().lower())
        if days is None:
            start_date = end_date - timedelta(days=400)
        elif days == 0:
            start_date = date(1990, 1, 1)
        else:
            start_date = end_date - timedelta(days=days)
    available = set(market_spec.available_fields(market_key, interval))
    wanted = (set(expression_fields(ast)) | {"close", "amount", "pct_chg"}) & available
    try:
        panel = load_panel(
            market_key,
            universe,
            interval,
            start=start_date,
            end=end_date,
            fields=wanted,
            lookback=max(expression_lookback(ast), 20),
            forward=0,
        )
        frame = panel.slice(evaluate_frame(ast, panel))
        if processors:
            frame = apply_processors(frame, processors)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if frame.empty or code not in frame.columns:
        raise HTTPException(
            status_code=404,
            detail=f"factor '{factor_name}' has no value for '{code}' in that window",
        )
    series = frame[code]
    index = series.index
    times = [
        int(pd.Timestamp(stamp).tz_localize("UTC").value // 1_000_000)
        if pd.Timestamp(stamp).tzinfo is None
        else int(pd.Timestamp(stamp).value // 1_000_000)
        for stamp in index
    ]
    labels = [stamp.strftime("%Y-%m-%d") for stamp in index]
    values = [None if value != value else float(value) for value in series.tolist()]
    return {
        "factor": factor_name,
        "expression": expression,
        "market": market_key,
        "symbol": code,
        "interval": interval,
        "dates": labels,
        "times": times,
        "values": values,
    }
