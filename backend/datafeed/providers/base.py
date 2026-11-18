"""The provider contract shared by every upstream data source."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import pandas as pd


@dataclass
class ProviderStatus:
    """Everything the Data page needs to describe one source."""

    name: str
    label: str
    installed: bool = False
    configured: bool = False
    detail: str = ""
    last_error: str = ""
    capabilities: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "installed": self.installed,
            "configured": self.configured,
            "detail": self.detail,
            "last_error": self.last_error,
            "capabilities": self.capabilities,
        }


class Provider(Protocol):
    """A data source that can fill the catalog's datasets."""

    name: str
    label: str

    def capabilities(self) -> list[str]:
        """Catalog dataset names this provider can serve."""
        ...

    def status(self) -> ProviderStatus:
        """Whether the provider is installed, configured and healthy."""
        ...

    def fetch_daily(self, start: str, end: str, symbols: list[str] | None = None) -> pd.DataFrame:
        """Raw daily bars in TuShare `daily` shape (unadjusted)."""
        ...

    def fetch_stock_basic(self) -> pd.DataFrame:
        """Listing reference table (list_date, delist_date, float_share, ...)."""
        ...

    def fetch_namechange(self) -> pd.DataFrame:
        """Name changes, used to rebuild ST intervals."""
        ...

    def fetch_index_daily(self, start: str, end: str, code: str = "000300.SH") -> pd.DataFrame:
        """Index daily bars."""
        ...

    def fetch_trade_cal(self, start: str, end: str) -> pd.DataFrame:
        """Trading calendar for the given window."""
        ...


__all__ = ["Provider", "ProviderStatus"]
