"""Walk-forward validation for factor research.

Rolling train/test splits that measure out-of-sample factor predictive
power, guarding against overfitting from in-sample optimization.

Supported schemes:
- Expanding window: train on [t0, ti], test on [ti+1, ti+k], then expand
- Rolling window:  fixed-size train and test windows that roll forward
- Purged k-fold:  k-fold CV with embargo gap between train/test to avoid
  autocorrelation leakage (critical for time series)
"""

from __future__ import annotations

import logging
import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class WalkForwardResult:
    """Results from walk-forward validation."""
    scheme: str
    n_splits: int
    train_window: int
    test_window: int
    embargo: int

    # Per-split metrics
    is_ic_means: list[float] = field(default_factory=list)
    oos_ic_means: list[float] = field(default_factory=list)
    oos_ir_values: list[float] = field(default_factory=list)
    oos_hit_rates: list[float] = field(default_factory=list)
    degradation: list[float] = field(default_factory=list)  # (IS - OOS) / IS

    # Aggregate
    mean_is_ic: float = 0.0
    mean_oos_ic: float = 0.0
    mean_oos_ir: float = 0.0
    mean_oos_hit_rate: float = 0.0
    mean_degradation: float = 0.0
    oos_consistency: float = 0.0  # fraction of OOS windows with IC>0

    # Series for charting
    is_series: list[dict] = field(default_factory=list)
    oos_series: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "scheme": self.scheme,
            "n_splits": self.n_splits,
            "train_window": self.train_window,
            "test_window": self.test_window,
            "embargo": self.embargo,
            "mean_is_ic": round(self.mean_is_ic, 4),
            "mean_oos_ic": round(self.mean_oos_ic, 4),
            "mean_oos_ir": round(self.mean_oos_ir, 2),
            "mean_oos_hit_rate": round(self.mean_oos_hit_rate, 4),
            "mean_degradation": round(self.mean_degradation, 4),
            "oos_consistency": round(self.oos_consistency, 4),
            "splits": [
                {
                    "split_idx": i,
                    "train_start": self.is_series[i]["start"],
                    "train_end": self.is_series[i]["end"],
                    "test_start": self.oos_series[i]["start"],
                    "test_end": self.oos_series[i]["end"],
                    "is_ic": round(self.is_ic_means[i], 4) if i < len(self.is_ic_means) else None,
                    "oos_ic": round(self.oos_ic_means[i], 4) if i < len(self.oos_ic_means) else None,
                    "oos_ir": round(self.oos_ir_values[i], 2) if i < len(self.oos_ir_values) else None,
                    "oos_hit_rate": round(self.oos_hit_rates[i], 4) if i < len(self.oos_hit_rates) else None,
                    "degradation": round(self.degradation[i], 4) if i < len(self.degradation) else None,
                }
                for i in range(self.n_splits)
            ],
        }


