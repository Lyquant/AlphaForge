"""Factor Miner — parameter-space exploration with automatic IC screening.

Generates factor variants by exploring parameterized compute functions,
evaluates each variant via rank IC against forward returns, and returns
a ranked list of quality-passing factors.

All factor computation uses NumPy-native operations on 2D arrays
(n_dates, n_symbols) for maximum performance. Templates are computed
lazily (on-demand) to avoid unnecessary computation.
"""

import logging
import uuid
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from backend.factors.numpy_ops import (
    rolling_mean, rolling_std, rolling_min, rolling_max,
    rolling_corr,
    pct_change, diff, shift, ewm_mean, cumsum, sign,
    clip as np_clip, abs as np_abs,
)

logger = logging.getLogger(__name__)


@dataclass
class FactorCandidate:
    """A single factor variant discovered during mining."""
    name: str
    category: str
    params: dict
    ic_mean: float = 0.0
    ic_std: float = 0.0
    ic_ir: float = 0.0
    ic_positive_ratio: float = 0.0
    t_stat: float = 0.0
    symbol_count: int = 0
    date_count: int = 0
    passed: bool = False
    # In-sample / Out-of-sample metrics
    ic_mean_train: float = 0.0
    ic_mean_test: float = 0.0
    ic_ir_train: float = 0.0
    ic_ir_test: float = 0.0
    ic_decay_ratio: float = 1.0  # |IC_test| / |IC_train|
    is_overfit: bool = False

    def score(self) -> float:
        """Composite quality score 0-100."""
        s = 0.0
        s += min(abs(self.ic_mean) * 500, 40)
        s += min(abs(self.ic_ir) * 30, 30)
        s += self.ic_positive_ratio * 30
        # Penalty for overfitting
        if self.is_overfit:
            s *= 0.5
        return round(s, 2)


# ── Lazy template definitions ───────────────────────────────────────────
# Returns list of (name, category, compute_lambda)
# compute_lambda takes cols dict and returns {factor_name: 2d_array}

