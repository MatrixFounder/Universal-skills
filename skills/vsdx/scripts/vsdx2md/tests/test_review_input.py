"""Regression tests for the adversarial review of TASK 032: the input boundary and work limits.

Each class names the review finding it closes. Hostile inputs are fixed by literals; a limit is
pinned by its own assertion and proved by moving the limit, not the input.
"""
from __future__ import annotations

import io
import json
import struct
import subprocess
import sys
import time
import unittest
import zipfile
from unittest import mock

from vsdx2md import cli, graph, limits, package, shapes
from vsdx2md.exceptions import BadInput

from . import _builder as b
from ._common import SHIM, TempDirCase, limit_s, read_drawing

CONTAINER = b.user(msvStructureType="Container")


def _quick(test: unittest.TestCase, fn, seconds: float = 2.0):
    """Run ``fn`` in under ``seconds`` on the development machine (`limit_s` scales it)."""
    start = time.perf_counter()
    out = fn()
    took = time.perf_counter() - start
    test.assertLess(took, limit_s(seconds), f"took {took:.2f} s")
    return out


class LimitsPinned(unittest.TestCase):
    def test_work_limits_are_pinned(self):
        self.assertEqual(package.MAX_PART_ELEMENTS, 2_000_000)
        self.assertEqual(package.MAX_ELEMENTS, 4_000_000)
        self.assertEqual(package.MAX_DEPTH, 200)
        self.assertEqual(limits.MAX_PAGES, 1_000)
        self.assertEqual(limits.MAX_SHAPES, 100_000)
        self.assertEqual(limits.MAX_TEXT_CHARS, 4_096)
        self.assertEqual(limits.MAX_VALUE_CHARS, 1_024)
        self.assertEqual(limits.MAX_DATA_ROWS, 100)
        self.assertEqual(limits.MAX_TOTAL_TEXT, 32 * 1024 * 1024)
        self.assertEqual(limits.MAX_STYLE_DEPTH, 64)
        self.assertEqual(limits.MAX_WORK, 5_000_000)
        self.assertEqual(limits.MAX_MEMBERSHIPS, 200_000)
        self.assertEqual(limits.MAX_COORDINATE, 1e9)


class CompressionMethods(TempDirCase):
    """S-01: bzip2, LZMA and zstd entries inflate without bound inside ``zipfile``."""

    def _files(self):
        return b.parts([b.Page("P", [b.shape(1, text="A")])])

    def test_bzip2_entry_is_refused_before_reading(self):
        path = self.tmp / "bz.vsdx"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in self._files().items():
                z.writestr(name, data.encode("utf-8"))
            z.writestr("docProps/app.xml", b"<a/>" * 1000, compress_type=zipfile.ZIP_BZIP2)
        with mock.patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("read")), \
                self.assertRaisesRegex(BadInput, "compression method"):
            package.Package(path)

    def test_encrypted_entry_is_refused(self):
        path = b.build(self.tmp / "enc.vsdx", [b.Page("P", [b.shape(1, text="A")])])
        data = bytearray(path.read_bytes())
        at = data.find(b"PK\x01\x02")                       # first central directory header
        struct.pack_into("<H", data, at + 8, struct.unpack_from("<H", data, at + 8)[0] | 1)
        path.write_bytes(bytes(data))
        with self.assertRaisesRegex(BadInput, "encrypt"):
            package.Package(path)

    def test_stored_and_deflated_pass(self):
        path = self.tmp / "ok.vsdx"
        with zipfile.ZipFile(path, "w") as z:
            for i, (name, data) in enumerate(self._files().items()):
                z.writestr(name, data.encode("utf-8"),
                           compress_type=zipfile.ZIP_STORED if i % 2 else zipfile.ZIP_DEFLATED)
        self.assertEqual(len(read_drawing(path).pages), 1)


class Zip64AtTheLocatorOffset(TempDirCase):
    """S-07: zipfile after gh-139700 reads the ZIP64 record at the locator's offset."""

    def test_record_at_reloff_is_counted(self):
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(1, text="A")])])
        data = path.read_bytes()
        at = len(data) - 22
        size, offset = struct.unpack_from("<II", data, at + 12)
        record = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, 20_000, 20_000,
                             47 * 20_000, offset)
        padding = b"\0" * 10                     # the record is NOT right before the locator
        locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, at, 1)
        crafted = data[:at] + record + padding + locator + data[at:]   # classic record: 1 entry
        self.assertEqual(package.end_record(io.BytesIO(crafted), len(crafted)),
                         (20_000, 47 * 20_000))


