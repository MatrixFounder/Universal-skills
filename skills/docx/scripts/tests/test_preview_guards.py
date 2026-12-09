"""Guards in `preview.py` (the master copy; replicated to xlsx/pptx/pdf/vsdx).

TASK 032 review findings, one class each:

- S-04  every part is vetted (`_outside_links.check_parts`) before LibreOffice;
- S-09  a symlink OUTPUT is refused; OUTPUT is written through a temporary
        file in its own directory and moved into place;
- S-11  soffice, pdfinfo and pdftoppm get absolute paths, never an operand
        that reads as an option;
- S-12  non-OPC content under an OOXML or Visio name exits 3 before soffice;
- S-13  hyperlink targets are cut too: the output is a picture;
- S-20  a soffice timeout kills the whole process group, and soffice reads
        /dev/null, not the caller's stdin;
- S-30  dpi, timeout and label ranges, a page cap, per-page and grid pixel caps;
- `python3 -I preview.py`, and `--help` without Pillow (F32).

LibreOffice is never started: a stand-in `soffice`, a shell script written
here (never a symlink, CLAUDE.md §3), records its argv and copies a prepared
PDF. Poppler runs for real behind argv-recording wrappers; those tests skip
without it.

Run:
    cd skills/docx/scripts
    ./.venv/bin/python -m unittest tests.test_preview_guards -v
"""

from __future__ import annotations

import ast
import json
import math
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
PREVIEW = SCRIPTS / "preview.py"
sys.path.insert(0, str(SCRIPTS))

REAL_PDFTOPPM = shutil.which("pdftoppm")
REAL_PDFINFO = shutil.which("pdfinfo")
POPPLER = bool(REAL_PDFTOPPM and REAL_PDFINFO)
POSIX = os.name == "posix"

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/></Types>')
ROOT_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             f'<Relationship Id="rId1" Type="{R}/officeDocument" Target="word/document.xml"/>'
             '</Relationships>')
DOC = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
       '<w:body><w:p><w:r><w:t>x</w:t></w:r></w:p></w:body></w:document>')

FAKE_SOFFICE = r"""#!/bin/sh
# Stand-in for LibreOffice (tests only). Records its argv, keeps a copy of the
# document it was handed, writes the prepared PDF named after it into --outdir.
log="$FAKE_LOG_DIR/soffice.argv"
: > "$log"
for a in "$@"; do printf '%s\n' "$a" >> "$log"; done
outdir=""; prev=""; last=""
for a in "$@"; do
    if [ "$prev" = "--outdir" ]; then outdir="$a"; fi
    prev="$a"; last="$a"
done
cp -- "$last" "$FAKE_LOG_DIR/soffice.input"
if [ -n "${FAKE_SOFFICE_READ_STDIN:-}" ]; then
    cat > "$FAKE_LOG_DIR/soffice.stdin"
fi
if [ -n "${FAKE_SOFFICE_SLEEP:-}" ]; then
    sleep "$FAKE_SOFFICE_SLEEP" &
    echo $! > "$FAKE_LOG_DIR/sleep.pid"
    wait
fi
base=$(basename -- "$last")
cp -- "$FAKE_SOFFICE_PDF" "$outdir/${base%.*}.pdf"
"""

RECORDER = """#!/bin/sh
# Records argv, then runs the real {tool} (tests only).
log="$FAKE_LOG_DIR/{tool}.$$.argv"
: > "$log"
for a in "$@"; do printf '%s\\n' "$a" >> "$log"; done
exec '{real}' "$@"
"""


