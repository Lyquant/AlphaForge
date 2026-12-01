"""Indicator signal alerts: threshold crossings checked on demand or by a loop."""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

from psycopg.types.json import Jsonb

from backend.core import activity, jobs
from backend.core.db import execute, execute_one, query
from backend.core.leader import INDICATOR_SCHEDULER, LeaderLock
from backend.indicators import catalog, compute, custom
from backend.markets import spec as market_spec
from backend.markets import universes as universe_service

logger = logging.getLogger(__name__)

OPERATORS = ("above", "below", "cross_above", "cross_below")
LOGICS = ("and", "or")
CHANNELS = ("browser",)


class AlertError(ValueError):
    pass


def _definition(indicator_key: str):
    if indicator_key.startswith("custom:"):
        row = custom.get_custom(indicator_key)
        if not row:
            raise AlertError(f"unknown indicator '{indicator_key}'")
        return custom.as_definition(row), row
    definition = catalog.get(indicator_key)
    if definition is None:
        raise AlertError(f"unknown indicator '{indicator_key}'")
    return definition.as_dict(), None


def _validate_params(definition: dict, params: dict) -> None:
    known = {
        str(param.get("name"))
        for param in (definition.get("params") or [])
        if isinstance(param, dict)
    }
    if not known:
        return
    unknown = sorted(set(params) - known)
    if unknown:
        raise AlertError(f"unknown parameter(s) {unknown}; expected {sorted(known)}")


def _condition(raw: dict, outputs: list[str], lookahead: tuple[str, ...] = ()) -> dict:
    output = str(raw.get("output") or (outputs[0] if outputs else ""))
    if output not in outputs:
        raise AlertError(f"unknown output '{output}'; available: {outputs}")
    if output in lookahead:
        raise AlertError(f"output '{output}' reads future bars and cannot drive an alert")
    operator = str(raw.get("operator") or "above")
    if operator not in OPERATORS:
        raise AlertError(f"operator must be one of {list(OPERATORS)}")
    if operator.startswith("cross"):
        reference = str(raw.get("reference") or "price")
        if reference != "price" and reference not in outputs:
            raise AlertError(
                f"unknown reference '{reference}'; use 'price' or one of {outputs}"
            )
        if reference == output:
            raise AlertError("a cross condition needs another series to cross")
        return {"output": output, "operator": operator, "reference": reference}
    raw_threshold = raw.get("threshold")
    if raw_threshold is None:
        raise AlertError("rule.threshold must be a number")
    try:
        threshold = float(raw_threshold)
    except (TypeError, ValueError):
        raise AlertError("rule.threshold must be a number") from None
    return {"output": output, "operator": operator, "threshold": threshold}


def normalize_rule(
    rule: dict | None, outputs: list[str], lookahead: tuple[str, ...] = ()
) -> dict:
    """Accept either the legacy single condition or a compound rule."""
    rule = dict(rule or {})
    raw_conditions = rule.get("conditions")
    if raw_conditions:
        if not isinstance(raw_conditions, list) or not 1 <= len(raw_conditions) <= 4:
            raise AlertError("rule.conditions must contain between 1 and 4 conditions")
        logic = str(rule.get("logic") or "and").lower()
        if logic not in LOGICS:
            raise AlertError(f"rule.logic must be one of {list(LOGICS)}")
        return {
            "conditions": [_condition(item, outputs, lookahead) for item in raw_conditions],
            "logic": logic,
        }
    condition = _condition(rule, outputs, lookahead)
    return condition


def rule_conditions(rule: dict) -> list[dict]:
    conditions = rule.get("conditions")
    if conditions:
        return [dict(item) for item in conditions]
    return [dict(rule)]


