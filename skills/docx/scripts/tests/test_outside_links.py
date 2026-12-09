"""WI-037 — rendering an untrusted package must not load its outside links.

Unit tests for `_outside_links.py` (the master copy; replicated with
`preview.py` to xlsx/pptx/pdf/vsdx) plus integration tests that render a .docx
whose picture is linked to a local file, through both render paths:
`_soffice.convert_to` and `preview._convert_via_soffice`. The integration
tests need LibreOffice and Poppler's `pdfimages`; they skip without them.

Also the container guards: `UnsafePackage` for entries `zipfile` would
inflate without a limit (S-01), UTF-16/UTF-32 `.rels` (S-14),
`keep_hyperlinks=False` (S-13) and the `check_parts` pre-flight (S-04).

Run from inside the skill:
    cd skills/docx/scripts
    ./.venv/bin/python -m unittest tests.test_outside_links
"""

from __future__ import annotations

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
import zlib
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
sys.path.insert(0, str(SCRIPTS))

import _outside_links  # noqa: E402
from _outside_links import (  # noqa: E402
    UnsafePackage, check_parts, draws, is_drawn_format, without_outside_links,
)

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
IMAGE = f"{R}/image"
HYPERLINK = f"{R}/hyperlink"

CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
      'officedocument.wordprocessingml.document.main+xml"/></Types>')
ROOT_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             f'<Relationship Id="rId1" Type="{R}/officeDocument" Target="word/document.xml"/>'
             '</Relationships>')
DOC = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       f'xmlns:r="{R}" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:body>'
       '<w:p><w:hyperlink r:id="rId7"><w:r><w:t>Example link</w:t></w:r></w:hyperlink></w:p>'
       '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="914400" cy="914400"/>'
       '<wp:docPr id="1" name="Pic"/><a:graphic><a:graphicData '
       'uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic><pic:nvPicPr>'
       '<pic:cNvPr id="1" name="Pic"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill>'
       '<a:blip r:link="rId5"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr>'
       '<a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>'
       '<a:prstGeom prst="rect"/></pic:spPr></pic:pic></a:graphicData></a:graphic>'
       '</wp:inline></w:drawing></w:r></w:p><w:sectPr/></w:body></w:document>')


def _png(path: Path) -> Path:
    raw = b"".join(b"\x00" + bytes((200, 30, 30)) * 64 for _ in range(64))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


def _rels(*entries: str) -> str:
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(entries) + "</Relationships>")


def _rel(rid: str, rtype: str, target: str, mode: str | None = "External") -> str:
    m = f' TargetMode="{mode}"' if mode else ""
    return f'<Relationship Id="{rid}" Type="{rtype}" Target="{target}"{m}/>'


def _docx(path: Path, document_rels: str) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("word/_rels/document.xml.rels", document_rels)
        z.writestr("word/document.xml", DOC)
    return path


def _targets(package: Path) -> dict[str, str]:
    from xml.etree import ElementTree
    with zipfile.ZipFile(package) as z:
        root = ElementTree.fromstring(z.read("word/_rels/document.xml.rels"))
    return {el.get("Id"): el.get("Target") for el in root}


class TestDrawnFormats(unittest.TestCase):
    def test_drawn(self) -> None:
        for fmt in ("pdf", "PDF", "png", "png:writer_png_Export", "svg", "jpg"):
            self.assertTrue(is_drawn_format(fmt), fmt)

    def test_not_drawn(self) -> None:
        for fmt in ("docx", "xlsx", "pptx", 'docx:"MS Word 2007 XML"', "odt", "txt"):
            self.assertFalse(is_drawn_format(fmt), fmt)

    def test_draws_reads_the_convert_to_value(self) -> None:
        self.assertTrue(draws(["--convert-to", "pdf", "--outdir", "/o", "/in.docx"]))
        self.assertFalse(draws(["--convert-to", "docx", "/in.docx"]))
        self.assertFalse(draws(["/in.docx"]))


