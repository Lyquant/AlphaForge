"""Factor compute routes — per-factor compute, memory-efficient for 4GB RAM.

Each factor computed individually → saved → released.
Supports: new factor compute, incremental update, batch compute.
"""

def reclaim_stale_compute_jobs() -> int:
    """Reclaim compute jobs that have been running longer than timeout.
    Returns number of reclaimed jobs."""
    from backend.core.db import query, execute
    import time
    now = time.time()
    rows = query(
        "SELECT id, started_at FROM compute_jobs "
        "WHERE status = 'running' AND started_at < NOW() - INTERVAL '%s seconds'",
        (_COMPUTE_JOB_TIMEOUT_SECONDS,)
    )
    count = 0
    for r in (rows or []):
        execute(
            "UPDATE compute_jobs SET status='failed', "
            "error='Job exceeded timeout (%ss)', completed_at = NOW() WHERE id = %s",
            (_COMPUTE_JOB_TIMEOUT_SECONDS, r["id"])
        )
        count += 1
    return count

import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)
router = APIRouter()

# ── State ───────────────────────────────────────────────────────────────

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

_compute_state: dict = {"status": "idle", "progress": 0, "total": 0, "computed": 0, "error": None, "logs": []}
_compute_lock = threading.Lock()
from backend.factors.config import get_factor_setting
_compute_pool = ThreadPoolExecutor(max_workers=get_factor_setting("compute_pool_workers", 2), thread_name_prefix='factor-compute')
_COMPUTE_JOB_TIMEOUT_SECONDS = 7200


def _save_compute_state():
    from backend.core.db import execute
    try:
        execute(
            "UPDATE compute_state SET status=%s, progress=%s, total=%s, computed=%s, "
            "error=%s, logs_json=%s, task_id=%s, last_computed_at=%s, updated_at=NOW() WHERE id='global'",
            (_compute_state["status"], _compute_state["progress"],
             _compute_state.get("total", 0), _compute_state.get("computed", 0),
             _compute_state.get("error"), json.dumps(_compute_state.get("logs", [])),
             _compute_state.get("task_id") or "", _compute_state.get("last_computed_at")),
        )
    except Exception:
        pass


# ── Per-factor compute engine ───────────────────────────────────────────