def create(
    indicator_key: str,
    symbol: str = "",
    *,
    market: str = "cn_a",
    universe: str = "",
    params: dict | None = None,
    rule: dict | None = None,
    channels: list[str] | None = None,
    interval_seconds: int = 300,
    interval: str = "1d",
    indicator_version: int | None = None,
) -> dict:
    definition, _ = _definition(indicator_key)
    scope_universe = str(universe or "").strip()
    scope_symbol = "" if scope_universe else str(symbol or "").strip()
    if not scope_universe and not scope_symbol:
        raise AlertError("an alert needs a symbol or a universe")
    bar_interval = str(interval or "1d").strip()
    try:
        market_spec.check_interval(market_spec.get_market(market or "cn_a").key, bar_interval)
    except market_spec.MarketError as exc:
        raise AlertError(str(exc)) from exc
    rule = dict(rule or {})
    outputs = [str(o) for o in (definition.get("outputs") or [])]
    lookahead = tuple(str(o) for o in (definition.get("lookahead_outputs") or []))
    normalized = normalize_rule(rule, outputs, lookahead)
    _validate_params(definition, params or {})
    selected_channels = [str(c) for c in (channels or ["browser"])]
    unknown = [c for c in selected_channels if c not in CHANNELS]
    if unknown:
        raise AlertError(f"unsupported channel(s): {unknown}; available: {list(CHANNELS)}")
    version = None
    if indicator_key.startswith("custom:"):
        version = int(indicator_version or custom.latest_version(indicator_key) or 0) or None
    alert_id = f"ia-{uuid.uuid4().hex[:10]}"
    execute(
        "INSERT INTO indicator_alerts "
        "(alert_id, indicator_key, indicator_version, market, symbol, universe, params, rule, "
        "channels, interval_seconds, interval, next_check_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())",
        (
            alert_id,
            indicator_key,
            version,
            str(market or "cn_a"),
            scope_symbol,
            scope_universe,
            Jsonb(params or {}),
            Jsonb(normalized),
            Jsonb(selected_channels),
            max(30, int(interval_seconds)),
            bar_interval,
        ),
    )
    return get(alert_id) or {}


def get(alert_id: str) -> dict | None:
    return execute_one("SELECT * FROM indicator_alerts WHERE alert_id=%s", (alert_id,))


def list_alerts(status: str = "", limit: int = 200, offset: int = 0) -> list[dict]:
    if status:
        return query(
            "SELECT * FROM indicator_alerts WHERE status=%s ORDER BY created_at DESC "
            "LIMIT %s OFFSET %s",
            (status, max(1, min(1000, int(limit))), max(0, int(offset))),
        )
    return query(
        "SELECT * FROM indicator_alerts ORDER BY created_at DESC LIMIT %s OFFSET %s",
        (max(1, min(1000, int(limit))), max(0, int(offset))),
    )


def count_alerts(status: str = "") -> int:
    row = (
        execute_one("SELECT count(*) AS n FROM indicator_alerts WHERE status=%s", (status,))
        if status
        else execute_one("SELECT count(*) AS n FROM indicator_alerts")
    )
    return int(row["n"]) if row else 0


def update(alert_id: str, **fields) -> dict | None:
    allowed = {
        "status",
        "params",
        "rule",
        "symbol",
        "universe",
        "market",
        "channels",
        "interval_seconds",
        "interval",
    }
    values = {k: v for k, v in fields.items() if k in allowed}
    if not values:
        return get(alert_id)
    existing = get(alert_id)
    if not existing:
        return None
    definition, _ = _definition(str(existing["indicator_key"]))
    outputs = [str(o) for o in (definition.get("outputs") or [])]
    lookahead = tuple(str(o) for o in (definition.get("lookahead_outputs") or []))
    if "rule" in values:
        values["rule"] = normalize_rule(values.get("rule"), outputs, lookahead)
    if "params" in values:
        _validate_params(definition, dict(values.get("params") or {}))
    if "interval" in values:
        try:
            market_spec.check_interval(
                market_spec.get_market(str(values.get("market") or existing["market"])).key,
                str(values["interval"] or "1d"),
            )
        except market_spec.MarketError as exc:
            raise AlertError(str(exc)) from exc
    if "channels" in values:
        unknown = [c for c in values["channels"] if c not in CHANNELS]
        if unknown:
            raise AlertError(f"unsupported channel(s): {unknown}")
    assignments = []
    params: list = []
    for key, value in values.items():
        assignments.append(f"{key}=%s")
        params.append(Jsonb(value) if key in ("params", "rule", "channels") else value)
    params.append(alert_id)
    execute(
        f"UPDATE indicator_alerts SET {', '.join(assignments)}, updated_at=NOW() "
        "WHERE alert_id=%s",
        tuple(params),
    )
    return get(alert_id)


