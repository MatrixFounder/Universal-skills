"""Run the examples of references/python_mcp_server_v2.md exactly as written.

The guide's code is extracted by heading (tests/extract_examples.py), so an edit
that breaks an example, or moves one out from under its heading, fails here.

* The complete example runs against a local fake of the Example API, so its
  pagination, character limit, output formats and error messages are exercised,
  not just imported.
* The guide's own self-check script runs as written, against that server over stdio.
* The server also runs over Streamable HTTP (TRANSPORT=http).

Runs in the skill's venv (mcp 2.x); no network, no API key.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

TESTS = Path(__file__).resolve().parent
GUIDE = TESTS.parent.parent / "references" / "python_mcp_server_v2.md"
sys.path.insert(0, str(TESTS))

from extract_examples import block_after  # noqa: E402
from mcp import Client, MCPDeprecationWarning, MCPError  # noqa: E402

# MCPServer(...) calls logging.basicConfig(INFO); a handler installed first keeps test output quiet.
logging.basicConfig(level=logging.WARNING)

# httpx2 trusts the environment's proxies, and on macOS urllib falls back to the system
# proxy settings, which need not exempt localhost: a refused local port then came back
# as the proxy's HTTP 503. Any *_proxy variable makes urllib use the environment only.
# Both spellings: urllib lets a lowercase no_proxy override the uppercase one.
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

GUIDE_LINES = GUIDE.read_text(encoding="utf-8").splitlines()
ORIGINAL_BASE = '"https://api.example.com/v1"'


def example(heading: str) -> str:
    code = block_after(GUIDE_LINES, heading)
    if code is None:
        raise AssertionError(f"python_mcp_server_v2.md: no code block under {heading!r}")
    return code


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def user(i: int, name_len: int = 0) -> dict:
    name = f"John {i:03d}" + ("x" * name_len)
    return {"id": f"U{i:03d}", "name": name, "email": f"john{i}@acme.com",
            "team": "marketing" if i % 2 else None, "active": i != 3,
            "internal_note": "must not reach the client"}


class FakeExampleAPI:
    """GET /v1/users/search and /v1/users/<id>, like the guide's fictional API."""

    def __init__(self, users):
        self.users = users
        self.auth_headers = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 (http.server API)
                outer.auth_headers.append(self.headers.get("Authorization"))
                url = urlparse(self.path)
                if url.path == "/v1/users/search":
                    q = parse_qs(url.query)
                    term = q["q"][0].lower()
                    limit, offset = int(q["limit"][0]), int(q["offset"][0])
                    matches = [u for u in outer.users if term in u["name"].lower() or term in u["email"]]
                    self.reply(200, {"users": matches[offset:offset + limit], "total": len(matches)})
                elif url.path == "/v1/users/U429":
                    self.reply(429, {"error": "slow down"})
                elif url.path.startswith("/v1/users/"):
                    found = [u for u in outer.users if u["id"] == url.path.rsplit("/", 1)[1]]
                    self.reply(200, found[0]) if found else self.reply(404, {"error": "no such user"})
                else:
                    self.reply(404, {"error": "no such route"})

            def reply(self, status, body):
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class NoDeprecatedAPICase(unittest.TestCase):
    """A guide for new servers must not teach APIs its SDK already deprecates.

    `ctx.info()` and the other client-logging helpers are deprecated in mcp 2.x
    (SEP-2577); a deprecated call inside a tool turns into a failed tool call here.
    """

    def setUp(self):
        catcher = warnings.catch_warnings()
        catcher.__enter__()
        self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("error", MCPDeprecationWarning)


class GuideServerCase(NoDeprecatedAPICase):
    """Writes the complete example to a temp dir, pointed at `base_url`."""

    def write_example(self, base_url: str) -> Path:
        code = example("## Complete Example")
        self.assertEqual(code.count(ORIGINAL_BASE), 1, "the complete example must declare API_BASE_URL once")
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        server = tmp / "server.py"
        server.write_text(code.replace(ORIGINAL_BASE, f'"{base_url}"'), encoding="utf-8")
        return server

    def load_example(self, base_url: str):
        server = self.write_example(base_url)
        os.environ["EXAMPLE_API_KEY"] = "test-key"
        self.addCleanup(os.environ.pop, "EXAMPLE_API_KEY", None)
        return load(server, f"guide_server_{id(self)}").mcp

    def call(self, mcp, name, arguments):
        async def go():
            async with Client(mcp) as client:
                return await client.call_tool(name, arguments)
        return asyncio.run(go())


class OneScreenServerTest(NoDeprecatedAPICase):
    def test_runs_and_greets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "one_screen.py"
            path.write_text(example("### A Server in One Screen"), encoding="utf-8")
            mcp = load(path, "guide_one_screen").mcp

            async def go():
                async with Client(mcp) as client:
                    tools = (await client.list_tools()).tools
                    return tools, await client.call_tool("example_greet", {"name": "Ada"})

            tools, result = asyncio.run(go())
        self.assertEqual([t.name for t in tools], ["example_greet"])
        self.assertTrue(tools[0].annotations.read_only_hint)
        self.assertEqual(result.content[0].text, "Hello, Ada!")