class DeclaredSizeBoundsTheRead(TempDirCase):
    """S-15: a part is inflated up to its declared size + 1, not up to 64 MiB."""

    def test_read_asks_for_the_declared_size(self):
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(1, text="A")])])
        asked: list[int] = []
        real = zipfile.ZipExtFile.read

        def spy(self_, n=-1):
            asked.append(n)
            return real(self_, n)

        with package.Package(path) as pkg, mock.patch.object(zipfile.ZipExtFile, "read", spy):
            data = pkg.read("visio/document.xml")
        self.assertEqual(asked, [len(data) + 1])


class DuplicateEntries(TempDirCase):
    """S-21: Python and LibreOffice could read different entries of the same name."""

    def test_duplicate_names_are_refused(self):
        files = b.parts([b.Page("P", [b.shape(1, text="A")])])
        for dup in ("visio/pages/page1.xml", "VISIO/Pages/Page1.xml"):
            path = self.tmp / "dup.vsdx"
            with zipfile.ZipFile(path, "w") as z, mock.patch("warnings.warn"):
                for name, data in files.items():
                    z.writestr(name, data.encode("utf-8"))
                z.writestr(dup, files["visio/pages/page1.xml"].encode("utf-8"))
            with self.assertRaisesRegex(BadInput, "duplicate"):
                package.Package(path)


class OneOpen(TempDirCase):
    """S-32: the file checked is the file read: zipfile gets the open handle, not the path."""

    def test_zipfile_gets_a_file_object(self):
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(1, text="A")])])
        real = zipfile.ZipFile
        seen = []

        def spy(file, *a, **kw):
            seen.append(file)
            return real(file, *a, **kw)

        with mock.patch.object(package.zipfile, "ZipFile", spy):
            package.Package(path).close()
        self.assertTrue(seen and hasattr(seen[0], "read"), seen)


class XmlEncodings(TempDirCase):
    """F16: an encoding expat cannot use is bad input, not an internal error."""

    def test_unusable_encodings(self):
        for enc in ("shift_jis", "x-unknown"):
            files = b.parts([b.Page("P", [b.shape(1, text="A")])])
            files["visio/pages/page1.xml"] = files["visio/pages/page1.xml"].replace(
                'encoding="UTF-8"', f'encoding="{enc}"')
            path = b.write(self.tmp / f"{enc}.vsdx", files)
            with self.assertRaises(BadInput, msg=enc):
                read_drawing(path)


class OpenDrawingCloses(TempDirCase):
    """F28: ``open_drawing`` closes the ZIP when the root relationships are broken."""

    def test_close_on_failure(self):
        files = b.parts([b.Page("P", [b.shape(1, text="A")])])
        files["_rels/.rels"] = "<Relationships"
        path = b.write(self.tmp / "x.vsdx", files)
        closed = []
        real = package.Package.close
        with mock.patch.object(package.Package, "close",
                               lambda self_: (closed.append(1), real(self_))):
            with self.assertRaises(BadInput):
                package.open_drawing(path)
        self.assertEqual(closed, [1])


class RelationshipTargets(TempDirCase):
    """F36: targets are percent-decoded and matched without regard to ASCII case."""

    def test_encoded_and_case_variant_targets(self):
        for target in ("page%31.xml", "PAGE1.XML", "Page%31.Xml"):
            files = b.parts([b.Page("P", [b.shape(1, text="A")])])
            files["visio/pages/_rels/pages.xml.rels"] = files[
                "visio/pages/_rels/pages.xml.rels"].replace('Target="page1.xml"',
                                                            f'Target="{target}"')
            path = b.write(self.tmp / "x.vsdx", files)
            page = read_drawing(path).pages[0]
            self.assertEqual([e.id for e in page.elements], ["1"], target)


