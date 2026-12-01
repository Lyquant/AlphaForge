"""Broker connection configuration.

A connection is a row in ``broker_accounts``. It names one registered provider
(``adapter_key``), one environment and the environment variables that hold its
credentials. It never stores a secret and never places an order; execution
lives in ``trading.brokers`` + ``trading.gateway``.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import UTC, datetime

from psycopg.types.json import Jsonb

from backend.core.db import execute, execute_one, query
from backend.trading.brokers import registry
from backend.trading.brokers.base import BrokerError

logger = logging.getLogger(__name__)

ENVIRONMENTS = registry.ENVIRONMENTS
MODES = registry.MODES
MARKETS = registry.MARKETS
DEFAULT_BROKERS = registry.DEFAULT_BROKERS
BROKER_LABELS = registry.BROKER_LABELS
ENVIRONMENT_LABELS = {
    "paper": "Paper (internal)",
    "demo": "Broker demo",
    "live": "Live",
}


def env_names(credential_env: str) -> list[str]:
    return [item.strip() for item in str(credential_env or "").split(",") if item.strip()]


def _mode(environment: str) -> str:
    return "paper" if str(environment or "paper") in ("paper", "demo") else "live"


def _clear_data_caches() -> None:
    try:
        from backend.markets import quotes

        quotes.clear_cache()
    except Exception:  # noqa: BLE001 - cache clear must never block a config write
        pass


def _default_data_dismissed() -> bool:
    row = execute_one("SELECT value FROM system_settings WHERE key='data'")
    if not row:
        return False
    value = row["value"]
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return False
    return bool(isinstance(value, dict) and value.get("broker_default_dismissed"))


def _set_default_data_dismissed(flag: bool) -> None:
    execute(
        "INSERT INTO system_settings (key, value, updated_at) "
        "VALUES ('data', %s::jsonb, NOW()) "
        "ON CONFLICT (key) DO UPDATE SET "
        "value = COALESCE(system_settings.value, '{}'::jsonb) || EXCLUDED.value, "
        "updated_at=NOW()",
        (json.dumps({"broker_default_dismissed": bool(flag)}),),
    )


def _account_count(broker_id: str) -> int:
    row = execute_one(
        "SELECT count(*) AS n FROM trade_accounts WHERE broker_id=%s", (broker_id,)
    )
    return int(row["n"]) if row else 0


def _row(row: dict) -> dict:
    capabilities = registry.describe_connection(row)
    environment = str(row.get("environment") or "paper")
    provider = registry.get(str(row.get("adapter_key") or row.get("broker") or "paper"))
    names = env_names(str(row.get("credential_env") or ""))
    required = {field.name for field in provider.credential_fields if field.required} if provider else set()
    optional = {
        field.name for field in provider.credential_fields if not field.required
    } if provider else set()
    missing_required = [name for name in required if not os.environ.get(name)]
    missing_optional = [
        name for name in names if name in optional and not os.environ.get(name)
    ]
    present = not missing_required and bool(required or names)
    if missing_required:
        hint = ", ".join(f"${name} is not set" for name in missing_required)
    elif missing_optional:
        hint = "optional credential not set"
    elif names:
        hint = ", ".join(f"${name} is set" for name in names)
    else:
        hint = "no credential needed"
    return {
        **row,
        "mode": _mode(environment),
        "broker_label": BROKER_LABELS.get(row["broker"], row["broker"]),
        "environment_label": ENVIRONMENT_LABELS.get(environment, environment),
        "adapter_key": str(row.get("adapter_key") or row.get("broker") or "paper"),
        "provider_status": provider.status if provider else "unknown",
        "markets": list(row.get("markets") or (provider.markets if provider else [])),
        "credential_fields": (
            [field.__dict__ for field in provider.credential_fields] if provider else []
        ),
        "adapter_installed": bool(capabilities["installed"]),
        "live": bool(capabilities["live"]),
        "data_ok": bool(capabilities["data_ok"]),
        "trading_ok": bool(capabilities["trading_ok"]),
        "verified": bool(capabilities["verified"]),
        "use_for_data": bool(row.get("use_for_data", True)),
        "data_priority": int(row.get("data_priority") or 0),
        "is_default": bool(row.get("is_default", False)),
        "data_capabilities": {
            "quotes": bool(provider and provider.capabilities.quotes),
            "bars": bool(provider and provider.capabilities.bars),
            "bar_intervals": list(provider.capabilities.bar_intervals) if provider else [],
        },
        "account_count": _account_count(str(row["broker_id"])),
        "credentials_present": present,
        "credentials_hint": hint,
        "capabilities": capabilities,
    }


def list_brokers() -> list[dict]:
    return [_row(r) for r in query("SELECT * FROM broker_accounts ORDER BY created_at ASC")]


def get_broker(broker_id: str) -> dict | None:
    row = execute_one("SELECT * FROM broker_accounts WHERE broker_id=%s", (broker_id,))
    return _row(row) if row else None


def get_broker_by_name(name: str) -> dict | None:
    row = execute_one("SELECT * FROM broker_accounts WHERE name=%s", (name,))
    return _row(row) if row else None


def _resolve_environment(broker: str, environment: str | None, mode: str) -> str:
    if environment:
        return str(environment).strip()
    if mode:
        if mode == "live":
            return "live"
        if mode == "paper":
            return "paper" if broker == "paper" else "demo"
        raise BrokerError(f"mode must be one of {list(MODES)}")
    return "paper" if broker == "paper" else "demo"


def _provider_for(broker: str, adapter_key: str) -> registry.BrokerProvider:
    provider = registry.get(adapter_key or broker)
    if provider is None:
        raise BrokerError(
            f"broker '{adapter_key or broker}' is not supported; "
            f"supported: {list(registry.SUPPORTED)}"
        )
    if provider.status == "planned":
        raise BrokerError(
            f"broker '{provider.key}' is not supported yet; add an adapter before connecting"
        )
    if broker and broker != provider.key:
        raise BrokerError("broker and adapter_key must identify the same provider")
    return provider


def create_broker(
    name: str,
    *,
    broker: str = "paper",
    market: str = "cn_a",
    environment: str | None = None,
    adapter_key: str = "",
    external_account_ref: str = "",
    credential_env: str = "",
    endpoint: str = "",
    note: str = "",
    mode: str = "",
    use_for_data: bool | None = None,
    data_priority: int = 0,
    is_default: bool = False,
) -> dict:
    provider = _provider_for(broker, adapter_key)
    environment = _resolve_environment(provider.key, environment, mode)
    _validate(name, provider, market, environment, credential_env)
    if use_for_data is None:
        use_for_data = environment != "paper" and bool(
            provider.capabilities.quotes or provider.capabilities.bars
        )
    if get_broker_by_name(name):
        raise BrokerError(f"a connection named '{name}' already exists")
    broker_id = f"brk-{uuid.uuid4().hex[:10]}"
    execute(
        "INSERT INTO broker_accounts "
        "(broker_id, name, broker, market, environment, adapter_key, markets, "
        " external_account_ref, credential_env, endpoint, status, note, "
        " environment_source, environment_verified_at, use_for_data, data_priority, is_default) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s)",
        (
            broker_id,
            name.strip(),
            provider.key,
            market,
            environment,
            provider.key,
            Jsonb(list(provider.markets)),
            external_account_ref.strip(),
            credential_env.strip(),
            endpoint.strip(),
            note,
            "verified" if environment == "paper" else "declared",
            None if environment != "paper" else datetime.now(UTC),
            bool(use_for_data),
            int(data_priority),
            bool(is_default),
        ),
    )
    _clear_data_caches()
    return get_broker(broker_id) or {}


def update_broker(broker_id: str, **fields) -> dict | None:
    current = execute_one("SELECT * FROM broker_accounts WHERE broker_id=%s", (broker_id,))
    if not current:
        return None
    merged = {
        "name": fields.get("name", current["name"]),
        "broker": fields.get("broker", current["broker"]),
        "market": fields.get("market", current["market"]),
        "environment": fields.get("environment", current.get("environment") or "paper"),
        "adapter_key": fields.get(
            "adapter_key", current.get("adapter_key") or current["broker"]
        ),
        "external_account_ref": fields.get(
            "external_account_ref", current.get("external_account_ref") or ""
        ),
        "credential_env": fields.get("credential_env", current["credential_env"]),
        "endpoint": fields.get("endpoint", current["endpoint"]),
        "status": fields.get("status", current["status"]),
        "note": fields.get("note", current["note"]),
        "use_for_data": fields.get("use_for_data", current.get("use_for_data", True)),
        "data_priority": fields.get("data_priority", current.get("data_priority", 0)),
    }
    if fields.get("mode") and not fields.get("environment"):
        merged["environment"] = _resolve_environment(
            str(merged["broker"]), None, str(fields["mode"])
        )
    provider = _provider_for(str(merged["broker"]), str(merged["adapter_key"]))
    merged["broker"] = provider.key
    merged["adapter_key"] = provider.key
    _validate(
        str(merged["name"]),
        provider,
        str(merged["market"]),
        str(merged["environment"]),
        str(merged["credential_env"]),
    )
    if merged["status"] not in ("active", "disabled"):
        raise BrokerError("status must be 'active' or 'disabled'")
    clash = get_broker_by_name(merged["name"])
    if clash and clash["broker_id"] != broker_id:
        raise BrokerError(f"a connection named '{merged['name']}' already exists")

    changing_identity = any(
        str(merged[key]) != str(current.get(key) or "")
        for key in ("broker", "market", "environment", "adapter_key")
    )
    if current.get("is_default") and changing_identity:
        raise BrokerError("the default data connection is managed by the system")
    if changing_identity and _account_count(broker_id):
        raise BrokerError(
            "this connection is used by an account; create a new connection and re-point "
            "the account instead of changing its venue or environment"
        )

    environment_changed = str(merged["environment"]) != str(current.get("environment") or "")
    execute(
        "UPDATE broker_accounts SET name=%s, broker=%s, market=%s, environment=%s, "
        "adapter_key=%s, markets=%s, external_account_ref=%s, credential_env=%s, endpoint=%s, "
        "status=%s, note=%s, environment_source=%s, environment_verified_at=%s, "
        "use_for_data=%s, data_priority=%s, updated_at=NOW() WHERE broker_id=%s",
        (
            merged["name"].strip(),
            merged["broker"],
            merged["market"],
            merged["environment"],
            merged["adapter_key"],
            Jsonb(list(provider.markets)),
            str(merged["external_account_ref"]).strip(),
            str(merged["credential_env"]).strip(),
            str(merged["endpoint"]).strip(),
            merged["status"],
            merged["note"],
            "declared" if environment_changed else current.get("environment_source") or "declared",
            None if environment_changed else current.get("environment_verified_at"),
            bool(merged["use_for_data"]),
            int(merged["data_priority"] or 0),
            broker_id,
        ),
    )
    _clear_data_caches()
    return get_broker(broker_id)


def delete_broker(broker_id: str) -> bool:
    if _account_count(broker_id):
        raise BrokerError(
            "this connection is used by an account; disable it or re-point the account first"
        )
    row = execute_one("SELECT is_default FROM broker_accounts WHERE broker_id=%s", (broker_id,))
    deleted = execute("DELETE FROM broker_accounts WHERE broker_id=%s", (broker_id,)) > 0
    if deleted:
        if row and row.get("is_default"):
            _set_default_data_dismissed(True)
        _clear_data_caches()
    return deleted


def check(broker_id: str) -> dict:
    """Probe the venue and persist the probe history; never sends an order."""
    record = get_broker(broker_id)
    if not record:
        raise BrokerError(f"unknown broker connection '{broker_id}'")
    health = registry.probe(record)
    capabilities = registry.describe_connection(record)
    data_ok = bool(health.data_ok and capabilities["data_ok"])
    trading_ok = bool(health.trading_ok and capabilities["trading_ok"])
    result = {
        **capabilities,
        "broker_id": broker_id,
        "ok": data_ok,
        "data_ok": data_ok,
        "trading_ok": trading_ok,
        "verified": bool(health.verified or capabilities["verified"]),
        "detail": health.detail or capabilities["detail"],
        "account_ref": health.account_ref,
    }
    execute(
        "UPDATE broker_accounts SET last_check_at=NOW(), last_check_ok=%s, "
        "last_probe_at=NOW(), last_probe_ok=%s, last_error=%s, "
        "last_success_at=CASE WHEN %s THEN NOW() ELSE last_success_at END, "
        "consecutive_failures=CASE WHEN %s THEN 0 ELSE consecutive_failures + 1 END, "
        "updated_at=NOW() WHERE broker_id=%s",
        (
            data_ok,
            data_ok,
            "" if data_ok else result["detail"],
            data_ok,
            data_ok,
            broker_id,
        ),
    )
    return result


def _validate(
    name: str,
    provider: registry.BrokerProvider,
    market: str,
    environment: str,
    credential_env: str,
) -> None:
    if not name.strip():
        raise BrokerError("connection name must not be empty")
    if market not in MARKETS:
        raise BrokerError(f"market must be one of {list(MARKETS)}")
    if market not in provider.markets:
        raise BrokerError(
            f"broker '{provider.key}' supports {list(provider.markets)}, not '{market}'"
        )
    if environment not in ENVIRONMENTS:
        raise BrokerError(f"environment must be one of {list(ENVIRONMENTS)}")
    if environment not in provider.capabilities.environments:
        raise BrokerError(
            f"broker '{provider.key}' supports {list(provider.capabilities.environments)}"
        )
    if environment == "paper" and provider.key not in ("paper", "default"):
        raise BrokerError(
            "the internal paper environment is only for the paper/default connection"
        )
    names = env_names(credential_env)
    if any(not item.replace("_", "").isalnum() for item in names):
        raise BrokerError("credential_env must be environment variable names, comma-separated")
    declared = {field.name for field in provider.credential_fields}
    unknown = [name for name in names if name not in declared]
    if unknown:
        raise BrokerError(
            f"credential_env names {unknown} are not declared by broker '{provider.key}'"
        )
    required = [field.name for field in provider.credential_fields if field.required]
    if environment != "paper":
        missing = [name for name in required if name not in names]
        if missing:
            raise BrokerError(
                f"credential_env must include {missing} for broker '{provider.key}'"
            )


def _default_connection() -> dict | None:
    row = execute_one(
        "SELECT * FROM broker_accounts WHERE is_default ORDER BY created_at LIMIT 1"
    )
    return _row(row) if row else None


def _fold_legacy_paper(default_id: str) -> None:
    """Move legacy ``Paper`` accounts to the default connection and remove it."""
    rows = query("SELECT broker_id FROM broker_accounts WHERE broker='paper'")
    for row in rows:
        legacy_id = str(row["broker_id"])
        if legacy_id == default_id:
            continue
        execute(
            "UPDATE trade_accounts SET broker_id=%s WHERE broker_id=%s",
            (default_id, legacy_id),
        )
        execute("DELETE FROM broker_accounts WHERE broker_id=%s", (legacy_id,))


def seed_defaults() -> int:
    """Legacy entry point: ensure the shared default connection exists."""
    return seed_data_defaults()


def seed_data_defaults(force: bool = False) -> int:
    """Create the shared default connection when no default exists.

    ``force`` clears an earlier deletion, so the operator can restore it.
    """
    existing = _default_connection()
    if existing:
        if str(existing.get("adapter_key") or "") != "default":
            provider = registry.get("default")
            execute(
                "UPDATE broker_accounts SET broker='default', adapter_key='default', "
                "environment='paper', markets=%s, use_for_data=TRUE, data_priority=-100, "
                "environment_source='verified', environment_verified_at=NOW(), "
                "updated_at=NOW() WHERE broker_id=%s",
                (
                    Jsonb(list(provider.markets) if provider else []),
                    existing["broker_id"],
                ),
            )
            existing = _default_connection()
        if existing:
            execute(
                "UPDATE broker_accounts SET note=%s WHERE broker_id=%s "
                "AND note LIKE 'Shared public data source%%'",
                (
                    "Default data + paper connection; Eastmoney/Binance data, "
                    "internal paper fills.",
                    existing["broker_id"],
                ),
            )
            _fold_legacy_paper(str(existing["broker_id"]))
        return 0
    if not force and _default_data_dismissed():
        return 0
    create_broker(
        "Eastmoney (default)",
        broker="default",
        market="cn_a",
        environment="paper",
        adapter_key="default",
        use_for_data=True,
        data_priority=-100,
        is_default=True,
        note="Default data + paper connection; Eastmoney/Binance data, internal paper fills.",
    )
    execute(
        "UPDATE broker_accounts SET environment_source='verified', "
        "environment_verified_at=NOW() WHERE is_default"
    )
    default = _default_connection()
    if default:
        _fold_legacy_paper(str(default["broker_id"]))
    _set_default_data_dismissed(False)
    return 1


def restore_data_default() -> dict:
    """Restore the shared default connection after it was deleted."""
    seed_data_defaults(force=True)
    row = execute_one(
        "SELECT * FROM broker_accounts WHERE is_default ORDER BY created_at LIMIT 1"
    )
    if not row:
        raise BrokerError("could not restore the default data connection")
    return _row(row)


def ensure_paper() -> dict:
    """Return the shared default connection used by paper accounts."""
    record = _default_connection()
    if record:
        return record
    seed_data_defaults()
    record = _default_connection()
    if not record:
        raise BrokerError(
            "no default connection is available; restore it or choose a broker connection"
        )
    return record


__all__ = [
    "BROKER_LABELS",
    "BrokerError",
    "DEFAULT_BROKERS",
    "ENVIRONMENTS",
    "ENVIRONMENT_LABELS",
    "MARKETS",
    "MODES",
    "check",
    "create_broker",
    "delete_broker",
    "ensure_paper",
    "env_names",
    "get_broker",
    "get_broker_by_name",
    "list_brokers",
    "restore_data_default",
    "seed_data_defaults",
    "seed_defaults",
    "update_broker",
]