class CompleteExampleTest(GuideServerCase):
    def setUp(self):
        super().setUp()
        self.api = FakeExampleAPI([user(i) for i in range(1, 6)])
        self.addCleanup(self.api.close)
        self.mcp = self.load_example(self.api.base_url)

    def test_advertised_tools(self):
        async def go():
            async with Client(self.mcp) as client:
                return {t.name: t for t in (await client.list_tools()).tools}

        tools = asyncio.run(go())
        self.assertEqual(sorted(tools), ["example_get_user", "example_search_users"])
        search = tools["example_search_users"]
        self.assertEqual(search.title, "Search Users")
        self.assertTrue(search.annotations.read_only_hint)
        props = search.input_schema["properties"]
        self.assertEqual(props["query"]["description"], "Text to match against user names and emails")
        self.assertEqual(props["query"]["minLength"], 2)
        self.assertNotIn("ctx", props)  # injected by the SDK, not an argument the model sends
        self.assertIn("Use example_get_user instead", search.description)
        self.assertIsNone(search.output_schema)
        self.assertEqual(sorted(tools["example_get_user"].output_schema["properties"]),
                         ["active", "email", "id", "name", "team"])

    def test_markdown_page_says_how_to_get_more(self):
        result = self.call(self.mcp, "example_search_users", {"query": "john", "limit": 2})
        self.assertFalse(result.is_error)
        text = result.content[0].text
        self.assertTrue(text.startswith("# Users matching 'john'\nShowing 2 of 5."), text)
        self.assertIn("## John 001 (U001)", text)
        self.assertTrue(text.endswith("More results: call again with offset=2."), text)
        self.assertIsNone(result.structured_content)
        self.assertEqual(self.api.auth_headers[-1], "Bearer test-key")

    def test_json_page_matches_its_text_and_drops_unknown_fields(self):
        result = self.call(self.mcp, "example_search_users",
                           {"query": "john", "limit": 2, "offset": 2, "response_format": "json"})
        page = result.structured_content
        self.assertEqual(json.loads(result.content[0].text), page)
        self.assertEqual((page["total"], page["count"], page["offset"]), (5, 2, 2))
        self.assertEqual((page["has_more"], page["next_offset"]), (True, 4))
        self.assertNotIn("internal_note", page["users"][0])

    def test_last_page_has_no_next_offset(self):
        page = self.call(self.mcp, "example_search_users",
                         {"query": "john", "offset": 4, "response_format": "json"}).structured_content
        self.assertEqual((page["count"], page["has_more"]), (1, False))
        self.assertNotIn("next_offset", page)

    def test_page_past_the_end_is_not_reported_as_no_match(self):
        result = self.call(self.mcp, "example_search_users", {"query": "john", "offset": 5})
        self.assertEqual(result.content[0].text, "No results at offset=5: there are only 5 matches.")

    def test_no_match_says_what_to_try(self):
        result = self.call(self.mcp, "example_search_users", {"query": "zzz"})
        self.assertEqual(result.content[0].text, "No users match 'zzz'. Try a shorter or different query.")

    def test_get_user_returns_structured_content(self):
        result = self.call(self.mcp, "example_get_user", {"user_id": "U002"})
        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content,
                         {"id": "U002", "name": "John 002", "email": "john2@acme.com", "team": None, "active": True})

    def test_http_errors_reach_the_model_as_recovery_advice(self):
        missing = self.call(self.mcp, "example_get_user", {"user_id": "U999"})
        self.assertTrue(missing.is_error)
        self.assertIn("Not found. Check the ID; example_search_users returns valid user IDs.", missing.content[0].text)
        limited = self.call(self.mcp, "example_get_user", {"user_id": "U429"})
        self.assertIn("Rate limit exceeded. Wait a minute", limited.content[0].text)

    def test_invalid_input_is_rejected_before_the_api(self):
        before = len(self.api.auth_headers)
        result = self.call(self.mcp, "example_search_users", {"query": "j"})
        self.assertTrue(result.is_error)
        self.assertEqual(len(self.api.auth_headers), before)


class CharacterLimitTest(GuideServerCase):
    def test_long_page_returns_fewer_users_not_cut_text(self):
        api = FakeExampleAPI([user(i, name_len=600) for i in range(1, 101)])
        self.addCleanup(api.close)
        mcp = self.load_example(api.base_url)
        result = self.call(mcp, "example_search_users", {"query": "john", "limit": 100, "response_format": "json"})
        text, page = result.content[0].text, result.structured_content
        self.assertLessEqual(len(text), 25_000)
        self.assertLess(page["count"], 100)
        self.assertEqual(page["next_offset"], page["count"])
        self.assertEqual(json.loads(text), page)