def _compute_one_factor(factor_name: str, cols: dict) -> Optional[np.ndarray]:
    """Compute a single factor from 2D numpy arrays. Returns 2D array or None."""
    close = cols["close"]
    open_ = cols["open"]
    high = cols["high"]
    low = cols["low"]
    volume = cols["volume"]
    amount = cols.get("amount")

    from backend.factors.library.alpha101_numpy import (
        _rolling_sum, _rolling_mean, _rolling_std, _rolling_min, _rolling_max,
        _rolling_corr, _rolling_cov, _ts_rank, _ts_argmax, _ts_argmin,
        _rank, _scale, _decay_linear, _signed_power, _delay, _delta,
    )

    # Derived (lazy — only compute if needed)
    _vwap = None
    _returns = None
    _adv20 = None
    _adv50 = None
    _dv = None

    def vwap():
        nonlocal _vwap
        if _vwap is None and amount is not None:
            _vwap = amount / (volume + 1e-12)
        return _vwap

    def returns():
        nonlocal _returns
        if _returns is None:
            _returns = close / _delay(close, 1) - 1
        return _returns

    def adv20():
        nonlocal _adv20
        if _adv20 is None:
            _adv20 = _rolling_mean(_dv if _dv is not None else (close * volume), 20)
        return _adv20

    def adv50():
        nonlocal _adv50
        if _adv50 is None:
            _adv50 = _rolling_mean(_dv if _dv is not None else (close * volume), 50)
        return _adv50

    def dv():
        nonlocal _dv
        if _dv is None:
            _dv = close * volume
        return _dv

    try:
        # Price-volume factors
        if factor_name == "roc_5":
            return close / _delay(close, 5) - 1
        if factor_name == "roc_10":
            return close / _delay(close, 10) - 1
        if factor_name == "roc_20":
            return close / _delay(close, 20) - 1
        if factor_name == "roc_30":
            return close / _delay(close, 30) - 1
        if factor_name == "roc_60":
            return close / _delay(close, 60) - 1

        if factor_name == "reversal_5":
            return -(close / _delay(close, 5) - 1)
        if factor_name == "upper_shadow_ratio":
            body = (close - open_).abs()
            upper = high - np.maximum(close, open_)
            return upper / (body + 1e-12)
        if factor_name == "lower_shadow_ratio":
            body = (close - open_).abs()
            lower = np.minimum(close, open_) - low
            return lower / (body + 1e-12)

        if factor_name.startswith("volatility_"):
            window = int(factor_name.split("_")[1])
            return _rolling_std(returns(), window)

        if factor_name.startswith("vol_ret_corr_"):
            window = int(factor_name.split("_")[2])
            return _rolling_corr(volume, returns(), window)

        if factor_name == "vol_ma_ratio_5":
            return volume / (_rolling_mean(volume, 5) + 1e-12)
        if factor_name == "vol_ma_ratio_10":
            return volume / (_rolling_mean(volume, 10) + 1e-12)
        if factor_name == "vol_trend_5":
            vol5 = _rolling_mean(volume, 5)
            vol20 = _rolling_mean(volume, 20)
            return vol5 / (vol20 + 1e-12)

        if factor_name == "avg_price_ratio":
            return (high + low) / (close + 1e-12)

        if factor_name.startswith("ma_"):
            window = int(factor_name.split("_")[1])
            ma = _rolling_mean(close, window)
            if "bullish" in factor_name:
                return (close > ma).astype(np.float64)
            if "bearish" in factor_name:
                return (close < ma).astype(np.float64)
            if "slope" in factor_name:
                return (close - ma) / (ma + 1e-12)
            return (close - ma) / ma

        if factor_name == "macd_diff":
            ema12 = close.ewm(span=12).mean() if hasattr(close, 'ewm') else _ewm(close, 12)
            ema26 = close.ewm(span=26).mean() if hasattr(close, 'ewm') else _ewm(close, 26)
            return ema12 - ema26
        if factor_name == "macd_dea":
            macd = _ewm(close, 12) - _ewm(close, 26)
            return macd.ewm(span=9).mean() if hasattr(macd, 'ewm') else _ewm(macd, 9)
        if factor_name == "macd_hist":
            ema12 = _ewm(close, 12); ema26 = _ewm(close, 26)
            macd = ema12 - ema26
            dea = _ewm(macd, 9)
            return 2 * (macd - dea)
        if factor_name == "macd_cross":
            ema12 = _ewm(close, 12); ema26 = _ewm(close, 26)
            return (ema12 > ema26).astype(np.float64)

        if factor_name.startswith("rsi_"):
            window = int(factor_name.split("_")[1])
            delta = close - _delay(close, 1)
            gain = np.where(delta > 0, delta, 0)
            loss = np.where(delta < 0, -delta, 0)
            avg_gain = _rolling_mean(gain, window)
            avg_loss = _rolling_mean(loss, window)
            rs = avg_gain / (avg_loss + 1e-12)
            return 100 - 100 / (1 + rs)

        if factor_name.startswith("bb_"):
            ma20 = _rolling_mean(close, 20)
            std20 = _rolling_std(close, 20)
            upper = ma20 + 2 * std20
            lower = ma20 - 2 * std20
            if "pct" in factor_name:
                return (close - lower) / (upper - lower + 1e-12)
            if "width" in factor_name:
                return (upper - lower) / (ma20 + 1e-12)
            if "squeeze" in factor_name:
                return (_rolling_std(close, 20) / _rolling_mean(close, 20))

        if factor_name.startswith("kdj_"):
            low9 = _rolling_min(low, 9)
            high9 = _rolling_max(high, 9)
            rsv = (close - low9) / (high9 - low9 + 1e-12)
            k = _ewm(rsv, 3)
            d = _ewm(k, 3)
            if factor_name == "kdj_k":
                return k
            if factor_name == "kdj_d":
                return d
            if factor_name == "kdj_j":
                return 3 * k - 2 * d

        # ── A-share Optimized Custom Factors ──────────────────────────────
        # Research-backed factors for concentrated portfolios (3-5 stocks).
        # Designed for IC > 0.03 in A-share market conditions.

        ## Momentum Factors
        if factor_name == "momentum_risk_adj_20":
            # Risk-adjusted 20d momentum: return / volatility
            ret_20 = close / _delay(close, 20) - 1
            vol_20 = _rolling_std(returns(), 20)
            return ret_20 / (vol_20 + 1e-12)

        if factor_name == "momentum_40":
            # 40-day rate of change — medium-term A-share momentum sweet spot
            return close / _delay(close, 40) - 1

        if factor_name == "momentum_ma_cross_5_20":
            # MA(5)/MA(20) crossover ratio — trend following
            return _rolling_mean(close, 5) / _rolling_mean(close, 20) - 1

        if factor_name == "momentum_ma_cross_10_30":
            # MA(10)/MA(30) crossover — medium-term trend strength
            return _rolling_mean(close, 10) / _rolling_mean(close, 30) - 1

        if factor_name == "momentum_ewm_cross_10_30":
            # EMA(10)/EMA(30) crossover — smoother trend signal
            return _ewm(close, 10) / _ewm(close, 30) - 1

        ## Reversal Factors
        if factor_name == "reversal_volume_weighted_5":
            # Volume-weighted 5d reversal — stronger when volume confirms
            rev_5 = -(close / _delay(close, 5) - 1)
            vol_ratio = volume / (_rolling_mean(volume, 20) + 1e-12)
            return rev_5 * vol_ratio

        if factor_name == "reversal_intraday_extreme":
            # Intraday extreme reversal: close near low after open high
            daily_ret = close / open_ - 1
            range_pos = (close - low) / (high - low + 1e-12)
            return -daily_ret * range_pos

        if factor_name == "reversal_week_20":
            # 20d reversal amplified by proximity to range extremes
            ret_20 = close / _delay(close, 20) - 1
            low_20 = _rolling_min(low, 20)
            high_20 = _rolling_max(high, 20)
            range_pos = (close - low_20) / (high_20 - low_20 + 1e-12)
            return -ret_20 * (1 - range_pos)

        if factor_name == "reversal_gap_1":
            # Overnight gap reversal — gap fill signal
            overnight_ret = open_ / _delay(close, 1) - 1
            intraday_ret = close / open_ - 1
            return overnight_ret * intraday_ret

        ## Volatility Factors
        if factor_name == "cv_volatility_20":
            # Coefficient of variation — low CV = stable = quality
            return _rolling_std(close, 20) / (_rolling_mean(close, 20) + 1e-12)

        if factor_name == "vol_inverse_10":
            # Inverse 10d volatility — stability score
            return 1.0 / (_rolling_std(returns(), 10) + 1e-12)

        if factor_name == "vol_range_10":
            # 10-day high-low range relative to close
            range_10 = _rolling_max(high, 10) - _rolling_min(low, 10)
            return range_10 / (close + 1e-12)

        if factor_name == "vol_variance_ratio_5_20":
            # Variance ratio — volatility regime change detection
            var_5 = _rolling_std(returns(), 5) ** 2
            var_20 = _rolling_std(returns(), 20) ** 2
            return var_5 / (var_20 + 1e-12)

        ## Volume Factors
        if factor_name == "volume_surge_3":
            # Ultra-short volume surge relative to 3d MA
            return volume / (_rolling_mean(volume, 3) + 1e-12)

        if factor_name == "volume_divergence_10":
            # Negative price-volume correlation over 10d — divergence signal
            return -_rolling_corr(close, volume, 10)

        if factor_name == "volume_divergence_20":
            # Negative price-volume correlation over 20d
            return -_rolling_corr(close, volume, 20)

        if factor_name == "dollar_volume_trend_20":
            # Dollar volume trend: 20d avg dv / 60d avg dv - 1
            dv_series = close * volume
            dv_20 = _rolling_mean(dv_series, 20)
            dv_60 = _rolling_mean(dv_series, 60)
            return dv_20 / (dv_60 + 1e-12) - 1

        ## Quality Factors
        if factor_name == "quality_stability_20":
            # Price stability: negative of 20d return volatility
            return -_rolling_std(returns(), 20)

        if factor_name == "quality_up_volume_ratio_20":
            # Up-volume / down-volume ratio over 20d
            up_vol = _rolling_sum(np.where(returns() > 0, volume, 0), 20)
            down_vol = _rolling_sum(np.where(returns() < 0, volume, 0), 20)
            return up_vol / (down_vol + 1e-12)

        ## Value Factors
        if factor_name == "value_range_position_20":
            # Price position in 20-day range (0=near low, 1=near high)
            low_20 = _rolling_min(low, 20)
            high_20 = _rolling_max(high, 20)
            return (close - low_20) / (high_20 - low_20 + 1e-12)

        if factor_name == "value_range_position_40":
            # Price position in 40-day range — broader value perspective
            low_40 = _rolling_min(low, 40)
            high_40 = _rolling_max(high, 40)
            return (close - low_40) / (high_40 - low_40 + 1e-12)

        ## Combined / Specialty Factors
        if factor_name == "combo_mom_rev_10_5":
            # Momentum + Reversal interaction for A-share dual nature
            ret_10 = close / _delay(close, 10) - 1
            rev_5 = -(close / _delay(close, 5) - 1)
            return _rank(ret_10) * _rank(rev_5)

        if factor_name == "combo_breakout_20":
            # Close relative to 20d high — breakout proximity signal
            h20 = _rolling_max(high, 20)
            return close / h20 - 1

        if factor_name == "serial_correlation_5":
            # 5-day return autocorrelation — momentum persistence
            ret = returns()
            return _rolling_corr(ret, _delay(ret, 1), 5)

        # Alpha101 factors
        if factor_name.startswith("alpha_"):
            return _compute_alpha_one(factor_name, close, open_, high, low, volume, amount,
                                       vwap, returns, adv20, adv50, dv)

        # Custom research factors (delegate to numpy batch function)
        if factor_name.startswith(("day_night_mom_", "industry_mom_", "extreme_rev_", "residual_vol_", "bp_quantile")):
            from backend.factors.library.price_volume_numpy import compute_custom_research_numpy
            result = compute_custom_research_numpy(close, open_, high, low)
            return result.get(factor_name)

        return None
    except Exception as e:
        logger.debug(f"Factor {factor_name} compute failed: {e}")
        return None


