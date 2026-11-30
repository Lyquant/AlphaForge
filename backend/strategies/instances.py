"""Strategy instances — a deployed source version.

QuantDinger separates a strategy *source* (code + versions) from a strategy
*instance* (where it runs: market, universe, account, mode, lifecycle). This
module owns the instance layer; backtest and paper trading always resolve an
instance to a pinned source version.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, time, timedelta

from psycopg.types.json import Jsonb

from backend.core import bindings
from backend.core.db import execute, execute_one, query, transaction
from backend.markets import spec as market_spec
from backend.strategies import service as strategy_service
from backend.strategies import versions
from backend.strategies.spec import StrategyError, StrategySpec

logger = logging.getLogger(__name__)

STATUSES = ("running", "paused", "stopped")
MODES = ("paper", "signal")
DEFAULT_SCHEDULE = "18:30"
# Auto-trading runs on a weekday schedule and the order tables key fills by
# date, so an intraday instance can be created and backtested but not started.
INTRADAY_PAPER_MESSAGE = (
    "paper trading is scheduled on daily bars; an intraday strategy can be "
    "backtested, but not auto-traded yet"
)


class InstanceError(ValueError):
    pass


def _parse_schedule(value: str) -> time:
    try:
        hour, minute = str(value or DEFAULT_SCHEDULE).split(":")
        return time(int(hour), int(minute))
    except (ValueError, TypeError):
        return time(18, 30)


def next_schedule_at(
    schedule_time: str = DEFAULT_SCHEDULE, after: datetime | None = None
) -> datetime:
    """Next weekday occurrence of HH:MM, in local time."""
    now = (after or datetime.now().astimezone()).astimezone()
    target = _parse_schedule(schedule_time)
    candidate = now.replace(hour=target.hour, minute=target.minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def latest_source_version(source_id: str) -> int:
    latest = versions.latest_version(source_id)
    return int(latest["version"]) if latest else 1


def create(
    source_id: str,
    name: str,
    *,
    market: str = "cn_a",
    universe: str = "stocks",
    interval: str = "1d",
    execution_mode: str = "paper",
    account_id: str = "",
    params: dict | None = None,
    config: dict | None = None,
    source_version: int | None = None,
    status: str = "stopped",
) -> dict:
    source = strategy_service.get_strategy(source_id)
    if not source:
        raise InstanceError(f"unknown strategy source '{source_id}'")
    try:
        market_spec.check_interval(market_spec.get_market(market).key, interval)
    except market_spec.MarketError as exc:
        raise InstanceError(str(exc)) from exc
    if execution_mode not in MODES:
        raise InstanceError(f"execution_mode must be one of {list(MODES)}")
    if status not in STATUSES:
        raise InstanceError(f"status must be one of {list(STATUSES)}")
    if status == "running" and interval != "1d":
        raise InstanceError(INTRADAY_PAPER_MESSAGE)
    if status == "running" and execution_mode == "paper" and not account_id:
        raise InstanceError("bind a paper account before starting this instance")
    version = int(source_version or latest_source_version(source_id))
    if not versions.get_version(source_id, version):
        raise InstanceError(f"unknown source version {version} for '{source_id}'")
    if account_id:
        account = bindings.account(account_id)
        if not account:
            raise InstanceError(f"unknown account '{account_id}'")
        if str(account.get("instance_id") or ""):
            raise InstanceError(
                f"account '{account_id}' is already attached to instance '{account['instance_id']}'"
            )
        existing = bindings.instance_for_account(account_id)
        if existing:
            raise InstanceError(f"account '{account_id}' already has instance '{existing}'")
    instance_id = f"inst-{uuid.uuid4().hex[:10]}"
    config_payload = dict(config or {})
    schedule = str(config_payload.get("schedule_time") or DEFAULT_SCHEDULE)
    next_run = next_schedule_at(schedule) if status == "running" else None
    execute(
        "INSERT INTO strategy_instances "
        "(instance_id, source_id, source_version, name, market, universe, interval, "
        "execution_mode, status, account_id, params, config, next_run_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            instance_id,
            source_id,
            version,
            name,
            market,
            universe,
            interval,
            execution_mode,
            status,
            account_id,
            Jsonb(params or {}),
            Jsonb(config_payload),
            next_run,
        ),
    )
    if account_id:
        bindings.bind_account(account_id, instance_id, source_id)
    return get(instance_id) or {}


def get(instance_id: str) -> dict | None:
    return execute_one("SELECT * FROM strategy_instances WHERE instance_id=%s", (instance_id,))


def list_instances(
    source_id: str = "",
    status: str = "",
    limit: int = 100,
    offset: int = 0,
    account_id: str = "",
    q: str = "",
) -> list[dict]:
    clauses = []
    params: list = []
    if source_id:
        clauses.append("source_id=%s")
        params.append(source_id)
    if status:
        clauses.append("status=%s")
        params.append(status)
    if account_id:
        clauses.append("account_id=%s")
        params.append(account_id)
    if q:
        needle = f"%{q.strip()}%"
        clauses.append("(name ILIKE %s OR source_id ILIKE %s OR instance_id ILIKE %s)")
        params.extend([needle, needle, needle])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.extend([max(1, min(500, int(limit))), max(0, int(offset))])
    return query(
        "SELECT * FROM strategy_instances" + where + " ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(params),
    )


def update(instance_id: str, **fields) -> dict | None:
    allowed = {
        "name",
        "market",
        "universe",
        "interval",
        "execution_mode",
        "status",
        "account_id",
        "params",
        "config",
        "source_version",
    }
    values = {k: v for k, v in fields.items() if k in allowed}
    if not values:
        return get(instance_id)
    current = get(instance_id) or {}
    merged = {**current, **values}
    try:
        market_spec.check_interval(
            market_spec.get_market(merged.get("market")).key, merged.get("interval") or "1d"
        )
    except market_spec.MarketError as exc:
        raise InstanceError(str(exc)) from exc
    if merged.get("status") == "running" and str(merged.get("interval") or "1d") != "1d":
        raise InstanceError(INTRADAY_PAPER_MESSAGE)
    assignments = []
    params: list = []
    for key, value in values.items():
        assignments.append(f"{key}=%s")
        params.append(Jsonb(value) if key in ("params", "config") else value)
    params.append(instance_id)
    execute(
        f"UPDATE strategy_instances SET {', '.join(assignments)}, updated_at=NOW() "
        "WHERE instance_id=%s",
        tuple(params),
    )
    return get(instance_id)


def delete(instance_id: str) -> bool:
    with transaction():
        deleted = execute("DELETE FROM strategy_instances WHERE instance_id=%s", (instance_id,)) > 0
        if deleted:
            bindings.detach_account(instance_id)
    return deleted


def set_status(instance_id: str, status: str) -> dict:
    if status not in STATUSES:
        raise InstanceError(f"status must be one of {list(STATUSES)}")
    instance = get(instance_id)
    if not instance:
        raise InstanceError(f"unknown instance '{instance_id}'")
    if status == "running":
        if str(instance.get("interval") or "1d") != "1d":
            raise InstanceError(INTRADAY_PAPER_MESSAGE)
        account_id = str(instance.get("account_id") or "")
        if not account_id:
            raise InstanceError("bind a paper account before starting this instance")
        account = bindings.account(account_id)
        if not account:
            raise InstanceError(f"the attached account '{account_id}' no longer exists")
        if account["status"] != "active":
            raise InstanceError(f"account '{account_id}' is {account['status']}; resume it first")
    schedule = str((instance.get("config") or {}).get("schedule_time") or DEFAULT_SCHEDULE)
    next_run = next_schedule_at(schedule) if status == "running" else None
    row = execute_one(
        "UPDATE strategy_instances SET status=%s, next_run_at=%s, updated_at=NOW() "
        "WHERE instance_id=%s RETURNING *",
        (status, next_run, instance_id),
    )
    return row or {}


def record_run(instance_id: str, *, retry_minutes: int | None = None) -> None:
    instance = get(instance_id) or {}
    schedule = str((instance.get("config") or {}).get("schedule_time") or DEFAULT_SCHEDULE)
    next_run = (
        datetime.now().astimezone() + timedelta(minutes=retry_minutes)
        if retry_minutes
        else next_schedule_at(schedule)
    )
    execute(
        "UPDATE strategy_instances SET last_run_at=NOW(), next_run_at=%s, "
        "updated_at=NOW() WHERE instance_id=%s",
        (next_run, instance_id),
    )


def resolve_spec(instance_id: str) -> tuple[StrategySpec, int]:
    """Load the instance's pinned source version and apply its execution scope."""
    instance = get(instance_id)
    if not instance:
        raise InstanceError(f"unknown instance '{instance_id}'")
    source = strategy_service.get_strategy(instance["source_id"])
    if not source:
        raise InstanceError(f"unknown strategy source '{instance['source_id']}'")
    version_no = int(instance["source_version"])
    version = versions.get_version(instance["source_id"], version_no)
    if not version:
        latest = versions.latest_version(instance["source_id"])
        if latest:
            logger.warning(
                "instance %s pins missing version %s; using latest %s",
                instance_id,
                version_no,
                latest["version"],
            )
            version = latest
            version_no = int(latest["version"])
    spec = strategy_service.row_to_spec(source)
    if version:
        version_spec = version.get("spec") or {}
        spec.code = version.get("code") or ""
        if spec.engine == "expression":
            spec.expression = version.get("code") or ""
        spec.code_hash = version.get("code_hash") or ""
        spec.manifest = dict(version.get("manifest") or {})
        spec.params = dict(version.get("params") or {})
        spec.factor_pool_id = str(version_spec.get("factor_pool_id") or spec.factor_pool_id)
        spec.factor_pool_version = int(
            version_spec.get("factor_pool_version") or spec.factor_pool_version or 0
        )
    else:
        logger.warning("source %s has no versions; using its current row", source["strategy_id"])
        version_no = 0
    spec.market = instance["market"]
    spec.universe = instance["universe"]
    spec.interval = instance["interval"]
    try:
        spec.validate()
    except StrategyError as exc:
        raise InstanceError(str(exc)) from exc
    return spec, version_no


