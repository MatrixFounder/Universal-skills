"""R1 — package reading and the untrusted-input boundary."""
from __future__ import annotations

import zipfile
from unittest import mock

from vsdx2md import package
from vsdx2md.exceptions import BadInput, LegacyOrProtectedFile

from . import _builder as b
from ._common import TempDirCase, read_drawing


class PackageErrors(TempDirCase):
    def _page(self):
        return [b.Page("P", [b.shape(1, text="A")])]

    def test_cfb_signature_is_legacy_or_protected(self):
        p = self.tmp / "old.vsd"
        p.write_bytes(package.CFB_SIGNATURE + b"\0" * 504)
        with self.assertRaises(LegacyOrProtectedFile) as cm:
            read_drawing(p)
        message = str(cm.exception)                  # R1.4: both causes, both remedies
        self.assertIn("binary Visio file (.vsd/.vss/.vst)", message)
        self.assertIn("re-saves as .vsdx", message)
        self.assertIn("rights-managed package", message)
        self.assertIn("owner removes", message)
        self.assertEqual(cm.exception.CODE, 3)

    def test_not_a_zip(self):
        p = self.tmp / "x.vsdx"
        p.write_text("plain text", encoding="utf-8")
        with self.assertRaises(BadInput):
            read_drawing(p)

    def test_zip_without_visio_document(self):
        p = b.write(self.tmp / "x.vsdx", {"_rels/.rels": b._rels(
            [("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
              "officeDocument", "word/document.xml")]), "word/document.xml": "<w/>"})
        with self.assertRaisesRegex(BadInput, "no Visio document part"):
            read_drawing(p)

    def test_doctype_is_refused(self):
        files = b.parts(self._page())
        files["visio/pages/page1.xml"] = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]>'
                                          + files["visio/pages/page1.xml"].split("?>", 1)[1])
        with self.assertRaisesRegex(BadInput, "DOCTYPE"):
            read_drawing(b.write(self.tmp / "x.vsdx", files))

    def test_utf16_part_is_refused(self):
        files = b.parts(self._page())
        files["visio/pages/page1.xml"] = files["visio/pages/page1.xml"].replace(
            'encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16")
        with self.assertRaisesRegex(BadInput, "not UTF-8"):
            read_drawing(b.write(self.tmp / "x.vsdx", files))

    def test_malformed_xml(self):
        files = b.parts(self._page())
        files["visio/pages/page1.xml"] = "<PageContents><Shapes>"
        with self.assertRaisesRegex(BadInput, "not well-formed"):
            read_drawing(b.write(self.tmp / "x.vsdx", files))

    def test_oversize_part(self):
        path = b.build(self.tmp / "x.vsdx", self._page())
        with mock.patch.object(package, "MAX_PART_BYTES", 200):
            with self.assertRaisesRegex(BadInput, "exceeds"):
                read_drawing(path)

    def test_oversize_package_declared(self):
        """The limit sits at the file's size on disk: only the declared sizes exceed it."""
        path = b.build(self.tmp / "x.vsdx", self._page())
        with mock.patch.object(package, "MAX_TOTAL_BYTES", path.stat().st_size):
            with self.assertRaisesRegex(BadInput, "package exceeds"):
                read_drawing(path)

    def test_oversize_package_inflated(self):
        """The running count of inflated bytes repeats the package limit.

        Parts are read up to their declared sizes, whose sum is checked when the package
        opens, so the count fires only when the limit moves after that check: it is the
        second guard, tested on its own here.
        """
        path = b.build(self.tmp / "x.vsdx", [b.Page("P", [b.shape(1, text="A" * 20000)])])
        with package.Package(path) as pkg, \
                mock.patch.object(package, "MAX_TOTAL_BYTES", 10_000):
            with self.assertRaisesRegex(BadInput, "package exceeds"):
                pkg.read("visio/pages/page1.xml")

    def test_too_many_entries(self):
        path = b.build(self.tmp / "x.vsdx", self._page())
        with mock.patch.object(package, "MAX_ENTRIES", 3):
            with self.assertRaisesRegex(BadInput, "ZIP entries"):
                read_drawing(path)

    def test_stencil_without_pages(self):
        path = b.build(self.tmp / "s.vssx", [], masters=[b.Master(1, "Box", [b.shape(5)])],
                       with_pages=False)
        with self.assertRaisesRegex(BadInput, "no pages"):
            read_drawing(path)

    def test_pages_part_without_pages(self):
        files = b.parts(self._page())
        files["visio/pages/pages.xml"] = f'<Pages xmlns="{b.NS_V}"/>'
        with self.assertRaisesRegex(BadInput, "no pages"):
            read_drawing(b.write(self.tmp / "x.vsdx", files))

    def test_damaged_entry(self):
        path = b.build(self.tmp / "x.vsdx", self._page())
        data = bytearray(path.read_bytes())
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("visio/pages/page1.xml")
        start = info.header_offset + 30 + len(info.filename) + len(info.extra)
        for i in range(start, start + min(info.compress_size, 40)):
            data[i] ^= 0xFF
        path.write_bytes(bytes(data))
        with self.assertRaises(BadInput):
            read_drawing(path)

    def test_messages_use_the_basename(self):
        p = self.tmp / "deep" / "dir" / "secret-name.vsdx"
        p.parent.mkdir(parents=True)
        p.write_text("x", encoding="utf-8")
        with self.assertRaises(BadInput) as cm:
            read_drawing(p)
        self.assertNotIn(str(self.tmp), str(cm.exception))
        self.assertIn("secret-name.vsdx", str(cm.exception))


class PackageReading(TempDirCase):
    def test_absolute_and_relative_targets(self):
        files = b.parts([b.Page("P", [b.shape(1, text="A")])])
        files["visio/_rels/document.xml.rels"] = b._rels(
            [("rId1", f"{b.RT}/pages", "/visio/pages/pages.xml")])
        d = read_drawing(b.write(self.tmp / "x.vsdx", files))
        self.assertEqual([e.text for e in d.pages[0].elements], ["A"])

    def test_pages_keep_order_and_background(self):
        d = self.drawing([b.Page("Front", [b.shape(1, text="A")], back_page=1),
                          b.Page("Back", [b.shape(1, text="Footer")], background=True)])
        self.assertEqual([p.name for p in d.pages], ["Front", "Back"])
        self.assertEqual([p.background for p in d.pages], [False, True])
        self.assertEqual(d.pages[0].background_page, "Back")
        self.assertEqual([p.name for p in d.foreground], ["Front"])
