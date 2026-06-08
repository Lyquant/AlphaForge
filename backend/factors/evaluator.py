"""Factor evaluator - IC/IR/monotonicity/stability analysis

Evaluates factor predictive power using:
- IC (Information Coefficient): rank correlation between factor and future returns
- IR (Information Ratio): IC_mean / IC_std
- Monotonicity: group return monotonicity test
- Stability: IC time series stability
- Decay: IC decay over different holding periods
"""

import warnings
import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import Optional
from scipy.stats import rankdata


@dataclass
class FactorMetrics:
    """Metrics for a single factor evaluation"""
    factor_name: str
    ic_mean: float = 0.0
    ic_std: float = 0.0
    ir: float = 0.0
    ic_positive_ratio: float = 0.0
    ic_abs_mean: float = 0.0
    monotonicity: float = 0.0
    t_stat: float = 0.0
    decay: dict = field(default_factory=dict)

    # Grouped return metrics (long-short portfolio)
    ls_annualized: float = 0.0       # Annualized long-short return
    ls_sharpe: float = 0.0           # Long-short Sharpe ratio
    max_drawdown: float = 0.0        # Max drawdown of LS portfolio
    hit_rate: float = 0.0            # Fraction of profitable days (LS)

    # Turnover metrics
    avg_turnover: float = 0.0        # Average daily rank turnover
    top10_turnover: float = 0.0      # Top-10 stock turnover rate

    def summary(self) -> str:
        return (
            f"{self.factor_name}: "
            f"IC={self.ic_mean:.4f}, IR={self.ir:.4f}, "
            f"IC+={self.ic_positive_ratio:.2%}, "
            f"Mono={self.monotonicity:.3f}, "
            f"LS Sharpe={self.ls_sharpe:.2f}, Turnover={self.avg_turnover:.2%}"
        )


