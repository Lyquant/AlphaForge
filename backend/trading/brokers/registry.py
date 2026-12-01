"""Explicit broker integration registry.

A broker is connectable only when it has a row here with an adapter. Planned
venues are listed for documentation/UI but cannot be selected for a connection.
This is the execution-side counterpart of ``markets.providers.registry``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from backend.markets import spec as market_spec
from backend.trading.brokers.base import (
    BrokerAdapter,
    BrokerCapabilities,
    BrokerError,
    BrokerHealth,
    CredentialField,
)
from backend.trading.brokers.default import DEFAULT, DefaultAdapter
from backend.trading.brokers.exness import EXNESS, ExnessAdapter
from backend.trading.brokers.paper import PAPER, PaperAdapter

ENVIRONMENTS = ("paper", "demo", "live")
MODES = ("paper", "live")
MARKETS = tuple(market_spec.REGISTRY.keys())

ProviderStatus = Literal["available", "data_only", "planned", "internal"]


@dataclass(frozen=True)
class BrokerProvider:
    key: str
    label: str
    status: ProviderStatus
    adapter: BrokerAdapter | None
    capabilities: BrokerCapabilities
    credential_fields: tuple[CredentialField, ...] = ()
    note: str = ""

    @property
    def markets(self) -> tuple[str, ...]:
        return self.capabilities.markets

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "status": self.status,
            "markets": list(self.capabilities.markets),
            "environments": list(self.capabilities.environments),
            "order_types": list(self.capabilities.order_types),
            "time_in_force": list(self.capabilities.time_in_force),
            "supports_cancel": self.capabilities.supports_cancel,
            "supports_replace": self.capabilities.supports_replace,
            "supports_partial_fills": self.capabilities.supports_partial_fills,
            "supports_account_query": self.capabilities.supports_account_query,
            "supports_position_query": self.capabilities.supports_position_query,
            "supports_fill_stream": self.capabilities.supports_fill_stream,
            "supports_short": self.capabilities.supports_short,
            "fractional": self.capabilities.fractional,
            "venue": self.capabilities.venue,
            "live": self.capabilities.live,
            "data_only": self.capabilities.data_only,
            "credential_fields": [
                {
                    "name": field.name,
                    "label": field.label,
                    "required": field.required,
                    "secret": field.secret,
                }
                for field in self.credential_fields
            ],
            "note": self.note,
        }


def _planned(
    key: str,
    label: str,
    markets: tuple[str, ...],
    credential_fields: tuple[CredentialField, ...] = (),
    note: str = "",
) -> BrokerProvider:
    return BrokerProvider(
        key=key,
        label=label,
        status="planned",
        adapter=None,
        capabilities=BrokerCapabilities(
            markets=markets,
            environments=("demo", "live"),
            order_types=(),
            time_in_force=(),
            venue="external",
            live=True,
        ),
        credential_fields=credential_fields,
        note=note,
    )


SUPPORTED: dict[str, BrokerProvider] = {
    PAPER: BrokerProvider(
        key=PAPER,
        label="Paper (internal only)",
        status="internal",
        adapter=PaperAdapter(),
        capabilities=PaperAdapter.capabilities,
        note="Legacy internal paper adapter; the default connection is the user-facing paper venue.",
    ),
    DEFAULT: BrokerProvider(
        key=DEFAULT,
        label="Eastmoney (default)",
        status="available",
        adapter=DefaultAdapter(),
        capabilities=DefaultAdapter.capabilities,
        credential_fields=DefaultAdapter.credential_fields,
        note="Default data + paper connection; Eastmoney/Binance data, internal paper fills.",
    ),
    EXNESS: BrokerProvider(
        key=EXNESS,
        label="Exness (FX/CFD)",
        status="data_only",
        adapter=ExnessAdapter(),
        capabilities=ExnessAdapter.capabilities,
        credential_fields=ExnessAdapter.credential_fields,
        note="Market-data connection only; no trading adapter.",
    ),
    "citic": _planned(
        "citic",
        "CITIC Securities",
        ("cn_a",),
        (CredentialField("CITIC_API_KEY", "API key"),),
        "Execution adapter not installed.",
    ),
    "htsc": _planned(
        "htsc",
        "Huatai Securities",
        ("cn_a",),
        (CredentialField("HTSC_API_KEY", "API key"),),
        "Execution adapter not installed.",
    ),
    "guosen": _planned(
        "guosen",
        "Guosen Securities",
        ("cn_a",),
        (CredentialField("GUOSEN_API_KEY", "API key"),),
        "Execution adapter not installed.",
    ),
    "ctp": _planned(
        "ctp",
        "CTP (futures)",
        ("futures",),
        (
            CredentialField("CTP_USER_ID", "User id"),
            CredentialField("CTP_PASSWORD", "Password"),
            CredentialField("CTP_BROKER_ID", "Broker id"),
            CredentialField("CTP_FRONT", "Front address", secret=False),
        ),
        "Execution adapter not installed.",
    ),
}

# Kept for the existing connection API/UI. Planned providers are listed but
# `connections.create` refuses them.
DEFAULT_BROKERS = tuple(SUPPORTED)
BROKER_LABELS = {key: provider.label for key, provider in SUPPORTED.items()}


def get(key: str) -> BrokerProvider | None:
    return SUPPORTED.get(str(key or ""))


def list_providers() -> list[dict]:
    return [provider.as_dict() for provider in SUPPORTED.values()]


def provider_status() -> list[dict]:
    return [
        {
            "key": provider.key,
            "label": provider.label,
            "status": provider.status,
            "markets": list(provider.markets),
            "note": provider.note,
        }
        for provider in SUPPORTED.values()
    ]


def adapter_for(connection_or_account: dict) -> BrokerAdapter:
    key = str(
        connection_or_account.get("adapter_key")
        or connection_or_account.get("broker")
        or connection_or_account.get("broker_id")
        or PAPER
    )
    if key not in SUPPORTED and key.startswith("brk-"):
        key = PAPER
    provider = get(key)
    if provider is None:
        raise BrokerError(f"unknown broker provider '{key}'")
    if provider.status == "planned" or provider.adapter is None:
        raise BrokerError(
            f"broker '{key}' is not supported yet; add an adapter before connecting"
        )
    return provider.adapter


def _credentials_present(connection: dict, provider: BrokerProvider) -> tuple[bool, list[str]]:
    names = [
        item.strip()
        for item in str(connection.get("credential_env") or "").split(",")
        if item.strip()
    ]
    required = {
        field.name for field in provider.credential_fields if field.required
    }
    optional = {
        field.name for field in provider.credential_fields if not field.required
    }
    missing = [name for name in required if name not in names]
    for name in names:
        if not os.environ.get(name) and name not in optional:
            missing.append(name)
    return not missing, list(dict.fromkeys(missing))


def describe_connection(connection: dict) -> dict:
    """Capability projection for a stored connection (never a secret)."""
    environment = str(connection.get("environment") or "").strip()
    if not environment:
        legacy_mode = str(connection.get("mode") or "").strip()
        broker_key = str(connection.get("broker") or PAPER)
        environment = (
            "live"
            if legacy_mode == "live"
            else "paper"
            if broker_key == PAPER or not legacy_mode
            else "demo"
        )
    key = str(connection.get("adapter_key") or connection.get("broker") or PAPER)
    provider = get(key)
    status_ok = str(connection.get("status") or "active") == "active"
    mode = "paper" if environment in ("paper", "demo") else "live"
    live = environment == "live"
    verified = environment == "paper" or str(connection.get("environment_source") or "") == "verified"
    problems: list[str] = []
    if provider is None:
        problems.append(f"unknown broker provider '{key}'")
        credentials = False
    else:
        credentials, missing = _credentials_present(connection, provider)
        if environment not in provider.capabilities.environments:
            problems.append(f"provider '{key}' does not support the {environment} environment")
        if missing:
            problems.append("; ".join(f"${name} is not set" for name in missing))
    if not status_ok:
        problems.append("connection is disabled")
    installed = bool(provider and provider.adapter is not None)
    data_only = bool(provider and provider.capabilities.data_only)
    if provider is not None and provider.status == "planned":
        problems.append(f"broker '{key}' is not supported yet")
    if (
        installed
        and not data_only
        and provider is not None
        and environment not in provider.capabilities.environments
    ):
        problems.append(f"adapter '{key}' does not support {environment}")
    data_ok = status_ok and provider is not None and credentials and (
        provider.status != "planned"
    )
    trading_ok = (
        status_ok
        and provider is not None
        and installed
        and not data_only
        and credentials
        and environment in provider.capabilities.environments
    )
    return {
        "broker": key,
        "adapter": key if installed and not data_only else None,
        "mode": mode,
        "environment": environment,
        "live": live,
        "venue": provider.capabilities.venue if provider else "external",
        "installed": installed,
        "data_only": data_only,
        "data_ok": bool(data_ok),
        "trading_ok": bool(trading_ok),
        "verified": bool(verified),
        "supports_cancel": bool(provider and provider.capabilities.supports_cancel),
        "supports_partial_fills": bool(
            provider and provider.capabilities.supports_partial_fills
        ),
        "ok": bool(data_ok),
        "detail": "; ".join(problems)
        or ("paper fills are handled internally" if environment == "paper" else "connection is ready"),
    }


def probe(connection: dict) -> BrokerHealth:
    key = str(connection.get("adapter_key") or connection.get("broker") or PAPER)
    provider = get(key)
    if provider is None or provider.adapter is None:
        return BrokerHealth(
            ok=False,
            data_ok=False,
            trading_ok=False,
            verified=False,
            detail=f"broker '{key}' has no adapter",
        )
    return provider.adapter.probe(connection)


__all__ = [
    "BROKER_LABELS",
    "BrokerProvider",
    "DEFAULT_BROKERS",
    "ENVIRONMENTS",
    "MARKETS",
    "MODES",
    "SUPPORTED",
    "adapter_for",
    "describe_connection",
    "get",
    "list_providers",
    "probe",
    "provider_status",
]