def _build_template_defs() -> list[tuple[str, str, callable]]:
    templates = []

    # Momentum (ROC) — 11 variants
    for w in [3, 5, 7, 10, 15, 20, 30, 40, 60, 90, 120]:
        _w = w
        templates.append((f"mine_roc_{w}", "Momentum",
            lambda cols, __w=_w: {f"mine_roc_{__w}": pct_change(cols["close"], __w)}))

    # Volatility — 8 variants
    for w in [3, 5, 10, 15, 20, 30, 40, 60]:
        _w = w
        templates.append((f"mine_vol_{w}", "Volatility",
            lambda cols, __w=_w: {f"mine_vol_{__w}": rolling_std(pct_change(cols["close"]), __w)}))

    # ATR — 5 variants
    for w in [5, 10, 14, 20, 30]:
        _w = w
        templates.append((f"mine_atr_{w}", "Volatility",
            lambda cols, __w=_w: {f"mine_atr_{__w}": _atr(cols, __w)}))

    # MA ratio — 8 variants
    for w in [3, 5, 10, 15, 20, 30, 40, 60]:
        _w = w
        templates.append((f"mine_ma_{w}", "Trend",
            lambda cols, __w=_w: {f"mine_ma_{__w}": cols["close"] / (rolling_mean(cols["close"], __w) + 1e-8) - 1.0}))

    # RSI — 7 variants
    for w in [6, 9, 12, 14, 20, 24, 30]:
        _w = w
        templates.append((f"mine_rsi_{w}", "RSI",
            lambda cols, __w=_w: {f"mine_rsi_{__w}": _rsi(cols, __w)}))

    # MACD — 4 variants
    for fast, slow, sig in [(6, 13, 5), (8, 17, 7), (12, 26, 9), (16, 32, 12)]:
        _f, _s, _g = fast, slow, sig
        templates.append((f"mine_macd_{fast}_{slow}", "MACD",
            lambda cols, __f=_f, __s=_s, __g=_g: {f"mine_macd_{__f}_{__s}_hist": _macd_hist(cols, __f, __s, __g)}))

    # Bollinger — 6 variants
    for w, n in [(10, 2.0), (20, 1.5), (20, 2.0), (20, 2.5), (40, 2.0), (60, 2.0)]:
        _w, _n = w, n
        templates.append((f"mine_bb_{w}_{n}", "Bollinger",
            lambda cols, __w=_w, __n=_n: {f"mine_bb_{__w}_{__n}_pct_b": _bb_pct_b(cols, __w, __n)}))

    # Volume-return correlation — 7 variants
    for w in [5, 10, 15, 20, 30, 40, 60]:
        _w = w
        templates.append((f"mine_vol_ret_corr_{w}", "Volume-Price",
            lambda cols, __w=_w: {f"mine_vol_ret_corr_{__w}": rolling_corr(pct_change(cols["close"]), pct_change(cols["volume"]), __w)}))

    # Volume MA ratio — 7 variants
    for w in [5, 10, 15, 20, 30, 40, 60]:
        _w = w
        templates.append((f"mine_vol_ma_{w}", "Volume",
            lambda cols, __w=_w: {f"mine_vol_ma_{__w}": cols["volume"] / (rolling_mean(cols["volume"], __w) + 1e-8)}))

    # Reversal — 5 variants
    for w in [1, 3, 5, 10, 15]:
        _w = w
        templates.append((f"mine_rev_{w}", "Reversal",
            lambda cols, __w=_w: {f"mine_rev_{__w}": -pct_change(cols["close"], __w)}))

    # KDJ — 5 variants
    for w in [5, 7, 9, 14, 20]:
        _w = w
        templates.append((f"mine_kdj_{w}_k", "KDJ",
            lambda cols, __w=_w: {f"mine_kdj_{__w}_k": _kdj_k(cols, __w)}))

    return templates


# ── Cross-sectional template definitions ─────────────────────────────────────
# These operate on fundamental data (2D arrays: n_dates x n_symbols)

def _build_cross_sectional_templates() -> list[tuple[str, str, callable]]:
    """Cross-sectional factor templates using fundamental data.

    Each template takes a dict of 2D arrays and returns {name: 2d_array}.
    """
    templates = []

    # PE ranking — 4 variants (lower PE → higher rank)
    for method in ["rank", "inverse", "percentile", "industry_rank"]:
        _m = method
        label = {"rank": "pe_rank", "inverse": "inv_pe", "percentile": "pe_pct", "industry_rank": "pe_ind_rank"}[_m]
        templates.append((f"cs_{label}", "Valuation",
            lambda fund, __m=_m: _cs_valuation(fund, __m)))

    # PB ranking — 2 variants
    for method in ["rank", "inverse"]:
        _m = method
        label = {"rank": "pb_rank", "inverse": "inv_pb"}[_m]
        templates.append((f"cs_{label}", "Valuation",
            lambda fund, __m=_m: _cs_valuation_pb(fund, __m)))

    # Quality ranking — ROE, ROA
    for metric in ["roe", "roa", "gross_margin", "net_margin"]:
        _metric = metric
        templates.append((f"cs_{metric}_rank", "Quality",
            lambda fund, __m=_metric: _cs_quality(fund, __m)))

    # Growth ranking
    for metric in ["revenue_growth", "net_profit_growth"]:
        _metric = metric
        templates.append((f"cs_{metric}_rank", "Growth",
            lambda fund, __m=_metric: _cs_growth(fund, __m)))

    # Composite: Value × Quality (PE rank × ROE rank)
    templates.append(("cs_value_quality", "Composite",
        lambda fund: _cs_composite(fund, "pe_ratio", "roe")))

    # Composite: Growth × Quality (revenue growth × gross margin)
    templates.append(("cs_growth_quality", "Composite",
        lambda fund: _cs_composite(fund, "revenue_growth", "gross_margin")))

    # Size-neutral: ROE after removing size effect
    templates.append(("cs_roe_size_neutral", "Quality",
        lambda fund: _cs_size_neutral(fund, "roe")))

    return templates