def _write_new(path: Path, text: str, mode: int = 0o644) -> Path:
    """Create a scratch file; never write through a symlink (CLAUDE.md §3)."""
    if path.is_symlink():
        raise AssertionError(f"refusing to write through a symlink: {path}")
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def _pdf(path: Path, sizes: list[tuple[float, float]], *, crop: tuple[float, float] | None = None) -> Path:
    """A PDF of blank pages, one per `(width, height)` in points."""
    kids = " ".join(f"{3 + i} 0 R" for i in range(len(sizes)))
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{kids}] /Count {len(sizes)} >>".encode()]
    for w, h in sizes:
        box = f" /CropBox [0 0 {crop[0]} {crop[1]}]" if crop else ""
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}]{box} >>".encode())
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def _opc(path: Path, parts: dict[str, str | bytes] | None = None,
         *, method: int = zipfile.ZIP_DEFLATED) -> Path:
    """A small OPC package: [Content_Types].xml, _rels/.rels, a main part, `parts`."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("word/document.xml", DOC)
        for name, data in (parts or {}).items():
            z.writestr(zipfile.ZipInfo(name), data, compress_type=method)
    return path


def _gone(pid: int, within: float) -> bool:
    """True once `pid` no longer runs (absent, or a zombie waiting for init)."""
    deadline = time.monotonic() + within
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True,
                               text=True, encoding="utf-8", errors="replace").stdout.strip()
        if not state or state.startswith("Z"):
            return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)


def _kill(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _grid(tile_w: int, tile_h: int, count: int, cols: int,
          gap: int = 12, padding: int = 24, label: int = 14) -> tuple[int, int]:
    rows = (count + cols - 1) // cols
    return (padding * 2 + cols * tile_w + (cols - 1) * gap,
            padding * 2 + rows * (tile_h + label + 10) + (rows - 1) * gap)


def _tile(w_pts: float, h_pts: float, dpi: int) -> tuple[int, int]:
    return math.ceil(w_pts * dpi / 72), math.ceil(h_pts * dpi / 72)


@unittest.skipUnless(POPPLER and POSIX, "needs Poppler (pdftoppm, pdfinfo) and a POSIX shell")
class PreviewCase(unittest.TestCase):
    """Runs preview.py with the stand-in soffice and the Poppler recorders first on PATH."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="preview-guards-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = self.tmp / "fakebin"
        self.logs = self.tmp / "logs"
        self.bin.mkdir()
        self.logs.mkdir()
        _write_new(self.bin / "soffice", FAKE_SOFFICE, 0o755)
        _write_new(self.bin / "pdftoppm", RECORDER.format(tool="pdftoppm", real=REAL_PDFTOPPM), 0o755)
        _write_new(self.bin / "pdfinfo", RECORDER.format(tool="pdfinfo", real=REAL_PDFINFO), 0o755)
        self.letter = _pdf(self.tmp / "letter.pdf", [(612, 792)])
        self.env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
                        FAKE_LOG_DIR=str(self.logs), FAKE_SOFFICE_PDF=str(self.letter))
        self.env.pop("_VENV_BOOTSTRAP_REEXEC", None)

    def run_preview(self, *args: object, cwd: Path | None = None,
                    timeout: int = 120) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(PREVIEW), *map(str, args)],
                              cwd=cwd or self.tmp, env=self.env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)

    def soffice_argv(self) -> list[str] | None:
        log = self.logs / "soffice.argv"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else None

    def tool_argvs(self, tool: str) -> list[list[str]]:
        return [p.read_text(encoding="utf-8").splitlines()
                for p in sorted(self.logs.glob(f"{tool}.*.argv"))]

    def envelope(self, proc: subprocess.CompletedProcess) -> dict:
        lines = proc.stderr.strip().splitlines()
        self.assertEqual(len(lines), 1, proc.stderr)
        return json.loads(lines[0])

    def image_size(self, path: Path) -> tuple[int, int]:
        from PIL import Image
        with Image.open(path) as im:
            return im.size


class TestArgumentsNeverReadAsOptions(PreviewCase):
    """S-11: pathlib turns `./--x` into `--x`; an absolute path cannot be an option."""

    SOFFICE_OPTIONS = {"--headless", "--norestore", "--nologo", "--nodefault",
                       "--convert-to", "--outdir"}

    def assertOperandsAbsolute(self, argv: list[str]) -> None:
        for arg in argv:
            if arg.startswith("-") or arg.replace(".", "", 1).isdigit():
                continue
            if arg in ("pdf",):
                continue
            self.assertTrue(os.path.isabs(arg), f"relative operand {arg!r} in {argv}")

    def test_a_package_named_like_an_soffice_option(self) -> None:
        _opc(self.tmp / "--pidfile=probe.vsdx")
        proc = self.run_preview("./--pidfile=probe.vsdx", "out.jpg", "--dpi", "30")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.soffice_argv()
        self.assertIsNotNone(argv)
        for arg in argv:
            if arg.startswith("-"):
                self.assertTrue(arg in self.SOFFICE_OPTIONS or arg.startswith("-env:UserInstallation="),
                                f"{arg!r} reads as an soffice option")
        self.assertTrue(os.path.isabs(argv[-1]))
        self.assertTrue(argv[-1].endswith("--pidfile=probe.vsdx"))
        self.assertTrue(os.path.isabs(argv[argv.index("--outdir") + 1]))
        for tool in ("pdfinfo", "pdftoppm"):
            for tool_argv in self.tool_argvs(tool):
                self.assertOperandsAbsolute(tool_argv)

    def test_a_pdf_named_like_a_poppler_option(self) -> None:
        shutil.copy(self.letter, self.tmp / "-r.pdf")
        proc = self.run_preview("./-r.pdf", "out.jpg", "--dpi", "30")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.tool_argvs("pdftoppm"))
        for tool in ("pdfinfo", "pdftoppm"):
            for tool_argv in self.tool_argvs(tool):
                self.assertOperandsAbsolute(tool_argv)
                self.assertIn(str(self.tmp / "-r.pdf"), tool_argv)


