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
points at `about:blank`. Hyperlinks are kept: they are not fetched while
drawing, and the PDF should still link where the document links.

Rules, per relationship in every `.rels` part:

- `Type` ending in `/hyperlink` → kept as is.
- `TargetMode="External"` → `Target="about:blank"`.
- an Internal target that is not a part name (a URI scheme such as
  `file:`/`http:`, or `//host`, or `\\\\host`) → `about:blank` as well.
- a `.rels` part that cannot be read safely (not well-formed, a DTD or
  entity declaration, over 32 MiB) → replaced by an empty
  `<Relationships/>`: the drawing may lose pictures, it never fetches.

Honest scope: only OPC relationships are covered. Field codes that fetch by
themselves (`INCLUDEPICTURE`, `INCLUDETEXT`, `LINK`) and ODF `xlink:href`
links are not relationships and are left alone.

Stdlib only: replicated byte-identically with `preview.py` across the docx,
xlsx, pptx and pdf skills (docx is the master; CLAUDE.md §2), and used by
`_soffice.py` in the three OOXML skills.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr

__all__ = ["DRAWN_FORMATS", "draws", "is_drawn_format", "without_outside_links"]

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


def _cut(rels: bytes) -> bytes | None:
    """Return the rewritten `.rels` bytes, or None when nothing needs cutting."""
    if len(rels) > _MAX_RELS_BYTES or b"<!DOCTYPE" in rels or b"<!ENTITY" in rels:
        return _EMPTY_RELS
    try:
        root = ElementTree.fromstring(rels)
    except ElementTree.ParseError:
        return _EMPTY_RELS
    entries = [el for el in root if el.tag.rsplit("}", 1)[-1] == "Relationship"]
    changed = False
    for el in entries:
        if el.get("Type", "").rstrip("/").endswith("/hyperlink"):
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


def without_outside_links(package: str | Path, workdir: str | Path) -> Path:
    """Return a path LibreOffice may draw without loading outside targets.

    `package` itself when it is not a ZIP package or has nothing to cut;
    otherwise a copy at `workdir/<same name>` (same name, so LibreOffice's
    output is named as before). `package` is never modified.
    """
    package = Path(package)
    if not package.is_file() or not zipfile.is_zipfile(package):
        return package
    with zipfile.ZipFile(package) as src:
        replaced: dict[str, bytes] = {}
        for info in src.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".rels"):
                continue
            if info.file_size > _MAX_RELS_BYTES:
                replaced[info.filename] = _EMPTY_RELS
                continue
            try:
                data = src.read(info)
            except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
                data = None
            new = _EMPTY_RELS if data is None else _cut(data)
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