# ── Cross-sectional compute helpers ──────────────────────────────────────

def _cross_sectional_rank(arr: np.ndarray) -> np.ndarray:
    """Per-row cross-sectional rank (0-1)."""
    result = np.empty_like(arr)
    for i in range(arr.shape[0]):
        row = arr[i]
        valid = ~np.isnan(row)
        if valid.sum() >= 3:
            result[i, valid] = rankdata(row[valid]) / valid.sum()
            result[i, ~valid] = np.nan
        else:
            result[i, :] = np.nan
    return result


def _cross_sectional_zscore(arr: np.ndarray) -> np.ndarray:
    """Per-row cross-sectional z-score."""
    result = np.empty_like(arr)
    for i in range(arr.shape[0]):
        row = arr[i]
        valid = ~np.isnan(row)
        if valid.sum() >= 3:
            mean = row[valid].mean()
            std = row[valid].std()
            result[i, valid] = (row[valid] - mean) / (std + 1e-8)
            result[i, ~valid] = np.nan
        else:
            result[i, :] = np.nan
    return result


def _cs_valuation(fund: dict, method: str) -> dict[str, np.ndarray]:
    """PE-based valuation factors."""
    pe = fund.get("pe_ratio")
    if pe is None or pe.size == 0:
        return {}
    if method == "rank":
        # Lower PE → higher rank (invert)
        return {"cs_pe_rank": 1.0 - _cross_sectional_rank(pe)}
    elif method == "inverse":
        pe_pos = np.where(pe > 0, pe, np.nan)
        return {"cs_inv_pe": 1.0 / (pe_pos + 1e-8)}
    elif method == "percentile":
        return {"cs_pe_pct": 1.0 - _cross_sectional_rank(pe)}
    elif method == "industry_rank":
        industry = fund.get("_industry_map")
        if industry is None:
            # Fallback: full cross-sectional rank if industry data unavailable
            return {"cs_pe_ind_rank": 1.0 - _cross_sectional_rank(pe)}
        return {"cs_pe_ind_rank": 1.0 - _industry_rank_2d(pe, industry)}
    return {}


def _industry_rank_2d(values: np.ndarray, industry_map: np.ndarray) -> np.ndarray:
    """Per-row rank within industry groups (lower rank → better within group).

    Args:
        values: 2D array (n_dates, n_symbols) of factor values.
        industry_map: 2D array (n_dates, n_symbols) of industry strings.

    Returns:
        2D array of industry-relative ranks (0-1).
    """
    from collections import defaultdict
    result = np.full_like(values, np.nan)
    for i in range(values.shape[0]):
        row = values[i]
        industries = industry_map[i]
        valid = ~np.isnan(row)
        if valid.sum() < 3:
            result[i, :] = np.nan
            continue

        # Group valid indices by industry
        groups: dict[str, list[int]] = defaultdict(list)
        for j in np.where(valid)[0]:
            ind = str(industries[j])
            groups[ind].append(j)

        # Rank within each industry group
        for ind, indices in groups.items():
            if len(indices) < 2:
                for j in indices:
                    result[i, j] = 0.5  # Neutral rank for single-stock industries
                continue
            vals = row[indices]
            ranks = rankdata(vals) / len(vals)
            for k, j in enumerate(indices):
                result[i, j] = ranks[k]

    return result


def _cs_valuation_pb(fund: dict, method: str) -> dict[str, np.ndarray]:
    """PB-based valuation factors."""
    pb = fund.get("pb_ratio")
    if pb is None or pb.size == 0:
        return {}
    if method == "rank":
        return {"cs_pb_rank": 1.0 - _cross_sectional_rank(pb)}
    elif method == "inverse":
        pb_pos = np.where(pb > 0, pb, np.nan)
        return {"cs_inv_pb": 1.0 / (pb_pos + 1e-8)}
    return {}


