"""Cross-factor research: correlation, side-by-side comparison, significance.

The cheap path reads the stored IC series. ``method=value`` instead evaluates
the expressions over one panel and averages the per-date cross-sectional
correlation, which answers "are these signals the same thing today" rather than
"did they behave the same over time".
"""

from __future__ import annotations

import math
from datetime import date

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_READ, require_scope
from backend.core.db import Array, query
from backend.factors.engine.ast import fields as expression_fields
from backend.factors.engine.ast import lookback as expression_lookback
from backend.factors.engine.errors import ExpressionError, MarketDataError, UniverseError
from backend.factors.engine.evaluation import forward_returns, ic_series, summarize_ic
from backend.factors.engine.evaluator import evaluate_frame
from backend.factors.engine.orthogonalize import METHODS as ORTHO_METHODS
from backend.factors.engine.orthogonalize import orthogonalize
from backend.factors.engine.panel import load_panel
from backend.factors.engine.parser import compile_expression
from backend.factors.engine.processors import apply_processors
from backend.markets import spec as market_spec

router = APIRouter()

_MAX_FACTORS = 20


class CompareBody(BaseModel):
    factor_names: list[str] = Field(min_length=2, max_length=_MAX_FACTORS)
    market: str = "cn_a"
    universe: str = "all"
    interval: str = "1d"
    start_date: str = ""
    end_date: str = ""


class OrthogonalizeBody(CompareBody):
    method: str = "sequential"
    forward_period: int = 1


def _scope(market: str, interval: str) -> tuple[str, str]:
    try:
        key = market_spec.get_market(market).key
        return key, market_spec.check_interval(key, interval)
    except market_spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _parse_date(value: str, field: str) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid {field}: {value!r}") from None


def _factor_names(csv: str) -> list[str]:
    names = [name.strip() for name in str(csv or "").split(",") if name.strip()]
    names = list(dict.fromkeys(names))
    if len(names) < 2:
        raise HTTPException(status_code=400, detail="at least two factors are required")
    if len(names) > _MAX_FACTORS:
        raise HTTPException(
            status_code=400, detail=f"at most {_MAX_FACTORS} factors can be compared"
        )
    return names


def _p_value(t_stat: float) -> float:
    """Two-sided normal p-value (no scipy dependency)."""
    return math.erfc(abs(float(t_stat)) / math.sqrt(2.0))


def _bh_qvalues(pvalues: list[float | None]) -> list[float | None]:
    """Benjamini-Hochberg q-values over the family of tested factors."""
    indexed = [(p, i) for i, p in enumerate(pvalues) if p is not None]
    if not indexed:
        return [None] * len(pvalues)
    indexed.sort(key=lambda item: item[0])
    count = len(indexed)
    q: list[float | None] = [None] * len(pvalues)
    previous = 1.0
    for rank in range(count, 0, -1):
        p_value, original = indexed[rank - 1]
        value = min(previous, float(p_value) * count / rank)
        updated = min(1.0, value)
        q[original] = updated
        previous = updated
    return q


def _metrics(
    market: str,
    universe: str,
    interval: str,
    names: list[str] | None = None,
    batch_id: str = "",
) -> list[dict]:
    conds = ["m.market = %s", "m.universe = %s", "m.interval = %s", "r.deleted_at IS NULL"]
    params: list = [market, universe, interval]
    if names is not None:
        conds.append("m.factor_name = ANY(%s)")
        params.append(Array(names))
    if batch_id:
        conds.append("r.batch_id = %s")
        params.append(batch_id)
    return query(
        "SELECT m.factor_name, m.ic_mean, m.ic_std, m.ic_ir, m.ic_positive_ratio, "
        "       m.symbol_count, m.date_count, m.version, m.computed_at, "
        "       r.category, r.description, r.expression, r.source, r.batch_id, "
        "       r.current_version "
        "FROM factor_ic_metrics m "
        "JOIN factor_registry r ON r.factor_name = m.factor_name "
        "WHERE " + " AND ".join(conds) + " ORDER BY m.factor_name",
        tuple(params),
    )


