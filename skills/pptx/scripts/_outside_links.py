"""Cut an OOXML package's outside links before LibreOffice draws it (WI-037).

When LibreOffice renders a document (`--convert-to pdf|png|…`) it loads the
targets of the package's external relationships. Measured 2026-11-28 on
LibreOffice 26.2.4.2:

- a picture linked as `Target="file:///…/x.png" TargetMode="External"` is
  read from the local disk and embedded in the PDF;
- the same picture linked as `http://127.0.0.1:<port>/x.png` is fetched over
  the network (two GET requests) and embedded.

So rendering a document received from someone else can copy local files into
the output, or make requests on the reader's behalf (UNC paths on Windows add
NTLM credential leaks). `without_outside_links()` returns a copy of the
package in which every external relationship that LibreOffice would LOAD
points at `about:blank`. Hyperlinks are kept by default: they are not fetched
while drawing, and a PDF should still link where the document links. A
caller whose output is a picture passes `keep_hyperlinks=False`: nobody can
follow a link in a JPEG, so the link target is cut like the rest.

Rules, per relationship in every `.rels` part:

- `Type` ending in `/hyperlink` → kept as is (unless `keep_hyperlinks=False`).
- `TargetMode="External"` → `Target="about:blank"`.
- an Internal target that is not a part name (a URI scheme such as
  `file:`/`http:`, or `//host`, or `\\\\host`) → `about:blank` as well.
- a `.rels` part that cannot be read safely (not well-formed, a DTD or
  entity declaration, UTF-16 or UTF-32 text, over 32 MiB) → replaced by an
  empty `<Relationships/>`: the drawing may lose pictures, it never fetches.
  UTF-16/UTF-32 is recognised by a byte-order mark or a NUL in the first four
  bytes; the DTD search is a byte search, which such text would slip past.

The container is vetted before any entry is read. `zipfile` inflates bzip2
(12), LZMA (14) and zstd (93) entries with no output limit
(`ZipExtFile._read1`), so a few-KB entry can become gigabytes in one call. An
entry with any method other than stored (0) or deflated (8), or with the
encryption flag, raises `UnsafePackage` (a `ValueError`). LibreOffice reads
neither kind either.

`check_parts()` is the stricter pre-flight of a renderer that hands every part
to LibreOffice (`preview.py`). Besides the methods above it refuses duplicate
entry names (compared ASCII case-insensitively, as OPC compares part names)
and any entry that carries `<!DOCTYPE` or `<!ENTITY` in UTF-8, UTF-16 or
UTF-32 spelling: OPC forbids DTDs in package XML. It streams each entry in
1 MiB chunks and stops once one entry inflates past 64 MiB or all of them past
256 MiB. Honest scope: an SVG picture saved with the SVG 1.1 `<!DOCTYPE>`
(older Illustrator/Inkscape exports) and a package whose media exceed those
caps are refused too.

Honest scope: only OPC relationships are covered. Field codes that fetch by
themselves (`INCLUDEPICTURE`, `INCLUDETEXT`, `LINK`) and ODF `xlink:href`
links are not relationships and are left alone.

Stdlib only: replicated byte-identically with `preview.py` into every skill
that CLAUDE.md §2 lists for it (docx is the master). Used by `preview.py`,
by `_soffice.py` where a skill ships one, and by the vsdx fragment renderer.
"""

from __future__ import annotations

import re
import shutil
import struct
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr

__all__ = ["DRAWN_FORMATS", "UnsafePackage", "check_parts", "draws", "is_drawn_format",
           "without_outside_links"]

# Output filters for which LibreOffice lays out and paints the document.
DRAWN_FORMATS = frozenset({
    "pdf", "png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff", "webp",
    "svg", "eps", "emf", "wmf", "html", "xhtml",
})

_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_EMPTY_RELS = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{_RELS_NS}"/>'.encode()
_BLANK = "about:blank"
_MAX_RELS_BYTES = 32 * 1024 * 1024
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
_ATTR_ORDER = ("Id", "Type", "Target", "TargetMode")
# UTF-16 LE/BE byte-order marks; the UTF-32 LE mark starts with the first,
# the UTF-32 BE mark (00 00 FE FF) is caught by the NUL test.
_WIDE_BOMS = (b"\xff\xfe", b"\xfe\xff")

