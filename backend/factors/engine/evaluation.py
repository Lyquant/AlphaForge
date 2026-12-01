"""Cross-sectional IC, long/short and risk math for factor analysis."""

from __future__ import annotations

import math
from datetime import UTC, datetime

import numpy as np
import pandas as pd

ANNUAL_DAYS = 252
DEFAULT_BARS_PER_YEAR = ANNUAL_DAYS
DEFAULT_DECAY_PERIODS = (1, 2, 3, 5, 10, 20)
DEFAULT_QUANTILE = 0.2
DEFAULT_GROUPS = 5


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


def _group_assignment(
    factor: pd.DataFrame,
    label: pd.DataFrame,
    n_groups: int,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.DataFrame]:
    n_groups = max(2, int(n_groups))
    aligned_factor, aligned_label = factor.align(label, join="inner")
    mask = aligned_factor.notna() & aligned_label.notna()
    counts = mask.sum(axis=1)
    ranked = aligned_factor.where(mask).rank(axis=1, method="first")
    scaled = ranked.div(counts.where(counts > 0), axis=0) * n_groups
    group = np.ceil(scaled).clip(1, n_groups)
    return aligned_factor, aligned_label, counts, group


def group_returns(
    factor: pd.DataFrame,
    label: pd.DataFrame,
    n_groups: int = DEFAULT_GROUPS,
) -> list[dict]:
    """Per-date equal-count quantile group mean forward returns.

    ``g1`` is the lowest-factor group and ``gN`` the highest. Dates with fewer
    than ``n_groups`` valid symbols are skipped, so every row has every group.
    """
    n_groups = max(2, int(n_groups))
    aligned_factor, aligned_label, counts, group = _group_assignment(
        factor, label, n_groups
    )

    rows: list[dict] = []
    for ts in aligned_factor.index:
        count = int(counts.loc[ts])
        if count < n_groups:
            continue
        labels = group.loc[ts]
        values = aligned_label.loc[ts]
        means = values.groupby(labels).mean()
        if len(means) < n_groups:
            continue
        row: dict = {"date": ts}
        row.update({f"g{k}": float(means.loc[k]) for k in range(1, n_groups + 1)})
        rows.append(row)
    return rows


def group_turnover(
    factor: pd.DataFrame,
    label: pd.DataFrame,
    n_groups: int = DEFAULT_GROUPS,
) -> dict:
    """Average one-way turnover of each quantile bucket between dates.

    A name counts as turned over when it leaves the bucket it was in on the
    previous date; names entering or leaving the cross-section also count.
    """
    n_groups = max(2, int(n_groups))
    _, _, counts, group = _group_assignment(factor, label, n_groups)
    previous: dict[int, set] = {}
    per_group: dict[int, list[float]] = {k: [] for k in range(1, n_groups + 1)}
    for ts in group.index:
        if int(counts.loc[ts]) < n_groups:
            continue
        labels = group.loc[ts]
        current = {
            k: set(labels.index[labels == k]) for k in range(1, n_groups + 1)
        }
        if previous:
            for k in range(1, n_groups + 1):
                bucket = current[k]
                if not bucket:
                    continue
                kept = len(bucket & previous.get(k, set())) / len(bucket)
                per_group[k].append(1.0 - kept)
        previous = current
    by_group = {
        f"G{k}": round(float(np.mean(values)), 4) if values else 0.0
        for k, values in per_group.items()
    }
    all_values = [value for values in per_group.values() for value in values]
    return {
        "average": round(float(np.mean(all_values)), 4) if all_values else 0.0,
        "by_group": by_group,
    }


