"""The MCP server exposes the Agent Gateway tools."""

from __future__ import annotations

import asyncio

import pytest

mcp = pytest.importorskip("mcp")


def test_mcp_server_lists_the_agent_tools():
    from mcp_server.server import server

    tools = asyncio.run(server.list_tools())
    names = {tool.name for tool in tools}
    assert {
        "authoring_contract",
        "compile_strategy_code",
        "save_strategy_source",
        "submit_backtest",
        "get_job",
    } <= names