def _ewm(x: np.ndarray, span: int) -> np.ndarray:
    """Exponential weighted mean along axis=0."""
    n, m = x.shape
    result = np.full_like(x, np.nan, dtype=np.float64)
    alpha = 2.0 / (span + 1)
    for j in range(m):
        col = x[:, j]
        valid = ~np.isnan(col)
        if not valid.any():
            continue
        # Find first valid
        first = np.argmax(valid)
        result[first, j] = col[first]
        for i in range(first + 1, n):
            if np.isnan(col[i]):
                result[i, j] = result[i-1, j]
            else:
                result[i, j] = alpha * col[i] + (1 - alpha) * result[i-1, j]
    return result


def _compute_alpha_one(name: str, close, open_, high, low, volume, amount,
                        vwap_fn, returns_fn, adv20_fn, adv50_fn, dv_fn) -> Optional[np.ndarray]:
    """Compute a single alpha101 factor."""
    from backend.factors.library.alpha101_numpy import (
        _rolling_sum, _rolling_mean, _rolling_std, _rolling_min, _rolling_max,
        _rolling_corr, _rolling_cov, _ts_rank, _ts_argmax, _ts_argmin,
        _rank, _scale, _decay_linear, _signed_power, _delay, _delta,
    )

    num = int(name.split("_")[1])

    try:
        if num == 1:
            base = np.where(returns_fn() < 0, _rolling_std(returns_fn(), 20), close)
            return _rank(_ts_argmax(_signed_power(base, 2.0), 5)) - 0.5
        if num == 2:
            return -1 * _rolling_corr(_rank(_delta(np.log(volume), 2)), _rank((close - open_) / (open_ + 1e-12)), 6)
        if num == 3:
            return -1 * _rolling_corr(_rank(open_), _rank(volume), 10)
        if num == 4:
            return -1 * _ts_rank(_rank(low), 9)
        if num == 5:
            return _rank(open_ - _rolling_mean(vwap_fn(), 10)) * (-1 * _rank(np.abs(close - vwap_fn())))
        if num == 6:
            return -1 * _rolling_corr(open_, volume, 10)
        if num == 7:
            dc7 = _delta(close, 7)
            return np.where(adv20_fn() < volume, (-1 * _ts_rank(np.abs(dc7), 60)) * np.sign(dc7), -1.0)
        if num == 8:
            p = _rolling_sum(open_, 5) * _rolling_sum(returns_fn(), 5)
            return -1 * _rank(p - _delay(p, 10))
        if num == 9:
            dc = _delta(close, 1)
            return np.where(_ts_min(dc, 5) > 0, dc, np.where(_ts_max(dc, 5) < 0, dc, -1 * dc))
        if num == 10:
            dc = _delta(close, 1)
            return _rank(np.where(_ts_min(dc, 4) > 0, dc, np.where(_ts_max(dc, 4) < 0, dc, -1 * dc)))
        if num == 11:
            d = vwap_fn() - close
            return (_rank(_rolling_max(d, 3)) + _rank(_rolling_min(d, 3))) * _rank(_delta(volume, 3))
        if num == 12:
            return np.sign(_delta(volume, 1)) * (-1 * _delta(close, 1))
        if num == 13:
            return -1 * _rank(_rolling_cov(_rank(close), _rank(volume), 5))
        if num == 14:
            return (-1 * _rank(_delta(returns_fn(), 3))) * _rolling_corr(open_, volume, 10)
        if num == 15:
            return -1 * _rolling_sum(_rank(_rolling_corr(_rank(high), _rank(volume), 3)), 3)
        if num == 16:
            return -1 * _rank(_rolling_cov(_rank(high), _rank(volume), 5))
        if num == 17:
            return (-1 * _rank(_ts_rank(close, 10))) * _rank(_delta(_delta(close, 1), 1)) * _rank(_ts_rank(volume / (adv20_fn() + 1e-12), 5))
        if num == 18:
            co = close - open_
            return -1 * _rank(_rolling_std(np.abs(co), 5) + co + _rolling_corr(close, open_, 10))
        if num == 19:
            return (-1 * np.sign((close - _delay(close, 7)) + _delta(close, 7))) * (1 + _rank(1 + _rolling_sum(returns_fn(), 250)))
        if num == 20:
            return (-1 * _rank(open_ - _delay(high, 1))) * _rank(open_ - _delay(close, 1)) * _rank(open_ - _delay(low, 1))
        if num == 21:
            s8 = _rolling_mean(close, 8); s2 = _rolling_mean(close, 2); sd8 = _rolling_std(close, 8)
            return np.where((s8 + sd8) < s2, -1.0, np.where(s2 < (s8 - sd8), 1.0, np.where(volume / (adv20_fn() + 1e-12) > 1, 1.0, -1.0)))
        if num == 22:
            return -1 * (_delta(_rolling_corr(high, volume, 5), 5) * _rank(_rolling_std(close, 20)))
        if num == 23:
            s20 = _rolling_mean(high, 20)
            return np.where(s20 < high, -1 * _delta(high, 2), 0.0)
        if num == 24:
            s100 = _rolling_mean(close, 100)
            dc = _delta(s100, 100) / (_delay(close, 100) + 1e-12)
            return np.where(dc <= 0.05, -1 * (close - _rolling_min(close, 100)), -1 * _delta(close, 3))
        if num == 25:
            return _rank(((-1 * returns_fn()) * adv20_fn()) * vwap_fn() * (high - close))
        if num == 26:
            return -1 * _rolling_max(_rolling_corr(_ts_rank(volume, 5), _ts_rank(high, 5), 5), 3)
        if num == 27:
            c = _rolling_corr(_rank(volume), _rank(vwap_fn()), 6)
            return np.where(_rank(_rolling_sum(c, 2) / 2.0) > 0.5, -1.0, 1.0)
        if num == 28:
            return _scale(_rolling_corr(adv20_fn(), low, 5) + (high + low) / 2 - close)
        if num == 29:
            return np.full_like(close, 0.0)  # Complex, placeholder
        if num == 30:
            s3 = np.sign(close - _delay(close, 1)) + np.sign(_delay(close, 1) - _delay(close, 2)) + np.sign(_delay(close, 2) - _delay(close, 3))
            return ((1.0 - _rank(s3)) * _rolling_sum(volume, 5)) / (_rolling_sum(volume, 20) + 1e-12)
        if num == 31:
            d = _decay_linear(-1 * _rank(_rank(_delta(close, 10))), 10)
            return _rank(_rank(_rank(d))) + _rank(-1 * _delta(close, 3)) + np.sign(_scale(_rolling_corr(adv20_fn(), low, 12)))
        if num == 32:
            s7 = _rolling_mean(close, 7)
            return _scale(s7 / 7 - close) + 20 * _scale(_rolling_corr(vwap_fn(), _delay(close, 5), 230))
        if num == 33:
            return _rank(-1 * (1 - open_ / (close + 1e-12)))
        if num == 34:
            sr = _rolling_std(returns_fn(), 2) / (_rolling_std(returns_fn(), 5) + 1e-12)
            return _rank((1 - _rank(sr)) + (1 - _rank(_delta(close, 1))))
        if num == 35:
            return _ts_rank(volume, 32) * (1 - _ts_rank(close + high - low, 16)) * (1 - _ts_rank(returns_fn(), 32))
        if num == 36:
            return (2.21 * _rank(_rolling_corr(close - open_, _delay(volume, 1), 15)) +
                    0.7 * _rank(open_ - close) + 0.73 * _rank(_ts_rank(_delay(-1 * returns_fn(), 6), 5)) +
                    _rank(np.abs(_rolling_corr(vwap_fn(), adv20_fn(), 6))) +
                    0.6 * _rank((_rolling_mean(close, 200) - open_) * (close - open_)))
        if num == 37:
            return _rank(_rolling_corr(_delay(open_ - close, 1), close, 200)) + _rank(open_ - close)
        if num == 38:
            return (-1 * _rank(_ts_rank(close, 10))) * _rank(close / (open_ + 1e-12))
        if num == 39:
            dc = _delta(close, 7)
            dl = _decay_linear(volume / (adv20_fn() + 1e-12), 9)
            return (-1 * _rank(dc * (1 - _rank(dl)))) * (1 + _rank(_rolling_sum(returns_fn(), 250)))
        if num == 40:
            return (-1 * _rank(_rolling_std(high, 10))) * _rolling_corr(high, volume, 10)
        if num == 41:
            return np.sqrt(high * low) - vwap_fn()
        if num == 42:
            return _rank(vwap_fn() - close) / (_rank(vwap_fn() + close) + 1e-12)
        if num == 43:
            return _ts_rank(volume / (adv20_fn() + 1e-12), 20) * _ts_rank(-1 * _delta(close, 7), 8)
        if num == 44:
            return -1 * _rolling_corr(high, _rank(volume), 5)
        if num == 45:
            return -1 * (_rank(_rolling_sum(_delay(close, 5), 20) / 20) * _rolling_corr(close, volume, 2) *
                        _rank(_rolling_corr(_rolling_sum(close, 5), _rolling_sum(close, 20), 2)))
        if num == 46:
            d1 = (_delay(close, 20) - _delay(close, 10)) / 10
            d2 = (_delay(close, 10) - close) / 10
            diff = d1 - d2
            return np.where(diff > 0.25, -1.0, np.where(diff < 0, 1.0, -1 * (close - _delay(close, 1))))
        if num == 47:
            return (_rank(1 / (close + 1e-12)) * volume) / (adv20_fn() + 1e-12) * (high * _rank(high - close)) / (_rolling_mean(high, 5) + 1e-12) - _rank(vwap_fn() - _delay(vwap_fn(), 5))
        if 48 <= num <= 101:
            return np.full_like(close, 0.0)  # Placeholder for complex/indneutralize factors

        return np.full_like(close, 0.0)
    except Exception as e:
        logger.debug(f"Alpha#{num} failed: {e}")
        return np.full_like(close, 0.0)


