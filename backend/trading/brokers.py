"""Broker connections — the accounts the Trading module would execute through.

Following QuantDinger's Accounts concept, but with one deliberate difference:
**credentials are never stored here**. A connection records which environment
variable holds the key (`credential_env`); the value itself lives in the
process environment or a secrets manager. The database and git stay clean, and
rotating a key needs no schema change or deploy.

Nothing in this module places a live order yet: `check()` reports whether the
configuration is complete, and any non-paper mode reports that no adapter is
installed. That honesty is the point — a configured broker must not look like
a working one.
"""

from __future__ import annotations

import logging
import os
import uuid

from backend.core.db import execute, execute_one, query
from backend.markets import spec as market_spec

logger = logging.getLogger(__name__)

MODES = ("paper", "live")
MARKETS = tuple(market_spec.REGISTRY.keys())
DEFAULT_BROKERS = ("paper", "citic", "htsc", "guosen", "eastmoney", "ctp", "exness")

BROKER_LABELS = {
    "paper": "Paper (internal)",
    "citic": "CITIC Securities",
    "htsc": "Huatai Securities",
    "guosen": "Guosen Securities",
    "eastmoney": "Eastmoney",
    "ctp": "CTP (futures)",
    "exness": "Exness (FX/CFD)",
}


class BrokerError(ValueError):
    """Raised when a broker connection request is invalid."""


def env_names(credential_env: str) -> list[str]:
    """A credential_env may list several variable names, comma-separated.

    Exness needs three (API key, private key, account id); single-var brokers
    keep the original shape.
    """
    return [item.strip() for item in str(credential_env or "").split(",") if item.strip()]


def _row(row: dict) -> dict:
    """Add the derived credential state — never the credential itself."""
    names = env_names(str(row.get("credential_env") or ""))
    missing = [name for name in names if not os.environ.get(name)]
    present = bool(names) and not missing
    if names and missing:
        hint = ", ".join(f"${name} is not set" for name in missing)
    elif names:
        hint = ", ".join(f"${name} is set" for name in names)
    else:
        hint = "no credential needed"
    return {
        **row,
        "broker_label": BROKER_LABELS.get(row["broker"], row["broker"]),
        "credentials_present": present,
        "credentials_hint": hint,
    }


def list_brokers() -> list[dict]:
    return [_row(r) for r in query("SELECT * FROM broker_accounts ORDER BY created_at ASC")]


def get_broker(broker_id: str) -> dict | None:
    row = execute_one("SELECT * FROM broker_accounts WHERE broker_id=%s", (broker_id,))
    return _row(row) if row else None


def get_broker_by_name(name: str) -> dict | None:
    row = execute_one("SELECT * FROM broker_accounts WHERE name=%s", (name,))
    return _row(row) if row else None


def create_broker(
    name: str,
    *,
    broker: str = "paper",
    market: str = "cn_a",
    mode: str = "paper",
    credential_env: str = "",
    endpoint: str = "",
    note: str = "",
) -> dict:
    _validate(name, broker, market, mode, credential_env)
    if get_broker_by_name(name):
        raise BrokerError(f"a connection named '{name}' already exists")
    broker_id = f"brk-{uuid.uuid4().hex[:10]}"
    execute(
        "INSERT INTO broker_accounts (broker_id, name, broker, market, mode, credential_env, "
        "endpoint, status, note) VALUES (%s, %s, %s, %s, %s, %s, %s, 'active', %s)",
        (
            broker_id,
            name.strip(),
            broker,
            market,
            mode,
            credential_env.strip(),
            endpoint.strip(),
            note,
        ),
    )
    return get_broker(broker_id) or {}