class TestNotAnOpcPackage(PreviewCase):
    """S-12: LibreOffice sniffs the real format; only an OPC package may reach it."""

    def _cases(self) -> dict[str, bytes]:
        html = b"<html><body><img src='http://127.0.0.1:9/x.png'></body></html>"
        flat = (b'<?xml version="1.0"?><office:document xmlns:office='
                b'"urn:oasis:names:tc:opendocument:xmlns:office:1.0" office:version="1.2"/>')
        odt = self.tmp / "odt.zip"
        with zipfile.ZipFile(odt, "w") as z:
            z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
            z.writestr("META-INF/manifest.xml", "<manifest/>")
            z.writestr("content.xml", "<office:document-content/>")
        decoy = self.tmp / "decoy.zip"
        shutil.copy(odt, decoy)
        with zipfile.ZipFile(decoy, "a") as z:
            z.writestr("[Content_Types].xml", CT)
        polyglot = html + _opc(self.tmp / "inner.zip").read_bytes()
        return {"page.docx": html, "page.vsdx": html, "flat.xlsx": flat, "empty.pptx": b"",
                "odt.docm": odt.read_bytes(), "odt-decoy.pptm": decoy.read_bytes(),
                "polyglot.vsdm": polyglot}

    def test_refused_with_exit_3_before_soffice(self) -> None:
        for name, data in self._cases().items():
            with self.subTest(name=name):
                (self.tmp / name).write_bytes(data)
                proc = self.run_preview(self.tmp / name, "out.jpg", "--json-errors")
                self.assertEqual(proc.returncode, 3, proc.stderr)
                envelope = self.envelope(proc)
                self.assertEqual(envelope["type"], "NotAnOpcPackage")
                self.assertIn(name, envelope["error"])
                self.assertNotIn(str(self.tmp), envelope["error"])
                self.assertIsNone(self.soffice_argv(), "soffice was started")

    def test_a_real_package_passes(self) -> None:
        _opc(self.tmp / "ok.docx")
        proc = self.run_preview("ok.docx", "out.jpg", "--dpi", "30")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIsNotNone(self.soffice_argv())


class TestUnsafePackage(PreviewCase):
    """S-04 (and S-01 through preview): refused with exit 1, before soffice."""

    def test_dtd_in_a_part(self) -> None:
        src = _opc(self.tmp / "dtd.vsdx", {"visio/pages/page1.xml": (
            '<?xml version="1.0"?><!DOCTYPE PageContents [<!ENTITY e SYSTEM '
            '"file:///etc/hosts">]><PageContents>&e;</PageContents>')})
        proc = self.run_preview(src, "out.jpg", "--json-errors")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        envelope = self.envelope(proc)
        self.assertEqual(envelope["type"], "UnsafePackage")
        self.assertIn("dtd.vsdx", envelope["error"])
        self.assertIn("page1.xml", envelope["error"])
        self.assertNotIn(str(self.tmp), proc.stderr)
        self.assertIsNone(self.soffice_argv(), "soffice was started")

    def test_bzip2_entry_human_message(self) -> None:
        src = _opc(self.tmp / "bomb.pptx", {"ppt/media/x.bin": b"\x00" * 4096},
                   method=zipfile.ZIP_BZIP2)
        proc = self.run_preview(src, "out.jpg")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(len(proc.stderr.strip().splitlines()), 1, proc.stderr)
        self.assertIn("bomb.pptx", proc.stderr)
        self.assertNotIn(str(self.tmp), proc.stderr)
        self.assertIsNone(self.soffice_argv())


