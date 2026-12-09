#!/usr/bin/env python3
"""Render a docx / xlsx / pptx / vsdx / pdf as a single PNG-grid preview.

Pipeline:

    .pdf                 → pdfinfo + pdftoppm (Poppler) → per-page JPEG → PIL grid
    .docx / .xlsx / .pptx → soffice headless --convert-to pdf → above
    .docm / .xlsm / .pptm → same as .x* (read-only)
    .vsdx / .vsdm         → same as .x* (LibreOffice draws Visio pages)

Usage:
    python3 preview.py INPUT OUTPUT.jpg [--cols 3] [--dpi 110]
        [--gap 12] [--padding 24] [--label-font-size 14] [--max-pages 100]
        [--soffice-timeout 240] [--pdftoppm-timeout 60] [--json-errors]

This is the "show me what it looks like" CLI. It is byte-identical in
every skill that CLAUDE.md §2 lists for it; docx is the master. One
installed skill is enough: preview works for every supported format,
whichever skill owns the copy.

Exit codes (the `type` of the `--json-errors` envelope in brackets):

    0  the grid is written; stdout carries its path
    1  INPUT missing or not a regular file [FileNotFound, NotARegularFile];
       a package refused before LibreOffice reads it [UnsafePackage];
       a page or the grid over the limits below [PreviewTooLarge];
       OUTPUT is a symbolic link or a directory [OutputIsSymlink,
       IsADirectoryError]; Pillow missing [MissingDependency];
       LibreOffice or Poppler failed or timed out [PreviewError];
       another I/O error [its OSError class]
    2  usage: an unknown option or a value out of range [UsageError,
       InvalidArgument]; an unsupported extension [UnsupportedFormat]
    3  under an OOXML or Visio name: a CFB container [EncryptedFileError]
       or content that is not an OPC package [NotAnOpcPackage]
    6  OUTPUT names INPUT: the same path, a link to it, a case variant on a
       case-insensitive file system [SelfOverwriteRefused]

A CFB container under an OOXML or Visio name exits 3 with
`EncryptedFileError`: through `office._encryption` in the skills that
ship `office/`, through the standard-library check here otherwise. Under
an OOXML name it is a password-protected package or a renamed legacy
.doc/.xls/.ppt; under a Visio name, a binary .vsd/.vss/.vst or a
rights-managed package.

LibreOffice loads what a document links to (WI-037, `_outside_links.py`).
Before it reads an OOXML or Visio input:

- The input must be an OPC package: a ZIP from its first byte that holds
  `[Content_Types].xml` and no ODF package marker (`mimetype`,
  `META-INF/manifest.xml`). LibreOffice sniffs the real format, so an HTML
  page, flat ODF XML or an ODF package under such a name is drawn as what it
  is; measured on LibreOffice 26.2.4.2, the HTML page and the ODF package
  fetched their http pictures. Exit 3 [NotAnOpcPackage].
- `check_parts` refuses entries compressed with bzip2, LZMA or zstd or
  encrypted, duplicate entry names, a DTD or entity declaration in any part,
  more than 64 MiB in one entry or 256 MiB in all. Exit 1 [UnsafePackage].
- Every external relationship target is cut, hyperlinks included: the
  output is a picture, nobody follows its links.

Limits (S-30): `--dpi` 1..600. The first `--max-pages` pages (default 100)
are drawn; when the document has more, a note on stderr says so. A page may
have at most 40,000,000 pixels at the chosen dpi, measured on the MediaBox,
which pdftoppm draws; the grid at most 200,000,000 pixels and 65,500 pixels
per side (JPEG). A larger request exits 1 [PreviewTooLarge] before pdftoppm
draws anything.

OUTPUT is written to a temporary file in its own directory and moved into
place, so it appears whole or not at all; a symbolic link at OUTPUT is
refused. soffice, pdfinfo and pdftoppm get absolute paths only, so a file
named `--pidfile=x.vsdx` never reads as an option. Every child runs in a
session of its own with stdin on /dev/null; on a timeout its whole process
group is killed, because `soffice` is a launcher (script → oosplash →
soffice.bin). The refusals above name files by basename.

Every child is read as UTF-8, not as whatever the caller's locale codec
happens to be: `soffice` echoes the input path back on stdout, so under
`LC_ALL=C` a non-ASCII filename used to abort the render with a
`UnicodeDecodeError` out of stdlib. See
docs/issues/subprocess-text-decode-locale-class.md.

Requires:
    - LibreOffice (`soffice`) on PATH for OOXML and Visio inputs.
    - Poppler (`pdftoppm`, `pdfinfo`) on PATH for every input.
    - Pillow (Python; bundled in each skill's `requirements.txt`). It is
      imported only to draw, so `--help` works without it.
"""

