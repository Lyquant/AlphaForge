"""Trading API — accounts, positions, orders and the paper-trading step."""

from __future__ import annotations

import csv
import io
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.auth_tokens import (
    SCOPE_READ,
    SCOPE_TRADE,
    request_identity,
    require_scope,
)
from backend.core import idempotency, jobs, worker
from backend.trading import (
    brokers,
    matcher,
    overview,
    plans,
    portfolio_plans,
    reservations,
    runner,
    runtime,
    service,
    snapshots,
)
from backend.trading.adapters import describe_broker
from backend.trading.service import TradingError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/trading", tags=["trading"])


def _enqueue_trade(
    job_type: str,
    params: dict,
    *,
    dedupe_key: str = "",
    priority: int = 40,
) -> JSONResponse:
    job_id = jobs.new_job_id(f"cj-{job_type}")
    try:
        jobs.enqueue_job(
            job_id,
            job_type,
            params=params,
            dedupe_key=dedupe_key,
            priority=priority,
            max_attempts=2,
        )
    except jobs.JobConflict as exc:
        return JSONResponse(
            status_code=202,
            content={"status": "queued", "job_id": exc.job_id, "deduplicated": True},
        )
    worker.submit(job_id)
    return JSONResponse(status_code=202, content={"status": "queued", "job_id": job_id})


class AccountBody(BaseModel):
    name: str
    market: str = "cn_a"
    initial_cash: float = 1_000_000.0
    strategy_id: str = ""
    instance_id: str = ""
    max_order_value: float = 100_000.0
    max_positions: int = 20
    connection_id: str = ""
    broker_id: str = ""  # legacy alias for connection_id
    quote_feed_id: str = ""


class AccountUpdate(BaseModel):
    name: str | None = None
    status: str | None = None
    market: str | None = None
    strategy_id: str | None = None
    instance_id: str | None = None
    cash: float | None = None
    max_order_value: float | None = None
    max_positions: int | None = None
    connection_id: str | None = None
    broker_id: str | None = None  # legacy alias for connection_id
    quote_feed_id: str | None = None


def _resolve_scope(market: str, strategy_id: str, instance_id: str) -> tuple[str, str]:
    """Derive and validate the account's market/strategy against its instance.

    An instance pins the strategy source and the market; a bare strategy pins
    its own market. A conflicting pair is a client error rather than something
    the runtime should discover later.
    """
    if instance_id:
        from backend.strategies import instances as instances_service

        instance = instances_service.get(instance_id)
        if not instance:
            raise HTTPException(status_code=400, detail=f"unknown instance '{instance_id}'")
        source_id = str(instance["source_id"])
        if strategy_id and strategy_id != source_id:
            raise HTTPException(
                status_code=400,
                detail="strategy_id does not match the instance's source strategy",
            )
        instance_market = str(instance["market"])
        if market and market != instance_market:
            raise HTTPException(
                status_code=400,
                detail=f"market must match the instance market '{instance_market}'",
            )
        return instance_market, source_id
    if strategy_id:
        from backend.strategies import service as strategy_service

        try:
            spec = strategy_service.load_spec(strategy_id)
        except Exception as exc:  # noqa: BLE001 - invalid or uncompiled source
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if market and market != spec.market:
            raise HTTPException(
                status_code=400,
                detail=f"market must match the strategy market '{spec.market}'",
            )
        return spec.market, strategy_id
    return market, strategy_id


@router.get("/overview", dependencies=[Depends(require_scope(SCOPE_READ))])
def trading_overview():
    return overview.snapshot()


@router.get("/fleet", dependencies=[Depends(require_scope(SCOPE_READ))])
def trading_fleet(mode: str = ""):
    if mode and mode not in ("paper", "live"):
        raise HTTPException(status_code=400, detail="mode must be 'paper' or 'live'")
    return overview.fleet(mode)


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
    market, strategy_id = _resolve_scope(body.market, body.strategy_id, body.instance_id)
    try:
        account = service.create_account(
            body.name,
            initial_cash=body.initial_cash,
            market=market,
            strategy_id=strategy_id,
            instance_id=body.instance_id,
            max_order_value=body.max_order_value,
            max_positions=body.max_positions,
            broker_id=body.connection_id or body.broker_id,
            quote_feed_id=body.quote_feed_id,
        )
    except TradingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    service.audit(
        account["account_id"],
        "account_created",
        {
            "initial_cash": body.initial_cash,
            "connection_id": account.get("broker_id") or "",
        },
    )
    return {"account": account}


