#!/usr/bin/env python3
"""TASK 032: Render the part of a Visio page around chosen shapes as a PNG.

    vsdx_fragment.py INPUT OUTPUT.png --shapes ID[,ID...] [--page N] [--margin IN]
                     [--dpi N] [--no-outline] [--soffice-timeout SEC] [--json-errors]

Pipeline: ``vsdx2md`` reads the graph of page N and the boxes of the chosen shapes. A
temporary copy of the drawing holds page N alone; it is written from the file ``vsdx2md``
opened and checked, never from a second open of INPUT (review S-32). The copy must pass
``_outside_links.check_parts`` (no DTD or entity declaration in any entry, S-04) and has its
outside links and hyperlink targets cut (WI-037). LibreOffice converts it to a one-page PDF;
``pdftoppm`` renders only the crop rectangle; Pillow outlines each chosen shape.

Each tool runs in a session of its own; on a timeout the whole process group is killed, so
no ``soffice.bin`` outlives the run (S-20, F29).

Page numbers. ``--page N`` is the page number ``vsdx2md.py`` prints: the position in
``pages.xml``, background pages included. The copy keeps page N alone, without its
background page (R8.4, D17), so the picture does not depend on the order in which a
LibreOffice version writes pages. Page-number fields in the picture count within that copy.
A background page is refused: it is drawn under each page that names it.

Exit codes: 0 success · 1 ``BadInput``, ``ToolMissing``, ``RenderFailed``,
``OutputWriteFailed``, ``InternalError`` · 2 usage · 3 ``LegacyOrProtectedFile`` · 6
``SelfOverwriteRefused``. stdout carries the output path (``write_path_stdout``). When stdout
is closed, the PNG stays and the run exits 1 with ``OutputWriteFailed`` (R8.13, D18).
Messages name files by basename only.

Requires LibreOffice (``soffice``), Poppler (``pdftoppm``, ``pdfinfo``) and Pillow (the skill
venv). Each tool is looked up on PATH, then in the usual install locations (R8.15). Pillow is
imported when the picture is drawn, so ``--help`` works without the venv (F32).
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # scripts/
import _venv_bootstrap  # noqa: E402

_venv_bootstrap.reexec_into_venv(requires=("PIL",), _file=__file__)

import argparse  # noqa: E402
import copy  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import xml.etree.ElementTree as ET  # noqa: E402
from pathlib import Path  # noqa: E402

import _errors  # noqa: E402
from _outside_links import check_parts, without_outside_links  # noqa: E402
from vsdx2md import model as m  # noqa: E402
from vsdx2md.cli import resolve_input, resolve_output, write_atomic  # noqa: E402
from vsdx2md.exceptions import BadInput, _AppError  # noqa: E402
from vsdx2md.graph import build_drawing  # noqa: E402
from vsdx2md.package import NS_R, NS_V, R_ID, V, Package, display_name, open_drawing  # noqa: E402

OUTLINE = (225, 29, 72)            # #e11d48
MAX_PIXELS = 40_000_000            # a larger fragment needs a lower --dpi
_SOFFICE_LOCATIONS = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/bin/soffice",
    "/usr/local/bin/soffice",
    "/opt/homebrew/bin/soffice",
    "/opt/libreoffice/program/soffice",
)
_POPPLER_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/opt/local/bin")
_PAGE_SIZE = re.compile(r"Page\s+1\s+size:\s+([\d.]+)\s+x\s+([\d.]+)\s+pts")
_PAGE_COUNT = re.compile(r"^Pages:\s+(\d+)\s*$", re.MULTILINE)


class ToolMissing(_AppError):
    """LibreOffice or Poppler is not installed."""

    CODE = 1


class RenderFailed(_AppError):
    """LibreOffice or Poppler failed on this drawing."""

    CODE = 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vsdx_fragment.py",
        description="TASK 032: Render the part of a Visio page around chosen shapes as a PNG.",
        epilog="IDs and page numbers are the ones vsdx2md.py prints (#<ID>, 'Page N').",
    )
    p.add_argument("INPUT", help="The .vsdx / .vsdm drawing.")
    p.add_argument("OUTPUT", help="The PNG to write.")
    p.add_argument("--shapes", required=True, metavar="ID[,ID...]",
                   help="Shape IDs of elements, links or containers on the page.")
    p.add_argument("--page", type=int, default=1, metavar="N",
                   help="Page number as vsdx2md.py prints it (default: 1).")
    p.add_argument("--margin", type=float, default=0.5, metavar="IN",
                   help="Margin around the shapes, in inches (default: 0.5).")
    p.add_argument("--dpi", type=int, default=150, metavar="N",
                   help="Resolution, 10..600 (default: 150).")
    p.add_argument("--no-outline", action="store_true",
                   help="Do not outline the chosen shapes.")
    p.add_argument("--soffice-timeout", type=int, default=240, metavar="SEC",
                   help="Timeout of the LibreOffice conversion (default: 240).")
    _errors.add_json_errors_argument(p)
    return p


def _find(name: str, fallbacks: tuple[str, ...] = ()) -> str | None:
    """``name`` on PATH, else the first executable file among ``fallbacks``."""
    found = shutil.which(name)
    if found:
        return found
    return next((f for f in fallbacks if os.path.isfile(f) and os.access(f, os.X_OK)), None)


def _poppler(name: str) -> str | None:
    return _find(name, tuple(f"{d}/{name}" for d in _POPPLER_DIRS))


def _kill_group(proc: subprocess.Popen) -> None:
    """Kill ``proc`` and everything it started: it leads a session of its own."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, AttributeError):
        proc.kill()