def rolling_ic(ic: pd.Series, window: int = 60) -> list[dict]:
    """Rolling mean of the IC series (same date grid, shorter at the start)."""
    cleaned = clean(ic)
    if cleaned.empty:
        return []
    minimum = max(3, int(window) // 4)
    rolled = cleaned.rolling(max(1, int(window)), min_periods=minimum).mean()
    return _series_rows(rolled, "ic")


def yearly_stats(ic: pd.Series, rank_ic: pd.Series | None = None) -> list[dict]:
    """Calendar-year IC summary, so a factor's stability is visible per year."""
    cleaned = clean(ic)
    if cleaned.empty:
        return []
    rank_cleaned = clean(rank_ic) if rank_ic is not None else None
    out: list[dict] = []
    for year, window in cleaned.groupby(cleaned.index.year):
        mean = float(window.mean())
        std = float(window.std()) if len(window) > 1 else 0.0
        rank_mean = None
        if rank_cleaned is not None:
            rank_window = rank_cleaned[rank_cleaned.index.year == year]
            if len(rank_window):
                rank_mean = float(rank_window.mean())
        out.append(
            {
                "year": int(year),
                "ic_mean": _num(mean),
                "ir": _num(mean / std) if std else 0.0,
                "rank_ic_mean": _num(rank_mean) if rank_mean is not None else None,
                "positive_ratio": _num(float((window > 0).mean())),
                "n_dates": int(len(window)),
            }
        )
    return out


def group_monotonicity(rows: list[dict], n_groups: int) -> float:
    """Average per-date Spearman correlation between group index and return.

    +1 means returns rise monotonically from the lowest to the highest factor
    bucket; -1 means the reverse. Dates with a flat cross-section are skipped.
    """
    if len(rows) < 2:
        return 0.0
    positions = pd.Series(range(1, n_groups + 1), dtype=float).rank()
    correlations: list[float] = []
    for row in rows:
        values = pd.Series([row[f"g{k}"] for k in range(1, n_groups + 1)], dtype=float)
        # Pearson on ranks is Spearman; avoids a scipy dependency.
        correlation = values.rank().corr(positions)
        if correlation is not None and math.isfinite(float(correlation)):
            correlations.append(float(correlation))
    return float(np.mean(correlations)) if correlations else 0.0


def leg_stats(returns: pd.Series, bars_per_year: int = DEFAULT_BARS_PER_YEAR) -> dict:
    values = clean(returns)
    if values.empty:
        return {"mean_return": 0.0, "annualized": 0.0, "sharpe": 0.0}
    mean = float(values.mean())
    std = float(values.std()) if len(values) > 1 else 0.0
    periods = max(1, int(bars_per_year))
    if len(values) > 1 and (1.0 + values).prod() > 0:
        annualized = float((1.0 + values).prod() ** (periods / len(values)) - 1.0)
    else:
        annualized = 0.0
    sharpe = mean / std * math.sqrt(periods) if std else 0.0
    return {
        "mean_return": _num(mean),
        "annualized": _num(annualized),
        "sharpe": _num(sharpe),
    }


def risk_stats(
    ls_rows: list[dict], bars_per_year: int = DEFAULT_BARS_PER_YEAR
) -> dict:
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
    periods = max(1, int(bars_per_year))
    annualized = (
        float(curve.iloc[-1] ** (periods / len(values)) - 1.0) if curve.iloc[-1] > 0 else 0.0
    )
    return {
        "mean": _num(mean),
        "std": _num(std),
        "annualized_return": _num(annualized),
        "information_ratio": _num(mean / std * math.sqrt(periods) if std else 0.0),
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


def period_stats(ic: pd.Series, rank_ic: pd.Series | None = None) -> list[dict]:
    cleaned = clean(ic)
    if cleaned.empty:
        return []
    rank_cleaned = clean(rank_ic) if rank_ic is not None else None
    last = cleaned.index.max()
    out: list[dict] = []
    for label, months in (("1M", 1), ("3M", 3), ("6M", 6), ("1Y", 12)):
        cutoff = last - pd.DateOffset(months=months)
        window = cleaned[cleaned.index >= cutoff]
        if len(window) < 5:
            continue
        mean = float(window.mean())
        std = float(window.std())
        rank_mean = None
        if rank_cleaned is not None:
            rank_window = rank_cleaned[rank_cleaned.index >= cutoff]
            if len(rank_window):
                rank_mean = float(rank_window.mean())
        out.append(
            {
                "period": label,
                "ic": _num(mean),
                "ir": _num(mean / (std + 1e-8)),
                "rankIC": _num(rank_mean) if rank_mean is not None else None,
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
    bars_per_year: int = DEFAULT_BARS_PER_YEAR,
    n_groups: int | None = None,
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

    if n_groups is None:
        n_groups = max(2, int(round(1.0 / quantile))) if quantile else DEFAULT_GROUPS
    n_groups = max(2, min(int(n_groups), 20))
    groups = group_returns(factor, label, n_groups)
    ls_rows = [
        {
            "date": row["date"],
            "long": row[f"g{n_groups}"],
            "short": row["g1"],
            "ls": row[f"g{n_groups}"] - row["g1"],
        }
        for row in groups
    ]
    ls_cumulative, nav = cumulative(ls_rows)
    risk = risk_stats(ls_rows, bars_per_year)
    monotonicity = group_monotonicity(groups, n_groups)
    turnover = group_turnover(factor, label, n_groups)

    group_summary: list[dict] = []
    if groups:
        for k in range(1, n_groups + 1):
            series = pd.Series([row[f"g{k}"] for row in groups], dtype=float)
            group_summary.append({"group": f"G{k}", **leg_stats(series, bars_per_year)})

    ic_stats = {
        "ic_mean": _num(ic_mean),
        "ic_ir": _num(summary["icir"] or 0.0),
        "ic_std": _num(ic_std),
        "ic_positive_ratio": _num(summary["ic_positive_ratio"] or 0.0),
        "ic_abs_mean": _num(float(ic_clean.abs().mean()) if len(ic_clean) else 0.0),
        "t_stat": _num(t_stat),
        "monotonicity": _num(monotonicity),
        "quality_score": quality_score(
            abs(ic_mean),
            summary["icir"] or 0.0,
            abs(monotonicity),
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
        "period_stats": period_stats(ic, rank_ic),
        "decay": [{"lag": row["period"], "ic": row["ic_mean"]} for row in decay_rows],
        "decay_rows": decay_rows,
        "ls_cumulative": ls_cumulative,
        "nav": nav,
        "group_summary": group_summary,
        "rolling_ic": rolling_ic(ic),
        "yearly": yearly_stats(ic, rank_ic),
        "risk": risk,
        "stats": {
            "total_dates": n_dates,
            "n_groups": n_groups,
            "mean_ls_return": risk["mean"],
            "ls_annualized": risk["annualized_return"],
            "ls_sharpe": risk["information_ratio"],
            "max_drawdown": risk["max_drawdown"],
            "turnover": turnover["average"],
            "ls_turnover": round(
                (
                    turnover["by_group"].get("G1", 0.0)
                    + turnover["by_group"].get(f"G{n_groups}", 0.0)
                )
                / 2.0,
                4,
            ),
            "group_turnover": turnover["by_group"],
            "bars_per_year": int(bars_per_year),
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
    "DEFAULT_BARS_PER_YEAR",
    "DEFAULT_DECAY_PERIODS",
    "DEFAULT_GROUPS",
    "DEFAULT_QUANTILE",
    "clean",
    "cumulative",
    "decay",
    "forward_returns",
    "group_monotonicity",
    "group_returns",
    "group_turnover",
    "histogram",
    "ic_series",
    "leg_stats",
    "long_short",
    "period_stats",
    "quality_score",
    "report",
    "risk_stats",
    "rolling_ic",
    "summarize_ic",
    "yearly_stats",
]
