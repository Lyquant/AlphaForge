"""Sequential / symmetric factor residualisation."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.factors.engine import orthogonalize as orth


def _frames(periods: int = 3, width: int = 12) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(7)
    index = pd.date_range("2026-01-01", periods=periods)
    columns = [f"s{i}" for i in range(width)]
    base = pd.DataFrame(rng.normal(size=(periods, width)), index=index, columns=columns)
    second = base * 0.8 + pd.DataFrame(
        rng.normal(scale=0.5, size=(periods, width)), index=index, columns=columns
    )
    third = base * 0.4 + second * 0.3 + pd.DataFrame(
        rng.normal(scale=0.4, size=(periods, width)), index=index, columns=columns
    )
    return {"a": base, "b": second, "c": third}


def test_sequential_orthogonalises_in_order():
    frames = _frames()
    result = orth.orthogonalize(frames, "sequential")
    assert result["a"].equals(frames["a"])
    for ts in result["a"].index:
        assert result["a"].loc[ts].corr(result["b"].loc[ts]) == pytest.approx(0.0, abs=1e-9)
        assert result["a"].loc[ts].corr(result["c"].loc[ts]) == pytest.approx(0.0, abs=1e-9)
        assert result["b"].loc[ts].corr(result["c"].loc[ts]) == pytest.approx(0.0, abs=1e-9)


def test_symmetric_removes_exposure_to_every_other_factor():
    frames = _frames()
    result = orth.orthogonalize(frames, "symmetric")
    for ts in result["a"].index:
        # Each residual is orthogonal to every raw factor it was regressed on.
        assert result["a"].loc[ts].corr(frames["b"].loc[ts]) == pytest.approx(0.0, abs=1e-9)
        assert result["a"].loc[ts].corr(frames["c"].loc[ts]) == pytest.approx(0.0, abs=1e-9)
    assert not result["a"].equals(frames["a"])


def test_unknown_method_is_rejected():
    with pytest.raises(ValueError):
        orth.orthogonalize(_frames(), "pca")
