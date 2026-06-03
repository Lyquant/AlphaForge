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

    def score(self) -> float:
        """Composite quality score 0-100."""
        s = 0.0
        s += min(abs(self.ic_mean) * 500, 40)
        s += min(abs(self.ic_ir) * 30, 30)
        s += self.ic_positive_ratio * 30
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
    ) -> list[FactorCandidate]:
        """Run mining on pre-loaded bar data and forward returns."""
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

                ic_values = []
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
                        ic_values.append((fwd_aligned.index[idx], ic))

                if len(ic_values) < 5:
                    continue

                ic_series = pd.Series([v for _, v in ic_values],
                                      index=pd.DatetimeIndex([d for d, _ in ic_values]))
                ic_mean = float(ic_series.mean())
                ic_std = float(ic_series.std())
                ic_ir = ic_mean / (ic_std + 1e-8) if ic_std > 0 else 0.0
                ic_positive = float((ic_series > 0).mean())
                t_stat = ic_mean / (ic_std / np.sqrt(len(ic_series)) + 1e-8) if ic_std > 0 else 0.0

                candidate = FactorCandidate(
                    name=fname, category=category, params={},
                    ic_mean=round(ic_mean, 6), ic_std=round(ic_std, 6),
                    ic_ir=round(ic_ir, 4), ic_positive_ratio=round(ic_positive, 4),
                    t_stat=round(t_stat, 2),
                    symbol_count=int(n_symbols), date_count=len(ic_series),
                )

                candidate.passed = (abs(candidate.ic_mean) >= min_abs_ic
                                    and abs(candidate.ic_ir) >= min_ir)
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
                            "INSERT INTO factor_registry (factor_id, factor_name, category, description, source) "
                            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO NOTHING",
                            (f"FAC-mining-{uuid.uuid4().hex[:6]}", fname, category,
                             f"Mined factor ({category})", "mining"))
                        conn.commit()

            except Exception as e:
                logger.debug(f"Mining candidate {name} failed: {e}")

            if self.progress_callback:
                self.progress_callback(i + 1, total)

        all_results.sort(key=lambda x: x.score(), reverse=True)

        for c in all_results:
            parts = c.name.split("_")
            if len(parts) >= 3 and parts[0] == "mine":
                last = parts[-1]
                try:
                    c.params = {"window": int(last)}
                except ValueError:
                    c.params = {"param": last}

        return all_results