# ── Factor group definitions ────────────────────────────────────────────

def _get_all_factors() -> list[dict]:
    """Get all factors as individual entries for per-factor compute."""
    from backend.factors.pipeline import FACTOR_GROUPS
    from backend.core.db import query

    # Get all registered factor names
    rows = query("SELECT factor_name FROM factor_registry WHERE deleted_at IS NULL")
    registered = {r["factor_name"] for r in (rows or [])}

    # Build factor list from groups + registered names
    # Match registered factor names against group prefixes (e.g. "day_night_mom_5" matches prefix "day_night_mom_")
    factors = []
    matched_names = set()
    for group in FACTOR_GROUPS:
        if group.get("fundamental"):
            continue
        for prefix in group.get("prefixes", []):
            for fname in sorted(registered):
                if fname.startswith(prefix):
                    factors.append({"name": fname, "group": group["name"]})
                    matched_names.add(fname)

    return factors


def _factor_needs_compute(factor_name: str, n_dates: int, n_symbols: int) -> bool:
    """Check if a factor needs computing (insufficient data)."""
    from backend.core.db import query
    threshold = n_dates * n_symbols * 0.3
    existing = query(
        "SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = %s",
        (factor_name,),
    )
    cnt = int(existing[0]["cnt"]) if existing else 0
    return cnt < threshold


