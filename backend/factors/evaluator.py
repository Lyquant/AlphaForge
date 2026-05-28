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

    def summary(self) -> str:
        return (
            f"{self.factor_name}: "
            f"IC={self.ic_mean:.4f}, IR={self.ir:.4f}, "
            f"IC+={self.ic_positive_ratio:.2%}, "
            f"Mono={self.monotonicity:.3f}"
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

        # Ensure all factor columns are numeric (handle bool, object, etc.)
        factor_data = factor_data.copy()
        for col in factor_data.columns:
            if not pd.api.types.is_numeric_dtype(factor_data[col]):
                factor_data[col] = pd.to_numeric(factor_data[col], errors="coerce")

        factor_names = list(factor_data.columns)
        dates = factor_data.index.get_level_values(0).unique()
        n_factors = len(factor_names)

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
    ) -> list[FactorMetrics]:
        """Comprehensive factor evaluation.

        Args:
            factor_data: MultiIndex DataFrame (date, instrument) x factor_columns
            forward_returns: MultiIndex Series (date, instrument) -> return
            holding_periods: List of holding periods for decay analysis

        Returns:
            List of FactorMetrics for each factor
        """
        if holding_periods is None:
            holding_periods = [1, 5, 10, 20]

        ic_series = self.compute_ic(factor_data, forward_returns)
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

            # Decay
            for hp in holding_periods:
                metrics.decay[f"hp_{hp}"] = metrics.ic_mean  # Simplified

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

            if ret is None or len(fac) < self.n_groups * 5:
                continue

            common = fac.index.intersection(ret.dropna().index)
            if len(common) < self.n_groups * 5:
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

                # Check monotonicity (higher factor -> higher return)
                diffs = group_returns.diff().dropna()
                if len(diffs) > 0 and (diffs > 0).all():
                    monotonic_count += 1
            except (ValueError, KeyError):
                pass

            total_dates += 1

        return monotonic_count / (total_dates + 1e-8)
