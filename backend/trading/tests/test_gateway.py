"""Gateway, reconcile and provider-registry behaviour."""

from __future__ import annotations

from backend.trading import brokers, gateway, reconcile, service


def test_unsupported_provider_cannot_be_connected():
    import pytest

    with pytest.raises(brokers.BrokerError, match="not supported"):
        brokers.create_broker(
            "CITIC",
            broker="citic",
            market="cn_a",
            environment="live",
            credential_env="CITIC_API_KEY",
        )


def test_gateway_records_a_fill_with_broker_ids():
    account = service.create_account("gw-paper", initial_cash=10_000.0)
    try:
        intent = service.create_intent(
            instance_id="",
            account_id=account["account_id"],
            symbol="600000.SH",
            side="buy",
            quantity=100,
            source="manual",
            reason="test",
        )
        order_id = service.create_pending_order(
            account["account_id"],
            intent_id=intent["intent_id"],
            instance_id="",
            strategy_id="",
            market="cn_a",
            trade_date="2026-11-24",
            symbol="600000.SH",
            side="buy",
            shares=100,
            price=10.0,
            reason="test",
        )
        gateway.record_fill(
            order_id,
            quantity=100,
            price=10.0,
            fee=1.0,
            broker_order_id="venue-1",
            broker_fill_id="fill-1",
        )
        fills = service.list_fills(order_id)
        assert fills and fills[0]["broker_fill_id"] == "fill-1"
        assert fills[0]["broker_order_id"] == "venue-1"
    finally:
        service.delete_account(account["account_id"])


def test_paper_reconcile_is_clean():
    account = service.create_account("recon-paper", initial_cash=10_000.0)
    try:
        service.set_position(account["account_id"], "cn_a", "600000.SH", 100, 10.0, 10.0)
        result = reconcile.reconcile_account(account["account_id"])
        assert result["differences"] == []
        assert result["applied"] is False
    finally:
        service.delete_account(account["account_id"])