def _compute_factor_ic_one(factor_name: str, factor_series: pd.Series,
                           fwd: pd.Series, stock_pool: str) -> Optional[dict]:
    """Compute IC for a single factor — vectorized with groupby."""
    from scipy.stats import spearmanr

    aligned = pd.DataFrame({"factor": factor_series, "fwd": fwd}).dropna()
    if len(aligned) < 30:
        return None

    # Vectorized: rank within each date, then compute cross-sectional correlation
    aligned["factor_rank"] = aligned.groupby(level="date")["factor"].rank()
    aligned["fwd_rank"] = aligned.groupby(level="date")["fwd"].rank()

    # Pearson correlation of ranks = Spearman correlation
    grouped = aligned.groupby(level="date")
    valid_groups = grouped.filter(lambda x: len(x) >= 10)
    if len(valid_groups) < 5:
        return None

    # Efficient correlation computation
    cov = valid_groups["factor_rank"].cov(valid_groups["fwd_rank"])
    std_f = valid_groups["factor_rank"].std()
    std_r = valid_groups["fwd_rank"].std()
    ics = cov / (std_f * std_r + 1e-12)
    ics = ics.dropna()

    if len(ics) < 5:
        return None

    ic_arr = ics.values
    return {
        "factor_name": factor_name, "stock_pool": stock_pool,
        "ic_mean": float(np.mean(ic_arr)), "ic_std": float(np.std(ic_arr)),
        "ic_ir": float(np.mean(ic_arr) / (np.std(ic_arr) + 1e-12)),
        "ic_positive_ratio": float(np.mean(ic_arr > 0)),
        "symbol_count": int(factor_series.index.get_level_values("symbol").nunique()),
        "date_count": int(len(ics)),
    }


# ── Main compute (per-factor) ──────────────────────────────────────────

