"""Post-fetch validation of daily bars against TuShare.

Sampling-based by design: validating every symbol would exhaust TuShare's rate
limits. Bars outside the sample stay 'unchecked' rather than being reported as
verified.

Comparison runs on the unadjusted basis so that neither provider's
forward-adjustment arithmetic can cause a false mismatch. The adjustment
factors of both sides are still recorded per date, so a disagreement can be
traced to the adjustment step rather than the raw prices.
"""

import logging

from backend.data_sources.sources import get_adapter, tushare_source

logger = logging.getLogger(__name__)

DEFAULT_CONFIG = {
    "enabled": True,
    "source": "tushare",
    "sample_pct": 0.1,
    "sample_max_symbols": 20,
    "close_tolerance": 1e-3,
    "volume_tolerance": 1e-3,
}

_COMPARED_FIELDS = ("close", "volume")


def get_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        from backend.system.settings import _get_section
        stored = _get_section("data").get("validation") or {}
        cfg.update({k: v for k, v in stored.items() if v is not None})
    except Exception as e:
        logger.debug(f"Validation config unavailable, using defaults: {e}")
    return cfg


def pick_sample(symbols: list[str], cfg: dict | None = None) -> list[str]:
    """Deterministic stride sample — the same input always yields the same subset."""
    cfg = cfg or get_config()
    ordered = sorted(symbols)
    if not ordered:
        return []
    pct = float(cfg.get("sample_pct") or 0)
    cap = int(cfg.get("sample_max_symbols") or 0)
    if pct <= 0 or cap <= 0:
        return []
    step = max(1, int(round(1.0 / pct)))
    return ordered[::step][:cap]


def _rel_diff(a: float, b: float) -> float:
    return abs(a - b) / max(abs(b), 1e-9)


def _unchecked(reason: str, missing_dates: list[str] | None = None) -> dict:
    return {
        "status": "unchecked",
        "reason": reason,
        "checked_dates": 0,
        "mismatches": [],
        "missing_dates": missing_dates or [],
        "adj_factors": [],
    }


def validate_symbol(
    symbol: str,
    fetched_bars: list[dict],
    trading_dates: list[str],
    start_date: str,
    end_date: str,
    cfg: dict | None = None,
) -> dict:
    """Compare one symbol's fetched bars against TuShare.

    `fetched_bars` are the stored (forward-adjusted) bars; the unadjusted series
    is re-fetched from the same fetcher for a like-for-like comparison.
    """
    cfg = cfg or get_config()
    fetched = {b["datetime"]: b for b in fetched_bars}
    missing = sorted(d for d in trading_dates if d not in fetched)

    fetcher = get_adapter("baostock")
    if fetcher is None:
        return _unchecked("fetcher unavailable", missing)

    unadjusted = {
        b["datetime"]: b
        for b in fetcher.get_daily_bars(symbol, start_date, end_date, adjust="")
    }
    reference = {b["datetime"]: b for b in tushare_source.get_daily_bars(symbol, start_date, end_date)}
    if not reference:
        return _unchecked("tushare returned no data", missing)

    adj_by_date = {
        a["datetime"]: a["adj_factor"]
        for a in tushare_source.get_adj_factor(symbol, start_date, end_date)
    }

    close_tol = float(cfg.get("close_tolerance") or 1e-3)
    volume_tol = float(cfg.get("volume_tolerance") or 1e-3)
    tolerances = {"close": close_tol, "volume": volume_tol}

    mismatches: list[dict] = []
    adj_factors: list[dict] = []
    checked = 0

    for date, ref_bar in sorted(reference.items()):
        base = unadjusted.get(date)
        if base is None:
            mismatches.append({
                "date": date, "field": "row",
                "fetched": None, "tushare": ref_bar.get("close"), "rel_diff": None,
            })
            continue

        checked += 1
        for field in _COMPARED_FIELDS:
            rd = _rel_diff(base.get(field, 0.0), ref_bar.get(field, 0.0))
            if rd > tolerances[field]:
                mismatches.append({
                    "date": date, "field": field,
                    "fetched": base.get(field), "tushare": ref_bar.get(field),
                    "rel_diff": round(rd, 6),
                })

        qfq_close = fetched.get(date, {}).get("close")
        base_close = base.get("close")
        adj_factors.append({
            "date": date,
            "implied": round(qfq_close / base_close, 6) if qfq_close and base_close else None,
            "tushare": adj_by_date.get(date),
        })

    status = "mismatch" if mismatches else "verified"
    if mismatches:
        logger.warning(f"Validation mismatch for {symbol}: {len(mismatches)} field(s)")

    return {
        "status": status,
        "reason": None,
        "checked_dates": checked,
        "mismatches": mismatches[:50],
        "missing_dates": missing,
        "adj_factors": adj_factors[:400],
    }


def summarize(results: dict) -> dict:
    by_status: dict[str, list[str]] = {"verified": [], "mismatch": [], "unchecked": []}
    for symbol, result in results.items():
        by_status.setdefault(result.get("status", "unchecked"), []).append(symbol)
    return {
        "symbols_sampled": len(results),
        "verified": len(by_status.get("verified", [])),
        "mismatch": len(by_status.get("mismatch", [])),
        "unchecked": len(by_status.get("unchecked", [])),
        "mismatch_symbols": sorted(by_status.get("mismatch", []))[:20],
        "missing_date_symbols": sorted(
            s for s, r in results.items() if r.get("missing_dates")
        )[:20],
    }


def validate_batch(
    sampled_symbols: list[str],
    fetched_by_symbol: dict[str, list[dict]],
    windows: dict[str, tuple[str, str]],
    cfg: dict | None = None,
) -> dict:
    """Validate a batch.

    `windows` maps symbol -> (start_date, end_date); incremental syncs give each
    symbol its own window. The trading calendar is fetched once over the union
    of those windows rather than per symbol.
    """
    cfg = cfg or get_config()
    empty = {"enabled": False, "results": {}, "summary": summarize({})}

    if not cfg.get("enabled"):
        return {**empty, "reason": "validation disabled"}
    if not sampled_symbols:
        return {**empty, "reason": "no symbols sampled"}
    if not tushare_source.is_available():
        return {**empty, "reason": "tushare unavailable"}

    bounded = [w for s, w in windows.items() if s in set(sampled_symbols) and w[0] and w[1]]
    if not bounded:
        return {**empty, "reason": "no dated windows to validate"}

    global_start = min(w[0] for w in bounded)
    global_end = max(w[1] for w in bounded)
    trading_dates = tushare_source.get_trade_cal(global_start, global_end)

    results = {}
    for symbol in sampled_symbols:
        start_date, end_date = windows.get(symbol, (global_start, global_end))
        results[symbol] = validate_symbol(
            symbol, fetched_by_symbol.get(symbol) or [], trading_dates,
            start_date, end_date, cfg,
        )

    summary = summarize(results)
    logger.info(f"Validation summary: {summary}")
    return {"enabled": True, "reason": None, "results": results, "summary": summary}
