"""Shared helpers for running and presenting user-authored indicators."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from backend.markets import spec as market_spec
from backend.runtime import data as runtime_data
from backend.runtime import sandbox

SESSIONS = {
    "cn_a": "09:30-15:00",
    "us": "09:30-16:00",
    "hk": "09:30-16:00",
    "crypto": "24/7",
    "forex": "24/5",
    "futures": "varies",
}


def _clean(values: Any) -> list[float | None]:
    out: list[float | None] = []
    for value in values:
        number = float(value)
        out.append(None if math.isnan(number) else number)
    return out


def run_indicator(
    script: dict[str, Any],
    frame: pd.DataFrame,
    *,
    symbol: str,
    market: str,
    interval: str,
    input_values: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Execute one stored script over a bar frame in the sandbox."""
    size = len(frame)
    fields: dict[str, Any] = {}
    for column in ("open", "high", "low", "close", "volume", "amount"):
        if column in frame.columns:
            fields[column] = frame[column].to_numpy(dtype=float)
    for column in ("open", "high", "low", "close", "volume"):
        if column not in fields:
            fields[column] = np.zeros(size)
    if "amount" not in fields:
        fields["amount"] = np.zeros(size)
    timestamps = [stamp.strftime("%Y-%m-%d") for stamp in frame.index]
    security: dict[str, dict[str, list[float | None]]] = {}
    for requirement in script.get("requires") or []:
        text = str(requirement)
        if not text.startswith("security:"):
            continue
        requested = text.split(":", 1)[1]
        if requested in security:
            continue
        try:
            security[requested] = runtime_data.security_fields(frame, requested)
        except runtime_data.SecurityError as exc:
            raise sandbox.SandboxError(str(exc)) from None
    spec = market_spec.get_market(market)
    syminfo = {
        "symbol": symbol,
        "market": market,
        "currency": spec.currency,
        "timezone": spec.timezone,
        "bars_per_year": spec.bars_per_year,
        "lot_size": spec.lot_size,
        "fractional": spec.fractional,
        "t_plus_one": spec.t_plus_one,
        "price_limits": spec.price_limits,
        "session": SESSIONS.get(spec.key, ""),
    }
    return sandbox.run_script(
        source=script["source"],
        fields=fields,
        timestamps=timestamps,
        symbol=symbol,
        timeframe=interval,
        input_values=input_values or {},
        security=security,
        syminfo=syminfo,
        timeout=timeout,
    )


def definition(script: dict[str, Any]) -> dict[str, Any]:
    """The catalog shape the frontend already renders for built-in indicators."""
    meta = script.get("meta") or {}
    params: list[dict[str, Any]] = []
    defaults: dict[str, Any] = {}
    for spec in script.get("inputs_schema") or []:
        name = str(spec.get("name") or "")
        if not name:
            continue
        params.append(
            {
                "name": name,
                "label": str(spec.get("label") or name),
                "kind": str(spec.get("kind") or "float"),
                "default": spec.get("default"),
                "minimum": spec.get("minimum"),
                "maximum": spec.get("maximum"),
                "step": spec.get("step"),
                "options": list(spec.get("options") or []),
            }
        )
        defaults[name] = spec.get("default")
    return {
        "key": script["script_key"],
        "label": script["name"],
        "category": "custom",
        "description": str(meta.get("description") or "User Python indicator"),
        "params": params,
        "outputs": [str(name) for name in (script.get("outputs_schema") or [])],
        "panel": "overlay" if meta.get("overlay") else "subpanel",
        "formula": "Python",
        "defaults": defaults,
        "custom": True,
        "source": "python",
    }


def payload(
    script: dict[str, Any],
    frame: pd.DataFrame,
    result: dict[str, Any],
    *,
    market: str,
    symbol: str,
    interval: str,
    name: str = "",
) -> dict[str, Any]:
    intraday = any(stamp.hour or stamp.minute for stamp in frame.index)
    date_format = "%Y-%m-%d %H:%M" if intraday else "%Y-%m-%d"
    dates = [stamp.strftime(date_format) for stamp in frame.index]
    alerts = []
    for alert in result.get("alerts") or []:
        index = alert.get("index")
        bar_time = dates[index] if isinstance(index, int) and 0 <= index < len(dates) else ""
        alerts.append({**alert, "date": bar_time})
    return {
        "indicator": definition(script),
        "market": market,
        "symbol": symbol,
        "interval": interval,
        "name": name,
        "dates": dates,
        "bars": {
            "open": _clean(frame["open"]),
            "high": _clean(frame["high"]),
            "low": _clean(frame["low"]),
            "close": _clean(frame["close"]),
            "volume": _clean(frame["volume"]) if "volume" in frame else [],
            "factor": _clean(frame["factor"]) if "factor" in frame else [],
        },
        "series": result.get("series") or {},
        "plots": result.get("plots") or [],
        "alerts": alerts,
        "drawings": result.get("drawings") or [],
        "logs": result.get("logs") or [],
        "truncated": bool(result.get("truncated")),
        "resolved_params": result.get("inputs") or {},
        "source": "python",
    }


__all__ = ["definition", "payload", "run_indicator"]
