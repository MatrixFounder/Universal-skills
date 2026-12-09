"""R7 — command line: exit codes, envelopes, atomic write, locales, no site packages.

AC-18, AC-19, AC-33, AC-34, T-4, T-5.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

from vsdx2md import package

from . import _builder as b
from ._common import EXAMPLES, SHIM, TempDirCase, env_ascii, env_utf8


# AC-33: OUTPUT turns into a directory after the check, so the final os.replace fails.
_RACE = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from vsdx2md import cli
real = cli.render
def render(*args, **kwargs):
    text = real(*args, **kwargs)
    Path(sys.argv[3]).mkdir()
    return text
cli.render = render
sys.exit(cli.main(sys.argv[2:]))
"""


def run(*args, env=None):
    return subprocess.run([sys.executable, "-I", str(SHIM), *map(str, args)],
                          capture_output=True, env=env)


class Cli(TempDirCase):
    def good(self, name="d.vsdx"):
        shapes = [b.shape(1, x=1, y=1, text="Начало"), b.shape(2, x=4, y=1, text="Конец"),
                  b.line(3, 1.5, 1, 3.5, 1, end_arrow=1)]
        return b.build(self.tmp / name, [b.Page("Страница", shapes,
                                                [(3, "BeginX", 1), (3, "EndX", 2)])])

    def envelope(self, r):
        line = r.stderr.decode("ascii").strip()
        self.assertEqual(len(line.splitlines()), 1, line)
        return json.loads(line)

    def test_markdown_to_stdout(self):
        r = run(self.good())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Начало".encode(), r.stdout)

    def test_file_mode_is_atomic(self):
        out = self.tmp / "sub" / "out.md"
        r = run(self.good(), out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"")
        self.assertTrue(out.read_text(encoding="utf-8").startswith("# d.vsdx"))
        self.assertFalse(out.with_name("out.md.partial").exists())

    def test_failed_run_leaves_no_output(self):
        bad = self.tmp / "bad.vsdx"
        bad.write_text("no", encoding="utf-8")
        out = self.tmp / "out.md"
        r = run(bad, out)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(out.exists())
        self.assertFalse(out.with_name("out.md.partial").exists())

    def test_exit_codes(self):
        cfb = self.tmp / "old.vsd"
        cfb.write_bytes(package.CFB_SIGNATURE + b"\0" * 100)
        txt = self.tmp / "x.vsdx"
        txt.write_text("x", encoding="utf-8")
        files = b.parts([b.Page("P", [b.shape(1, text="A")])])
        files["visio/document.xml"] = '<?xml version="1.0"?><!DOCTYPE a []><VisioDocument/>'
        doctype = b.write(self.tmp / "dt.vsdx", files)
        stencil = b.build(self.tmp / "s.vssx", [], masters=[b.Master(1, "B", [b.shape(5)])],
                          with_pages=False)
        good = self.good()
        cases = [((cfb,), 3, "LegacyOrProtectedFile"), ((txt,), 1, "BadInput"),
                 ((doctype,), 1, "BadInput"), ((stencil,), 1, "BadInput"),
                 ((good, good), 6, "SelfOverwriteRefused"),
                 ((good, "--bogus"), 2, "UsageError"),
                 ((self.tmp / "missing.vsdx",), 1, "BadInput"),
                 ((good, "--format", "json", "--brief"), 2, "UsageError"),
                 ((self.tmp,), 1, "BadInput")]
        for args, code, kind in cases:
            with self.subTest(args=[os.path.basename(str(a)) for a in args]):
                r = run(*args, "--json-errors")
                self.assertEqual(r.returncode, code, r.stderr)
                env = self.envelope(r)
                self.assertEqual((env["code"], env["type"]), (code, kind))
                self.assertNotIn(str(self.tmp), r.stderr.decode("ascii"))

    def test_partial_name_of_input_is_refused(self):
        src = self.good("a.md.partial")
        r = run(src, self.tmp / "a.md", "--json-errors")
        self.assertEqual(r.returncode, 6)
        self.assertTrue(src.exists())

    def test_symlinked_output_to_input_is_refused(self):
        src = self.good()
        link = self.tmp / "link.md"
        link.symlink_to(src)
        r = run(src, link)
        self.assertEqual(r.returncode, 6)

    def test_human_error_line(self):
        r = run(self.tmp / "missing.vsdx")
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"missing.vsdx", r.stderr)

    def test_help_under_ascii_locale(self):
        """T-5."""
        r = run("--help", env=env_ascii())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"usage", r.stdout)

    def test_json_bytes_do_not_depend_on_locale(self):
        """AC-18, with a Cyrillic input name."""
        src = self.good("схема.vsdx")
        a = run(src, "--format", "json", env=env_ascii())
        u = run(src, "--format", "json", env=env_utf8())
        self.assertEqual((a.returncode, u.returncode), (0, 0), a.stderr + u.stderr)
        self.assertEqual(a.stdout, u.stdout)
        doc = json.loads(a.stdout.decode("utf-8"))
        self.assertEqual(doc["file"], "схема.vsdx")
        md_a = run(src, env=env_ascii())
        md_u = run(src, env=env_utf8())
        self.assertEqual(md_a.stdout, md_u.stdout)
        self.assertIn("Начало".encode(), md_a.stdout)

    def test_error_envelope_is_ascii_for_cyrillic_name(self):
        r = run(self.tmp / "нет.vsdx", "--json-errors", env=env_ascii())
        self.assertEqual(r.returncode, 1)
        env = self.envelope(r)
        self.assertIn("нет.vsdx", env["error"])

    def test_output_directory_is_refused(self):
        """R7.6: an OUTPUT that is already a directory is refused before any write."""
        r = run(self.good(), self.tmp, "--json-errors")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.envelope(r)["type"], "BadInput")

    def test_failed_rename_leaves_no_partial(self):
        """AC-33, R7.6: the rename onto OUTPUT fails; exit 1, no OUTPUT.partial."""
        out = self.tmp / "out.md"
        r = subprocess.run([sys.executable, "-I", "-c", _RACE, str(SHIM.parent), str(self.good()),
                            str(out), "--json-errors"], capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self.envelope(r)["type"], "OutputWriteFailed")
        self.assertTrue(out.is_dir())
        self.assertFalse(out.with_name("out.md.partial").exists())

    def test_runs_without_site_packages(self):
        """AC-34, R7.11: under `-I -S` a fixture converts with exit 0 to the same bytes."""
        src = EXAMPLES / "cff-swimlanes-a.vsdx"
        for fmt in ("md", "json"):
            with self.subTest(format=fmt):
                runs = [subprocess.run([sys.executable, "-I", *flags, str(SHIM), str(src),
                                        "--format", fmt], capture_output=True, timeout=120)
                        for flags in ((), ("-S",))]
                self.assertEqual([r.returncode for r in runs], [0, 0], runs[1].stderr)
                self.assertGreater(len(runs[1].stdout), 1000)
                self.assertEqual(runs[1].stdout, runs[0].stdout)

    def test_closed_stdout(self):
        """R7.10: a closed stdout exits 1 with OutputWriteFailed."""
        p = subprocess.run(["sh", "-c", 'exec "$0" "$@" >&-', sys.executable, "-I", str(SHIM),
                            str(self.good()), "--json-errors"], capture_output=True, timeout=120)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stderr.decode("ascii"))["type"], "OutputWriteFailed")

    def test_broken_pipe(self):
        big = [b.shape(i, x=1 + i % 10, y=1 + i // 10, text="x" * 200) for i in range(1, 400)]
        src = b.build(self.tmp / "big.vsdx", [b.Page("P", big)])
        with subprocess.Popen([sys.executable, "-I", str(SHIM), str(src), "--json-errors"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            p.stdout.read(10)
            p.stdout.close()
            err = p.stderr.read()
            p.wait()
        self.assertIn(p.returncode, (0, 1))
        if p.returncode == 1:
            self.assertEqual(json.loads(err.decode("ascii"))["type"], "OutputWriteFailed")