# The only entries `zipfile` inflates with a bounded output.
_SAFE_METHODS = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_METHOD_NAMES = {zipfile.ZIP_BZIP2: "bzip2", zipfile.ZIP_LZMA: "LZMA", 93: "zstd", 99: "AES"}
# check_parts(): streaming caps and chunk size (module constants, so tests can shrink them).
_MAX_PART_BYTES = 64 * 1024 * 1024
_MAX_TOTAL_BYTES = 256 * 1024 * 1024
_CHUNK = 1024 * 1024
# A DTD or entity declaration in every Unicode spelling an XML parser detects by itself.
_DECLARATIONS = tuple(marker.encode(codec) for marker in ("<!DOCTYPE", "<!ENTITY")
                      for codec in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"))
_OVERLAP = max(len(marker) for marker in _DECLARATIONS) - 1
_ASCII_FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
# What reading a damaged entry raises, besides UnsafePackage's own ValueError.
_READ_ERRORS = (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError,
                ValueError, zlib.error, struct.error)


class UnsafePackage(ValueError):
    """A ZIP package that must not be read here or handed to LibreOffice.

    The message is one line and names the package by its basename only.
    """


def _entry(name: str) -> str:
    """An entry name as it may appear in a one-line message: ASCII, quoted."""
    return ascii(name)


def _refuse_unbounded(package: Path, infos: list[zipfile.ZipInfo]) -> None:
    """S-01: refuse every entry `zipfile` would inflate without a limit, before any is read."""
    for info in infos:
        if info.flag_bits & 0x1:
            raise UnsafePackage(f"{package.name}: entry {_entry(info.filename)} is encrypted")
        if info.compress_type not in _SAFE_METHODS:
            method = _METHOD_NAMES.get(info.compress_type, "an unsupported method")
            raise UnsafePackage(
                f"{package.name}: entry {_entry(info.filename)} is compressed with {method} "
                f"({info.compress_type}); only stored (0) and deflated (8) entries are read")


def check_parts(package: str | Path) -> None:
    """Raise `UnsafePackage` unless every part of the ZIP `package` may reach LibreOffice.

    Refused: an entry compressed with a method other than stored or deflated, or
    encrypted (checked before any entry is read); two entries with the same name,
    compared ASCII case-insensitively as OPC compares part names; an entry whose
    bytes hold `<!DOCTYPE` or `<!ENTITY` in UTF-8, UTF-16 or UTF-32 spelling; an
    entry that inflates past 64 MiB, or entries that inflate past 256 MiB in all;
    a container that cannot be read. Each entry is streamed in `_CHUNK` pieces
    with an overlap, so a marker split across two pieces is still found. A file
    that is not a ZIP returns without a verdict: the caller decides about it.
    """
    package = Path(package)
    if not package.is_file() or not zipfile.is_zipfile(package):
        return
    name = package.name
    try:
        with zipfile.ZipFile(package) as zf:
            infos = zf.infolist()
            _refuse_unbounded(package, infos)
            seen: dict[str, str] = {}
            declared = 0
            for info in infos:
                key = info.filename.translate(_ASCII_FOLD)
                if key in seen:
                    raise UnsafePackage(f"{name}: entries {_entry(seen[key])} and "
                                        f"{_entry(info.filename)} name the same part")
                seen[key] = info.filename
                declared += info.file_size
                _check_size(name, info, info.file_size, declared)
            total = 0
            for info in infos:
                total = _scan(zf, info, name, total)
    except UnsafePackage:
        raise
    except _READ_ERRORS as exc:
        raise UnsafePackage(
            f"{name}: the ZIP container cannot be read ({type(exc).__name__})") from exc


def _check_size(name: str, info: zipfile.ZipInfo, part: int, total: int) -> None:
    if part > _MAX_PART_BYTES:
        raise UnsafePackage(f"{name}: entry {_entry(info.filename)} inflates to more than "
                            f"{_MAX_PART_BYTES >> 20} MiB")
    if total > _MAX_TOTAL_BYTES:
        raise UnsafePackage(f"{name}: the entries inflate to more than "
                            f"{_MAX_TOTAL_BYTES >> 20} MiB in all")


def _scan(zf: zipfile.ZipFile, info: zipfile.ZipInfo, name: str, total: int) -> int:
    """Stream one entry; return the running total of inflated bytes."""
    part = 0
    tail = b""
    with zf.open(info) as fh:
        while True:
            chunk = fh.read(_CHUNK)
            if not chunk:
                return total
            part += len(chunk)
            total += len(chunk)
            _check_size(name, info, part, total)
            window = tail + chunk
            if any(marker in window for marker in _DECLARATIONS):
                raise UnsafePackage(f"{name}: entry {_entry(info.filename)} holds a DTD or "
                                    "entity declaration, which OPC packages must not")
            tail = window[-_OVERLAP:]


def is_drawn_format(target_format: str) -> bool:
    """True for a `--convert-to` value LibreOffice renders (`pdf`, `png:…`)."""
    return target_format.split(":", 1)[0].strip().lower() in DRAWN_FORMATS


def draws(args: list[str]) -> bool:
    """True when soffice `args` convert to a drawn format."""
    for flag, value in zip(args, args[1:]):
        if str(flag) in ("--convert-to", "-convert-to"):
            return is_drawn_format(str(value))
    return False


def _outside(target: str) -> bool:
    target = target.strip()
    return bool(_SCHEME_RE.match(target)) or target.startswith(("//", "\\\\"))


def _cut(rels: bytes, *, keep_hyperlinks: bool = True) -> bytes | None:
    """Return the rewritten `.rels` bytes, or None when nothing needs cutting."""
    if (len(rels) > _MAX_RELS_BYTES or rels[:2] in _WIDE_BOMS or b"\x00" in rels[:4]
            or b"<!DOCTYPE" in rels or b"<!ENTITY" in rels):
        return _EMPTY_RELS
    try:
        root = ElementTree.fromstring(rels)
    except ElementTree.ParseError:
        return _EMPTY_RELS
    entries = [el for el in root if el.tag.rsplit("}", 1)[-1] == "Relationship"]
    changed = False
    for el in entries:
        if keep_hyperlinks and el.get("Type", "").rstrip("/").endswith("/hyperlink"):
            continue
        external = el.get("TargetMode", "Internal").strip().lower() == "external"
        if (external or _outside(el.get("Target", ""))) and el.get("Target") != _BLANK:
            el.set("Target", _BLANK)
            changed = True
    if not changed:
        return None
    # Serialised by hand: the format is flat, and ElementTree would rename
    # the default namespace to `ns0:`.
    lines = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             f'<Relationships xmlns="{_RELS_NS}">']
    for el in entries:
        names = [n for n in _ATTR_ORDER if n in el.attrib]
        names += sorted(n for n in el.attrib if n not in _ATTR_ORDER and not n.startswith("{"))
        attrs = "".join(f" {n}={quoteattr(el.get(n))}" for n in names)
        lines.append(f"<Relationship{attrs}/>")
    lines.append("</Relationships>")
    return "".join(lines).encode("utf-8")


