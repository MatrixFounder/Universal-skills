"""Lightweight connection handling for MCP servers.

Targets the MCP Python SDK 2.x client API (`mcp>=2.3,<3`, see requirements.txt).
The 2.x client still talks to servers built on SDK 1.x: the protocol version is
negotiated at `initialize`, not fixed by the client library.

Derived from skills/mcp-builder/scripts/connections.py in anthropics/skills (Apache-2.0) and
modified in this repository; see the repository's THIRD_PARTY_NOTICES.md.
"""

import json
from abc import ABC, abstractmethod
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import PaginatedRequestParams

# The MCP transports' own defaults: 30 s for connect/write/pool, 300 s for read,
# because a server may hold a response stream open while a tool runs. Spelled
# out rather than taken from `create_mcp_http_client`, which lives in the
# private `mcp.shared._httpx_utils`; the SDK's migration guide builds the
# `httpx2.AsyncClient` by hand the same way.
HTTP_TIMEOUT = httpx2.Timeout(30.0, read=300.0)


class MCPConnection(ABC):
    """Base class for MCP server connections."""

    def __init__(self):
        self.session = None
        self._stack = None

    @abstractmethod
    async def _open_streams(self, stack: AsyncExitStack):
        """Open the transport inside `stack` and return its streams tuple."""

    async def __aenter__(self):
        """Initialize MCP server connection."""
        self._stack = AsyncExitStack()
        await self._stack.__aenter__()

        try:
            result = await self._open_streams(self._stack)

            if len(result) == 2:
                read, write = result
            elif len(result) == 3:
                read, write, _ = result
            else:
                raise ValueError(f"Unexpected context result: {result}")

            session_ctx = ClientSession(read, write)
            self.session = await self._stack.enter_async_context(session_ctx)
            await self.session.initialize()
            return self
        except BaseException:
            await self._stack.__aexit__(None, None, None)
            raise

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Clean up MCP server connection resources."""
        if self._stack:
            await self._stack.__aexit__(exc_type, exc_val, exc_tb)
        self.session = None
        self._stack = None

    async def list_tools(self) -> list[dict[str, Any]]:
        """Retrieve every tool the server offers, in the Claude API tool format.

        Follows `next_cursor`: a server that paginates `tools/list` would
        otherwise hide every tool after its first page from the evaluation.
        A cursor the server already returned is an error, not a next page:
        following it would loop forever.
        """
        tools = []
        cursor = None
        seen_cursors = set()
        while True:
            params = PaginatedRequestParams(cursor=cursor) if cursor else None
            response = await self.session.list_tools(params=params)
            for tool in response.tools:
                entry = {"name": tool.name, "input_schema": tool.input_schema}
                # The Claude API rejects `"description": null`; omit it instead.
                if tool.description:
                    entry["description"] = tool.description
                tools.append(entry)
            cursor = response.next_cursor
            if not cursor:
                return tools
            if cursor in seen_cursors:
                raise RuntimeError(f"tools/list returned the cursor {cursor!r} twice; stopping pagination")
            seen_cursors.add(cursor)

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        """Call a tool and return the SDK's `CallToolResult` unchanged.

        Use `render_tool_result` to turn it into text for a model.
        """
        return await self.session.call_tool(tool_name, arguments=arguments)


class MCPConnectionStdio(MCPConnection):
    """MCP connection using standard input/output."""

    def __init__(self, command: str, args: list[str] = None, env: dict[str, str] = None):
        super().__init__()
        self.command = command
        self.args = args or []
        self.env = env

    async def _open_streams(self, stack):
        # `env` is merged over the SDK's safe default environment (PATH, HOME, ...),
        # so `-e KEY=VALUE` adds variables without hiding the command from PATH.
        params = StdioServerParameters(command=self.command, args=self.args, env=self.env)
        return await stack.enter_async_context(stdio_client(params))


class MCPConnectionSSE(MCPConnection):
    """MCP connection using Server-Sent Events (the transport deprecated in 2025-03-26)."""

    def __init__(self, url: str, headers: dict[str, str] = None):
        super().__init__()
        self.url = url
        self.headers = headers or {}

    async def _open_streams(self, stack):
        return await stack.enter_async_context(sse_client(url=self.url, headers=self.headers))


class MCPConnectionHTTP(MCPConnection):
    """MCP connection using Streamable HTTP."""

    def __init__(self, url: str, headers: dict[str, str] = None):
        super().__init__()
        self.url = url
        self.headers = headers or {}

    async def _open_streams(self, stack):
        # mcp 2.x takes headers on the HTTP client, not on the transport. A client
        # we pass in is ours to close: the transport closes only one it created.
        http_client = await stack.enter_async_context(
            httpx2.AsyncClient(headers=self.headers, timeout=HTTP_TIMEOUT)
        )
        return await stack.enter_async_context(
            streamable_http_client(self.url, http_client=http_client)
        )


def _describe_block(block: Any) -> str:
    """JSON for a non-text content block, with binary payloads left out.

    A base64 image or blob can run to megabytes; the model gains nothing from
    reading it as text, and it would crowd the real answer out of the context.
    """
    data = block.model_dump(mode="json", by_alias=True, exclude_none=True)
    for holder in (data, data.get("resource") or {}):
        for key in ("data", "blob"):
            if isinstance(holder.get(key), str):
                holder[key] = f"<{len(holder[key])} base64 characters omitted>"
    return json.dumps(data, ensure_ascii=False)


def render_tool_result(result: Any) -> tuple[str, bool]:
    """Turn a `CallToolResult` into (text for the model, is_error).

    Content blocks are pydantic models, not JSON-serializable values: passing
    `result.content` to `json.dumps` raises TypeError, which is how every tool
    call in this harness used to reach the model as an error message.
    """
    parts = []
    for block in result.content or []:
        if block.type == "text":
            parts.append(block.text)
        elif block.type == "resource" and getattr(block.resource, "text", None) is not None:
            parts.append(block.resource.text)
        else:
            parts.append(_describe_block(block))
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    return "\n".join(parts), bool(result.is_error)


def create_connection(
    transport: str,
    command: str = None,
    args: list[str] = None,
    env: dict[str, str] = None,
    url: str = None,
    headers: dict[str, str] = None,
) -> MCPConnection:
    """Factory function to create the appropriate MCP connection.

    Args:
        transport: Connection type ("stdio", "sse", or "http")
        command: Command to run (stdio only)
        args: Command arguments (stdio only)
        env: Environment variables (stdio only)
        url: Server URL (sse and http only)
        headers: HTTP headers (sse and http only)

    Returns:
        MCPConnection instance
    """
    transport = transport.lower()

    if transport == "stdio":
        if not command:
            raise ValueError("Command is required for stdio transport")
        return MCPConnectionStdio(command=command, args=args, env=env)

    elif transport == "sse":
        if not url:
            raise ValueError("URL is required for sse transport")
        return MCPConnectionSSE(url=url, headers=headers)

    elif transport in ["http", "streamable_http", "streamable-http"]:
        if not url:
            raise ValueError("URL is required for http transport")
        return MCPConnectionHTTP(url=url, headers=headers)

    else:
        raise ValueError(f"Unsupported transport type: {transport}. Use 'stdio', 'sse', or 'http'")
