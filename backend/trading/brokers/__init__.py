"""Broker integrations: protocol, registry and per-venue adapters."""

from backend.trading.brokers.base import (
    BrokerAccount,
    BrokerAdapter,
    BrokerAuthError,
    BrokerCapabilities,
    BrokerError,
    BrokerFill,
    BrokerHealth,
    BrokerOrder,
    BrokerOrderRequest,
    BrokerPosition,
    BrokerRateLimited,
    BrokerRejected,
    BrokerUnavailable,
    BrokerUnknownState,
    CredentialField,
)
from backend.trading.brokers.registry import (
    BROKER_LABELS,
    DEFAULT_BROKERS,
    ENVIRONMENTS,
    MARKETS,
    MODES,
    SUPPORTED,
    BrokerProvider,
    adapter_for,
    describe_connection,
    get,
    list_providers,
    probe,
    provider_status,
)

_CONFIG_NAMES = {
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
}


def __getattr__(name: str):
    if name in _CONFIG_NAMES:
        from backend.trading import connections

        return getattr(connections, name)
    raise AttributeError(name)


__all__ = [
    "BROKER_LABELS",
    "ENVIRONMENT_LABELS",
    "BrokerAccount",
    "BrokerAdapter",
    "BrokerAuthError",
    "BrokerCapabilities",
    "BrokerError",
    "BrokerFill",
    "BrokerHealth",
    "BrokerOrder",
    "BrokerOrderRequest",
    "BrokerPosition",
    "BrokerProvider",
    "BrokerRateLimited",
    "BrokerRejected",
    "BrokerUnavailable",
    "BrokerUnknownState",
    "CredentialField",
    "DEFAULT_BROKERS",
    "ENVIRONMENTS",
    "MARKETS",
    "MODES",
    "SUPPORTED",
    "adapter_for",
    "check",
    "create_broker",
    "delete_broker",
    "describe_connection",
    "ensure_paper",
    "env_names",
    "get",
    "get_broker",
    "get_broker_by_name",
    "list_brokers",
    "restore_data_default",
    "list_providers",
    "probe",
    "provider_status",
    "seed_data_defaults",
    "seed_defaults",
    "update_broker",
]
