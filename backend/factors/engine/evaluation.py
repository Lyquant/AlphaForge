"""Cross-sectional IC, long/short and risk math for factor analysis."""

from __future__ import annotations

import math
from datetime import UTC, datetime

import numpy as np
import pandas as pd

ANNUAL_DAYS = 252
DEFAULT_DECAY_PERIODS = (1, 2, 3, 5, 10, 20)
DEFAULT_QUANTILE = 0.2


def clean(series: pd.Series) -> pd.Series:
    return series.replace([np.inf, -np.inf], np.nan).dropna()


def _row_pearson(left: pd.DataFrame, right: pd.DataFrame, min_obs: int = 2) -> pd.Series:
    aligned_left, aligned_right = left.align(right, join="inner")
    mask = aligned_left.notna() & aligned_right.notna()
    count = mask.sum(axis=1)
    x = aligned_left.where(mask)
    y = aligned_right.where(mask)
    x_mean = x.mean(axis=1)
    y_mean = y.mean(axis=1)
    dx = x.sub(x_mean, axis=0)
    dy = y.sub(y_mean, axis=0)
    cov = (dx * dy).sum(axis=1)
    vx = (dx * dx).sum(axis=1)
    vy = (dy * dy).sum(axis=1)
    denom = np.sqrt(vx * vy)
    corr = cov / denom
    corr[denom == 0] = np.nan
    corr[count < min_obs] = np.nan
    return corr


