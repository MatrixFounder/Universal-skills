# Python MCP Server Implementation Guide (SDK v2)

This guide covers building MCP servers with **v2 of the MCP Python SDK** (`mcp` 2.x, class `MCPServer`), the current release. If the project already depends on `mcp<2` and imports `FastMCP` from `mcp.server.fastmcp`, use the [v1 guide](./python_mcp_server.md) or migrate first (see [Migrating a v1 Server](#migrating-a-v1-server)).

The full v2 documentation index is `https://py.sdk.modelcontextprotocol.io/llms.txt`; every page is also served as markdown at its `index.md` URL. Code patterns follow the SDK's own documentation; this guide's structure mirrors the [TypeScript v2 guide](./node_mcp_server_v2.md).

> Structure and several passages are adapted from the TypeScript v2 guide, itself derived from [anthropics/skills](https://github.com/anthropics/skills) (Apache-2.0); the Python code and SDK facts were written here from the Python SDK's documentation. See the repository's `THIRD_PARTY_NOTICES.md`.
>
> Written for `mcp` 2.3.0, checked 2026-11-28. `scripts/tests/test_py_guide.py` runs the one-screen server, the complete example (against a local fake of the Example API), the self-check script, and the resources-and-prompts example exactly as written here.

---

## Quick Reference

### Install

Into the project's own virtual environment, never globally:

```bash
python3 -m venv .venv
.venv/bin/pip install "mcp>=2.3,<3" "httpx2>=2.10,<3"
```

- Python 3.11 or newer: `mcp` accepts 3.10, but its HTTP dependency `httpx2` needs 3.11
- `httpx2` is the maintained `httpx` fork that `mcp` 2.x itself uses; it is already installed with `mcp`, so the upstream API client below adds no dependency. Declare it anyway, because the server imports it

### A Server in One Screen

```python
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("example-mcp-server", version="1.0.0")


@mcp.tool(title="Greet", annotations=ToolAnnotations(read_only_hint=True))
def example_greet(name: str) -> str:
    """Greet someone by name."""
    return f"Hello, {name}!"


if __name__ == "__main__":
    mcp.run()  # stdio; never print() to stdout, it carries the protocol
```

### v1 → v2 at a Glance

Most published examples and training data show v1 code. Translate it before use:

| v1 (`mcp<2`) | v2 (`mcp>=2`) |
|---|---|
| `from mcp.server.fastmcp import FastMCP` | `from mcp.server import MCPServer` |
| `FastMCP("name")` | `MCPServer("name")`; a server built without a name now reports `mcp-server` |
| `from mcp.server.fastmcp import Context` | `from mcp.server.mcpserver import Context` |
| `ctx.fastmcp` | `ctx.mcp_server` |
| `FastMCP("name", port=8000, stateless_http=True)` | `mcp.run(transport="streamable-http", port=8000, stateless_http=True)`: transport options moved to `run()` |
| `McpError` | `MCPError` (`from mcp import MCPError`) |
| camelCase fields: `tool.inputSchema`, `result.isError`, `structuredContent` | snake_case: `tool.input_schema`, `result.is_error`, `structured_content` |
| `ToolAnnotations(readOnlyHint=True)` | `ToolAnnotations(read_only_hint=True)` |
| A plain exception in a tool: its text reaches the model | Its text is hidden; the model sees only `Error executing tool <name>`. Raise `ToolError` for a message the model should read |
| `httpx` | `httpx2` (and `streamablehttp_client` became `streamable_http_client` on the client side) |
| `MCP_*` environment variables and `.env` files configure the server | No longer read: pass settings in code |
| `await ctx.info(...)` and the other client-logging helpers | Deprecated (SEP-2577), emit `MCPDeprecationWarning`: log with Python's `logging` |
| `await ctx.elicit(...)` works on any session | Needs a 2025-era session with a back channel; raises `NoBackChannelError` on 2026-07-28 and stateless connections. Use the `Elicit` resolver |

Do not import from `mcp.server.fastmcp` in a v2 server: the module no longer exists, and the import fails with `ModuleNotFoundError`.

---

## Project Setup

```
{service}-mcp-server/
├── pyproject.toml
├── README.md
├── server.py            # MCPServer, tools, transport selection
└── scripts/
    └── self_check.py    # Self-check client (see Verify Your Server)
```

Name the package and server `{service}-mcp-server` (lowercase, hyphens), e.g. `github-mcp-server`. Split tools into modules once there are more than a handful; keep one `MCPServer` instance and register on it.

### pyproject.toml

```toml
[project]
name = "{service}-mcp-server"
version = "1.0.0"
description = "MCP server for the {Service} API"
requires-python = ">=3.11"
dependencies = [
    "mcp>=2.3,<3",
    "httpx2>=2.10,<3",
]
```

- Versions checked against PyPI on 2026-11-28 (`mcp` 2.3.0, `httpx2` 2.16.2). Before starting a new server, check them again with `pip index versions mcp`
- The `<3` upper bound keeps an unpinned install on the major version the code was written for. `mcp>=1.1.0` without one is how v1 servers broke when 2.0 shipped

---

## The Server Object

Create one module-level `MCPServer` and register every tool, resource, and prompt on it with decorators. The SDK serves each connection and each HTTP request through that one object; per-request data arrives in the `Context` argument, not in globals.

- Shared resources that need setup and teardown (an HTTP client, a database pool) belong in a **lifespan**: an async context manager passed as `MCPServer(..., lifespan=...)`. What it yields is available in every handler as `ctx.request_context.lifespan_context`
- Add a `ctx: Context` parameter to any tool that needs it. It is injected by the SDK and does not appear in the tool's input schema
- Plain `def` tools run on a worker thread; use `async def` for anything that awaits I/O

## Calling the Upstream API

Put the upstream API client in the lifespan and one `api_request` helper that every tool calls. The core of the [complete example](#complete-example)'s helper:

```python
try:
    response = await http.get(path, params=params)
    response.raise_for_status()
except httpx2.HTTPStatusError as error:
    raise ApiError(error.response.status_code) from error
except httpx2.TimeoutException as error:
    raise ToolError("The Example API did not respond within 30 seconds. ...") from error
except httpx2.RequestError as error:
    raise ToolError(f"Could not reach the Example API at {API_BASE_URL} ...") from error
```

- Send whatever the API requires (API key, `User-Agent`, version header) on the client, in one place
- Map HTTP statuses, timeouts and network failures to messages that say how to recover (`http_error_message` in the complete example): "Rate limit exceeded. Wait a minute before making more requests."
- Raise them as `ToolError` (or a subclass). In v2 only a `ToolError`'s message reaches the model; any other exception reaches it as a bare `Error executing tool <name>`, and the traceback goes to the server log
- `ApiError` subclasses `ToolError` and keeps the HTTP status, so a caller can treat a 404 differently from a 401 or a 429
- Cancellation needs no code: when the client cancels a call, the SDK cancels the tool's task, and the `await` on the HTTP request raises inside it

---

## Designing Tools

### Names and Descriptions

- Use snake_case, action-oriented names with a service prefix: `slack_send_message`, `github_create_issue`, `asana_list_tasks`. The function name is the tool name
- The docstring is the `description` the model reads to decide when and how to call the tool. Say what it does, what it returns, when to use a sibling tool instead, and give one or two example requests
- Give every tool a `title` (display name) and `annotations` in the decorator

### Annotations

Annotations are hints for clients, for example to auto-approve read-only tools or to confirm destructive ones. They never change how the SDK runs the tool. In v2 the fields are snake_case:

| Annotation | Set to `True` when the tool... |
|---|---|
| `read_only_hint` | does not modify anything |
| `destructive_hint` | may delete or overwrite data (meaningful only when `read_only_hint` is false) |
| `idempotent_hint` | can be repeated with the same arguments with no extra effect (likewise) |
| `open_world_hint` | talks to an external system (most API tools) |

### Input Schemas

The parameters' type hints are the input schema. The SDK derives the JSON Schema clients see from them, validates arguments before your function runs, and passes typed values in. Describe and constrain each argument with `Annotated[..., Field(...)]`:

```python
query: Annotated[str, Field(min_length=2, max_length=200, description="Text to match against user names and emails")],
limit: Annotated[int, Field(ge=1, le=100, description="Maximum number of users to return")] = 20,
```

- `Field(description=...)` becomes the argument's JSON Schema `description`, the only documentation the model gets for it
- A default makes the argument optional for the caller
- Arguments that fail validation never reach the function; the client gets an `is_error` result such as `Error executing tool example_search_users: 1 validation error ... String should have at least 2 characters`
- `Literal["a", "b"]` or a `str` `Enum` gives an enum; a Pydantic model parameter takes a structured object

### Output: Markdown, JSON, and structured_content

Let the caller choose the format with a `response_format` argument:

- **Markdown** (default): readable text for the model. Headers and lists, display names with IDs in parentheses, no verbose metadata
- **JSON**: complete data for programmatic use, with consistent field names

The return type decides what the SDK sends:

- Return a Pydantic model (`-> User`): the SDK advertises its schema as the tool's `output_schema`, validates the value against it, and sends it as `structured_content` plus its JSON as text. Use this for tools whose output is always JSON
- Return `CallToolResult` to choose per call, as the search tool below does: in JSON mode `structured_content` plus its `json.dumps` as text (the spec says a result with `structured_content` SHOULD also carry it as text), in Markdown mode only the text. A tool that returns `CallToolResult` advertises no `output_schema`
- Return `str`: the text, plus `{"result": "<text>"}` as `structured_content`. Pass `structured_output=False` in the decorator for text only
- Build structured data from a model, e.g. `User.model_validate(raw)`, which also validates the upstream data and drops fields outside the schema

### Pagination

List and search tools take `limit` and `offset` and return where the next page starts:

```python
next_offset = offset + len(users)
has_more = data.total > next_offset
page = {"total": data.total, "count": len(users), "offset": offset,
        "users": [user.model_dump() for user in users], "has_more": has_more}
if has_more:
    page["next_offset"] = next_offset
```

In Markdown mode, end the text with how to get more, e.g. `More results: call again with offset=20.`

### Character Limit

Cap responses with a `CHARACTER_LIMIT` (25,000 characters is a good default). Stay under it by returning **fewer items**, never by cutting text: `next_offset` then points at the first item left out, and the JSON text still matches `structured_content`. Measure the text the tool sends, not an intermediate value:

```python
users = data.users
page, text = render(users)
while len(users) > 1 and len(text) > CHARACTER_LIMIT:
    users = users[: (len(users) + 1) // 2]
    page, text = render(users)
```

### Errors

A tool can fail three ways, and the SDK treats each differently:

- **`ToolError`** (`from mcp.server.mcpserver.exceptions import ToolError`): the result has `is_error: true` and the model reads your message, prefixed with `Error executing tool <name>: `. Use it for anything a smarter call could avoid or recover from: a missing record, a bad ID, a rate limit, an upstream timeout. Raise it; never `return` an error string, which reads as success
- **`MCPError`** (`from mcp import MCPError`): a JSON-RPC protocol error for the client application; the model never sees it. Use it when the request itself cannot be served, whatever the model does
- **Any other exception**: a crash. The model gets only `Error executing tool <name>`, without the exception's text, and the server logs the traceback

Resource and prompt handlers have no `is_error` channel: raise `ResourceNotFoundError` or `ResourceError` (from the same `exceptions` module) for resources, `MCPError` otherwise.

---

## Complete Example

One file, two tools, both transports. `example_search_users` shows pagination, the character limit, and the two output formats; `example_get_user` shows an output schema.

```python
#!/usr/bin/env python3
"""MCP server for the Example API.

Serves stdio by default, Streamable HTTP when TRANSPORT=http.
"""

import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Annotated, Any

import httpx2
from pydantic import BaseModel, Field

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations

API_BASE_URL = "https://api.example.com/v1"
API_KEY = os.environ.get("EXAMPLE_API_KEY")
CHARACTER_LIMIT = 25_000

if not API_KEY:
    print("EXAMPLE_API_KEY environment variable is required", file=sys.stderr)
    sys.exit(1)


# ---- Upstream API client: one per server lifetime, shared by every call ----


@dataclass
class AppState:
    http: httpx2.AsyncClient


@asynccontextmanager
async def lifespan(server: MCPServer) -> AsyncIterator[AppState]:
    async with httpx2.AsyncClient(
        base_url=API_BASE_URL,
        headers={"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"},
        timeout=30.0,
    ) as http:
        yield AppState(http=http)


# Raised errors reach the model as the tool result's text, so say how to recover
def http_error_message(status: int) -> str:
    if status == 401:
        return "The Example API rejected the API key. Check that EXAMPLE_API_KEY is valid."
    if status == 403:
        return "Permission denied: this API key cannot access that resource."
    if status == 404:
        return "Not found. Check the ID; example_search_users returns valid user IDs."
    if status == 429:
        return "Rate limit exceeded. Wait a minute before making more requests."
    return f"The Example API returned HTTP {status}."


class ApiError(ToolError):
    """A ToolError that keeps the HTTP status, so callers can tell a 404 from other failures."""

    def __init__(self, status: int):
        super().__init__(http_error_message(status))
        self.status = status


async def api_request(ctx: Context, path: str, params: dict[str, Any] | None = None) -> Any:
    http = ctx.request_context.lifespan_context.http
    try:
        response = await http.get(path, params=params)
        response.raise_for_status()
    except httpx2.HTTPStatusError as error:
        raise ApiError(error.response.status_code) from error
    except httpx2.TimeoutException as error:
        raise ToolError("The Example API did not respond within 30 seconds. Try again, or narrow the query.") from error
    except httpx2.RequestError as error:
        raise ToolError(
            f"Could not reach the Example API at {API_BASE_URL} ({type(error).__name__}). "
            "Check the network connection, then try again."
        ) from error
    return response.json()


# ---- Schemas and formatting ----


class ResponseFormat(str, Enum):
    MARKDOWN = "markdown"
    JSON = "json"


class User(BaseModel):
    id: str
    name: str
    email: str
    team: str | None = None
    active: bool


class UserPage(BaseModel):
    users: list[User]
    total: int


def format_user(user: User) -> str:
    lines = [f"## {user.name} ({user.id})", f"- Email: {user.email}"]
    if user.team:
        lines.append(f"- Team: {user.team}")
    if not user.active:
        lines.append("- Inactive")
    return "\n".join(lines)


mcp = MCPServer("example-mcp-server", version="1.0.0", lifespan=lifespan)


@mcp.tool(title="Search Users", annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
async def example_search_users(
    ctx: Context,
    query: Annotated[str, Field(min_length=2, max_length=200, description="Text to match against user names and emails")],
    limit: Annotated[int, Field(ge=1, le=100, description="Maximum number of users to return")] = 20,
    offset: Annotated[int, Field(ge=0, description="Number of matches to skip, for pagination")] = 0,
    response_format: Annotated[
        ResponseFormat, Field(description="'markdown' for readable text, 'json' for structured data")
    ] = ResponseFormat.MARKDOWN,
) -> CallToolResult:
    """Search Example users by name or email.

    Returns one page of matches. When more matches exist, the result says so and gives
    next_offset; call again with that offset for the next page.

    Examples:
      - "Find people on the marketing team" -> query="marketing"
      - "Look up john@acme.com" -> query="john@acme.com"
    Use example_get_user instead when you already have a user ID.
    """
    raw = await api_request(ctx, "users/search", {"q": query, "limit": limit, "offset": offset})
    data = UserPage.model_validate(raw)  # Validates the upstream data and drops fields outside the schema

    # Builds the page for these users and its text in the requested format
    def render(users: list[User]) -> tuple[dict[str, Any], str]:
        next_offset = offset + len(users)
        has_more = data.total > next_offset
        page: dict[str, Any] = {
            "total": data.total,
            "count": len(users),
            "offset": offset,
            "users": [user.model_dump() for user in users],
            "has_more": has_more,
        }
        if has_more:
            page["next_offset"] = next_offset
        if response_format is ResponseFormat.JSON:
            return page, json.dumps(page, indent=2)
        lines = [f"# Users matching '{query}'", f"Showing {len(users)} of {data.total}.", ""]
        lines.append("\n\n".join(format_user(user) for user in users))
        if has_more:
            lines += ["", f"More results: call again with offset={next_offset}."]
        return page, "\n".join(lines)

    # Stay under CHARACTER_LIMIT by returning fewer users; next_offset then points at the first one left out
    users = data.users
    page, text = render(users)
    while len(users) > 1 and len(text) > CHARACTER_LIMIT:
        users = users[: (len(users) + 1) // 2]
        page, text = render(users)

    if response_format is ResponseFormat.JSON:
        return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=page)
    if not users:
        text = (f"No users match '{query}'. Try a shorter or different query." if data.total == 0
                else f"No results at offset={offset}: there are only {data.total} matches.")
    return CallToolResult(content=[TextContent(type="text", text=text)])


@mcp.tool(title="Get User", annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
async def example_get_user(
    ctx: Context,
    user_id: Annotated[str, Field(min_length=1, description="User ID, e.g. 'U123456789'")],
) -> User:
    """Get one Example user by ID. Use example_search_users to find IDs."""
    raw = await api_request(ctx, f"users/{user_id}")
    return User.model_validate(raw)  # Validates the upstream data; the SDK sends it as structured_content


# ---- Transport selection ----

if __name__ == "__main__":
    if os.environ.get("TRANSPORT") == "http":
        # Stateless: no session state between requests, so any replica can serve any request
        mcp.run(transport="streamable-http", host="127.0.0.1", port=int(os.environ.get("PORT", "8000")),
                stateless_http=True)
    else:
        mcp.run()
```

---

## Serving

### stdio (Local Servers)

`mcp.run()` reads requests on stdin and writes responses on stdout. Never write to stdout yourself: one `print()` corrupts the JSON-RPC stream. Log with the `logging` module or `print(..., file=sys.stderr)`; the SDK's own logging already goes to stderr.

### Streamable HTTP (Remote Servers)

```python
mcp.run(transport="streamable-http", host="127.0.0.1", port=8000, stateless_http=True)
```

- Clients connect to `http://127.0.0.1:8000/mcp` (`streamable_http_path=` changes the path)
- Transport options go to `run()`, not to `MCPServer(...)`; passing `port=` to the constructor raises `TypeError`
- `stateless_http=True` keeps no session state between requests, so the server scales horizontally as-is. `json_response=True` answers each POST with one JSON body instead of an SSE stream, and drops progress notifications. Neither mode has a back channel, so server-initiated requests such as `ctx.elicit()` fail in both (see [Inside a Tool](#inside-a-tool-progress-elicitation-logging))
- Bound to `127.0.0.1`, the server enables DNS-rebinding protection (Host and Origin checks) by itself. When binding all interfaces, configure `transport_security=` with the hosts you serve, as described in [Deploy & scale](https://py.sdk.modelcontextprotocol.io/run/deploy/index.md)
- To mount the server inside an existing Starlette or FastAPI app, build the ASGI app with `mcp.streamable_http_app()` instead; see [Add to an existing app](https://py.sdk.modelcontextprotocol.io/run/asgi/index.md)

### Authentication

The server verifies no tokens by itself. For a server exposed beyond localhost, pass a `token_verifier` and `auth` settings to `MCPServer`; the protocol, the required token checks (audience, expiry, scopes) and complete code are in the SDK's [Authorization](https://py.sdk.modelcontextprotocol.io/run/authorization/index.md) page. This guide does not reproduce that code: copy it from the SDK documentation for the version you install.

**Transport selection:** stdio for local tools a host launches as a subprocess; Streamable HTTP for remote services and multiple clients.

---

## Resources and Prompts

Resources expose read-only data at a URI that the client application reads and attaches as context. Prompts are message templates a user invokes by name. Tools are for anything the model should call, including operations with side effects.

```python
import json

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError

mcp = MCPServer("example-mcp-server")

TEAMS = {"engineering": ["U1", "U2"], "marketing": ["U3"], "sales": ["U4", "U5"]}


# A resource at a fixed URI
@mcp.resource("example://teams", title="Teams", mime_type="application/json")
def teams() -> str:
    """Every team in the Example workspace."""
    return json.dumps(sorted(TEAMS))


# A URI template: the matched variable arrives as the function's argument
@mcp.resource("example://teams/{team}", title="Team members", mime_type="application/json")
def team_members(team: str) -> str:
    """The user IDs on one team."""
    if team not in TEAMS:
        raise ResourceNotFoundError(f"No team named {team!r}. Read example://teams for the list.")
    return json.dumps(TEAMS[team])


# A prompt: the user picks it by name; its arguments come from the function signature
@mcp.prompt(title="Team report")
def example_team_report(team: str) -> str:
    """Summarize who is on a team."""
    return f"Use example_search_users to find everyone on the {team} team, then summarize the team in a short table."
```

- Only a 404-like miss should become `ResourceNotFoundError`; let an upstream 401 or timeout keep its own error
- If a template variable becomes a filesystem path, resolve it with `Path.resolve()` and reject anything outside your root before reading

## Inside a Tool: Progress, Elicitation, Logging

A tool that takes `ctx: Context` can talk back to the client while it runs:

- `await ctx.report_progress(progress, total, message)`: progress for long operations, e.g. `await ctx.report_progress(1, 4, "Fetched users")`. The second positional argument is `total`, not the message. It does nothing when the caller did not ask for progress
- **Asking the user mid-call (elicitation).** `await ctx.elicit(message, schema=SomeModel)` and `await ctx.elicit_url(message, url, elicitation_id)` are requests from the server to the client, so they need a connection with a back channel, which only a 2025-era session has. They raise `NoBackChannelError` on a 2026-07-28 connection (the in-memory `Client(mcp)` included), on stateless HTTP (the complete example's HTTP mode) and with `json_response=True`, and the model then sees a bare `Error executing tool <name>`. The form that works on every connection is the multi-round-trip `Elicit` resolver from `mcp.server.mcpserver`; see [Elicitation](https://py.sdk.modelcontextprotocol.io/handlers/elicitation/index.md) and [Multi-round-trip requests](https://py.sdk.modelcontextprotocol.io/handlers/multi-round-trip/index.md). Whichever form, check that the user accepted before reading the answer
- **Never ask for secrets through form elicitation.** The MCP specification forbids requesting passwords, API keys or tokens that way, because the answer passes through the client. Send the user to a page that collects them out of band (URL-mode elicitation), or take them from configuration (`EXAMPLE_API_KEY` above)
- **Logging to the client is deprecated.** `ctx.info()`, `ctx.debug()`, `ctx.warning()`, `ctx.error()` and `ctx.log()` still work but emit `MCPDeprecationWarning`: the 2026-07-28 specification deprecates the logging capability (SEP-2577), and it may be removed. Log diagnostics with Python's `logging` module, which writes to stderr

Details: [The Context](https://py.sdk.modelcontextprotocol.io/handlers/context/index.md), [Progress](https://py.sdk.modelcontextprotocol.io/handlers/progress/index.md).

---

## Verify Your Server

Write a self-check script that starts the server, calls its tools as a client would, and exits non-zero on any failure. Run it after every change; adapt the tool names and checks to your server.

```python
"""Self-check: starts the server over stdio, calls its tools, and exits non-zero on any failure.

Run from the project root with the project's interpreter: .venv/bin/python scripts/self_check.py
"""

import asyncio
import os
import sys

from mcp import Client, StdioServerParameters


def check(condition: bool, message: str) -> None:
    # Not `assert`: `python -O` strips asserts, and a self-check must never pass vacuously
    if not condition:
        sys.exit(f"Self-check failed: {message}")


async def main() -> None:
    api_key = os.environ.get("EXAMPLE_API_KEY")
    check(bool(api_key), "set EXAMPLE_API_KEY first; the server refuses to start without it")
    server = StdioServerParameters(
        command=sys.executable,
        args=["server.py"],
        # The child gets only a safe default environment; pass the server's own variables explicitly
        env={"EXAMPLE_API_KEY": api_key},
    )
    async with Client(server) as client:
        tools = sorted(tool.name for tool in (await client.list_tools()).tools)
        check(tools == ["example_get_user", "example_search_users"], f"unexpected tools {tools}")

        search = await client.call_tool(
            "example_search_users", {"query": "john", "limit": 5, "response_format": "json"}
        )
        check(not search.is_error, f"search failed: {search.content}")
        users = (search.structured_content or {}).get("users")
        check(isinstance(users, list), "search should return a users list")

        if users:
            user = await client.call_tool("example_get_user", {"user_id": users[0]["id"]})
            check(not user.is_error, f"get_user failed: {user.content}")

        # Invalid arguments must come back as a tool error the model can read
        invalid = await client.call_tool("example_search_users", {"query": "j"})
        check(invalid.is_error, "a one-character query should be rejected")

    print("Self-check passed", file=sys.stderr)


asyncio.run(main())
```

- Call read-only tools with realistic arguments; check that one invalid input is rejected
- `StdioServerParameters(env=...)` is merged over a safe default environment (`PATH`, `HOME`, and similar), so pass API keys and other settings explicitly
- For an HTTP server, start it (`TRANSPORT=http python server.py`) and pass the URL instead: `Client("http://127.0.0.1:8000/mcp")`
- For tests without a subprocess, `Client(mcp)` connects to the server object in memory; see [Testing](https://py.sdk.modelcontextprotocol.io/get-started/testing/index.md)
- For manual exploration, `npx @modelcontextprotocol/inspector .venv/bin/python server.py` opens an interactive UI

---

## More Features

| To... | See |
|---|---|
| Report progress and handle cancellation in long-running tools | [Progress](https://py.sdk.modelcontextprotocol.io/handlers/progress/index.md), [Cancellation](https://py.sdk.modelcontextprotocol.io/handlers/cancellation/index.md) |
| Ask the user for input mid-call | [Elicitation](https://py.sdk.modelcontextprotocol.io/handlers/elicitation/index.md), [Multi-round-trip requests](https://py.sdk.modelcontextprotocol.io/handlers/multi-round-trip/index.md) |
| Share state across calls (clients, pools, caches) | [Lifespan](https://py.sdk.modelcontextprotocol.io/handlers/lifespan/index.md) |
| Notify subscribed clients when tools or resources change | [Subscriptions](https://py.sdk.modelcontextprotocol.io/handlers/subscriptions/index.md) |
| Return images and audio | [Images, audio & icons](https://py.sdk.modelcontextprotocol.io/servers/media/index.md) |
| Autocomplete prompt and resource arguments | [Completions](https://py.sdk.modelcontextprotocol.io/servers/completions/index.md) |
| Protect an HTTP server with OAuth | [Authorization](https://py.sdk.modelcontextprotocol.io/run/authorization/index.md) |
| Serve 2025-era clients that keep sessions | [Serving legacy clients](https://py.sdk.modelcontextprotocol.io/run/legacy-clients/index.md) |

---

## Migrating a v1 Server

There is no codemod for Python. Move a `FastMCP` server to v2 in this order, then run its tests and self-check:

1. Pin `mcp>=2.3,<3` (and `httpx2` if the code imports `httpx`) and run on Python 3.11+
2. Rename imports and the class: `from mcp.server.fastmcp import FastMCP` → `from mcp.server import MCPServer`; `Context` from `mcp.server.mcpserver`; `ctx.fastmcp` → `ctx.mcp_server`
3. Move transport options (`host`, `port`, `stateless_http`, `json_response`, ...) from the constructor to `run()`
4. Rename camelCase fields to snake_case wherever the code reads or builds MCP types
5. Turn every exception whose message the model should see into `ToolError`
6. Replace `McpError` with `MCPError`

The full list of changes, each with its first symptom, is the [migration guide](https://py.sdk.modelcontextprotocol.io/migration/index.md). Search it for the symbol your code uses.

---

## Quality Checklist

### Tool Design
- [ ] Tools enable complete workflows, not just API endpoint wrappers
- [ ] Tool names are snake_case with a service prefix
- [ ] Every tool has a `title`, a docstring that says when to use it, and correct `annotations`
- [ ] Every argument has a type hint, a `Field(description=...)` and the constraints it needs
- [ ] List and search tools paginate with `limit` / `offset` and return `next_offset`
- [ ] Responses stay under `CHARACTER_LIMIT` by returning fewer items
- [ ] Results with `structured_content` also include that data as JSON text; an output schema (a model return type) only on always-JSON tools
- [ ] Error messages say what went wrong and how to recover, and are raised as `ToolError`

### Implementation
- [ ] One module-level `MCPServer`; shared clients and pools live in the lifespan
- [ ] `async def` for every tool that does I/O; upstream requests have a timeout
- [ ] Upstream data is validated with a Pydantic model where it feeds `structured_content`
- [ ] Nothing writes to stdout in a stdio server; diagnostics go to `logging`, not to the deprecated `ctx.info()` family
- [ ] No `ctx.elicit()` in a tool served over stateless HTTP or 2026-07-28 connections; use the `Elicit` resolver, and never for secrets
- [ ] HTTP servers keep DNS-rebinding protection, and add authorization when exposed beyond localhost

### Project
- [ ] Dependencies pin `mcp>=2.3,<3`; `requires-python = ">=3.11"`
- [ ] No imports from `mcp.server.fastmcp`

### Verification
- [ ] The self-check script passes against the server