class TestWithoutOutsideLinks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="outside-links-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cut(self, *entries: str) -> tuple[Path, Path]:
        src = _docx(self.tmp / "in.docx", _rels(*entries))
        return src, without_outside_links(src, self.tmp / "work")

    def test_external_file_picture_cut(self) -> None:
        src, out = self._cut(_rel("rId5", IMAGE, "file:///etc/hosts.png"))
        self.assertNotEqual(out, src)
        self.assertEqual(_targets(out)["rId5"], "about:blank")

    def test_external_http_picture_cut(self) -> None:
        _, out = self._cut(_rel("rId5", IMAGE, "http://127.0.0.1:9/x.png"))
        self.assertEqual(_targets(out)["rId5"], "about:blank")

    def test_unc_picture_cut(self) -> None:
        _, out = self._cut(_rel("rId5", IMAGE, "\\\\attacker\\share\\x.png"))
        self.assertEqual(_targets(out)["rId5"], "about:blank")

    def test_internal_mode_with_a_scheme_cut(self) -> None:
        _, out = self._cut(_rel("rId5", IMAGE, "file:///etc/x.png", mode=None))
        self.assertEqual(_targets(out)["rId5"], "about:blank")

    def test_hyperlink_and_internal_part_kept(self) -> None:
        _, out = self._cut(
            _rel("rId5", IMAGE, "file:///x.png"),
            _rel("rId7", HYPERLINK, "https://example.com/page?a=1&amp;b=2"),
            _rel("rId8", IMAGE, "media/image1.png", mode=None),
        )
        targets = _targets(out)
        self.assertEqual(targets["rId7"], "https://example.com/page?a=1&b=2")
        self.assertEqual(targets["rId8"], "media/image1.png")

    def test_nothing_to_cut_returns_the_input(self) -> None:
        src, out = self._cut(_rel("rId7", HYPERLINK, "https://example.com"),
                             _rel("rId8", IMAGE, "media/image1.png", mode=None))
        self.assertEqual(out, src)
        self.assertFalse((self.tmp / "work").exists())

    def test_input_untouched_and_copy_complete(self) -> None:
        src, out = self._cut(_rel("rId5", IMAGE, "file:///x.png"))
        before = src.read_bytes()
        out2 = without_outside_links(src, self.tmp / "work2")
        self.assertEqual(src.read_bytes(), before)
        self.assertEqual(out.name, src.name)
        with zipfile.ZipFile(src) as a, zipfile.ZipFile(out2) as b:
            self.assertEqual(a.namelist(), b.namelist())
            for name in a.namelist():
                if name != "word/_rels/document.xml.rels":
                    self.assertEqual(a.read(name), b.read(name), name)

    def test_unreadable_rels_replaced_by_empty(self) -> None:
        for body in ("<Relationships", '<!DOCTYPE x [<!ENTITY a "b">]><Relationships/>'):
            src = _docx(self.tmp / "bad.docx", body)
            out = without_outside_links(src, self.tmp / "bad-work")
            self.assertEqual(_targets(out), {})

    def test_default_namespace_kept(self) -> None:
        _, out = self._cut(_rel("rId5", IMAGE, "file:///x.png"))
        with zipfile.ZipFile(out) as z:
            data = z.read("word/_rels/document.xml.rels").decode("utf-8")
        self.assertIn('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">', data)
        self.assertNotIn("ns0:", data)

    def test_non_zip_returns_the_input(self) -> None:
        legacy = self.tmp / "legacy.doc"
        legacy.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 100)
        self.assertEqual(without_outside_links(legacy, self.tmp / "w"), legacy)

    # --- S-13: a picture cannot follow a link ------------------------------

    def test_keep_hyperlinks_false_blanks_hyperlinks_too(self) -> None:
        src = _docx(self.tmp / "in.docx", _rels(
            _rel("rId7", HYPERLINK, "https://example.com/track?id=1"),
            _rel("rId8", IMAGE, "media/image1.png", mode=None),
            _rel("rId9", HYPERLINK, "#bookmark", mode=None),
        ))
        out = without_outside_links(src, self.tmp / "work", keep_hyperlinks=False)
        self.assertNotEqual(out, src)
        targets = _targets(out)
        self.assertEqual(targets["rId7"], "about:blank")
        self.assertEqual(targets["rId8"], "media/image1.png")
        self.assertEqual(targets["rId9"], "#bookmark", "an in-document link is not outside")

    def test_hyperlinks_kept_by_default(self) -> None:
        src = _docx(self.tmp / "in.docx", _rels(_rel("rId7", HYPERLINK, "https://example.com")))
        self.assertEqual(without_outside_links(src, self.tmp / "work"), src)

    # --- S-14: a DTD the ASCII search cannot see -----------------------------

    def _rels_bytes(self, encoding: str, *, bom: bool) -> bytes:
        body = ('<?xml version="1.0" encoding="{enc}"?><!DOCTYPE Relationships ['
                '<!ENTITY t "media/image1.png">]><Relationships xmlns='
                '"http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId8" Type="{IMAGE}" Target="&t;"/></Relationships>')
        data = body.format(enc=encoding.upper().replace("-LE", "").replace("-BE", "")).encode(encoding)
        if bom:
            data = "﻿".encode(encoding) + data
        return data

    def _with_rels(self, data: bytes) -> Path:
        path = self.tmp / "wide.docx"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", CT)
            z.writestr("_rels/.rels", ROOT_RELS)
            z.writestr("word/_rels/document.xml.rels", data)
            z.writestr("word/document.xml", DOC)
        return path

    def test_wide_rels_with_a_dtd_replaced_by_empty(self) -> None:
        for encoding, bom in (("utf-16-le", True), ("utf-16-be", True),
                              ("utf-16-le", False), ("utf-16-be", False),
                              ("utf-32-le", True), ("utf-32-be", True)):
            with self.subTest(encoding=encoding, bom=bom):
                data = self._rels_bytes(encoding, bom=bom)
                self.assertNotIn(b"<!DOCTYPE", data, "the ASCII search must not see it")
                src = self._with_rels(data)
                out = without_outside_links(src, self.tmp / f"w-{encoding}-{bom}")
                self.assertNotEqual(out, src, "the wide .rels reached LibreOffice unchanged")
                self.assertEqual(_targets(out), {})

    def test_utf8_bom_rels_still_read(self) -> None:
        data = b"\xef\xbb\xbf" + _rels(_rel("rId5", IMAGE, "file:///x.png")).encode("utf-8")
        out = without_outside_links(self._with_rels(data), self.tmp / "bom8")
        self.assertEqual(_targets(out), {"rId5": "about:blank"})

    # --- S-01: zipfile inflates these without an output limit --------------

    def test_bzip2_and_lzma_entries_refused_before_any_entry_is_read(self) -> None:
        for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            with self.subTest(method=method):
                src = _package(self.tmp / f"m{method}.docx",
                               {"word/media/big.bin": (b"\x00" * 4096, method)})
                with mock.patch.object(zipfile.ZipFile, "open",
                                       side_effect=AssertionError("an entry was read")):
                    with self.assertRaises(UnsafePackage) as cm:
                        without_outside_links(src, self.tmp / "work")
                self.assertIn("big.bin", str(cm.exception))
                self.assertNotIn(str(self.tmp), str(cm.exception), "basename only")

    def test_unknown_method_and_encryption_flag_refused(self) -> None:
        for name, method, flags in (("zstd", 93, 0), ("aes", 99, 0), ("enc", 0, 0x1)):
            with self.subTest(case=name):
                src = _package(self.tmp / f"{name}.docx", {"word/media/x.bin": (b"data", zipfile.ZIP_STORED)})
                _patch_entry(src, "word/media/x.bin", method=method, flags=flags)
                with mock.patch.object(zipfile.ZipFile, "open",
                                       side_effect=AssertionError("an entry was read")):
                    with self.assertRaises(UnsafePackage):
                        without_outside_links(src, self.tmp / "work")

    def test_unsafe_package_is_a_value_error(self) -> None:
        self.assertTrue(issubclass(UnsafePackage, ValueError))
        self.assertIn("UnsafePackage", _outside_links.__all__)
        self.assertIn("check_parts", _outside_links.__all__)


