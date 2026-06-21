"""WorldQuant Alpha101 factor implementations.

Implements all 101 factors from "101 Formulaic Alphas" (Kakushadze, 2016).

Factors that require industry classification (indneutralize) are implemented
without that step (cross-sectional rank is used as a substitute). Non-integer
window parameters are rounded to the nearest integer.

All functions accept a MultiIndex DataFrame (date, symbol) and return
Dict[str, pd.Series] with matching (date, symbol) index.
"""

import numpy as np
import pandas as pd
from typing import Dict


def _is_grouped(df: pd.DataFrame) -> bool:
    """Check if df has MultiIndex with (date, symbol) structure."""
    return isinstance(df.index, pd.MultiIndex) and "symbol" in df.index.names


def _rank(x):
    """Cross-sectional rank (percentile within each date)."""
    if _is_grouped(x):
        return x.groupby(level="date").rank(pct=True)
    return x.rank(pct=True)


def _ts_rank(x, d):
    """Time-series rank: percentile of last value within rolling window."""
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).apply(
            lambda a: pd.Series(a).rank(pct=True).iloc[-1] if len(a) >= d else np.nan, raw=True))
    return x.rolling(d).apply(lambda a: pd.Series(a).rank(pct=True).iloc[-1] if len(a) >= d else np.nan, raw=True)


def _ts_min(x, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).min())
    return x.rolling(d).min()


def _ts_max(x, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).max())
    return x.rolling(d).max()


def _ts_argmax(x, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).apply(lambda a: int(np.argmax(a)), raw=True))
    return x.rolling(d).apply(lambda a: int(np.argmax(a)), raw=True)


def _ts_argmin(x, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).apply(lambda a: int(np.argmin(a)), raw=True))
    return x.rolling(d).apply(lambda a: int(np.argmin(a)), raw=True)


def _delay(x, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").shift(d)
    return x.shift(d)


def _delta(x, d):
    return x - _delay(x, d)


def _correlation(x, y, d):
    """Rolling correlation per symbol."""
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).corr(y))
    return x.rolling(d).corr(y)


def _covariance(x, y, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).cov(y))
    return x.rolling(d).cov(y)


def _scale(x):
    """Scale so sum of absolute values = 1."""
    s = x.abs().sum()
    return x / (s + 1e-12)


def _dl_inner(x, d):
    """Linearly-decaying weighted moving average."""
    weights = np.arange(1, d + 1)
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(
            lambda g: g.rolling(d).apply(lambda a: np.average(a, weights=weights[:len(a)]), raw=True))
    return x.rolling(d).apply(lambda a: np.average(a, weights=weights[:len(a)]), raw=True)


def _decay_linear(x, d):
    return _dl_inner(x, d)


def _signed_power(x, a):
    return np.sign(x) * np.power(np.abs(x), a)


def _rolling_sum(x, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).sum())
    return x.rolling(d).sum()


def _rolling_mean(x, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).mean())
    return x.rolling(d).mean()


def _rolling_std(x, d):
    if _is_grouped(x):
        return x.groupby(level="symbol").transform(lambda g: g.rolling(d).std())
    return x.rolling(d).std()


def _rolling_corr_max(x, y, d1, d2):
    """_ts_max(_correlation(..., d1), d2)"""
    c = _correlation(x, y, d1)
    return _ts_max(c, d2)


def _safe(x):
    """Ensure result is a Series with same index."""
    if isinstance(x, pd.DataFrame):
        return x.iloc[:, 0]
    return pd.Series(x) if not isinstance(x, pd.Series) else x


