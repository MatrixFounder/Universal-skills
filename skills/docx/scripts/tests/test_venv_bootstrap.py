"""Unit tests for ``_venv_bootstrap.py`` (TASK 019-01).

Locks the self-bootstrap contract:
  * stdlib-only (importable under any interpreter);
  * position-independent ``scripts/`` resolution (scripts/*.py and office/*.py);
  * re-exec only when NOT already in the target venv — keyed on ``sys.prefix``,
    NOT ``realpath(sys.executable)`` (a pyenv venv symlinks to the same base
    binary, so the executable realpaths are identical — see module docstring);
  * legible failure when the venv is absent and a required dep is missing:
    the installer named relative to the skill, a JSON envelope under
    ``--json-errors``, and ``--help`` left to the caller (F32);
  * single re-exec (loop guard) — locks I-1;
  * the re-exec keeps the interpreter's own flags (``-I``, ``-X utf8``; S-28).

Run::  cd skills/docx && ./.venv/bin/python -m unittest tests.test_venv_bootstrap -v
"""

import ast
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # tests/ -> scripts/
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import _venv_bootstrap  # noqa: E402

_FLAG = _venv_bootstrap._REEXEC_FLAG

# Tests that assert the "already in the venv" branch are only meaningful when the runner
# IS the skill's venv (sys.prefix == scripts/.venv). Under a bare `python3` they would see
# in_venv=False and (correctly) re-exec — skip rather than mislead.
_IN_TARGET_VENV = (os.path.realpath(sys.prefix)
                   == os.path.realpath(os.path.join(SCRIPTS, ".venv")))


class _ExecvRecorder:
    """Stand-in for os.execv that records calls instead of replacing the process."""

    def __init__(self):
        self.calls = []

    def __call__(self, path, argv):
        self.calls.append((path, list(argv)))


class BootstrapTestBase(unittest.TestCase):
    def setUp(self):
        self._saved_execv = os.execv
        self._saved_flag = os.environ.pop(_FLAG, None)

    def tearDown(self):
        os.execv = self._saved_execv
        if self._saved_flag is None:
            os.environ.pop(_FLAG, None)
        else:
            os.environ[_FLAG] = self._saved_flag


class TestStdlibOnly(BootstrapTestBase):
    def test_no_third_party_imports(self):
        with open(_venv_bootstrap.__file__, encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
        offending = {n for n in names if n.split(".")[0] not in
                     {"os", "sys", "importlib", "json", "__future__"}}
        self.assertEqual(offending, set(),
                         f"helper must be stdlib-only; found {offending}")


class TestScriptsRoot(BootstrapTestBase):
    def test_scripts_level(self):
        self.assertEqual(
            _venv_bootstrap._scripts_root(os.path.join(SCRIPTS, "preview.py")),
            SCRIPTS)

    def test_office_level(self):
        # office/*.py lives one level below scripts/; the helper must still
        # resolve up to scripts/ (where .venv + install.sh live).
        self.assertEqual(
            _venv_bootstrap._scripts_root(os.path.join(SCRIPTS, "office", "unpack.py")),
            SCRIPTS)


class TestReexecDecision(BootstrapTestBase):
    @unittest.skipUnless(_IN_TARGET_VENV, "must run under the skill's scripts/.venv")
    def test_already_in_venv_is_noop(self):
        # The test runner IS the venv python -> sys.prefix == scripts/.venv,
        # so pointing at the real scripts dir must NOT re-exec.
        rec = _ExecvRecorder()
        os.execv = rec
        _venv_bootstrap.reexec_into_venv(
            requires=("PIL",), _file=os.path.join(SCRIPTS, "preview.py"))
        self.assertEqual(rec.calls, [], "must not re-exec when already in the venv")

    def test_reexec_when_not_in_venv(self):
        # A fake venv whose root != the real sys.prefix -> must re-exec exactly once.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            venv_bin = os.path.join(d, ".venv", "bin")
            os.makedirs(venv_bin)
            fake_py = os.path.join(venv_bin, "python")
            open(fake_py, "w").close()
            rec = _ExecvRecorder()
            os.execv = rec
            _venv_bootstrap.reexec_into_venv(
                requires=("PIL",), _file=os.path.join(d, "preview.py"))
            self.assertEqual(len(rec.calls), 1, "must re-exec exactly once")
            path, argv = rec.calls[0]
            self.assertEqual(path, fake_py)
            # S-28: the interpreter's own options survive (sys.orig_argv, 3.10+).
            self.assertEqual(argv, [fake_py, *sys.orig_argv[1:]], "argv must be preserved")
            self.assertEqual(os.environ.get(_FLAG), "1", "loop-guard flag must be set")

    def test_reexec_falls_back_to_argv_without_orig_argv(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".venv", "bin"))
            fake_py = os.path.join(d, ".venv", "bin", "python")
            open(fake_py, "w").close()
            rec = _ExecvRecorder()
            os.execv = rec
            with mock.patch.object(sys, "orig_argv", []):
                _venv_bootstrap.reexec_into_venv(_file=os.path.join(d, "preview.py"))
            self.assertEqual(rec.calls, [(fake_py, [fake_py, *sys.argv])])

    def test_import_chain_idempotent_loop_guard(self):
        # I-1: with the loop-guard flag already set, a not-in-venv call must NOT
        # re-exec a second time (models an entrypoint that already bootstrapped
        # then imports a helper / re-enters).
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            venv_bin = os.path.join(d, ".venv", "bin")
            os.makedirs(venv_bin)
            open(os.path.join(venv_bin, "python"), "w").close()
            os.environ[_FLAG] = "1"
            rec = _ExecvRecorder()
            os.execv = rec
            _venv_bootstrap.reexec_into_venv(
                requires=("PIL",), _file=os.path.join(d, "preview.py"))
            self.assertEqual(rec.calls, [], "loop guard must prevent a second re-exec")

    @unittest.skipUnless(_IN_TARGET_VENV, "must run under the skill's scripts/.venv")
    def test_sentinel_consumed_not_propagated(self):
        # SEC-1: the loop-guard sentinel must be POPPED from os.environ on entry so a
        # correctly-bootstrapped process never leaks it to its children (a Python-of-Python
        # child must be free to bootstrap itself).
        os.environ[_FLAG] = "1"
        rec = _ExecvRecorder()
        os.execv = rec
        # in_venv path (real scripts dir; the test runner IS the venv) -> returns, no exec.
        _venv_bootstrap.reexec_into_venv(
            requires=("PIL",), _file=os.path.join(SCRIPTS, "preview.py"))
        self.assertEqual(rec.calls, [])
        self.assertNotIn(_FLAG, os.environ, "sentinel must be consumed, not propagated")


