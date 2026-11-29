"""Exness Trader API provider (signed Ed25519)."""

from __future__ import annotations

import base64
import json
from datetime import date

import pandas as pd
import pytest

from backend.markets.providers import exness

CANDLE_TIME = "2026-11-27T00:00:00+00:00"


def _keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    seed = key.private_bytes_raw()
    public = key.public_key().public_bytes_raw()
    return pem, (seed + public).hex(), seed, public


def test_load_signing_key_accepts_pem_and_hex():
    pem, hexkey, _, _ = _keypair()
    assert exness.load_signing_key(pem) is not None
    assert exness.load_signing_key(hexkey) is not None


def test_load_signing_key_rejects_tampered_hex():
    _, hexkey, _, public = _keypair()
    bad = hexkey[:64] + public[::-1].hex()
    with pytest.raises(exness.ExnessAuthError):
        exness.load_signing_key(bad)


def test_load_signing_key_rejects_garbage():
    with pytest.raises(exness.ExnessAuthError):
        exness.load_signing_key("not-a-key")


def test_filter_symbols_keeps_spot_fx_and_metals():
    names = [
        "EURUSD",
        "USDJPY",
        "XAUUSD",
        "XAGUSD",
        "USDCNH",
        "USDCAC",
        "USDJPC",
        "GBPGBC",
        "EURCHC",
        "IDRIDC",
        "BTCUSD",
        "US30",
        "US500",
        "ETHBTC",
        "eurusd",
    ]
    assert exness.filter_symbols(names) == [
        "EURUSD",
        "USDCNH",
        "USDJPY",
        "XAGUSD",
        "XAUUSD",
    ]


def test_list_instruments_maps_rows(monkeypatch):
    monkeypatch.setattr(exness, "_get_credentials", lambda: ("exnsk-test", None, "123"))
    monkeypatch.setattr(exness, "access_point", lambda: "https://ap.test")
    monkeypatch.setattr(
        exness, "_signed_get", lambda base, path: {"instruments": ["EURUSD", "USDCAC"]}
    )
    rows = exness.list_instruments()
    assert [row["symbol"] for row in rows] == ["EURUSD"]
    assert rows[0]["source"] == "exness"
    assert rows[0]["exchange_id"] == "EXNESS"


def _stub_fetch(monkeypatch, pages: dict[str, list[dict]]):
    monkeypatch.setattr(exness, "_get_credentials", lambda: ("exnsk-test", None, "123"))
    monkeypatch.setattr(exness, "access_point", lambda: "https://ap.test")
    monkeypatch.setattr(exness, "max_candles_per_request", lambda: 800)

    def fake_signed_get(base: str, path: str):
        assert path.startswith("/v1/market-data/accounts/123/candles?")
        for needle, candles in pages.items():
            if needle in path:
                return {"candles": candles}
        raise AssertionError(f"unexpected path {path}")

    monkeypatch.setattr(exness, "_signed_get", fake_signed_get)


def test_fetch_daily_builds_standard_columns(monkeypatch):
    candles = [
        {
            "time": CANDLE_TIME,
            "open": 100.0,
            "high": 110.0,
            "low": 95.0,
            "close": 105.0,
            "volume": 340.0,
        },
        {
            "time": "2026-11-28T00:00:00+00:00",
            "open": 105.0,
            "high": 112.0,
            "low": 96.0,
            "close": 110.5,
            "volume": 350.0,
        },
    ]
    _stub_fetch(monkeypatch, {"timeframe=D1": candles})
    frame = exness.fetch_daily("XAUUSD", date(2026, 11, 27), date(2026, 11, 28))
    assert list(frame.index) == [
        pd.Timestamp("2026-11-27"),
        pd.Timestamp("2026-11-28"),
    ]
    last = frame.iloc[-1]
    assert last["adjusted_close"] == pytest.approx(110.5)
    assert last["pre_close"] == pytest.approx(105.0)
    assert last["pct_chg"] == pytest.approx(110.5 / 105.0 * 100 - 100)
    assert (frame["factor"] == 1.0).all()
    assert (frame["close"] == frame["adjusted_close"]).all()


def test_fetch_daily_paginates_past_the_limit(monkeypatch):
    page_one = [
        {
            "time": "2026-11-27T00:00:00+00:00",
            "open": 1.0,
            "high": 1.1,
            "low": 0.9,
            "close": 1.05,
            "volume": 10.0,
        }
    ]
    page_two = [
        {
            "time": "2026-11-30T00:00:00+00:00",
            "open": 1.05,
            "high": 1.2,
            "low": 1.0,
            "close": 1.1,
            "volume": 12.0,
        }
    ]
    seen: list[str] = []
    _stub_fetch(monkeypatch, {"from=2026-11-27": page_one, "from=2026-11-28": page_two})

    original = exness._signed_get

    def counting(base: str, path: str) -> dict:
        seen.append(path)
        return dict(original(base, path))

    monkeypatch.setattr(exness, "_signed_get", counting)
    frame = exness.fetch_daily("EURUSD", date(2026, 11, 27), date(2026, 11, 30), interval="1d")
    assert len(seen) >= 2
    assert len(frame) == 2


def test_fetch_quote_reads_bid_ask(monkeypatch):
    _stub_fetch(
        monkeypatch,
        {
            "timeframe=M1": [
                {
                    "time": "2026-11-27T12:00:00+00:00",
                    "bid": {"open": 105.0, "high": 106.0, "low": 104.0, "close": 105.5},
                    "ask": {"open": 105.1, "high": 106.1, "low": 104.1, "close": 105.6},
                    "volume": 7.0,
                }
            ]
        },
    )
    quote = exness.fetch_quote("XAUUSD")
    assert quote["price"] == pytest.approx(105.5)
    assert quote["bid"] == pytest.approx(105.5)
    assert quote["ask"] == pytest.approx(105.6)


def test_fetch_quote_fails_when_market_closed(monkeypatch):
    _stub_fetch(monkeypatch, {"timeframe=M1": []})
    with pytest.raises(exness.ExnessError):
        exness.fetch_quote("XAUUSD")


def test_signed_request_payload_shape(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(exness, "_get_credentials", lambda: ("exnsk-test", key, "123"))
    seen: dict = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"ok": True}).encode()

    def fake_urlopen(request, timeout=None):
        for name, value in request.header_items():
            seen[name] = value
        seen["url"] = request.full_url
        return FakeResponse()

    import urllib.request as urllib_request

    monkeypatch.setattr(urllib_request, "urlopen", fake_urlopen)
    payload = exness._signed_get("https://ap.test", "/v1/trading/access-point?account_id=123")
    assert payload == {"ok": True}
    headers = {
        name.lower(): value for name, value in seen.items() if str(name).lower().startswith("exn-")
    }
    assert headers["exn-api-key"] == "exnsk-test"
    assert headers["exn-sign-version"] == "1"
    assert headers["exn-idempotency-key"] == ""
    data = json.loads(base64.urlsafe_b64decode(headers["exn-data"] + "=="))
    assert data["path"] == "/v1/trading/access-point?account_id=123"
    assert data["method"] == "GET"
    assert data["body_hash"] == exness.EMPTY_BODY_HASH
    assert data["sign_version"] == 1
    signature = base64.urlsafe_b64decode(headers["exn-sign"] + "==")
    key.public_key().verify(signature, base64.urlsafe_b64decode(headers["exn-data"] + "=="))
