"""Tests for the evaluation harness: connections.py and evaluation.py.

Each class corresponds to a defect the harness shipped:

* RenderToolResultTest -- `json.dumps(result.content)` raised TypeError on the
  SDK's pydantic content blocks, so EVERY tool call reached the model as
  "Error executing tool X: Object of type TextContent is not JSON serializable".
  Measured 2026-11-28 against a real stdio server on mcp 1.30.
* AgentLoopTest -- only the first `tool_use` block of a turn was answered; the
  Claude API requires a `tool_result` for each one. A turn ending without text
  crashed `extract_xml_content(None, ...)`.
* ConnectionsE2ETest -- with `mcp>=1.1.0` unbounded, a fresh install pulled
  mcp 2.x and `from mcp.client.streamable_http import streamablehttp_client`
  stopped the script from starting.
* CliE2ETest -- the retired default model, and `install_human_channel()`
  defined but never called, so the emoji progress lines died under an ASCII
  locale.

Everything runs offline and costs nothing: the MCP server is a real local
process (tests/fixtures/fixture_server.py) and the Claude API is a local fake
that speaks the Messages wire format, reached through ANTHROPIC_BASE_URL.

Run from scripts/:  ./.venv/bin/python -m unittest discover -s tests
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

SCRIPTS = Path(__file__).resolve().parent.parent
FIXTURE_SERVER = SCRIPTS / "tests" / "fixtures" / "fixture_server.py"
sys.path.insert(0, str(SCRIPTS))

import connections  # noqa: E402
import evaluation  # noqa: E402
from mcp import types  # noqa: E402

# Local servers only: keep the machine's proxy settings (macOS system proxy included,
# which httpx2 picks up through urllib) out of every request these tests make.
# Both spellings: urllib lets a lowercase no_proxy override the uppercase one.
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

# PEP 538/540 safeties off, so the interpreter really uses the ASCII codec.
ASCII_LOCALE = {"PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0", "LC_ALL": "C", "LANG": "C"}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# --------------------------------------------------------------------------- #
# render_tool_result
# --------------------------------------------------------------------------- #


class RenderToolResultTest(unittest.TestCase):
    def test_text_blocks_become_plain_text(self):
        result = types.CallToolResult(content=[
            types.TextContent(type="text", text="first"),
            types.TextContent(type="text", text="second"),
        ])
        self.assertEqual(connections.render_tool_result(result), ("first\nsecond", False))

    def test_is_error_is_carried(self):
        result = types.CallToolResult(
            content=[types.TextContent(type="text", text="Rate limit exceeded")], is_error=True
        )
        self.assertEqual(connections.render_tool_result(result), ("Rate limit exceeded", True))

    def test_binary_payload_is_omitted_not_inlined(self):
        payload = "A" * 50_000
        result = types.CallToolResult(content=[
            types.ImageContent(type="image", data=payload, mime_type="image/png"),
        ])
        text, is_error = connections.render_tool_result(result)
        self.assertFalse(is_error)
        self.assertNotIn(payload, text)
        self.assertIn("50000 base64 characters omitted", text)
        self.assertIn("image/png", text)

    def test_embedded_text_resource_is_inlined(self):
        result = types.CallToolResult(content=[
            types.EmbeddedResource(
                type="resource",
                resource=types.TextResourceContents(uri="file:///a.txt", text="file body"),
            ),
        ])
        self.assertEqual(connections.render_tool_result(result)[0], "file body")

    def test_structured_only_result_is_serialized(self):
        result = types.CallToolResult(content=[], structured_content={"total": 3, "name": "Ära"})
        text, _ = connections.render_tool_result(result)
        self.assertEqual(json.loads(text), {"total": 3, "name": "Ära"})

    def test_result_is_json_safe_for_the_claude_api(self):
        """The regression itself: the rendered value must serialize."""
        result = types.CallToolResult(content=[types.TextContent(type="text", text="ok")])
        text, _ = connections.render_tool_result(result)
        json.dumps({"type": "tool_result", "content": text})


# --------------------------------------------------------------------------- #
# agent_loop, against a scripted client
# --------------------------------------------------------------------------- #


def _text(value):
    return SimpleNamespace(type="text", text=value)


def _tool_use(block_id, name, tool_input):
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=tool_input)


def _response(stop_reason, *content):
    return SimpleNamespace(stop_reason=stop_reason, content=list(content))


class ScriptedClient:
    """Stands in for `anthropic.Anthropic`; records each request it gets."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.requests = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        return self._responses.pop(0)


