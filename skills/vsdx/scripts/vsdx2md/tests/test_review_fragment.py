"""Regression tests for the adversarial review of TASK 032: ``vsdx_fragment.py``.

Each test names the review finding it closes. Fake tools are written as new files, never
linked to a real binary (CLAUDE.md: fake binaries are copies).
"""
from __future__ import annotations

import errno
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from vsdx2md.exceptions import BadInput
from vsdx2md.graph import build_drawing
from vsdx2md.package import V, open_drawing

from . import _builder as b
from ._common import SCRIPTS, TempDirCase
from .test_fragment import FRAGMENT, HAVE_PIL, HAVE_RENDERER, envelope, run

import vsdx_fragment as frag  # noqa: E402  (SCRIPTS is on sys.path through _common)


def fake_tool(path: Path, body: str) -> Path:
    """A new executable shell script at ``path``; refuses to write through a link."""
    if path.is_symlink():
        raise AssertionError(f"{path} is a link")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def one_shape(tmp: Path, name: str = "d.vsdx", **page) -> Path:
    return b.build(tmp / name, [b.Page("P", [b.shape(1, x=2, y=2, text="A")], **page)])


class CropPixels(unittest.TestCase):
    """S-19, F39: the crop on the PDF page."""

    def test_identity(self):
        self.assertEqual(frag._crop_pixels((1, 1, 2, 2), (11, 8.5), (11, 8.5), 100, "d")[:4],
                         (100, 650, 100, 100))

    def test_page_without_a_size_takes_the_pdf_page(self):
        self.assertEqual(frag._crop_pixels((1, 1, 2, 2), (0, 0), (11, 8.5), 100, "d")[:4],
                         (100, 650, 100, 100))

    def test_crop_stays_on_the_pdf_page(self):
        left, top, width, height = frag._crop_pixels((10, 8, 20, 20), (11, 8.5), (11, 8.5),
                                                     100, "d")[:4]
        self.assertEqual((left, top, left + width, top + height), (1000, 0, 1100, 50))

    def test_less_than_one_pixel_is_refused(self):
        """An infinite page width made the scale 0 and the crop ``-W 0``: the whole width."""
        for box, page in (((1, 1, 2, 2), (float("inf"), 8.5)), ((20, 1, 30, 2), (0, 0))):
            with self.subTest(box=box, page=page), self.assertRaises(BadInput):
                frag._crop_pixels(box, page, (11, 8.5), 100, "d")

    def test_a_huge_page_still_crops_within_the_pdf_page(self):
        left, top, width, height = frag._crop_pixels((1, 1, 2, 2), (1e18, 8.5), (11, 8.5),
                                                     100, "d")[:4]
        self.assertGreaterEqual(min(width, height), 1)
        self.assertLessEqual(left + width, 1100)


class OnePage(TempDirCase):
    def test_pages_xml_copies_only_the_kept_page(self):
        """PERF-17: the whole pages.xml was deep-copied, then the other pages removed one by
        one. Measured as the elements handed to ``deepcopy``: those of the kept page only."""
        import copy
        import xml.etree.ElementTree as ET
        pages = b.parts([b.Page("P", [b.shape(1)])])["visio/pages/pages.xml"]
        entry = re.search(r"<Page .*?</Page>", pages).group(0)
        many = pages.replace(entry, "".join(entry.replace('ID="0"', f'ID="{i}"')
                                            for i in range(1000)))
        root = ET.fromstring(many.encode("utf-8"))
        per_page = sum(1 for _ in root.find(V + "Page").iter())
        copied = []
        real = copy.deepcopy

        def counting(x, *args, **kwargs):
            if isinstance(x, ET.Element):
                copied.append(sum(1 for _ in x.iter()))
            return real(x, *args, **kwargs)

        with mock.patch.object(frag.copy, "deepcopy", counting):
            out = frag._pages_xml(root, 7)
        self.assertEqual(sum(copied), per_page)
        self.assertEqual([p.get("ID") for p in ET.fromstring(out).findall(V + "Page")], ["6"])

    def test_only_the_chosen_page_is_built(self):
        """PERF-21: every page was built to draw one."""
        src = b.build(self.tmp / "d.vsdx", [b.Page(f"P{i}", [b.shape(1, text=f"T{i}")])
                                            for i in range(1, 4)])
        pkg, doc = open_drawing(src)
        try:
            d = build_drawing(pkg, doc, only=2)
        finally:
            pkg.close()
        self.assertEqual([len(p.elements) for p in d.pages], [0, 1, 0])
        self.assertEqual([p.name for p in d.pages], ["P1", "P2", "P3"])

    def test_copy_comes_from_the_checked_file(self):
        """S-32: the copy re-read INPUT by path, which may have changed since the check."""
        src = one_shape(self.tmp)
        before = {i.filename: zipfile.ZipFile(src).read(i) for i in zipfile.ZipFile(src).infolist()}
        pkg, _ = open_drawing(src)
        try:
            other = b.build(self.tmp / "other.vsdx", [b.Page("Q", [b.shape(9, text="Z")])])
            os.replace(other, src)
            pkg.copy_to(self.tmp / "copy.vsdx", {})
        finally:
            pkg.close()
        with zipfile.ZipFile(self.tmp / "copy.vsdx") as z:
            self.assertEqual({i.filename: z.read(i) for i in z.infolist()}, before)


