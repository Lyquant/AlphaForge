"""Data module — market and reference data acquisition.

The catalog mirrors TuShare's tables and fields (2000-point tier) so switching
the source does not change the schema. BaoStock fills the bars today; TuShare
takes over the rest once the token allows it.
"""

from backend.datafeed.catalog import CATALOG, Dataset
from backend.datafeed.catalog import get as get_dataset

__all__ = ["CATALOG", "Dataset", "get_dataset"]