def _cs_quality(fund: dict, metric: str) -> dict[str, np.ndarray]:
    """Quality ranking (higher is better)."""
    val = fund.get(metric)
    if val is None or val.size == 0:
        return {}
    return {f"cs_{metric}_rank": _cross_sectional_rank(val)}


def _cs_growth(fund: dict, metric: str) -> dict[str, np.ndarray]:
    """Growth ranking."""
    val = fund.get(metric)
    if val is None or val.size == 0:
        return {}
    return {f"cs_{metric}_rank": _cross_sectional_rank(val)}


def _cs_composite(fund: dict, metric_a: str, metric_b: str) -> dict[str, np.ndarray]:
    """Composite: rank(metric_a) × rank(metric_b)."""
    a = fund.get(metric_a)
    b = fund.get(metric_b)
    if a is None or b is None or a.size == 0:
        return {}
    rank_a = _cross_sectional_rank(a)
    rank_b = _cross_sectional_rank(b)
    combined = rank_a * rank_b
    return {f"cs_{metric_a}_x_{metric_b}": combined}


def _cs_size_neutral(fund: dict, metric: str) -> dict[str, np.ndarray]:
    """Size-neutralized metric (residual from log(market_cap) regression)."""
    val = fund.get(metric)
    mc = fund.get("market_cap")
    if val is None or mc is None or val.size == 0:
        return {}
    result = np.empty_like(val)
    ln_mc = np.log(np.clip(mc, 1e-6, None))
    for i in range(val.shape[0]):
        v = val[i]
        c = ln_mc[i]
        valid = ~np.isnan(v) & ~np.isnan(c)
        if valid.sum() >= 20:
            X = np.column_stack([np.ones(valid.sum()), c[valid]])
            y = v[valid]
            try:
                from numpy.linalg import lstsq
                resid = y - X @ lstsq(X, y, rcond=None)[0]
                result[i, valid] = resid
                result[i, ~valid] = np.nan
            except Exception:
                result[i, :] = np.nan
        else:
            result[i, :] = np.nan
    return {f"cs_{metric}_size_neutral": result}


# ── Helper functions ────────────────────────────────────────────────────

def _atr(cols: dict, window: int) -> np.ndarray:
    prev_close = shift(cols["close"], 1)
    tr = np.maximum(cols["high"] - cols["low"],
                    np.maximum(np_abs(cols["high"] - prev_close), np_abs(cols["low"] - prev_close)))
    return rolling_mean(tr, window) / (cols["close"] + 1e-8)


def _rsi(cols: dict, period: int) -> np.ndarray:
    delta = diff(cols["close"], 1)
    gain = np.clip(delta, 0, None)
    loss = np.clip(-delta, 0, None)
    span = period * 2 - 1  # approximate alpha
    avg_gain = ewm_mean(gain, span, min_periods=period)
    avg_loss = ewm_mean(loss, span, min_periods=period)
    rs = avg_gain / (avg_loss + 1e-8)
    return (100 - (100 / (1 + rs))) / 100.0


def _macd_hist(cols: dict, fast: int, slow: int, signal: int) -> np.ndarray:
    ema_fast = ewm_mean(cols["close"], fast)
    ema_slow = ewm_mean(cols["close"], slow)
    dif = ema_fast - ema_slow
    dea = ewm_mean(dif, signal)
    return 2 * (dif - dea) / (cols["close"] + 1e-8)


def _bb_pct_b(cols: dict, window: int, num_std: float) -> np.ndarray:
    ma = rolling_mean(cols["close"], window)
    std = rolling_std(cols["close"], window)
    lower = ma - num_std * std
    width = 2 * num_std * std
    return (cols["close"] - lower) / (width + 1e-8)