def _package(path: Path, extra: dict[str, tuple[bytes, int]] | None = None,
             rels: str | None = None) -> Path:
    """A minimal docx with `extra` entries `{name: (data, compress_type)}`."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("word/_rels/document.xml.rels", rels or _rels())
        z.writestr("word/document.xml", DOC)
        for name, (data, method) in (extra or {}).items():
            z.writestr(zipfile.ZipInfo(name), data, compress_type=method)
    return path


def _patch_entry(path: Path, name: str, *, method: int, flags: int) -> None:
    """Rewrite one entry's compression method and flag bits in both of its headers.

    Lets a test describe a method this interpreter cannot write (zstd on 3.11,
    AES) or the encryption flag, without a codec.
    """
    with zipfile.ZipFile(path) as z:
        offset = z.getinfo(name).header_offset
    data = bytearray(path.read_bytes())
    assert data[offset:offset + 4] == b"PK\x03\x04"
    struct.pack_into("<HH", data, offset + 6, flags, method)
    raw = name.encode("utf-8")
    pos = data.find(b"PK\x01\x02")
    while pos != -1:
        length = struct.unpack_from("<H", data, pos + 28)[0]
        if bytes(data[pos + 46:pos + 46 + length]) == raw:
            struct.pack_into("<HH", data, pos + 8, flags, method)
            break
        pos = data.find(b"PK\x01\x02", pos + 4)
    else:
        raise AssertionError(f"central directory entry {name} not found")
    path.write_bytes(bytes(data))


class TestCheckParts(unittest.TestCase):
    """S-04: the pre-flight `preview.py` runs before LibreOffice reads any part."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="check-parts-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def assertRefused(self, path: Path, *fragments: str) -> UnsafePackage:
        with self.assertRaises(UnsafePackage) as cm:
            check_parts(path)
        message = str(cm.exception)
        self.assertNotIn(str(self.tmp), message, "a message names the file by basename")
        self.assertIn(path.name, message)
        for fragment in fragments:
            self.assertIn(fragment, message)
        self.assertNotIn("\n", message, "one line")
        return cm.exception

    def test_clean_package_passes(self) -> None:
        src = _package(self.tmp / "clean.docx", {"word/media/i.png": (_png(self.tmp / "i.png").read_bytes(), zipfile.ZIP_STORED)})
        self.assertIsNone(check_parts(src))
        self.assertIsNone(check_parts(str(src)))

    def test_non_zip_and_missing_return_without_a_verdict(self) -> None:
        html = self.tmp / "page.docx"
        html.write_text("<html><body><img src='http://x/y.png'></body></html>", encoding="utf-8")
        self.assertIsNone(check_parts(html))
        self.assertIsNone(check_parts(self.tmp / "missing.docx"))

    def test_methods_and_encryption_refused_before_reading(self) -> None:
        cases = [("bzip2", zipfile.ZIP_BZIP2, None), ("lzma", zipfile.ZIP_LZMA, None),
                 ("zstd", 93, 0), ("enc", zipfile.ZIP_STORED, 0x1)]
        for name, method, flags in cases:
            with self.subTest(case=name):
                if flags is None:
                    src = _package(self.tmp / f"{name}.docx", {"word/media/x.bin": (b"\x00" * 64, method)})
                else:
                    src = _package(self.tmp / f"{name}.docx", {"word/media/x.bin": (b"data", zipfile.ZIP_STORED)})
                    _patch_entry(src, "word/media/x.bin", method=method, flags=flags)
                with mock.patch.object(zipfile.ZipFile, "open",
                                       side_effect=AssertionError("an entry was read")):
                    self.assertRefused(src, "x.bin")

    def test_a_real_bzip2_bomb_is_refused(self) -> None:
        """16 MiB of zeros in under 4 KB; `ZipExtFile` would inflate it in one call."""
        src = _package(self.tmp / "bomb.docx",
                       {"word/media/bomb.bin": (b"\x00" * (16 << 20), zipfile.ZIP_BZIP2)})
        self.assertLess(src.stat().st_size, 4096)
        self.assertRefused(src, "bomb.bin", "bzip2")
        with self.assertRaises(UnsafePackage):
            without_outside_links(src, self.tmp / "work")

    def test_duplicate_names_refused(self) -> None:
        for second in ("word/document.xml", "WORD/Document.XML"):
            with self.subTest(second=second):
                src = _package(self.tmp / "dup.docx")
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")  # zipfile warns about the exact duplicate
                    with zipfile.ZipFile(src, "a") as z:
                        z.writestr(second, "<x/>")
                self.assertRefused(src, "document.xml")

    def test_dtd_or_entity_in_any_part_refused(self) -> None:
        cases = {
            "utf8-doctype": '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>'.encode("utf-8"),
            "utf8-entity": b'<x><!ENTITY a SYSTEM "file:///etc/passwd"></x>',
            "utf16le": '<!ENTITY a "b">'.encode("utf-16-le"),
            "utf16be": "﻿<!DOCTYPE x>".encode("utf-16-be"),
            "utf32le": "<!DOCTYPE x>".encode("utf-32-le"),
        }
        for label, data in cases.items():
            with self.subTest(case=label):
                src = _package(self.tmp / f"{label}.vsdx",
                               {"visio/pages/page1.xml": (data, zipfile.ZIP_DEFLATED)})
                self.assertRefused(src, "page1.xml")

    def test_marker_split_across_chunks_found(self) -> None:
        data = b"<x>" + b"a" * 11 + b"<!DOCTYPE x>" + b"</x>"
        src = _package(self.tmp / "split.docx", {"word/x.xml": (data, zipfile.ZIP_STORED)})
        wide = _package(self.tmp / "split16.docx",
                        {"word/x.xml": (b"ab" + "<!ENTITY y>".encode("utf-16-le"), zipfile.ZIP_STORED)})
        for chunk in (1, 2, 3, 5, 7, 13, 16):
            with self.subTest(chunk=chunk), mock.patch.object(_outside_links, "_CHUNK", chunk):
                self.assertRefused(src, "x.xml")
                self.assertRefused(wide, "x.xml")
        clean = _package(self.tmp / "clean.docx")
        with mock.patch.object(_outside_links, "_CHUNK", 3):
            self.assertIsNone(check_parts(clean))

    def test_size_caps(self) -> None:
        src = _package(self.tmp / "big.docx", {"word/media/a.bin": (b"\x00" * 3000, zipfile.ZIP_DEFLATED)})
        with mock.patch.object(_outside_links, "_MAX_PART_BYTES", 2999):
            self.assertRefused(src, "a.bin")
        with mock.patch.object(_outside_links, "_MAX_PART_BYTES", 3000):
            self.assertIsNone(check_parts(src))
        many = _package(self.tmp / "many.docx", {f"word/media/{i}.bin": (b"\x00" * 3000, zipfile.ZIP_DEFLATED)
                                                  for i in range(4)})
        with mock.patch.object(_outside_links, "_MAX_TOTAL_BYTES", 10000):
            self.assertRefused(many)
        self.assertEqual(_outside_links._MAX_PART_BYTES, 64 << 20)
        self.assertEqual(_outside_links._MAX_TOTAL_BYTES, 256 << 20)

    def test_corrupt_entry_refused(self) -> None:
        src = _package(self.tmp / "crc.docx", {"word/media/x.bin": (b"0123456789" * 10, zipfile.ZIP_STORED)})
        with zipfile.ZipFile(src) as z:
            info = z.getinfo("word/media/x.bin")
            start = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
        data = bytearray(src.read_bytes())
        data[start] ^= 0xFF
        src.write_bytes(bytes(data))
        self.assertRefused(src)