def _run(cmd: list[str], timeout: int, what: str,
         env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run ``cmd`` in a new session; ``RenderFailed`` on a timeout or a non-zero exit.

    A timeout kills the process group, not only the direct child: ``soffice`` is a wrapper
    whose ``soffice.bin`` would otherwise run on (S-20, F29).
    """
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", env=env, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except BaseException as exc:
        _kill_group(proc)
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:    # a descendant left the group and holds a pipe
            proc.kill()
            proc.wait()
        if isinstance(exc, subprocess.TimeoutExpired):
            raise RenderFailed(f"{what} timed out after {timeout} s") from exc
        raise
    if proc.returncode != 0:
        raise RenderFailed(f"{what} failed (exit {proc.returncode})")
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _boxes(page: m.Page, ids: list[str]) -> dict[str, m.BBox]:
    """Box of every requested ID: element, container, or the segment of a link."""
    known: dict[str, m.BBox] = {e.id: e.bbox for e in page.elements}
    known.update({c.id: c.bbox for c in page.containers})
    for lk in page.links:
        xs, ys = (lk.source.x, lk.target.x), (lk.source.y, lk.target.y)
        known.setdefault(lk.id, (min(xs), min(ys), max(xs), max(ys)))
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise BadInput(f"page {page.index}: no element, link or container with ID "
                       + ", ".join(f"#{i}" for i in unknown),
                       details={"page": page.index, "unknown": unknown})
    return {i: known[i] for i in ids}


def _pick_page(drawing: m.Drawing, n: int, name: str) -> m.Page:
    """Page ``n`` (1-based, pages.xml order); a background page is refused (R8.5)."""
    if not 1 <= n <= len(drawing.pages):
        raise BadInput(f"{name}: no page {n}; the drawing has {len(drawing.pages)}",
                       details={"page": n, "pages": len(drawing.pages)})
    page = drawing.pages[n - 1]
    if page.background:
        raise BadInput(f"{name}: page {n} is a background page; it is drawn under the pages "
                       "that use it — choose one of those", details={"page": n})
    return page


def _pages_xml(pages: ET.Element, index: int) -> bytes:
    """``pages.xml`` holding page ``index`` (1-based) alone, without its ``BackPage`` (R8.4).

    The names keep Visio's spelling: elements without a prefix, relationship IDs as ``r:id``.
    Measured on LibreOffice 26.2: the ``ns0:``/``ns1:`` prefixes that ElementTree invents
    give an empty page. The two declarations are plain attributes, so ElementTree's
    process-wide prefix registry stays untouched. Only the kept children are copied, once
    each (review PERF-17: removing the other pages one by one was quadratic).
    """
    root = ET.Element(pages.tag, dict(pages.attrib))
    root.text = pages.text
    position = 0
    for child in pages:
        if child.tag == V + "Page":
            position += 1
            if position != index:
                continue
            kept = copy.deepcopy(child)
            kept.attrib.pop("BackPage", None)
        else:
            kept = copy.deepcopy(child)
        root.append(kept)
    for el in root.iter():
        if isinstance(el.tag, str) and el.tag.startswith(V):
            el.tag = el.tag[len(V):]
        rid = el.attrib.pop(R_ID, None)
        if rid is not None:
            el.set("r:id", rid)
    root.set("xmlns", NS_V)
    root.set("xmlns:r", NS_R)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _drawable_copy(pkg: Package, document_part: str, page_index: int, suffix: str,
                   workdir: Path, name: str) -> Path:
    """The copy LibreOffice draws: page ``page_index`` alone, checked, outside links cut.

    Written from ``pkg``'s open file (S-32). A DTD, an entity declaration or an unbounded
    entry anywhere in it is ``BadInput`` (S-04): LibreOffice parses parts ``vsdx2md`` never
    reads, such as ``docProps``.
    """
    pages_part = pkg.part_name(pkg.first_target(document_part, "/pages") or "") or ""
    one_page = workdir / "page" / f"drawing{suffix}"
    one_page.parent.mkdir(parents=True, exist_ok=True)
    pkg.copy_to(one_page, {pages_part: _pages_xml(pkg.xml(pages_part), page_index)})
    try:
        check_parts(one_page)
        return without_outside_links(one_page, workdir / "cut", keep_hyperlinks=False)
    except ValueError as exc:                          # _outside_links.UnsafePackage
        reason = str(exc).removeprefix(f"{one_page.name}: ")
        raise BadInput(f"{name}: {reason}", details={"filename": name}) from exc


def _to_pdf(drawable: Path, out_dir: Path, timeout: int) -> Path:
    soffice = _find("soffice", _SOFFICE_LOCATIONS)
    if soffice is None:
        raise ToolMissing("soffice (LibreOffice) not found. Install it: macOS `brew install "
                          "--cask libreoffice`, Debian/Ubuntu `apt install libreoffice`.")
    with tempfile.TemporaryDirectory(prefix="vsdx-fragment-profile-",
                                     ignore_cleanup_errors=True) as profile:
        env = os.environ.copy()
        env.setdefault("SAL_USE_VCLPLUGIN", "svp")
        _run([soffice, "--headless", "--norestore", "--nologo", "--nodefault",
              f"-env:UserInstallation={Path(profile).as_uri()}", "--convert-to", "pdf",
              "--outdir", str(out_dir), str(drawable)], timeout, "LibreOffice", env)
    pdf = out_dir / f"{drawable.stem}.pdf"
    if not pdf.is_file():
        raise RenderFailed("LibreOffice produced no PDF")
    return pdf


def _pdf_page_size(pdf: Path) -> tuple[float, float]:
    """Size in inches of the only page of ``pdf``; another page count is ``RenderFailed``."""
    pdfinfo = _poppler("pdfinfo")
    if pdfinfo is None:
        raise ToolMissing("pdfinfo (Poppler) not found. Install it: macOS `brew install "
                          "poppler`, Debian/Ubuntu `apt install poppler-utils`.")
    try:
        r = _run([pdfinfo, "-f", "1", "-l", "1", str(pdf)], 60, "pdfinfo")
    except RenderFailed as exc:
        raise RenderFailed("pdfinfo could not read the PDF that LibreOffice wrote") from exc
    count, found = _PAGE_COUNT.search(r.stdout), _PAGE_SIZE.search(r.stdout)
    if count is None or found is None:
        raise RenderFailed("pdfinfo could not read the PDF that LibreOffice wrote")
    if count.group(1) != "1":
        raise RenderFailed(f"LibreOffice wrote {count.group(1)} PDF pages for a copy that "
                           "holds one page", details={"pdf_pages": int(count.group(1))})
    width, height = float(found.group(1)) / 72.0, float(found.group(2)) / 72.0
    if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
        raise RenderFailed("pdfinfo reported a page without a usable size")
    return width, height


def _render(pdf: Path, dpi: int, crop: tuple[int, int, int, int], out: Path) -> Path:
    pdftoppm = _poppler("pdftoppm")
    if pdftoppm is None:
        raise ToolMissing("pdftoppm (Poppler) not found. Install it: macOS `brew install "
                          "poppler`, Debian/Ubuntu `apt install poppler-utils`.")
    x, y, w, h = crop
    _run([pdftoppm, "-f", "1", "-l", "1", "-r", str(dpi), "-x", str(x), "-y", str(y),
          "-W", str(w), "-H", str(h), "-png", "-singlefile", str(pdf), str(out)], 120,
         "pdftoppm")
    png = out.with_suffix(".png")
    if not png.is_file():
        raise RenderFailed("pdftoppm produced no image")
    return png


def _check_pixels(name: str, width: int, height: int) -> None:
    """R8.9: refuse a crop above ``MAX_PIXELS``; checked on the page size and on the PDF."""
    if width * height > MAX_PIXELS:
        raise BadInput(f"{name}: the fragment would be {width}×{height} px; lower --dpi "
                       "or choose fewer shapes", details={"width": width, "height": height})


def _crop_pixels(box: tuple[float, float, float, float], page: tuple[float, float],
                 pdf: tuple[float, float], dpi: int, name: str
                 ) -> tuple[int, int, int, int, float, float]:
    """``(left, top, width, height, sx, sy)`` of ``box`` (page inches) on the PDF page.

    Inches of the Visio page become pixels of the PDF page: equal sizes give the identity, a
    PDF page of another size is taken as the same page scaled. A page without a size in the
    drawing takes the PDF's (F39). The crop is clamped to the PDF page and is at least one
    pixel each way: ``pdftoppm -W 0`` means "to the page edge" (S-19).
    """
    (x0, y0, x1, y1), (pw, ph) = box, pdf
    width_in = page[0] if page[0] > 0 else pw
    height_in = page[1] if page[1] > 0 else ph
    sx, sy = pw / width_in * dpi, ph / height_in * dpi
    page_w, page_h = math.ceil(pw * dpi), math.ceil(ph * dpi)
    left = min(max(math.floor(x0 * sx), 0), page_w)
    top = min(max(math.floor((height_in - y1) * sy), 0), page_h)
    right = min(max(math.ceil(x1 * sx), 0), page_w)
    bottom = min(max(math.ceil((height_in - y0) * sy), 0), page_h)
    if right - left < 1 or bottom - top < 1:
        raise BadInput(f"{name}: the chosen shapes cover less than one pixel of the drawn page; "
                       "the page size in the drawing does not match the page LibreOffice drew",
                       details={"crop": [left, top, right - left, bottom - top]})
    _check_pixels(name, right - left, bottom - top)
    return left, top, right - left, bottom - top, sx, sy


def fragment(input_path: Path, output_path: Path, ids: list[str], page_no: int,
             margin: float, dpi: int, outline: bool, timeout: int) -> None:
    name = display_name(input_path)
    suffix = input_path.suffix.lower() if input_path.suffix.lower() in (".vsdx", ".vsdm") \
        else ".vsdx"
    with tempfile.TemporaryDirectory(prefix="vsdx-fragment-", ignore_cleanup_errors=True) as tmp:
        tmpdir = Path(tmp)
        pkg, doc = open_drawing(input_path)
        try:
            drawing = build_drawing(pkg, doc, only=page_no)
            page = _pick_page(drawing, page_no, name)
            boxes = _boxes(page, ids)
            x0 = max(min(b[0] for b in boxes.values()) - margin, 0.0)
            y0 = max(min(b[1] for b in boxes.values()) - margin, 0.0)
            x1 = max(b[2] for b in boxes.values()) + margin
            y1 = max(b[3] for b in boxes.values()) + margin
            if page.width > 0 and page.height > 0:
                x1, y1 = min(x1, page.width), min(y1, page.height)
            if x1 <= x0 or y1 <= y0:
                raise BadInput(f"{name}: the chosen shapes lie outside page {page_no}",
                               details={"page": page_no})
            _check_pixels(name, math.ceil((x1 - x0) * dpi), math.ceil((y1 - y0) * dpi))
            drawable = _drawable_copy(pkg, doc, page.index, suffix, tmpdir, name)
        finally:
            pkg.close()
        pdf = _to_pdf(drawable, tmpdir, timeout)
        pdf_size = _pdf_page_size(pdf)
        left, top, width, height, sx, sy = _crop_pixels(
            (x0, y0, x1, y1), (page.width, page.height), pdf_size, dpi, name)
        png = _render(pdf, dpi, (left, top, width, height), tmpdir / "crop")
        from PIL import Image, ImageDraw            # the venv's; imported late for --help (F32)
        with Image.open(png) as im:
            image = im.convert("RGB")
        if outline:
            draw = ImageDraw.Draw(image)
            line = max(2, dpi // 75)
            height_in = page.height if page.height > 0 else pdf_size[1]
            for b in boxes.values():
                rect = (math.floor(b[0] * sx) - left, math.floor((height_in - b[3]) * sy) - top,
                        math.ceil(b[2] * sx) - left, math.ceil((height_in - b[1]) * sy) - top)
                draw.rectangle(rect, outline=OUTLINE, width=line)
        write_atomic(output_path, lambda fp: image.save(fp, "PNG"), input_path)


def main(argv: list[str] | None = None) -> int:
    _errors.install_human_channel()
    parser = build_parser()
    args = parser.parse_args(argv)
    json_mode = bool(args.json_errors)
    for flag, value, low, high in (("page", args.page, 1, None), ("dpi", args.dpi, 10, 600),
                                   ("margin", args.margin, 0, 100),
                                   ("soffice-timeout", args.soffice_timeout, 1, None)):
        if value < low or (high is not None and value > high) or value != value:
            parser.error(f"--{flag} must be within {low}..{high if high is not None else '∞'}")
    ids = [x.strip().lstrip("#") for x in args.shapes.split(",") if x.strip().lstrip("#")]
    if not ids:
        parser.error("--shapes needs at least one shape ID")
    if args.OUTPUT == "-":
        parser.error("OUTPUT must be a file: stdout carries the path of the PNG (F21)")
    try:
        input_path, name = resolve_input(args.INPUT)
        output_path = resolve_output(input_path, args.OUTPUT, name)
        fragment(input_path, output_path, list(dict.fromkeys(ids)), args.page, args.margin,
                 args.dpi, not args.no_outline, args.soffice_timeout)
    except _AppError as exc:
        return _errors.report_error(str(exc), code=exc.CODE, error_type=exc.error_type,
                                    details=exc.details, json_mode=json_mode, stream=sys.stderr)
    except OSError as exc:
        fname = display_name(Path(os.fsdecode(exc.filename))) if exc.filename else ""
        return _errors.report_error(
            f"I/O error{': ' + fname if fname else ''}: {exc.strerror or type(exc).__name__}",
            code=1, error_type="OutputWriteFailed", details={"filename": fname},
            json_mode=json_mode, stream=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - terminal catch-all; the message carries no path
        return _errors.report_error(f"Internal error: {type(exc).__name__}", code=1,
                                    error_type="InternalError", json_mode=json_mode,
                                    stream=sys.stderr)
    try:
        _errors.write_path_stdout(args.OUTPUT)
    except OSError as exc:
        # R8.13, D18: the PNG is complete and stays; only its path is lost. A closed stdout
        # (`>&-`) arrives here as BrokenPipeError("stdout is closed").
        _errors.abandon_stdout()
        return _errors.report_error(
            f"the PNG was written, but stdout refused its path: "
            f"{exc.strerror or type(exc).__name__}", code=1, error_type="OutputWriteFailed",
            json_mode=json_mode, stream=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
