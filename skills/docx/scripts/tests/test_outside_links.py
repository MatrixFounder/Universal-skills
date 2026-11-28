"""WI-037 — rendering an untrusted package must not load its outside links.

Unit tests for `_outside_links.py` (the master copy; replicated with
`preview.py` to xlsx/pptx/pdf) plus integration tests that render a .docx
whose picture is linked to a local file, through both render paths:
`_soffice.convert_to` and `preview._convert_via_soffice`. The integration
tests need LibreOffice and Poppler's `pdfimages`; they skip without them.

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
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
sys.path.insert(0, str(SCRIPTS))

from _outside_links import draws, is_drawn_format, without_outside_links  # noqa: E402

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
