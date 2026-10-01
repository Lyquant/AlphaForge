# Contributing to AlphaForge

## Setup

```bash
make install          # installs into the Qlib project's venv (see CLAUDE.md)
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
# Run all tests
make test

# Run with coverage
make test-cov

# Run a specific test file
make test ARGS="backend/core/tests/test_db.py -v"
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

- `data/` (the SQLite metadata database and, once merged, the Qlib binary store) is gitignored
- The Qlib data set is read-only from this project's point of view — data maintenance lives in the Qlib project
- Deleting `data/alphaforge.db` is safe: re-register factors (`make seed`) and re-compute
