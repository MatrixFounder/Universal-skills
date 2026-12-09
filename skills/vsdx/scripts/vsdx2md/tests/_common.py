"""Shared helpers: build a synthetic package in a temp dir and read it back."""
from __future__ import annotations

import functools
import os
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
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


# --- time limits ------------------------------------------------------------------------
# Every time limit in this suite is stated in seconds on the development machine, as the TASK
# states AC-20 and AC-37. A runner that is N times slower gets N times the limit. A fixed limit
# failed on CI (PR #2, run 2: a 6.0 s limit, about 6 s on the runner) and on the development
# machine's efficiency cores (12.6 s against 6.0 s), with the code correct.
#
# N comes from a reference task that uses the standard library only: XML parsing and the
# Python work of a conversion. A regression in vsdx2md therefore cannot raise its own limit.
# Measured 2026-12-09, least of 7 runs: 38.6 to 42.7 ms on the development machine's performance
# cores (Python 3.14); 184 to 265 ms on its efficiency cores, where the suite's timed tests run
# 4.6 to 6.9 times slower.
REFERENCE_S = 0.040


@functools.cache
def _reference_xml() -> bytes:
    return ("<Shapes>" + "".join(
        f'<Shape ID="{i}" NameU="Box.{i % 97}" PinX="{(i * 7) % 300 + 0.5}" '
        f'PinY="{(i * 13) % 200 + 0.25}"><Cell N="Width" V="{1 + i % 5}"/>'
        f'<Text>S{i}</Text></Shape>'
        for i in range(20000)) + "</Shapes>").encode("utf-8")


def _reference_run(xml: bytes) -> float:
    start = time.perf_counter()
    root = ET.fromstring(xml)
    boxes = []
    for shape in root.iter("Shape"):
        width = next((float(c.get("V")) for c in shape.iter("Cell") if c.get("N") == "Width"),
                     1.0)
        boxes.append((float(shape.get("PinX")), float(shape.get("PinY")), width,
                      shape.get("NameU") or "", (shape.findtext("Text") or "").strip()))
    boxes.sort()
    cells: dict[tuple[int, int], list[int]] = {}
    for i, (x, y, *_rest) in enumerate(boxes):
        cells.setdefault((int(x // 4), int(y // 4)), []).append(i)
    return time.perf_counter() - start


@functools.cache
def slow_factor() -> float:
    """How many times slower this machine runs the reference task; never below 1."""
    xml = _reference_xml()
    return max(1.0, min(_reference_run(xml) for _ in range(5)) / REFERENCE_S)


def limit_s(seconds: float) -> float:
    """A time limit stated for the development machine, scaled to this one."""
    return seconds * slow_factor()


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