@unittest.skipUnless(HAVE_PIL, "Pillow is missing: run install.sh")
class Refusals(TempDirCase):
    """Decided before LibreOffice runs."""

    def test_stdout_output_is_a_usage_error(self):
        """F21: OUTPUT ``-`` wrote a file named ``-``."""
        src = one_shape(self.tmp)
        proc = subprocess.run([sys.executable, str(FRAGMENT), str(src), "-", "--shapes", "1"],
                              capture_output=True, cwd=self.tmp, timeout=120)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertFalse((self.tmp / "-").exists())

    def test_dtd_in_a_part_the_converter_never_reads(self):
        """S-04: LibreOffice parses docProps; vsdx2md never does, so nothing checked it."""
        files = b.parts([b.Page("P", [b.shape(1, x=2, y=2, text="A")])])
        files["docProps/app.xml"] = ('<?xml version="1.0"?><!DOCTYPE p [<!ENTITY x SYSTEM '
                                     '"file:///etc/hosts">]><Properties>&x;</Properties>')
        src = b.write(self.tmp / "d.vsdx", files)
        proc = run(str(src), str(self.tmp / "f.png"), "--shapes", "1", "--json-errors")
        env = envelope(proc)
        self.assertEqual((proc.returncode, env["type"]), (1, "BadInput"), proc.stderr)
        self.assertIn("d.vsdx", env["error"])
        self.assertNotIn(str(self.tmp), proc.stderr.decode("ascii"))
        self.assertFalse((self.tmp / "f.png").exists())

    def test_deeply_nested_pages_xml(self):
        """S-17: deepcopy and tostring recursed without bound; the depth limit stops it."""
        files = b.parts([b.Page("P", [b.shape(1, x=2, y=2, text="A")])])
        files["visio/pages/pages.xml"] = files["visio/pages/pages.xml"].replace(
            "</PageSheet>", "</PageSheet>" + "<X>" * 5000 + "</X>" * 5000)
        src = b.write(self.tmp / "d.vsdx", files)
        proc = run(str(src), str(self.tmp / "f.png"), "--shapes", "1", "--json-errors")
        self.assertEqual((proc.returncode, envelope(proc)["type"]), (1, "BadInput"), proc.stderr)


class ToolLookup(TempDirCase):
    """F20: pdfinfo and pdftoppm had no install locations to fall back on (R8.15)."""

    def test_install_locations_are_searched(self):
        self.assertIn("/usr/bin", frag._POPPLER_DIRS)
        self.assertIn("/opt/homebrew/bin", frag._POPPLER_DIRS)
        tool = fake_tool(self.tmp / "bin" / "pdfinfo", "exit 0\n")
        (self.tmp / "empty").mkdir()
        saved = os.environ.get("PATH")
        os.environ["PATH"] = str(self.tmp / "empty")
        try:
            self.assertEqual(frag._find("pdfinfo", (str(self.tmp / "nope"), str(tool))),
                             str(tool))
            tool.chmod(0o644)
            self.assertIsNone(frag._find("pdfinfo", (str(tool),)))
        finally:
            os.environ["PATH"] = saved or ""