from __future__ import annotations

import os
import sys

# `python3 -I preview.py` leaves the script's own directory off sys.path, and
# the sibling helpers live there (vsdx2md.py and vsdx_fragment.py do the same).
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import _venv_bootstrap  # noqa: E402  self-bootstrap into scripts/.venv (TASK 019; replicated per CLAUDE.md §2)
_venv_bootstrap.reexec_into_venv(requires=("PIL",), _file=__file__)

import argparse  # noqa: E402
import contextlib  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import zipfile  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import TYPE_CHECKING, BinaryIO, Callable  # noqa: E402

from _errors import add_json_errors_argument, install_human_channel, report_error, write_path_stdout  # noqa: E402
from _outside_links import UnsafePackage, check_parts, without_outside_links  # noqa: E402

if TYPE_CHECKING:  # Pillow is imported where it draws: `--help` must work without it.
    from PIL import ImageFont


SUPPORTED_OOXML = frozenset({".docx", ".xlsx", ".pptx",
                             ".docm", ".xlsm", ".pptm"})
SUPPORTED_VISIO = frozenset({".vsdx", ".vsdm"})
SUPPORTED_PDF = frozenset({".pdf"})
SUPPORTED = SUPPORTED_OOXML | SUPPORTED_VISIO | SUPPORTED_PDF
_DRAWN_BY_SOFFICE = SUPPORTED_OOXML | SUPPORTED_VISIO

# S-30 limits. A page: the cap of the vsdx fragment renderer. The grid: about
# 600 MB as RGB, room for 100 letter, A4 or 16:9 pages at the default 110 dpi.
# A side: the most Pillow's JPEG encoder writes.
MAX_PAGE_PIXELS = 40_000_000
MAX_GRID_PIXELS = 200_000_000
MAX_JPEG_SIDE = 65_500
MAX_DPI = 600
MAX_LABEL_FONT_SIZE = 256
# One day. Beyond ~24 days the selector under communicate() raises OverflowError.
MAX_TIMEOUT = 86_400
DEFAULT_MAX_PAGES = 100

# Compound File Binary signature ([MS-CFB] §2.2): encrypted OOXML and the
# legacy binary formats (.doc/.xls/.ppt/.vsd) all start with it.
_CFB_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_LEGACY_NAME = {".docx": ".doc", ".docm": ".doc", ".xlsx": ".xls", ".xlsm": ".xls",
                ".pptx": ".ppt", ".pptm": ".ppt"}
# A ZIP local file header at offset 0, as LibreOffice's format detection sees it.
_ZIP_SIGNATURE = b"PK\x03\x04"
_ODF_MARKERS = frozenset({"mimetype", "meta-inf/manifest.xml"})
_ASCII_FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

# pdfinfo -box: `Pages:`, then per page `Page N MediaBox: x1 y1 x2 y2` (%8.2f)
# and `Page N rot: R`.
_PAGE_COUNT = re.compile(r"^Pages:\s+(\d+)\s*$", re.MULTILINE)
_NUMBER = r"(-?\d+(?:\.\d+)?)"
_MEDIA_BOX = re.compile(rf"^Page\s+(\d+)\s+MediaBox:\s+{_NUMBER}\s+{_NUMBER}\s+{_NUMBER}\s+{_NUMBER}\s*$",
                        re.MULTILINE)
_ROTATION = re.compile(r"^Page\s+(\d+)\s+rot:\s+(-?\d+)\s*$", re.MULTILINE)


_SOFFICE_LOCATIONS = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/bin/soffice",
    "/usr/local/bin/soffice",
    "/opt/homebrew/bin/soffice",
    "/opt/libreoffice/program/soffice",
)


class PreviewTooLarge(RuntimeError):
    """A page or the grid over the S-30 limits; raised before pdftoppm draws."""


