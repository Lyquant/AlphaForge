"""Tests for broker connections — validation, credential handling and checks."""

from __future__ import annotations

import pytest

from backend.trading import brokers


@pytest.fixture(autouse=True)
def clean_table():
    from backend.core.db import execute

    execute("TRUNCATE broker_accounts RESTART IDENTITY CASCADE")
    yield
    execute("TRUNCATE broker_accounts RESTART IDENTITY CASCADE")


def test_seed_creates_the_default_connection():
    assert brokers.seed_defaults() == 1
    assert brokers.seed_defaults() == 0
    rows = brokers.list_brokers()
    assert len(rows) == 1
    assert rows[0]["broker"] == "default"
    assert rows[0]["is_default"] is True
    assert rows[0]["credentials_present"] is False


def test_create_and_read_connection():
    record = brokers.create_broker(
        "Exness main",
        broker="exness",
        market="forex",
        environment="live",
        credential_env="EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID",
        note="primary broker",
    )
    assert record["broker_label"] == "Exness (FX/CFD)"
    assert record["status"] == "active"
    fetched = brokers.get_broker(record["broker_id"])
    assert fetched is not None
    assert fetched["note"] == "primary broker"


def test_names_are_unique():
    brokers.create_broker("Alpha")
    with pytest.raises(brokers.BrokerError):
        brokers.create_broker("Alpha")


def test_live_connection_requires_its_credential_variables():
    with pytest.raises(brokers.BrokerError, match="credential_env"):
        brokers.create_broker("Live", broker="exness", market="forex", environment="live")


def test_invalid_values_are_rejected():
    with pytest.raises(brokers.BrokerError):
        brokers.create_broker("  ")
    with pytest.raises(brokers.BrokerError):
        brokers.create_broker("X", broker="not-a-broker")
    with pytest.raises(brokers.BrokerError):
        brokers.create_broker("X", market="mars")
    with pytest.raises(brokers.BrokerError):
        brokers.create_broker("X", mode="sometimes")
    with pytest.raises(brokers.BrokerError):
        brokers.create_broker(
            "X",
            environment="live",
            broker="exness",
            market="forex",
            credential_env="not a var!",
        )


def test_credentials_are_never_returned(monkeypatch):
    monkeypatch.setenv("EXNESS_API_KEY", "super-secret-value")
    monkeypatch.setenv("EXNESS_PRIVATE_KEY", "00" * 32)
    monkeypatch.setenv("EXNESS_ACCOUNT_ID", "123")
    record = brokers.create_broker(
        "Test broker",
        broker="exness",
        market="forex",
        environment="live",
        credential_env="EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID",
    )
    assert record["credentials_present"] is True
    assert "super-secret-value" not in str(record)
    assert "EXNESS_API_KEY" in record["credential_env"]


def test_check_paper_is_ready():
    record = brokers.create_broker("Paper", broker="paper", environment="paper")
    result = brokers.check(record["broker_id"])
    assert result["ok"] is True
    assert result["data_ok"] is True
    assert result["trading_ok"] is True
    assert result["adapter"] == "paper"


def test_check_live_reports_missing_credentials(monkeypatch):
    for name in ("EXNESS_API_KEY", "EXNESS_PRIVATE_KEY", "EXNESS_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    record = brokers.create_broker(
        "Live",
        broker="exness",
        market="forex",
        environment="live",
        credential_env="EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID",
    )
    result = brokers.check(record["broker_id"])
    assert result["ok"] is False
    assert result["data_ok"] is False
    assert result["trading_ok"] is False
    assert "not set" in result["detail"]


def test_disabled_connection_is_not_ready():
    record = brokers.create_broker("Paper 2", broker="paper", environment="paper")
    brokers.update_broker(record["broker_id"], status="disabled")
    assert brokers.check(record["broker_id"])["ok"] is False


def test_update_and_delete():
    record = brokers.create_broker("Temp", broker="paper", environment="paper")
    updated = brokers.update_broker(record["broker_id"], name="Temp renamed", note="changed")
    assert updated is not None
    assert updated["name"] == "Temp renamed"
    assert updated["note"] == "changed"
    assert brokers.delete_broker(record["broker_id"]) is True
    assert brokers.get_broker(record["broker_id"]) is None


