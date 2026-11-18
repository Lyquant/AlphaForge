"""Qlib-compatible factor processors, applied to a date x instrument panel."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

SUPPORTED_PROCESSORS = (
    "cs_zscore",
    "cs_zscore_robust",
    "cs_rank",
    "zscore",
    "robust_zscore",
    "minmax",
    "fillna",
    "cs_fillna",
    "dropna",
    "process_inf",
    "tanh",
)


def _robust_zscore(frame: pd.DataFrame, axis: int = 0) -> pd.DataFrame:
    if axis == 0:
        center = frame.median()
        mad = (frame - center).abs().median()
        scaled = (frame - center) / (mad * 1.4826 + 1e-12)
        return scaled.clip(-3, 3)
    center = frame.median(axis=1)
    mad = frame.sub(center, axis=0).abs().median(axis=1)
    scaled = frame.sub(center, axis=0).div(mad * 1.4826 + 1e-12, axis=0)
    return scaled.clip(-3, 3)


def _zscore(frame: pd.DataFrame, axis: int = 0) -> pd.DataFrame:
    if axis == 0:
        return (frame - frame.mean()) / (frame.std() + 1e-12)
    mean = frame.mean(axis=1)
    std = frame.std(axis=1)
    return frame.sub(mean, axis=0).div(std + 1e-12, axis=0)


def _cs_rank(frame: pd.DataFrame) -> pd.DataFrame:
    return (frame.rank(axis=1, pct=True) - 0.5) * 3.46


def _process_inf(frame: pd.DataFrame) -> pd.DataFrame:
    # pyqlib replaces +/-inf with the cross-sectional mean of finite values and
    # leaves genuine NaNs untouched.
    inf_mask = np.isinf(frame)
    if not bool(inf_mask.to_numpy().any()):
        return frame
    finite_mean = frame.mask(inf_mask).mean(axis=1)
    return frame.mask(inf_mask, finite_mean, axis=0)


def apply_processors(
    frame: pd.DataFrame,
    processors: list[str] | None,
    *,
    strict: bool = False,
) -> pd.DataFrame:
    """Apply processors in order, never mutating the input frame."""
    if not processors:
        return frame
    result = frame
    for name in processors:
        if name not in SUPPORTED_PROCESSORS:
            message = f"unknown processor '{name}'"
            if strict:
                raise ValueError(message)
            logger.warning("Skipping %s", message)
            continue
        if name == "cs_zscore":
            result = _zscore(result, axis=1)
        elif name == "cs_zscore_robust":
            result = _robust_zscore(result, axis=1)
        elif name == "cs_rank":
            result = _cs_rank(result)
        elif name == "zscore":
            result = _zscore(result, axis=0)
        elif name == "robust_zscore":
            result = _robust_zscore(result, axis=0)
        elif name == "minmax":
            lo = result.min()
            hi = result.max()
            span = hi - lo
            constant = span == 0
            out = (result - lo) / span.where(~constant, 1.0)
            if constant.any():
                out.loc[:, constant] = result.loc[:, constant]
            result = out
        elif name == "fillna":
            result = result.fillna(0.0)
        elif name == "cs_fillna":
            row_mean = result.mean(axis=1)
            result = result.apply(lambda col, mean=row_mean: col.fillna(mean))
        elif name == "dropna":
            # Panel rows are dates, so dropping any-NaN rows would erase most
            # of the cross-section. IC alignment already drops NaN pairs.
            logger.warning("dropna is a no-op on a panel; IC ignores NaN pairs")
            continue
        elif name == "process_inf":
            result = _process_inf(result)
        elif name == "tanh":
            result = np.tanh(result - 1.0)
    return result


__all__ = ["SUPPORTED_PROCESSORS", "apply_processors"]