def due_instances(limit: int = 20) -> list[dict]:
    return query(
        "SELECT i.* FROM strategy_instances i "
        "JOIN trade_accounts a ON a.instance_id = i.instance_id "
        "WHERE i.status='running' AND i.execution_mode='paper' AND a.status='active' "
        "AND (i.next_run_at IS NULL OR i.next_run_at <= NOW()) "
        "ORDER BY i.next_run_at NULLS FIRST LIMIT %s",
        (limit,),
    )


def claim_due(limit: int = 20, lease_minutes: int = 10) -> list[dict]:
    """Claim due paper instances with a lease so two traders do not double-plan."""
    return query(
        "WITH due AS ("
        "  SELECT i.instance_id FROM strategy_instances i "
        "  JOIN trade_accounts a ON a.instance_id = i.instance_id "
        "  WHERE i.status='running' AND i.execution_mode='paper' AND a.status='active' "
        "  AND (i.next_run_at IS NULL OR i.next_run_at <= NOW()) "
        "  ORDER BY i.next_run_at NULLS FIRST "
        "  FOR UPDATE OF i SKIP LOCKED LIMIT %s"
        ") "
        "UPDATE strategy_instances i "
        "SET next_run_at = NOW() + make_interval(mins => %s), updated_at=NOW() "
        "FROM due WHERE i.instance_id = due.instance_id RETURNING i.*",
        (max(1, int(limit)), max(1, int(lease_minutes))),
    )


__all__ = [
    "InstanceError",
    "MODES",
    "STATUSES",
    "claim_due",
    "create",
    "delete",
    "due_instances",
    "get",
    "latest_source_version",
    "list_instances",
    "record_run",
    "resolve_spec",
    "set_status",
    "update",
]
