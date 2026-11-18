"""Data sources — one adapter per upstream interface.

Every provider returns raw frames in the TuShare shape (ts_code, trade_date,
open/high/low/close/pre_close/pct_chg/vol/amount) so the field semantics in
``datafeed.fields`` stay provider-agnostic.
"""

from backend.datafeed.providers.baostock import BaostockProvider
from backend.datafeed.providers.base import Provider, ProviderStatus
from backend.datafeed.providers.registry import (
    get_provider,
    provider_status,
    resolve_provider_chain,
)
from backend.datafeed.providers.tushare import TushareProvider

__all__ = [
    "BaostockProvider",
    "Provider",
    "ProviderStatus",
    "TushareProvider",
    "get_provider",
    "provider_status",
    "resolve_provider_chain",
]
