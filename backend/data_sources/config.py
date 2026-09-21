"""Data source configuration — which data types use which source.

Centralized configuration for multi-source data routing:
- daily_bars → BaoStock / AkShare
- fundamental → AkShare / BaoStock
- stock_info → BaoStock / AkShare
- factor_computation → pipeline (internal)
- validation → TuShare (cross-checks fetched bars)

Each source has:
- priority: primary source for the data type
- fallback: secondary source if primary fails
- config: source-specific parameters

The runtime source of truth is the settings section `data.sources`; this map
mirrors its defaults.
"""

from typing import Optional

# ── Data Source Types ──
SOURCE_AKSHARE = "akshare"
SOURCE_BAOSTOCK = "baostock"
SOURCE_TUSHARE = "tushare"  # validation only, never fetches bars
SOURCE_PIPELINE = "pipeline"  # Internal factor computation

VALIDATOR_SOURCE = SOURCE_TUSHARE

# ── Default Source Mapping ──
# Maps data_type -> (primary_source, fallback_sources)
DEFAULT_SOURCE_MAP: dict[str, tuple[str, list[str]]] = {
    "daily_bars": (SOURCE_BAOSTOCK, [SOURCE_AKSHARE]),
    "fundamental": (SOURCE_AKSHARE, [SOURCE_BAOSTOCK]),
    "stock_info": (SOURCE_BAOSTOCK, [SOURCE_AKSHARE]),
    "factor_values": (SOURCE_PIPELINE, []),
}

# ── Source Config ──
class SourceConfig:
    """Configuration for a specific data source."""

    def __init__(
        self,
        name: str,
        url: str = "",
        api_key: str = "",
        timeout: int = 30,
        max_retries: int = 3,
        rate_limit: int = 10,  # requests per second
        enabled: bool = True,
    ):
        self.name = name
        self.url = url
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.rate_limit = rate_limit
        self.enabled = enabled


# ── Runtime Source Registry ──
class SourceRegistry:
    """Registry of available data sources with routing logic."""

    def __init__(self):
        self._sources: dict[str, SourceConfig] = {}
        self._source_map: dict[str, tuple[str, list[str]]] = dict(DEFAULT_SOURCE_MAP)

        # Register default sources
        self.register(SourceConfig(SOURCE_BAOSTOCK, enabled=True))
        self.register(SourceConfig(SOURCE_AKSHARE, enabled=True))
        self.register(SourceConfig(SOURCE_TUSHARE, enabled=True))
        self.register(SourceConfig(SOURCE_PIPELINE, enabled=True))

    def register(self, config: SourceConfig):
        """Register a data source configuration."""
        self._sources[config.name] = config

    def get_source(self, data_type: str) -> Optional[str]:
        """Get the primary enabled source for a data type."""
        primary, fallbacks = self._source_map.get(data_type, (None, []))
        if primary and self._sources.get(primary, SourceConfig(primary)).enabled:
            return primary
        for fb in fallbacks:
            if self._sources.get(fb, SourceConfig(fb)).enabled:
                return fb
        return None

    def get_fallbacks(self, data_type: str) -> list[str]:
        """Get fallback sources for a data type."""
        _, fallbacks = self._source_map.get(data_type, (None, []))
        return [fb for fb in fallbacks
                if self._sources.get(fb, SourceConfig(fb)).enabled]

    def set_source(self, data_type: str, source: str):
        """Override the source for a data type."""
        primary, fallbacks = self._source_map.get(data_type, (None, []))
        new_fallbacks = [primary] + [f for f in fallbacks if f != source]
        self._source_map[data_type] = (source, new_fallbacks)

    def get_config(self, source_name: str) -> SourceConfig:
        """Get configuration for a source."""
        return self._sources.get(source_name, SourceConfig(source_name))


# Global registry instance
registry = SourceRegistry()


# ── Table Name Mapping ──
# Maps canonical (short) table names to actual database table names
# Used by factors module to read data written by data_sources
TABLE_MAP: dict[str, str] = {
    # Daily data
    "daily_bars": "daily_bars",
    "minute_bars": "minute_bars",
    "tick_bars": "tick_bars",

    # Fundamental data — factors uses short names, data_sources uses full names
    "fundamental_balance": "fundamental_balance_sheet",
    "fundamental_cashflow": "fundamental_cash_flow",
    "fundamental_income": "fundamental_income_statement",
    "fundamental_indicators": "fundamental_financial_indicators",
    "fundamental_reports": "fundamental_financial_reports",
    "fundamental_stock_info": "fundamental_stock_info",
    "fundamental_valuation": "fundamental_valuation",
    "fundamental_data_updates": "fundamental_data_updates",

    # Factor data
    "factor_values": "factor_values",
    "factor_registry": "factor_registry",
    "factor_ic_metrics": "factor_ic_metrics",
    "stock_pools": "stock_pools",
}

# ── Database Views for Table Aliases ──
# CREATE VIEW statements to create short-name aliases for factors module
TABLE_VIEWS: list[tuple[str, str]] = [
    ("fundamental_balance", "SELECT * FROM fundamental_balance_sheet"),
    ("fundamental_cashflow", "SELECT * FROM fundamental_cash_flow"),
    ("fundamental_income", "SELECT * FROM fundamental_income_statement"),
    ("fundamental_indicators", "SELECT * FROM fundamental_financial_indicators"),
    ("fundamental_reports", "SELECT * FROM fundamental_financial_reports"),
]


def get_table(canonical_name: str, use_view: bool = True) -> str:
    """Get the actual table/view name for a canonical name.

    If use_view is True, returns the short name (which should be a VIEW).
    If use_view is False or VIEW doesn't exist, returns the full table name.

    Args:
        canonical_name: Short/canonical name (e.g., 'fundamental_balance')
        use_view: If True, return short name; if False, return full name

    Returns:
        Table or view name to use in SQL queries
    """
    full_name = TABLE_MAP.get(canonical_name, canonical_name)

    # If it's a view-mapped name and we want to use views
    if use_view and canonical_name != full_name:
        return canonical_name  # Use the view (short name)

    return full_name  # Use the full table name as fallback


def get_table_name(canonical_name: str) -> str:
    """Get the actual database table name for a canonical name."""
    return TABLE_MAP.get(canonical_name, canonical_name)


def get_canonical_name(table_name: str) -> str:
    """Get the canonical name for a database table name."""
    for canonical, actual in TABLE_MAP.items():
        if actual == table_name:
            return canonical
    return table_name
