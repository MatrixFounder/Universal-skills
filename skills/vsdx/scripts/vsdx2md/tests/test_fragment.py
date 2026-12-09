"""R8 — vsdx_fragment.py: refusals without LibreOffice, then placement and page choice with it.

The LibreOffice cases (AC-21, AC-22, AC-24, D18) need ``soffice`` and Poppler and are skipped
without them; CI installs both. Pillow comes from the skill venv, like the script's own.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from . import _builder as b
from ._common import EXAMPLES, SCRIPTS, TempDirCase, env_ascii

FRAGMENT = SCRIPTS / "vsdx_fragment.py"
_SOFFICE = shutil.which("soffice") or next(
    (p for p in ("/Applications/LibreOffice.app/Contents/MacOS/soffice", "/usr/bin/soffice",
                 "/usr/local/bin/soffice", "/opt/homebrew/bin/soffice") if Path(p).is_file()),
    None)
HAVE_RENDERER = bool(_SOFFICE and shutil.which("pdftoppm") and shutil.which("pdfinfo"))
HAVE_PIL = importlib.util.find_spec("PIL") is not None or (SCRIPTS / ".venv").exists()


def run(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(FRAGMENT), *args], capture_output=True,
                          env=env, timeout=600)


# R8.15: the lookup reads PATH, then _SOFFICE_LOCATIONS / _POPPLER_DIRS. The wrapper replaces
# both lists and, when asked, the steps before the missing tool, so no case starts LibreOffice.
_WRAPPER = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import vsdx_fragment as f
f._SOFFICE_LOCATIONS = (sys.argv[2],)
f._POPPLER_DIRS = (str(Path(sys.argv[2]).parent),)
if sys.argv[3] in ("pdfinfo", "pdftoppm"):
    f._to_pdf = lambda *a, **k: Path(sys.argv[2])
if sys.argv[3] == "pdftoppm":
    f._pdf_page_size = lambda pdf: (8.5, 11.0)
sys.exit(f.main(sys.argv[4:]))
"""


def run_without_tools(empty: Path, stop: str, *args: str) -> subprocess.CompletedProcess:
    """Run with PATH and the install-location list pointing at ``empty`` (AC-35)."""
    env = dict(os.environ, PATH=str(empty))
    return subprocess.run([sys.executable, "-c", _WRAPPER, str(SCRIPTS), str(empty / "soffice"),
                           stop, *args], capture_output=True, env=env, timeout=120)


def envelope(proc: subprocess.CompletedProcess) -> dict:
    return json.loads(proc.stderr.decode("ascii").strip().splitlines()[-1])


