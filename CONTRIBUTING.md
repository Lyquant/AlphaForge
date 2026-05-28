# Contributing to AlphaForge

## Setup

```bash
make install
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
feat: add RL timing environment
fix: handle NaN in factor IC calculation
docs: update README with deployment steps
```

## Testing

```bash
# Run all tests
make test

# Run with coverage
make test-cov

# Run specific test file
pytest server/tests/test_integration.py -v
```

## Module Ownership

| Module | Primary |
|--------|---------|
| server/ | Backend |
| trading/ | Trading |
| worker/ | QuantML |
| frontend/ | Frontend |

## Adding New Features

1. Create a branch from `main`
2. Write code with type hints where practical
3. Add tests for new functionality
4. Run `make check` before pushing
5. Open a PR with description of changes

## Data Protection

- Production data directories (`server/data/daily/`, `server/data/minute/`, `server/data/factors/`, `server/data/qlib/`) are excluded from git
- In production mode (`DEV_MODE=false`), write operations are blocked by middleware
- Always use `DEV_MODE=true` for development work that modifies data