def without_outside_links(package: str | Path, workdir: str | Path, *,
                          keep_hyperlinks: bool = True) -> Path:
    """Return a path LibreOffice may draw without loading outside targets.

    `package` itself when it is not a ZIP package or has nothing to cut;
    otherwise a copy at `workdir/<same name>` (same name, so LibreOffice's
    output is named as before). `package` is never modified.

    Raises `UnsafePackage` before any entry is read when an entry is
    compressed with a method other than stored or deflated, or is encrypted.
    `keep_hyperlinks=False` cuts hyperlink targets as well: for outputs that
    are pictures, where a link cannot be followed anyway.
    """
    package = Path(package)
    if not package.is_file() or not zipfile.is_zipfile(package):
        return package
    with zipfile.ZipFile(package) as src:
        _refuse_unbounded(package, src.infolist())
        replaced: dict[str, bytes] = {}
        for info in src.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".rels"):
                continue
            if info.file_size > _MAX_RELS_BYTES:
                replaced[info.filename] = _EMPTY_RELS
                continue
            try:
                data = src.read(info)
            except (zipfile.BadZipFile, OSError, RuntimeError, ValueError, zlib.error):
                data = None
            new = _EMPTY_RELS if data is None else _cut(data, keep_hyperlinks=keep_hyperlinks)
            if new is not None:
                replaced[info.filename] = new
        if not replaced:
            return package
        workdir = Path(workdir)
        workdir.mkdir(parents=True, exist_ok=True)
        copy = workdir / package.name
        with zipfile.ZipFile(copy, "w") as dst:
            for info in src.infolist():
                entry = zipfile.ZipInfo(info.filename, info.date_time)
                if info.filename in replaced:
                    entry.compress_type = zipfile.ZIP_DEFLATED
                    dst.writestr(entry, replaced[info.filename])
                    continue
                entry.compress_type = info.compress_type
                big = info.file_size >= zipfile.ZIP64_LIMIT
                with src.open(info) as reader, dst.open(entry, "w", force_zip64=big) as writer:
                    shutil.copyfileobj(reader, writer)
    return copy