@unittest.skipUnless(HAVE_PIL and os.name == "posix", "Pillow or POSIX sessions missing")
class Timeouts(TempDirCase):
    """S-20, F29: the timeout killed the wrapper only; a cleanup error hid the render error."""

    def fragment_with(self, soffice_body: str, *extra: str) -> subprocess.CompletedProcess:
        fake_tool(self.tmp / "fakebin" / "soffice", soffice_body)
        env = dict(os.environ, PATH=f"{self.tmp / 'fakebin'}{os.pathsep}{os.environ['PATH']}",
                   FAKE_DIR=str(self.tmp))
        return subprocess.run([sys.executable, str(FRAGMENT), str(one_shape(self.tmp)),
                               str(self.tmp / "f.png"), "--shapes", "1", "--json-errors",
                               *extra], capture_output=True, env=env, timeout=120)

    def test_timeout_kills_the_whole_group(self):
        pid_file = self.tmp / "child.pid"
        try:
            proc = self.fragment_with('sleep 300 &\necho $! > "$FAKE_DIR/child.pid"\nsleep 300\n',
                                      "--soffice-timeout", "2")
            # The exit first: a run that failed before soffice started leaves no pid file,
            # and that failure, not a missing file, is what the test must report.
            self.assertEqual((proc.returncode, envelope(proc)["type"]), (1, "RenderFailed"),
                             proc.stderr[-400:])
            self.assertTrue(pid_file.exists(), "the fake soffice did not start its child")
            pid = int(pid_file.read_text(encoding="utf-8"))
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                self.fail("the soffice child outlived the run")
        finally:
            try:
                os.kill(int(pid_file.read_text(encoding="utf-8")), signal.SIGKILL)
            except (OSError, ValueError):
                pass

    def test_cleanup_error_does_not_hide_the_render_error(self):
        """A temporary directory that cannot be removed (a busy mount, another owner's file)
        replaced RenderFailed with OSError, reported as OutputWriteFailed."""
        real = shutil.rmtree

        def busy(path, *args, **kwargs):
            real(path, ignore_errors=True)
            err = OSError(errno.EBUSY, "Device or resource busy", str(path))
            try:
                raise err
            except OSError:
                if kwargs.get("onexc") is not None:            # Python 3.12+
                    kwargs["onexc"](os.rmdir, str(path), err)
                elif kwargs.get("onerror") is not None:        # Python 3.11
                    kwargs["onerror"](os.rmdir, str(path), sys.exc_info())
                else:
                    raise

        def fail(*args, **kwargs):
            raise frag.RenderFailed("LibreOffice failed (exit 3)")

        src = one_shape(self.tmp)
        with mock.patch.object(frag, "_to_pdf", fail), mock.patch.object(shutil, "rmtree", busy), \
                self.assertRaises(frag.RenderFailed):
            frag.fragment(src, self.tmp / "f.png", ["1"], 1, 0.5, 40, True, 10)


class WithoutTheVenv(TempDirCase):
    """F32: without the venv, ``--help`` exited 1 and errors ignored ``--json-errors``."""

    def copy_scripts(self) -> Path:
        dst = self.tmp / "scripts"
        dst.mkdir()
        for name in ("vsdx_fragment.py", "_venv_bootstrap.py", "_errors.py",
                     "_outside_links.py"):
            shutil.copy2(SCRIPTS / name, dst / name)
        shutil.copytree(SCRIPTS / "vsdx2md", dst / "vsdx2md",
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
        return dst / "vsdx_fragment.py"

    def run_without_pil(self, script: Path, *args: str) -> subprocess.CompletedProcess:
        code = ("import runpy, sys; sys.modules['PIL'] = None; "
                "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        return subprocess.run([sys.executable, "-I", "-c", code, str(script), *args],
                              capture_output=True, timeout=120)

    def test_help_and_the_missing_dependency(self):
        script = self.copy_scripts()
        proc = self.run_without_pil(script, "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b"--shapes", proc.stdout)
        proc = self.run_without_pil(script, "in.vsdx", "out.png", "--shapes", "1",
                                    "--json-errors")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        env = json.loads(proc.stderr.decode("ascii").strip().splitlines()[-1])
        self.assertEqual(env["type"], "MissingDependency")
        self.assertNotIn(str(self.tmp), proc.stderr.decode("ascii"))


@unittest.skipUnless(HAVE_RENDERER and HAVE_PIL, "LibreOffice, Poppler or Pillow is missing")
class Rendering(TempDirCase):
    def test_page_without_a_size(self):
        """F39: no PageWidth/PageHeight gave width 0, so every fragment lay 'outside'."""
        files = b.parts([b.Page("P", [b.shape(1, x=2, y=2, w=1, h=1, text="A",
                                              fill="#00c000")])])
        files["visio/pages/pages.xml"] = re.sub(r'<Cell N="Page(Width|Height)" V="[^"]*"/>', "",
                                                files["visio/pages/pages.xml"])
        src = b.write(self.tmp / "d.vsdx", files)
        out = self.tmp / "f.png"
        proc = run(str(src), str(out), "--shapes", "1", "--dpi", "40", "--no-outline")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertGreater(out.stat().st_size, 100)


if __name__ == "__main__":
    unittest.main()