class WalkForwardValidator:
    """Walk-forward validation engine.

    Args:
        scheme: "expanding" or "rolling"
        train_months: Training window size in months
        test_months: Test (out-of-sample) window size in months
        embargo_days: Gap between train/test to avoid leakage
    """

    def __init__(
        self,
        scheme: str = "expanding",
        train_months: int = 12,
        test_months: int = 3,
        embargo_days: int = 5,
    ):
        if scheme not in ("expanding", "rolling"):
            raise ValueError(f"scheme must be 'expanding' or 'rolling', got '{scheme}'")
        self.scheme = scheme
        self.train_months = train_months
        self.test_months = test_months
        self.embargo_days = embargo_days

    def validate(
        self,
        factor_pivot: pd.DataFrame,
        forward_returns: pd.Series,
        factor_name: str,
    ) -> WalkForwardResult:
        """Run walk-forward validation.

        Args:
            factor_pivot: MultiIndex DataFrame (date, instrument) x factor_cols
            forward_returns: Series with MultiIndex (date, instrument)
            factor_name: Name of factor to validate

        Returns:
            WalkForwardResult with IS/OOS metrics per split.
        """
        from backend.factors.evaluator import FactorEvaluator

        evaluator = FactorEvaluator()

        # Get sorted unique dates
        all_dates = sorted(factor_pivot.index.get_level_values(0).unique())
        if len(all_dates) < self.train_months * 4 + self.test_months * 4:
            return WalkForwardResult(
                scheme=self.scheme, n_splits=0,
                train_window=self.train_months, test_window=self.test_months,
                embargo=self.embargo_days,
            )

        # Generate splits
        splits = self._generate_splits(all_dates)
        result = WalkForwardResult(
            scheme=self.scheme,
            n_splits=len(splits),
            train_window=self.train_months,
            test_window=self.test_months,
            embargo=self.embargo_days,
        )

        for split_idx, (train_dates, test_dates) in enumerate(splits):
            train_dates_set = set(train_dates)
            test_dates_set = set(test_dates)

            # Train split: compute IC on in-sample data
            train_pivot = factor_pivot[factor_pivot.index.get_level_values(0).isin(train_dates_set)]
            train_fwd = forward_returns[forward_returns.index.get_level_values(0).isin(train_dates_set)]

            if train_pivot.empty or train_fwd.empty:
                continue

            try:
                train_ic = evaluator.compute_ic(train_pivot, train_fwd.to_frame())
                if factor_name in train_ic and len(train_ic[factor_name]) >= 5:
                    is_ic = float(train_ic[factor_name].mean())
                    result.is_ic_means.append(is_ic)
                    result.is_series.append({
                        "start": str(min(train_dates)),
                        "end": str(max(train_dates)),
                        "n_dates": len(train_dates),
                        "ic_mean": round(is_ic, 4),
                    })
                else:
                    result.is_ic_means.append(0.0)
                    result.is_series.append({
                        "start": str(min(train_dates)),
                        "end": str(max(train_dates)),
                        "n_dates": len(train_dates),
                        "ic_mean": 0.0,
                    })
            except Exception:
                logger.warning(f"Walk-forward split {split_idx} IS failed")
                result.is_ic_means.append(0.0)
                result.is_series.append({
                    "start": str(min(train_dates)),
                    "end": str(max(train_dates)),
                    "n_dates": len(train_dates),
                    "ic_mean": 0.0,
                })
                continue

            # Test split: compute IC on out-of-sample data
            test_pivot = factor_pivot[factor_pivot.index.get_level_values(0).isin(test_dates_set)]
            test_fwd = forward_returns[forward_returns.index.get_level_values(0).isin(test_dates_set)]

            if test_pivot.empty or test_fwd.empty:
                result.oos_ic_means.append(0.0)
                result.oos_ir_values.append(0.0)
                result.oos_hit_rates.append(0.0)
                result.degradation.append(1.0)
                result.oos_series.append({
                    "start": str(min(test_dates)),
                    "end": str(max(test_dates)),
                    "n_dates": len(test_dates),
                    "ic_mean": 0.0,
                })
                continue

            try:
                test_ic = evaluator.compute_ic(test_pivot, test_fwd.to_frame())
                if factor_name in test_ic and len(test_ic[factor_name]) >= 5:
                    oos_ic = float(test_ic[factor_name].mean())
                    oos_std = float(test_ic[factor_name].std())
                    oos_ir = oos_ic / (oos_std + 1e-8)
                    oos_hit = float((test_ic[factor_name] > 0).mean())

                    result.oos_ic_means.append(oos_ic)
                    result.oos_ir_values.append(oos_ir)
                    result.oos_hit_rates.append(oos_hit)
                    result.oos_series.append({
                        "start": str(min(test_dates)),
                        "end": str(max(test_dates)),
                        "n_dates": len(test_dates),
                        "ic_mean": round(oos_ic, 4),
                    })

                    # Degradation
                    is_val = result.is_ic_means[-1]
                    if abs(is_val) > 1e-8:
                        deg = (abs(is_val) - abs(oos_ic)) / abs(is_val)
                    else:
                        deg = 1.0
                    result.degradation.append(deg)
                else:
                    result.oos_ic_means.append(0.0)
                    result.oos_ir_values.append(0.0)
                    result.oos_hit_rates.append(0.0)
                    result.degradation.append(1.0)
                    result.oos_series.append({
                        "start": str(min(test_dates)),
                        "end": str(max(test_dates)),
                        "n_dates": len(test_dates),
                        "ic_mean": 0.0,
                    })
            except Exception:
                logger.warning(f"Walk-forward split {split_idx} OOS failed")
                result.oos_ic_means.append(0.0)
                result.oos_ir_values.append(0.0)
                result.oos_hit_rates.append(0.0)
                result.degradation.append(1.0)
                result.oos_series.append({
                    "start": str(min(test_dates)),
                    "end": str(max(test_dates)),
                    "n_dates": len(test_dates),
                    "ic_mean": 0.0,
                })

        # Compute aggregates
        if result.oos_ic_means:
            result.mean_is_ic = float(np.mean(result.is_ic_means))
            result.mean_oos_ic = float(np.mean(result.oos_ic_means))
            result.mean_oos_ir = float(np.mean(result.oos_ir_values))
            result.mean_oos_hit_rate = float(np.mean(result.oos_hit_rates))
            result.mean_degradation = float(np.mean(result.degradation))
            result.oos_consistency = float(np.mean([1 if ic > 0 else 0 for ic in result.oos_ic_means]))

        return result

    def _generate_splits(
        self, all_dates: list[pd.Timestamp]
    ) -> list[tuple[list[pd.Timestamp], list[pd.Timestamp]]]:
        """Generate train/test date splits.

        Returns:
            List of (train_dates, test_dates) pairs.
        """
        splits = []

        if not all_dates:
            return splits

        # Convert months to approximate number of trading days
        train_days = self.train_months * 21  # ~21 trading days per month
        test_days = self.test_months * 21
        embargo = self.embargo_days

        if self.scheme == "expanding":
            # First train window
            train_start_idx = 0
            while True:
                train_end_idx = train_start_idx + train_days
                if train_end_idx >= len(all_dates) - test_days - embargo:
                    break

                # Test window starts after embargo
                test_start_idx = train_end_idx + embargo
                test_end_idx = test_start_idx + test_days
                if test_end_idx > len(all_dates):
                    test_end_idx = len(all_dates)

                train_dates = all_dates[train_start_idx:train_end_idx]
                test_dates = all_dates[test_start_idx:test_end_idx]

                if len(train_dates) >= train_days // 2 and len(test_dates) >= 5:
                    splits.append((train_dates, test_dates))

                # Move to next test window (step by test_months/2)
                step = test_days // 2
                train_start_idx += step

        elif self.scheme == "rolling":
            # Fixed train window slides forward
            start_idx = 0
            while True:
                train_end_idx = start_idx + train_days
                if train_end_idx >= len(all_dates) - test_days - embargo:
                    break

                test_start_idx = train_end_idx + embargo
                test_end_idx = test_start_idx + test_days
                if test_end_idx > len(all_dates):
                    test_end_idx = len(all_dates)

                train_dates = all_dates[start_idx:train_end_idx]
                test_dates = all_dates[test_start_idx:test_end_idx]

                if len(train_dates) >= train_days // 2 and len(test_dates) >= 5:
                    splits.append((train_dates, test_dates))

                # Step by half test window
                step = test_days // 2
                start_idx += step

        return splits