def test_update_rejects_bad_status():
    record = brokers.create_broker("Temp", broker="paper", environment="paper")
    with pytest.raises(brokers.BrokerError):
        brokers.update_broker(record["broker_id"], status="exploded")


def test_update_unknown_returns_none():
    assert brokers.update_broker("brk-missing", name="x") is None


def test_exness_connection_is_offered_and_validated(monkeypatch):
    monkeypatch.setenv("EXNESS_API_KEY", "exnsk-test")
    monkeypatch.setenv("EXNESS_PRIVATE_KEY", "00" * 32)
    monkeypatch.setenv("EXNESS_ACCOUNT_ID", "25000003341")
    record = brokers.create_broker(
        "Exness data",
        broker="exness",
        market="forex",
        mode="live",
        credential_env="EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID",
    )
    assert record["credentials_present"] is True
    assert record["broker_label"] == "Exness (FX/CFD)"
    assert "super" not in str(record)
    brokers.delete_broker(record["broker_id"])


def test_exness_check_reports_missing_variables(monkeypatch):
    for name in ("EXNESS_API_KEY", "EXNESS_PRIVATE_KEY", "EXNESS_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    record = brokers.create_broker(
        "Exness broken",
        broker="exness",
        market="forex",
        mode="live",
        credential_env="EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID",
    )
    result = brokers.check(record["broker_id"])
    assert result["ok"] is False
    assert "$EXNESS_API_KEY is not set" in result["detail"]
    brokers.delete_broker(record["broker_id"])


def test_exness_check_verifies_credentials(monkeypatch):
    monkeypatch.setenv("EXNESS_API_KEY", "exnsk-test")
    monkeypatch.setenv("EXNESS_PRIVATE_KEY", "00" * 32)
    monkeypatch.setenv("EXNESS_ACCOUNT_ID", "123")
    monkeypatch.setattr(
        "backend.markets.providers.exness.access_point",
        lambda: "https://ap.test",
    )
    record = brokers.create_broker(
        "Exness ok",
        broker="exness",
        market="forex",
        mode="live",
        credential_env="EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID",
    )
    result = brokers.check(record["broker_id"])
    assert result["ok"] is True
    assert "market-data connection only" in result["detail"]
    assert result["adapter"] is None
    brokers.delete_broker(record["broker_id"])


def test_mode_is_derived_from_the_connection_environment():
    env = "EXNESS_API_KEY,EXNESS_PRIVATE_KEY,EXNESS_ACCOUNT_ID"
    demo = brokers.create_broker(
        "Exness demo", broker="exness", market="forex", environment="demo", credential_env=env
    )
    live = brokers.create_broker(
        "Exness live", broker="exness", market="forex", environment="live", credential_env=env
    )
    assert demo["mode"] == "paper"
    assert demo["environment"] == "demo"
    assert demo["live"] is False
    assert live["mode"] == "live"
    assert live["live"] is True


def test_account_can_execute_through_its_paper_connection():
    from backend.trading import service
    from backend.trading.adapters import PaperAdapter, adapter_for

    connection = brokers.create_broker("Paper X", broker="paper", environment="paper")
    account = service.create_account(
        "paper-x-account", initial_cash=10_000.0, broker_id=connection["broker_id"]
    )
    try:
        fetched = service.get_account(account["account_id"])
        assert fetched["mode"] == "paper"
        assert fetched["environment"] == "paper"
        assert fetched["adapter_key"] == "paper"
        assert fetched["executable"] is True
        assert isinstance(adapter_for(fetched), PaperAdapter)
    finally:
        service.delete_account(account["account_id"])
        brokers.delete_broker(connection["broker_id"])


def test_a_referenced_connection_cannot_change_venue_or_be_deleted():
    from backend.trading import service

    connection = brokers.create_broker("Paper Y", broker="paper", environment="paper")
    account = service.create_account(
        "paper-y-account", initial_cash=10_000.0, broker_id=connection["broker_id"]
    )
    try:
        with pytest.raises(brokers.BrokerError, match="used by an account"):
            brokers.update_broker(connection["broker_id"], market="us")
        with pytest.raises(brokers.BrokerError, match="used by an account"):
            brokers.delete_broker(connection["broker_id"])
    finally:
        service.delete_account(account["account_id"])
        brokers.delete_broker(connection["broker_id"])