def update_broker(broker_id: str, **fields) -> dict | None:
    current = execute_one("SELECT * FROM broker_accounts WHERE broker_id=%s", (broker_id,))
    if not current:
        return None
    merged = {
        "name": fields.get("name", current["name"]),
        "broker": fields.get("broker", current["broker"]),
        "market": fields.get("market", current["market"]),
        "mode": fields.get("mode", current["mode"]),
        "credential_env": fields.get("credential_env", current["credential_env"]),
        "endpoint": fields.get("endpoint", current["endpoint"]),
        "status": fields.get("status", current["status"]),
        "note": fields.get("note", current["note"]),
    }
    _validate(
        merged["name"],
        merged["broker"],
        merged["market"],
        merged["mode"],
        merged["credential_env"],
    )
    if merged["status"] not in ("active", "disabled"):
        raise BrokerError("status must be 'active' or 'disabled'")
    clash = get_broker_by_name(merged["name"])
    if clash and clash["broker_id"] != broker_id:
        raise BrokerError(f"a connection named '{merged['name']}' already exists")
    execute(
        "UPDATE broker_accounts SET name=%s, broker=%s, market=%s, mode=%s, credential_env=%s, "
        "endpoint=%s, status=%s, note=%s, updated_at=NOW() WHERE broker_id=%s",
        (
            merged["name"].strip(),
            merged["broker"],
            merged["market"],
            merged["mode"],
            merged["credential_env"].strip(),
            merged["endpoint"].strip(),
            merged["status"],
            merged["note"],
            broker_id,
        ),
    )
    return get_broker(broker_id)


def delete_broker(broker_id: str) -> bool:
    return execute("DELETE FROM broker_accounts WHERE broker_id=%s", (broker_id,)) > 0


def check(broker_id: str) -> dict:
    """Report what this connection can and cannot do right now."""
    record = get_broker(broker_id)
    if not record:
        raise BrokerError(f"unknown broker connection '{broker_id}'")
    problems: list[str] = []
    if record["status"] != "active":
        problems.append("connection is disabled")
    if record["mode"] == "paper":
        return {
            "broker_id": broker_id,
            "ok": not problems,
            "mode": record["mode"],
            "detail": "; ".join(problems) or "paper mode is handled internally",
            "adapter": "paper",
        }
    names = env_names(str(record.get("credential_env") or ""))
    missing = [name for name in names if not os.environ.get(name)]
    for name in missing:
        problems.append(f"${name} is not set")

    if record["broker"] == "exness":
        from backend.markets.providers import exness

        if not missing:
            # The credentials can be verified against the real API; trading
            # through it stays explicitly unimplemented.
            try:
                _, _, account_id = exness.credentials()
                exness.access_point()
                return {
                    "broker_id": broker_id,
                    "ok": True,
                    "mode": record["mode"],
                    "detail": (
                        f"signed request accepted by Exness (account {account_id}); "
                        "market-data connection only, no live trading adapter"
                    ),
                    "adapter": None,
                }
            except Exception as exc:  # noqa: BLE001 - reported, never raised
                problems.append(f"Exness API check failed: {exc}")
        problems.append("no live trading adapter is installed for this broker")
    else:
        problems.append("no live adapter is installed for this broker")
    return {
        "broker_id": broker_id,
        "ok": False,
        "mode": record["mode"],
        "detail": "; ".join(problems),
        "adapter": None,
    }


def _validate(name: str, broker: str, market: str, mode: str, credential_env: str) -> None:
    if not name.strip():
        raise BrokerError("connection name must not be empty")
    if broker not in DEFAULT_BROKERS:
        raise BrokerError(f"broker must be one of {list(DEFAULT_BROKERS)}")
    if market not in MARKETS:
        raise BrokerError(f"market must be one of {list(MARKETS)}")
    if mode not in MODES:
        raise BrokerError(f"mode must be one of {list(MODES)}")
    if credential_env and not all(
        name.replace("_", "").isalnum() for name in env_names(credential_env)
    ):
        raise BrokerError("credential_env must be environment variable names, comma-separated")
    if mode == "live" and broker != "paper" and not credential_env:
        raise BrokerError("a live connection needs the environment variable that holds its key")


def seed_defaults() -> int:
    """Ensure a paper connection exists, so the Trading page always has one."""
    if get_broker_by_name("Paper"):
        return 0
    create_broker("Paper", broker="paper", market="cn_a", mode="paper", note="Internal paper fills")
    return 1


__all__ = [
    "BROKER_LABELS",
    "BrokerError",
    "DEFAULT_BROKERS",
    "MARKETS",
    "MODES",
    "check",
    "create_broker",
    "delete_broker",
    "get_broker",
    "get_broker_by_name",
    "list_brokers",
    "seed_defaults",
    "update_broker",
]