class ScriptedConnection:
    def __init__(self, results):
        self._results = results
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        outcome = self._results[name]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _ok(text):
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)])


class AgentLoopTest(unittest.TestCase):
    def run_loop(self, responses, results):
        client = ScriptedClient(responses)
        connection = ScriptedConnection(results)
        text, metrics = asyncio.run(
            evaluation.agent_loop(client, "test-model", "question?", [], connection)
        )
        return text, metrics, client, connection

    def test_parallel_tool_uses_each_get_a_result_in_one_message(self):
        text, metrics, client, connection = self.run_loop(
            [
                _response("tool_use", _text("Calling two tools."),
                          _tool_use("tu_1", "svc_a", {"q": 1}), _tool_use("tu_2", "svc_b", {"q": 2})),
                _response("end_turn", _text("<response>done</response>")),
            ],
            {"svc_a": _ok("alpha"), "svc_b": _ok("beta")},
        )
        self.assertEqual(connection.calls, [("svc_a", {"q": 1}), ("svc_b", {"q": 2})])
        self.assertEqual(len(client.requests), 2)
        answer = client.requests[1]["messages"][-1]
        self.assertEqual(answer["role"], "user")
        self.assertEqual(answer["content"], [
            {"type": "tool_result", "tool_use_id": "tu_1", "content": "alpha"},
            {"type": "tool_result", "tool_use_id": "tu_2", "content": "beta"},
        ])
        self.assertEqual(text, "<response>done</response>")
        self.assertEqual(metrics["svc_a"]["count"], 1)
        self.assertEqual(metrics["svc_b"]["count"], 1)

    def test_tool_error_result_is_flagged(self):
        failing = types.CallToolResult(
            content=[types.TextContent(type="text", text="Not found")], is_error=True
        )
        _, _, client, _ = self.run_loop(
            [_response("tool_use", _tool_use("tu_1", "svc_get", {})),
             _response("end_turn", _text("<response>NOT_FOUND</response>"))],
            {"svc_get": failing},
        )
        self.assertEqual(client.requests[1]["messages"][-1]["content"], [
            {"type": "tool_result", "tool_use_id": "tu_1", "content": "Not found", "is_error": True},
        ])

    def test_transport_exception_is_flagged_and_loop_continues(self):
        _, _, client, _ = self.run_loop(
            [_response("tool_use", _tool_use("tu_1", "svc_get", {})),
             _response("end_turn", _text("<response>x</response>"))],
            {"svc_get": RuntimeError("connection reset")},
        )
        result = client.requests[1]["messages"][-1]["content"][0]
        self.assertTrue(result["is_error"])
        self.assertIn("Error executing tool svc_get: connection reset", result["content"])

    def test_empty_tool_output_omits_content(self):
        _, _, client, _ = self.run_loop(
            [_response("tool_use", _tool_use("tu_1", "svc_noop", {})),
             _response("end_turn", _text("<response>ok</response>"))],
            {"svc_noop": types.CallToolResult(content=[])},
        )
        self.assertEqual(client.requests[1]["messages"][-1]["content"],
                         [{"type": "tool_result", "tool_use_id": "tu_1"}])

    def test_all_text_blocks_are_kept(self):
        text, *_ = self.run_loop(
            [_response("end_turn", _text("<summary>s</summary>"), _text("<response>42</response>"))], {}
        )
        self.assertEqual(evaluation.extract_xml_content(text, "response"), "42")

    def test_turn_without_text_yields_empty_string(self):
        text, *_ = self.run_loop([_response("max_tokens")], {})
        self.assertEqual(text, "")

    def test_tool_use_stop_without_blocks_ends_the_loop(self):
        _, _, client, _ = self.run_loop([_response("tool_use", _text("odd"))], {})
        self.assertEqual(len(client.requests), 1)

    def test_max_turns_stops_a_model_that_never_answers(self):
        looping = [_response("tool_use", _tool_use(f"tu_{i}", "svc_retry", {})) for i in range(10)]
        client = ScriptedClient(looping)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            text, metrics = asyncio.run(evaluation.agent_loop(
                client, "m", "q", [], ScriptedConnection({"svc_retry": _ok("again")}), max_turns=3
            ))
        self.assertEqual(len(client.requests), 3)
        self.assertEqual(metrics["svc_retry"]["count"], 3)
        self.assertEqual(text, "")
        self.assertIn("Stopped after 3 model turns", out.getvalue())

    def test_max_turns_below_one_is_rejected(self):
        with self.assertRaises(ValueError):
            asyncio.run(evaluation.agent_loop(ScriptedClient([]), "m", "q", [], ScriptedConnection({}), max_turns=0))

    def test_evaluate_single_task_survives_a_textless_answer(self):
        client = ScriptedClient([_response("max_tokens")])
        with contextlib.redirect_stdout(io.StringIO()):
            result = asyncio.run(evaluation.evaluate_single_task(
                client, "m", {"question": "q", "answer": "a"}, [], ScriptedConnection({}), 0
            ))
        self.assertEqual(result["score"], 0)
        self.assertIsNone(result["actual"])