class ElementAndDepthLimits(TempDirCase):
    """PERF-01, PERF-12, F38, S-17: parsed elements and nesting are counted while parsing."""

    def test_part_element_limit(self):
        page = b.Page("P", [b.shape(i, text="A") for i in range(1, 51)])
        path = b.build(self.tmp / "x.vsdx", [page])
        with mock.patch.object(package, "MAX_PART_ELEMENTS", 100), \
                self.assertRaisesRegex(BadInput, "XML elements"):
            read_drawing(path)
        with mock.patch.object(package, "MAX_PART_ELEMENTS", 100_000):
            self.assertEqual(len(read_drawing(path).pages[0].elements), 50)

    def test_package_element_limit(self):
        page = b.Page("P", [b.shape(i, text="A") for i in range(1, 51)])
        path = b.build(self.tmp / "x.vsdx", [page])
        with mock.patch.object(package, "MAX_ELEMENTS", 300), \
                self.assertRaisesRegex(BadInput, "XML elements"):
            read_drawing(path)

    def test_depth_limit(self):
        node = b.shape(1, text="leaf")
        for i in range(2, 12):
            node = b.shape(i, type="Group", children=[node])
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [node])])
        with mock.patch.object(package, "MAX_DEPTH", 20), \
                self.assertRaisesRegex(BadInput, "nested deeper"):
            read_drawing(path)
        with mock.patch.object(package, "MAX_DEPTH", 200):
            self.assertEqual(len(read_drawing(path).pages[0].elements), 1)

    def test_deep_groups_are_bad_input_not_a_crash(self):
        node = b.shape(1, text="leaf")
        for i in range(2, 600):
            node = b.shape(i, type="Group", children=[node])
        path = b.build(self.tmp / "deep.vsdx", [b.Page("P", [node])])
        with self.assertRaisesRegex(BadInput, "nested deeper"):
            read_drawing(path)


class ShapeAndPageLimits(TempDirCase):
    def test_shape_limit(self):
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(i, text="A")
                                                           for i in range(1, 51)])])
        with mock.patch.object(limits, "MAX_SHAPES", 49), self.assertRaisesRegex(BadInput,
                                                                              "shapes"):
            read_drawing(path)
        with mock.patch.object(limits, "MAX_SHAPES", 50):
            self.assertEqual(len(read_drawing(path).pages[0].elements), 50)

    def test_page_limit(self):
        path = b.build(self.tmp / "x.vsdx", [b.Page(f"P{i}", [b.shape(1, text="A")])
                                             for i in range(3)])
        with mock.patch.object(limits, "MAX_PAGES", 2), self.assertRaisesRegex(BadInput,
                                                                            "pages"):
            read_drawing(path)

    def test_page_part_used_twice(self):
        """PERF-02: two page entries that point at one part would build it twice."""
        files = b.parts([b.Page("A", [b.shape(1, text="A")]), b.Page("B", [b.shape(1, text="B")])])
        files["visio/pages/_rels/pages.xml.rels"] = files[
            "visio/pages/_rels/pages.xml.rels"].replace('Target="page2.xml"', 'Target="page1.xml"')
        with self.assertRaisesRegex(BadInput, "two pages"):
            read_drawing(b.write(self.tmp / "x.vsdx", files))