class TestVenvAbsent(BootstrapTestBase):
    def test_missing_dep_exits_legibly(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            # no .venv, no install.sh -> _scripts_root falls back to `here`
            buf = io.StringIO()
            with redirect_stderr(buf):
                with self.assertRaises(SystemExit) as cm:
                    _venv_bootstrap.reexec_into_venv(
                        requires=("definitely_absent_module_xyz",),
                        _file=os.path.join(d, "preview.py"))
            self.assertEqual(cm.exception.code, 1)
            msg = buf.getvalue()
            self.assertIn("run:", msg)
            self.assertIn("install.sh", msg)
            self.assertIn("definitely_absent_module_xyz", msg)

    def test_present_dep_returns(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            # "os" is always importable -> no exit, returns None
            result = _venv_bootstrap.reexec_into_venv(
                requires=("os",), _file=os.path.join(d, "preview.py"))
            self.assertIsNone(result)


_ABSENT = "definitely_absent_module_xyz"


def _write_new(path, text, mode=0o644):
    """Create a scratch file; never write through a symlink (CLAUDE.md §3)."""
    if os.path.islink(path):
        raise AssertionError(f"refusing to write through a symlink: {path}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, mode)


class _SkillLayout:
    """``<tmp>/myskill/scripts/{install.sh,_venv_bootstrap.py}``, no venv."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="venv-bootstrap-")
        self.skill = os.path.join(self.tmp, "myskill")
        self.scripts = os.path.join(self.skill, "scripts")
        os.makedirs(self.scripts)
        _write_new(os.path.join(self.scripts, "install.sh"), "#!/bin/sh\nexit 0\n", 0o755)
        shutil.copy(_venv_bootstrap.__file__, os.path.join(self.scripts, "_venv_bootstrap.py"))

    def tool(self, name="tool.py"):
        return os.path.join(self.scripts, name)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestVenvAbsentDiagnostics(BootstrapTestBase):
    """F32: no venv and a missing dependency."""

    def setUp(self):
        super().setUp()
        self.layout = _SkillLayout()
        self.addCleanup(self.layout.close)
        saved_hook = sys.excepthook
        self.addCleanup(setattr, sys, "excepthook", saved_hook)

    def _call(self, argv):
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", argv), redirect_stderr(buf):
            try:
                result = _venv_bootstrap.reexec_into_venv(
                    requires=(_ABSENT,), _file=self.layout.tool())
            except SystemExit as exc:
                return ("exit", exc.code, buf.getvalue())
        return ("return", result, buf.getvalue())

    def test_human_message_names_the_installer_relative_to_the_skill(self):
        kind, code, err = self._call(["tool.py", "in", "out"])
        self.assertEqual((kind, code), ("exit", 1))
        self.assertIn("bash scripts/install.sh", err)
        self.assertIn("myskill", err)
        self.assertIn(_ABSENT, err)
        self.assertNotIn(self.layout.tmp, err, "no absolute path in the message")
        self.assertTrue(err.isascii(), "printed before install_human_channel: ASCII only")
        self.assertEqual(err.count("\n"), 1)

    def test_json_errors_gets_the_envelope(self):
        kind, code, err = self._call(["tool.py", "in", "out", "--json-errors"])
        self.assertEqual((kind, code), ("exit", 1))
        self.assertEqual(err.count("\n"), 1, "one line")
        self.assertTrue(err.isascii())
        envelope = json.loads(err)
        self.assertEqual(envelope["v"], 1)
        self.assertEqual(envelope["code"], 1)
        self.assertEqual(envelope["type"], "MissingDependency")
        self.assertIn("scripts/install.sh", envelope["error"])
        self.assertEqual(envelope["details"]["missing"], [_ABSENT])
        self.assertNotIn(self.layout.tmp, err)

    def test_help_returns_to_the_caller(self):
        for flag in ("-h", "--help", "--hel"):
            with self.subTest(flag=flag):
                kind, result, err = self._call(["tool.py", flag])
                self.assertEqual((kind, result, err), ("return", None, ""))

    def test_help_after_double_dash_is_an_argument(self):
        kind, code, _ = self._call(["tool.py", "--", "--help"])
        self.assertEqual((kind, code), ("exit", 1))

    def _run_cli(self, body, *args):
        cli = self.layout.tool("cli.py")
        _write_new(cli, (
            "import os, sys\n"
            "sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))\n"
            "import _venv_bootstrap\n"
            f"_venv_bootstrap.reexec_into_venv(requires=({_ABSENT!r},), _file=__file__)\n"
            + body))
        return subprocess.run([sys.executable, "-I", cli, *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60,
                              cwd=self.layout.tmp)

    def test_help_of_a_cli_with_lazy_imports_is_printed(self):
        proc = self._run_cli(
            "import argparse\n"
            "p = argparse.ArgumentParser(prog='cli.py')\n"
            "p.add_argument('x')\n"
            "args = p.parse_args()\n"
            f"import {_ABSENT}\n", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage: cli.py", proc.stdout)

    def test_help_of_a_cli_that_imports_at_the_top_keeps_the_clean_message(self):
        """45 of the 48 CLIs import their dependency at module level: --help
        must not turn their one-line remediation into a traceback."""
        for extra in ([], ["--json-errors"]):
            with self.subTest(extra=extra):
                proc = self._run_cli(f"import {_ABSENT}\n", "--help", *extra)
                self.assertEqual(proc.returncode, 1)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertIn("scripts/install.sh", proc.stderr)
                if extra:
                    self.assertEqual(json.loads(proc.stderr)["type"], "MissingDependency")

    def test_an_unrelated_error_still_has_its_traceback(self):
        proc = self._run_cli("raise KeyError('boom')\n", "--help")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("KeyError", proc.stderr)
        self.assertIn("Traceback", proc.stderr)


class TestReexecKeepsInterpreterFlags(BootstrapTestBase):
    """S-28: `python3 -I -X utf8 cli.py` must stay isolated and UTF-8 after the re-exec."""

    def test_flags_reach_the_venv_interpreter(self):
        layout = _SkillLayout()
        self.addCleanup(layout.close)
        record = os.path.join(layout.tmp, "argv.txt")
        os.makedirs(os.path.join(layout.scripts, ".venv", "bin"))
        # A stand-in interpreter written fresh (never a symlink to a real one).
        _write_new(os.path.join(layout.scripts, ".venv", "bin", "python"),
                   f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{record}'\n", 0o755)
        cli = layout.tool("cli.py")
        _write_new(cli, (
            "import os, sys\n"
            "sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))\n"
            "import _venv_bootstrap\n"
            "_venv_bootstrap.reexec_into_venv(_file=__file__)\n"
            "print('not re-executed')\n"))
        env = {k: v for k, v in os.environ.items() if k != _FLAG}
        proc = subprocess.run([sys.executable, "-I", "-X", "utf8", cli, "a1", "--flag"],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60, cwd=layout.tmp, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(record, encoding="utf-8") as fh:
            recorded = fh.read().splitlines()
        self.assertEqual(recorded, ["-I", "-X", "utf8", cli, "a1", "--flag"])


if __name__ == "__main__":
    unittest.main()
