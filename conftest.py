"""Root conftest for AlphaForge tests."""

import os
import sys
import pytest

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


@pytest.fixture(autouse=True)
def set_dev_mode():
    """Set DEV_MODE=true for all tests to skip auth."""
    old = os.environ.get("DEV_MODE")
    os.environ["DEV_MODE"] = "true"
    yield
    if old is not None:
        os.environ["DEV_MODE"] = old
    else:
        os.environ.pop("DEV_MODE", None)
