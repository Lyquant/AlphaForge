"""Factor evaluation — thin wrappers over Qlib's own evaluation, plus trivial
aggregation of its output. No evaluation maths is implemented here.

Qlib provides (verified against pyqlib 0.9.7):
- ``contrib.eva.calc_ic``               -> per-date IC and Rank IC series
- ``contrib.eva.calc_long_short_return`` -> per-date long / short returns
- ``contrib.eva.calc_long_short_prec``   -> per-date long / short hit rates
- ``contrib.evaluate.risk_analysis``     -> mean/std/annualised/IR/max drawdown

``contrib.evaluate.long_short_backtest`` is **not** usable: pyqlib 0.9.7 passes
``pred=`` to ``get_exchange``, which rejects it. Use ``calc_long_short_return``
for factor-level long/short.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from backend.factors import market_data

logger = logging.getLogger(__name__)


def _clean(series: pd.Series) -> pd.Series:
    return series.replace([np.inf, -np.inf], np.nan).dropna()


def _by_date(series: pd.Series, name: str) -> list[dict]:
    out = []
    for dt, value in series.items():
        if pd.isna(value):
            continue
        key = dt.date().isoformat() if hasattr(dt, "date") else str(dt)
        out.append({"date": key, name: round(float(value), 6)})
    return out


def factor_values(
    expression: str,
    market: str = "all",
    symbols: list[str] | None = None,
    start_date: str = "",
    end_date: str = "",
    processors: list[str] | None = None,
) -> pd.Series:
    """The factor's own values as a `(instrument, datetime)` Series."""
    df = market_data.evaluate([expression], symbols=symbols, start_date=start_date, end_date=end_date, market=market)
    if df.empty:
        return pd.Series(dtype="float64", name=expression)
    if processors:
        df = market_data.apply_processors(df, processors)
    out = df.iloc[:, 0]
    out.name = expression
    return out


def ic_series(pred: pd.Series, label: pd.Series) -> tuple[pd.Series, pd.Series]:
    from qlib.contrib.eva.alpha import calc_ic

    return calc_ic(pred, label, dropna=False)


def summarize_ic(ic: pd.Series, rank_ic: pd.Series) -> dict:
    """Aggregate Qlib's per-date IC series. Pure arithmetic on Qlib's output."""
    ic_c, ric_c = _clean(ic), _clean(rank_ic)
    ic_std = float(ic_c.std()) if len(ic_c) > 1 else 0.0
    ric_std = float(ric_c.std()) if len(ric_c) > 1 else 0.0
    return {
        "n_dates": int(len(ic_c)),
        "ic_mean": round(float(ic_c.mean()), 6) if len(ic_c) else None,
        "ic_std": round(ic_std, 6),
        "icir": round(float(ic_c.mean()) / ic_std, 4) if ic_std else None,
        "ic_positive_ratio": round(float((ic_c > 0).mean()), 4) if len(ic_c) else None,
        "rank_ic_mean": round(float(ric_c.mean()), 6) if len(ric_c) else None,
        "rank_ic_std": round(ric_std, 6),
        "rank_icir": round(float(ric_c.mean()) / ric_std, 4) if ric_std else None,
        "rank_ic_positive_ratio": round(float((ric_c > 0).mean()), 4) if len(ric_c) else None,
    }


def factor_report(
    expression: str,
    market: str = "all",
    symbols: list[str] | None = None,
    start_date: str = "",
    end_date: str = "",
    processors: list[str] | None = None,
    forward_periods: int = 1,
    quantile: float = 0.2,
) -> dict:
    """Everything the single-factor analysis page needs, in one call."""
    pred = factor_values(expression, market=market, symbols=symbols, start_date=start_date, end_date=end_date, processors=processors)
    if pred.empty:
        return {"expression": expression, "empty": True, "ic": [], "long_short": [], "summary": {}, "risk": {}}

    label = market_data.forward_returns(symbols=symbols, start_date=start_date, end_date=end_date, periods=forward_periods)

    from qlib.contrib.eva.alpha import calc_long_short_prec, calc_long_short_return
    from qlib.contrib.evaluate import risk_analysis

    ic, rank_ic = ic_series(pred, label)
    long_ret, short_ret = calc_long_short_return(pred, label, quantile=quantile)
    long_prec, short_prec = calc_long_short_prec(pred, label, quantile=quantile)

    ls = (long_ret - short_ret).dropna()
    return {
        "expression": expression,
        "empty": False,
        "summary": summarize_ic(ic, rank_ic),
        "ic": _by_date(ic, "ic"),
        "rank_ic": _by_date(rank_ic, "rank_ic"),
        "long_short": [
            {"date": d["date"], "long": d["long"], "short": d["short"], "ls": d["ls"]}
            for d in _merge_by_date(long_ret, short_ret)
        ],
        "precision": _merge_precision(long_prec, short_prec),
        "risk": _risk_of(ls),
        "quantile": quantile,
        "forward_periods": forward_periods,
    }


def ic_by_period(
    expression: str,
    periods: tuple[int, ...] = (1, 2, 3, 5, 10, 20),
    market: str = "all",
    symbols: list[str] | None = None,
    start_date: str = "",
    end_date: str = "",
) -> list[dict]:
    """IC decay: the same factor scored against forward returns of several horizons."""
    pred = factor_values(expression, market=market, symbols=symbols, start_date=start_date, end_date=end_date)
    if pred.empty:
        return []
    out = []
    for p in periods:
        label = market_data.forward_returns(symbols=symbols, start_date=start_date, end_date=end_date, periods=p)
        ic, rank_ic = ic_series(pred, label)
        s = summarize_ic(ic, rank_ic)
        out.append({"period": p, "ic_mean": s["ic_mean"], "rank_ic_mean": s["rank_ic_mean"], "n_dates": s["n_dates"]})
    return out


def _merge_by_date(long_ret: pd.Series, short_ret: pd.Series) -> list[dict]:
    df = pd.DataFrame({"long": long_ret, "short": short_ret}).dropna()
    df["ls"] = df["long"] - df["short"]
    return [
        {
            "date": idx.date().isoformat() if hasattr(idx, "date") else str(idx),
            "long": round(float(r["long"]), 6),
            "short": round(float(r["short"]), 6),
            "ls": round(float(r["ls"]), 6),
        }
        for idx, r in df.iterrows()
    ]


def _merge_precision(long_prec: pd.Series, short_prec: pd.Series) -> list[dict]:
    df = pd.DataFrame({"long": long_prec, "short": short_prec}).dropna()
    return [
        {
            "date": idx.date().isoformat() if hasattr(idx, "date") else str(idx),
            "long": round(float(r["long"]), 6),
            "short": round(float(r["short"]), 6),
        }
        for idx, r in df.iterrows()
    ]


def _risk_of(returns: pd.Series) -> dict:
    if returns.empty:
        return {}
    from qlib.contrib.evaluate import risk_analysis

    return {k: round(float(v), 6) for k, v in dict(risk_analysis(returns)["risk"]).items()}
