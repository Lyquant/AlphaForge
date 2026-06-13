# AlphaForge - Makefile
#
# Usage:
#   make setup-venvs     Create conda environments (af-backend, af-worker)
#   make dev-backend     Start backend server (port 8200)
#   make dev-worker      Start training worker
#   make dev-all         Start both backend and worker
#   make install         Install dependencies
#   make lint            Run ruff check
#   make format          Run ruff format + fix
#   make typecheck       Run mypy
#   make check           lint + typecheck
#   make test            Run pytest
#   make test-cov        Run pytest with coverage
#   make clean           Remove cache files
#   make deploy-backend  Deploy backend to remote server
#   make deploy-frontend Deploy frontend to remote server
#   make deploy-all      Deploy backend + frontend
#   make deploy-worker   Deploy training worker
#   make deploy-trading  Deploy trading terminal
#   make deploy-all      Deploy all ends (backend + frontend + trading)
#   make factor-pipeline Run factor mining → screening → backtest → output strategy config

.PHONY: setup-venvs dev-backend dev-worker dev-all install lint format typecheck check test test-cov clean deploy-backend deploy-frontend deploy-all deploy-worker deploy-trading factor-pipeline

# ── Development ──

setup-venvs:
	bash scripts/setup_venvs.sh

dev-backend:
	bash scripts/start_backend.sh

dev-worker:
	bash scripts/start_worker.sh

dev-all:
	bash scripts/start_all.sh

# ── Dependencies ──

install:
	pip install -e ".[dev]"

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
	pytest

test-cov:
	pytest --cov=backend --cov-report=term-missing

# ── Cleanup ──

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .ruff_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .mypy_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name '*.pyc' -delete 2>/dev/null || true
	rm -rf .coverage htmlcov/

# ── Deployment (direct SSH connection)
# Config: copy .deploy.env.example to .deploy.env and fill in server details

deploy-backend:
	bash scripts/deploy_backend.sh

deploy-frontend:
	bash scripts/deploy_frontend.sh

deploy-worker:
	bash scripts/deploy_worker.sh

deploy-trading:
	bash scripts/deploy_trading.sh

deploy-all: deploy-backend deploy-frontend deploy-trading

# ── Factor Pipeline ──

factor-pipeline:
	PYTHONPATH=. python -m backend.scripts.factor_pipeline
