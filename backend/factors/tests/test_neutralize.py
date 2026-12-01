"""Industry / size residualisation on synthetic panels."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.factors.engine import neutralize
from backend.factors.engine.errors import MarketDataError
from backend.factors.engine.panel import Panel


def _panel(columns: list[str], periods: int = 3) -> Panel:
    index = pd.date_range("2026-01-01", periods=periods)
    close = pd.DataFrame(1.0, index=index, columns=columns)
    return Panel(
        market="cn_a",
        fields={"close": close},
        index=index,
        columns=columns,
        analysis_start=index[0],
        analysis_end=index[-1],
    )


def test_industry_neutralisation_demeans_each_industry(monkeypatch):
    columns = [f"s{i}" for i in range(12)]
    industries = {
        symbol: ("bank", "tech", "energy")[index // 4]
        for index, symbol in enumerate(columns)
    }
    monkeypatch.setattr(
        neutralize, "_industry_map", lambda symbols: {s: industries[s] for s in symbols}
    )
    panel = _panel(columns)
    values = pd.DataFrame(
        {symbol: float(index % 4) for index, symbol in enumerate(columns)},
        index=panel.index,
        columns=columns,
    )

    result = neutralize.neutralize_values(values, panel, "industry")
    for industry in set(industries.values()):
        group = [symbol for symbol in columns if industries[symbol] == industry]
        assert result.loc[panel.index[0], group].mean() == pytest.approx(0.0, abs=1e-9)
    assert not result.equals(values)


def test_size_neutralisation_leaves_no_size_exposure(monkeypatch):
    columns = [f"s{i}" for i in range(12)]
    panel = _panel(columns)
    log_size = pd.Series(np.linspace(1.0, 3.0, len(columns)), index=columns)
    size = pd.DataFrame(
        [np.exp(log_size.to_numpy())] * len(panel.index),
        index=panel.index,
        columns=columns,
    )
    monkeypatch.setattr(neutralize, "_size_panel", lambda _panel: size)
    # A size-driven component plus an idiosyncratic component: the residual must
    # keep the latter and carry no exposure to log size.
    noise = np.array([0.3, -0.2, 0.1, -0.4, 0.2, 0.0, 0.5, -0.1, 0.15, -0.25, 0.05, 0.35])
    base = (2.0 * log_size + noise).to_numpy()
    values = pd.DataFrame(
        [base] * len(panel.index), index=panel.index, columns=columns
    )

    result = neutralize.neutralize_values(values, panel, "size")
    for ts in panel.index:
        correlation = result.loc[ts].corr(log_size)
        assert correlation is not None and abs(correlation) < 1e-8


def test_unknown_mode_is_rejected():
    with pytest.raises(ValueError):
        neutralize.normalize_mode("sector")


def test_industry_neutralisation_is_a_share_only():
    columns = [f"s{i}" for i in range(12)]
    index = pd.date_range("2026-01-01", periods=2)
    panel = Panel(
        market="us",
        fields={"close": pd.DataFrame(1.0, index=index, columns=columns)},
        index=index,
        columns=columns,
        analysis_start=index[0],
        analysis_end=index[-1],
    )
    values = pd.DataFrame(1.0, index=index, columns=columns)
    with pytest.raises(MarketDataError):
        neutralize.neutralize_values(values, panel, "industry")