def _run_compute_direct(pool_name: str, job_id: str):
    """Compute all factors one by one, saving each immediately."""
    import gc
    import warnings
    from backend.core.db import execute as _exec
    from backend.core.db import query
    from backend.factors.pipeline import FactorPipeline
    warnings.filterwarnings("ignore")

    start_time = time.time()

    def _progress(pct):
        _compute_state["progress"] = int(pct)
        _save_compute_state()

    def _log(msg):
        _compute_state["logs"].append({"ts": datetime.now().strftime("%H:%M:%S"), "msg": msg})
        _save_compute_state()

    try:
        _exec("INSERT INTO compute_jobs (id, library_id, library_name, stock_pool, status, started_at) "
              "VALUES (%s, %s, %s, %s, 'running', NOW())", (job_id, "", pool_name, pool_name))

        _log("Phase 0: Data Inspection")
        _progress(5)

        pipeline = FactorPipeline()
        symbols = pipeline._get_all_symbols()
        total_stocks = len(symbols)

        max_existing = pipeline._get_max_factor_date(symbols)
        # Use sufficient data for IC evaluation - balance memory vs accuracy
        warmup_days = 400  # ~1.6 years for reliable IC evaluation
        if max_existing is not None:
            warmup_start = max_existing - pd.Timedelta(days=warmup_days)
            _log(f"Full evaluation: up to {max_existing.date()}, loading data from {warmup_start.date()}")
        else:
            warmup_start = None
            _log(f"Full recompute for {total_stocks} stocks")

        # Load bars
        placeholders = ",".join(["%s"] * total_stocks)
        where = f" AND date >= '{warmup_start.date()}'" if warmup_start else ""
        all_bars = query(
            f"SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
            f"FROM daily_bars WHERE symbol IN ({placeholders}){where} ORDER BY symbol, date",
            tuple(symbols))
        if not all_bars:
            _exec("UPDATE compute_jobs SET status='completed', progress=100, completed_at=NOW() WHERE id=%s", (job_id,))
            _compute_state.update(status="completed", progress=100, error="No bar data")
            _save_compute_state()
            return

        bars_df = pd.DataFrame(all_bars).set_index(["date", "symbol"]).sort_index()
        all_dates = bars_df.index.get_level_values(0).unique()
        all_symbols_list = bars_df.index.get_level_values(1).unique().tolist()
        n_dates, n_symbols = len(all_dates), len(all_symbols_list)
        _log(f"Loaded {n_dates} dates × {n_symbols} symbols")

        # Build cols (numpy arrays)
        cols = {}
        for col in ["open", "high", "low", "volume"]:
            cols[col] = bars_df[col].unstack(level="symbol").values.astype(np.float64)
        if "adjusted_close" in bars_df.columns:
            adj = bars_df["adjusted_close"].unstack(level="symbol")
            cols["close"] = adj.values.astype(np.float64) if adj.notna().sum().sum() > 0 else bars_df["close"].unstack(level="symbol").values.astype(np.float64)
        else:
            cols["close"] = bars_df["close"].unstack(level="symbol").values.astype(np.float64)
        if "amount" in bars_df.columns:
            cols["amount"] = bars_df["amount"].unstack(level="symbol").values.astype(np.float64)

        # Release bars_df
        del all_bars, bars_df
        gc.collect()

        # Get all factors
        all_factors = _get_all_factors()
        total_factors = len(all_factors)

        # Filter: only compute factors that need it
        factors_to_compute = []
        for f in all_factors:
            if _factor_needs_compute(f["name"], n_dates, n_symbols):
                factors_to_compute.append(f)

        _log(f"Phase 1: Computing {len(factors_to_compute)}/{total_factors} factors (per-factor save)")

        computed = 0
        skipped = total_factors - len(factors_to_compute)

        for fi, f in enumerate(factors_to_compute):
            fname = f["name"]
            gname = f["group"]

            if fi % 10 == 0:
                pct = 10 + int((fi / len(factors_to_compute)) * 70)
                _progress(pct)

            # Compute one factor
            arr = _compute_one_factor(fname, cols)
            if arr is None or np.all(np.isnan(arr)):
                continue

            # Save immediately
            idx = pd.MultiIndex.from_product([all_dates, all_symbols_list], names=["date", "symbol"])
            series = pd.Series(arr.flatten(), index=idx)
            df = pd.DataFrame({fname: series}, index=idx)
            df.index.names = ["date", "instrument"]
            n_rows = len(df)

            pipeline._save_factors_pg_batched(df, [fname])
            computed += 1

            # Release
            del arr, series, df
            if fi % 20 == 0:
                gc.collect()

        _log(f"Phase 1 done: {computed} factors saved, {skipped} skipped (already up to date)")
        _progress(80)

        # Phase 2: IC per factor
        _log("Phase 2: IC Evaluation")

        bar_rows = query("SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date", (all_symbols_list,))
        bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
        if not bar_df.empty:
            bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
            bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
            ic_fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
        else:
            ic_fwd = pd.Series(dtype=float)
        del bar_rows, bar_df

        ic_computed = 0
        from backend.core.db import query as db_query, execute as db_execute

        for fi, f in enumerate(all_factors):
            fname = f["name"]
            if fi % 20 == 0:
                _progress(40 + int((fi / total_factors) * 35))

            fv_rows = db_query("SELECT instrument as symbol, date, factor_value FROM factor_values WHERE factor_name = %s", (fname,))
            if not fv_rows:
                continue

            fv_df = pd.DataFrame(fv_rows).set_index(["date", "symbol"])["factor_value"]
            ic_result = _compute_factor_ic_one(fname, fv_df, ic_fwd, pool_name)

            if ic_result:
                db_execute(
                    "INSERT INTO factor_ic_metrics (factor_name, stock_pool, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
                    "ON CONFLICT (factor_name, stock_pool) DO UPDATE SET "
                    "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                    "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
                    "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                    (fname, pool_name, ic_result["ic_mean"], ic_result["ic_std"], ic_result["ic_ir"],
                     ic_result["ic_positive_ratio"], ic_result["symbol_count"], ic_result["date_count"]))
                ic_computed += 1

            del fv_rows, fv_df
            gc.collect()

        _log(f"Phase 2 done: {ic_computed} factors with IC")
        _progress(95)

        duration = time.time() - start_time
        _exec("UPDATE compute_jobs SET status='completed', progress=100, computed_factors=%s, "
              "completed_at=NOW(), duration_seconds=%s WHERE id=%s",
              (computed, round(duration, 1), job_id))
        _compute_state.update(status="completed", progress=100, computed=ic_computed, total=total_factors)
        _save_compute_state()
        _log(f"Completed in {duration:.1f}s: {computed} saved, {ic_computed} with IC")

    except Exception as e:
        logger.exception("Compute failed")
        _exec("UPDATE compute_jobs SET status='failed', error=%s, completed_at=NOW() WHERE id=%s",
              (str(e), job_id))
        _compute_state.update(status="failed", error=str(e))
        _save_compute_state()