def _ic_series(
    market: str,
    universe: str,
    interval: str,
    names: list[str],
    start: date | None,
    end: date | None,
) -> pd.DataFrame:
    rows = query(
        "SELECT factor_name, date, ic_value FROM factor_ic_timeseries "
        "WHERE factor_name = ANY(%s) AND market = %s AND universe = %s AND interval = %s "
        "AND ic_value IS NOT NULL ORDER BY date",
        (Array(names), market, universe, interval),
    )
    if not rows:
        return pd.DataFrame(columns=names)
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"])
    wide = frame.pivot_table(
        index="date", columns="factor_name", values="ic_value", aggfunc="last"
    )
    if start is not None:
        wide = wide[wide.index >= pd.Timestamp(start)]
    if end is not None:
        wide = wide[wide.index <= pd.Timestamp(end)]
    return wide.reindex(columns=names)


def _matrix(frame: pd.DataFrame) -> list[list[float | None]]:
    return [
        [None if pd.isna(value) else round(float(value), 4) for value in row]
        for row in frame.to_numpy()
    ]


def _correlation_payload(frame: pd.DataFrame, method: str) -> dict:
    names = [str(name) for name in frame.columns]
    if frame.empty or not names:
        empty = [[None for _ in names] for _ in names]
        return {
            "factor_names": names,
            "method": method,
            "matrix": empty,
            "rank_matrix": empty,
            "counts": [[0 for _ in names] for _ in names],
            "dates": 0,
        }
    pearson = frame.corr()
    rank = frame.rank().corr()
    present = frame.notna().astype(int)
    counts = present.T.dot(present)
    return {
        "factor_names": names,
        "method": method,
        "matrix": _matrix(pearson),
        "rank_matrix": _matrix(rank),
        "counts": [[int(value) for value in row] for row in counts.to_numpy()],
        "dates": int(len(frame.index)),
    }


def _load_frames(
    market: str,
    universe: str,
    interval: str,
    names: list[str],
    start: date | None,
    end: date | None,
):
    """Evaluate several factor expressions over one shared panel."""
    registry = query(
        "SELECT factor_name, expression, processors FROM factor_registry "
        "WHERE factor_name = ANY(%s) AND deleted_at IS NULL",
        (Array(names),),
    )
    source = {row["factor_name"]: row for row in registry}
    missing = [name for name in names if name not in source]
    if missing:
        raise HTTPException(status_code=404, detail=f"unknown factor(s): {missing}")

    expressions = {name: str(source[name]["expression"] or "").strip() for name in names}
    empty = [name for name, expression in expressions.items() if not expression]
    if empty:
        raise HTTPException(status_code=400, detail=f"factor(s) without expression: {empty}")

    compiled = {}
    for name, expression in expressions.items():
        try:
            compiled[name] = compile_expression(expression)
        except ExpressionError as exc:
            raise HTTPException(status_code=400, detail=f"{name}: {exc}") from None
    load_fields = {"close"}
    warmup = 0
    for ast in compiled.values():
        load_fields.update(expression_fields(ast))
        warmup = max(warmup, expression_lookback(ast))
    try:
        panel = load_panel(
            market,
            universe,
            interval,
            start=start,
            end=end,
            fields=load_fields,
            lookback=warmup,
            forward=0,
        )
    except UniverseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except MarketDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    frames: dict[str, pd.DataFrame] = {}
    for name, ast in compiled.items():
        values = panel.slice(evaluate_frame(ast, panel))
        frames[name] = apply_processors(values, source[name].get("processors") or [])
    return panel, frames


def _frame_correlation(frames: dict[str, pd.DataFrame], method: str = "value") -> dict:
    names = list(frames)
    size = len(names)
    matrix: list[list[float | None]] = [[None for _ in range(size)] for _ in range(size)]
    counts: list[list[int]] = [[0 for _ in range(size)] for _ in range(size)]
    for i, left in enumerate(names):
        matrix[i][i] = 1.0
        counts[i][i] = int(frames[left].notna().any(axis=1).sum())
        for j in range(i + 1, size):
            right = names[j]
            aligned_left, aligned_right = frames[left].align(frames[right], join="inner")
            per_date = aligned_left.corrwith(aligned_right, axis=1).dropna()
            if len(per_date):
                value = round(float(per_date.mean()), 4)
                matrix[i][j] = matrix[j][i] = value
                counts[i][j] = counts[j][i] = int(len(per_date))
    dates = max((len(frame.index) for frame in frames.values()), default=0)
    return {
        "factor_names": names,
        "method": method,
        "matrix": matrix,
        "rank_matrix": None,
        "counts": counts,
        "dates": int(dates),
    }