@unittest.skipUnless(HAVE_PIL, "Pillow is missing: run install.sh")
class Refusals(TempDirCase):
    """Every case here is decided before LibreOffice starts."""

    def drawing_file(self, pages=None, name="d.vsdx") -> Path:
        pages = pages or [b.Page("P", [b.shape(1, x=2, y=2, text="A")])]
        return b.build(self.tmp / name, pages)

    def test_help_under_ascii_locale(self):
        proc = run("--help", env=env_ascii())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b"--shapes", proc.stdout)

    def test_output_equal_to_input_exits_6(self):
        src = self.drawing_file()
        proc = run(str(src), str(src), "--shapes", "1", "--json-errors")
        self.assertEqual((proc.returncode, envelope(proc)["type"]), (6, "SelfOverwriteRefused"))

    def test_output_partial_equal_to_input_exits_6(self):
        src = self.drawing_file(name="frag.png.partial")
        proc = run(str(src), str(self.tmp / "frag.png"), "--shapes", "1", "--json-errors")
        self.assertEqual((proc.returncode, envelope(proc)["type"]), (6, "SelfOverwriteRefused"))
        self.assertTrue(src.is_file())

    def test_output_directory_exits_1(self):
        src = self.drawing_file()
        (self.tmp / "out").mkdir()
        proc = run(str(src), str(self.tmp / "out"), "--shapes", "1", "--json-errors")
        self.assertEqual((proc.returncode, envelope(proc)["type"]), (1, "BadInput"))

    def test_unknown_id_is_listed(self):
        src = self.drawing_file()
        proc = run(str(src), str(self.tmp / "f.png"), "--shapes", "1,#999", "--json-errors")
        env = envelope(proc)
        self.assertEqual((proc.returncode, env["type"], env["details"]["unknown"]),
                         (1, "BadInput", ["999"]))

    def test_background_page_and_missing_page_exit_1(self):
        src = self.drawing_file([b.Page("A", [b.shape(1, text="A")]),
                                 b.Page("B", [b.shape(1, text="B")], background=True)])
        for page in ("2", "3"):
            with self.subTest(page=page):
                proc = run(str(src), str(self.tmp / "f.png"), "--shapes", "1", "--page", page,
                           "--json-errors")
                self.assertEqual((proc.returncode, envelope(proc)["type"]), (1, "BadInput"))

    def test_crop_above_pixel_cap_exits_1(self):
        src = self.drawing_file([b.Page("P", [b.shape(1, x=60, y=60, w=100, h=100, text="A")],
                                        width=120, height=120)])
        proc = run(str(src), str(self.tmp / "f.png"), "--shapes", "1", "--dpi", "600",
                   "--json-errors")
        self.assertEqual((proc.returncode, envelope(proc)["type"]), (1, "BadInput"))
        self.assertFalse((self.tmp / "f.png").exists())

    def test_usage_errors_exit_2(self):
        src = self.drawing_file()
        for extra in (["--dpi", "5"], ["--dpi", "601"], ["--margin", "-1"], ["--margin", "101"],
                      ["--page", "0"], ["--soffice-timeout", "0"], ["--shapes", ","]):
            with self.subTest(extra=extra):
                args = [str(src), str(self.tmp / "f.png"), "--shapes", "1", *extra]
                self.assertEqual(run(*args).returncode, 2)

    def test_cfb_input_exits_3(self):
        src = self.tmp / "old.vsd"
        src.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 504)
        proc = run(str(src), str(self.tmp / "f.png"), "--shapes", "1", "--json-errors")
        self.assertEqual((proc.returncode, envelope(proc)["type"]), (3, "LegacyOrProtectedFile"))

    def test_missing_tool_exits_1_with_an_install_hint(self):
        """AC-35, R8.15: soffice, then pdfinfo, then pdftoppm, each missing in turn."""
        src = self.drawing_file()
        empty = self.tmp / "empty"
        empty.mkdir()
        poppler = (b"brew install poppler", b"apt install poppler-utils")
        for stop, hints in (("soffice", (b"brew install --cask libreoffice",
                                         b"apt install libreoffice")),
                            ("pdfinfo", poppler), ("pdftoppm", poppler)):
            with self.subTest(tool=stop):
                proc = run_without_tools(empty, stop, str(src), str(self.tmp / "f.png"),
                                         "--shapes", "1", "--json-errors")
                self.assertEqual(proc.returncode, 1, proc.stderr)
                env = envelope(proc)
                self.assertEqual(env["type"], "ToolMissing")
                self.assertIn(stop, env["error"])
                for hint in hints:
                    self.assertIn(hint, proc.stderr)
                self.assertFalse((self.tmp / "f.png").exists())


