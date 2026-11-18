"""Trading API — accounts, positions, orders and the paper-trading step."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.auth_tokens import SCOPE_READ, SCOPE_TRADE, require_scope
from backend.trading import brokers, runner, service
from backend.trading.service import TradingError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/trading", tags=["trading"])


class AccountBody(BaseModel):
    name: str
    market: str = "cn_a"
    initial_cash: float = 1_000_000.0
    strategy_id: str = ""
    max_order_value: float = 100_000.0
    max_positions: int = 20
    broker_id: str = ""


class AccountUpdate(BaseModel):
    name: str | None = None
    status: str | None = None
    market: str | None = None
    strategy_id: str | None = None
    max_order_value: float | None = None
    max_positions: int | None = None
    broker_id: str | None = None


@router.get("/accounts", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_accounts():
    accounts = service.list_accounts()
    return {"accounts": accounts, "total": len(accounts)}


@router.post("/accounts", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def create_account(body: AccountBody):
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="account name must not be empty")
    if service.get_account_by_name(body.name):
        raise HTTPException(status_code=409, detail="an account with that name already exists")
    try:
        account = service.create_account(
            body.name,
            initial_cash=body.initial_cash,
            market=body.market,
            strategy_id=body.strategy_id,
            max_order_value=body.max_order_value,
            max_positions=body.max_positions,
            broker_id=body.broker_id,
        )
    except TradingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    service.audit(account["account_id"], "account_created", {"initial_cash": body.initial_cash})
    return {"account": account}


@router.get("/accounts/{account_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_account(account_id: str):
    account = service.get_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    snapshot = runner.account_snapshot(account)
    snapshot["orders"] = service.list_orders(account_id, limit=50)
    return snapshot


@router.patch("/accounts/{account_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def update_account(account_id: str, body: AccountUpdate):
    account = service.get_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    if body.status and body.status not in service.ACCOUNT_STATUSES:
        raise HTTPException(status_code=400, detail=f"status must be one of {list(service.ACCOUNT_STATUSES)}")
    updated = service.update_account(
        account_id,
        name=body.name,
        status=body.status,
        market=body.market,
        strategy_id=body.strategy_id,
        max_order_value=body.max_order_value,
        max_positions=body.max_positions,
        broker_id=body.broker_id,
    )
    if body.status:
        service.audit(account_id, f"account_{body.status}", {})
    return {"account": updated}


@router.delete("/accounts/{account_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def delete_account(account_id: str):
    if not service.delete_account(account_id):
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    return {"status": "deleted", "account_id": account_id}


@router.post("/accounts/{account_id}/run", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def run_account(account_id: str):
    """Re-form the portfolio once against the latest bar."""
    try:
        result = runner.step(account_id)
    except TradingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("trading step failed: %s", exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc
    return result


# ── broker connections (Settings → Accounts) ───────────────────────────


class BrokerBody(BaseModel):
    name: str
    broker: str = "paper"
    market: str = "cn_a"
    mode: str = "paper"
    credential_env: str = ""
    endpoint: str = ""
    note: str = ""


class BrokerUpdate(BaseModel):
    name: str | None = None
    broker: str | None = None
    market: str | None = None
    mode: str | None = None
    credential_env: str | None = None
    endpoint: str | None = None
    status: str | None = None
    note: str | None = None


@router.get("/brokers", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_brokers():
    """Configured broker connections and whether their credentials are present."""
    return {
        "brokers": brokers.list_brokers(),
        "brokers_available": [
            {"value": key, "label": label} for key, label in brokers.BROKER_LABELS.items()
        ],
        "modes": list(brokers.MODES),
        "markets": list(brokers.MARKETS),
    }


@router.post("/brokers", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def create_broker(body: BrokerBody):
    """Add a broker connection. The secret itself never comes through this API."""
    try:
        record = brokers.create_broker(
            body.name,
            broker=body.broker,
            market=body.market,
            mode=body.mode,
            credential_env=body.credential_env,
            endpoint=body.endpoint,
            note=body.note,
        )
    except brokers.BrokerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    service.audit("", "broker_created", {"name": record["name"], "mode": record["mode"]})
    return {"broker": record}


@router.patch("/brokers/{broker_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def update_broker(broker_id: str, body: BrokerUpdate):
    try:
        record = brokers.update_broker(broker_id, **body.model_dump(exclude_none=True))
    except brokers.BrokerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown broker connection '{broker_id}'")
    service.audit("", "broker_updated", {"name": record["name"], "status": record["status"]})
    return {"broker": record}


@router.delete("/brokers/{broker_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def delete_broker(broker_id: str):
    if not brokers.delete_broker(broker_id):
        raise HTTPException(status_code=404, detail=f"unknown broker connection '{broker_id}'")
    service.audit("", "broker_deleted", {"broker_id": broker_id})
    return {"status": "deleted", "broker_id": broker_id}


@router.post("/brokers/{broker_id}/check", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def check_broker(broker_id: str):
    """Report whether this connection is complete; never sends an order."""
    try:
        return brokers.check(broker_id)
    except brokers.BrokerError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/orders", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_orders(account_id: str = "", limit: int = Query(200, ge=1, le=1000)):
    orders = service.list_orders(account_id, limit=limit)
    return {"orders": orders, "total": len(orders)}


@router.get("/audit", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_audit(account_id: str = "", limit: int = Query(100, ge=1, le=1000)):
    entries = service.list_audit(account_id, limit=limit)
    return {"audit": entries, "total": len(entries)}


__all__ = ["router"]