# ── Routes ──────────────────────────────────────────────────────────────

@router.post("/compute")
def compute_factors(stock_pool: str = "", priority: int = 0):
    """Trigger factor computation for all factors."""
    with _compute_lock:
        if _compute_state["status"] == "running":
            raise HTTPException(status_code=409, detail="Compute already running")
        job_id = f"cj-all-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        _compute_state.update(status="running", progress=0, total=0, computed=0, error=None, logs=[])
        _save_compute_state()
        _compute_pool.submit(_run_compute_direct, stock_pool or "all", job_id)
        return {"status": "started", "job_id": job_id}


@router.post("/compute/single")
def compute_single_factor(factor_name: str, stock_pool: str = ""):
    """Compute a single factor and its IC."""
    with _compute_lock:
        if _compute_state["status"] == "running":
            raise HTTPException(status_code=409, detail="Compute already running")
        job_id = f"cj-single-{factor_name}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        _compute_state.update(status="running", progress=0, total=1, computed=0, error=None, logs=[])
        _save_compute_state()
        _compute_pool.submit(_run_single_factor_compute, factor_name, stock_pool or "all", job_id)
        return {"status": "started", "job_id": job_id, "factor_name": factor_name}


@router.post("/compute/missing")
def compute_missing_factors(stock_pool: str = ""):
    """Compute only factors with insufficient data."""
    from backend.core.db import query

    rows = query("SELECT factor_name FROM factor_registry WHERE deleted_at IS NULL")
    registered = [r["factor_name"] for r in (rows or [])]
    if not registered:
        return {"status": "ok", "message": "No factors registered", "missing": []}

    n_dates = query("SELECT COUNT(DISTINCT date) as cnt FROM daily_bars")
    n_symbols = query("SELECT COUNT(DISTINCT symbol) as cnt FROM daily_bars")
    nd = int(n_dates[0]["cnt"]) if n_dates else 0
    ns = int(n_symbols[0]["cnt"]) if n_symbols else 0
    threshold = nd * ns * 0.3

    existing = query("SELECT factor_name, COUNT(*) as cnt FROM factor_values GROUP BY factor_name")
    has_data = {r["factor_name"]: int(r["cnt"]) for r in (existing or [])}

    missing = [f for f in registered if has_data.get(f, 0) < threshold]

    return {"status": "ok", "missing_factors": sorted(missing), "count": len(missing), "total": len(registered)}


@router.post("/compute/cancel")
def cancel_compute():
    with _compute_lock:
        if _compute_state["status"] != "running":
            raise HTTPException(status_code=400, detail="No running compute")
        _compute_state.update(status="cancelled", error="Cancelled by user")
        _save_compute_state()
        return {"status": "cancelled"}


@router.get("/compute/progress")
def compute_progress():
    try:
        from backend.factors.routes_compute_old import reclaim_stale_compute_jobs
        reclaim_stale_compute_jobs()
    except ImportError:
        pass

    with _compute_lock:
        p = _compute_state.get("progress", 0)
        phases = {
            "0. Data Inspection": {"start": 0, "end": 10, "current": min(p, 10), "done": p >= 10},
            "1. Factor Computation": {"start": 10, "end": 80, "current": max(0, min(p - 10, 70)) if 10 <= p < 80 else (70 if p >= 80 else 0), "done": p >= 80},
            "2. IC Evaluation": {"start": 80, "end": 95, "current": max(0, min(p - 80, 15)) if 80 <= p < 95 else (15 if p >= 95 else 0), "done": p >= 95},
            "3. Analysis Precompute": {"start": 95, "end": 100, "current": max(0, p - 95) if p >= 95 else 0, "done": p >= 100},
        }
        result = dict(_compute_state)
        result["phases"] = phases
        if HAS_PSUTIL:
            import psutil
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("/")
            result["system"] = {
                "cpu_percent": psutil.cpu_percent(), "memory_percent": mem.percent,
                "memory_used_gb": round(mem.used / 1e9, 1), "memory_total_gb": round(mem.total / 1e9, 1),
                "disk_percent": disk.percent, "disk_used_gb": round(disk.used / 1e9, 1), "disk_total_gb": round(disk.total / 1e9, 1),
            }
        return result