def delete(alert_id: str) -> bool:
    return execute("DELETE FROM indicator_alerts WHERE alert_id=%s", (alert_id,)) > 0


def events(alert_id: str = "", limit: int = 100, offset: int = 0) -> list[dict]:
    if alert_id:
        return query(
            "SELECT * FROM indicator_alert_events WHERE alert_id=%s "
            "ORDER BY id DESC LIMIT %s OFFSET %s",
            (alert_id, max(1, min(1000, int(limit))), max(0, int(offset))),
        )
    return query(
        "SELECT * FROM indicator_alert_events ORDER BY id DESC LIMIT %s OFFSET %s",
        (max(1, min(1000, int(limit))), max(0, int(offset))),
    )


def count_events(alert_id: str = "") -> int:
    row = (
        execute_one(
            "SELECT count(*) AS n FROM indicator_alert_events WHERE alert_id=%s",
            (alert_id,),
        )
        if alert_id
        else execute_one("SELECT count(*) AS n FROM indicator_alert_events")
    )
    return int(row["n"]) if row else 0


def _series(alert: dict, frame=None) -> tuple:
    indicator_key = str(alert["indicator_key"])
    definition, custom_row = _definition(indicator_key)
    interval = str(alert.get("interval") or "1d")
    if frame is None:
        frame = compute.load_bars(
            str(alert["symbol"]), None, None, market=alert["market"], interval=interval
        )
    params = dict(alert.get("params") or {})
    if custom_row:
        formula = custom_row["formula"]
        if alert.get("indicator_version"):
            version = custom.get_version(indicator_key, int(alert["indicator_version"]))
            if version:
                formula = version["formula"]
        return frame, custom.evaluate_outputs(
            formula, frame, default_name=definition["outputs"][0]
        )
    return frame, compute.compute(indicator_key, frame, params)


def _next_check_at(alert: dict) -> datetime:
    seconds = max(30, int(alert.get("interval_seconds") or 300))
    return datetime.now(UTC) + timedelta(seconds=seconds)


def _mark_checked(alert: dict) -> None:
    execute(
        "UPDATE indicator_alerts SET last_checked_at=NOW(), next_check_at=%s "
        "WHERE alert_id=%s",
        (_next_check_at(alert), alert["alert_id"]),
    )


def _series_values(series):
    if series is None:
        return None
    if hasattr(series, "to_numpy"):
        return series.to_numpy()
    return series