class InheritanceMultipliers(TempDirCase):
    """S-02, S-03, PERF-03..09, PERF-13: content stated once must not be paid per use."""

    def test_nested_split_groups_text(self):
        """S-02: every level re-joined its members' joined text: 2^depth."""
        node = b.shape(100, text="A", w=1, h=1)
        node = b.shape(99, type="Group", children=[node, b.shape(101, w=1, h=1)],
                       w=0, h=0, extra=b.props(("P", "P", "x")))
        for i in range(98, 58, -1):
            node = b.shape(i, type="Group", children=[node], w=0, h=0,
                           extra=b.props(("P", "P", "x")))
        connector = b.line(200, 5, 5, 6, 6)
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [node, connector],
                                                    [(200, "BeginX", 101)])])
        out = _quick(self, lambda: cli.render(path, "md"))
        self.assertLess(len(out), 50_000)

    def test_master_text_is_cut(self):
        """S-03 / PERF-09: a 1 MiB master text repeated by 2000 instances."""
        text = ("lorem ipsum " * 8 + "\n") * 10_000
        mst = b.Master(1, "M", [b.shape(1, x=0.5, y=0.25, text=text)])
        inst = [b.shape(i + 1, master=1, x=1 + (i % 50) * 2, y=1 + i // 50) for i in range(2000)]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", inst, width=101, height=41)],
                       masters=[mst])
        page = _quick(self, lambda: read_drawing(path), 6.0).pages[0]
        for e in page.elements:
            self.assertLessEqual(len(e.text), limits.MAX_TEXT_CHARS + 64)
            self.assertTrue(e.text.endswith("characters]"), e.text[-80:])

    def test_text_budget(self):
        text = "x" * 3000
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(i, text=text)
                                                           for i in range(1, 21)])])
        with mock.patch.object(limits, "MAX_TOTAL_TEXT", 30_000), \
                self.assertRaisesRegex(BadInput, "text"):
            read_drawing(path)

    def test_data_rows_and_values_are_cut(self):
        rows = [(f"L{i}", f"N{i}", "v" * 5000) for i in range(300)]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(1, text="A",
                                                                  extra=b.props(*rows))])])
        e = read_drawing(path).pages[0].elements[0]
        self.assertEqual(len(e.data), limits.MAX_DATA_ROWS + 1)
        self.assertIn("200 more", e.data[-1].value)
        self.assertLessEqual(max(len(f.value) for f in e.data), limits.MAX_VALUE_CHARS + 64)

    def test_fields_are_merged_once(self):
        """PERF-03: one ``<fld>`` re-merged the whole Field section."""
        n = 4000
        txt = "<Text>" + '<fld IX="0"/>' * n + "</Text>"
        fs = b.section("Field", [(f"#{i}", {"Value": "v"}) for i in range(n)])
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(1, raw_text=txt, extra=fs)])])
        _quick(self, lambda: read_drawing(path))

    def test_master_user_rows(self):
        """PERF-07: a 10 000-row User section merged per call per instance."""
        u = b.section("User", [(f"r{i}", {"Value": i}) for i in range(10_000)])
        mst = b.Master(1, "M", [b.shape(1, x=0.5, y=0.25, text="A", extra=u)])
        inst = [b.shape(i + 1, master=1, x=1 + (i % 50) * 2, y=1 + i // 50) for i in range(2000)]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", inst, width=101, height=41)],
                       masters=[mst])
        _quick(self, lambda: read_drawing(path), 3.0)

    def test_long_style_chain(self):
        """PERF-08 / S-06: an acyclic chain of 10 000 style sheets."""
        st = "".join(f'<StyleSheet ID="{i}" LineStyle="{i + 1}" FillStyle="{i + 1}" '
                     f'TextStyle="{i + 1}"/>' for i in range(1, 10_001))
        shp = [b.shape(i + 1, x=1 + (i % 50) * 2, y=1 + i // 50, text="A",
                       attrs={"LineStyle": 1, "FillStyle": 1, "TextStyle": 1})
               for i in range(2000)]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", shp, width=101, height=41)], styles=st)
        _quick(self, lambda: read_drawing(path))

    def test_shared_master_part(self):
        """PERF-04: masters that share one part index it once."""
        mst = b.Master(1, "M", [b.shape(k + 1, x=0.5, y=0.25) for k in range(2000)])
        files = b.parts([b.Page("P", [b.shape(1, master=1, x=1, y=1, text="A")])],
                        masters=[mst])
        x = files["visio/masters/masters.xml"]
        e = x[x.index("<Master "):x.index("</Master>") + 9]
        files["visio/masters/masters.xml"] = x.replace(
            e, "".join(e.replace('ID="1"', f'ID="{k}"', 1) for k in range(1, 1001)))
        _quick(self, lambda: read_drawing(b.write(self.tmp / "x.vsdx", files)))

    def test_theme_relationships_to_one_part(self):
        """PERF-05: 5000 relationships to the same theme part read it once."""
        th = b.theme(1, connector=[(0, 1, 1)] * 1000)
        files = b.parts([b.Page("P", [b.shape(1, text="A")])], themes=[th])
        r = files["visio/_rels/document.xml.rels"]
        i = r.index('<Relationship Id="rIdT1"')
        e = r[i:r.index("/>", i) + 2]
        files["visio/_rels/document.xml.rels"] = r.replace(
            e, "".join(e.replace("rIdT1", f"rIdT{k}") for k in range(5000)))
        _quick(self, lambda: read_drawing(b.write(self.tmp / "x.vsdx", files)))

    def test_relationship_lookup_by_id(self):
        """PERF-06: ``rel_target`` scanned every relationship per lookup."""
        files = b.parts([b.Page("P", [b.shape(1, text="A")])])
        n = 1000
        files["visio/pages/pages.xml"] = files["visio/pages/pages.xml"].replace(
            "</Pages>", "".join(f'<Page ID="{k + 10}" Name="p"><Rel r:id="x{k}"/></Page>'
                                for k in range(n - 1)) + "</Pages>")
        files["visio/pages/_rels/pages.xml.rels"] = files[
            "visio/pages/_rels/pages.xml.rels"].replace(
            "</Relationships>", "".join(f'<Relationship Id="y{k}" Type="t" Target="none.xml"/>'
                                        for k in range(100_000)) + "</Relationships>")
        _quick(self, lambda: read_drawing(b.write(self.tmp / "x.vsdx", files)))

    def test_dependson_terms_are_read_once(self):
        """PERF-13: a 2000-term Relationships formula inherited by 2000 instances."""
        k = 2000
        formula = "DEPENDSON(4," + ",".join(f"Sheet.{j}!SheetRef()" for j in range(1, k + 1)) + ")"
        mst = b.Master(1, "M", [b.shape(1, x=0.5, y=0.25, text="E",
                                        cells={"Relationships": ("0", formula)})])
        shp = [b.shape(j, x=500, y=500, w=1, h=1, text="C", extra=CONTAINER)
               for j in range(1, k + 1)]
        shp += [b.shape(100_000 + i, master=1, x=1 + (i % 50) * 2, y=1 + i // 50)
                for i in range(k)]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", shp, width=1001, height=1001)],
                       masters=[mst])
        try:
            _quick(self, lambda: read_drawing(path), 6.0)
        except BadInput as exc:                       # refusing is also bounded
            self.assertRegex(str(exc), "limit")


class WorkBudget(TempDirCase):
    """PERF-10, PERF-11, PERF-15: layouts that defeat the box index end in bounded work.

    A layout that hits a limit is checked by the limit it hits, not by the clock: that outcome
    is the same on every machine.
    """

    def _bounded(self, path, seconds: float = 6.0):
        start = time.perf_counter()
        try:
            read_drawing(path)
        except BadInput as exc:
            self.assertRegex(str(exc), "limit")
        self.assertLess(time.perf_counter() - start, limit_s(seconds))

    def _limit_hit(self, path) -> str:
        with self.assertRaises(BadInput) as caught:
            read_drawing(path)
        return caught.exception.details.get("limit", "")

    def test_stacked_boxes_and_lines(self):
        """PERF-10: each of 8000 line ends finds all 8000 stacked boxes, 64 million candidates.

        They are charged to the work budget, so the read stops with the work limit. A budget
        of 500 000 steps keeps the test short on a slow runner: the full 5 000 000 took 1.9 s
        on the development machine and 8.8 s on its efficiency cores (2026-12-09). Without the
        charge the read would finish, and this test would fail on any machine.
        """
        shp = [b.shape(i + 1, x=5, y=5, w=1, h=1, text="S") for i in range(8000)]
        shp += [b.line(10_000 + j, 5, 5, 5.1, 5.1, end_arrow=1) for j in range(4000)]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", shp)])
        with mock.patch.object(limits, "MAX_WORK", 500_000):
            self.assertEqual(self._limit_hit(path), "MAX_WORK")

    def test_stacked_containers(self):
        """PERF-11: 2000 stacked containers over 2000 elements would make 4 million
        memberships; the read stops at the membership limit."""
        n = 2000
        shp = [b.shape(100_000 + i, x=5, y=5, w=4, h=4, text="C", extra=CONTAINER)
               for i in range(n)]
        shp += [b.shape(200_000 + i, x=5, y=5, w=0.5, h=0.3, text="E") for i in range(n)]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", shp)])
        self.assertEqual(self._limit_hit(path), "MAX_MEMBERSHIPS")

    def test_budget_is_spent(self):
        shp = [b.shape(i + 1, x=5, y=5, w=1, h=1, text="S") for i in range(200)]
        shp += [b.line(10_000 + j, 5, 5, 5.1, 5.1, end_arrow=1) for j in range(200)]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", shp)])
        with mock.patch.object(limits, "MAX_WORK", 1000), \
                self.assertRaisesRegex(BadInput, "work limit"):
            read_drawing(path)
        with mock.patch.object(limits, "MAX_WORK", 10_000_000):
            self.assertEqual(len(read_drawing(path).pages[0].links), 200)

    def test_broom_of_nested_groups(self):
        """PERF-15: a chain of 90 nested groups over 8000 leaves."""
        node = b.shape(400, x=100, y=50, w=200, h=100, type="Group",
                       children=[b.shape(1000 + i, x=1 + (i % 50) * 2, y=1 + i // 50, text="L")
                                 for i in range(8000)])
        for d in range(1, 90):
            node = b.shape(400 - d, x=100, y=50, w=200, h=100, type="Group", children=[node])
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [node, b.line(9, -3, -3, -1, -1,
                                                                       end_arrow=1)],
                                                    [(9, "EndX", 8999)], width=220,
                                                    height=120)])
        self._bounded(path)


