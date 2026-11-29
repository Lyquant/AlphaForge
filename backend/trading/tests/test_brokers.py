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


def test_seed_creates_one_paper_connection():
    assert brokers.seed_defaults() == 1
    assert brokers.seed_defaults() == 0
    rows = brokers.list_brokers()
    assert len(rows) == 1
    assert rows[0]["broker"] == "paper"
    assert rows[0]["credentials_present"] is False


def test_create_and_read_connection():
    record = brokers.create_broker(
        "CITIC main",
        broker="citic",
        mode="live",
        credential_env="BROKER_CITIC_KEY",
        note="primary broker",
    )
    assert record["broker_label"] == "CITIC Securities"
    assert record["status"] == "active"
    fetched = brokers.get_broker(record["broker_id"])
    assert fetched is not None
    assert fetched["note"] == "primary broker"


def test_names_are_unique():
    brokers.create_broker("Alpha")
    with pytest.raises(brokers.BrokerError):
        brokers.create_broker("Alpha")


def test_live_connection_requires_a_credential_variable():
    with pytest.raises(brokers.BrokerError, match="environment variable"):
        brokers.create_broker("Live", broker="htsc", mode="live")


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
        brokers.create_broker("X", mode="live", broker="citic", credential_env="not a var!")


def test_credentials_are_never_returned(monkeypatch):
    monkeypatch.setenv("BROKER_TEST_KEY", "super-secret-value")
    record = brokers.create_broker(
        "Test broker", broker="citic", mode="live", credential_env="BROKER_TEST_KEY"
    )
    assert record["credentials_present"] is True
    assert "super-secret-value" not in str(record)
    assert record["credential_env"] == "BROKER_TEST_KEY"


def test_check_paper_is_ready():
    record = brokers.create_broker("Paper", broker="paper", mode="paper")
    result = brokers.check(record["broker_id"])
    assert result["ok"] is True
    assert result["adapter"] == "paper"


def test_check_live_reports_missing_adapter(monkeypatch):
    monkeypatch.delenv("BROKER_MISSING_KEY", raising=False)
    record = brokers.create_broker(
        "Live", broker="citic", mode="live", credential_env="BROKER_MISSING_KEY"
    )
    result = brokers.check(record["broker_id"])
    assert result["ok"] is False
    assert "not set" in result["detail"]
    assert "no live adapter" in result["detail"]


def test_disabled_connection_is_not_ready():
    record = brokers.create_broker("Paper 2", broker="paper", mode="paper")
    brokers.update_broker(record["broker_id"], status="disabled")
    assert brokers.check(record["broker_id"])["ok"] is False


def test_update_and_delete():
    record = brokers.create_broker("Temp", broker="paper", mode="paper")
    updated = brokers.update_broker(record["broker_id"], name="Temp renamed", note="changed")
    assert updated is not None
    assert updated["name"] == "Temp renamed"
    assert updated["note"] == "changed"
    assert brokers.delete_broker(record["broker_id"]) is True
    assert brokers.get_broker(record["broker_id"]) is None


def test_update_rejects_bad_status():
    record = brokers.create_broker("Temp", broker="paper", mode="paper")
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
