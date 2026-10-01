"""Factor service helpers — shared utilities used across all factor modules."""
from __future__ import annotations

import logging
import os

from backend.core.db import execute, query

logger = logging.getLogger(__name__)


def current_user() -> str:
    """Return the user identity for factor attribution.

    Resolution order: ALPHAFORGE_USER env var, else USER (POSIX login), else 'unknown'.
    Set ALPHAFORGE_USER in the environment to attribute registrations explicitly.
    """
    return os.environ.get("ALPHAFORGE_USER") or os.environ.get("USER") or "unknown"


SUBMISSION_STATUSES = ("draft", "pending", "approved", "rejected")
EXPECTED_DIRECTIONS = ("higher_is_long", "lower_is_long", "neutral")
REBALANCE_FREQUENCIES = ("daily", "weekly", "monthly")
COMPUTATION_COSTS = ("low", "medium", "high")
LICENSES = ("internal", "research", "third_party")

# ── Factor metadata ─────────────────────────────────────────────────────

_FACTOR_META: dict[str, tuple[str, str]] = {
    "roc_": ("Momentum", "Rate of Change momentum"),
    "reversal_": ("Reversal", "Short-term reversal"),
    "volatility_": ("Volatility", "Realized volatility"),
    "atr_": ("Volatility", "Average True Range"),
    "vol_ma_ratio_": ("Volume", "Volume MA ratio"),
    "vol_trend_": ("Volume", "Volume trend"),
    "obv_slope_": ("Volume", "OBV slope"),
    "vol_ret_corr_": ("Volume", "Volume-return correlation"),
    "avg_price_ratio": ("Volume", "Average price ratio"),
    "vwap_deviation": ("Volume", "VWAP deviation"),
    "ma_": ("Trend", "Moving average ratio/slope"),
    "ma_bullish": ("Trend", "MA bullish alignment"),
    "ma_bearish": ("Trend", "MA bearish alignment"),
    "macd_": ("MACD", "MACD components"),
    "rsi_": ("RSI", "Relative Strength Index"),
    "bb_": ("Bollinger", "Bollinger Band metrics"),
    "kdj_": ("KDJ", "KDJ indicator"),
    "upper_shadow": ("Price Pattern", "Upper shadow ratio"),
    "lower_shadow": ("Price Pattern", "Lower shadow ratio"),
    # A-share Optimized Custom Factors
    "momentum_": ("Momentum", "A-share optimized momentum"),
    "reversal_volume_weighted": ("Reversal", "Volume-weighted reversal"),
    "reversal_intraday": ("Reversal", "Intraday reversal pattern"),
    "reversal_week": ("Reversal", "Weekly reversal amplified"),
    "reversal_gap": ("Reversal", "Overnight gap reversal"),
    "cv_volatility": ("Volatility", "Coefficient of variation"),
    "vol_inverse": ("Volatility", "Inverse volatility (stability)"),
    "vol_range": ("Volatility", "High-low range ratio"),
    "vol_variance_ratio": ("Volatility", "Variance ratio (regime change)"),
    "volume_surge": ("Volume", "Volume surge ratio"),
    "volume_divergence": ("Volume", "Volume-price divergence"),
    "dollar_volume_trend": ("Volume", "Dollar volume trend"),
    "quality_": ("Quality", "Price-based quality"),
    "value_": ("Value", "Price-based value"),
    "combo_": ("Combined", "Combined multi-factor signal"),
    "serial_correlation": ("Momentum", "Return serial correlation"),
    # Fundamental / cross-sectional factors
    "pe_ratio": ("Valuation", "Price-to-earnings ratio"),
    "pb_ratio": ("Valuation", "Price-to-book ratio"),
    "ps_ratio": ("Valuation", "Price-to-sales ratio"),
    "dividend_yield": ("Valuation", "Dividend yield"),
    "inverse_pe": ("Valuation", "Earnings yield (1/PE)"),
    "market_cap": ("Size", "Market capitalization"),
    "ln_market_cap": ("Size", "Log market cap"),
    "market_cap_rank": ("Size", "Market cap percentile rank"),
    "roe": ("Quality", "Return on equity"),
    "roa": ("Quality", "Return on assets"),
    "gross_margin": ("Quality", "Gross profit margin"),
    "net_margin": ("Quality", "Net profit margin"),
    "asset_turnover": ("Quality", "Asset turnover ratio"),
    "revenue_growth": ("Growth", "Year-over-year revenue growth"),
    "net_profit_growth": ("Growth", "Year-over-year net profit growth"),
    "roe_change": ("Growth", "Change in ROE"),
    "debt_to_asset_ratio": ("Leverage", "Debt to asset ratio"),
    "current_ratio": ("Leverage", "Current ratio"),
    "quick_ratio": ("Leverage", "Quick ratio"),
}

