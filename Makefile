# AlphaForge - Makefile
#
# Standalone factor registry backed by PostgreSQL.
#
# Usage:
#   make install         Create .venv and install dependencies
#   make db-init         Create the PostgreSQL schema (idempotent)
#   make dev-backend     Start the backend on :8200
#   make seed            Register the Alpha158 demo factor set
#   make seed-membership Seed csi300 membership from a Qlib instruments file
#   make ledger-collect  Map backtest runs into the experiment ledger
#   make ledger-summary  Print the daily experiment-ledger summary
#   make lint            Run ruff check
#   make format          Run ruff format + fix
#   make typecheck       Run mypy
#   make check           lint + typecheck
#   make test            Run pytest against the test database
#   make test-cov        Run pytest with coverage
#   make clean           Remove cache files

PY ?= .venv/bin/python
DATABASE_URL ?= postgresql://localhost:5432/alphaforge

.PHONY: install db-init dev-backend seed seed-membership ledger-collect ledger-summary lint format typecheck check test test-ci test-ci-github test-cov test-parity clean

# ── Install ──

install:
	python3 -m venv .venv
	.venv/bin/pip install -e ".[dev]"

# ── Database ──

db-init:
	DATABASE_URL="$(DATABASE_URL)" PYTHONPATH=. $(PY) -c \
		"from backend.core.db import init_schema; raise SystemExit(0 if init_schema() else 1)"

# ── Development ──

dev-backend:
	DATABASE_URL="$(DATABASE_URL)" PYTHONPATH=. $(PY) -m uvicorn backend.dashboard.app:app \
		--host 0.0.0.0 --port 8200 --reload --timeout-graceful-shutdown 5

seed:
	DATABASE_URL="$(DATABASE_URL)" PYTHONPATH=. $(PY) -m backend.factors.seed

# Path to a tab-separated csi300 instruments file (ts_code, in_date, out_date).
CSI300_FILE ?=

seed-membership:
	@test -n "$(CSI300_FILE)" || { echo 'error: set CSI300_FILE=/path/to/csi300.txt'; exit 1; }
	DATABASE_URL="$(DATABASE_URL)" PYTHONPATH=. $(PY) scripts/seed_market_membership.py \
		--csi300 "$(CSI300_FILE)"

# ── Experiment ledger ──

ledger-collect:
	DATABASE_URL="$(DATABASE_URL)" PYTHONPATH=. $(PY) -m backend.ledger.collector $(ARGS)

ledger-summary:
	DATABASE_URL="$(DATABASE_URL)" PYTHONPATH=. $(PY) -m backend.ledger.summary $(ARGS)

# ── Code Quality ──

lint:
	$(PY) -m ruff check backend/ scripts/

format:
	$(PY) -m ruff format backend/ scripts/
	$(PY) -m ruff check --fix backend/ scripts/

typecheck:
	$(PY) -m mypy backend/

check: lint typecheck

# ── Tests ──

MARKET_DATABASE_URL ?= postgresql://localhost:5432/qlib_cn

test:
	DATABASE_URL="$${TEST_DATABASE_URL:-postgresql://localhost:5432/alphaforge_test}" \
		MARKET_DATABASE_URL="$${MARKET_DATABASE_URL:-postgresql://localhost:5432/qlib_cn}" \
		$(PY) -m pytest

TEST_CI_IGNORES = \
	--ignore=backend/factors/tests/test_engine_integration.py \
	--ignore=backend/trading/tests/test_plans.py \
	--ignore=backend/indicators/tests/test_alerts.py \
	--ignore=backend/backtest/tests/test_worker.py

test-ci:
	DATABASE_URL="$${TEST_DATABASE_URL:-postgresql://localhost:5432/alphaforge_test}" \
		MARKET_DATABASE_URL="$${MARKET_DATABASE_URL:-postgresql://localhost:5432/qlib_cn}" \
		$(PY) -m pytest $(TEST_CI_IGNORES)

# CI has no market snapshot, so the tests marked market_integration are skipped.
test-ci-github:
	DATABASE_URL="$${TEST_DATABASE_URL:-postgresql://localhost:5432/alphaforge_test}" \
		MARKET_DATABASE_URL="$${MARKET_DATABASE_URL:-postgresql://localhost:5432/qlib_cn}" \
		$(PY) -m pytest $(TEST_CI_IGNORES) -m "not market_integration"

test-cov:
	DATABASE_URL="$${TEST_DATABASE_URL:-postgresql://localhost:5432/alphaforge_test}" \
		MARKET_DATABASE_URL="$${MARKET_DATABASE_URL:-postgresql://localhost:5432/qlib_cn}" \
		$(PY) -m pytest --cov=backend --cov-report=term-missing

# Numeric parity against a pyqlib oracle (pyqlib is not a service dependency).
PARITY_FACTORS ?= a158_KMID a158_SUMD5 a158_RESI5 a158_RANK5 a158_CORR5

test-parity:
	@for f in $(PARITY_FACTORS); do \
		DATABASE_URL="$(DATABASE_URL)" MARKET_DATABASE_URL="$(MARKET_DATABASE_URL)" \
		PYTHONPATH=. $(PY) scripts/parity/compare_engine.py --factor-name $$f \
			--market csi300 --start 2026-01-01 --end 2026-06-30 --limit 30 || exit 1; \
	done

# ── Cleanup ──

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .ruff_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .mypy_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name '*.pyc' -delete 2>/dev/null || true
	rm -rf .coverage htmlcov/

lock:
	.venv/bin/pip freeze | grep -v "^-e" > requirements.lock
