"""Hostile and large inputs (TASK 032 R1.10-R1.13, R2.4, R3.17, R5.5, AC-19, AC-32, AC-37).

The limits are pinned by literals here; the refusals are proven on inputs that nothing but the
limit under test rejects, and ``zipfile`` is forbidden to open the file where the refusal must
come first. The box index is checked as a superset of every exact predicate its callers apply,
and the whole graph is compared with a brute-force scan on random pages.
"""
from __future__ import annotations

import io
import json
import math
import random
import struct
import subprocess
import sys
import time
import unittest
import zipfile
from unittest import mock

from vsdx2md import cli, graph, package, shapes
from vsdx2md.exceptions import BadInput

from . import _builder as b
from ._common import SHIM, TempDirCase, limit_s, read_drawing

CONTAINER = b.user(msvStructureType="Container")


def _no_zipfile():
    return mock.patch.object(package.zipfile, "ZipFile",
                             side_effect=AssertionError("zipfile opened the file"))


class Limits(unittest.TestCase):
    def test_limits_are_pinned(self):
        self.assertEqual(package.MAX_PART_BYTES, 64 * 1024 * 1024)
        self.assertEqual(package.MAX_TOTAL_BYTES, 256 * 1024 * 1024)
        self.assertEqual(package.MAX_ENTRIES, 10_000)
        self.assertEqual(package.MAX_DIRECTORY_BYTES, 4 * 1024 * 1024)
        self.assertEqual(graph.ATTACH_TOLERANCE, 0.15)


