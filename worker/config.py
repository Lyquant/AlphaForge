"""Training worker local config."""

import os
from pathlib import Path

DATA_ROOT = Path(os.environ.get("TRAINING_DATA_ROOT", Path.home() / ".alphaforge" / "training"))
MODEL_DIR = DATA_ROOT / "models"


def ensure_dirs():
    """Create model directory if it doesn't exist."""
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