@router.get("/accounts/{account_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_account(account_id: str):
    account = service.get_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    snapshot = runner.account_snapshot(account)
    snapshot["orders"] = matcher.annotate_waiting(
        service.list_orders(account_id, limit=50, offset=0)
    )
    snapshot["orders_total"] = service.count_orders(account_id)
    return snapshot


@router.patch("/accounts/{account_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def update_account(account_id: str, body: AccountUpdate):
    account = service.get_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    if body.status and body.status not in service.ACCOUNT_STATUSES:
        raise HTTPException(
            status_code=400, detail=f"status must be one of {list(service.ACCOUNT_STATUSES)}"
        )
    market = body.market
    strategy_id = body.strategy_id
    if body.market is not None or body.strategy_id is not None or body.instance_id is not None:
        requested_market = body.market if body.market is not None else account.get("market") or ""
        requested_strategy = (
            body.strategy_id if body.strategy_id is not None else account.get("strategy_id") or ""
        )
        requested_instance = (
            body.instance_id if body.instance_id is not None else account.get("instance_id") or ""
        )
        market, strategy_id = _resolve_scope(
            requested_market, requested_strategy, requested_instance
        )
    updated = service.update_account(
        account_id,
        name=body.name,
        status=body.status,
        market=market,
        strategy_id=strategy_id,
        instance_id=body.instance_id,
        cash=body.cash,
        max_order_value=body.max_order_value,
        max_positions=body.max_positions,
        broker_id=(
            body.connection_id
            if body.connection_id is not None
            else body.broker_id
        ),
        quote_feed_id=body.quote_feed_id,
    )
    if body.status:
        service.audit(account_id, f"account_{body.status}", {})
    return {"account": updated}


@router.get(
    "/accounts/{account_id}/statement.csv", dependencies=[Depends(require_scope(SCOPE_READ))]
)
def account_statement(account_id: str):
    if not service.get_account(account_id):
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["time", "kind", "symbol", "side", "quantity", "price", "fee", "cash_flow"])
    for row in service.statement_rows(account_id):
        stamp = row.get("at")
        writer.writerow(
            [
                stamp.isoformat()
                if stamp is not None and hasattr(stamp, "isoformat")
                else (stamp or ""),
                row.get("kind") or "",
                row.get("symbol") or "",
                row.get("side") or "",
                row.get("quantity") if row.get("quantity") is not None else "",
                row.get("price") if row.get("price") is not None else "",
                row.get("fee") or 0,
                round(float(row.get("cash_flow") or 0.0), 6),
            ]
        )
    return Response(
        buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{account_id}-statement.csv"'},
    )


@router.post("/accounts/{account_id}/cash", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def adjust_account_cash(account_id: str, body: CashAdjustment):
    try:
        account = service.adjust_cash(account_id, body.amount, body.note)
    except service.TradingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"account": account}


@router.post("/accounts/{account_id}/reconcile", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def reconcile_account(account_id: str, apply: bool = False):
    """Compare the venue snapshot with the local mirror (optionally apply it)."""
    from backend.trading import reconcile

    try:
        return reconcile.reconcile_account(account_id, apply=apply)
    except Exception as exc:  # noqa: BLE001 - surface a broker/account error
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/accounts/{account_id}/sync", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def sync_account(account_id: str):
    """Pull fills from the venue and persist any missing ones."""
    from backend.trading import gateway

    account = service.get_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    try:
        fills = gateway.sync_fills(account)
    except Exception as exc:  # noqa: BLE001 - surface a broker error
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"account_id": account_id, "fills": len(fills)}


@router.delete("/accounts/{account_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def delete_account(account_id: str):
    if not service.delete_account(account_id):
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    return {"status": "deleted", "account_id": account_id}


@router.post("/accounts/{account_id}/run", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def run_account(account_id: str, request: Request, sync: bool = False):
    """Re-form the portfolio once against the latest bar (a job by default)."""
    key = request.headers.get("Idempotency-Key", "").strip()
    project = request_identity(request).project_name or "anonymous"
    stored_key = f"{account_id}:{key}" if key else ""
    digest = idempotency.request_hash({"account_id": account_id})
    try:
        claimed, prior = idempotency.claim(project, "trading.run", stored_key, request_hash=digest)
    except idempotency.IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not claimed:
        if prior is not None:
            return {**prior, "idempotent_replay": True}
        raise HTTPException(
            status_code=409, detail="a request with this idempotency key is in progress"
        )
    if not sync:
        account = service.get_account(account_id)
        if not account:
            idempotency.release(project, "trading.run", stored_key)
            raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
        if account["status"] != "active":
            idempotency.release(project, "trading.run", stored_key)
            raise HTTPException(
                status_code=409,
                detail=f"account is {account['status']}; resume it before rebalancing",
            )
        payload: dict = {
            "status": "queued",
            "job_id": "",
            "account_id": account_id,
        }
        job_id = jobs.new_job_id("cj-step")
        try:
            jobs.enqueue_job(
                job_id,
                "trading_step",
                params={"account_id": account_id},
                dedupe_key=f"step:{account_id}",
                priority=40,
            )
        except jobs.JobConflict as exc:
            payload.update(job_id=exc.job_id, deduplicated=True)
        else:
            payload["job_id"] = job_id
            worker.submit(job_id)
        idempotency.complete(project, "trading.run", stored_key, payload)
        return JSONResponse(status_code=202, content=payload)
    try:
        result = runner.step(account_id)
    except TradingError as exc:
        idempotency.release(project, "trading.run", stored_key)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        idempotency.release(project, "trading.run", stored_key)
        logger.warning("trading step failed: %s", exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc
    idempotency.complete(project, "trading.run", stored_key, result)
    return result


@router.get("/accounts/{account_id}/equity", dependencies=[Depends(require_scope(SCOPE_READ))])
def account_equity(
    account_id: str,
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
):
    if not service.get_account(account_id):
        raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
    return {
        "account_id": account_id,
        "points": snapshots.series(account_id, limit, offset),
        "total": snapshots.count(account_id),
    }


# ── rebalance plans ────────────────────────────────────────────────────


class PlanBody(BaseModel):
    account_id: str
    execution_mode: str = "notify_only"
    note: str = ""


class PortfolioPlanBody(BaseModel):
    name: str
    account_ids: list[str]
    execution_mode: str = "notify_only"
    note: str = ""


class CashAdjustment(BaseModel):
    amount: float
    note: str = ""


class ManualOrderBody(BaseModel):
    symbol: str
    side: str
    shares: float
    order_type: str = "market"
    limit_price: float | None = None
    stop_price: float | None = None
    reason: str = "manual"


@router.get("/plans", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_plans(
    account_id: str = "",
    instance_id: str = "",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return {
        "plans": plans.list_plans(account_id, limit, offset, instance_id),
        "total": plans.count_plans(account_id, instance_id),
    }


@router.post("/plans", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def create_plan(body: PlanBody):
    try:
        row = plans.create(
            body.account_id,
            note=body.note,
            execution_mode=body.execution_mode,
        )
    except (plans.PlanError, TradingError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"plan": row}


@router.get("/plans/{plan_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_plan(plan_id: str):
    row = plans.get(plan_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown plan '{plan_id}'")
    return {"plan": row}


@router.post("/plans/{plan_id}/approve", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def approve_plan(plan_id: str):
    try:
        return {"plan": plans.approve(plan_id)}
    except plans.PlanError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/plans/{plan_id}/execute", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def execute_plan(plan_id: str, sync: bool = False):
    if not sync:
        plan = plans.get(plan_id)
        if not plan:
            raise HTTPException(status_code=404, detail=f"unknown plan '{plan_id}'")
        if plan["status"] != "approved":
            raise HTTPException(
                status_code=409,
                detail=f"plan is {plan['status']}; approve it first",
            )
        return _enqueue_trade("plan_execute", {"plan_id": plan_id}, dedupe_key=f"plan:{plan_id}")
    try:
        return plans.execute_plan(plan_id)
    except plans.PlanError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/plans/{plan_id}/cancel", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def cancel_plan(plan_id: str):
    try:
        return {"plan": plans.cancel(plan_id)}
    except plans.PlanError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/portfolio-plans", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_portfolio_plans(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
    return {"plans": portfolio_plans.list_plans(limit, offset)}


@router.post("/portfolio-plans", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def create_portfolio_plan(body: PortfolioPlanBody):
    try:
        row = portfolio_plans.create(
            body.name,
            body.account_ids,
            execution_mode=body.execution_mode,
            note=body.note,
        )
    except (portfolio_plans.PortfolioPlanError, TradingError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"plan": row}


@router.get("/portfolio-plans/{plan_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_portfolio_plan(plan_id: str):
    row = portfolio_plans.get(plan_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown portfolio plan '{plan_id}'")
    return {"plan": row}


@router.post(
    "/portfolio-plans/{plan_id}/approve", dependencies=[Depends(require_scope(SCOPE_TRADE))]
)
def approve_portfolio_plan(plan_id: str):
    try:
        return {"plan": portfolio_plans.approve(plan_id)}
    except portfolio_plans.PortfolioPlanError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/portfolio-plans/{plan_id}/execute", dependencies=[Depends(require_scope(SCOPE_TRADE))]
)
def execute_portfolio_plan(plan_id: str):
    try:
        return {"plan": portfolio_plans.execute_plan(plan_id)}
    except portfolio_plans.PortfolioPlanError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/portfolio-plans/{plan_id}/cancel", dependencies=[Depends(require_scope(SCOPE_TRADE))]
)
def cancel_portfolio_plan(plan_id: str):
    try:
        return {"plan": portfolio_plans.cancel(plan_id)}
    except portfolio_plans.PortfolioPlanError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ── position reservations ──────────────────────────────────────────────


class ReservationBody(BaseModel):
    account_id: str
    symbol: str
    quantity: float
    note: str = ""


@router.get("/reservations", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_reservations(account_id: str = ""):
    return {"reservations": reservations.list_reservations(account_id)}


@router.post("/reservations", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def upsert_reservation(body: ReservationBody):
    return {
        "reservation": reservations.upsert(body.account_id, body.symbol, body.quantity, body.note)
    }


@router.delete("/reservations/{reservation_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def delete_reservation(reservation_id: str):
    if not reservations.delete(reservation_id):
        raise HTTPException(status_code=404, detail=f"unknown reservation '{reservation_id}'")
    return {"status": "deleted", "reservation_id": reservation_id}


# ── broker connections (Settings → Accounts) ───────────────────────────


class BrokerBody(BaseModel):
    name: str
    broker: str = "paper"
    market: str = "cn_a"
    environment: str | None = None
    adapter_key: str = ""
    external_account_ref: str = ""
    credential_env: str = ""
    endpoint: str = ""
    note: str = ""
    mode: str = ""  # legacy alias for environment
    use_for_data: bool | None = None
    data_priority: int = 0


class BrokerUpdate(BaseModel):
    name: str | None = None
    broker: str | None = None
    market: str | None = None
    environment: str | None = None
    adapter_key: str | None = None
    external_account_ref: str | None = None
    credential_env: str | None = None
    endpoint: str | None = None
    status: str | None = None
    note: str | None = None
    mode: str | None = None  # legacy alias for environment
    use_for_data: bool | None = None
    data_priority: int | None = None


@router.get("/brokers", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_brokers():
    """Configured broker connections and whether their credentials are present."""
    return {
        "brokers": brokers.list_brokers(),
        "brokers_available": [
            {
                "value": provider["key"],
                "label": provider["label"],
                "markets": provider["markets"],
                "status": provider["status"],
                "environments": provider["environments"],
            }
            for provider in brokers.list_providers()
            if provider["status"] != "internal"
        ],
        "environments": list(brokers.ENVIRONMENTS),
        "modes": list(brokers.MODES),
        "markets": list(brokers.MARKETS),
        "providers": brokers.list_providers(),
    }


@router.get("/broker-providers", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_broker_providers():
    """Every registered integration and whether it can be connected."""
    return {"providers": brokers.list_providers()}


@router.post("/brokers/default-data", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def restore_default_data():
    """Restore the shared Eastmoney data connection after it was deleted."""
    try:
        record = brokers.restore_data_default()
    except brokers.BrokerError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    service.audit("", "broker_default_restored", {"broker_id": record["broker_id"]})
    return {"broker": record}


@router.post("/brokers", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def create_broker(body: BrokerBody):
    """Add a broker connection. The secret itself never comes through this API."""
    try:
        record = brokers.create_broker(
            body.name,
            broker=body.broker,
            market=body.market,
            environment=body.environment,
            adapter_key=body.adapter_key,
            external_account_ref=body.external_account_ref,
            credential_env=body.credential_env,
            endpoint=body.endpoint,
            note=body.note,
            mode=body.mode,
            use_for_data=body.use_for_data,
            data_priority=body.data_priority,
        )
    except brokers.BrokerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    service.audit(
        "",
        "broker_created",
        {
            "broker_id": record["broker_id"],
            "name": record["name"],
            "environment": record["environment"],
        },
    )
    return {"broker": record}


@router.patch("/brokers/{broker_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def update_broker(broker_id: str, body: BrokerUpdate):
    try:
        record = brokers.update_broker(broker_id, **body.model_dump(exclude_none=True))
    except brokers.BrokerError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown broker connection '{broker_id}'")
    service.audit(
        "",
        "broker_updated",
        {"broker_id": broker_id, "name": record["name"], "status": record["status"]},
    )
    return {"broker": record}


@router.delete("/brokers/{broker_id}", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def delete_broker(broker_id: str):
    try:
        deleted = brokers.delete_broker(broker_id)
    except brokers.BrokerError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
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


@router.get("/brokers/{broker_id}/capabilities", dependencies=[Depends(require_scope(SCOPE_READ))])
def broker_capabilities(broker_id: str):
    row = brokers.get_broker(broker_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown broker '{broker_id}'")
    return {"capabilities": describe_broker(row)}


@router.get("/orders", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_orders(
    account_id: str = "",
    instance_id: str = "",
    status: str = "",
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
):
    orders = service.list_orders(
        account_id, limit=limit, offset=offset, status=status, instance_id=instance_id
    )
    return {
        "orders": matcher.annotate_waiting(orders),
        "total": service.count_orders(account_id, status, instance_id),
        "limit": limit,
        "offset": offset,
    }


@router.post("/orders/{order_id}/cancel", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def cancel_order(order_id: str):
    try:
        return {"order": service.cancel_order(order_id)}
    except TradingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/accounts/{account_id}/orders", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def submit_manual_order(account_id: str, body: ManualOrderBody):
    try:
        return {
            "order": matcher.submit_manual_order(
                account_id,
                symbol=body.symbol,
                side=body.side,
                shares=body.shares,
                order_type=body.order_type,
                limit_price=body.limit_price,
                stop_price=body.stop_price,
                reason=body.reason,
            )
        }
    except matcher.MatchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/accounts/{account_id}/match", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def match_account_orders(account_id: str, sync: bool = False):
    if not sync:
        account = service.get_account(account_id)
        if not account:
            raise HTTPException(status_code=404, detail=f"unknown account '{account_id}'")
        if account["status"] != "active":
            raise HTTPException(
                status_code=409,
                detail=f"account is {account['status']}; resume it before matching",
            )
        return _enqueue_trade(
            "trading_match", {"account_id": account_id}, dedupe_key=f"match:{account_id}"
        )
    try:
        return matcher.match_account(account_id)
    except matcher.MatchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/match", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def match_all_orders(sync: bool = False):
    if not sync:
        return _enqueue_trade("trading_match", {}, dedupe_key="match_all")
    return matcher.match_all()


class InstancePlanBody(BaseModel):
    mode: str | None = None


@router.post("/instances/{instance_id}/plan", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def run_instance_plan(instance_id: str, body: InstancePlanBody | None = None):
    try:
        return runtime.run_instance_plan(instance_id, mode=(body.mode if body else None))
    except (runtime.RuntimeError_, TradingError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tick", dependencies=[Depends(require_scope(SCOPE_TRADE))])
def runtime_tick(sync: bool = False):
    if not sync:
        return _enqueue_trade("trading_tick", {}, dedupe_key="trading_tick")
    return runtime.tick()


@router.get("/orders/{order_id}/fills", dependencies=[Depends(require_scope(SCOPE_READ))])
def order_fills(
    order_id: str,
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
):
    return {
        "fills": service.list_fills(order_id, limit, offset),
        "total": service.count_fills(order_id),
    }


@router.get("/orders/{order_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def order_detail(order_id: str):
    order = service.get_order(order_id)
    if not order:
        raise HTTPException(status_code=404, detail=f"unknown order '{order_id}'")
    matcher.annotate_waiting([order])
    intent = service.get_intent(order["intent_id"]) if order.get("intent_id") else None
    return {
        "order": order,
        "intent": intent,
        "fills": service.list_fills(order_id, limit=500),
        "fills_total": service.count_fills(order_id),
    }


@router.get("/instances/{instance_id}/positions", dependencies=[Depends(require_scope(SCOPE_READ))])
def strategy_positions(instance_id: str):
    return {"positions": service.list_strategy_positions(instance_id)}


@router.get("/audit", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_audit(
    account_id: str = "",
    instance_id: str = "",
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
):
    entries = service.list_audit(account_id, limit=limit, offset=offset, instance_id=instance_id)
    return {
        "audit": entries,
        "total": service.count_audit(account_id, instance_id),
        "limit": limit,
        "offset": offset,
    }


__all__ = ["router"]
