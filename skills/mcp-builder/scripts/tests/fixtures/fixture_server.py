"""A small real MCP server for the harness tests (mcp 2.x MCPServer).

Serves stdio by default; `--http PORT` serves Streamable HTTP on 127.0.0.1.

Tools:
  fixture_echo    returns its text argument
  fixture_fail    raises ToolError, so the client sees an `is_error` result
  fixture_env     returns an environment variable of the server process
  fixture_header  returns the value of the X-Fixture request header (HTTP only)
"""

import os
import sys

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

mcp = MCPServer("fixture-mcp-server")


@mcp.tool()
def fixture_echo(text: str) -> str:
    """Echo text back, prefixed with 'echo: '."""
    return f"echo: {text}"


@mcp.tool()
def fixture_fail(reason: str) -> str:
    """Always fail with the given reason."""
    # ToolError's message reaches the client; any other exception is reported
    # as a generic "Error executing tool ..." by mcp 2.x.
    raise ToolError(f"fixture failure: {reason}")


@mcp.tool()
def fixture_env(name: str) -> str:
    """Return the server process's environment variable `name`, or '<unset>'."""
    return os.environ.get(name, "<unset>")


@mcp.tool()
async def fixture_header(ctx: Context) -> str:
    """Return the X-Fixture HTTP request header, or '<none>'."""
    for key, value in (ctx.headers or {}).items():
        if key.lower() == "x-fixture":
            return value
    return "<none>"


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--http":
        mcp.run(transport="streamable-http", host="127.0.0.1", port=int(sys.argv[2]))
    else:
        mcp.run()
