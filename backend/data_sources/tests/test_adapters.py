"""Adapter and validation tests. No network calls — providers are stubbed."""

import pytest

from backend.data_sources import validation
from backend.data_sources.sources import available_sources, get_adapter
from backend.data_sources.sources import baostock_source as bs_mod
from backend.data_sources.sources import tushare_source as ts_mod

DATES = ["2024-01-02", "2024-01-03"]


def _bars(*closes):
    return [
        {
            "symbol": "000001.SZ", "datetime": d,
            "open": c, "high": c, "low": c, "close": c,
            "volume": 100.0, "amount": 1000.0,
        }
        for d, c in zip(DATES, closes, strict=True)
    ]


class TestBaoStockConversions:
    @pytest.mark.parametrize("internal,expected,market", [
        ("000001.SZ", "sz.000001", "SZ"),
        ("600000.SH", "sh.600000", "SH"),
        ("830799.BJ", "bj.830799", "BJ"),
    ])
    def test_symbol_round_trip(self, internal, expected, market):
        assert bs_mod._bs_code(internal) == expected
        assert bs_mod._internal_code(expected) == (internal, market)

    @pytest.mark.parametrize("bad", ["xx.000001", "000001", "", "sz."])
    def test_unknown_code_rejected(self, bad):
        assert bs_mod._internal_code(bad) is None

    @pytest.mark.parametrize("raw,expected", [
        ("20240102", "2024-01-02"),
        ("2024-01-02", "2024-01-02"),
        ("", ""),
        ("bad", "bad"),
    ])
    def test_date_conversion(self, raw, expected):
        assert bs_mod._to_bs_date(raw) == expected

    @pytest.mark.parametrize("raw,expected", [
        ("1.5", 1.5), ("", 0.0), ("abc", 0.0), ("nan", 0.0), ("inf", 0.0), (None, 0.0),
    ])
    def test_safe_float(self, raw, expected):
        assert bs_mod._f(raw) == expected


class TestDegradation:
    def test_baostock_absent_returns_empty(self, monkeypatch):
        monkeypatch.setattr(bs_mod, "HAS_BAOSTOCK", False)
        assert bs_mod.get_stock_list() == []
        assert bs_mod.get_daily_bars("000001.SZ", "20240101", "20240110") == []
        assert bs_mod.get_stock_status() == []

    def test_tushare_without_token_returns_empty(self, monkeypatch):
        monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
        monkeypatch.setattr(ts_mod, "_pro_api", None)
        assert ts_mod.is_available() is False
        assert ts_mod._pro() is None
        assert ts_mod.get_daily_bars("000001.SZ", "20240101", "20240110") == []
        assert ts_mod.get_adj_factor("000001.SZ", "20240101", "20240110") == []
        assert ts_mod.get_trade_cal("20240101", "20240110") == []


class TestAdapterResolver:
    def test_known_provider(self):
        assert get_adapter("baostock") is bs_mod
        assert get_adapter(" BAOSTOCK ") is bs_mod

    @pytest.mark.parametrize("name", ["nope", "", None])
    def test_unknown_provider(self, name):
        assert get_adapter(name) is None

    def test_available_sources(self):
        assert available_sources() == ["akshare", "baostock", "tushare"]


class TestSampling:
    SYMBOLS = [f"{i:06d}.SZ" for i in range(1, 201)]

    def test_deterministic(self):
        cfg = {"sample_pct": 0.1, "sample_max_symbols": 50}
        assert validation.pick_sample(self.SYMBOLS, cfg) == validation.pick_sample(self.SYMBOLS, cfg)

    def test_respects_cap(self):
        cfg = {"sample_pct": 1.0, "sample_max_symbols": 7}
        assert len(validation.pick_sample(self.SYMBOLS, cfg)) == 7

    @pytest.mark.parametrize("cfg", [
        {"sample_pct": 0, "sample_max_symbols": 20},
        {"sample_pct": 0.1, "sample_max_symbols": 0},
    ])
    def test_disabled(self, cfg):
        assert validation.pick_sample(self.SYMBOLS, cfg) == []

    def test_empty_input(self):
        assert validation.pick_sample([], {"sample_pct": 0.5, "sample_max_symbols": 10}) == []