class TestHyperlinksCutForAPicture(PreviewCase):
    """S-13: nobody follows a link in a JPEG, so its target is cut like the rest."""

    def test_hyperlink_target_blanked_in_what_soffice_draws(self) -> None:
        rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns='
                '"http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId7" Type="{R}/hyperlink" '
                'Target="https://tracker.example/pixel?id=42" TargetMode="External"/>'
                '</Relationships>')
        src = _opc(self.tmp / "link.docx", {"word/_rels/document.xml.rels": rels})
        proc = self.run_preview(src, "out.jpg", "--dpi", "30")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with zipfile.ZipFile(self.logs / "soffice.input") as z:
            drawn = z.read("word/_rels/document.xml.rels").decode("utf-8")
        self.assertNotIn("tracker.example", drawn)
        self.assertIn('Target="about:blank"', drawn)


class TestSofficeProcessGroup(PreviewCase):
    """S-20: `soffice` is a launcher (script → oosplash → soffice.bin)."""

    def test_timeout_kills_every_descendant(self) -> None:
        self.env["FAKE_SOFFICE_SLEEP"] = "600"
        src = _opc(self.tmp / "slow.docx")
        proc = self.run_preview(src, "out.jpg", "--soffice-timeout", "2", "--json-errors", timeout=90)
        pid = int((self.logs / "sleep.pid").read_text(encoding="utf-8").strip())
        self.addCleanup(_kill, pid)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("timed out", self.envelope(proc)["error"])
        self.assertTrue(_gone(pid, within=5), "the launcher's child outlived the timeout")

    def test_soffice_reads_dev_null_not_the_callers_stdin(self) -> None:
        self.env["FAKE_SOFFICE_READ_STDIN"] = "1"
        src = _opc(self.tmp / "stdin.docx")
        with subprocess.Popen([sys.executable, str(PREVIEW), str(src), "out.jpg", "--dpi", "30",
                               "--soffice-timeout", "10"], cwd=self.tmp, env=self.env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as proc:
            proc.stdin.write(b"from the caller\n")
            proc.stdin.flush()
            try:
                code = proc.wait(timeout=90)
            finally:
                proc.stdin.close()
            err = proc.stderr.read().decode("utf-8", "replace")
        self.assertEqual(code, 0, err)
        self.assertEqual((self.logs / "soffice.stdin").read_bytes(), b"")


class TestSizeCaps(PreviewCase):
    """S-30: argument ranges and pixel caps, checked before pdftoppm renders."""

    def test_argument_ranges(self) -> None:
        for flag, value, key in (("--dpi", 601, "maximum"), ("--dpi", 0, "minimum"),
                                 ("--max-pages", 0, "minimum"),
                                 ("--label-font-size", 100000, "maximum"),
                                 ("--soffice-timeout", 3000000, "maximum"),
                                 ("--pdftoppm-timeout", 3000000, "maximum")):
            with self.subTest(flag=flag, value=value):
                proc = self.run_preview(self.letter, "out.jpg", flag, value, "--json-errors")
                self.assertEqual(proc.returncode, 2, proc.stderr)
                envelope = self.envelope(proc)
                self.assertEqual(envelope["type"], "InvalidArgument")
                self.assertEqual(envelope["details"]["flag"], flag[2:])
                self.assertIn(key, envelope["details"])
        proc = self.run_preview(self.letter, "out.jpg", "--dpi", "600")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_a_page_over_40_million_pixels_is_refused_before_pdftoppm(self) -> None:
        big = _pdf(self.tmp / "big.pdf", [(6400, 6400)])          # 6400 x 6400 px at 72 dpi
        proc = self.run_preview(big, "out.jpg", "--dpi", "72", "--json-errors")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        envelope = self.envelope(proc)
        self.assertEqual(envelope["type"], "PreviewTooLarge")
        self.assertIn("big.pdf", envelope["error"])
        self.assertEqual(self.tool_argvs("pdftoppm"), [], "pdftoppm rendered the page")
        self.assertFalse((self.tmp / "out.jpg").exists())

    def test_the_media_box_is_measured_not_the_crop_box(self) -> None:
        """pdfinfo's `size` is the CropBox; pdftoppm draws the MediaBox."""
        sneaky = _pdf(self.tmp / "sneaky.pdf", [(6400, 6400)], crop=(72, 72))
        proc = self.run_preview(sneaky, "out.jpg", "--dpi", "72", "--json-errors")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(self.envelope(proc)["type"], "PreviewTooLarge")
        self.assertEqual(self.tool_argvs("pdftoppm"), [])

    def test_max_pages_draws_the_first_pages_and_says_so(self) -> None:
        five = _pdf(self.tmp / "five.pdf", [(612, 792)] * 5)
        proc = self.run_preview(five, "out.jpg", "--dpi", "30", "--cols", "1", "--max-pages", "2")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("5 pages", proc.stderr)
        self.assertIn("1-2", proc.stderr)
        self.assertEqual(self.image_size(self.tmp / "out.jpg"), _grid(*_tile(612, 792, 30), 2, 1))
        (pdftoppm,) = self.tool_argvs("pdftoppm")
        self.assertEqual(pdftoppm[pdftoppm.index("-l") + 1], "2")

    def test_a_normal_file_draws_every_page_without_a_note(self) -> None:
        five = _pdf(self.tmp / "five.pdf", [(612, 792)] * 5)
        proc = self.run_preview(five, "out.jpg", "--dpi", "30")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(self.image_size(self.tmp / "out.jpg"), _grid(*_tile(612, 792, 30), 5, 3))
        self.assertEqual(proc.stdout.strip(), "out.jpg")


@unittest.skipUnless(POPPLER and POSIX, "needs Poppler (pdftoppm, pdfinfo) and a POSIX shell")
class TestGridCapsInProcess(unittest.TestCase):
    """S-30: the grid caps, shrunk so the test renders nothing large."""

    def setUp(self) -> None:
        import preview
        self.preview = preview
        self.tmp = Path(tempfile.mkdtemp(prefix="preview-caps-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pdf = _pdf(self.tmp / "three.pdf", [(612, 792)] * 3)

    def _build(self, **overrides: int) -> None:
        options = dict(cols=1, dpi=30, gap=12, padding=24, label_font_size=14,
                       soffice_timeout=60, pdftoppm_timeout=60)
        options.update(overrides)
        self.preview.build(self.pdf, self.tmp / "out.jpg", **options)

    def test_grid_pixel_cap(self) -> None:
        w, h = _grid(*_tile(612, 792, 30), 3, 1)
        with mock.patch.object(self.preview, "MAX_GRID_PIXELS", w * h - 1):
            with self.assertRaises(self.preview.PreviewTooLarge):
                self._build()
        with mock.patch.object(self.preview, "MAX_GRID_PIXELS", w * h):
            self._build()
        self.assertEqual(self.preview.MAX_GRID_PIXELS, 200_000_000)
        self.assertEqual(self.preview.MAX_PAGE_PIXELS, 40_000_000)

    def test_jpeg_side_cap(self) -> None:
        w, h = _grid(*_tile(612, 792, 30), 3, 1)
        with mock.patch.object(self.preview, "MAX_JPEG_SIDE", h - 1):
            with self.assertRaises(self.preview.PreviewTooLarge):
                self._build()
        self.assertEqual(self.preview.MAX_JPEG_SIDE, 65_500)

    def test_huge_padding_or_columns_refused(self) -> None:
        for overrides in ({"padding": 40_000}, {"cols": 10_000}, {"gap": 70_000, "cols": 2}):
            with self.subTest(**overrides), self.assertRaises(self.preview.PreviewTooLarge):
                self._build(**overrides)
        self.assertFalse((self.tmp / "out.jpg").exists())


@unittest.skipUnless(POPPLER and POSIX, "needs Poppler (pdftoppm, pdfinfo) and a POSIX shell")
class TestOutputIsWrittenSafely(PreviewCase):
    """S-09: no write through a symlink; OUTPUT appears whole or not at all."""

    def test_symlink_output_refused(self) -> None:
        victim = _write_new(self.tmp / "victim.txt", "keep me\n")
        for target in (victim, self.tmp / "missing.txt"):
            with self.subTest(target=target.name):
                link = self.tmp / "out.jpg"
                if link.is_symlink():
                    link.unlink()
                link.symlink_to(target)                    # a link to a file this test owns
                proc = self.run_preview(self.letter, link, "--dpi", "30", "--json-errors")
                self.assertEqual(proc.returncode, 1, proc.stderr)
                envelope = self.envelope(proc)
                self.assertEqual(envelope["type"], "OutputIsSymlink")
                self.assertNotIn(str(self.tmp), envelope["error"])
                self.assertTrue(link.is_symlink())
                self.assertEqual(victim.read_text(encoding="utf-8"), "keep me\n")
                self.assertFalse((self.tmp / "missing.txt").exists())
                self.assertEqual(self.tool_argvs("pdftoppm"), [], "rendered before refusing")

    def test_output_that_names_the_input_is_refused(self) -> None:
        """OUTPUT == INPUT replaced the document with the grid image (exit 6, as every office
        CLI that writes a file refuses it)."""
        src = _opc(self.tmp / "d.vsdx")
        before = src.read_bytes()
        variants = [src, Path("d.vsdx"), Path("./sub/../d.vsdx")]
        if (self.tmp / "D.VSDX").exists():                  # a case-insensitive file system
            variants.append(Path("D.VSDX"))
        for out in variants:
            with self.subTest(out=str(out)):
                proc = self.run_preview(src, out, "--dpi", "30", "--json-errors")
                self.assertEqual(proc.returncode, 6, proc.stderr)
                self.assertEqual(self.envelope(proc)["type"], "SelfOverwriteRefused")
                self.assertEqual(src.read_bytes(), before)
                self.assertIsNone(self.soffice_argv(), "rendered before refusing")

    def test_written_whole_with_default_permissions(self) -> None:
        proc = self.run_preview(self.letter, "sub/out.jpg", "--dpi", "30")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = self.tmp / "sub" / "out.jpg"
        self.assertEqual(out.read_bytes()[:2], b"\xff\xd8")
        self.assertEqual(sorted(p.name for p in out.parent.iterdir()), ["out.jpg"], "temporary file left")
        umask = os.umask(0o022)
        os.umask(umask)
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o666 & ~umask)

    def test_a_failed_write_keeps_the_previous_output(self) -> None:
        import preview
        from PIL import Image
        out = _write_new(self.tmp / "out.jpg", "previous\n")
        tile = self.tmp / "tile.jpg"
        Image.new("RGB", (20, 30), "white").save(tile, "JPEG")

        def half_written(image: object, fp: object, *args: object, **kwargs: object) -> None:
            if isinstance(fp, (str, os.PathLike)):
                with open(fp, "wb") as fh:
                    fh.write(b"partial")
            else:
                fp.write(b"partial")
            raise OSError(28, "No space left on device")

        with mock.patch.object(Image.Image, "save", half_written):
            with self.assertRaises(OSError):
                preview._compose_grid([tile], out, "Page", 3, 12, 24, 14)
        self.assertEqual(out.read_text(encoding="utf-8"), "previous\n")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir() if p.name.startswith(".")), [])