class EndRecord(TempDirCase):
    """R1.11, R1.13: the end record and the size on disk are read before ``zipfile`` runs."""

    def _zip(self) -> bytes:
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(1, text="A")])])
        data = path.read_bytes()
        self.assertEqual(data[-22:-18], b"PK\x05\x06")      # the builder writes no comment
        return data

    def _write(self, data: bytes, name: str = "x.vsdx"):
        path = self.tmp / name
        path.write_bytes(bytes(data))
        return path

    def test_count_over_limit_is_refused_before_zipfile(self):
        data = bytearray(self._zip())
        struct.pack_into("<HH", data, len(data) - 22 + 8, 10_001, 10_001)
        with _no_zipfile(), self.assertRaisesRegex(BadInput, "10001 ZIP entries"):
            read_drawing(self._write(data))

    def test_count_at_limit_passes(self):
        data = bytearray(self._zip())
        struct.pack_into("<HH", data, len(data) - 22 + 8, 10_000, 10_000)
        self.assertEqual(len(read_drawing(self._write(data)).pages), 1)

    def test_directory_over_limit_is_refused_before_zipfile(self):
        data = bytearray(self._zip())
        struct.pack_into("<I", data, len(data) - 22 + 12, 4_194_305)      # 4 MiB + 1
        with _no_zipfile(), self.assertRaisesRegex(BadInput, "central directory exceeds 4 MiB"):
            read_drawing(self._write(data))

    def test_zip64_end_record(self):
        data = self._zip()
        at = len(data) - 22
        size, offset = struct.unpack_from("<II", data, at + 12)
        record = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, 20_000, 20_000,
                             size, offset)
        locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, at, 1)
        end = bytearray(data[at:])
        struct.pack_into("<HH", end, 8, 0xFFFF, 0xFFFF)
        crafted = data[:at] + record + locator + bytes(end)
        self.assertEqual(package.end_record(io.BytesIO(crafted), len(crafted)), (20_000, size))
        with _no_zipfile(), self.assertRaisesRegex(BadInput, "20000 ZIP entries"):
            read_drawing(self._write(crafted))

    def test_end_record_after_a_comment(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a", b"x")
            z.writestr("b", b"y")
            z.comment = b"a comment"
        raw = buf.getvalue()
        self.assertEqual(package.end_record(io.BytesIO(raw), len(raw))[0], 2)

    def test_no_end_record(self):
        for raw in (b"", b"short", b"x" * 100, b"PK\x05\x06" + b"\0" * 10):
            self.assertIsNone(package.end_record(io.BytesIO(raw), len(raw)), raw[:8])

    def test_ten_thousand_and_one_real_entries(self):
        path = self.tmp / "many.vsdx"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
            for i in range(10_001):
                z.writestr(f"e{i}", b"")
        with _no_zipfile(), self.assertRaisesRegex(BadInput, "10001 ZIP entries"):
            read_drawing(path)

    def test_file_over_limit_on_disk_is_refused_before_zipfile(self):
        path = self.tmp / "huge.vsdx"
        with open(path, "wb") as fh:
            fh.write(b"PK\x03\x04")
            fh.truncate(268_435_457)                    # 256 MiB + 1, sparse
        with _no_zipfile(), self.assertRaisesRegex(BadInput, "file exceeds 256 MiB"):
            read_drawing(path)


class BoundedIntegers(TempDirCase):
    """Hostile numbers in IDs, colour indexes and formulas end no run."""

    def test_small_int(self):
        self.assertEqual(shapes.small_int("42"), 42)
        self.assertEqual(shapes.small_int("9" * 18), 10 ** 18 - 1)
        for value in ("²", "٣", "-1", "1.0", "", None, "9" * 19, " 1", "1 "):
            self.assertIsNone(shapes.small_int(value), repr(value))

    def test_shape_ids_sort_numerically(self):
        """IDs are unsigned integers (F1 refuses any other); members sort by number."""
        page = self.page([
            b.shape(1, x=3, y=3, w=5, h=5, text="C", extra=CONTAINER),
            b.shape(9999999999, x=2, y=2, text="a"), b.shape(10, x=3, y=3, text="b"),
            b.shape(2, x=4, y=4, text="c")])
        self.assertEqual(page.containers[0].members, ["2", "10", "9999999999"])

    def test_dependson_with_a_huge_type(self):
        self.assertEqual(dict(graph._dependson("DEPENDSON(" + "4" * 5000 + ",Sheet.1!SheetRef())")),
                         {})
        self.assertEqual(dict(graph._dependson("DEPENDSON(4,Sheet.7!SheetRef())")), {4: ["7"]})

    def test_colour_and_pattern_values(self):
        """R5.5: ``color`` is ``#rrggbb``, ``theme`` or empty; ``pattern`` a number or empty."""
        colors = ('<ColorEntry IX="1000000000" RGB="#123456"/><ColorEntry IX="²" RGB="#654321"/>'
                  '<ColorEntry IX="30" RGB="#ABCDEF"/><ColorEntry IX="31" RGB="red"/>')
        cases = [("1000000000", "#123456"), ("30", "#abcdef"), ("²", ""), ("31", ""),
                 ("#ZZZZZZ", ""), ("#A0B0C0", "#a0b0c0"), ("99", ""), ("2", "#ff0000")]
        lines = [b.line(100 + i, 1, 1 + i, 3, 1 + i, end_arrow=1, cells={"LineColor": value})
                 for i, (value, _) in enumerate(cases)]
        lines.append(b.line(200, 1, 20, 3, 20, end_arrow=1, cells={"LinePattern": "abc"}))
        lines.append(b.line(201, 1, 21, 3, 21, end_arrow=1, cells={"LinePattern": "16"}))
        page = self.drawing([b.Page("P", lines, width=30, height=30)], colors=colors).pages[0]
        got = {lk.id: lk.style for lk in page.links}
        for i, (value, expected) in enumerate(cases):
            self.assertEqual(got[str(100 + i)].color, expected, value)
        self.assertEqual(got["200"].pattern, "")
        self.assertEqual(got["201"].pattern, "16")


class BoxIndexTest(unittest.TestCase):
    """The index returns a superset of the boxes each caller's exact test accepts."""

    @staticmethod
    def _boxes(rng: random.Random) -> list[tuple[float, float, float, float]]:
        out = [(0.0, 0.0, 1.0, 1.0), (1.0, 1.0, 2.0, 2.0), (-1.0, -1.0, 0.0, 0.0),
               (2.0, 2.0, 2.0, 2.0), (0.85, 0.0, 4.0, 0.15), (-0.15, -0.15, 0.85, 0.85)]
        for _ in range(300):
            scale = rng.choice((1.0, 8.0, 1000.0, 1e7))
            x0, y0 = rng.uniform(-scale, scale), rng.uniform(-scale, scale)
            w = rng.choice((0.0, rng.uniform(0, 2), rng.uniform(0, scale)))
            h = rng.choice((0.0, rng.uniform(0, 2), rng.uniform(0, scale)))
            out.append((x0, y0, x0 + w, y0 + h))
        return out

    @staticmethod
    def _points(boxes, margin):
        for x0, y0, x1, y1 in boxes:
            xs = {x0, x1, (x0 + x1) / 2, x0 - margin, x1 + margin}
            ys = {y0, y1, (y0 + y1) / 2, y0 - margin, y1 + margin}
            xs |= {math.nextafter(v, -math.inf) for v in xs} | {math.nextafter(v, math.inf)
                                                               for v in xs}
            ys |= {math.nextafter(v, -math.inf) for v in ys} | {math.nextafter(v, math.inf)
                                                               for v in ys}
            for x in xs:
                for y in ys:
                    yield x, y

    def test_superset_for_attachment(self):
        boxes = self._boxes(random.Random(32))
        index = graph._BoxIndex(boxes, graph.ATTACH_TOLERANCE)
        for x, y in self._points(boxes, graph.ATTACH_TOLERANCE):
            exact = {i for i, bx in enumerate(boxes)
                     if graph._distance(bx, x, y) <= graph.ATTACH_TOLERANCE}
            self.assertLessEqual(exact, set(index.candidates(x, y)), (x, y))

    def test_superset_for_membership(self):
        boxes = self._boxes(random.Random(33))
        index = graph._BoxIndex(boxes, 0.0)
        for x, y in self._points(boxes, 0.0):
            exact = {i for i, c in enumerate(boxes) if c[0] <= x <= c[2] and c[1] <= y <= c[3]}
            self.assertLessEqual(exact, set(index.candidates(x, y)), (x, y))

    def test_superset_for_holders(self):
        rng = random.Random(34)
        boxes = self._boxes(rng)
        index = graph._BoxIndex(boxes, graph.CONTAINS_SLACK)
        inner = list(boxes)
        for x0, y0, x1, y1 in boxes[:100]:
            s = graph.CONTAINS_SLACK
            inner.append((x0 - s, y0 - s, x1 + s, y1 + s))
            inner.append((x0 + (x1 - x0) * 0.3, y0, x1, y0 + (y1 - y0) * 0.2))
        for e in inner:
            exact = {i for i, h in enumerate(boxes) if graph._contains(h, e)}
            self.assertLessEqual(exact, set(index.candidates(e[0], e[1])), e)

    def test_order_and_non_finite_boxes(self):
        nan, inf = math.nan, math.inf
        boxes = [(0, 0, 1, 1), (nan, 0, 1, 1), (0, 0, inf, 1), (0, 0, 2.0 ** 1001, 1), (0, 0, 1, 1)]
        index = graph._BoxIndex(boxes, 0.15)
        self.assertEqual(index.candidates(0.5, 0.5), [0, 1, 2, 3, 4])
        self.assertEqual(index.candidates(nan, 0.5), [1, 2, 3])
        self.assertEqual(index.candidates(inf, inf), [1, 2, 3])


class IndexMatchesScan(TempDirCase):
    """Random pages give the same JSON with the index and with a scan of every box."""

    def _random_page(self, rng: random.Random) -> b.Page:
        shapes_, connects, sid = [], [], 1
        boxes = []
        for _ in range(40):
            w, h = rng.uniform(0.2, 3.0), rng.uniform(0.2, 2.0)
            x, y = rng.uniform(1, 19), rng.uniform(1, 14)
            cont = rng.random() < 0.15
            shapes_.append(b.shape(sid, x=x, y=y, w=w, h=h, text=f"S{sid}",
                                   extra=CONTAINER if cont else ""))
            if not cont:
                boxes.append((sid, x, y, w, h))
            sid += 1
        kids = []
        for _ in range(12):                                 # a split group with nested members
            w, h = rng.uniform(0.2, 2.5), rng.uniform(0.2, 2.0)
            kids.append(b.shape(sid, x=rng.uniform(0.5, 3.5), y=rng.uniform(0.5, 2.5), w=w, h=h,
                                text=f"K{sid}"))
            sid += 1
        group = sid
        shapes_.append(b.shape(group, x=10, y=8, w=4, h=3, type="Group", children=kids))
        sid += 1
        for _ in range(40):                                 # unglued ends near element edges
            _, x, y, w, h = rng.choice(boxes)
            ex = x + rng.choice((-1, 1)) * (w / 2 + rng.uniform(-0.2, 0.2))
            ey = y + rng.uniform(-h / 2, h / 2)
            shapes_.append(b.line(sid, rng.uniform(1, 19), rng.uniform(1, 14), ex, ey,
                                  end_arrow=1))
            sid += 1
        shapes_.append(b.line(sid, 2, 2, 9, 9, end_arrow=1))
        connects.append((sid, "EndX", group - 1))           # glue makes the group split
        return b.Page("P", shapes_, connects, width=20, height=15)

    def test_index_matches_scan(self):
        def scan(index, x, y, budget=None):
            return list(range(index.count))

        for seed in range(6):
            with self.subTest(seed=seed):
                path = b.build(self.tmp / f"r{seed}.vsdx", [self._random_page(random.Random(seed))])
                indexed = cli.render(path, "json")
                with mock.patch.object(graph._BoxIndex, "candidates", scan):
                    scanned = cli.render(path, "json")
                self.assertEqual(indexed, scanned)
                self.assertIn('"how":"position"', indexed)


class Cycles(TempDirCase):
    """AC-32 (R2.4, R3.17): reference cycles of an untrusted package end. Each case converts
    through the command line with exit 0 in under 2 s on the development machine
    (`limit_s`); a loop would hit the 60 s timeout."""

    LIMIT_S = 2.0

    def _convert(self, path) -> dict:
        start = time.perf_counter()
        r = subprocess.run([sys.executable, "-I", str(SHIM), str(path), "--format", "json"],
                           capture_output=True, timeout=60)
        elapsed = time.perf_counter() - start
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(elapsed, limit_s(self.LIMIT_S))
        return json.loads(r.stdout)

    def test_style_chain_a_b_a(self):
        """A → B → A in every category, and a sheet that names itself."""
        styles = ('<StyleSheet ID="3" NameU="A" LineStyle="4" FillStyle="4" TextStyle="4">'
                  + b.cell("LineColor", "#aa0000") + "</StyleSheet>"
                  '<StyleSheet ID="4" NameU="B" LineStyle="3" FillStyle="3" TextStyle="3">'
                  + b.cell("LinePattern", 2) + "</StyleSheet>"
                  '<StyleSheet ID="5" NameU="Self" LineStyle="5" FillStyle="5" TextStyle="5">'
                  "</StyleSheet>")
        chained = b.line(3, 1, 1, 3, 1, end_arrow=1).replace(
            '<Shape ID="3"', '<Shape ID="3" LineStyle="3" FillStyle="4" TextStyle="3"')
        looped = b.line(4, 1, 2, 3, 2, end_arrow=1).replace(
            '<Shape ID="4"', '<Shape ID="4" LineStyle="5" FillStyle="5" TextStyle="5"')
        doc = self._convert(b.build(self.tmp / "styles.vsdx",
                                    [b.Page("P", [chained, looped])], styles=styles))
        style = {lk["id"]: lk["style"] for lk in doc["pages"][0]["links"]}
        self.assertEqual((style["3"]["color"], style["3"]["pattern"]), ("#aa0000", "2"))
        self.assertIn("4", style)

    def test_containers_that_list_each_other(self):
        """Two containers that contain each other (DEPENDSON 1), two that are each other's
        member (DEPENDSON 4). A container is no member, so each lists no element."""
        def box(sid, x, other, kind):
            return b.shape(sid, x=x, y=5, w=4, h=4, text=f"C{sid}", extra=CONTAINER,
                           cells={"Relationships": (
                               "0", f"DEPENDSON({kind},Sheet.{other}!SheetRef())")})
        shapes_ = [box(10, 5, 11, 1), box(11, 5, 10, 1), box(20, 15, 21, 4), box(21, 15, 20, 4),
                   b.shape(1, x=5, y=5, text="a"), b.shape(2, x=15, y=5, text="b")]
        doc = self._convert(b.build(self.tmp / "mutual.vsdx",
                                    [b.Page("P", shapes_, width=20, height=10)]))
        page = doc["pages"][0]
        # 20 and 21 only say which container holds them (type 4): they list no members, so
        # each holds the element whose centre lies inside it (R3.18, review F7).
        self.assertEqual({c["id"]: c["members"] for c in page["containers"]},
                         {"10": [], "11": [], "20": ["2"], "21": ["2"]})
        self.assertEqual(sorted(e["id"] for e in page["elements"]), ["1", "2"])


class LargeLayouts(TempDirCase):
    """AC-37: each synthetic page converts in under 2 s on the development machine; `limit_s`
    scales the limit to a slower one.

    The sizes make a quadratic regression visible: the scans these pages replaced took 2.3 s
    and 2.7 s at half the size. A pairwise scan planted in `_BoxIndex.candidates` takes 10.1 s,
    12.3 s and 2.5 s on these pages; the fixed code 0.34 s, 0.22 s and 0.49 s (measured
    2026-12-09 on the development machine).
    """

    LIMIT_S = 2.0

    def _convert(self, page: b.Page) -> float:
        path = b.build(self.tmp / "big.vsdx", [page])
        start = time.perf_counter()
        cli.render(path, "md")
        elapsed = time.perf_counter() - start
        print(f"\n    {self.id().rsplit('.', 1)[-1]}: {elapsed:.2f} s, limit "
              f"{limit_s(self.LIMIT_S):.1f} s", end="", flush=True)
        return elapsed

    def test_8000_elements_with_8000_unglued_ends(self):
        shapes_, side = [], 90
        for i in range(8000):
            shapes_.append(b.shape(i + 1, x=1 + (i % side) * 2.0, y=1 + (i // side) * 1.0,
                                   text=f"S{i}"))
        for j in range(4000):                     # each link ends 0.05 in short of two boxes
            i = 2 * j
            x, y = 1 + (i % side) * 2.0, 1 + (i // side) * 1.0
            shapes_.append(b.line(10_000 + j, x + 0.55, y, x + 1.45, y, end_arrow=1))
        elapsed = self._convert(b.Page("P", shapes_, width=2 * side + 2, height=92))
        self.assertLess(elapsed, limit_s(self.LIMIT_S))

    def test_split_group_of_8000_members(self):
        kids = []
        for i in range(4000):                     # 4000 pairs: a box with a smaller box inside
            x, y = 1 + (i % 64) * 1.5, 1 + (i // 64) * 1.0
            kids.append(b.shape(10 + 2 * i, x=x, y=y, w=1.2, h=0.8, text=f"O{i}"))
            kids.append(b.shape(11 + 2 * i, x=x, y=y, w=0.5, h=0.3, text=f"I{i}"))
        group = b.shape(1, x=50, y=35, w=100, h=70, type="Group", children=kids)
        link = b.line(5, -3, -3, -1, -1, end_arrow=1)
        elapsed = self._convert(b.Page("P", [group, link], [(5, "EndX", 10)], width=110,
                                       height=80))
        self.assertLess(elapsed, limit_s(self.LIMIT_S))

    def test_8000_containers_without_references(self):
        shapes_, side = [], 90
        for i in range(8000):
            x, y = 1 + (i % side) * 2.0, 1 + (i // side) * 1.0
            shapes_.append(b.shape(100_000 + i, x=x, y=y, w=1.9, h=0.9, text=f"C{i}",
                                   extra=CONTAINER))
            shapes_.append(b.shape(200_000 + i, x=x, y=y, w=0.5, h=0.3, text=f"E{i}"))
        elapsed = self._convert(b.Page("P", shapes_, width=2 * side + 2, height=92))
        self.assertLess(elapsed, limit_s(self.LIMIT_S))


if __name__ == "__main__":
    unittest.main()
