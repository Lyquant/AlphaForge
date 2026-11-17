"""Start the AlphaForge dashboard.

Usage:
    PYTHONPATH=. python -m backend.scripts.start_dashboard
"""

import sys
from pathlib import Path

# Ensure the repository root is importable.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

print("Starting AlphaForge Dashboard...")
print("   -> http://localhost:8200")
print("   -> API docs: http://localhost:8200/docs")

uvicorn.run(
    "backend.dashboard.app:app",
    host="0.0.0.0",
    port=8200,
    reload=True,
)