def ic_series(factor: pd.DataFrame, label: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Per-date Pearson IC and Spearman RankIC."""
    aligned_factor, aligned_label = factor.align(label, join="inner")
    ic = _row_pearson(aligned_factor, aligned_label)
    mask = aligned_factor.notna() & aligned_label.notna()
    ranked_factor = aligned_factor.where(mask).rank(axis=1)
    ranked_label = aligned_label.where(mask).rank(axis=1)
    rank_ic = _row_pearson(ranked_factor, ranked_label)
    return ic, rank_ic


def summarize_ic(ic: pd.Series, rank_ic: pd.Series) -> dict:
    ic_clean = clean(ic)
    rank_clean = clean(rank_ic)
    if len(ic_clean) > 1:
        ic_std = float(ic_clean.std())
        rank_std = float(rank_clean.std()) if len(rank_clean) > 1 else 0.0
    else:
        ic_std = 0.0
        rank_std = 0.0
    ic_mean = float(ic_clean.mean()) if len(ic_clean) else None
    rank_mean = float(rank_clean.mean()) if len(rank_clean) else None
    return {
        "n_dates": int(len(ic_clean)),
        "ic_mean": round(ic_mean, 6) if ic_mean is not None else None,
        "ic_std": round(ic_std, 6),
        "icir": round(ic_mean / ic_std, 4) if ic_mean is not None and ic_std else None,
        "ic_positive_ratio": round(float((ic_clean > 0).mean()), 4) if len(ic_clean) else None,
        "rank_ic_mean": round(rank_mean, 6) if rank_mean is not None else None,
        "rank_ic_std": round(rank_std, 6),
        "rank_icir": round(rank_mean / rank_std, 4) if rank_mean is not None and rank_std else None,
        "rank_ic_positive_ratio": (
            round(float((rank_clean > 0).mean()), 4) if len(rank_clean) else None
        ),
    }


def forward_returns(close: pd.DataFrame, period: int = 1) -> pd.DataFrame:
    return close.shift(-int(period)) / close - 1.0


def long_short(
    factor: pd.DataFrame,
    label: pd.DataFrame,
    quantile: float = DEFAULT_QUANTILE,
) -> list[dict]:
    aligned_factor, aligned_label = factor.align(label, join="inner")
    rows: list[dict] = []
    for ts in aligned_factor.index:
        f = aligned_factor.loc[ts]
        y = aligned_label.loc[ts]
        valid = f.notna() & y.notna()
        if int(valid.sum()) < 2:
            continue
        f = f[valid]
        y = y[valid]
        k = max(1, int(len(f) * float(quantile)))
        top = f.nlargest(k).index
        bottom = f.nsmallest(k).index
        long_ret = float(y.loc[top].mean())
        short_ret = float(y.loc[bottom].mean())
        rows.append(
            {
                "date": ts,
                "long": long_ret,
                "short": short_ret,
                "ls": long_ret - short_ret,
            }
        )
    return rows


def cumulative(ls_rows: list[dict]) -> tuple[list[dict], list[dict]]:
    ls_cumulative: list[dict] = []
    nav: list[dict] = []
    cum = 0.0
    for row in ls_rows:
        cum = (1.0 + cum) * (1.0 + row["ls"]) - 1.0
        date_str = pd.Timestamp(row["date"]).strftime("%Y-%m-%d")
        ls_cumulative.append(
            {"date": date_str, "ls_return": _num(row["ls"]), "cumulative": _num(cum)}
        )
        nav.append({"date": date_str, "LS": _num(cum)})
    return ls_cumulative, nav


def leg_stats(returns: pd.Series) -> dict:
    values = clean(returns)
    if values.empty:
        return {"mean_return": 0.0, "annualized": 0.0, "sharpe": 0.0}
    mean = float(values.mean())
    std = float(values.std()) if len(values) > 1 else 0.0
    if len(values) > 1 and (1.0 + values).prod() > 0:
        annualized = float((1.0 + values).prod() ** (ANNUAL_DAYS / len(values)) - 1.0)
    else:
        annualized = 0.0
    sharpe = mean / std * math.sqrt(ANNUAL_DAYS) if std else 0.0
    return {
        "mean_return": _num(mean),
        "annualized": _num(annualized),
        "sharpe": _num(sharpe),
    }


def risk_stats(ls_rows: list[dict]) -> dict:
    values = pd.Series([row["ls"] for row in ls_rows], dtype=float).replace(
        [np.inf, -np.inf], np.nan
    ).dropna()
    if values.empty:
        return {
            "mean": 0.0,
            "std": 0.0,
            "annualized_return": 0.0,
            "information_ratio": 0.0,
            "max_drawdown": 0.0,
        }
    mean = float(values.mean())
    std = float(values.std()) if len(values) > 1 else 0.0
    curve = (1.0 + values).cumprod()
    drawdown = float((curve / curve.cummax() - 1.0).min())
    annualized = (
        float(curve.iloc[-1] ** (ANNUAL_DAYS / len(values)) - 1.0) if curve.iloc[-1] > 0 else 0.0
    )
    return {
        "mean": _num(mean),
        "std": _num(std),
        "annualized_return": _num(annualized),
        "information_ratio": _num(mean / std * math.sqrt(ANNUAL_DAYS) if std else 0.0),
        "max_drawdown": _num(drawdown),
    }


def quality_score(ic_abs: float, ir: float, monotonicity: float, t_stat: float, positive: float) -> float:
    score = min(abs(ic_abs) / 0.1, 1.0) * 30
    score += min(abs(ir) / 2.0, 1.0) * 30
    score += min(monotonicity, 1.0) * 15
    score += min(abs(t_stat) / 2.0, 1.0) * 10
    score += min(positive, 1.0) * 15
    return round(min(score, 100.0), 1)


def histogram(values: pd.Series) -> list[dict]:
    cleaned = clean(values)
    if cleaned.empty:
        return []
    counts, edges = np.histogram(cleaned.to_numpy(dtype=float), bins=np.linspace(-0.1, 0.1, 12))
    return [
        {"bin": f"{edges[i]:.3f}", "count": int(counts[i])}
        for i in range(len(counts))
        if counts[i] > 0
    ]


def period_stats(ic: pd.Series) -> list[dict]:
    cleaned = clean(ic)
    if cleaned.empty:
        return []
    last = cleaned.index.max()
    out: list[dict] = []
    for label, months in (("1M", 1), ("3M", 3), ("6M", 6), ("1Y", 12)):
        cutoff = last - pd.DateOffset(months=months)
        window = cleaned[cleaned.index >= cutoff]
        if len(window) < 5:
            continue
        mean = float(window.mean())
        std = float(window.std())
        out.append(
            {
                "period": label,
                "ic": _num(mean),
                "ir": _num(mean / (std + 1e-8)),
                "rankIC": _num(mean),
            }
        )
    return out


def decay(
    factor: pd.DataFrame,
    close: pd.DataFrame,
    periods: tuple[int, ...] = DEFAULT_DECAY_PERIODS,
) -> list[dict]:
    out: list[dict] = []
    for period in periods:
        label = forward_returns(close, period)
        ic, rank_ic = ic_series(factor, label)
        summary = summarize_ic(ic, rank_ic)
        out.append(
            {
                "period": int(period),
                "ic_mean": summary["ic_mean"],
                "rank_ic_mean": summary["rank_ic_mean"],
                "n_dates": summary["n_dates"],
            }
        )
    return out


def report(
    *,
    factor: pd.DataFrame,
    close: pd.DataFrame,
    forward_period: int = 1,
    quantile: float = DEFAULT_QUANTILE,
    decay_periods: tuple[int, ...] = DEFAULT_DECAY_PERIODS,
) -> dict:
    """Build the analysis payload from a factor panel and adjusted close."""
    label = forward_returns(close, forward_period)
    ic, rank_ic = ic_series(factor, label)
    summary = summarize_ic(ic, rank_ic)

    ic_clean = clean(ic)
    ic_mean = summary["ic_mean"] or 0.0
    ic_std = summary["ic_std"] or 0.0
    n_dates = summary["n_dates"] or 0
    t_stat = ic_mean / (ic_std / math.sqrt(n_dates) + 1e-8) if n_dates else 0.0

    ls_rows = long_short(factor, label, quantile)
    ls_cumulative, nav = cumulative(ls_rows)
    risk = risk_stats(ls_rows)

    long_series = pd.Series([r["long"] for r in ls_rows], dtype=float)
    short_series = pd.Series([r["short"] for r in ls_rows], dtype=float)
    group_summary = [
        {"group": "Long", **leg_stats(long_series)},
        {"group": "Short", **leg_stats(short_series)},
    ]

    ic_stats = {
        "ic_mean": _num(ic_mean),
        "ic_ir": _num(summary["icir"] or 0.0),
        "ic_std": _num(ic_std),
        "ic_positive_ratio": _num(summary["ic_positive_ratio"] or 0.0),
        "ic_abs_mean": _num(float(ic_clean.abs().mean()) if len(ic_clean) else 0.0),
        "t_stat": _num(t_stat),
        "monotonicity": 0.0,
        "quality_score": quality_score(
            abs(ic_mean),
            summary["icir"] or 0.0,
            0.0,
            t_stat,
            summary["ic_positive_ratio"] or 0.0,
        ),
        "ic_min": _num(float(ic_clean.min()) if len(ic_clean) else 0.0),
        "ic_max": _num(float(ic_clean.max()) if len(ic_clean) else 0.0),
    }

    decay_rows = decay(factor, close, decay_periods)

    return {
        "ic_stats": ic_stats,
        "ic_series": _series_rows(ic, "ic"),
        "rank_ic_series": _series_rows(rank_ic, "rank_ic"),
        "ic_histogram": histogram(ic),
        "period_stats": period_stats(ic),
        "decay": [{"lag": row["period"], "ic": row["ic_mean"]} for row in decay_rows],
        "decay_rows": decay_rows,
        "ls_cumulative": ls_cumulative,
        "nav": nav,
        "group_summary": group_summary,
        "risk": risk,
        "stats": {
            "total_dates": n_dates,
            "n_groups": max(2, int(round(1.0 / quantile))) if quantile else 5,
            "mean_ls_return": risk["mean"],
            "ls_annualized": risk["annualized_return"],
            "ls_sharpe": risk["information_ratio"],
            "max_drawdown": risk["max_drawdown"],
        },
        "symbol_count": int(factor.notna().any(axis=0).sum()),
        "date_count": int(factor.notna().any(axis=1).sum()),
        "computed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _num(value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        return 0.0
    return round(value, 6)


def _series_rows(series: pd.Series, key: str) -> list[dict]:
    rows: list[dict] = []
    for ts, value in series.items():
        if value is None or not math.isfinite(float(value)):
            continue
        rows.append({"date": pd.Timestamp(ts).strftime("%Y-%m-%d"), key: round(float(value), 6)})
    return rows


__all__ = [
    "DEFAULT_DECAY_PERIODS",
    "DEFAULT_QUANTILE",
    "clean",
    "cumulative",
    "decay",
    "forward_returns",
    "histogram",
    "ic_series",
    "long_short",
    "period_stats",
    "quality_score",
    "report",
    "risk_stats",
    "summarize_ic",
]