class NotAnOpcPackage(RuntimeError):
    """Content under an OOXML or Visio name that is not an OPC package (S-12)."""


def _find(binary_name: str, fallbacks: tuple[str, ...] = ()) -> str | None:
    found = shutil.which(binary_name)
    if found:
        return found
    for fallback in fallbacks:
        if Path(fallback).is_file():
            return fallback
    return None


def _run_child(cmd: list[str], *, timeout: int,
               env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """Run `cmd` with stdin on /dev/null in a session of its own; `(code, stdout, stderr)`.

    S-20: `subprocess.run(timeout=)` kills the direct child only, and `soffice`
    is a launcher (on Ubuntu a shell script → oosplash → soffice.bin), so the
    converter outlived its own timeout. The child here leads a new process
    group, and a timeout or any interruption (Ctrl-C included) kills the whole
    group. Raises `subprocess.TimeoutExpired` after the kill.
    """
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", env=env, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except BaseException:
        _kill_group(proc)
        raise
    return proc.returncode, out, err


def _kill_group(proc: subprocess.Popen) -> None:
    """SIGKILL the child's process group, then reap the child."""
    if hasattr(os, "killpg"):
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
    else:
        with contextlib.suppress(OSError):
            proc.kill()
    try:
        proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        # A descendant that left the group still holds the pipes: stop reading.
        proc.kill()
        proc.wait()
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


def _opc_refusal(path: Path, suffix: str) -> str | None:
    """The exit-3 message when an OOXML or Visio name holds no OPC package (S-12).

    `without_outside_links` knows OPC relationships only; anything else would
    be drawn by LibreOffice as the format it really is, links and all.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(len(_ZIP_SIGNATURE))
    except OSError:
        return None  # the render reports the read error itself
    reason = None
    if head != _ZIP_SIGNATURE:
        reason = "it is not a ZIP package"
    else:
        try:
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
        except Exception:  # noqa: BLE001 - any failure to list the container refuses it
            reason = "its ZIP container cannot be read"
        else:
            if "[Content_Types].xml" not in names:
                reason = "it holds no [Content_Types].xml"
            elif {name.translate(_ASCII_FOLD) for name in names} & _ODF_MARKERS:
                reason = "it is an ODF package"
    if reason is None:
        return None
    return (f"{path.name}: not a usable {suffix} file: {reason}, so it is not an OPC "
            "package. LibreOffice would draw it as the format it really is, linked "
            f"pictures included. Save it as {suffix} in the application that made it, "
            "then re-run.")


def _convert_via_soffice(src: Path, out_dir: Path, *, timeout: int) -> Path:
    soffice = _find("soffice", _SOFFICE_LOCATIONS)
    if soffice is None:
        raise RuntimeError(
            "soffice (LibreOffice) not found on PATH. Install it: "
            "macOS `brew install --cask libreoffice`, "
            "Debian/Ubuntu `apt install libreoffice`."
        )
    # S-11: pathlib turns `./--x.docx` into `--x.docx`; an absolute path never
    # reads as an option, whatever the file is called.
    src = Path(os.path.abspath(src))
    out_dir = Path(os.path.abspath(out_dir))
    refusal = _opc_refusal(src, src.suffix.lower())
    if refusal is not None:
        raise NotAnOpcPackage(refusal)
    check_parts(src)  # S-04: raises UnsafePackage
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="preview-soffice-") as profile, \
            tempfile.TemporaryDirectory(prefix="preview-input-") as inputs:
        # WI-037: drawing loads external relationship targets (local files,
        # http, UNC). Render a same-named copy whose outside links are cut;
        # hyperlinks too (S-13), since the output is a picture.
        drawable = without_outside_links(src, Path(inputs), keep_hyperlinks=False)
        env = os.environ.copy()
        env.setdefault("SAL_USE_VCLPLUGIN", "svp")
        cmd = [
            soffice,
            "--headless",
            "--norestore",
            "--nologo",
            "--nodefault",
            f"-env:UserInstallation={Path(profile).as_uri()}",
            "--convert-to", "pdf",
            "--outdir", str(out_dir),
            str(drawable),
        ]
        try:
            code, _out, err = _run_child(cmd, timeout=timeout, env=env)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"soffice timed out after {timeout}s") from exc
        if code != 0:
            raise RuntimeError(f"soffice failed (exit {code}): {err.strip() or '(no stderr)'}")
    produced = out_dir / f"{src.stem}.pdf"
    if not produced.is_file():
        raise RuntimeError(f"soffice wrote no PDF for {src.name}")
    return produced


def _pdf_pages(pdf: Path, limit: int, *, timeout: int) -> tuple[int, list[tuple[float, float]]]:
    """`(pages in the PDF, (width, height) in points of pages 1..min(pages, limit))`.

    The MediaBox, not pdfinfo's `size` line: that one is the CropBox, while
    pdftoppm draws the MediaBox (measured: CropBox 72 pt, MediaBox 1440 pt,
    a 1440 px page at 72 dpi). Rotation 90/270 swaps the sides as pdftoppm
    does. The last line of each kind wins, so a document title that spells
    one cannot stand in for the line pdfinfo prints after it.
    """
    pdfinfo = _find("pdfinfo")
    if pdfinfo is None:
        raise RuntimeError(
            "pdfinfo not found on PATH. Install Poppler: "
            "macOS `brew install poppler`, "
            "Debian/Ubuntu `apt install poppler-utils`."
        )
    pdf = Path(os.path.abspath(pdf))
    cmd = [pdfinfo, "-box", "-f", "1", "-l", str(limit), str(pdf)]
    try:
        code, out, err = _run_child(cmd, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"pdfinfo timed out after {timeout}s on {pdf.name}") from exc
    if code != 0:
        raise RuntimeError(f"pdfinfo failed (exit {code}), so pdftoppm cannot render "
                           f"{pdf.name}: {err.strip() or '(no stderr)'}")
    counts = _PAGE_COUNT.findall(out)
    boxes = {int(found[0]): found[1:] for found in _MEDIA_BOX.findall(out)}
    turns = {int(number): int(rot) for number, rot in _ROTATION.findall(out)}
    if not counts:
        raise RuntimeError(f"pdfinfo reported no page count for {pdf.name}")
    total = int(counts[-1])
    pages: list[tuple[float, float]] = []
    for number in range(1, min(total, limit) + 1):
        box = boxes.get(number)
        if box is None:
            raise RuntimeError(f"pdfinfo reported no MediaBox for page {number} of {pdf.name}")
        x1, y1, x2, y2 = (float(value) for value in box)
        width, height = abs(x2 - x1), abs(y2 - y1)
        if turns.get(number, 0) % 180 == 90:
            width, height = height, width
        pages.append((width, height))
    if not pages:
        raise RuntimeError(f"pdftoppm cannot render {pdf.name}: it has no pages")
    return total, pages


def _tile_size(width_pt: float, height_pt: float, dpi: int) -> tuple[int, int]:
    """The pixels pdftoppm draws for a page of this size at `dpi`."""
    return math.ceil(width_pt * dpi / 72), math.ceil(height_pt * dpi / 72)


def _grid_size(tile_w: int, tile_h: int, count: int, cols: int, gap: int,
               padding: int, label_font_size: int) -> tuple[int, int]:
    """Canvas size `_compose_grid` allocates: every cell is the first tile's size."""
    label_h = label_font_size + 10
    rows = (count + cols - 1) // cols
    width = padding * 2 + cols * tile_w + (cols - 1) * gap
    height = padding * 2 + rows * (tile_h + label_h) + (rows - 1) * gap
    return width, height


def _check_grid(width: int, height: int, name: str = "") -> None:
    if width > MAX_JPEG_SIDE or height > MAX_JPEG_SIDE or width * height > MAX_GRID_PIXELS:
        prefix = f"{name}: " if name else ""
        raise PreviewTooLarge(
            f"{prefix}the grid would be {width}x{height} px; it may have at most "
            f"{MAX_GRID_PIXELS:,} px and {MAX_JPEG_SIDE:,} px per side (JPEG). "
            "Lower --dpi, --max-pages, --padding or --gap, or change --cols.")


def _check_budget(name: str, sizes: list[tuple[int, int]], dpi: int, cols: int,
                  gap: int, padding: int, label_font_size: int) -> None:
    """S-30: refuse before pdftoppm allocates a page or Pillow the canvas."""
    for number, (w, h) in enumerate(sizes, start=1):
        if w * h > MAX_PAGE_PIXELS:
            raise PreviewTooLarge(
                f"{name}: page {number} would be {w}x{h} px at --dpi {dpi}; a page may "
                f"have at most {MAX_PAGE_PIXELS:,} px. Lower --dpi.")
    drawn = sum(w * h for w, h in sizes)
    if drawn > MAX_GRID_PIXELS:
        raise PreviewTooLarge(
            f"{name}: {len(sizes)} pages would be {drawn:,} px at --dpi {dpi}; a grid "
            f"may hold at most {MAX_GRID_PIXELS:,} px. Lower --dpi or --max-pages.")
    _check_grid(*_grid_size(*sizes[0], len(sizes), cols, gap, padding, label_font_size), name)


def _render_pdf_to_jpegs(pdf: Path, out_dir: Path, dpi: int,
                          *, timeout: int, last_page: int | None = None) -> list[Path]:
    pdftoppm = _find("pdftoppm")
    if pdftoppm is None:
        raise RuntimeError(
            "pdftoppm not found on PATH. Install Poppler: "
            "macOS `brew install poppler`, "
            "Debian/Ubuntu `apt install poppler-utils`."
        )
    pdf = Path(os.path.abspath(pdf))  # S-11
    prefix = Path(os.path.abspath(out_dir)) / "page"
    cmd = [pdftoppm, "-jpeg", "-r", str(dpi)]
    if last_page is not None:
        cmd += ["-f", "1", "-l", str(last_page)]
    cmd += [str(pdf), str(prefix)]
    # Captured output keeps pdftoppm's diagnostics out of our stderr
    # (otherwise its "Syntax Error: Invalid page count 0" leaks past
    # the JSON envelope and breaks line-based wrappers). The timeout
    # bounds malformed-PDF hangs.
    try:
        code, _out, err = _run_child(cmd, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"pdftoppm timed out after {timeout}s on {pdf.name}") from exc
    if code != 0:
        # A RuntimeError, so main()'s envelope carries the captured stderr.
        raise RuntimeError(f"pdftoppm failed (exit {code}): {err.strip() or '(no stderr)'}")
    files = sorted(
        out_dir.glob("page-*.jpg"),
        key=lambda p: int(re.search(r"(\d+)", p.stem).group(1)),  # type: ignore[union-attr]
    )
    if not files:
        raise RuntimeError(f"pdftoppm produced no images for {pdf.name}")
    return files


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    from PIL import ImageFont

    for candidate in (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial.ttf",
    ):
        if not Path(candidate).is_file():
            continue
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            # File exists but is unreadable / corrupt / wrong format —
            # try the next candidate instead of crashing the preview.
            continue
    # Fallback. Pillow >= 10.1 honours `size=` on `load_default`; older
    # builds ignore it and produce a fixed-size bitmap, which would
    # invalidate `label_h = label_font_size + 10` in the layout math.
    # We try the modern signature first and fall back if Pillow rejects it.
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _label_for(input_path: Path) -> str:
    suffix = input_path.suffix.lower()
    if suffix in {".pptx", ".pptm"}:
        return "Slide"
    if suffix in {".xlsx", ".xlsm"}:
        return "Sheet"
    return "Page"


def _umask() -> int:
    """The process umask; `os` has no getter, so set it and put it back."""
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


def _write_atomic(output: Path, write: Callable[[BinaryIO], object]) -> None:
    """Let `write` fill a temporary file next to OUTPUT, then move it over OUTPUT (S-09).

    `os.replace` swaps the directory entry: a symlink planted at OUTPUT after
    main() checked it is replaced, never followed, and a failed write leaves
    the previous OUTPUT as it was. The file gets the mode a plain `open()`
    gives (0666 less the umask), not mkstemp's 0600.
    """
    fd, temp = tempfile.mkstemp(prefix=".preview-", suffix=".partial", dir=output.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            write(fh)
        os.chmod(temp, 0o666 & ~_umask())
        os.replace(temp, output)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def _compose_grid(
    tiles: list[Path],
    output: Path,
    label_text: str,
    cols: int,
    gap: int,
    padding: int,
    label_font_size: int,
) -> None:
    from PIL import Image, ImageDraw

    with Image.open(tiles[0]) as first:
        thumb_w, thumb_h = first.size
    width, height = _grid_size(thumb_w, thumb_h, len(tiles), cols, gap, padding, label_font_size)
    _check_grid(width, height)  # the drawn tiles, in case they differ from pdfinfo's sizes
    label_h = label_font_size + 10

    canvas = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(canvas)
    font = _load_font(label_font_size)

    for idx, tile in enumerate(tiles):
        row = idx // cols
        col = idx % cols
        x = padding + col * (thumb_w + gap)
        y = padding + row * (thumb_h + label_h + gap)
        # One tile in memory at a time; the canvas is the only large allocation.
        with Image.open(tile) as img:
            canvas.paste(img, (x, y))
        label = f"{label_text} {idx + 1}"
        draw.text((x + 4, y + thumb_h + 2), label,
                  fill="#1f2937", font=font)
    _write_atomic(output, lambda fh: canvas.save(fh, "JPEG", quality=92, optimize=True))


def _cfb_refusal(path: Path, suffix: str) -> str | None:
    """The exit-3 message for a CFB container under an OOXML or Visio name.

    `office._encryption` words it in the skills that ship `office/`; the
    skills without it (pdf, vsdx) and the Visio formats use the 8-byte
    standard-library check, so every copy refuses the same files.
    """
    if suffix in SUPPORTED_OOXML:
        try:
            from office._encryption import (  # type: ignore[import-not-found]
                EncryptedFileError, assert_not_encrypted,
            )
        except ImportError:
            pass
        else:
            try:
                assert_not_encrypted(path)
            except EncryptedFileError as exc:
                return str(exc)
            return None
    try:
        with open(path, "rb") as fh:
            head = fh.read(8)
    except OSError:
        return None  # the render reports the read error itself
    if head != _CFB_SIGNATURE:
        return None
    if suffix in SUPPORTED_VISIO:
        # Visio has no password protection; its CFB causes are those of
        # the vsdx skill's own reader (TASK 032 R1.4).
        return (
            f"{path}: not a usable {suffix} file. The first bytes match the "
            "Compound File Binary (CFB) signature: the file is either a "
            "binary Visio file (.vsd/.vss/.vst), which Visio re-saves as "
            f"{suffix} (File > Save As), OR a rights-managed package, whose "
            "protection its owner removes. Then re-run."
        )
    return (
        f"{path}: not a usable {suffix} file. The first bytes match the "
        "Compound File Binary (CFB) signature: the file is either "
        f"password-protected OR a legacy binary {_LEGACY_NAME[suffix]}. "
        f"Remove the password, or re-save it as {suffix} in the application "
        "that made it, then re-run."
    )


def build(
    input_path: Path,
    output_path: Path,
    *,
    cols: int,
    dpi: int,
    gap: int,
    padding: int,
    label_font_size: int,
    soffice_timeout: int,
    pdftoppm_timeout: int,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> tuple[int, int]:
    """Write the grid of the first `max_pages` pages; return `(pages drawn, pages in all)`."""
    input_path = Path(os.path.abspath(input_path))  # S-11
    suffix = input_path.suffix.lower()
    label = _label_for(input_path)
    with tempfile.TemporaryDirectory(prefix="preview-") as tmp_dir:
        tmp = Path(tmp_dir)
        if suffix in _DRAWN_BY_SOFFICE:
            pdf = _convert_via_soffice(input_path, tmp, timeout=soffice_timeout)
        elif suffix in SUPPORTED_PDF:
            pdf = input_path
        else:
            raise RuntimeError(f"Unsupported input extension: {suffix}")
        total, pages = _pdf_pages(pdf, max_pages, timeout=pdftoppm_timeout)
        sizes = [_tile_size(width, height, dpi) for width, height in pages]
        _check_budget(input_path.name, sizes, dpi, cols, gap, padding, label_font_size)
        tiles = _render_pdf_to_jpegs(pdf, tmp, dpi, timeout=pdftoppm_timeout,
                                     last_page=len(pages))
        _compose_grid(tiles, output_path, label,
                      cols, gap, padding, label_font_size)
    return len(pages), total


_EPILOG = """\
Exit codes: 0 written, its path on stdout; 1 failure (FileNotFound,
NotARegularFile, UnsafePackage, PreviewTooLarge, OutputIsSymlink,
MissingDependency, PreviewError, I/O); 2 usage (UsageError, InvalidArgument,
UnsupportedFormat); 3 a CFB container or content that is not an OPC package
under an OOXML or Visio name (EncryptedFileError, NotAnOpcPackage); 6 OUTPUT
names INPUT (SelfOverwriteRefused).
Limits: a page at most 40,000,000 px at --dpi; the grid at most
200,000,000 px and 65,500 px per side.
"""


def main(argv: list[str] | None = None) -> int:
    install_human_channel()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog=_EPILOG,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cols", type=int, default=3)
    parser.add_argument("--dpi", type=int, default=110,
                        help=f"Resolution, 1..{MAX_DPI}. Default 110.")
    parser.add_argument("--gap", type=int, default=12)
    parser.add_argument("--padding", type=int, default=24)
    parser.add_argument("--label-font-size", type=int, default=14,
                        help=f"1..{MAX_LABEL_FONT_SIZE}. Default 14.")
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES,
                        help="Draw at most this many pages, the first ones; a note "
                             "on stderr says when the document has more. "
                             f"Default {DEFAULT_MAX_PAGES}.")
    parser.add_argument("--soffice-timeout", type=int, default=240,
                        help="Timeout (seconds) for the OOXML/Visio→PDF "
                             "conversion via LibreOffice. Increase for "
                             "very large decks. Ignored on .pdf input. "
                             "Default 240.")
    parser.add_argument("--pdftoppm-timeout", type=int, default=60,
                        help="Timeout (seconds) for each Poppler step "
                             "(pdfinfo, then the PDF→JPEG rasterization). "
                             "Bounds hangs on malformed PDFs. Default 60.")
    add_json_errors_argument(parser)
    args = parser.parse_args(argv)
    je = args.json_errors

    # Validate numeric arguments before they reach PIL / pdftoppm —
    # otherwise cols=0 is a ZeroDivisionError, label-font-size<=0 is a
    # PIL ValueError, dpi<=0 is a pdftoppm internal error, a timeout past
    # ~24 days an OverflowError, all leaking tracebacks past the JSON
    # envelope; and a huge dpi or label size exhausts memory (S-30).
    for name, value, minimum, maximum in (
        ("cols", args.cols, 1, None),
        ("dpi", args.dpi, 1, MAX_DPI),
        ("gap", args.gap, 0, None),
        ("padding", args.padding, 0, None),
        ("label-font-size", args.label_font_size, 1, MAX_LABEL_FONT_SIZE),
        ("max-pages", args.max_pages, 1, None),
        ("soffice-timeout", args.soffice_timeout, 1, MAX_TIMEOUT),
        ("pdftoppm-timeout", args.pdftoppm_timeout, 1, MAX_TIMEOUT),
    ):
        if value < minimum:
            return report_error(
                f"--{name} must be >= {minimum} (got {value})",
                code=2, error_type="InvalidArgument",
                details={"flag": name, "value": value, "minimum": minimum},
                json_mode=je,
            )
        if maximum is not None and value > maximum:
            return report_error(
                f"--{name} must be <= {maximum} (got {value})",
                code=2, error_type="InvalidArgument",
                details={"flag": name, "value": value, "maximum": maximum},
                json_mode=je,
            )

    try:
        from PIL import UnidentifiedImageError
    except ImportError:
        # The venv exists but lacks Pillow (without a venv, _venv_bootstrap
        # has already said so).
        return report_error(
            "Pillow is not importable: run bash scripts/install.sh in the skill "
            "directory, then re-run",
            code=1, error_type="MissingDependency", json_mode=je,
        )

    if args.input.exists() and not args.input.is_file():
        return report_error(
            f"Input is not a regular file: {args.input}",
            code=1, error_type="NotARegularFile",
            details={"path": str(args.input)}, json_mode=je,
        )
    if not args.input.is_file():
        return report_error(
            f"Input not found: {args.input}",
            code=1, error_type="FileNotFound",
            details={"path": str(args.input)}, json_mode=je,
        )

    suffix = args.input.suffix.lower()
    if suffix not in SUPPORTED:
        return report_error(
            f"Unsupported input extension: {suffix}. "
            f"Supported: {sorted(SUPPORTED)}",
            code=2, error_type="UnsupportedFormat",
            details={"path": str(args.input), "suffix": suffix},
            json_mode=je,
        )

    # Encrypted/legacy CFB pre-flight for OOXML and Visio inputs: exit 3
    # in every copy, never an opaque soffice failure (see _cfb_refusal).
    # Then S-12: anything else that is not an OPC package, also exit 3.
    if suffix in _DRAWN_BY_SOFFICE:
        refusal = _cfb_refusal(args.input, suffix)
        if refusal is not None:
            return report_error(
                refusal, code=3, error_type="EncryptedFileError",
                details={"path": str(args.input)}, json_mode=je,
            )
        refusal = _opc_refusal(args.input, suffix)
        if refusal is not None:
            return report_error(
                refusal, code=3, error_type="NotAnOpcPackage",
                details={"file": args.input.name}, json_mode=je,
            )

    # OUTPUT that names INPUT would replace the document with the picture. realpath
    # collapses `missing-dir/..` as the parent mkdir below will; samefile catches
    # links, hard links and case variants.
    try:
        names_input = os.path.samefile(os.path.realpath(args.output), args.input)
    except OSError:
        names_input = False
    if names_input:
        return report_error(
            f"OUTPUT would overwrite INPUT: {args.input.name}",
            code=6, error_type="SelfOverwriteRefused",
            details={"file": args.input.name}, json_mode=je,
        )

    # S-09: never write through a link; checked before any work is done.
    if os.path.islink(args.output):
        return report_error(
            f"OUTPUT is a symbolic link: {args.output.name}. preview writes a regular "
            "file only; remove the link or choose another OUTPUT.",
            code=1, error_type="OutputIsSymlink",
            details={"file": args.output.name}, json_mode=je,
        )
    if args.output.is_dir():
        return report_error(
            f"OUTPUT is a directory: {args.output.name}",
            code=1, error_type="IsADirectoryError",
            details={"file": args.output.name}, json_mode=je,
        )

    # Ensure output's parent dir exists — the temporary file is created
    # there, and FileNotFoundError would otherwise bypass the JSON
    # envelope as a Python traceback.
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return report_error(
            f"Cannot create output directory {args.output.parent}: {exc}",
            code=1, error_type=type(exc).__name__,
            details={"path": str(args.output.parent)}, json_mode=je,
        )

    try:
        shown, total = build(args.input, args.output,
                             cols=args.cols, dpi=args.dpi, gap=args.gap,
                             padding=args.padding,
                             label_font_size=args.label_font_size,
                             soffice_timeout=args.soffice_timeout,
                             pdftoppm_timeout=args.pdftoppm_timeout,
                             max_pages=args.max_pages)
    except NotAnOpcPackage as exc:
        return report_error(str(exc), code=3, error_type="NotAnOpcPackage",
                            details={"file": args.input.name}, json_mode=je)
    except UnsafePackage as exc:
        return report_error(str(exc), code=1, error_type="UnsafePackage",
                            details={"file": args.input.name}, json_mode=je)
    except PreviewTooLarge as exc:
        return report_error(str(exc), code=1, error_type="PreviewTooLarge",
                            details={"file": args.input.name}, json_mode=je)
    except RuntimeError as exc:
        return report_error(str(exc), code=1, error_type="PreviewError",
                            json_mode=je)
    except subprocess.CalledProcessError as exc:
        return report_error(f"External tool failed: {exc}",
                            code=1, error_type="ExternalToolError",
                            json_mode=je)
    except UnidentifiedImageError as exc:
        # pdftoppm produced something Pillow can't decode — corrupt
        # JPEG, partial write, exotic format. Wrap so the envelope
        # contract survives.
        return report_error(
            f"Cannot decode rendered tile: {exc}",
            code=1, error_type="UnidentifiedImageError",
            json_mode=je,
        )
    except OSError as exc:
        # PermissionError, disk-full ENOSPC, FileNotFoundError on a
        # vanished tmp dir, etc. Catch broad OSError last so the more
        # specific handlers above stay authoritative.
        return report_error(
            f"I/O error during preview: {exc}",
            code=1, error_type=type(exc).__name__, json_mode=je,
        )
    if total > shown:
        print(f"Note: {args.input.name} has {total} pages; the grid shows pages 1-{shown}. "
              "Raise --max-pages to see more.", file=sys.stderr)
    # MACHINE channel: callers capture this path. Byte-exact, not
    # locale-encoded and not transliterated. See write_path_stdout.
    write_path_stdout(args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