@unittest.skipUnless(HAVE_RENDERER and HAVE_PIL, "LibreOffice, Poppler or Pillow is missing")
class Rendering(TempDirCase):
    """AC-21, AC-22, AC-24: the picture, not only the crop arithmetic."""

    def pixels(self, png: Path, rgb: tuple[int, int, int], tol: int = 40):
        from PIL import Image
        with Image.open(png) as im:
            im = im.convert("RGB")
            w, h = im.size
            data = im.load()
            hits = [(x, y) for y in range(h) for x in range(w)
                    if all(abs(c - t) <= tol for c, t in zip(data[x, y], rgb))]
        return hits, (w, h)

    def test_fill_lands_in_the_computed_box_on_a_scaled_page(self):
        """1:10 page: drawing box (30..50, 25..35) in → paper (3..5, 2.5..3.5) in."""
        page = b.Page("P", [b.shape(7, x=40, y=30, w=20, h=10, text="A", fill="#00c000")],
                      width=110, height=85, page_scale=1, drawing_scale=10)
        src = b.build(self.tmp / "scaled.vsdx", [page])
        out = self.tmp / "frag.png"
        proc = run(str(src), str(out), "--shapes", "7", "--dpi", "50", "--no-outline")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        hits, size = self.pixels(out, (0, 192, 0))
        self.assertEqual(size, (150, 100))
        xs, ys = [x for x, _ in hits], [y for _, y in hits]
        self.assertGreaterEqual(min(xs), 25 - 2)
        self.assertLessEqual(max(xs), 124 + 2)
        self.assertGreaterEqual(min(ys), 25 - 2)
        self.assertLessEqual(max(ys), 74 + 2)
        self.assertGreater(len(hits), 0.9 * 100 * 50)

    def test_page_n_alone_without_its_background(self):
        """AC-22, R8.4: pages foreground, background, foreground; page 1 uses the background.

        The background box lies inside the crop of page 1, above its own box: a copy that kept
        the background would show it.
        """
        red, green, blue = (224, 0, 0), (0, 192, 0), (0, 0, 224)
        pages = [b.Page("One", [b.shape(1, x=3, y=3, w=2, h=1, text="A", fill="#e00000")],
                        back_page=1),
                 b.Page("Back", [b.shape(1, x=3, y=4.2, w=2, h=0.4, text="B", fill="#00c000")],
                        background=True),
                 b.Page("Three", [b.shape(1, x=3, y=3, w=2, h=1, text="C", fill="#0000e0")])]
        src = b.build(self.tmp / "pages.vsdx", pages)
        for page, want in (("1", red), ("3", blue)):
            with self.subTest(page=page):
                out = self.tmp / f"p{page}.png"
                proc = run(str(src), str(out), "--shapes", "1", "--page", page, "--dpi", "40",
                           "--margin", "1", "--no-outline")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertGreater(len(self.pixels(out, want)[0]), 1000)
                for other in {red, green, blue} - {want}:
                    self.assertEqual(self.pixels(out, other)[0], [], other)
        proc = run(str(src), str(self.tmp / "p2.png"), "--shapes", "1", "--page", "2")
        self.assertEqual(proc.returncode, 1)

    def test_closed_stdout_keeps_the_png(self):
        """R8.13, D18: the PNG stays; the run exits 1 with OutputWriteFailed."""
        src = b.build(self.tmp / "d.vsdx", [b.Page("P", [b.shape(1, x=2, y=2, text="A")])])
        out = self.tmp / "f.png"
        proc = subprocess.run(["sh", "-c", 'exec "$0" "$@" >&-', sys.executable, str(FRAGMENT),
                               str(src), str(out), "--shapes", "1", "--dpi", "40",
                               "--json-errors"], capture_output=True, timeout=600)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        env = envelope(proc)
        self.assertEqual(env["type"], "OutputWriteFailed")
        self.assertIn("stdout is closed", env["error"])
        self.assertTrue(out.is_file(), "the PNG is gone")
        self.assertEqual(out.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertFalse(Path(str(out) + ".partial").exists())

    def test_fixture_fragment(self):
        out = self.tmp / "cff.png"
        proc = run(str(EXAMPLES / "cff-swimlanes-a.vsdx"), str(out), "--shapes", "43,45",
                   "--dpi", "60")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.decode("utf-8").strip(), str(out))
        self.assertGreater(out.stat().st_size, 1000)
        self.assertFalse(Path(str(out) + ".partial").exists())


if __name__ == "__main__":
    unittest.main()