class TestSofficeReportsUnsafePackages(unittest.TestCase):
    """`_soffice.run` callers catch `SofficeError`; an `UnsafePackage` from the
    cut must arrive as one, before LibreOffice starts."""

    def test_refusal_is_a_soffice_error(self) -> None:
        import _soffice
        tmp = Path(tempfile.mkdtemp(prefix="soffice-unsafe-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        src = _package(tmp / "bomb.pptx", {"ppt/media/x.bin": (b"\x00" * 1024, zipfile.ZIP_BZIP2)})
        with mock.patch.object(_soffice, "find_soffice", return_value="/nonexistent/soffice"), \
                mock.patch.object(_soffice.subprocess, "run",
                                  side_effect=AssertionError("soffice started")):
            with self.assertRaises(_soffice.SofficeError) as cm:
                _soffice.convert_to(src, tmp / "out", "pdf")
        self.assertIn("bomb.pptx", str(cm.exception))
        self.assertIsInstance(cm.exception.__cause__, UnsafePackage)


def _tools_present() -> bool:
    try:
        from _soffice import find_soffice
        find_soffice()
    except Exception:  # noqa: BLE001 — any failure means "no LibreOffice here"
        return False
    return shutil.which("pdfimages") is not None


@unittest.skipUnless(_tools_present(), "needs LibreOffice and pdfimages")
class TestRenderPathsDoNotLoadOutsideLinks(unittest.TestCase):
    """The picture is linked to a real local PNG. Before WI-037 LibreOffice
    embedded it (pdfimages: one 64x64 image); now the PDF has none."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="outside-links-render-"))
        secret = _png(cls.tmp / "local_secret.png")
        cls.src = _docx(cls.tmp / "linked.docx", _rels(
            _rel("rId5", IMAGE, secret.as_uri()),
            _rel("rId7", HYPERLINK, "https://example.com/wi-037"),
        ))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @staticmethod
    def _images(pdf: Path) -> list[str]:
        out = subprocess.run(["pdfimages", "-list", str(pdf)], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", check=True).stdout
        return out.splitlines()[2:]

    def test_soffice_convert_to(self) -> None:
        from _soffice import convert_to
        pdf = convert_to(self.src, self.tmp / "out-soffice", "pdf", timeout=180)
        self.assertEqual(pdf.name, "linked.pdf")
        self.assertEqual(self._images(pdf), [])

    def test_cut_keeps_the_hyperlinks_libreoffice_exports(self) -> None:
        """Differential: LibreOffice 26.2 writes the hyperlink into the PDF,
        the 7.3 build on CI (ubuntu-22.04 apt) writes no link annotation for
        this minimal document at all. So the cut copy must carry a link
        exactly when the uncut document does."""
        from unittest import mock

        import _soffice
        url = b"example.com/wi-037"
        only_link = _docx(self.tmp / "only-link.docx", _rels(
            _rel("rId5", IMAGE, "media/missing.png", mode=None),
            _rel("rId7", HYPERLINK, "https://example.com/wi-037"),
        ))
        with mock.patch.object(_soffice, "draws", return_value=False):
            baseline = _soffice.convert_to(only_link, self.tmp / "out-uncut", "pdf", timeout=180)
        cut = _soffice.convert_to(self.src, self.tmp / "out-cut", "pdf", timeout=180)
        self.assertEqual(url in cut.read_bytes(), url in baseline.read_bytes(), "hyperlink lost")

    def test_preview_path(self) -> None:
        import preview
        pdf = preview._convert_via_soffice(self.src, self.tmp / "out-preview", timeout=180)
        self.assertEqual(self._images(pdf), [])

    def test_remote_picture_not_fetched(self) -> None:
        """Before WI-037 the server below saw two GETs and the PDF embedded
        the picture (measured 2026-11-28, LibreOffice 26.2.4.2)."""
        import http.server
        import threading
        from _soffice import convert_to

        png = (self.tmp / "local_secret.png").read_bytes()
        hits: list[str] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 — stdlib hook name
                hits.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(png)

            def log_message(self, *args: object) -> None:
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/remote.png"
            src = _docx(self.tmp / "remote.docx", _rels(_rel("rId5", IMAGE, url)))
            pdf = convert_to(src, self.tmp / "out-remote", "pdf", timeout=180)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(hits, [])
        self.assertEqual(self._images(pdf), [])

    def test_source_unchanged(self) -> None:
        self.assertEqual(_targets(self.src)["rId5"], (self.tmp / "local_secret.png").as_uri())


if __name__ == "__main__":
    unittest.main()
