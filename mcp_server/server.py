"""AlphaForge MCP server — the five tools an agent needs to drive research.

Run it over stdio from an MCP client:

    ALPHAFORGE_URL=http://127.0.0.1:8200 \
    ALPHAFORGE_API_TOKEN=<token> \
    PYTHONPATH=. .venv/bin/python -m mcp_server.server

The server is a thin client over the Agent Gateway; all auth, scopes and
idempotency stay in the HTTP API.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from mcp.server.mcpserver import MCPServer

BASE_URL = os.getenv("ALPHAFORGE_URL", "http://127.0.0.1:8200").rstrip("/")
TOKEN = os.getenv("ALPHAFORGE_API_TOKEN", "").strip()

server = MCPServer(
    "alphaforge",
    instructions=(
        "AlphaForge strategy research: fetch the authoring contract, compile Python "
        "strategy code, save it, submit a backtest and read the job. Use the "
        "Idempotency-Key header semantics by passing a stable key per operation."
    ),
)


def _request(method: str, path: str, payload: dict | None = None, key: str = "") -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=body,
        method=method,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}),
            **({"Idempotency-Key": key} if key else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return payload if isinstance(payload, dict) else {"data": payload}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        return {"error": f"HTTP {exc.code}", "detail": detail}
    except urllib.error.URLError as exc:
        return {"error": "connection failed", "detail": str(exc)}


@server.tool()
def authoring_contract() -> dict:
    """Return the strategy/indicator authoring contract and limits."""
    return _request("GET", "/api/agent/v1/authoring-contract")


@server.tool()
def list_strategies() -> dict:
    """List the registered strategies."""
    return _request("GET", "/api/agent/v1/strategies")


@server.tool()
def list_indicators() -> dict:
    """List built-in technical indicators and their parameters."""
    return _request("GET", "/api/agent/v1/indicators")


@server.tool()
def compile_strategy_code(
    code: str,
    market: str = "cn_a",
    interval: str = "1d",
    params: dict | None = None,
    idempotency_key: str = "",
) -> dict:
    """Compile strategy code without saving it; returns a manifest or errors."""
    return _request(
        "POST",
        "/api/agent/v1/strategy-sources/compile",
        {"code": code, "market": market, "interval": interval, "params": params or {}},
        idempotency_key,
    )


@server.tool()
def save_strategy_source(
    name: str,
    code: str,
    description: str = "",
    market: str = "cn_a",
    interval: str = "1d",
    params: dict | None = None,
    idempotency_key: str = "",
) -> dict:
    """Compile and register a new code strategy."""
    return _request(
        "POST",
        "/api/agent/v1/strategy-sources",
        {
            "name": name,
            "code": code,
            "description": description,
            "market": market,
            "interval": interval,
            "params": params or {},
        },
        idempotency_key,
    )


@server.tool()
def submit_backtest(
    strategy_id: str,
    start_date: str = "",
    end_date: str = "",
    initial_cash: float = 1_000_000.0,
    name: str = "",
    idempotency_key: str = "",
) -> dict:
    """Queue a backtest; returns the job_id and run_id."""
    return _request(
        "POST",
        "/api/agent/v1/backtests",
        {
            "strategy_id": strategy_id,
            "start_date": start_date,
            "end_date": end_date,
            "initial_cash": initial_cash,
            "name": name,
        },
        idempotency_key,
    )


@server.tool()
def get_job(job_id: str, logs: bool = False) -> dict:
    """Read a backtest job's status, progress and (optionally) logs."""
    suffix = "?logs=true" if logs else ""
    return _request("GET", f"/api/agent/v1/jobs/{job_id}{suffix}")


if __name__ == "__main__":
    server.run("stdio")