class Geometry(TempDirCase):
    """PERF-10 (b), S-05, F2, S-18: huge values stay finite; JSON never holds NaN."""

    def _strict(self, text: str) -> dict:
        def bad(c):
            raise ValueError(c)
        return json.loads(text, parse_constant=bad)

    def test_huge_line_weight_and_scales(self):
        shp = [b.shape(1, text="A"), b.shape(2, x=4, text="B"),
               b.line(3, 1, 1, 4, 1, end_arrow=1, cells={"LineWeight": "1e307"})]
        page = b.Page("P", shp, [(3, "BeginX", 1), (3, "EndX", 2)], page_scale=1e200,
                      drawing_scale=1e-200)
        path = b.build(self.tmp / "x.vsdx", [page])
        d = self._strict(cli.render(path, "json"))
        self.assertIsNotNone(d["pages"][0]["links"][0]["style"]["weight_pt"])
        self.assertNotIn("inf", cli.render(path, "md"))

    def test_huge_coordinates(self):
        shp = [b.shape(1, text="A", cells={"PinX": "1.7e308", "Width": "1e308"}),
               b.shape(2, x=4, text="B")]
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", shp)])
        self._strict(_quick(self, lambda: cli.render(path, "json")))


class ShapeIds(TempDirCase):
    """F1: a repeated or missing shape ID per page is bad input; the owner walk ends."""

    def _run(self, path):
        return subprocess.run([sys.executable, "-I", str(SHIM), str(path), "-", "--json-errors"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60)

    def test_ancestor_and_descendant_share_an_id(self):
        node = b.shape(5, type="Group", children=[b.shape(5, type="Foreign")])
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [node])])
        r = self._run(path)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(r.stderr)["type"], "BadInput")

    def test_top_level_duplicate(self):
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(5, text="box"),
                                                         b.line(5, 0, 0, 1, 1)])])
        with self.assertRaisesRegex(BadInput, "twice"):
            read_drawing(path)

    def test_missing_and_non_numeric_ids(self):
        for raw in ('<Shape><Cell N="PinX" V="1"/></Shape>', '<Shape ID="²"/>',
                    '<Shape ID="1|2"/>', '<Shape ID="' + "9" * 5000 + '"/>'):
            files = b.parts([b.Page("P", [b.shape(1, text="A")])])
            files["visio/pages/page1.xml"] = files["visio/pages/page1.xml"].replace(
                "</Shapes>", raw + "</Shapes>")
            with self.assertRaisesRegex(BadInput, "shape ID", msg=raw[:30]):
                read_drawing(b.write(self.tmp / "x.vsdx", files))

    def test_owner_walk_is_bounded(self):
        builder = graph.PageBuilder.__new__(graph.PageBuilder)
        builder.element_ids, builder.redirect, builder.container_ids = {}, {}, {}
        builder.is1d, builder.link_ids = {}, set()
        node = mock.Mock(id="5", parent=None)
        node.parent = node                                   # a cycle the IDs cannot make
        builder.nodes = {"5": node}
        self.assertEqual(builder._owner("5"), (None, None))


if __name__ == "__main__":
    unittest.main()
