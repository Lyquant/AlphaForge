"""启动 AlphaForge Dashboard.

Usage:
    python -m dashboard.app
    # or
    python scripts/start_dashboard.py
"""

import sys
from pathlib import Path

# Ensure project root is in path
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn

print("🔥 Starting AlphaForge Dashboard...")
print("   → http://localhost:8200")
print("   → API docs: http://localhost:8200/docs")

uvicorn.run(
    "dashboard.app:app",
    host="0.0.0.0",
    port=8200,
    reload=True,
)