def _apply(alert: dict, frame, values: dict) -> list[dict]:
    """Evaluate the rule and claim the fingerprint atomically.

    ``above``/``below`` are states: the rule fires when the combined state
    turns true, so a compound rule expresses "RSI below 30 AND close above
    MA20" without firing every bar. ``cross_above``/``cross_below`` compare an
    output with another series (price by default) on the last two aligned bars
    and fire on the transition itself.
    """
    rule = dict(alert.get("rule") or {})
    conditions = rule_conditions(rule)
    if frame is None or frame.empty:
        return []
    latest_state = []
    previous_state = []
    parts: list[str] = []
    for condition in conditions:
        output = str(condition.get("output") or "")
        series = _series_values(values.get(output))
        if series is None or len(series) < 2:
            return []
        operator = str(condition.get("operator") or "above")
        if operator.startswith("cross"):
            reference = str(condition.get("reference") or "price")
            other = (
                _series_values(frame["close"])
                if reference == "price"
                else _series_values(values.get(reference))
            )
            if other is None:
                return []
            pairs = [
                (float(series[i]), float(other[i]))
                for i in range(min(len(series), len(other)))
                if series[i] == series[i] and other[i] == other[i]
            ]
            if len(pairs) < 2:
                return []
            (prev_left, prev_right), (last_left, last_right) = pairs[-2], pairs[-1]
            if operator == "cross_above":
                crossed = last_left > last_right and prev_left <= prev_right
            else:
                crossed = last_left < last_right and prev_left >= prev_right
            latest_state.append(crossed)
            previous_state.append(False)
            parts.append(f"{output} {operator} {reference} ({last_left:.4f})")
            continue
        clean = series[series == series]
        if len(clean) < 2:
            return []
        previous = float(clean[-2])
        latest = float(clean[-1])
        threshold = float(condition.get("threshold") or 0.0)
        latest_state.append(latest > threshold if operator == "above" else latest < threshold)
        previous_state.append(
            previous > threshold if operator == "above" else previous < threshold
        )
        parts.append(f"{output} {operator} {threshold} ({latest:.4f})")
    logic = str(rule.get("logic") or "and").lower()
    combined = all(latest_state) if logic == "and" else any(latest_state)
    was = all(previous_state) if logic == "and" else any(previous_state)
    if not combined or was:
        return []
    bar_date = frame.index[-1].strftime("%Y-%m-%d")
    scope = str(alert.get("symbol") or alert.get("universe") or "")
    fingerprint = "|".join(
        f"{c.get('output')}:{c.get('operator')}:{c.get('threshold', c.get('reference'))}"
        for c in conditions
    )
    fingerprint = f"{scope}:{fingerprint}:{bar_date}"
    joiner = " AND " if logic == "and" else " OR "
    message = (
        f"{alert['indicator_key']} {joiner.join(parts)} "
        f"on {alert['symbol']} ({bar_date})"
    )
    event = execute_one(
        "INSERT INTO indicator_alert_events "
        "(alert_id, symbol, signal_key, fingerprint, message) "
        "VALUES (%s, %s, %s, %s, %s) "
        "ON CONFLICT (alert_id, fingerprint) DO NOTHING RETURNING id",
        (
            alert["alert_id"],
            alert["symbol"],
            str(conditions[0].get("output") or ""),
            fingerprint,
            message,
        ),
    )
    if not event:
        return []
    execute(
        "UPDATE indicator_alerts SET trigger_count=trigger_count+1, "
        "last_fingerprint=%s, last_checked_at=NOW(), updated_at=NOW() "
        "WHERE alert_id=%s",
        (fingerprint, alert["alert_id"]),
    )
    return [
        {
            "alert_id": alert["alert_id"],
            "symbol": alert["symbol"],
            "signal_key": str(conditions[0].get("output") or ""),
            "message": message,
            "bar_date": bar_date,
        }
    ]


def _universe_symbols(alert: dict) -> list[str]:
    name = str(alert.get("universe") or "")
    if not name:
        return []
    limit = max(1, int(os.getenv("ALERT_UNIVERSE_LIMIT", "500")))
    end = date.today()
    start = end - timedelta(days=120)
    try:
        symbols = universe_service.resolve(
            str(alert.get("market") or "cn_a"), name, "1d", start, end
        )
    except Exception as exc:  # noqa: BLE001 - an empty universe must not stop others
        logger.warning("alert universe '%s' could not be resolved: %s", name, exc)
        return []
    return symbols[:limit]


def _expand_universe(alert: dict) -> list[dict]:
    if not alert.get("universe"):
        return [alert]
    symbols = _universe_symbols(alert)
    if not symbols:
        _mark_checked(alert)
        return []
    return [{**alert, "symbol": symbol} for symbol in symbols]


def check(alert_id: str) -> dict:
    alert = get(alert_id)
    if not alert:
        raise AlertError(f"unknown alert '{alert_id}'")
    if alert["status"] != "running":
        return {"alert_id": alert_id, "triggered": [], "status": alert["status"]}
    if alert.get("universe"):
        return {
            "alert_id": alert_id,
            "triggered": check_many([alert]),
            "checked_at": datetime.now(UTC),
        }
    try:
        frame, values = _series(alert)
    except Exception as exc:  # noqa: BLE001 - market data may be unavailable
        _mark_checked(alert)
        raise AlertError(f"could not evaluate '{alert['indicator_key']}': {exc}") from exc
    triggered = _apply(alert, frame, values)
    _mark_checked(alert)
    return {"alert_id": alert_id, "triggered": triggered, "checked_at": datetime.now(UTC)}