class TestValidateSymbol:
    """validate_symbol is pure given a fetcher and a reference — both are stubbed."""

    CFG = {"close_tolerance": 1e-3, "volume_tolerance": 1e-3}

    @staticmethod
    def _stub(monkeypatch, reference, unadjusted, adj_factors=None):
        class FakeFetcher:
            @staticmethod
            def get_daily_bars(symbol, start, end, adjust="qfq"):
                return unadjusted

        monkeypatch.setattr(validation, "get_adapter", lambda name: FakeFetcher())
        monkeypatch.setattr(validation.tushare_source, "get_daily_bars", lambda s, a, b: reference)
        monkeypatch.setattr(
            validation.tushare_source, "get_adj_factor", lambda s, a, b: adj_factors or []
        )

    def _run(self, monkeypatch, reference, unadjusted, stored, trading_dates=None):
        self._stub(monkeypatch, reference, unadjusted)
        return validation.validate_symbol(
            "000001.SZ", stored, trading_dates or DATES, "20240102", "20240110", self.CFG
        )

    def test_matching_bars_verified(self, monkeypatch):
        bars = _bars(10.0, 11.0)
        result = self._run(monkeypatch, bars, bars, bars)
        assert result["status"] == "verified"
        assert result["checked_dates"] == 2
        assert result["mismatches"] == []

    def test_within_tolerance_verified(self, monkeypatch):
        base = _bars(10.0, 11.0)
        near = _bars(10.005, 11.0)
        assert self._run(monkeypatch, near, base, base)["status"] == "verified"

    def test_beyond_tolerance_flags_only_that_field(self, monkeypatch):
        base = _bars(10.0, 11.0)
        far = _bars(10.5, 11.0)
        result = self._run(monkeypatch, far, base, base)
        assert result["status"] == "mismatch"
        assert [(m["date"], m["field"]) for m in result["mismatches"]] == [("2024-01-02", "close")]

    def test_coverage_gap_is_reported_not_failed(self, monkeypatch):
        bars = _bars(10.0, 11.0)
        result = self._run(monkeypatch, bars, bars, bars, trading_dates=DATES + ["2024-01-04"])
        assert result["status"] == "verified"
        assert result["missing_dates"] == ["2024-01-04"]

    def test_empty_reference_is_unchecked(self, monkeypatch):
        bars = _bars(10.0, 11.0)
        assert self._run(monkeypatch, [], bars, bars)["status"] == "unchecked"

    def test_missing_unadjusted_row_is_row_mismatch(self, monkeypatch):
        base = _bars(10.0, 11.0)
        result = self._run(monkeypatch, base, base[:1], base)
        assert result["status"] == "mismatch"
        assert result["mismatches"][0]["field"] == "row"


class TestValidateBatch:
    def test_short_circuits_without_token(self, monkeypatch):
        monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
        monkeypatch.setattr(ts_mod, "_pro_api", None)
        out = validation.validate_batch(
            ["000001.SZ"], {}, {"000001.SZ": ("20240102", "20240110")}
        )
        assert out["enabled"] is False
        assert "tushare" in out["reason"]

    def test_disabled_by_config(self, monkeypatch):
        out = validation.validate_batch(
            ["000001.SZ"], {}, {"000001.SZ": ("20240102", "20240110")},
            cfg={"enabled": False},
        )
        assert out["enabled"] is False
        assert out["reason"] == "validation disabled"

    def test_summarize_counts(self):
        summary = validation.summarize({
            "a.SZ": {"status": "verified"},
            "b.SZ": {"status": "mismatch", "missing_dates": ["2024-01-03"]},
            "c.SZ": {"status": "unchecked"},
        })
        assert summary["symbols_sampled"] == 3
        assert summary["verified"] == 1
        assert summary["mismatch"] == 1
        assert summary["unchecked"] == 1
        assert summary["mismatch_symbols"] == ["b.SZ"]
        assert summary["missing_date_symbols"] == ["b.SZ"]