class TestStartsWithoutItsEnvironment(unittest.TestCase):
    """`python3 -I` and a host without the venv or Pillow (F32)."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="preview-isolated-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_isolated_mode_from_another_directory(self) -> None:
        proc = subprocess.run([sys.executable, "-I", str(PREVIEW), "--help"], cwd=self.tmp,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage:", proc.stdout)
        self.assertIn("Exit codes", proc.stdout)

    def _copy_without_venv(self) -> Path:
        scripts = self.tmp / "someskill" / "scripts"
        scripts.mkdir(parents=True)
        for name in ("preview.py", "_venv_bootstrap.py", "_errors.py", "_outside_links.py"):
            shutil.copy(SCRIPTS / name, scripts / name)
        _write_new(scripts / "install.sh", "#!/bin/sh\nexit 0\n", 0o755)
        return scripts / "preview.py"

    def _run_without_pillow(self, *args: str) -> subprocess.CompletedProcess:
        code = ("import runpy, sys; sys.modules['PIL'] = None; "
                "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        return subprocess.run([sys.executable, "-I", "-c", code, str(self._copy_without_venv()), *args],
                              cwd=self.tmp, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)

    def test_help_without_pillow(self) -> None:
        proc = self._run_without_pillow("--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage:", proc.stdout)

    def test_render_without_pillow_names_the_installer(self) -> None:
        proc = self._run_without_pillow("in.pdf", "out.jpg", "--json-errors")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        envelope = json.loads(proc.stderr)
        self.assertEqual(envelope["type"], "MissingDependency")
        self.assertIn("bash scripts/install.sh", envelope["error"])
        self.assertNotIn(str(self.tmp), proc.stderr)

    def test_no_module_level_pillow_import(self) -> None:
        tree = ast.parse(PREVIEW.read_text(encoding="utf-8"))
        for node in tree.body:
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                self.assertNotEqual(name.split(".")[0], "PIL", "PIL imported at module level")


if __name__ == "__main__":
    unittest.main()