class ArgumentParsingTest(unittest.TestCase):
    def parse(self, *argv):
        return evaluation.build_parser().parse_args(list(argv))

    def test_repeated_options_accumulate(self):
        args = self.parse("e.xml", "-e", "A=1", "-e", "B=2", "-H", "X: 1", "-H", "Y: 2")
        self.assertEqual(args.env, ["A=1", "B=2"])
        self.assertEqual(args.headers, ["X: 1", "Y: 2"])

    def test_multi_word_form_still_works(self):
        self.assertEqual(self.parse("e.xml", "-e", "A=1", "B=2").env, ["A=1", "B=2"])

    def test_dash_argument_attached_with_equals(self):
        args = self.parse("e.xml", "-c", "python", "-a", "server.py", "-a=--port", "-a", "3000")
        self.assertEqual(args.args, ["server.py", "--port", "3000"])

    def test_max_turns_must_be_positive(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.parse("e.xml", "--max-turns", "0")
        self.assertEqual(self.parse("e.xml", "--max-turns", "7").max_turns, 7)


class ListToolsPaginationTest(unittest.TestCase):
    class PagedSession:
        def __init__(self, pages):
            self.pages = pages
            self.cursors = []

        async def list_tools(self, params=None):
            cursor = params.cursor if params else None
            self.cursors.append(cursor)
            names, next_cursor = self.pages[cursor]
            tools = [SimpleNamespace(name=n, description=None, input_schema={"type": "object"}) for n in names]
            return SimpleNamespace(tools=tools, next_cursor=next_cursor)

    def list_with(self, pages):
        conn = connections.MCPConnectionStdio(command="unused")
        conn.session = self.PagedSession(pages)
        return asyncio.run(conn.list_tools()), conn.session.cursors

    def test_every_page_is_followed(self):
        tools, cursors = self.list_with({None: (["a"], "p2"), "p2": (["b"], "p3"), "p3": (["c"], None)})
        self.assertEqual([t["name"] for t in tools], ["a", "b", "c"])
        self.assertEqual(cursors, [None, "p2", "p3"])
        self.assertNotIn("description", tools[0])  # None is omitted, not sent as null

    def test_repeated_cursor_raises_instead_of_looping(self):
        with self.assertRaises(RuntimeError):
            self.list_with({None: (["a"], "p2"), "p2": (["b"], "p2")})


class DefaultModelTest(unittest.TestCase):
    def test_default_is_not_a_retired_claude_3_model(self):
        self.assertFalse(evaluation.DEFAULT_MODEL.startswith("claude-3"))

    def test_cli_and_function_defaults_agree(self):
        import inspect
        default = inspect.signature(evaluation.run_evaluation).parameters["model"].default
        self.assertEqual(default, evaluation.DEFAULT_MODEL)


# --------------------------------------------------------------------------- #
# connections.py against a real MCP server
# --------------------------------------------------------------------------- #


class ConnectionsE2ETest(unittest.TestCase):
    def test_stdio_lists_calls_and_flags_errors(self):
        async def scenario():
            conn = connections.create_connection(
                "stdio", command=sys.executable, args=[str(FIXTURE_SERVER)],
                env={"FIXTURE_TOKEN": "s3cret"},
            )
            async with conn:
                tools = {tool["name"]: tool for tool in await conn.list_tools()}
                echo = await conn.call_tool("fixture_echo", {"text": "hi"})
                fail = await conn.call_tool("fixture_fail", {"reason": "boom"})
                env = await conn.call_tool("fixture_env", {"name": "FIXTURE_TOKEN"})
            return tools, echo, fail, env

        tools, echo, fail, env = asyncio.run(scenario())
        self.assertEqual(set(tools), {"fixture_echo", "fixture_fail", "fixture_env", "fixture_header"})
        schema = tools["fixture_echo"]["input_schema"]
        self.assertEqual(schema["type"], "object")
        self.assertIn("text", schema["properties"])
        self.assertIn("Echo text back", tools["fixture_echo"]["description"])
        self.assertEqual(connections.render_tool_result(echo), ("echo: hi", False))
        # mcp 2.x prefixes a ToolError's message with "Error executing tool <name>: ".
        fail_text, fail_flag = connections.render_tool_result(fail)
        self.assertTrue(fail_flag)
        self.assertIn("fixture failure: boom", fail_text)
        self.assertEqual(connections.render_tool_result(env)[0], "s3cret")

    def test_streamable_http_sends_the_headers(self):
        port = _free_port()
        server = subprocess.Popen(
            [sys.executable, str(FIXTURE_SERVER), "--http", str(port)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(server.wait, 10)
        self.addCleanup(server.terminate)
        deadline = time.monotonic() + 20
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                if time.monotonic() > deadline or server.poll() is not None:
                    self.fail("fixture HTTP server did not start")
                time.sleep(0.1)

        async def scenario():
            conn = connections.create_connection(
                "http", url=f"http://127.0.0.1:{port}/mcp", headers={"X-Fixture": "from-header"}
            )
            async with conn:
                names = [tool["name"] for tool in await conn.list_tools()]
                header = await conn.call_tool("fixture_header", {})
            return names, header

        names, header = asyncio.run(scenario())
        self.assertIn("fixture_echo", names)
        self.assertEqual(connections.render_tool_result(header), ("from-header", False))

    def test_unknown_transport_is_rejected(self):
        with self.assertRaises(ValueError):
            connections.create_connection("carrier-pigeon")


# --------------------------------------------------------------------------- #
# evaluation.py end to end, with a fake Messages API
# --------------------------------------------------------------------------- #


class FakeMessagesAPI:
    """A local stand-in for POST /v1/messages that replays scripted turns."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 (http.server API)
                length = int(self.headers.get("content-length", 0))
                outer.requests.append(json.loads(self.rfile.read(length)))
                turn = outer.turns.pop(0)
                body = json.dumps({
                    "id": f"msg_{len(outer.requests)}", "type": "message", "role": "assistant",
                    "model": outer.requests[-1]["model"], "content": turn["content"],
                    "stop_reason": turn["stop_reason"], "stop_sequence": None,
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


EVAL_XML = """<evaluation>
  <qa_pair>
    <question>Echo the word hi — and report what came back.</question>
    <answer>echo: hi</answer>
  </qa_pair>
</evaluation>
"""


class CliE2ETest(unittest.TestCase):
    def run_cli(self, *args, env_extra=None, cwd=None):
        env = {**os.environ, **ASCII_LOCALE, **(env_extra or {})}
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "evaluation.py"), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=120, cwd=cwd,
        )

    def test_help_survives_an_ascii_locale(self):
        proc = self.run_cli("--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Evaluate MCP servers", proc.stdout)
        self.assertIn(evaluation.DEFAULT_MODEL, proc.stdout)

    def test_eval_file_swallowed_by_a_trailing_option_names_the_cause(self):
        proc = self.run_cli("-t", "stdio", "-c", "python", "-a", "server.py", "eval.xml")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("put the file first", proc.stderr)

    def test_full_run_passes_real_tool_output_to_the_model(self):
        """The documented invocation (SKILL.md Phase 4.5): the harness called by path from
        the server's project directory, a relative -a resolved there, the evaluation
        file first, and repeated -e accumulating."""
        api = FakeMessagesAPI([
            {"stop_reason": "tool_use", "content": [
                {"type": "text", "text": "I will call four tools."},
                {"type": "tool_use", "id": "tu_echo", "name": "fixture_echo", "input": {"text": "hi"}},
                {"type": "tool_use", "id": "tu_fail", "name": "fixture_fail", "input": {"reason": "nope"}},
                {"type": "tool_use", "id": "tu_env_a", "name": "fixture_env", "input": {"name": "FIXTURE_A"}},
                {"type": "tool_use", "id": "tu_env_b", "name": "fixture_env", "input": {"name": "FIXTURE_B"}},
            ]},
            {"stop_reason": "end_turn", "content": [
                {"type": "text", "text": "<summary>s</summary><feedback>f</feedback><response>echo: hi</response>"},
            ]},
        ])
        self.addCleanup(api.close)
        with tempfile.TemporaryDirectory() as project:
            (Path(project) / "eval.xml").write_text(EVAL_XML, encoding="utf-8")
            (Path(project) / "server.py").write_text(FIXTURE_SERVER.read_text(encoding="utf-8"), encoding="utf-8")
            proc = self.run_cli(
                "eval.xml", "-t", "stdio", "-c", sys.executable, "-a", "server.py",
                "-e", "FIXTURE_A=1", "-e", "FIXTURE_B=2",
                env_extra={"ANTHROPIC_BASE_URL": api.url, "ANTHROPIC_API_KEY": "test-key"},
                cwd=project,
            )

        self.assertEqual(proc.returncode, 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertIn("**Accuracy**: 1/1 (100.0%)", proc.stdout)
        self.assertIn("Starting Evaluation", proc.stdout)

        self.assertEqual(len(api.requests), 2)
        first, second = api.requests
        self.assertEqual(first["model"], evaluation.DEFAULT_MODEL)
        self.assertEqual({tool["name"] for tool in first["tools"]},
                         {"fixture_echo", "fixture_fail", "fixture_env", "fixture_header"})
        echo_result, fail_result, env_a, env_b = second["messages"][-1]["content"]
        self.assertEqual(echo_result, {"type": "tool_result", "tool_use_id": "tu_echo", "content": "echo: hi"})
        self.assertEqual(fail_result["tool_use_id"], "tu_fail")
        self.assertTrue(fail_result["is_error"])
        self.assertIn("fixture failure: nope", fail_result["content"])
        # Both -e flags reached the server: the second no longer replaces the first.
        self.assertEqual(env_a["content"], "1")
        self.assertEqual(env_b["content"], "2")


if __name__ == "__main__":
    unittest.main()
