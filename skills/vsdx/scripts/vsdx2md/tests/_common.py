"""Shared helpers: build a synthetic package in a temp dir and read it back."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from vsdx2md import diagnostics  # noqa: E402
from vsdx2md.graph import build_drawing  # noqa: E402
from vsdx2md.package import open_drawing  # noqa: E402

from . import _builder as b  # noqa: E402,F401

EXAMPLES = Path(__file__).resolve().parents[3] / "examples"
SHIM = SCRIPTS / "vsdx2md.py"


def read_drawing(path: Path):
    pkg, doc = open_drawing(path)
    try:
        return diagnostics.annotate(build_drawing(pkg, doc))
    finally:
        pkg.close()


class TempDirCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def drawing(self, pages, masters=(), styles="", colors="", name="d.vsdx", themes=(),
                page_cells=""):
        path = b.build(self.tmp / name, pages, masters, styles, colors, themes=themes,
                       page_cells=page_cells)
        return read_drawing(path)

    def page(self, shapes, connects=(), **kw):
        d = self.drawing([b.Page("P", list(shapes), list(connects), **kw)])
        return d.pages[0]


def env_ascii() -> dict:
    env = dict(os.environ)
    env.update({"LC_ALL": "C", "LANG": "C", "PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0"})
    return env


def env_utf8() -> dict:
    env = dict(os.environ)
    env.update({"LC_ALL": "en_US.UTF-8", "PYTHONIOENCODING": "utf-8"})
    env.pop("PYTHONUTF8", None)
    return env
