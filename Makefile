# AlphaForge - Makefile
#
# Factor registry and management UI, fronting Qlib. Two deployment modes:
#   local: full Qlib compute (default)
#   cloud: metadata + REST ingest only (no Qlib in the image)
#
# Local runs inside the Qlib project's virtualenv, which already carries pyqlib:
#   QLIB_VENV ?= /Users/lx/quant/Qlib/.venv
#
# Usage:
#   make install         Install this project's dependencies into the venv
#   make dev-backend     Start the backend (port 8200); COMPUTE_ENABLED defaults to true
#   make dev-cloud       Start in cloud mode (COMPUTE_ENABLED=false); no Qlib needed
#   make seed            Register the Alpha158 demo factor set
#   make build-image     Build the cloud-mode Docker image (no pyqlib)
#   make lint            Run ruff check
#   make format          Run ruff format + fix
#   make typecheck       Run mypy
#   make check           lint + typecheck
#   make test            Run pytest
#   make test-cov        Run pytest with coverage
#   make clean           Remove cache files

QLIB_VENV ?= /Users/lx/quant/Qlib/.venv
PY := $(QLIB_VENV)/bin/python

.PHONY: install dev-backend dev-cloud seed build-image lint format typecheck check test test-cov clean

# ── Install ──
# The venv is uv-managed (no pip), and pyqlib is already there.

install:
	uv pip install --python $(PY) -e ".[dev]"

# ── Development ──

# Local mode: full Qlib. QLIB_PROVIDER_URI must point at a populated binary store.
dev-backend:
	PYTHONPATH=. $(PY) -m uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 --reload

# Cloud mode: metadata + UI only. No Qlib. Set REQUIRE_API_TOKEN=true and
# ALPHAFORGE_API_TOKEN=<...> in production.
dev-cloud:
	COMPUTE_ENABLED=false REQUIRE_API_TOKEN=true \
		PYTHONPATH=. $(PY) -m uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 --reload

# Register Qlib's Alpha158 expressions as a demo set (idempotent).
seed:
	PYTHONPATH=. $(PY) -m backend.factors.seed

# ── Deployment ──

# Build the cloud-mode Docker image. The image does NOT install pyqlib; it
# only needs FastAPI + Pydantic + Uvicorn.
build-image:
	docker build -t alphaforge:latest .

# ── Code Quality ──

lint:
	ruff check backend/

format:
	ruff format backend/
	ruff check --fix backend/

typecheck:
	mypy backend/

check: lint typecheck

# ── Tests ──

test:
	$(PY) -m pytest

test-cov:
	$(PY) -m pytest --cov=backend --cov-report=term-missing

# ── Cleanup ──

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .ruff_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .mypy_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name '*.pyc' -delete 2>/dev/null || true
	rm -rf .coverage htmlcov/