def _value_correlation(
    market: str,
    universe: str,
    interval: str,
    names: list[str],
    start: date | None,
    end: date | None,
) -> dict:
    panel, frames = _load_frames(market, universe, interval, names, start, end)
    payload = _frame_correlation(frames, "value")
    payload["dates"] = int(len(panel.index))
    return payload


@router.get("/correlation", dependencies=[Depends(require_scope(SCOPE_READ))])
def factor_correlation(
    factors: str = Query(...),
    market: str = "cn_a",
    universe: str = "all",
    interval: str = "1d",
    method: str = "ic",
    start_date: str = "",
    end_date: str = "",
):
    """Pairwise IC-series (default) or value correlation for 2–20 factors."""
    market, interval = _scope(market, interval)
    names = _factor_names(factors)
    start = _parse_date(start_date, "start_date")
    end = _parse_date(end_date, "end_date")
    if method not in ("ic", "value"):
        raise HTTPException(status_code=400, detail="method must be 'ic' or 'value'")
    if method == "value":
        return _value_correlation(market, universe, interval, names, start, end)
    frame = _ic_series(market, universe, interval, names, start, end)
    return _correlation_payload(frame, "ic")


def _summary(frame: pd.DataFrame, label: pd.DataFrame) -> dict:
    ic, rank_ic = ic_series(frame, label)
    summary = summarize_ic(ic, rank_ic)
    return {
        "ic_mean": summary["ic_mean"],
        "ic_ir": summary["icir"],
        "ic_positive_ratio": summary["ic_positive_ratio"],
        "rank_ic_mean": summary["rank_ic_mean"],
        "rank_icir": summary["rank_icir"],
        "n_dates": summary["n_dates"],
    }


@router.post("/orthogonalize", dependencies=[Depends(require_scope(SCOPE_READ))])
def orthogonalize_factors(body: OrthogonalizeBody):
    """Residualise each factor against the others and report the IC change."""
    market, interval = _scope(body.market, body.interval)
    names = list(dict.fromkeys(str(name).strip() for name in body.factor_names if name.strip()))
    if len(names) < 2:
        raise HTTPException(status_code=400, detail="at least two factors are required")
    if len(names) > _MAX_FACTORS:
        raise HTTPException(
            status_code=400, detail=f"at most {_MAX_FACTORS} factors can be orthogonalised"
        )
    if body.method not in ORTHO_METHODS:
        raise HTTPException(
            status_code=400, detail=f"method must be one of {list(ORTHO_METHODS)}"
        )
    start = _parse_date(body.start_date, "start_date")
    end = _parse_date(body.end_date, "end_date")
    period = max(1, min(int(body.forward_period or 1), 60))

    panel, frames = _load_frames(market, body.universe, interval, names, start, end)
    label = forward_returns(panel.close(), period)
    try:
        residuals = orthogonalize(frames, body.method)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    factors = []
    for name in names:
        factors.append({
            "factor_name": name,
            "raw": _summary(frames[name], label),
            "orthogonalized": _summary(residuals[name], label),
        })
    return {
        "market": market,
        "universe": body.universe,
        "interval": interval,
        "method": body.method,
        "order": names,
        "forward_period": period,
        "dates": int(len(panel.index)),
        "factors": factors,
        "correlation_before": _frame_correlation(frames, "value"),
        "correlation_after": _frame_correlation(residuals, "value"),
    }


