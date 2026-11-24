# AlphaForge MCP server

A stdio MCP server that exposes the Agent Gateway (`/api/agent/v1`) as seven
tools:

| Tool | Purpose |
|---|---|
| `authoring_contract` | Strategy/indicator API surface and limits |
| `list_strategies` | Registered strategies |
| `list_indicators` | Built-in indicators and parameters |
| `compile_strategy_code` | Validate code, return a manifest or errors |
| `save_strategy_source` | Compile and register a code strategy |
| `submit_backtest` | Queue a backtest; returns job/run ids |
| `get_job` | Job status, progress and optional logs |

## Install

```bash
.venv/bin/pip install -e ".[agent]"
```

## Run

```bash
ALPHAFORGE_URL=http://127.0.0.1:8200 \
ALPHAFORGE_API_TOKEN=<token> \
PYTHONPATH=. .venv/bin/python -m mcp_server.server
```

`ALPHAFORGE_API_TOKEN` may be omitted while `REQUIRE_API_TOKEN=false`.

## Claude Code / Orca config

```json
{
  "mcpServers": {
    "alphaforge": {
      "command": "/Users/lx/quant/AlphaForge/.venv/bin/python",
      "args": ["-m", "mcp_server.server"],
      "cwd": "/Users/lx/quant/AlphaForge",
      "env": {
        "PYTHONPATH": "/Users/lx/quant/AlphaForge",
        "ALPHAFORGE_URL": "http://127.0.0.1:8200"
      }
    }
  }
}
```

Every mutating tool accepts an `idempotency_key` argument, forwarded as the
`Idempotency-Key` header.
