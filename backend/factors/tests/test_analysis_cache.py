"""The analysis cache must keep 1d and intraday reports apart."""

from __future__ import annotations

from datetime import date

from backend.factors.engine import analysis_cache


def _scope(interval: str, payload: dict) -> dict:
    return {
        "factor_name": "cache_scope",
        "market": "cn_a",
        "universe": "all",
        "interval": interval,
        "forward_period": 1,
        "start": date(2026, 1, 1),
        "end": date(2026, 6, 1),
        "expression_hash": "expr-hash",
        "processors_hash": "",
        "payload": payload,
    }


def test_report_cache_is_scoped_by_interval():
    daily = {"interval": "1d", "ic": 0.04}
    hourly = {"interval": "1H", "ic": -0.02}
    analysis_cache.store_report(**_scope("1d", daily))
    analysis_cache.store_report(**_scope("1H", hourly))

    assert analysis_cache.get_report(
        factor_name="cache_scope",
        market="cn_a",
        universe="all",
        interval="1d",
        forward_period=1,
        start=date(2026, 1, 1),
        end=date(2026, 6, 1),
        expression_hash="expr-hash",
        processors_hash="",
    ) == daily
    assert analysis_cache.get_report(
        factor_name="cache_scope",
        market="cn_a",
        universe="all",
        interval="1H",
        forward_period=1,
        start=date(2026, 1, 1),
        end=date(2026, 6, 1),
        expression_hash="expr-hash",
        processors_hash="",
    ) == hourly
