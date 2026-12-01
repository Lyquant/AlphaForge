"""Broker connections as preferred market-data sources."""

from __future__ import annotations

from backend.markets import quotes
from backend.trading import broker_data, brokers, connections


def _exness(name: str = "Exness data") -> dict:
    return connections.create_broker(
        name,
        broker="exness",
        market="forex",
        environment="live",
        credential_env="EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID",
        use_for_data=True,
        data_priority=10,
    )


def test_broker_with_data_capability_becomes_the_market_source():
    connection = _exness()
    try:
        quote = broker_data.quote_source("forex")
        bars = broker_data.bar_source("forex", "1d")
        assert quote and quote["provider"] == "broker"
        assert quote["broker_id"] == connection["broker_id"]
        assert bars and bars["broker_id"] == connection["broker_id"]
        resolved = quotes.resolve_feed("forex", "", broker_id=connection["broker_id"])
        assert resolved and resolved["provider"] == "broker"
        assert quotes.enabled_feed("forex")["provider"] == "broker"
    finally:
        brokers.delete_broker(connection["broker_id"])


def test_default_connection_replaces_the_paper_connection():
    connections.seed_data_defaults()
    rows = brokers.list_brokers()
    assert not any(row["broker"] == "paper" for row in rows)
    default = next(row for row in rows if row["is_default"])
    assert default["broker"] == "default"
    assert default["use_for_data"] is True
    assert broker_data.quote_source("cn_a") is not None


def test_data_source_can_be_disabled():
    connection = _exness("Exness off")
    try:
        brokers.update_broker(connection["broker_id"], use_for_data=False)
        assert broker_data.quote_source("forex") is None
    finally:
        brokers.delete_broker(connection["broker_id"])


def test_history_feed_uses_the_configured_broker(monkeypatch):
    from backend.markets import history

    connection = _exness("Exness history")
    feed = history.create_feed(
        "Forex history", "forex", provider="eastmoney", symbols="EURUSD"
    )
    captured: dict = {}

    def fake_enqueue(job_id, job_type, **kwargs):
        captured.update(kwargs)
        return {"id": job_id, "status": "queued"}

    monkeypatch.setattr(history.jobs, "enqueue_job", fake_enqueue)
    monkeypatch.setattr(history.worker, "submit", lambda job_id: None)
    try:
        history.enqueue(feed["feed_id"])
        assert captured["params"]["provider"] == "broker"
        assert captured["params"]["broker_id"] == connection["broker_id"]
    finally:
        history.delete_feed(feed["feed_id"])
        brokers.delete_broker(connection["broker_id"])


def test_on_demand_history_uses_the_configured_broker(monkeypatch):
    from backend.markets import history

    connection = _exness("Exness on demand")
    captured: dict = {}

    def fake_enqueue(job_id, job_type, **kwargs):
        captured.update(kwargs)
        return {"id": job_id, "status": "queued"}

    monkeypatch.setattr(history.jobs, "enqueue_job", fake_enqueue)
    monkeypatch.setattr(history.worker, "submit", lambda job_id: None)
    try:
        history.enqueue_symbols("forex", ["EURUSD"])
        assert captured["params"]["provider"] == "broker"
        assert captured["params"]["broker_id"] == connection["broker_id"]
    finally:
        brokers.delete_broker(connection["broker_id"])


def test_shared_eastmoney_default_fills_the_gap():
    assert connections.seed_data_defaults() == 1
    default = broker_data.quote_source("us")
    assert default and default["is_default"] is True
    bars = broker_data.bar_source("us", "1d")
    assert bars and bars["is_default"] is True
    crypto = broker_data.quote_source("crypto")
    assert crypto and crypto["is_default"] is True


def test_real_broker_beats_the_default():
    connections.seed_data_defaults()
    connection = _exness("Exness preferred")
    try:
        source = broker_data.quote_source("forex")
        assert source and source["broker_id"] == connection["broker_id"]
        assert source["is_default"] is False
    finally:
        brokers.delete_broker(connection["broker_id"])


def test_explicit_vendor_feed_beats_the_default():
    from backend.markets import quotes

    connections.seed_data_defaults()
    quotes.create_feed("US vendor", "us", provider="eastmoney")
    try:
        feed = quotes.enabled_feed("us")
        assert feed and feed["provider"] == "eastmoney"
        assert "broker_id" not in feed
    finally:
        quotes.clear_cache()


def test_eastmoney_connector_works_without_or_with_an_optional_key(monkeypatch):
    without = connections.create_broker(
        "Default no key", broker="default", market="us", environment="paper"
    )
    try:
        assert without["data_ok"] is True
        assert without["credentials_hint"] == "no credential needed"
        assert without["credential_fields"][0]["required"] is False
    finally:
        connections.delete_broker(without["broker_id"])

    monkeypatch.delenv("EASTMONEY_API_KEY", raising=False)
    with_key = connections.create_broker(
        "Default key",
        broker="default",
        market="us",
        environment="paper",
        credential_env="EASTMONEY_API_KEY",
    )
    try:
        assert with_key["data_ok"] is True
        assert "optional credential not set" in with_key["credentials_hint"]
    finally:
        connections.delete_broker(with_key["broker_id"])


def test_default_data_connection_can_be_deleted_and_restored():
    connections.seed_data_defaults()
    default = next(row for row in connections.list_brokers() if row["is_default"])
    assert connections.delete_broker(default["broker_id"]) is True
    assert broker_data.quote_source("us") is None
    assert connections.seed_data_defaults() == 0
    restored = connections.restore_data_default()
    assert restored["is_default"] is True
    assert broker_data.quote_source("us") is not None
