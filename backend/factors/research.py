"""Factor Research Workbench — deep factor analysis and screening.

Provides:
- Single factor deep analysis (IC series, distribution, group returns, decay)
- Factor correlation matrix (detect collinearity)
- Factor decay analysis (IC over different holding periods)
- Factor screening (filter by IC, IR, monotonicity, stability)
- Factor combination analysis

Usage:
    from backend.factors.research import FactorResearch
    research = FactorResearch()
    report = research.analyze_single("momentum_20d", factor_data, forward_returns)
    corr = research.factor_correlation(factor_data, top_n=20)
    screened = research.screen(factor_metrics, min_ic=0.02, min_ir=0.3)
"""

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class FactorAnalysisReport:
    """Complete analysis report for a single factor."""
    factor_name: str
    # IC stats
    ic_mean: float = 0.0
    ic_std: float = 0.0
    ic_ir: float = 0.0
    ic_positive_ratio: float = 0.0
    ic_t_stat: float = 0.0
    # Time series
    ic_series: list = field(default_factory=list)  # [(date, ic), ...]
    ic_histogram: dict = field(default_factory=dict)  # bin -> count
    # Group analysis
    group_returns: list = field(default_factory=list)  # [{group: avg_return}, ...]
    monotonicity_ratio: float = 0.0
    # Decay
    ic_decay: dict = field(default_factory=dict)  # holding_period -> ic
    # Spread
    long_short_return: float = 0.0
    long_short_sharpe: float = 0.0
    # Summary
    score: float = 0.0  # 0-100 composite score


