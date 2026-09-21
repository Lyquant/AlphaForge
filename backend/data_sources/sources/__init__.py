"""Data source adapters.

- baostock: primary daily-bar fetcher
- akshare:  financial statements, and third fallback for bars
- tushare:  validation source (never a fetcher)
"""

import importlib
import logging

logger = logging.getLogger(__name__)

_ADAPTERS = {
    "akshare": "backend.data_sources.sources.akshare_source",
    "baostock": "backend.data_sources.sources.baostock_source",
    "tushare": "backend.data_sources.sources.tushare_source",
}


def get_adapter(name: str):
    """Resolve an adapter module by provider name. None when unknown or unimportable."""
    module_path = _ADAPTERS.get((name or "").strip().lower())
    if module_path is None:
        logger.warning(f"Unknown data source: {name!r}")
        return None
    try:
        return importlib.import_module(module_path)
    except ImportError as e:
        logger.warning(f"Data source {name!r} unavailable: {e}")
        return None


def available_sources() -> list[str]:
    return sorted(_ADAPTERS)