def compute_purged_kfold(
    factor_pivot: pd.DataFrame,
    forward_returns: pd.Series,
    factor_name: str,
    n_splits: int = 5,
    embargo_days: int = 5,
) -> WalkForwardResult:
    """Purged k-fold cross-validation with embargo.

    Divides data into k folds. For each fold, uses all other folds
    as training data, with an embargo gap to prevent autocorrelation
    leakage.

    This is more data-efficient than walk-forward but still guards
    against time-series overfitting.
    """
    from backend.factors.evaluator import FactorEvaluator

    evaluator = FactorEvaluator()
    all_dates = sorted(factor_pivot.index.get_level_values(0).unique())

    if len(all_dates) < n_splits * 10:
        return WalkForwardResult(
            scheme="purged_kfold", n_splits=0,
            train_window=0, test_window=0,
            embargo=embargo_days,
        )

    # Split into k contiguous blocks
    fold_size = len(all_dates) // n_splits
    folds = []
    for i in range(n_splits):
        start = i * fold_size
        end = start + fold_size if i < n_splits - 1 else len(all_dates)
        folds.append(all_dates[start:end])

    result = WalkForwardResult(
        scheme="purged_kfold",
        n_splits=n_splits,
        train_window=len(all_dates) - fold_size,
        test_window=fold_size,
        embargo=embargo_days,
    )

    for fold_idx in range(n_splits):
        test_dates = folds[fold_idx]
        test_set = set(test_dates)

        # Train = all other folds, with embargo
        train_dates = []
        for f_idx, f_dates in enumerate(folds):
            if f_idx == fold_idx:
                continue
            # Add embargo: skip dates near the test fold boundary
            if f_idx == fold_idx - 1:
                # Previous fold: skip last embargo_days dates
                train_dates.extend(f_dates[:-embargo_days] if len(f_dates) > embargo_days else [])
            elif f_idx == fold_idx + 1:
                # Next fold: skip first embargo_days dates
                train_dates.extend(f_dates[embargo_days:] if len(f_dates) > embargo_days else [])
            else:
                train_dates.extend(f_dates)

        train_set = set(train_dates)

        # IS metrics
        try:
            train_pivot = factor_pivot[factor_pivot.index.get_level_values(0).isin(train_set)]
            train_fwd = forward_returns[forward_returns.index.get_level_values(0).isin(train_set)]
            if not train_pivot.empty and not train_fwd.empty:
                train_ic = evaluator.compute_ic(train_pivot, train_fwd.to_frame())
                if factor_name in train_ic and len(train_ic[factor_name]) >= 5:
                    is_ic = float(train_ic[factor_name].mean())
                    result.is_ic_means.append(is_ic)
                    result.is_series.append({
                        "start": str(min(train_dates)),
                        "end": str(max(train_dates)),
                        "n_dates": len(train_dates),
                        "ic_mean": round(is_ic, 4),
                    })
                else:
                    result.is_ic_means.append(0.0)
                    result.is_series.append({"start": "", "end": "", "n_dates": 0, "ic_mean": 0.0})
            else:
                result.is_ic_means.append(0.0)
                result.is_series.append({"start": "", "end": "", "n_dates": 0, "ic_mean": 0.0})
        except Exception:
            result.is_ic_means.append(0.0)
            result.is_series.append({"start": "", "end": "", "n_dates": 0, "ic_mean": 0.0})

        # OOS metrics
        try:
            test_pivot = factor_pivot[factor_pivot.index.get_level_values(0).isin(test_set)]
            test_fwd = forward_returns[forward_returns.index.get_level_values(0).isin(test_set)]
            if not test_pivot.empty and not test_fwd.empty:
                test_ic = evaluator.compute_ic(test_pivot, test_fwd.to_frame())
                if factor_name in test_ic and len(test_ic[factor_name]) >= 5:
                    oos_ic = float(test_ic[factor_name].mean())
                    oos_std = float(test_ic[factor_name].std())
                    result.oos_ic_means.append(oos_ic)
                    result.oos_ir_values.append(oos_ic / (oos_std + 1e-8))
                    result.oos_hit_rates.append(float((test_ic[factor_name] > 0).mean()))
                    result.oos_series.append({
                        "start": str(min(test_dates)),
                        "end": str(max(test_dates)),
                        "n_dates": len(test_dates),
                        "ic_mean": round(oos_ic, 4),
                    })
                    is_val = result.is_ic_means[-1]
                    deg = (abs(is_val) - abs(oos_ic)) / abs(is_val) if abs(is_val) > 1e-8 else 1.0
                    result.degradation.append(deg)
                else:
                    result.oos_ic_means.append(0.0)
                    result.oos_ir_values.append(0.0)
                    result.oos_hit_rates.append(0.0)
                    result.degradation.append(1.0)
                    result.oos_series.append({"start": "", "end": "", "n_dates": 0, "ic_mean": 0.0})
            else:
                result.oos_ic_means.append(0.0)
                result.oos_ir_values.append(0.0)
                result.oos_hit_rates.append(0.0)
                result.degradation.append(1.0)
                result.oos_series.append({"start": "", "end": "", "n_dates": 0, "ic_mean": 0.0})
        except Exception:
            result.oos_ic_means.append(0.0)
            result.oos_ir_values.append(0.0)
            result.oos_hit_rates.append(0.0)
            result.degradation.append(1.0)
            result.oos_series.append({"start": "", "end": "", "n_dates": 0, "ic_mean": 0.0})

    if result.oos_ic_means:
        result.mean_is_ic = float(np.mean(result.is_ic_means))
        result.mean_oos_ic = float(np.mean(result.oos_ic_means))
        result.mean_oos_ir = float(np.mean(result.oos_ir_values))
        result.mean_oos_hit_rate = float(np.mean(result.oos_hit_rates))
        result.mean_degradation = float(np.mean(result.degradation))
        result.oos_consistency = float(np.mean([1 if ic > 0 else 0 for ic in result.oos_ic_means]))

    return result