class UnreachableUpstreamTest(GuideServerCase):
    def test_network_failure_is_actionable(self):
        base = f"http://127.0.0.1:{free_port()}/v1"  # nothing listens there
        mcp = self.load_example(base)
        result = self.call(mcp, "example_search_users", {"query": "john"})
        self.assertTrue(result.is_error)
        self.assertIn(f"Could not reach the Example API at {base} (ConnectError)", result.content[0].text)


class SelfCheckScriptTest(GuideServerCase):
    def test_guide_self_check_passes_against_the_guide_server(self):
        api = FakeExampleAPI([user(i) for i in range(1, 6)])
        self.addCleanup(api.close)
        server = self.write_example(api.base_url)
        script = server.parent / "scripts" / "self_check.py"
        script.parent.mkdir()
        script.write_text(example("## Verify Your Server"), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(script)], cwd=server.parent,
            env={**os.environ, "EXAMPLE_API_KEY": "test-key"},
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.assertIn("Self-check passed", proc.stderr)
        self.assertIn("Bearer test-key", api.auth_headers)

    def test_self_check_fails_when_the_server_is_wrong(self):
        """The check must be able to fail: a server that lost a tool is rejected."""
        api = FakeExampleAPI([user(1)])
        self.addCleanup(api.close)
        server = self.write_example(api.base_url)
        server.write_text(server.read_text(encoding="utf-8").replace(
            "@mcp.tool(title=\"Get User\"", "@(lambda **kw: (lambda f: f))(title=\"Get User\"", 1), encoding="utf-8")
        script = server.parent / "self_check.py"
        script.write_text(example("## Verify Your Server"), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(script)], cwd=server.parent,
            env={**os.environ, "EXAMPLE_API_KEY": "test-key"},
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Self-check failed: unexpected tools", proc.stderr)

    def test_self_check_names_a_missing_api_key(self):
        server = self.write_example("http://127.0.0.1:1/v1")
        script = server.parent / "self_check.py"
        script.write_text(example("## Verify Your Server"), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "EXAMPLE_API_KEY"}
        proc = subprocess.run([sys.executable, str(script)], cwd=server.parent, env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Self-check failed: set EXAMPLE_API_KEY first", proc.stderr)


class StreamableHTTPTest(GuideServerCase):
    def test_serves_over_http(self):
        api = FakeExampleAPI([user(1)])
        self.addCleanup(api.close)
        server = self.write_example(api.base_url)
        port = free_port()
        log = (server.parent / "server.log").open("w", encoding="utf-8")
        self.addCleanup(log.close)
        proc = subprocess.Popen(
            [sys.executable, str(server)],
            env={**os.environ, "EXAMPLE_API_KEY": "test-key", "TRANSPORT": "http", "PORT": str(port)},
            stdout=subprocess.DEVNULL, stderr=log,
        )
        self.addCleanup(proc.wait, 10)
        self.addCleanup(proc.terminate)
        deadline = time.monotonic() + 20
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                if time.monotonic() > deadline or proc.poll() is not None:
                    log.flush()
                    tail = (server.parent / "server.log").read_text(encoding="utf-8")[-2000:]
                    self.fail(f"guide server did not start on HTTP; its stderr:\n{tail}")
                time.sleep(0.1)

        async def go():
            async with Client(f"http://127.0.0.1:{port}/mcp") as client:
                names = sorted(t.name for t in (await client.list_tools()).tools)
                return names, await client.call_tool("example_get_user", {"user_id": "U001"})

        names, result = asyncio.run(go())
        self.assertEqual(names, ["example_get_user", "example_search_users"])
        self.assertEqual(result.structured_content["id"], "U001")


class ResourcesAndPromptsTest(NoDeprecatedAPICase):
    def test_resources_template_and_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "resources.py"
            path.write_text(example("## Resources and Prompts"), encoding="utf-8")
            mcp = load(path, "guide_resources").mcp

            async def go():
                async with Client(mcp) as client:
                    listed = [str(r.uri) for r in (await client.list_resources()).resources]
                    templates = [t.uri_template for t in (await client.list_resource_templates()).resource_templates]
                    teams = (await client.read_resource("example://teams")).contents[0].text
                    members = (await client.read_resource("example://teams/sales")).contents[0].text
                    try:
                        await client.read_resource("example://teams/legal")
                        missing = None
                    except MCPError as error:
                        missing = error
                    prompts = [p.name for p in (await client.list_prompts()).prompts]
                    prompt = await client.get_prompt("example_team_report", {"team": "sales"})
                    return listed, templates, teams, members, missing, prompts, prompt

            listed, templates, teams, members, missing, prompts, prompt = asyncio.run(go())
        self.assertEqual(listed, ["example://teams"])
        self.assertEqual(templates, ["example://teams/{team}"])
        self.assertEqual(json.loads(teams), ["engineering", "marketing", "sales"])
        self.assertEqual(json.loads(members), ["U4", "U5"])
        self.assertIsNotNone(missing, "an unknown team must be a protocol error")
        self.assertIn("No team named 'legal'", str(missing))
        self.assertEqual(prompts, ["example_team_report"])
        self.assertIn("everyone on the sales team", prompt.messages[0].content.text)


if __name__ == "__main__":
    unittest.main()
