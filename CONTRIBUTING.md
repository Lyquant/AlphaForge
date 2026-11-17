# Contributing to AlphaForge

## Setup

```bash
createdb alphaforge test  # dev + test databases
make install             # creates .venv and installs dependencies
make db-init             # creates the PostgreSQL schema
pre-commit install
```

## Code Standards

- **Formatter**: ruff (auto-formatted on commit via pre-commit)
- **Linter**: ruff with E, F, W, I, UP, B, SIM rules
- **Type checker**: mypy (permissive — `disallow_untyped_defs = false`)
- **Line length**: 100 characters

## Commit Messages

Follow conventional commits:

```
feat: add rolling IC analysis page
fix: handle NaN in factor IC calculation
docs: update README with deployment steps
```

## Testing

```bash
createdb alphaforge_test   # first time only

# Run all tests (uses TEST_DATABASE_URL, default alphaforge_test)
make test

# Run with coverage
make test-cov

# Run a specific test file
DATABASE_URL=postgresql://localhost:5432/alphaforge_test \
  .venv/bin/python -m pytest backend/core/tests/test_db.py -v
```

## Module Ownership

| Module | Primary |
|--------|---------|
| backend/ | Backend |
| frontend/ | Frontend |

## Adding New Features

1. Create a branch from `main`
2. Write code with type hints where practical
3. Add tests for new functionality
4. Run `make check` before pushing
5. Open a PR with description of changes

## Local Data

- Metadata, IC summaries and monitoring history live in PostgreSQL (`DATABASE_URL`).
- `data/` is gitignored and no longer used by the application.
- Dropping and recreating the database is safe: re-run `make db-init`, `make seed`, and re-run ingest from the mining side.