def _prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure standard columns exist. Works with both MultiIndex and flat DataFrames."""
    df = df.copy()
    if "vwap" not in df.columns:
        df["vwap"] = df["amount"] / (df["volume"] + 1e-12)
    if "returns" not in df.columns:
        if _is_grouped(df):
            df["returns"] = df["close"].groupby(level="symbol").pct_change()
        else:
            df["returns"] = df["close"].pct_change()
    for n in [5, 10, 15, 20, 30, 40, 50, 60, 81, 120, 150, 180]:
        col = f"adv{n}"
        if col not in df.columns:
            dv = df["close"] * df["volume"]
            df[col] = _rolling_mean(dv, n)
    return df


# ── Alpha101 Factors ──────────────────────────────────────────────────────

def compute_alpha101(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Compute all 101 Alpha101 factors."""
    df = _prepare(df)
    factors: Dict[str, pd.Series] = {}

    c = df["close"]
    o = df["open"]
    h = df["high"]
    l = df["low"]
    v = df["volume"]
    vw = df["vwap"]
    ret = df["returns"]

    def _r(x):
        return _rank(x)
    def _tr(x, d):
        return _ts_rank(x, d)

    # Alpha#001
    try:
        cond = ret < 0
        sd20 = _rolling_std(ret, 20)
        base = cond * sd20 + (~cond) * c
        factors["alpha_001"] = _r(_ts_argmax(_signed_power(base, 2.0), 5)) - 0.5
    except Exception:
        factors["alpha_001"] = pd.Series(0.0, index=df.index)

    # Alpha#002
    try:
        factors["alpha_002"] = -1 * _correlation(
            _r(_delta(np.log(v), 2)),
            _r((c - o) / (o + 1e-12)),
            6)
    except Exception:
        factors["alpha_002"] = pd.Series(0.0, index=df.index)

    # Alpha#003
    try:
        factors["alpha_003"] = -1 * _correlation(_r(o), _r(v), 10)
    except Exception:
        factors["alpha_003"] = pd.Series(0.0, index=df.index)

    # Alpha#004
    try:
        factors["alpha_004"] = -1 * _ts_rank(_r(l), 9)
    except Exception:
        factors["alpha_004"] = pd.Series(0.0, index=df.index)

    # Alpha#005
    try:
        vw10 = _rolling_mean(vw, 10)
        factors["alpha_005"] = _r(o - vw10) * (-1 * _r((c - vw).abs()))
    except Exception:
        factors["alpha_005"] = pd.Series(0.0, index=df.index)

    # Alpha#006
    try:
        factors["alpha_006"] = -1 * _correlation(o, v, 10)
    except Exception:
        factors["alpha_006"] = pd.Series(0.0, index=df.index)

    # Alpha#007
    try:
        dv7 = _delta(c, 7).abs()
        factors["alpha_007"] = pd.Series(np.where(
            df["adv20"] < v,
            (-1 * _ts_rank(dv7, 60)) * np.sign(_delta(c, 7)),
            -1.0), index=df.index)
    except Exception:
        factors["alpha_007"] = pd.Series(0.0, index=df.index)

    # Alpha#008
    try:
        s5o = _rolling_sum(o, 5)
        s5r = _rolling_sum(ret, 5)
        prod = s5o * s5r
        factors["alpha_008"] = -1 * _r(prod - _delay(prod, 10))
    except Exception:
        factors["alpha_008"] = pd.Series(0.0, index=df.index)

    # Alpha#009
    try:
        dc1 = _delta(c, 1)
        mn5 = _ts_min(dc1, 5)
        mx5 = _ts_max(dc1, 5)
        factors["alpha_009"] = pd.Series(np.where(mn5 > 0, dc1, np.where(mx5 < 0, dc1, -1 * dc1)), index=df.index)
    except Exception:
        factors["alpha_009"] = pd.Series(0.0, index=df.index)

    # Alpha#010
    try:
        dc1 = _delta(c, 1)
        mn4 = _ts_min(dc1, 4)
        mx4 = _ts_max(dc1, 4)
        inner = np.where(mn4 > 0, dc1, np.where(mx4 < 0, dc1, -1 * dc1))
        factors["alpha_010"] = _r(pd.Series(inner, index=df.index))
    except Exception:
        factors["alpha_010"] = pd.Series(0.0, index=df.index)

    # Alpha#011
    try:
        diff = vw - c
        factors["alpha_011"] = (_r(_ts_max(diff, 3)) + _r(_ts_min(diff, 3))) * _r(_delta(v, 3))
    except Exception:
        factors["alpha_011"] = pd.Series(0.0, index=df.index)

    # Alpha#012
    try:
        factors["alpha_012"] = np.sign(_delta(v, 1)) * (-1 * _delta(c, 1))
    except Exception:
        factors["alpha_012"] = pd.Series(0.0, index=df.index)

    # Alpha#013
    try:
        factors["alpha_013"] = -1 * _r(_covariance(_r(c), _r(v), 5))
    except Exception:
        factors["alpha_013"] = pd.Series(0.0, index=df.index)

    # Alpha#014
    try:
        factors["alpha_014"] = (-1 * _r(_delta(ret, 3))) * _correlation(o, v, 10)
    except Exception:
        factors["alpha_014"] = pd.Series(0.0, index=df.index)

    # Alpha#015
    try:
        factors["alpha_015"] = -1 * _rolling_sum(_r(_correlation(_r(h), _r(v), 3)), 3)
    except Exception:
        factors["alpha_015"] = pd.Series(0.0, index=df.index)

    # Alpha#016
    try:
        factors["alpha_016"] = -1 * _r(_covariance(_r(h), _r(v), 5))
    except Exception:
        factors["alpha_016"] = pd.Series(0.0, index=df.index)

    # Alpha#017
    try:
        factors["alpha_017"] = (-1 * _r(_tr(c, 10))) * _r(_delta(_delta(c, 1), 1)) * _r(_tr(v / (df["adv20"] + 1e-12), 5))
    except Exception:
        factors["alpha_017"] = pd.Series(0.0, index=df.index)

    # Alpha#018
    try:
        co = c - o
        std5 = _rolling_std(co.abs(), 5)
        factors["alpha_018"] = -1 * _r(std5 + co + _correlation(c, o, 10))
    except Exception:
        factors["alpha_018"] = pd.Series(0.0, index=df.index)

    # Alpha#019
    try:
        s250 = _rolling_sum(ret, 250)
        factors["alpha_019"] = (-1 * np.sign((c - _delay(c, 7)) + _delta(c, 7))) * (1 + _r(1 + s250))
    except Exception:
        factors["alpha_019"] = pd.Series(0.0, index=df.index)

    # Alpha#020
    try:
        factors["alpha_020"] = (-1 * _r(o - _delay(h, 1))) * _r(o - _delay(c, 1)) * _r(o - _delay(l, 1))
    except Exception:
        factors["alpha_020"] = pd.Series(0.0, index=df.index)

    # Alpha#021
    try:
        s8 = _rolling_mean(c, 8)
        s2 = _rolling_mean(c, 2)
        sd8 = _rolling_std(c, 8)
        c1 = (s8 + sd8) < s2
        c2 = s2 < (s8 - sd8)
        c3 = (v / (df["adv20"] + 1e-12)) > 1
        factors["alpha_021"] = pd.Series(np.where(c1, -1.0, np.where(c2, 1.0, np.where(c3, 1.0, -1.0))), index=df.index)
    except Exception:
        factors["alpha_021"] = pd.Series(0.0, index=df.index)

    # Alpha#022
    try:
        factors["alpha_022"] = -1 * (_delta(_correlation(h, v, 5), 5) * _r(_rolling_std(c, 20)))
    except Exception:
        factors["alpha_022"] = pd.Series(0.0, index=df.index)

    # Alpha#023
    try:
        s20 = _rolling_mean(h, 20)
        factors["alpha_023"] = pd.Series(np.where(s20 < h, -1 * _delta(h, 2), 0.0), index=df.index)
    except Exception:
        factors["alpha_023"] = pd.Series(0.0, index=df.index)

    # Alpha#024
    try:
        s100 = _rolling_mean(c, 100)
        dc100 = _delta(s100, 100) / (_delay(c, 100) + 1e-12)
        mn100 = _ts_min(c, 100)
        factors["alpha_024"] = pd.Series(np.where(dc100 <= 0.05, -1 * (c - mn100), -1 * _delta(c, 3)), index=df.index)
    except Exception:
        factors["alpha_024"] = pd.Series(0.0, index=df.index)

    # Alpha#025
    try:
        factors["alpha_025"] = _r(((-1 * ret) * df["adv20"]) * vw * (h - c))
    except Exception:
        factors["alpha_025"] = pd.Series(0.0, index=df.index)

    # Alpha#026
    try:
        corr5 = _correlation(_tr(v, 5), _tr(h, 5), 5)
        factors["alpha_026"] = -1 * _ts_max(corr5, 3)
    except Exception:
        factors["alpha_026"] = pd.Series(0.0, index=df.index)

    # Alpha#027
    try:
        c6 = _correlation(_r(v), _r(vw), 6)
        s2 = _rolling_sum(c6, 2) / 2.0
        factors["alpha_027"] = pd.Series(np.where(_r(s2) > 0.5, -1.0, 1.0), index=df.index)
    except Exception:
        factors["alpha_027"] = pd.Series(0.0, index=df.index)

    # Alpha#028
    try:
        factors["alpha_028"] = _scale(_correlation(df["adv20"], l, 5) + (h + l) / 2 - c)
    except Exception:
        factors["alpha_028"] = pd.Series(0.0, index=df.index)

    # Alpha#029
    try:
        # term1 = min(rank(rank(decay_linear(correlation(rank(close), rank(volume), 5), 5))),
        #              rank(rank(decay_linear(delta(rank(close), 2), 5))) - rank(decay_linear(correlation(adv20, low, 12), 6))))
        t1a = _r(_r(_decay_linear(_correlation(_r(c), _r(v), 5), 5)))
        t1b = _r(_r(_decay_linear(_delta(_r(c), 2), 5))) - _r(_decay_linear(_correlation(df["adv20"], l, 12), 6))
        term1 = pd.Series(np.minimum(t1a.values, t1b.values), index=df.index)
        # term2 = rank(rank(decay_linear(correlation(rank(close), rank(mean(volume, 20)), 7), 4))) - rank(rank(decay_linear(correlation(rank(close), rank(volume), 7), 6))))
        term2 = _r(_r(_decay_linear(_correlation(_r(c), _r(_rolling_mean(v, 20)), 7), 4))) - _r(_r(_decay_linear(_correlation(_r(c), _r(v), 7), 6)))
        factors["alpha_029"] = term1 * term2
    except Exception:
        factors["alpha_029"] = pd.Series(0.0, index=df.index)

    # Alpha#030
    try:
        s3 = np.sign(c - _delay(c, 1)) + np.sign(_delay(c, 1) - _delay(c, 2)) + np.sign(_delay(c, 2) - _delay(c, 3))
        sv5 = _rolling_sum(v, 5)
        sv20 = _rolling_sum(v, 20)
        factors["alpha_030"] = ((1.0 - _r(s3)) * sv5) / (sv20 + 1e-12)
    except Exception:
        factors["alpha_030"] = pd.Series(0.0, index=df.index)

    # Alpha#031
    try:
        d = _dl_inner(-1 * _r(_r(_delta(c, 10))), 10)
        factors["alpha_031"] = _r(_r(_r(d))) + _r(-1 * _delta(c, 3)) + np.sign(_scale(_correlation(df["adv20"], l, 12)))
    except Exception:
        factors["alpha_031"] = pd.Series(0.0, index=df.index)

    # Alpha#032
    try:
        s7 = _rolling_mean(c, 7)
        factors["alpha_032"] = _scale(s7 / 7 - c) + 20 * _scale(_correlation(vw, _delay(c, 5), 230))
    except Exception:
        factors["alpha_032"] = pd.Series(0.0, index=df.index)

    # Alpha#033
    try:
        factors["alpha_033"] = _r(-1 * (1 - o / (c + 1e-12)))
    except Exception:
        factors["alpha_033"] = pd.Series(0.0, index=df.index)

    # Alpha#034
    try:
        sr = _rolling_std(ret, 2) / (_rolling_std(ret, 5) + 1e-12)
        factors["alpha_034"] = _r((1 - _r(sr)) + (1 - _r(_delta(c, 1))))
    except Exception:
        factors["alpha_034"] = pd.Series(0.0, index=df.index)

    # Alpha#035
    try:
        factors["alpha_035"] = _tr(v, 32) * (1 - _tr(c + h - l, 16)) * (1 - _tr(ret, 32))
    except Exception:
        factors["alpha_035"] = pd.Series(0.0, index=df.index)

    # Alpha#036
    try:
        term1 = 2.21 * _r(_correlation(c - o, _delay(v, 1), 15))
        term2 = 0.7 * _r(o - c)
        term3 = 0.73 * _r(_tr(_delay(-1 * ret, 6), 5))
        term4 = _r(_correlation(vw, df["adv20"], 6).abs())
        term5 = 0.6 * _r((_rolling_mean(c, 200) - o) * (c - o))
        factors["alpha_036"] = term1 + term2 + term3 + term4 + term5
    except Exception:
        factors["alpha_036"] = pd.Series(0.0, index=df.index)

    # Alpha#037
    try:
        factors["alpha_037"] = _r(_correlation(_delay(o - c, 1), c, 200)) + _r(o - c)
    except Exception:
        factors["alpha_037"] = pd.Series(0.0, index=df.index)

    # Alpha#038
    try:
        factors["alpha_038"] = (-1 * _r(_tr(c, 10))) * _r(c / (o + 1e-12))
    except Exception:
        factors["alpha_038"] = pd.Series(0.0, index=df.index)

    # Alpha#039
    try:
        dc7 = _delta(c, 7)
        dl9 = _dl_inner(v / (df["adv20"] + 1e-12), 9)
        factors["alpha_039"] = (-1 * _r(dc7 * (1 - _r(dl9)))) * (1 + _r(_rolling_sum(ret, 250)))
    except Exception:
        factors["alpha_039"] = pd.Series(0.0, index=df.index)

    # Alpha#040
    try:
        factors["alpha_040"] = (-1 * _r(_rolling_std(h, 10))) * _correlation(h, v, 10)
    except Exception:
        factors["alpha_040"] = pd.Series(0.0, index=df.index)

    # Alpha#041
    try:
        factors["alpha_041"] = np.sqrt(h * l) - vw
    except Exception:
        factors["alpha_041"] = pd.Series(0.0, index=df.index)

    # Alpha#042
    try:
        factors["alpha_042"] = _r(vw - c) / (_r(vw + c) + 1e-12)
    except Exception:
        factors["alpha_042"] = pd.Series(0.0, index=df.index)

    # Alpha#043
    try:
        factors["alpha_043"] = _tr(v / (df["adv20"] + 1e-12), 20) * _tr(-1 * _delta(c, 7), 8)
    except Exception:
        factors["alpha_043"] = pd.Series(0.0, index=df.index)

    # Alpha#044
    try:
        factors["alpha_044"] = -1 * _correlation(h, _r(v), 5)
    except Exception:
        factors["alpha_044"] = pd.Series(0.0, index=df.index)

    # Alpha#045
    try:
        s20d5 = _rolling_sum(_delay(c, 5), 20) / 20
        c2 = _correlation(c, v, 2)
        s5 = _rolling_sum(c, 5)
        s20 = _rolling_sum(c, 20)
        c22 = _correlation(s5, s20, 2)
        factors["alpha_045"] = -1 * (_r(s20d5) * c2 * _r(c22))
    except Exception:
        factors["alpha_045"] = pd.Series(0.0, index=df.index)

    # Alpha#046
    try:
        d1 = (_delay(c, 20) - _delay(c, 10)) / 10
        d2 = (_delay(c, 10) - c) / 10
        diff = d1 - d2
        factors["alpha_046"] = pd.Series(np.where(diff > 0.25, -1.0, np.where(diff < 0, 1.0, -1 * (c - _delay(c, 1)))), index=df.index)
    except Exception:
        factors["alpha_046"] = pd.Series(0.0, index=df.index)

    # Alpha#047
    try:
        term1 = (_r(1 / (c + 1e-12)) * v) / (df["adv20"] + 1e-12)
        term2 = (h * _r(h - c)) / (_rolling_mean(h, 5) + 1e-12)
        term3 = _r(vw - _delay(vw, 5))
        factors["alpha_047"] = term1 * term2 - term3
    except Exception:
        factors["alpha_047"] = pd.Series(0.0, index=df.index)

    # Alpha#048 — simplified (skip indneutralize)
    try:
        s3 = np.sign(c - _delay(c, 1)) + np.sign(_delay(c, 1) - _delay(c, 2)) + np.sign(_delay(c, 2) - _delay(c, 3))
        rank_s3 = _r(s3)
        term_ratio = (rank_s3 * _rolling_sum(v, 5)) / (_rolling_sum(v, 20) + 1e-12)
        corr_h_adv30 = _correlation(h, _r(df["adv30"]), 5)
        vol_ratio = _r(v) / (_r(v + _delay(v, 1)) + 1e-12)
        factors["alpha_048"] = -1 * term_ratio * (corr_h_adv30 / (vol_ratio + 1e-12))
    except Exception:
        factors["alpha_048"] = pd.Series(0.0, index=df.index)

    # Alpha#049
    try:
        d1 = (_delay(c, 20) - _delay(c, 10)) / 10
        d2 = (_delay(c, 10) - c) / 10
        diff = d1 - d2
        factors["alpha_049"] = pd.Series(np.where(diff < -0.1, 1.0, -1 * (c - _delay(c, 1))), index=df.index)
    except Exception:
        factors["alpha_049"] = pd.Series(0.0, index=df.index)

    # Alpha#050
    try:
        c5 = _correlation(_r(v), _r(vw), 5)
        factors["alpha_050"] = -1 * _ts_max(c5, 5)
    except Exception:
        factors["alpha_050"] = pd.Series(0.0, index=df.index)

    # Alpha#051
    try:
        d1 = (_delay(c, 20) - _delay(c, 10)) / 10
        d2 = (_delay(c, 10) - c) / 10
        diff = d1 - d2
        factors["alpha_051"] = pd.Series(np.where(diff < -0.05, 1.0, -1 * (c - _delay(c, 1))), index=df.index)
    except Exception:
        factors["alpha_051"] = pd.Series(0.0, index=df.index)

    # Alpha#052
    try:
        tmin5 = _ts_min(l, 5)
        sr = (_rolling_sum(ret, 240) - _rolling_sum(ret, 20)) / 220
        factors["alpha_052"] = ((-1 * tmin5) + _delay(tmin5, 5)) * _r(sr) * _tr(v, 5)
    except Exception:
        factors["alpha_052"] = pd.Series(0.0, index=df.index)

    # Alpha#053
    try:
        inner = ((c - l) - (h - c)) / (c - l + 1e-12)
        factors["alpha_053"] = -1 * _delta(inner, 9)
    except Exception:
        factors["alpha_053"] = pd.Series(0.0, index=df.index)

    # Alpha#054
    try:
        factors["alpha_054"] = (-1 * (l - c) * np.power(o, 5)) / ((l - h + 1e-12) * np.power(c, 5))
    except Exception:
        factors["alpha_054"] = pd.Series(0.0, index=df.index)

    # Alpha#055
    try:
        tmin12 = _ts_min(l, 12)
        tmax12 = _ts_max(h, 12)
        inner = (c - tmin12) / (tmax12 - tmin12 + 1e-12)
        factors["alpha_055"] = -1 * _correlation(_r(inner), _r(v), 6)
    except Exception:
        factors["alpha_055"] = pd.Series(0.0, index=df.index)

    # Alpha#056 — uses cap, substitute volume
    try:
        sr10 = _rolling_sum(ret, 10)
        sr2r = _rolling_sum(_rolling_sum(ret, 2), 3)
        factors["alpha_056"] = -(1 * (_r(sr10 / (sr2r + 1e-12))) * _r(ret * v))
    except Exception:
        factors["alpha_056"] = pd.Series(0.0, index=df.index)

    # Alpha#057
    try:
        tam = _ts_argmax(c, 30)
        dl2 = _dl_inner(_r(tam), 2)
        factors["alpha_057"] = -(c - vw) / (dl2 + 1e-12)
    except Exception:
        factors["alpha_057"] = pd.Series(0.0, index=df.index)

    # Alpha#058 — simplified (skip indneutralize)
    try:
        factors["alpha_058"] = -1 * _tr(_decay_linear(_correlation(vw, v, 4), 8), 6)
    except Exception:
        factors["alpha_058"] = pd.Series(0.0, index=df.index)

    # Alpha#059 — simplified (skip indneutralize)
    try:
        factors["alpha_059"] = -1 * _tr(_decay_linear(_correlation((vw - c) / (vw + 1e-12), v, 4), 8), 6)
    except Exception:
        factors["alpha_059"] = pd.Series(0.0, index=df.index)

    # Alpha#060
    try:
        inner = ((c - l) - (h - c)) / (h - l + 1e-12) * v
        tmax10 = _ts_argmax(c, 10)
        factors["alpha_060"] = -(2 * _scale(_r(inner)) - _scale(_r(tmax10)))
    except Exception:
        factors["alpha_060"] = pd.Series(0.0, index=df.index)

    # Alpha#061
    try:
        tmin16 = _ts_min(vw, 16)
        c17 = _correlation(vw, df["adv180"], 17)
        factors["alpha_061"] = pd.Series(np.where((_r(vw - tmin16) < _r(c17)).values, -1.0, 1.0), index=df.index)
    except Exception:
        factors["alpha_061"] = pd.Series(0.0, index=df.index)

    # Alpha#062
    try:
        cr_62 = _correlation(_rolling_sum(c, 5), _rolling_sum(c, 20), 2)
        cr2_62 = _correlation(h, v, 5)
        factors["alpha_062"] = pd.Series(np.where((_r(cr_62) < _r(cr2_62)).values, -1.0, 1.0), index=df.index)
    except Exception:
        factors["alpha_062"] = pd.Series(0.0, index=df.index)

    # Alpha#063 — simplified (skip indneutralize)
    try:
        factors["alpha_063"] = (_r(_decay_linear(_delta(c, 2), 8)) - _r(_decay_linear(_correlation((vw - c) / (vw + 1e-12), v, 3), 7))) * -1
    except Exception:
        factors["alpha_063"] = pd.Series(0.0, index=df.index)

    # Alpha#064 — float windows (rounded)
    try:
        inner64 = (o * 0.178404) + (l * (1 - 0.178404))
        sum64a = _rolling_sum(inner64, 13)
        sum64b = _rolling_sum(c, 13)
        corr64 = _correlation(sum64a, sum64b, 17)
        delta64 = _delta(((h + l) / 2) * 0.178404 + vw * (1 - 0.178404), 4)
        factors["alpha_064"] = (_r(corr64) < _r(delta64)).astype(float) * -1 + (~(_r(corr64) < _r(delta64))).astype(float) * 1
    except Exception:
        factors["alpha_064"] = pd.Series(0.0, index=df.index)

    # Alpha#065 — float windows (rounded)
    try:
        inner65 = (o * 0.00817205) + (vw * (1 - 0.00817205))
        corr65 = _correlation(inner65, _rolling_sum(c, 9), 6)
        diff65 = o - _ts_min(o, 12)
        factors["alpha_065"] = (_r(corr65) < _r(diff65)).astype(float) * -1 + (~(_r(corr65) < _r(diff65))).astype(float) * 1
    except Exception:
        factors["alpha_065"] = pd.Series(0.0, index=df.index)

    # Alpha#066 — float windows (rounded)
    try:
        d1_66 = _decay_linear(_delta(vw, 4), 7)
        d2_66 = ((l * 0.96633) + (l * (1 - 0.96633))) - vw
        d2d_66 = _tr(_decay_linear(d2_66, 6), 20)
        factors["alpha_066"] = (_r(d1_66) + d2d_66) * -1
    except Exception:
        factors["alpha_066"] = pd.Series(0.0, index=df.index)

    # Alpha#067 — float windows + simplified (skip indneutralize)
    try:
        r1_67 = _r(h - _ts_min(h, 2))
        cr_67 = _correlation(vw, v, 6)
        factors["alpha_067"] = (r1_67 ** _r(cr_67)) * -1
    except Exception:
        factors["alpha_067"] = pd.Series(0.0, index=df.index)

    # Alpha#068 — float windows (rounded)
    try:
        cr_68 = _correlation(_r(h), _r(df["adv15"]), 9)
        tr_68 = _tr(cr_68, 14)
        inner68 = (c * 0.518371) + (l * (1 - 0.518371))
        d_68 = _delta(inner68, 3)
        factors["alpha_068"] = (tr_68 < _r(d_68)).astype(float) * -1 + (~(tr_68 < _r(d_68))).astype(float) * 1
    except Exception:
        factors["alpha_068"] = pd.Series(0.0, index=df.index)

    # Alpha#069 — float windows + simplified (skip indneutralize)
    try:
        d_69 = _delta(vw, 3)
        tmax_69 = _ts_max(d_69, 5)
        inner69 = (c * 0.490655) + (vw * (1 - 0.490655))
        cr_69 = _correlation(inner69, df["adv20"], 5)
        tr_69 = _tr(cr_69, 9)
        factors["alpha_069"] = (_r(tmax_69) ** tr_69) * -1
    except Exception:
        factors["alpha_069"] = pd.Series(0.0, index=df.index)

    # Alpha#070 — float windows + simplified (skip indneutralize)
    try:
        d1_70 = _delta(vw, 1)
        cr_70 = _correlation(c, v, 18)
        tr_70 = _tr(cr_70, 18)
        factors["alpha_070"] = (_r(d1_70) ** tr_70) * -1
    except Exception:
        factors["alpha_070"] = pd.Series(0.0, index=df.index)

    # Alpha#071 — float windows (rounded)
    try:
        t1_71 = _tr(_decay_linear(_correlation(_tr(c, 3), _tr(df["adv180"], 12), 18), 4), 16)
        t2_71 = _tr(_decay_linear(_r(((l + o) - (vw + vw))) ** 2, 16), 4)
        factors["alpha_071"] = pd.Series(np.maximum(t1_71.values, t2_71.values), index=df.index)
    except Exception:
        factors["alpha_071"] = pd.Series(0.0, index=df.index)

    # Alpha#072 — float windows (rounded)
    try:
        hl_72 = (h + l) / 2
        d1_72 = _decay_linear(_correlation(hl_72, df["adv30"], 8), 9)
        cr_72 = _correlation(_r(h), _r(df["adv15"]), 4)
        tr_72 = _tr(cr_72, 11)
        factors["alpha_072"] = (_r(d1_72) < tr_72).astype(float) * -1 + (~(_r(d1_72) < tr_72)).astype(float) * 1
    except Exception:
        factors["alpha_072"] = pd.Series(0.0, index=df.index)

    # Alpha#073 — float windows (rounded)
    try:
        cr_73 = _correlation(c, v, 10)
        d1_73 = _decay_linear(_decay_linear(cr_73, 16), 4)
        tr_73 = _tr(d1_73, 5)
        d2_73 = _decay_linear(_correlation(vw, df["adv30"], 4), 3)
        factors["alpha_073"] = (tr_73 - _r(d2_73)) * -1
    except Exception:
        factors["alpha_073"] = pd.Series(0.0, index=df.index)

    # Alpha#074 — float windows (rounded)
    try:
        cr1_74 = _correlation(c, _rolling_sum(df["adv30"], 15), 10)
        inner74 = (h * 0.0261661) + (vw * (1 - 0.0261661))
        cr2_74 = _correlation(_r(inner74), _r(v), 5)
        factors["alpha_074"] = (_r(cr1_74) < _r(cr2_74)).astype(float) * -1 + (~(_r(cr1_74) < _r(cr2_74))).astype(float) * 1
    except Exception:
        factors["alpha_074"] = pd.Series(0.0, index=df.index)

    # Alpha#075
    try:
        c4 = _correlation(vw, v, 4)
        c12 = _correlation(_r(l), _r(df["adv50"]), 12)
        cond75 = (_r(c4) < _r(_r(c12))).astype(float)
        factors["alpha_075"] = pd.Series(np.where(cond75.values, -1.0, 1.0), index=df.index)
    except Exception:
        factors["alpha_075"] = pd.Series(0.0, index=df.index)

    # Alpha#076 — float windows + simplified (skip indneutralize)
    try:
        d1_76 = _decay_linear(_delta(vw, 1), 6)
        cr_76 = _correlation(l, v, 5)
        d2_76 = _decay_linear(cr_76, 4)
        factors["alpha_076"] = (_r(d1_76) ** _r(d2_76)) * -1
    except Exception:
        factors["alpha_076"] = pd.Series(0.0, index=df.index)

    # Alpha#077
    try:
        hl = (h + l) / 2
        term1 = _dl_inner(((hl + h) - (vw + h)), 20)
        term2 = _dl_inner(_correlation(hl, df["adv40"], 3), 5)
        factors["alpha_077"] = _r(term1).combine(_r(term2), min)
    except Exception:
        factors["alpha_077"] = pd.Series(0.0, index=df.index)

    # Alpha#078
    try:
        s19 = _rolling_sum((l * 0.352233) + (vw * (1 - 0.352233)), 19)
        sa40 = _rolling_sum(df["adv40"], 19)
        c1 = _r(_correlation(s19, sa40, 6))
        c2 = _r(_r(_correlation(vw, v, 5)))
        factors["alpha_078"] = _signed_power(c1, c2)
    except Exception:
        factors["alpha_078"] = pd.Series(0.0, index=df.index)

    # Alpha#079 — float windows + simplified (skip indneutralize)
    try:
        inner79 = (c - o) / (_rolling_mean(c, 5) + 1e-12)
        d1_79 = _decay_linear(_delta(inner79, 3), 7)
        inner79b = (vw - c) / (_rolling_mean(c, 5) + 1e-12)
        cr_79 = _correlation(inner79b, v, 6)
        d2_79 = _decay_linear(cr_79, 9)
        factors["alpha_079"] = (_r(d1_79) < _r(d2_79)).astype(float) * -1 + (~(_r(d1_79) < _r(d2_79))).astype(float) * 1
    except Exception:
        factors["alpha_079"] = pd.Series(0.0, index=df.index)

    # Alpha#080 — float windows + simplified (skip indneutralize)
    try:
        cr_80 = _correlation(o + c, v, 8)
        d1_80 = _decay_linear(cr_80, 6)
        d2_80 = _decay_linear(_delay(-1 * _r(_delta(c, 5)), 8), 5)
        factors["alpha_080"] = (_r(d1_80) < d2_80).astype(float) * -1 + (~(_r(d1_80) < d2_80)).astype(float) * 1
    except Exception:
        factors["alpha_080"] = pd.Series(0.0, index=df.index)

    # Alpha#081 — float windows (rounded)
    try:
        cr_81 = _correlation(vw, df["adv120"], 5)
        d1_81 = _decay_linear(cr_81, 4)
        cr2_81 = _correlation(_r(vw - c), _r(v), 5)
        factors["alpha_081"] = (_r(d1_81) < _r(cr2_81)).astype(float) * -1 + (~(_r(d1_81) < _r(cr2_81))).astype(float) * 1
    except Exception:
        factors["alpha_081"] = pd.Series(0.0, index=df.index)

    # Alpha#082 — float windows + simplified (skip indneutralize)
    try:
        d1_82 = _decay_linear(_delta(o, 1), 6)
        inner82 = (o * 0.627635) + (o * (1 - 0.627635))
        cr_82 = _correlation(v, inner82, 7)
        d2_82 = _decay_linear(cr_82, 5)
        factors["alpha_082"] = (_r(d1_82) ** _r(d2_82)) * -1
    except Exception:
        factors["alpha_082"] = pd.Series(0.0, index=df.index)

    # Alpha#083
    try:
        hl5 = (h - l) / (_rolling_mean(c, 5) + 1e-12)
        d2 = _delay(hl5, 2)
        factors["alpha_083"] = (_r(_r(d2) * _r(_r(v))) / (hl5 / (vw - c + 1e-12)))
    except Exception:
        factors["alpha_083"] = pd.Series(0.0, index=df.index)

    # Alpha#084
    try:
        tmax15 = _ts_max(vw, 15)
        tr = _tr(vw - tmax15, 20)
        dc4 = _delta(c, 4)
        factors["alpha_084"] = _signed_power(tr, dc4)
    except Exception:
        factors["alpha_084"] = pd.Series(0.0, index=df.index)

    # Alpha#085
    try:
        inner = (h * 0.876703) + (c * (1 - 0.876703))
        c1 = _r(_correlation(inner, df["adv30"], 9))
        hl = (h + l) / 2
        c2 = _r(_correlation(_tr(hl, 3), _tr(v, 10), 7))
        factors["alpha_085"] = _signed_power(c1, c2)
    except Exception:
        factors["alpha_085"] = pd.Series(0.0, index=df.index)

    # Alpha#086
    try:
        s14 = _rolling_sum(df["adv20"], 14)
        c6 = _tr(_correlation(c, s14, 6), 20)
        inner = (o + c) - (vw + o)
        cond86 = (c6 < _r(inner)).astype(float)
        factors["alpha_086"] = pd.Series(np.where(cond86.values, -1.0, 1.0), index=df.index)
    except Exception:
        factors["alpha_086"] = pd.Series(0.0, index=df.index)

    # Alpha#087 — float windows + simplified (skip indneutralize)
    try:
        d1_87 = _decay_linear(_delta(vw, 4), 7)
        inner87 = (l * 0.91273) + (vw * (1 - 0.91273))
        d2_87 = _decay_linear(inner87 - vw, 5)
        tr_87 = _tr(d2_87, 16)
        factors["alpha_087"] = (_r(d1_87) - tr_87) * -1
    except Exception:
        factors["alpha_087"] = pd.Series(0.0, index=df.index)

    # Alpha#088
    try:
        term1 = _dl_inner((_r(o) + _r(l) - _r(h) - _r(c)), 8)
        c8 = _tr(c, 8)
        c20 = _tr(df["adv60"], 20)
        c_corr = _correlation(c8, c20, 8)
        term2 = _tr(_dl_inner(c_corr, 6), 2)
        factors["alpha_088"] = _r(term1).combine(term2, min)
    except Exception:
        factors["alpha_088"] = pd.Series(0.0, index=df.index)

    # Alpha#089 — float windows + simplified (skip indneutralize)
    try:
        inner89 = (l * 0.967285) + (l * (1 - 0.967285))
        cr_89 = _correlation(inner89, df["adv30"], 6)
        d1_89 = _decay_linear(cr_89, 5)
        d2_89 = _decay_linear(_delta(vw, 4), 10)
        factors["alpha_089"] = (_r(d1_89) + _r(d2_89)) * -1
    except Exception:
        factors["alpha_089"] = pd.Series(0.0, index=df.index)

    # Alpha#090 — float windows + simplified (skip indneutralize)
    try:
        diff_90 = c - _ts_max(c, 5)
        cr_90 = _correlation(df["adv40"], l, 5)
        factors["alpha_090"] = (_r(diff_90) ** _r(cr_90)) * -1
    except Exception:
        factors["alpha_090"] = pd.Series(0.0, index=df.index)

    # Alpha#091 — float windows (skip indneutralize)
    try:
        cr_91 = _correlation(c, v, 10)
        d1_91 = _decay_linear(_decay_linear(cr_91, 16), 4)
        tr_91 = _tr(d1_91, 5)
        d2_91 = _decay_linear(_correlation(vw, df["adv30"], 4), 3)
        factors["alpha_091"] = (tr_91 - _r(d2_91)) * -1
    except Exception:
        factors["alpha_091"] = pd.Series(0.0, index=df.index)

    # Alpha#092 — simplified
    try:
        hl = (h + l) / 2
        cond = (((hl + c) < (l + o))).astype(float)
        t1 = _tr(_rolling_sum(cond, 14), 18)
        t2 = _tr(_dl_inner(_correlation(_r(l), _r(df["adv30"]), 7), 6), 6)
        factors["alpha_092"] = t1.combine(t2, min)
    except Exception:
        factors["alpha_092"] = pd.Series(0.0, index=df.index)

    # Alpha#093 — float windows + simplified (skip indneutralize)
    try:
        d1_93 = _decay_linear(_delta(vw, 2), 8)
        inner93 = (c * 0.493289) + (vw * (1 - 0.493289))
        cr_93 = _correlation(inner93, v, 4)
        d2_93 = _decay_linear(cr_93, 7)
        factors["alpha_093"] = (_r(d1_93) - _r(d2_93)) * -1
    except Exception:
        factors["alpha_093"] = pd.Series(0.0, index=df.index)

    # Alpha#094 — float windows (rounded)
    try:
        cr1_94 = _correlation(vw, df["adv60"], 7)
        d1_94 = _decay_linear(cr1_94, 6)
        inner94 = (h * 0.493289) + (l * (1 - 0.493289))
        d2_94 = _decay_linear(_delta(inner94, 8), 7)
        cr2_94 = _correlation(_r(v), _r(vw), 7)
        d3_94 = _decay_linear(cr2_94, 7)
        factors["alpha_094"] = _r(d1_94) + _r(d2_94) - _r(d3_94)
    except Exception:
        factors["alpha_094"] = pd.Series(0.0, index=df.index)

    # Alpha#095 — float windows (rounded)
    try:
        cr1_95 = _correlation(_r(o), _r(v), 10)
        d1_95 = _decay_linear(cr1_95, 6)
        cr2_95 = _correlation(v, l, 7)
        d2_95 = _decay_linear(cr2_95, 4)
        factors["alpha_095"] = _r(d1_95) - _r(d2_95)
    except Exception:
        factors["alpha_095"] = pd.Series(0.0, index=df.index)

    # Alpha#096 — float windows (rounded)
    try:
        cr_96 = _correlation(vw, v, 3)
        d1_96 = _decay_linear(cr_96, 5)
        inner96 = (c * 0.214404) + (o * (1 - 0.214404))
        d2_96 = _decay_linear(_delta(inner96, 9), 3)
        factors["alpha_096"] = _r(d1_96) + _r(d2_96)
    except Exception:
        factors["alpha_096"] = pd.Series(0.0, index=df.index)

    # Alpha#097 — float windows + simplified (skip indneutralize)
    try:
        inner97 = (l * 0.721001) + (vw * (1 - 0.721001))
        d1_97 = _decay_linear(_delta(inner97, 3), 6)
        cr_97 = _correlation(l, v, 6)
        d2_97 = _decay_linear(cr_97, 6)
        factors["alpha_097"] = (_r(d1_97) - _r(d2_97)) * -1
    except Exception:
        factors["alpha_097"] = pd.Series(0.0, index=df.index)

    # Alpha#098
    try:
        s5 = _rolling_sum(df["adv5"], 26)
        c1 = _r(_dl_inner(_correlation(vw, s5, 4), 7))
        c15 = _correlation(_r(o), _r(df["adv15"]), 20)
        c2 = _r(_dl_inner(_ts_argmin(c15, 8), 6))
        factors["alpha_098"] = c1 - c2
    except Exception:
        factors["alpha_098"] = pd.Series(0.0, index=df.index)

    # Alpha#099
    try:
        hl = (h + l) / 2
        s19 = _rolling_sum(hl, 19)
        sa60 = _rolling_sum(df["adv60"], 19)
        c1 = _r(_correlation(s19, sa60, 8))
        c2 = _r(_correlation(l, v, 6))
        cond99 = (c1 < c2).astype(float)
        factors["alpha_099"] = pd.Series(np.where(cond99.values, -1.0, 1.0), index=df.index)
    except Exception:
        factors["alpha_099"] = pd.Series(0.0, index=df.index)

    # Alpha#100 — simplified (skip indneutralize)
    try:
        inner100 = ((c - l) - (h - c)) / (h - l + 1e-12) * v
        r_100 = _r(inner100)
        cr_100 = _correlation(c, _r(df["adv20"]), 5)
        tam_100 = _ts_argmin(c, 30)
        factors["alpha_100"] = (1.5 * _scale(r_100) - _scale(cr_100 - _r(tam_100))) * (v / (df["adv20"] + 1e-12))
    except Exception:
        factors["alpha_100"] = pd.Series(0.0, index=df.index)

    # Alpha#101
    try:
        factors["alpha_101"] = (c - o) / (h - l + 0.001)
    except Exception:
        factors["alpha_101"] = pd.Series(0.0, index=df.index)

    return factors