_FACTOR_FORMULAS: dict[str, str] = {
    "roc_{w}": "ROC({w}) = (Close_t - Close_t-{w}) / Close_t-{w}",
    "reversal_{w}": "Reversal({w}) = -(Close_t - Close_t-{w}) / Close_t-{w}",
    "volatility_{w}": "Volatility({w}) = StdDev(returns, {w})",
    "atr_{w}": "ATR({w}) = MA(TrueRange, {w}) / Close",
    "vol_ma_ratio_{w}": "VolMA({w}) = Volume / MA(Volume, {w})",
    "vol_trend": "VolTrend = MA(Volume, 20) / MA(Volume, 60)",
    "obv_slope": "OBV Slope = OBV_t - OBV_t-20 / Std(OBV, 20)",
    "vol_ret_corr": "VolRetCorr = Corr(Volume%Δ, Return, {w})",
    "avg_price_ratio": "AvgPrice = (Amount / Volume) / Close",
    "vwap_deviation": "VWAPDev = (Close - VWAP) / VWAP",
    "ma_{w}_ratio": "MA({w}) Ratio = Close / MA(Close, {w}) - 1",
    "ma_slope_{w}": "MA({w}) Slope = (MA_t - MA_t-5) / MA_t-5",
    "ma_bullish": "MA Bullish = MA(5)>MA(10)>MA(20)",
    "ma_bearish": "MA Bearish = MA(5)<MA(10)<MA(20)",
    "macd_dif": "MACD DIF = EMA(12) - EMA(26)",
    "macd_dea": "MACD DEA = EMA(DIF, 9)",
    "macd_hist": "MACD Hist = 2*(DIF - DEA)",
    "macd_cross": "MACD Cross = sign(MACD Hist - MACD Hist_t-1)",
    "rsi_{w}": "RSI({w}) = 100 - 100/(1+RS), RS = AvgGain/AvgLoss",
    "bb_pct_b": "BB %B = (Close - Lower) / (Upper - Lower)",
    "bb_width": "BB Width = (Upper - Lower) / Middle",
    "bb_squeeze": "BB Squeeze = Width < 0.8*MA(Width, 20)",
    "kdj_k": "KDJ K = EMA(RSV, 3)",
    "kdj_d": "KDJ D = EMA(K, 3)",
    "kdj_j": "KDJ J = 3*K - 2*D",
    "upper_shadow_ratio": "UpperShadow = Upper / |Close - Open|",
    "lower_shadow_ratio": "LowerShadow = Lower / |Close - Open|",
}


def _resolve_factor_formula(name: str) -> str:
    """Return the formula for a factor name, or empty string."""
    if name in _FACTOR_FORMULAS:
        return _FACTOR_FORMULAS[name]
    for pattern, formula in _FACTOR_FORMULAS.items():
        if name.startswith(pattern.split("_")[0] + "_"):
            return formula
    return ""


def _infer_category(name: str) -> str:
    """Infer factor category from name."""
    for prefix, (category, _) in _FACTOR_META.items():
        if name.startswith(prefix):
            return category
    if "vol" in name.lower() or "volume" in name.lower():
        return "Volume"
    if "ret" in name.lower() or "roc" in name.lower():
        return "Momentum"
    # Fundamental factor fallback
    for kw, cat in [("pe", "Valuation"), ("pb", "Valuation"), ("ps", "Valuation"),
                     ("dividend", "Valuation"), ("roe", "Quality"), ("roa", "Quality"),
                     ("margin", "Quality"), ("revenue_growth", "Growth"),
                     ("profit_growth", "Growth"), ("debt", "Leverage"),
                     ("current_ratio", "Leverage"), ("market_cap", "Size")]:
        if kw in name.lower():
            return cat
    return "Other"


def _describe_factor(name: str) -> str:
    """Return a short description for a factor name."""
    for prefix, (_, desc) in _FACTOR_META.items():
        if name.startswith(prefix):
            return desc
    return f"Factor: {name}"


def _safe_float(v) -> float:
    """Convert a value to float, returning 0.0 on failure."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _sanitize(obj) -> dict:
    """Recursively convert an object to JSON-serializable format."""
    import numpy as np
    import pandas as pd
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.ndarray,)):
        return obj.tolist()
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if isinstance(obj, pd.Series):
        return _sanitize(obj.to_dict())
    if isinstance(obj, pd.DataFrame):
        return _sanitize(obj.to_dict(orient="records"))
    if isinstance(obj, float):
        if np.isnan(obj) or np.isinf(obj):
            return 0.0
    return obj


def _compute_factor_quality_score(ic_abs: float, ir: float, mono: float, t_stat: float, ic_pos: float) -> float:
    """Compute a 0-100 quality score for a factor."""
    score = 0.0
    score += min(abs(ic_abs) / 0.1, 1.0) * 30
    score += min(abs(ir) / 2.0, 1.0) * 30
    score += min(mono, 1.0) * 15
    score += min(abs(t_stat) / 2.0, 1.0) * 10
    score += min(ic_pos, 1.0) * 15
    return min(score, 100.0)