@router.post("/compare", dependencies=[Depends(require_scope(SCOPE_READ))])
def compare_factors(body: CompareBody):
    """Stored IC metrics, significance and IC correlation for several factors."""
    market, interval = _scope(body.market, body.interval)
    names = list(dict.fromkeys(str(name).strip() for name in body.factor_names if name.strip()))
    if len(names) < 2:
        raise HTTPException(status_code=400, detail="at least two factors are required")
    if len(names) > _MAX_FACTORS:
        raise HTTPException(
            status_code=400, detail=f"at most {_MAX_FACTORS} factors can be compared"
        )
    start = _parse_date(body.start_date, "start_date")
    end = _parse_date(body.end_date, "end_date")

    metrics = {row["factor_name"]: row for row in _metrics(market, body.universe, interval, names)}
    series = _ic_series(market, body.universe, interval, names, start, end)

    t_stats: list[float | None] = []
    p_values: list[float | None] = []
    for name in names:
        row = metrics.get(name)
        if not row:
            t_stats.append(None)
            p_values.append(None)
            continue
        count = int(row.get("date_count") or 0)
        std = float(row.get("ic_std") or 0.0)
        mean = float(row.get("ic_mean") or 0.0)
        t_stat = mean / (std / math.sqrt(count)) if count > 0 and std > 0 else None
        t_stats.append(t_stat)
        p_values.append(_p_value(t_stat) if t_stat is not None else None)
    q_values = _bh_qvalues(p_values)

    factors = []
    for index, name in enumerate(names):
        row = metrics.get(name) or {}
        t_stat = t_stats[index]
        p_value = p_values[index]
        q_value = q_values[index]
        ic_series = []
        if name in series.columns:
            for ts, value in series[name].items():
                if pd.notna(value):
                    ic_series.append(
                        {"date": pd.Timestamp(ts).strftime("%Y-%m-%d"), "ic": round(float(value), 6)}
                    )
        factors.append({
            "factor_name": name,
            "category": row.get("category") or "",
            "description": row.get("description") or "",
            "expression": row.get("expression") or "",
            "source": row.get("source") or "",
            "batch_id": row.get("batch_id") or "",
            "version": int(row.get("current_version") or row.get("version") or 1),
            "ic_mean": round(float(row["ic_mean"]), 4) if row.get("ic_mean") is not None else None,
            "ic_ir": round(float(row["ic_ir"]), 2) if row.get("ic_ir") is not None else None,
            "ic_positive_ratio": round(float(row["ic_positive_ratio"]), 4)
            if row.get("ic_positive_ratio") is not None
            else None,
            "date_count": int(row["date_count"]) if row.get("date_count") is not None else 0,
            "symbol_count": int(row["symbol_count"]) if row.get("symbol_count") is not None else 0,
            "t_stat": round(t_stat, 3) if t_stat is not None else None,
            "p_value": round(p_value, 6) if p_value is not None else None,
            "q_value": round(q_value, 6) if q_value is not None else None,
            "ic_series": ic_series,
        })

    return {
        "market": market,
        "universe": body.universe,
        "interval": interval,
        "factors": factors,
        "correlation": _correlation_payload(series, "ic"),
    }


@router.get("/significance", dependencies=[Depends(require_scope(SCOPE_READ))])
def factor_significance(
    market: str = "cn_a",
    universe: str = "all",
    interval: str = "1d",
    batch_id: str = "",
    alpha: float = 0.05,
    limit: int = 200,
    offset: int = 0,
):
    """t-stat, two-sided p-value and Benjamini-Hochberg q for a factor family."""
    market, interval = _scope(market, interval)
    alpha = max(0.0, min(float(alpha), 1.0))
    limit = max(1, min(int(limit), 1000))
    offset = max(0, int(offset))

    rows = _metrics(market, universe, interval, None, batch_id)
    tested: list[dict] = []
    p_values: list[float | None] = []
    for row in rows:
        count = int(row.get("date_count") or 0)
        std = float(row.get("ic_std") or 0.0)
        mean = float(row.get("ic_mean") or 0.0)
        t_stat = mean / (std / math.sqrt(count)) if count > 0 and std > 0 else None
        p_value = _p_value(t_stat) if t_stat is not None else None
        p_values.append(p_value)
        tested.append({
            "factor_name": row["factor_name"],
            "category": row.get("category") or "",
            "source": row.get("source") or "",
            "batch_id": row.get("batch_id") or "",
            "ic_mean": round(mean, 4),
            "ic_ir": round(float(row.get("ic_ir") or 0.0), 2),
            "ic_positive_ratio": round(float(row.get("ic_positive_ratio") or 0.0), 4),
            "date_count": count,
            "t_stat": round(t_stat, 3) if t_stat is not None else None,
            "p_value": round(p_value, 6) if p_value is not None else None,
        })

    q_values = _bh_qvalues(p_values)
    for row, q_value in zip(tested, q_values, strict=False):
        row["q_value"] = round(q_value, 6) if q_value is not None else None
        row["significant"] = bool(q_value is not None and q_value <= alpha)

    tested.sort(
        key=lambda row: (
            row["q_value"] is None,
            row["q_value"] if row["q_value"] is not None else 1.0,
            -abs(row["t_stat"] or 0.0),
        )
    )
    significant = sum(1 for row in tested if row["significant"])
    return {
        "market": market,
        "universe": universe,
        "interval": interval,
        "batch_id": batch_id,
        "alpha": alpha,
        "total": len(tested),
        "significant": significant,
        "factors": tested[offset : offset + limit],
    }


__all__ = ["router"]