def _kdj_k(cols: dict, window: int) -> np.ndarray:
    lowest_low = rolling_min(cols["low"], window)
    highest_high = rolling_max(cols["high"], window)
    rsv = (cols["close"] - lowest_low) / (highest_high - lowest_low + 1e-8)
    return ewm_mean(rsv, 5)


class FactorMiner:
    """Explore factor parameter space and screen by IC quality."""

    def __init__(self, progress_callback=None):
        self.progress_callback = progress_callback

    def mine(
        self,
        bar_df: pd.DataFrame,
        fwd: pd.Series,
        min_abs_ic: float = 0.015,
        min_ir: float = 0.1,
        min_symbols: int = 50,
        max_candidates: int = 500,
        result_callback=None,
        train_ratio: float = 0.6,  # Fraction of dates for in-sample
    ) -> list[FactorCandidate]:
        """Run mining on pre-loaded bar data and forward returns.

        Args:
            train_ratio: Fraction of chronologically earliest dates to use
                for in-sample evaluation. The rest is out-of-sample.
                A candidate must pass both IS and OS thresholds to pass.
                IC decay ratio = |IC_test| / |IC_train|; < 0.5 indicates overfit.
        """
        from backend.core.db import _connection
        from psycopg2.extras import execute_values

        # Reshape bar data to 2D arrays (n_dates, n_symbols)
        bar_df = bar_df.set_index(["date", "symbol"]).sort_index()
        all_dates = bar_df.index.get_level_values(0).unique()
        all_symbols = bar_df.index.get_level_values(1).unique()
        n_dates, n_symbols = len(all_dates), len(all_symbols)

        # Build 2D column arrays
        cols = {}
        for col_name in ["open", "high", "low", "close", "volume"]:
            if col_name in bar_df.columns:
                cols[col_name] = bar_df[col_name].unstack(level="symbol").values.astype(np.float64)
        if "amount" in bar_df.columns:
            cols["amount"] = bar_df["amount"].unstack(level="symbol").values.astype(np.float64)

        # Align forward returns to bar dates
        fwd_pivot = fwd.unstack(level="symbol")
        common_dates = all_dates.intersection(fwd_pivot.index)
        fwd_aligned = fwd_pivot.loc[common_dates]
        fwd_mat = fwd_aligned.values.astype(np.float64)
        common_date_indices = np.where(np.isin(all_dates, common_dates))[0]

        # Build lazy template definitions
        template_defs = _build_template_defs()
        total = min(len(template_defs), max_candidates)

        all_results: list[FactorCandidate] = []

        for i, (name, category, compute_fn) in enumerate(template_defs[:total]):
            try:
                # Lazy compute: only compute this one template
                factors = compute_fn(cols)
                fname, fac_mat_full = next(iter(factors.items()))
                fac_mat = fac_mat_full[common_date_indices]

                # Vectorized IC across all dates
                valid_mask = ~np.isnan(fac_mat) & ~np.isnan(fwd_mat)
                fac_clean = np.where(valid_mask, fac_mat, 0.0)
                fwd_clean = np.where(valid_mask, fwd_mat, 0.0)
                valid_counts = valid_mask.sum(axis=1)
                date_mask = valid_counts >= 10
                valid_date_indices = np.where(date_mask)[0]

                if len(valid_date_indices) < 5:
                    continue

                # In-sample / Out-of-sample split (chronological)
                split_idx = max(1, int(len(valid_date_indices) * train_ratio))
                train_indices = valid_date_indices[:split_idx]
                test_indices = valid_date_indices[split_idx:]

                ic_values_train = []
                ic_values_test = []
                ic_values_all = []

                for idx in valid_date_indices:
                    m = valid_mask[idx]
                    if m.sum() < 10:
                        continue
                    f_v = fac_clean[idx][m]
                    r_v = fwd_clean[idx][m]
                    if np.ptp(r_v) < 1e-10:
                        continue
                    f_rank = rankdata(f_v)
                    r_rank = rankdata(r_v)
                    fc = f_rank - f_rank.mean()
                    rc = r_rank - r_rank.mean()
                    denom = np.sqrt(np.sum(fc**2) * np.sum(rc**2))
                    if denom < 1e-10:
                        continue
                    ic = np.sum(fc * rc) / denom
                    if not np.isnan(ic):
                        ic_values_all.append((fwd_aligned.index[idx], ic))
                        if idx in train_indices:
                            ic_values_train.append((fwd_aligned.index[idx], ic))
                        else:
                            ic_values_test.append((fwd_aligned.index[idx], ic))

                if len(ic_values_all) < 5:
                    continue

                # Compute full-series metrics (for compatibility)
                ic_series = pd.Series([v for _, v in ic_values_all],
                                      index=pd.DatetimeIndex([d for d, _ in ic_values_all]))
                ic_mean = float(ic_series.mean())
                ic_std = float(ic_series.std())
                ic_ir = ic_mean / (ic_std + 1e-8) if ic_std > 0 else 0.0
                ic_positive = float((ic_series > 0).mean())
                t_stat = ic_mean / (ic_std / np.sqrt(len(ic_series)) + 1e-8) if ic_std > 0 else 0.0

                # Compute IS metrics
                ic_mean_train = 0.0
                ic_ir_train = 0.0
                if len(ic_values_train) >= 3:
                    train_series = pd.Series([v for _, v in ic_values_train],
                                             index=pd.DatetimeIndex([d for d, _ in ic_values_train]))
                    ic_mean_train = float(train_series.mean())
                    ic_std_train = float(train_series.std())
                    ic_ir_train = ic_mean_train / (ic_std_train + 1e-8) if ic_std_train > 0 else 0.0

                # Compute OS metrics
                ic_mean_test = 0.0
                ic_ir_test = 0.0
                if len(ic_values_test) >= 3:
                    test_series = pd.Series([v for _, v in ic_values_test],
                                            index=pd.DatetimeIndex([d for d, _ in ic_values_test]))
                    ic_mean_test = float(test_series.mean())
                    ic_std_test = float(test_series.std())
                    ic_ir_test = ic_mean_test / (ic_std_test + 1e-8) if ic_std_test > 0 else 0.0

                # Overfit detection: IC decay ratio
                ic_decay_ratio = 1.0
                if abs(ic_mean_train) > 1e-8:
                    ic_decay_ratio = abs(ic_mean_test) / abs(ic_mean_train)
                is_overfit = ic_decay_ratio < 0.5

                # Candidate must pass both IS and OS thresholds
                passes_train = abs(ic_mean_train) >= min_abs_ic and abs(ic_ir_train) >= min_ir
                passes_test = abs(ic_mean_test) >= min_abs_ic and abs(ic_ir_test) >= min_ir

                candidate = FactorCandidate(
                    name=fname, category=category, params={},
                    ic_mean=round(ic_mean, 6), ic_std=round(ic_std, 6),
                    ic_ir=round(ic_ir, 4), ic_positive_ratio=round(ic_positive, 4),
                    t_stat=round(t_stat, 2),
                    symbol_count=int(n_symbols), date_count=len(ic_series),
                    ic_mean_train=round(ic_mean_train, 6),
                    ic_mean_test=round(ic_mean_test, 6),
                    ic_ir_train=round(ic_ir_train, 4),
                    ic_ir_test=round(ic_ir_test, 4),
                    ic_decay_ratio=round(ic_decay_ratio, 4),
                    is_overfit=is_overfit,
                )

                candidate.passed = passes_train and passes_test
                all_results.append(candidate)

                if result_callback:
                    result_callback(candidate, i + 1, total)

                # Save to DB for passing candidates
                if candidate.passed:
                    fac_flat = fac_mat.flatten()
                    date_idx = np.repeat(common_date_indices, n_symbols)
                    sym_idx = np.tile(np.arange(n_symbols), len(common_date_indices))
                    save_rows = [
                        (str(all_symbols[sym]), str(all_dates[date]), fname, float(fac_flat[j]))
                        for j, (date, sym) in enumerate(zip(date_idx, sym_idx))
                        if not np.isnan(fac_flat[j])
                    ]
                    if save_rows:
                        batch_size = 50000
                        for j in range(0, len(save_rows), batch_size):
                            batch = save_rows[j:j + batch_size]
                            with _connection() as conn:
                                cur = conn.cursor()
                                execute_values(cur,
                                    "INSERT INTO factor_values (instrument, date, factor_name, factor_value) "
                                    "VALUES %s ON CONFLICT (instrument, date, factor_name) "
                                    "DO UPDATE SET factor_value=EXCLUDED.factor_value",
                                    batch, page_size=10000)
                                conn.commit()
                                cur.close()

                    ts_rows = [(fname, "", str(d.date()), float(v)) for d, v in ic_series.dropna().items()]
                    if ts_rows:
                        with _connection() as conn:
                            cur = conn.cursor()
                            execute_values(cur,
                                "INSERT INTO factor_ic_timeseries (factor_name, stock_pool, date, ic_value) "
                                "VALUES %s ON CONFLICT (factor_name, stock_pool, date) "
                                "DO UPDATE SET ic_value=EXCLUDED.ic_value",
                                ts_rows, page_size=5000)
                            conn.commit()
                            cur.close()

                    with _connection() as conn:
                        cur = conn.cursor()
                        cur.execute(
                            "INSERT INTO factor_ic_metrics (factor_name, stock_pool, ic_mean, ic_std, ic_ir, "
                            "ic_positive_ratio, symbol_count, date_count, computed_at) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
                            "ON CONFLICT (factor_name, stock_pool) DO UPDATE SET "
                            "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                            "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
                            "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                            (fname, "", ic_mean, ic_std, ic_ir, ic_positive, n_symbols, len(ic_series)))
                        conn.commit()

                    with _connection() as conn:
                        cur = conn.cursor()
                        cur.execute(
                            "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, factor_type) "
                            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO NOTHING",
                            (f"FAC-mining-{uuid.uuid4().hex[:6]}", fname, category,
                             f"Mined factor ({category})", "mining", "time_series"))
                        conn.commit()

            except Exception as e:
                logger.debug(f"Mining candidate {name} failed: {e}")

            if self.progress_callback:
                self.progress_callback(i + 1, total)

        all_results.sort(key=lambda x: x.score(), reverse=True)

        for c in all_results:
            parts = c.name.split("_")
            if len(parts) >= 3 and parts[0] == "mine":
                # Parse compound parameter names correctly
                if parts[1] == "macd" and len(parts) >= 5:
                    # mine_macd_12_26 → {fast: 12, slow: 26}
                    try:
                        c.params = {"fast": int(parts[2]), "slow": int(parts[3])}
                    except ValueError:
                        c.params = {"fast": parts[2], "slow": parts[3]}
                elif parts[1] == "bb" and len(parts) >= 5:
                    # mine_bb_20_2.0 → {window: 20, num_std: 2.0}
                    try:
                        c.params = {"window": int(parts[2]), "num_std": float(parts[3])}
                    except ValueError:
                        c.params = {"window": parts[2], "num_std": parts[3]}
                elif parts[1] == "kdj" and len(parts) >= 4:
                    # mine_kdj_9_k → {window: 9, component: "k"}
                    try:
                        c.params = {"window": int(parts[2]), "component": parts[3]}
                    except ValueError:
                        c.params = {"window": parts[2], "component": parts[3]}
                else:
                    # Simple: mine_roc_20 → {window: 20}
                    last = parts[-1]
                    try:
                        c.params = {"window": int(last)}
                    except ValueError:
                        c.params = {"param": last}

        return all_results