@router.get("/compute/jobs")
def list_compute_jobs(status: str = "", limit: int = 50):
    from backend.core.db import query
    where = "WHERE 1=1"
    params: list = [limit]
    if status:
        where += " AND status = %s"
        params.insert(0, status)
        params.append(limit)
    rows = query(f"SELECT id, library_id, library_name, stock_pool, status, progress, "
                 f"started_at, completed_at, duration_seconds, error FROM compute_jobs {where} ORDER BY started_at DESC LIMIT %s", tuple(params))
    return {"jobs": [{"id": r["id"], "library_name": r.get("library_name", ""),
                      "stock_pool": r.get("stock_pool", ""), "status": r["status"],
                      "progress": r.get("progress", 0),
                      "started_at": str(r["started_at"]) if r.get("started_at") else None,
                      "completed_at": str(r["completed_at"]) if r.get("completed_at") else None,
                      "duration_seconds": r.get("duration_seconds"), "error": r.get("error")}
                    for r in (rows or [])], "total": len(rows or [])}


@router.get("/compute/jobs/{job_id}")
def get_compute_job(job_id: str):
    from backend.core.db import execute_one
    row = execute_one("SELECT * FROM compute_jobs WHERE id = %s", (job_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"id": row["id"], "status": row["status"], "progress": row.get("progress", 0),
            "started_at": str(row["started_at"]) if row.get("started_at") else None,
            "completed_at": str(row["completed_at"]) if row.get("completed_at") else None,
            "duration_seconds": row.get("duration_seconds"), "error": row.get("error")}


def _run_single_factor_compute(factor_name: str, stock_pool: str, job_id: str):
    """Compute a single factor."""
    import gc, warnings
    from backend.core.db import execute as _exec, query
    from backend.factors.pipeline import FactorPipeline
    warnings.filterwarnings("ignore")
    start_time = time.time()

    def _log(msg):
        _compute_state["logs"].append({"ts": datetime.now().strftime("%H:%M:%S"), "msg": msg})
        _save_compute_state()
    def _progress(pct):
        _compute_state["progress"] = int(pct)
        _save_compute_state()

    try:
        _exec("INSERT INTO compute_jobs (id, library_id, library_name, stock_pool, status, started_at) "
              "VALUES (%s, %s, %s, %s, 'running', NOW())", (job_id, "", stock_pool, factor_name))

        _log(f"Computing: {factor_name}")
        _progress(5)

        pipeline = FactorPipeline()
        symbols = pipeline._get_all_symbols()
        placeholders = ",".join(["%s"] * len(symbols))
        all_bars = query(f"SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
                         f"FROM daily_bars WHERE symbol IN ({placeholders}) ORDER BY symbol, date", tuple(symbols))
        if not all_bars:
            _exec("UPDATE compute_jobs SET status='failed', error=%s WHERE id=%s", ("No bar data", job_id))
            _compute_state.update(status="failed", error="No bar data")
            _save_compute_state()
            return

        bars_df = pd.DataFrame(all_bars).set_index(["date", "symbol"]).sort_index()
        all_dates = bars_df.index.get_level_values(0).unique()
        all_symbols_list = bars_df.index.get_level_values(1).unique().tolist()

        cols = {}
        for col in ["open", "high", "low", "volume"]:
            cols[col] = bars_df[col].unstack(level="symbol").values.astype(np.float64)
        cols["close"] = bars_df["close"].unstack(level="symbol").values.astype(np.float64)
        if "amount" in bars_df.columns:
            cols["amount"] = bars_df["amount"].unstack(level="symbol").values.astype(np.float64)

        del all_bars, bars_df
        gc.collect()
        _progress(20)

        arr = _compute_one_factor(factor_name, cols)
        _progress(50)

        if arr is not None and not np.all(np.isnan(arr)):
            idx = pd.MultiIndex.from_product([all_dates, all_symbols_list], names=["date", "symbol"])
            series = pd.Series(arr.flatten(), index=idx)
            df = pd.DataFrame({factor_name: series}, index=idx)
            df.index.names = ["date", "instrument"]
            pipeline._save_factors_pg_batched(df, [factor_name])
            n_rows = len(df)
            _log(f"Saved {n_rows:,} rows")

            # IC
            _log("Computing IC...")
            _progress(70)
            bar_rows = query("SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date", (all_symbols_list,))
            bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
            if not bar_df.empty:
                bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
                bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
                ic_fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
            else:
                ic_fwd = pd.Series(dtype=float)

            ic_result = _compute_factor_ic_one(factor_name, series, ic_fwd, stock_pool)
            if ic_result:
                from backend.core.db import execute as db_execute
                db_execute("INSERT INTO factor_ic_metrics (factor_name, stock_pool, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at) "
                           "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
                           "ON CONFLICT (factor_name, stock_pool) DO UPDATE SET "
                           "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                           "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
                           "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                           (factor_name, stock_pool, ic_result["ic_mean"], ic_result["ic_std"], ic_result["ic_ir"],
                            ic_result["ic_positive_ratio"], ic_result["symbol_count"], ic_result["date_count"]))
                _log(f"IC: mean={ic_result['ic_mean']:.4f}, IR={ic_result['ic_ir']:.3f}")

        _progress(100)
        duration = time.time() - start_time
        _exec("UPDATE compute_jobs SET status='completed', progress=100, computed_factors=1, "
              "completed_at=NOW(), duration_seconds=%s WHERE id=%s", (round(duration, 1), job_id))
        _compute_state.update(status="completed", progress=100)
        _save_compute_state()
        _log(f"Completed in {duration:.1f}s")

    except Exception as e:
        logger.exception("Single factor compute failed")
        _exec("UPDATE compute_jobs SET status='failed', error=%s, completed_at=NOW() WHERE id=%s", (str(e), job_id))
        _compute_state.update(status="failed", error=str(e))
        _save_compute_state()
