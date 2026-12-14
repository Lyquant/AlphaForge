"""Sina / Tencent free realtime A-share quote parsers."""

from __future__ import annotations

import pytest

from backend.markets.providers import sina, tencent

SINA = (
    'var hq_str_sh600000="浦发银行,10.680,10.700,10.870,10.880,10.600,'
    '10.860,10.870,100866741,1080161854.000,49300,10.860,40200,10.850,'
    '2500,10.830,1700,10.810,23900,10.800,143872,10.870,597828,10.880,'
    '341700,10.890,836543,10.900,139700,10.910,2026-11-20,15:31:40,00";'
)
TENCENT = (
    'v_sh600000="1~浦发银行~600000~10.87~10.70~10.68~1008667~510423~498245~'
    '10.86~493~10.85~402~10.83~25~10.81~17~10.80~239~10.87~1439~10.88~'
    '5978~10.89~3417~10.90~8365~10.91~1397~~20261120153129~0.17~1.59~'
    '10.88~10.60~10.87/1008667/1080161854~1008667~108016~0.30";'
)


def test_sina_exchange_symbol():
    assert sina.exchange_symbol("600000.SH") == "sh600000"
    assert sina.exchange_symbol("000001.SZ") == "sz000001"
    with pytest.raises(sina.SinaError):
        sina.exchange_symbol("AAPL")


def test_sina_quote_parses_gbk_fields(monkeypatch):
    monkeypatch.setattr(sina, "_get_text", lambda exchange: SINA)
    quote = sina.fetch_quote("600000.SH")
    assert quote["name"] == "浦发银行"
    assert quote["price"] == pytest.approx(10.87)
    assert quote["prev_close"] == pytest.approx(10.70)
    assert quote["change_pct"] == pytest.approx((10.87 / 10.70 - 1) * 100)
    assert quote["volume"] == pytest.approx(100_866_741)
    assert quote["amount"] == pytest.approx(1_080_161_854)
    assert quote["as_of"] is not None


def test_tencent_quote_parses_gbk_fields(monkeypatch):
    monkeypatch.setattr(tencent, "_get_text", lambda exchange: TENCENT)
    quote = tencent.fetch_quote("600000.SH")
    assert quote["name"] == "浦发银行"
    assert quote["price"] == pytest.approx(10.87)
    assert quote["prev_close"] == pytest.approx(10.70)
    assert quote["change_pct"] == pytest.approx(1.59)
    assert quote["volume"] == pytest.approx(100_866_700)
    assert quote["amount"] == pytest.approx(1_080_160_000)
    assert quote["as_of"] is not None


def test_empty_sina_payload_is_an_error(monkeypatch):
    monkeypatch.setattr(sina, "_get_text", lambda exchange: 'var hq_str_sh600000="";')
    with pytest.raises(sina.SinaError):
        sina.fetch_quote("600000.SH")


def test_sina_fx_quote_parses(monkeypatch):
    line = (
        'var hq_str_fx_seurusd="22:02:09,1.099100,1.099300,1.096600,44,'
        '1.096600,1.100000,1.095600,1.099100,欧元兑美元即期汇率,0.230000,'
        '0.002500,0.004012,,1.207800,1.095400,,2026-11-20";'
    )
    monkeypatch.setattr(sina, "_get_text", lambda exchange: line)
    quote = sina.fetch_fx_quote("EURUSD")
    assert quote["price"] == pytest.approx(1.0991)
    assert quote["prev_close"] == pytest.approx(1.0966)
    assert quote["change"] == pytest.approx(0.0025)
    assert quote["change_pct"] == pytest.approx(0.23)
    assert quote["as_of"] is not None


@pytest.mark.market_integration
def test_forex_falls_back_to_sina_when_eastmoney_fails(monkeypatch):
    from backend.markets import quotes
    from backend.markets.providers import eastmoney

    def fail(*args, **kwargs):
        raise eastmoney.ProviderError("blocked")

    monkeypatch.setattr(eastmoney, "fetch_quote", fail)
    monkeypatch.setattr(
        sina,
        "fetch_fx_quote",
        lambda symbol: {"symbol": symbol, "price": 1.1, "source": "sina"},
    )
    feed = {"feed_id": "qf-x", "market": "forex", "provider": "eastmoney"}
    quote = quotes._fetch_with_fallback(feed, "EURUSD")
    assert quote["price"] == pytest.approx(1.1)
    assert quote["source"] == "sina"


def test_sina_us_quote_parses(monkeypatch):
    line = (
        'var hq_str_gb_aapl="苹果,342.5600,-1.90,2026-11-21 09:17:17,'
        '-6.6500,352.8650,354.3400,340.5600,360.8300,242.3500,80692545,'
        '39238490,4978144265577,8.30,41.270000,0.00,0.00,0.00,0.00,'
        '14532181999,63,344.8700,0.67,2.31,Nov 20 08:01PM EST,'
        'Nov 20 04:00PM EST,349.2100,8501945,1,2026";'
    )
    monkeypatch.setattr(sina, "_get_text", lambda exchange: line)
    quote = sina.fetch_us_quote("AAPL")
    assert quote["price"] == pytest.approx(342.56)
    assert quote["prev_close"] == pytest.approx(349.21)
    assert quote["change_pct"] == pytest.approx(-1.90)
    assert quote["volume"] == pytest.approx(80_692_545)
    assert quote["as_of"] is not None


def test_tencent_us_quote_parses(monkeypatch):
    line = (
        'v_usAAPL="200~苹果~AAPL.OQ~342.56~349.21~352.87~80692545~0~0~'
        '344.80~360~0~0~0~0~0~0~0~0~345.00~3920~0~0~0~0~0~0~0~0~'
        '~2026-11-20 16:00:04~-6.65~-1.90~354.34~340.56~USD~80692545~'
        '27861297225~0.56~38.15";'
    )
    monkeypatch.setattr(tencent, "_get_text", lambda exchange: line)
    quote = tencent.fetch_us_quote("AAPL")
    assert quote["price"] == pytest.approx(342.56)
    assert quote["prev_close"] == pytest.approx(349.21)
    assert quote["change_pct"] == pytest.approx(-1.90)
    assert quote["volume"] == pytest.approx(80_692_545)
    assert quote["as_of"] is not None


def test_us_falls_back_to_sina_when_eastmoney_fails(monkeypatch):
    from backend.markets import quotes
    from backend.markets.providers import eastmoney

    def fail(*args, **kwargs):
        raise eastmoney.ProviderError("blocked")

    monkeypatch.setattr(eastmoney, "fetch_quote", fail)
    monkeypatch.setattr(
        sina, "fetch_us_quote", lambda symbol: {"symbol": symbol, "price": 1.0}
    )
    feed = {"feed_id": "qf-us", "market": "us", "provider": "eastmoney"}
    quote = quotes._fetch_with_fallback(feed, "AAPL")
    assert quote["price"] == pytest.approx(1.0)
    assert quote["source"] == "sina"