class FactorEvaluator:
    """Evaluate factor predictive power"""

    def __init__(self, n_groups: int = 5):
        self.n_groups = n_groups

    def compute_ic(
        self,
        factor_data: pd.DataFrame,
        forward_returns: pd.DataFrame,
    ) -> dict[str, pd.Series]:
        """Compute cross-sectional rank IC for each factor.

        For each date, rank all factors simultaneously, then compute IC
        with ranked returns.

        Uses vectorized NumPy operations on 2D arrays for speed.
        Falls back to date-by-date loop if vectorization fails.

        Args:
            factor_data: MultiIndex DataFrame (date, instrument) x factor_columns
            forward_returns: Series/DataFrame with MultiIndex (date, instrument)

        Returns:
            Dict of factor_name -> IC time series
        """
        fwd = forward_returns.iloc[:, 0] if isinstance(forward_returns, pd.DataFrame) else forward_returns

        # Normalize both factor_data and fwd index dates to pd.Timestamp
        factor_data = factor_data.copy()
        date_level = factor_data.index.get_level_values(0)
        if len(date_level) > 0 and not isinstance(date_level[0], pd.Timestamp):
            factor_data.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(date_level), factor_data.index.get_level_values(1)],
                names=factor_data.index.names,
            )

        fwd_idx = fwd.index
        if len(fwd_idx) > 0 and not isinstance(fwd_idx.get_level_values(0)[0], pd.Timestamp):
            fwd = fwd.copy()
            fwd.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(fwd_idx.get_level_values(0)), fwd_idx.get_level_values(1)],
                names=fwd_idx.names,
            )

        # Ensure all factor columns are numeric
        factor_data = factor_data.copy()
        for col in factor_data.columns:
            if not pd.api.types.is_numeric_dtype(factor_data[col]):
                factor_data[col] = pd.to_numeric(factor_data[col], errors="coerce")

        factor_names = list(factor_data.columns)
        n_factors = len(factor_names)

        # Try vectorized path: unstack to 2D arrays
        try:
            fac_mat = factor_data.unstack(level="instrument")  # factor × (date, instrument)
            fwd_mat = fwd.unstack(level="instrument")

            # Align to common dates and instruments
            common_dates = fac_mat.index.intersection(fwd_mat.index)
            if len(common_dates) < 5:
                raise ValueError("Too few common dates")

            fac_arr = fac_mat.loc[common_dates].values.astype(np.float64)  # (n_dates, n_instruments × n_factors)
            ret_arr = fwd_mat.loc[common_dates].values.astype(np.float64)  # (n_dates, n_instruments)

            # Reshape fac_arr: if multi-level columns, flatten
            if fac_arr.ndim == 3:
                # (dates, factors, instruments) → (dates × factors, instruments)
                fac_arr = fac_arr.reshape(fac_arr.shape[0] * n_factors, -1)

            valid_mask = ~np.isnan(fac_arr) & ~np.isnan(ret_arr[:, None])
            valid_counts = valid_mask.sum(axis=1)
            date_mask = valid_counts >= 3

            # Expand ret to match factor columns
            ret_expanded = np.repeat(ret_arr, n_factors, axis=0) if fac_arr.shape[0] == ret_arr.shape[0] * n_factors else ret_arr
            valid_mask = ~np.isnan(fac_arr) & ~np.isnan(ret_expanded)
            valid_counts = valid_mask.sum(axis=1)
            date_mask = valid_counts >= 3

            fac_clean = np.where(valid_mask, fac_arr, 0.0)
            ret_clean = np.where(valid_mask, ret_expanded, 0.0)

            # Rank fac columns row-wise (only valid entries)
            fac_ranked = np.empty_like(fac_clean)
            for i in range(fac_clean.shape[0]):
                m = valid_mask[i]
                if m.sum() >= 3:
                    fac_ranked[i, m] = rankdata(fac_clean[i, m])
                fac_ranked[i, ~m] = np.nan

            # Rank returns row-wise (only valid entries)
            ret_ranked = np.empty_like(ret_clean)
            for i in range(ret_clean.shape[0]):
                m = valid_mask[i]
                if m.sum() >= 3:
                    ret_ranked[i, m] = rankdata(ret_clean[i, m])
                ret_ranked[i, ~m] = np.nan

            # Center per-row using only valid entries (Spearman IC = Pearson on ranks)
            fac_means = np.nanmean(fac_ranked, axis=1, keepdims=True)
            fac_centered = np.where(valid_mask, fac_ranked - fac_means, 0.0)
            ret_means = np.nanmean(ret_ranked, axis=1, keepdims=True)
            ret_centered = np.where(valid_mask, ret_ranked - ret_means, 0.0)

            # Cosine similarity on centered ranks = Spearman IC
            denom = np.sqrt((fac_centered ** 2).sum(axis=1) * (ret_centered ** 2).sum(axis=1))
            valid_denom = denom > 1e-10
            ic_values = np.zeros(len(denom))
            ic_values[valid_denom] = (fac_centered[valid_denom] * ret_centered[valid_denom]).sum(axis=1) / denom[valid_denom]

            # Reshape to (n_dates, n_factors) and assign to results
            if len(ic_values) == len(common_dates) * n_factors:
                ic_2d = ic_values.reshape(len(common_dates), n_factors)
                return {
                    fname: pd.Series(
                        [ic_2d[i, j] for i in range(len(common_dates)) if ic_2d[i, j] != 0],
                        index=pd.DatetimeIndex([d for i, d in enumerate(common_dates) if ic_2d[i, j] != 0]),
                    )
                    for j, fname in enumerate(factor_names)
                }

        except Exception:
            pass  # Fall through to date-by-date loop

        # Date-by-date fallback (original implementation)
        dates = factor_data.index.get_level_values(0).unique()
        ic_results: dict[str, list] = {fname: [] for fname in factor_names}

        for date in dates:
            try:
                fac = factor_data.loc[date]
                ret = fwd.loc[date]
            except KeyError:
                continue

            common = fac.index.intersection(ret.index)
            if len(common) < 3:
                continue

            fac_v = fac.loc[common].values.astype(float)
            ret_v = ret.loc[common].values.astype(float)

            mask = ~np.isnan(fac_v).all(axis=1) & ~np.isnan(ret_v)
            if mask.sum() < 3:
                continue

            fac_v = fac_v[mask]
            ret_v = ret_v[mask]

            if np.ptp(ret_v) < 1e-10:
                continue

            ret_r = rankdata(ret_v)
            ret_r_centered = ret_r - ret_r.mean()

            # Rank all factors column-wise simultaneously
            fac_rank = np.empty_like(fac_v)
            for j in range(n_factors):
                col = fac_v[:, j]
                valid = ~np.isnan(col)
                if valid.any():
                    fac_rank[valid, j] = rankdata(col[valid])
                    fac_rank[~valid, j] = np.nan

            # Vectorized IC for all factors
            for j, fname in enumerate(factor_names):
                f_r = fac_rank[:, j]
                valid = ~np.isnan(f_r)
                if valid.sum() < 3:
                    continue
                f_valid = f_r[valid]
                if np.ptp(f_valid) < 1e-10:
                    continue
                f_centered = f_valid - f_valid.mean()
                ret_valid = ret_r_centered[valid]
                denom = np.sqrt(np.sum(f_centered**2) * np.sum(ret_valid**2))
                if denom < 1e-10:
                    continue
                ic = np.sum(f_centered * ret_valid) / denom
                if not np.isnan(ic):
                    ic_results[fname].append((date, ic))

        return {
            fname: pd.Series([v for _, v in vals], index=pd.DatetimeIndex([d for d, _ in vals]))
            if vals else pd.Series(dtype=float)
            for fname, vals in ic_results.items()
        }

    def evaluate(
        self,
        factor_data: pd.DataFrame,
        forward_returns: pd.DataFrame,
        holding_periods: list[int] = None,
        forward_period: int = 1,
    ) -> list[FactorMetrics]:
        """Comprehensive factor evaluation.

        Args:
            factor_data: MultiIndex DataFrame (date, instrument) x factor_columns
            forward_returns: MultiIndex Series (date, instrument) -> return
            holding_periods: List of holding periods for decay analysis
            forward_period: Forward return period (1=next day, 5=5-day, etc.)

        Returns:
            List of FactorMetrics for each factor
        """
        if holding_periods is None:
            holding_periods = [1, 5, 10, 20]

        # Shift forward returns by the specified period
        fwd = forward_returns
        if forward_period > 1:
            fwd = forward_returns.groupby(level=0).shift(-(forward_period - 1)).dropna()

        ic_series = self.compute_ic(factor_data, fwd)
        results = []

        for factor_name, ic_ts in ic_series.items():
            if len(ic_ts) < 5:
                continue

            metrics = FactorMetrics(factor_name=factor_name)
            metrics.ic_mean = ic_ts.mean()
            metrics.ic_std = ic_ts.std()
            metrics.ir = metrics.ic_mean / (metrics.ic_std + 1e-8)
            metrics.ic_positive_ratio = (ic_ts > 0).mean()
            metrics.ic_abs_mean = ic_ts.abs().mean()
            metrics.t_stat = metrics.ic_mean / (metrics.ic_std / np.sqrt(len(ic_ts)) + 1e-8)

            # Monotonicity: check if top group outperforms bottom
            metrics.monotonicity = self._compute_monotonicity(
                factor_data, forward_returns, factor_name
            )

            # Grouped returns: LS annualized, Sharpe, max DD, hit rate
            metrics.ls_annualized, metrics.ls_sharpe, metrics.max_drawdown, metrics.hit_rate = \
                self._compute_group_metrics(factor_data, forward_returns, factor_name)

            # Turnover: average rank turnover
            metrics.avg_turnover, metrics.top10_turnover = \
                self._compute_turnover(factor_data, factor_name)

            # Decay: compute IC for different holding periods (shifted forward returns)
            metrics.decay = self._compute_decay(factor_data, forward_returns, factor_name, holding_periods)

            results.append(metrics)

        return results

    def _compute_monotonicity(
        self,
        factor_data: pd.DataFrame,
        forward_returns: pd.DataFrame,
        factor_name: str,
    ) -> float:
        """Compute factor monotonicity using group returns.

        Returns:
            Fraction of dates where group returns are monotonically increasing
        """
        monotonic_count = 0
        total_dates = 0

        factor_col = factor_data[factor_name]

        for date in factor_data.index.get_level_values(0).unique():
            fac = factor_col.loc[date].dropna()
            ret = forward_returns.loc[date] if date in forward_returns.index.get_level_values(0) else None

            if ret is None or len(fac) < self.n_groups + 2:
                continue

            common = fac.index.intersection(ret.dropna().index)
            if len(common) < self.n_groups + 2:
                continue

            fac_aligned = fac.loc[common]
            ret_aligned = ret.loc[common]

            # Check if factor has enough variance
            if fac_aligned.std() < 1e-10:
                continue

            try:
                # Group by factor quantiles
                quantiles = pd.qcut(fac_aligned.rank(method="first"), self.n_groups, labels=False, duplicates="drop")
                if quantiles.nunique() < 2:
                    continue
                group_returns = ret_aligned.groupby(quantiles).mean()

                # Check monotonicity (higher factor -> higher return, OR reverse)
                diffs = group_returns.diff().dropna()
                if len(diffs) > 0:
                    if (diffs > 0).all() or (diffs < 0).all():
                        monotonic_count += 1
                total_dates += 1  # Only count dates where quantile grouping succeeded
            except (ValueError, KeyError):
                pass

        return monotonic_count / (total_dates + 1e-8)

    def _compute_decay(
        self,
        factor_data: pd.DataFrame,
        forward_returns: pd.DataFrame,
        factor_name: str,
        holding_periods: list[int],
    ) -> dict:
        """Compute IC decay: IC at different forward return holding periods.

        For each holding period hp, shifts forward_returns by hp days and
        recomputes IC to measure how predictive power decays over time.

        Returns:
            {f"hp_{hp}": ic_value, ...}
        """
        fwd = forward_returns.iloc[:, 0] if isinstance(forward_returns, pd.DataFrame) else forward_returns

        # Normalize fwd index
        fwd_idx = fwd.index
        if len(fwd_idx) > 0 and not isinstance(fwd_idx.get_level_values(0)[0], pd.Timestamp):
            fwd = fwd.copy()
            fwd.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(fwd_idx.get_level_values(0)), fwd_idx.get_level_values(1)],
                names=fwd_idx.names,
            )

        factor_data = factor_data.copy()
        date_level = factor_data.index.get_level_values(0)
        if len(date_level) > 0 and not isinstance(date_level[0], pd.Timestamp):
            factor_data.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(date_level), factor_data.index.get_level_values(1)],
                names=factor_data.index.names,
            )

        dates = factor_data.index.get_level_values(0).unique()
        fac_col = factor_data[factor_name].dropna()

        decay = {}
        for hp in holding_periods:
            if hp == 1:
                ret = fwd
            else:
                # Shift forward returns by hp days (simulating hp-day holding period)
                ret = fwd.groupby(level=0).shift(-(hp - 1))
            ret = ret.dropna()

            ic_values = []
            for date in dates:
                try:
                    fac = fac_col.loc[date].dropna()
                except KeyError:
                    continue
                if date not in ret.index.get_level_values(0):
                    continue
                ret_d = ret.loc[date].dropna()
                common = fac.index.intersection(ret_d.index)
                if len(common) < 3:
                    continue
                f_v = fac.loc[common].values.astype(float)
                r_v = ret_d.loc[common].values.astype(float)
                mask = ~np.isnan(f_v) & ~np.isnan(r_v)
                if mask.sum() < 3:
                    continue
                f_rank = rankdata(f_v[mask])
                r_rank = rankdata(r_v[mask])
                fc = f_rank - f_rank.mean()
                rc = r_rank - r_rank.mean()
                denom = np.sqrt(np.sum(fc**2) * np.sum(rc**2))
                if denom < 1e-10:
                    continue
                ic = np.sum(fc * rc) / denom
                if not np.isnan(ic):
                    ic_values.append(ic)

            decay[f"hp_{hp}"] = round(float(np.mean(ic_values)), 4) if ic_values else 0.0

        return decay

    def _compute_group_metrics(
        self,
        factor_data: pd.DataFrame,
        forward_returns: pd.DataFrame,
        factor_name: str,
    ) -> tuple[float, float, float, float]:
        """Compute long-short portfolio metrics from factor group returns.

        Returns:
            (ls_annualized, ls_sharpe, max_drawdown, hit_rate)
        """
        fwd = forward_returns.iloc[:, 0] if isinstance(forward_returns, pd.DataFrame) else forward_returns
        fac_col = factor_data[factor_name]
        dates = factor_data.index.get_level_values(0).unique()

        ls_returns = []
        for date in dates:
            fac = fac_col.loc[date].dropna()
            if date not in fwd.index.get_level_values(0):
                continue
            ret = fwd.loc[date].dropna()
            common = fac.index.intersection(ret.index)
            if len(common) < self.n_groups * 3:
                continue
            if fac.loc[common].std() < 1e-10:
                continue
            try:
                q = pd.qcut(fac.loc[common].rank(method="first"), self.n_groups, labels=False, duplicates="drop")
                if q.nunique() < 2:
                    continue
                grp_ret = ret.loc[common].groupby(q).mean()
                if len(grp_ret) >= 2:
                    ls = grp_ret.iloc[-1] - grp_ret.iloc[0]
                    if not np.isnan(ls):
                        ls_returns.append(float(ls))
            except (ValueError, KeyError):
                pass

        if not ls_returns:
            return 0.0, 0.0, 0.0, 0.0

        ls_arr = np.array(ls_returns)
        n_days = len(ls_arr)
        mean_ls = float(np.mean(ls_arr))
        std_ls = float(np.std(ls_arr))
        annualized = mean_ls * 252
        sharpe = annualized / (std_ls * np.sqrt(252) + 1e-8) if std_ls > 0 else 0.0
        hit_rate = float(np.mean(ls_arr > 0))

        # Max drawdown from cumulative LS returns
        cum = np.cumprod(1 + ls_arr)
        cum_max = np.maximum.accumulate(cum)
        max_dd = float((cum / cum_max - 1).min())

        return annualized, sharpe, max_dd, hit_rate

    def _compute_turnover(
        self,
        factor_data: pd.DataFrame,
        factor_name: str,
    ) -> tuple[float, float]:
        """Compute factor signal turnover metrics.

        Returns:
            (avg_rank_turnover, top10_turnover)
        """
        fac_col = factor_data[factor_name]
        dates = factor_data.index.get_level_values(0).unique()

        rank_corrs = []
        top10_turns = []
        prev_ranks = None

        for date in dates:
            fac = fac_col.loc[date].dropna()
            if len(fac) < 3:
                continue

            cur_ranks = fac.rank(method="first")
            if prev_ranks is not None:
                common_idx = cur_ranks.index.intersection(prev_ranks.index)
                if len(common_idx) >= 3:
                    # Spearman rank correlation (signal stability)
                    rc = cur_ranks.loc[common_idx].rank().corr(prev_ranks.loc[common_idx].rank(), method="spearman")
                    if not np.isnan(rc):
                        rank_corrs.append(float(rc))

                    # Top-10 turnover
                    prev_top = set(prev_ranks.nsmallest(10).index)
                    cur_top = set(cur_ranks.nsmallest(10).index)
                    if prev_top and cur_top:
                        turnover = len(cur_top - prev_top) / len(prev_top)
                        top10_turns.append(turnover)

            prev_ranks = cur_ranks

        avg_rank_corr = float(np.mean(rank_corrs)) if rank_corrs else 1.0
        avg_turnover = 1.0 - avg_rank_corr  # Higher correlation = lower turnover
        avg_top10_turnover = float(np.mean(top10_turns)) if top10_turns else 0.0

        return avg_turnover, avg_top10_turnover
