"""MCP client used by the agents to read the database through the FastMCP server.

MCP_URL empty  -> in-memory transport to app.mcp_server (same process, no extra service)
MCP_URL set    -> streamable HTTP, e.g. http://127.0.0.1:8040/mcp (python -m app.mcp_server --http)
"""
import asyncio

from fastmcp import Client

from . import config


def _target():
    if config.MCP_URL:
        return config.MCP_URL
    from .mcp_server import mcp

    return mcp


def label() -> str:
    return f"MCP over HTTP ({config.MCP_URL})" if config.MCP_URL else "MCP (FastMCP, in-memory transport)"


def call(tool: str, args: dict | None = None):
    """Call one MCP tool and return its structured result. Tool errors raise (fastmcp ToolError)."""

    async def go():
        async with Client(_target(), timeout=60) as client:
            res = await client.call_tool(tool, args or {})
            return res.data if res.data is not None else res.structured_content

    return asyncio.run(go())  # agents run in worker threads, which have no event loop of their own