def _check_group(alerts: list[dict]) -> list[dict]:
    """Load one instrument's bars once, then evaluate every alert on it."""
    first = alerts[0]
    try:
        frame = compute.load_bars(
            str(first["symbol"]),
            None,
            None,
            market=first["market"],
            interval=str(first.get("interval") or "1d"),
        )
    except Exception:  # noqa: BLE001 - one symbol must not stop the others
        for alert in alerts:
            _mark_checked(alert)
        return []
    triggered: list[dict] = []
    for alert in alerts:
        try:
            _, values = _series(alert, frame)
            triggered.extend(_apply(alert, frame, values))
        except Exception:  # noqa: BLE001 - one bad formula must not stop the group
            logger.debug("alert %s failed", alert["alert_id"], exc_info=True)
        finally:
            _mark_checked(alert)
    return triggered


def check_many(alerts: list[dict], concurrency: int = 4) -> list[dict]:
    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for alert in alerts:
        for expanded in _expand_universe(alert):
            groups[
                (
                    str(expanded["market"]),
                    str(expanded["symbol"]),
                    str(expanded.get("interval") or "1d"),
                )
            ].append(expanded)
    if not groups:
        return []
    fired: list[dict] = []
    with ThreadPoolExecutor(max_workers=min(max(1, concurrency), len(groups))) as pool:
        for result in pool.map(_check_group, list(groups.values())):
            fired.extend(result)
    return fired


def claim_due(limit: int = 50) -> list[dict]:
    """Lease due alerts so a scheduler and a manual run cannot both fire them."""
    return query(
        "WITH due AS ("
        "  SELECT alert_id FROM indicator_alerts "
        "  WHERE status='running' AND (next_check_at IS NULL OR next_check_at <= NOW()) "
        "  ORDER BY next_check_at NULLS FIRST "
        "  FOR UPDATE SKIP LOCKED LIMIT %s"
        ") "
        "UPDATE indicator_alerts a "
        "SET next_check_at = NOW() + make_interval(secs => GREATEST(30, a.interval_seconds)) "
        "FROM due WHERE a.alert_id = due.alert_id RETURNING a.*",
        (max(1, int(limit)),),
    )


def run_check_job(job: dict, ctx: jobs.JobContext) -> None:
    alerts = list_alerts(status="running", limit=1000)
    total = len(alerts)
    ctx.update(total=total, progress=5 if total else 100)
    fired: list[dict] = []
    batch = 50
    for index in range(0, total, batch):
        fired.extend(check_many(alerts[index:index + batch]))
        ctx.update(progress=min(99, int(100 * (index + batch) / max(total, 1))))
    for event in fired:
        activity.notify(
            "", f"Indicator alert: {event['symbol']}", event["message"], kind="alert"
        )
    ctx.update(result={"triggered": len(fired)}, progress=100)
    ctx.finish("completed")


def due_alerts(limit: int = 50) -> list[dict]:
    return query(
        "SELECT * FROM indicator_alerts WHERE status='running' "
        "AND (next_check_at IS NULL OR next_check_at <= NOW()) "
        "ORDER BY next_check_at NULLS FIRST LIMIT %s",
        (limit,),
    )


def start_scheduler() -> threading.Thread | None:
    """Check due alerts in the background; 0 disables the loop."""
    seconds = int(os.getenv("INDICATOR_ALERT_SCHEDULER_SECONDS", "30"))
    if seconds <= 0:
        return None

    def _loop() -> None:
        lock = LeaderLock(INDICATOR_SCHEDULER, "indicator-alerts")
        while True:
            if not lock.try_acquire():
                time.sleep(min(seconds, 30))
                continue
            try:
                for event in check_many(claim_due()):
                    activity.notify(
                        "",
                        f"Indicator alert: {event['symbol']}",
                        event["message"],
                        kind="alert",
                    )
            except Exception:  # noqa: BLE001 - the loop must survive
                logger.exception("indicator alert scheduler failed")
            time.sleep(seconds)

    thread = threading.Thread(target=_loop, name="indicator-alerts", daemon=True)
    thread.start()
    return thread


def check_all() -> list[dict]:
    return check_many(list_alerts(status="running", limit=1000))


__all__ = [
    "AlertError",
    "CHANNELS",
    "check",
    "check_all",
    "check_many",
    "claim_due",
    "count_alerts",
    "count_events",
    "create",
    "delete",
    "due_alerts",
    "events",
    "get",
    "list_alerts",
    "normalize_rule",
    "rule_conditions",
    "run_check_job",
    "start_scheduler",
    "update",
]