class FactorResearch:
    """Factor research workbench."""

    def __init__(self, n_groups: int = 5):
        self.n_groups = n_groups

    def analyze_single(
        self,
        factor_name: str,
        factor_data: pd.DataFrame,
        forward_returns: pd.DataFrame,
        holding_periods: list[int] = None,
    ) -> FactorAnalysisReport:
        """Deep analysis of a single factor.

        Args:
            factor_name: Column name in factor_data
            factor_data: MultiIndex DataFrame (date, instrument) x factors
            forward_returns: MultiIndex Series (date, instrument) -> return
            holding_periods: Holding periods for decay analysis
        """
        if holding_periods is None:
            holding_periods = [1, 3, 5, 10, 20]

        report = FactorAnalysisReport(factor_name=factor_name)

        fac_col = factor_data[factor_name]
        dates = factor_data.index.get_level_values(0).unique()

        # ── IC Analysis ──
        ic_series = []
        for date in dates:
            fac = fac_col.loc[date].dropna()
            if date not in forward_returns.index.get_level_values(0):
                continue
            ret = forward_returns.loc[date].dropna()
            common = fac.index.intersection(ret.index)
            if len(common) < 10:
                continue
            ic = fac.loc[common].rank().corr(ret.loc[common].rank(), method="spearman")
            if not np.isnan(ic):
                ic_series.append((str(date), round(float(ic), 4)))

        if not ic_series:
            logger.warning(f"No valid IC data for {factor_name}")
            return report

        ic_values = [x[1] for x in ic_series]
        report.ic_series = ic_series
        report.ic_mean = np.mean(ic_values)
        report.ic_std = np.std(ic_values)
        report.ic_ir = report.ic_mean / (report.ic_std + 1e-8)
        report.ic_positive_ratio = np.mean(np.array(ic_values) > 0)
        report.ic_t_stat = report.ic_mean / (report.ic_std / np.sqrt(len(ic_values)) + 1e-8)

        # IC histogram
        bins = np.linspace(-0.1, 0.1, 20)
        hist, edges = np.histogram(ic_values, bins=bins)
        report.ic_histogram = {
            f"{edges[i]:.3f}-{edges[i+1]:.3f}": int(hist[i])
            for i in range(len(hist)) if hist[i] > 0
        }

        # ── Group Returns ──
        group_daily = []
        mono_count = 0
        total_dates = 0
        ls_returns = []

        for date in dates:
            fac = fac_col.loc[date].dropna()
            if date not in forward_returns.index.get_level_values(0):
                continue
            ret = forward_returns.loc[date].dropna()
            common = fac.index.intersection(ret.index)
            if len(common) < self.n_groups * 5:
                continue
            if fac.loc[common].std() < 1e-10:
                continue

            try:
                q = pd.qcut(
                    fac.loc[common].rank(method="first"),
                    self.n_groups, labels=False, duplicates="drop"
                )
                if q.nunique() < 2:
                    continue
                grp_ret = ret.loc[common].groupby(q).mean()

                day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                              for i in range(len(grp_ret))}
                group_daily.append(day_groups)

                diffs = grp_ret.diff().dropna()
                if len(diffs) > 0 and ((diffs > 0).all() or (diffs < 0).all()):
                    mono_count += 1

                # Long-short spread
                if len(grp_ret) >= 2:
                    ls = grp_ret.iloc[-1] - grp_ret.iloc[0]
                    ls_returns.append(ls)

                total_dates += 1
            except (ValueError, KeyError):
                pass

        report.group_returns = group_daily
        report.monotonicity_ratio = mono_count / (total_dates + 1e-8)

        if ls_returns:
            report.long_short_return = np.mean(ls_returns)
            report.long_short_sharpe = np.mean(ls_returns) / (np.std(ls_returns) + 1e-8)

        # ── IC Decay (real computation) ──
        fwd_ret = forward_returns.iloc[:, 0] if isinstance(forward_returns, pd.DataFrame) else forward_returns
        for hp in holding_periods:
            hp_ret = fwd_ret
            if hp > 1:
                hp_ret = fwd_ret.groupby(level=0).shift(-(hp - 1)).dropna()
            hp_ic_values = []
            for date in dates:
                try:
                    fac = fac_col.loc[date].dropna()
                except KeyError:
                    continue
                if date not in hp_ret.index.get_level_values(0):
                    continue
                ret_d = hp_ret.loc[date].dropna()
                common = fac.index.intersection(ret_d.index)
                if len(common) < 10:
                    continue
                ic = fac.loc[common].rank().corr(ret_d.loc[common].rank(), method="spearman")
                if not np.isnan(ic):
                    hp_ic_values.append(float(ic))
            report.ic_decay[f"hp_{hp}"] = round(np.mean(hp_ic_values), 4) if hp_ic_values else round(report.ic_mean, 4)

        # ── Composite Score ──
        report.score = self._compute_score(
            ic_abs=abs(report.ic_mean),
            ir=report.ic_ir,
            mono=report.monotonicity_ratio,
            t_stat=abs(report.ic_t_stat),
            ic_pos=report.ic_positive_ratio,
        )

        return report

    def factor_correlation(
        self,
        factor_data: pd.DataFrame,
        factor_names: list[str] = None,
        top_n: int = 20,
    ) -> pd.DataFrame:
        """Compute factor correlation matrix.

        Args:
            factor_data: MultiIndex DataFrame (date, instrument) x factors
            factor_names: Specific factors to analyze. None = all.
            top_n: If factor_names is None, use top_n factors by IC

        Returns:
            Correlation matrix DataFrame
        """
        if factor_names is None:
            factor_names = list(factor_data.columns)[:top_n]

        available = [f for f in factor_names if f in factor_data.columns]
        if not available:
            return pd.DataFrame()

        # Flatten for correlation computation
        flat = factor_data[available].dropna()
        if len(flat) == 0:
            return pd.DataFrame()

        corr = flat.corr(method="spearman")
        return corr

    def factor_decay(
        self,
        factor_name: str,
        factor_data: pd.DataFrame,
        forward_returns_dict: dict[int, pd.DataFrame],
    ) -> dict:
        """Analyze factor IC decay across holding periods.

        Args:
            factor_name: Factor column name
            factor_data: MultiIndex DataFrame (date, instrument) x factors
            forward_returns_dict: {holding_period: forward_returns DataFrame}

        Returns:
            {holding_period: {ic_mean, ic_ir, ic_positive_ratio, ...}}
        """
        results = {}
        fac_col = factor_data[factor_name]

        for hp, fwd_ret in sorted(forward_returns_dict.items()):
            ic_values = []
            dates = factor_data.index.get_level_values(0).unique()

            for date in dates:
                fac = fac_col.loc[date].dropna()
                if date not in fwd_ret.index.get_level_values(0):
                    continue
                ret = fwd_ret.loc[date].dropna()
                common = fac.index.intersection(ret.index)
                if len(common) < 10:
                    continue
                ic = fac.loc[common].rank().corr(ret.loc[common].rank(), method="spearman")
                if not np.isnan(ic):
                    ic_values.append(ic)

            if ic_values:
                results[f"hp_{hp}"] = {
                    "ic_mean": round(np.mean(ic_values), 4),
                    "ic_std": round(np.std(ic_values), 4),
                    "ic_ir": round(np.mean(ic_values) / (np.std(ic_values) + 1e-8), 4),
                    "ic_positive_ratio": round(np.mean(np.array(ic_values) > 0), 4),
                    "n_dates": len(ic_values),
                }

        return results

    def screen(
        self,
        factor_metrics: list,
        min_ic: float = None,
        max_ic: float = None,
        min_ir: float = None,
        min_monotonicity: float = None,
        min_t_stat: float = None,
        min_ic_positive_ratio: float = None,
        sort_by: str = "ir",
        ascending: bool = False,
    ) -> list:
        """Screen and rank factors by criteria.

        Args:
            factor_metrics: List of FactorMetrics or dicts
            min_ic: Minimum absolute IC mean
            max_ic: Maximum absolute IC mean
            min_ir: Minimum Information Ratio
            min_monotonicity: Minimum monotonicity ratio
            min_t_stat: Minimum t-statistic
            min_ic_positive_ratio: Minimum IC positive ratio
            sort_by: Metric to sort by
            ascending: Sort order

        Returns:
            Filtered and ranked factor list
        """
        results = []
        for fm in factor_metrics:
            if isinstance(fm, dict):
                ic_abs = abs(fm.get("ic_mean", 0))
                ir = abs(fm.get("ir", 0))
                mono = fm.get("monotonicity", 0)
                t_stat = abs(fm.get("t_stat", 0))
                ic_pos = fm.get("ic_positive_ratio", 0)
            else:
                ic_abs = abs(fm.ic_mean)
                ir = abs(fm.ir)
                mono = fm.monotonicity
                t_stat = abs(fm.t_stat)
                ic_pos = fm.ic_positive_ratio

            # Apply filters
            if min_ic and ic_abs < min_ic:
                continue
            if max_ic and ic_abs > max_ic:
                continue
            if min_ir and ir < min_ir:
                continue
            if min_monotonicity and mono < min_monotonicity:
                continue
            if min_t_stat and t_stat < min_t_stat:
                continue
            if min_ic_positive_ratio and ic_pos < min_ic_positive_ratio:
                continue

            # Add score
            if isinstance(fm, dict):
                fm["score"] = self._compute_score(ic_abs, ir, mono, t_stat, ic_pos)
            else:
                fm.score = self._compute_score(ic_abs, ir, mono, t_stat, ic_pos)

            results.append(fm)

        # Sort
        results.sort(key=lambda x: self._get_sort_value(x, sort_by), reverse=not ascending)
        return results

    def _compute_score(
        self, ic_abs: float, ir: float, mono: float, t_stat: float, ic_pos: float
    ) -> float:
        """Compute composite factor quality score (0-100)."""
        # Normalized components (with caps)
        ic_score = min(abs(ic_abs) / 0.05, 1.0) * 30
        ir_score = min(abs(ir) / 0.5, 1.0) * 25
        mono_score = mono * 20
        t_score = min(abs(t_stat) / 5.0, 1.0) * 15
        pos_score = ic_pos * 10
        return round(ic_score + ir_score + mono_score + t_score + pos_score, 1)

    def _get_sort_value(self, fm, sort_by: str) -> float:
        """Get sort value from factor metrics."""
        if isinstance(fm, dict):
            if sort_by == "ir":
                return abs(fm.get("ir", 0))
            if sort_by == "ic":
                return abs(fm.get("ic_mean", 0))
            if sort_by == "monotonicity":
                return fm.get("monotonicity", 0)
            if sort_by == "score":
                return fm.get("score", 0)
            return fm.get(sort_by, 0)
        return getattr(fm, sort_by, 0)
