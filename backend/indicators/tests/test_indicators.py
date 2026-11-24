"""Tests for the technical-indicator module — catalog shape and indicator math."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.indicators import catalog, compute


@pytest.fixture
def bars() -> pd.DataFrame:
    """A deterministic 120-day OHLCV frame."""
    rng = np.random.default_rng(7)
    n = 120
    close = 10 + np.cumsum(rng.normal(0, 0.2, n))
    close = np.maximum(close, 1.0)
    frame = pd.DataFrame(
        {
            "open": close + rng.normal(0, 0.05, n),
            "high": close + np.abs(rng.normal(0, 0.15, n)),
            "low": close - np.abs(rng.normal(0, 0.15, n)),
            "close": close,
            "volume": rng.integers(1_000, 10_000, n).astype(float),
            "amount": close * 5_000,
        },
        index=pd.date_range("2025-01-01", periods=n, freq="B"),
    )
    return frame


# ── Catalog ───────────────────────────────────────────────────────────


def test_every_indicator_is_implemented_and_well_formed():
    for indicator in catalog.CATALOG:
        assert indicator.key == indicator.key.lower()
        assert indicator.label
        assert indicator.description
        assert indicator.outputs
        assert indicator.category in {c for c, _ in catalog.CATEGORIES}
        assert indicator.panel in (catalog.OVERLAY, catalog.SUBPANEL)
        for param in indicator.params:
            assert param.minimum <= param.default <= param.maximum
        assert indicator.key in compute._COMPUTERS


def test_lookup_by_key():
    assert catalog.get("ma") is not None
    assert catalog.get("nope") is None


def test_resolve_params_clamps_to_range():
    indicator = catalog.get("ma")
    assert indicator is not None
    resolved = compute.resolve_params(indicator, {"window": 5})
    assert resolved["window"] == 5
    clamped = compute.resolve_params(indicator, {"window": 9999})
    assert clamped["window"] == indicator.params[0].maximum
    with pytest.raises(compute.IndicatorError):
        compute.resolve_params(indicator, {"window": "abc"})


def test_unknown_indicator_raises():
    with pytest.raises(compute.IndicatorError):
        compute.compute("does-not-exist", pd.DataFrame())


# ── Math ──────────────────────────────────────────────────────────────


def test_ma_matches_rolling_mean(bars):
    out = compute.compute("ma", bars, {"window": 20})
    expected = bars["close"].rolling(20).mean()
    assert out["ma"].iloc[-1] == pytest.approx(expected.iloc[-1])
    assert out["ma"].iloc[:19].isna().all()


def test_ema_matches_exponential_mean(bars):
    out = compute.compute("ema", bars, {"window": 12})
    expected = bars["close"].ewm(span=12, adjust=False).mean()
    assert out["ema"].iloc[-1] == pytest.approx(expected.iloc[-1])


def test_boll_bands_bracket_the_mean(bars):
    out = compute.compute("boll", bars, {"window": 20, "k": 2})
    upper, middle, lower = out["upper"], out["middle"], out["lower"]
    assert (upper.dropna() >= middle.dropna()).all()
    assert (middle.dropna() >= lower.dropna()).all()
    spread = (upper - lower).dropna()
    assert (spread > 0).all()


def test_macd_relationships(bars):
    out = compute.compute("macd", bars, {"fast": 12, "slow": 26, "signal": 9})
    close = bars["close"]
    dif = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    assert out["dif"].iloc[-1] == pytest.approx(dif.iloc[-1])
    assert out["macd"].iloc[-1] == pytest.approx(2 * (out["dif"].iloc[-1] - out["dea"].iloc[-1]))


def test_rsi_is_bounded_and_follows_wilder_smoothing(bars):
    out = compute.compute("rsi", bars, {"window": 14})
    rsi = out["rsi"].dropna()
    assert not rsi.empty
    assert rsi.between(0, 100).all()

    delta = bars["close"].diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta).clip(lower=0.0).ewm(alpha=1 / 14, adjust=False).mean()
    expected = 100 - 100 / (1 + gain / loss)
    assert rsi.iloc[-1] == pytest.approx(expected.iloc[-1], rel=1e-6)


def test_kdj_relationship(bars):
    out = compute.compute("kdj", bars, {"n": 9, "k_period": 3, "d_period": 3})
    assert out["j"].iloc[-1] == pytest.approx(3 * out["k"].iloc[-1] - 2 * out["d"].iloc[-1])
    assert out["k"].dropna().between(-50, 150).all()


def test_cci_and_wr_ranges(bars):
    cci = compute.compute("cci", bars, {"window": 14})["cci"].dropna()
    assert not cci.empty
    wr = compute.compute("wr", bars, {"window": 14})["wr"].dropna()
    assert wr.between(-100, 0).all()


def test_psy_counts_up_days(bars):
    out = compute.compute("psy", bars, {"window": 12})
    up = (bars["close"].diff() > 0).astype(float)
    expected = up.rolling(12).sum() / 12 * 100
    assert out["psy"].iloc[-1] == pytest.approx(expected.iloc[-1])


def test_obv_accumulates_signed_volume(bars):
    out = compute.compute("obv", bars)
    direction = np.sign(bars["close"].diff().fillna(0.0))
    expected = (direction * bars["volume"].fillna(0.0)).cumsum()
    assert out["obv"].iloc[-1] == pytest.approx(expected.iloc[-1])


def test_atr_is_positive(bars):
    out = compute.compute("atr", bars, {"window": 14})["atr"].dropna()
    assert not out.empty
    assert (out > 0).all()


def test_bias_matches_definition(bars):
    out = compute.compute("bias", bars, {"window": 6})
    ma = bars["close"].rolling(6).mean()
    expected = (bars["close"] - ma) / ma * 100
    assert out["bias"].iloc[-1] == pytest.approx(expected.iloc[-1])


def test_mfi_between_zero_and_hundred(bars):
    out = compute.compute("mfi", bars, {"window": 14})["mfi"].dropna()
    assert not out.empty
    assert out.between(0, 100).all()


def test_empty_frame_returns_empty_series():
    out = compute.compute("ma", pd.DataFrame())
    assert len(out["ma"]) == 0


def _frame_from_close(close: np.ndarray, volume: np.ndarray | None = None) -> pd.DataFrame:
    n = len(close)
    if volume is None:
        volume = np.full(n, 1000.0)
    return pd.DataFrame(
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": volume,
            "amount": close * volume,
        },
        index=pd.date_range("2025-01-01", periods=n, freq="B"),
    )


def test_rsi_is_100_when_there_are_no_losses():
    frame = _frame_from_close(np.arange(10.0, 40.0))
    rsi = compute.compute("rsi", frame, {"window": 14})["rsi"]
    assert not rsi.iloc[1:].isna().any()
    assert rsi.iloc[-1] == pytest.approx(100.0)


def test_mfi_is_100_when_there_is_no_negative_flow():
    frame = _frame_from_close(np.arange(10.0, 40.0))
    mfi = compute.compute("mfi", frame, {"window": 14})["mfi"]
    assert mfi.iloc[-1] == pytest.approx(100.0)


def test_kdj_is_neutral_on_a_flat_series():
    frame = _frame_from_close(np.full(20, 10.0))
    out = compute.compute("kdj", frame, {"n": 9, "k_period": 3, "d_period": 3})
    assert out["k"].iloc[-1] == pytest.approx(50.0)
    assert out["d"].iloc[-1] == pytest.approx(50.0)
    assert out["j"].iloc[-1] == pytest.approx(50.0)


def test_atr_uses_the_classic_wilder_seed():
    n = 14
    close = np.full(30, 10.0)
    frame = pd.DataFrame(
        {
            "open": close,
            "high": np.full(30, 11.0),
            "low": np.full(30, 9.0),
            "close": close,
            "volume": np.full(30, 1000.0),
            "amount": close * 1000.0,
        },
        index=pd.date_range("2025-01-01", periods=30, freq="B"),
    )
    atr = compute.compute("atr", frame, {"window": n})["atr"]
    assert atr.iloc[: n - 1].isna().all()
    assert atr.iloc[n - 1] == pytest.approx(2.0)
    assert atr.iloc[-1] == pytest.approx(2.0)


# ── TradingView library ───────────────────────────────────────────────


def test_tradingview_library_has_every_captured_list():
    from backend.indicators import tradingview

    data = tradingview.catalog()
    assert data["total"] >= 280
    ranked = {entry["key"]: entry for entry in data["lists"]}
    assert len(ranked["top"]["scripts"]) == 50
    assert len(ranked["trending"]["scripts"]) == 50
    assert len(ranked["standard"]["scripts"]) == 143
    assert len(ranked["candlestick"]["scripts"]) == 45

    popular = ranked["top"]["scripts"]
    assert len({script["key"] for script in popular}) == 50
    assert popular[0]["key"].startswith("tv-")
    assert popular[0]["has_source"] is True

    builtin = ranked["standard"]["scripts"][0]
    assert builtin["key"].startswith("tvb-")
    assert builtin["catalog_kind"] == "standard"
    assert builtin["has_source"] is False


def test_tradingview_script_detail_includes_source():
    from backend.indicators import tradingview

    script = tradingview.get("tv-supertrend")
    assert script is not None
    assert "study(" in script["pine_source"]
    assert tradingview.get("does-not-exist") is None

    builtin = tradingview.get("tvb-supertrend")
    assert builtin is not None
    assert builtin["catalog_kind"] == "standard"
    assert builtin["pine_source"] == ""
    assert builtin["ranks"] == {"standard": 118}


# ── TradingView ports ─────────────────────────────────────────────────


def test_tradingview_ports_resolve_to_implementations():
    from backend.indicators import catalog, compute, tradingview_ports

    for port in tradingview_ports.COMMUNITY_PORTS.values():
        assert catalog.get(port) is not None
        assert port in compute._COMPUTERS
    for port in tradingview_ports.BUILTIN_ALIASES.values():
        assert catalog.get(port) is not None
        assert port in compute._COMPUTERS

    assert tradingview_ports.resolve("tv-supertrend", "SuperTrend", "community") == "supertrend"
    assert (
        tradingview_ports.resolve(
            "tvb-relative-strength-index", "Relative strength index", "standard"
        )
        == "rsi"
    )
    assert (
        tradingview_ports.resolve("tv-smart-money-concepts-smc-luxalgo", "SMC", "community") is None
    )
