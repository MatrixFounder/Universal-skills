"""Open a Visio drawing package (.vsdx / .vsdm) with the standard library only.

A Visio 2013+ drawing is an OPC package: a ZIP whose parts are found through relationship
parts (``_rels/*.rels``), never through fixed names. This module owns the untrusted-input
boundary:

* a CFB container (binary ``.vsd``, or a rights-managed package) → ``LegacyOrProtectedFile``;
* not a ZIP, no Visio document, no pages → ``BadInput``;
* a part that declares a DOCTYPE → ``BadInput`` (OPC parts never carry one, and refusing it
  closes the entity-expansion class before expat sees the bytes). A part in UTF-16 is refused
  as well: Visio writes UTF-8 only, and a byte search for ``<!DOCTYPE`` cannot see a UTF-16
  declaration;
* a file above ``MAX_TOTAL_BYTES`` on disk, an end record that declares more than
  ``MAX_ENTRIES`` entries, or a central directory above ``MAX_DIRECTORY_BYTES`` → ``BadInput``
  before ``zipfile`` opens the file: ``zipfile`` reads the whole central directory and builds
  one object per entry (measured: 1.9 s and 640 MB for one million entries);
* a part above ``MAX_PART_BYTES`` or a package above ``MAX_TOTAL_BYTES`` of decompressed
  bytes → ``BadInput``. The package limit is checked against the sizes the ZIP declares when
  the package opens. A running total of the inflated bytes repeats it as a second guard;
  ``zipfile`` stops each member at its declared size, so that guard does not fire through
  ``zipfile``. A part is read up to its declared size plus one byte: deflate then inflates no
  more than that;
* an entry packed with a method other than stored or deflated, or encrypted → ``BadInput``
  before any entry is read: ``zipfile`` inflates bzip2, LZMA and zstd entries without an
  output limit, so a few KB could inflate to gigabytes;
* two entries whose names differ at most in ASCII case → ``BadInput``: OPC part names are
  case-insensitive, and two readers could pick different entries;
* a part with more than ``MAX_PART_ELEMENTS`` XML elements, parts with more than
  ``MAX_ELEMENTS`` in total, or elements nested deeper than ``MAX_DEPTH`` → ``BadInput``,
  counted while parsing: a parsed element costs about 20 times its bytes, and deep nesting
  would exhaust the recursion of the graph walk.

The file is opened once; ``zipfile`` reads the handle the checks read. Parts are read lazily
and cached; nothing is extracted to disk. A part name matches an entry name without regard to
ASCII case, and a relationship target is percent-decoded when only its decoded form names an
entry.
"""
from __future__ import annotations

import os
import posixpath
import re
import struct
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from .exceptions import BadInput, LegacyOrProtectedFile
from .sanitize import single_line

CFB_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_PART_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_ENTRIES = 10_000
MAX_DIRECTORY_BYTES = 4 * 1024 * 1024   # 10 000 entries of 150 bytes take 1.5 MiB
MAX_PART_ELEMENTS = 2_000_000          # about 64 MiB of 32-byte <Cell/> elements
MAX_ELEMENTS = 4_000_000               # all parsed parts together
MAX_DEPTH = 200                        # XML nesting; a group level takes two (Shape, Shapes)
_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
_CHUNK = 1 << 20

_END = b"PK\x05\x06"                    # end of central directory record, 22 bytes
_END64_LOCATOR = b"PK\x06\x07"          # ZIP64 locator, 20 bytes, right before the end record
_END64 = b"PK\x06\x06"                  # ZIP64 end record, 56 bytes, right before the locator

NS_V = "http://schemas.microsoft.com/office/visio/2012/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PR = "http://schemas.openxmlformats.org/package/2006/relationships"
V = "{%s}" % NS_V
R_ID = "{%s}id" % NS_R

_DOCTYPE = re.compile(rb"<!DOCTYPE", re.IGNORECASE)
_WIDE_BOMS = (b"\xff\xfe", b"\xfe\xff")


def end_record(fp, size: int) -> tuple[int, int] | None:
    """``(entries, central-directory bytes)`` as the ZIP end record declares them.

    Finds the record the way ``zipfile`` does: at the last 22 bytes when it has no comment,
    otherwise at the last signature within the final 64 KiB. A ZIP64 record replaces the
    values: ``zipfile`` reads it right before the locator up to Python 3.14.0, and at the
    locator's offset after gh-139700. Both places are read and the larger values win, so the
    limits hold for either reader. ``None`` when there is no record; ``zipfile`` then refuses
    the file itself.
    """
    if size < 22:
        return None
    fp.seek(size - 22)
    tail = fp.read(22)
    at, base = (0, size - 22) if tail[:4] == _END and tail[-2:] == b"\0\0" else (-1, 0)
    if at < 0:
        base = max(size - 22 - 0xFFFF, 0)
        fp.seek(base)
        tail = fp.read(size - base)
        at = tail.rfind(_END)
        if at < 0 or len(tail) - at < 22:
            return None
    entries, directory = struct.unpack_from("<HI", tail, at + 10)
    end_at = base + at
    if end_at >= 20 + 56:
        fp.seek(end_at - 20)
        locator = fp.read(20)
        if locator[:4] == _END64_LOCATOR:
            found = []
            last = end_at - 20 - 56                 # the latest place a record can start
            for pos in {last, struct.unpack_from("<Q", locator, 8)[0]}:
                if 0 <= pos <= last:
                    fp.seek(pos)
                    record = fp.read(56)
                    if record[:4] == _END64:
                        found.append(struct.unpack_from("<QQ", record, 32))
            if found:
                entries = max(f[0] for f in found)
                directory = max(f[1] for f in found)
    return entries, directory


def display_name(path: Path) -> str:
    """Basename of ``path`` safe to print and to encode as UTF-8.

    POSIX file names are bytes; Python carries an undecodable byte as a lone surrogate, which
    no UTF-8 writer accepts. Such bytes become U+FFFD in every message and in the output.
    Control characters (ESC sequences, bidi overrides) are removed and line breaks become
    spaces: the name reaches terminals and one-line messages.
    """
    return single_line(os.fsencode(path.name).decode("utf-8", "replace"))


@dataclass(frozen=True)
class Rel:
    """One relationship: its id, its type URI and the package part it targets."""

    rid: str
    type: str
    target: str
    external: bool


def rels_part_of(part: str) -> str:
    """``visio/document.xml`` → ``visio/_rels/document.xml.rels``; ``""`` → ``_rels/.rels``."""
    folder, name = posixpath.split(part)
    return posixpath.join(folder, "_rels", name + ".rels")


class Package:
    """Lazy, size-limited reader over the parts of one ZIP package."""

    def __init__(self, path: Path) -> None:
        self.name = display_name(path)
        self._read_total = 0
        self._elements = 0
        self._xml: dict[str, ET.Element] = {}
        self._sizes: dict[str, int] = {}
        self._rels: dict[str, list[Rel]] = {}
        self._rids: dict[str, dict[str, str]] = {}
        try:
            self._fp = open(path, "rb")
        except OSError as exc:
            raise BadInput(f"{self.name}: cannot read the file ({exc.strerror or 'I/O error'})",
                           details={"filename": self.name}) from exc
        try:
            self._open()
        except BaseException:
            self._fp.close()
            raise

    def _open(self) -> None:
        fp = self._fp
        try:
            head = fp.read(len(CFB_SIGNATURE))
            size = os.fstat(fp.fileno()).st_size
            directory = None
            if head != CFB_SIGNATURE and size <= MAX_TOTAL_BYTES:
                directory = end_record(fp, size)
        except OSError as exc:
            raise BadInput(f"{self.name}: cannot read the file ({exc.strerror or 'I/O error'})",
                           details={"filename": self.name}) from exc
        if head == CFB_SIGNATURE:
            raise LegacyOrProtectedFile(
                f"{self.name}: a binary Visio file (.vsd/.vss/.vst), which Visio re-saves as "
                ".vsdx (File > Save As > Visio Drawing), or a rights-managed package, whose "
                "protection its owner removes",
                details={"filename": self.name},
            )
        if size > MAX_TOTAL_BYTES:
            raise BadInput(f"{self.name}: file exceeds {MAX_TOTAL_BYTES // (1024 * 1024)} MiB",
                           details={"filename": self.name, "bytes": size})
        if directory is not None and directory[0] > MAX_ENTRIES:
            raise BadInput(
                f"{self.name}: {directory[0]} ZIP entries exceed the limit of {MAX_ENTRIES}",
                details={"filename": self.name, "entries": directory[0]},
            )
        if directory is not None and directory[1] > MAX_DIRECTORY_BYTES:
            raise BadInput(
                f"{self.name}: the ZIP central directory exceeds "
                f"{MAX_DIRECTORY_BYTES // (1024 * 1024)} MiB",
                details={"filename": self.name, "directory_bytes": directory[1]},
            )
        try:
            fp.seek(0)
            self._zip = zipfile.ZipFile(fp)
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            raise BadInput(
                f"{self.name}: not a Visio drawing package (not a ZIP archive)",
                details={"filename": self.name},
            ) from exc
        infos = self._zip.infolist()
        if len(infos) > MAX_ENTRIES:
            self._zip.close()
            raise BadInput(
                f"{self.name}: {len(infos)} ZIP entries exceed the limit of {MAX_ENTRIES}",
                details={"filename": self.name, "entries": len(infos)},
            )
        if sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
            self._zip.close()
            raise BadInput(
                f"{self.name}: package exceeds {MAX_TOTAL_BYTES // (1024 * 1024)} MiB "
                "uncompressed",
                details={"filename": self.name},
            )
        self._infos: dict[str, zipfile.ZipInfo] = {}
        self._by_key: dict[str, str] = {}
        for i in infos:
            if i.flag_bits & 0x1:
                self._zip.close()
                raise BadInput(f"{self.name}: an encrypted ZIP entry (not a Visio drawing)",
                               details={"filename": self.name})
            if i.compress_type not in _METHODS:
                self._zip.close()
                raise BadInput(
                    f"{self.name}: a ZIP entry uses compression method {i.compress_type}; "
                    "Visio writes stored and deflated entries only",
                    details={"filename": self.name})
            key = _key(i.filename)
            if key in self._by_key:
                self._zip.close()
                raise BadInput(f"{self.name}: duplicate ZIP entry names (differing at most in "
                               "letter case)", details={"filename": self.name})
            self._by_key[key] = i.filename
            self._infos[i.filename] = i
        self._names = set(self._infos)

    def close(self) -> None:
        try:
            self._zip.close()
        finally:
            self._fp.close()

    def __enter__(self) -> "Package":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ raw access
    def part_name(self, part: str) -> str | None:
        """The entry name ``part`` names: exact, then ASCII case, then percent-decoded."""
        if part in self._names:
            return part
        found = self._by_key.get(_key(part))
        if found is None and "%" in part:
            found = self._by_key.get(_key(unquote(part)))
        return found

    def has(self, part: str) -> bool:
        return self.part_name(part) is not None

    def read(self, part: str) -> bytes:
        """Inflate one part, enforcing the per-part and per-package limits."""
        name = self.part_name(part)
        if name is None:
            raise BadInput(f"{self.name}: missing package part {part}",
                           details={"filename": self.name, "part": part})
        part = name
        info = self._infos[part]
        try:
            with self._zip.open(info) as fp:
                data = fp.read(min(info.file_size, MAX_PART_BYTES) + 1)
        except Exception as exc:  # noqa: BLE001 - BadZipFile (CRC), zlib.error, unknown method
            raise BadInput(f"{self.name}: damaged ZIP entry {part}",
                           details={"filename": self.name, "part": part}) from exc
        if len(data) > MAX_PART_BYTES:
            raise BadInput(
                f"{self.name}: part {part} exceeds {MAX_PART_BYTES // (1024 * 1024)} MiB "
                "uncompressed",
                details={"filename": self.name, "part": part},
            )
        self._read_total += len(data)
        self._sizes[part] = len(data)
        if self._read_total > MAX_TOTAL_BYTES:
            raise BadInput(
                f"{self.name}: package exceeds {MAX_TOTAL_BYTES // (1024 * 1024)} MiB "
                "uncompressed",
                details={"filename": self.name},
            )
        return data

    def size(self, part: str) -> int:
        """Decompressed bytes of a part already read (0 when it was not read)."""
        return self._sizes.get(self.part_name(part) or part, 0)

    def xml(self, part: str) -> ET.Element:
        """Parse one XML part (cached). DOCTYPE and malformed XML raise ``BadInput``."""
        part = self.part_name(part) or part
        if part in self._xml:
            return self._xml[part]
        data = self.read(part)
        if data[:2] in _WIDE_BOMS or b"\x00" in data[:4]:
            raise BadInput(f"{self.name}: part {part} is not UTF-8 encoded XML",
                           details={"filename": self.name, "part": part})
        if _DOCTYPE.search(data):
            raise BadInput(f"{self.name}: part {part} declares a DOCTYPE",
                           details={"filename": self.name, "part": part})
        root = self._parse(part, data)
        self._xml[part] = root
        return root

    def forget(self, part: str) -> None:
        """Drop a parsed part from the cache (a page, once its graph is built)."""
        self._xml.pop(self.part_name(part) or part, None)

    def copy_to(self, dst: Path, replace: dict[str, bytes]) -> None:
        """Write a copy of the package to ``dst``, ``replace`` mapping entry names to contents.

        The entries come from the file this package opened and checked, never from a second
        open of the path, which another process may have replaced since (review S-32). Every
        entry is deflated and dated 1980-01-01; a damaged entry raises ``BadInput``.
        """
        with zipfile.ZipFile(dst, "w") as out:
            for info in self._zip.infolist():
                entry = zipfile.ZipInfo(info.filename, (1980, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                if info.filename in replace:
                    out.writestr(entry, replace[info.filename])
                    continue
                with out.open(entry, "w") as writer:
                    try:
                        reader = self._zip.open(info)
                    except Exception as exc:  # noqa: BLE001 - as in read()
                        raise self._damaged(info.filename) from exc
                    with reader:
                        while True:
                            try:
                                chunk = reader.read(_CHUNK)
                            except Exception as exc:  # noqa: BLE001 - CRC, zlib.error
                                raise self._damaged(info.filename) from exc
                            if not chunk:
                                break
                            writer.write(chunk)

    def _damaged(self, part: str) -> BadInput:
        return BadInput(f"{self.name}: damaged ZIP entry {part}",
                        details={"filename": self.name, "part": part})

    def _parse(self, part: str, data: bytes) -> ET.Element:
        """Parse ``data``, counting elements and nesting while expat runs."""
        parser = ET.XMLPullParser(events=("start", "end"))
        root = None
        count = depth = 0
        try:
            for off in range(0, len(data), _CHUNK):
                parser.feed(data[off:off + _CHUNK])
                for event, el in parser.read_events():
                    if event == "end":
                        depth -= 1
                        continue
                    if root is None:
                        root = el
                    count += 1
                    depth += 1
                    if depth > MAX_DEPTH:
                        raise BadInput(
                            f"{self.name}: part {part} has elements nested deeper than "
                            f"{MAX_DEPTH} levels", details={"filename": self.name, "part": part})
                if count > MAX_PART_ELEMENTS or self._elements + count > MAX_ELEMENTS:
                    raise BadInput(
                        f"{self.name}: part {part} brings the drawing over the limit of "
                        f"{min(MAX_PART_ELEMENTS, MAX_ELEMENTS)} XML elements per part or "
                        f"{MAX_ELEMENTS} in all", details={"filename": self.name, "part": part})
            parser.close()
            for event, el in parser.read_events():
                if root is None and event == "start":
                    root = el
        except (ET.ParseError, ValueError, LookupError) as exc:
            # ValueError: a multi-byte encoding expat cannot use; LookupError: an unknown one.
            raise BadInput(f"{self.name}: part {part} is not well-formed XML",
                           details={"filename": self.name, "part": part}) from exc
        if root is None:
            raise BadInput(f"{self.name}: part {part} is not well-formed XML",
                           details={"filename": self.name, "part": part})
        self._elements += count
        return root

    # ------------------------------------------------------------------ relationships
    def rels(self, part: str) -> list[Rel]:
        """Relationships whose source is ``part`` (``""`` = the package root)."""
        if part in self._rels:
            return self._rels[part]
        rp = rels_part_of(part)
        out: list[Rel] = []
        rids: dict[str, str] = {}
        if self.has(rp):
            base = posixpath.dirname(part)
            for r in self.xml(rp).findall("{%s}Relationship" % NS_PR):
                target = r.get("Target") or ""
                external = (r.get("TargetMode") or "").lower() == "external"
                if not external:
                    target = target.lstrip("/") if target.startswith("/") else \
                        posixpath.normpath(posixpath.join(base, target))
                    target = self.part_name(target) or target
                rel = Rel(r.get("Id") or "", r.get("Type") or "", target, external)
                out.append(rel)
                if not external:
                    rids.setdefault(rel.rid, target)
        self._rels[part] = out
        self._rids[part] = rids
        return out

    def rel_target(self, part: str, rid: str) -> str | None:
        """Target of the first internal relationship with id ``rid`` (a dict lookup)."""
        if part not in self._rids:
            self.rels(part)
        return self._rids[part].get(rid)

    def first_target(self, part: str, type_suffix: str) -> str | None:
        """Target of the first internal relationship whose type ends with ``type_suffix``."""
        for r in self.rels(part):
            if not r.external and r.type.endswith(type_suffix):
                return r.target
        return None


def _key(name: str) -> str:
    """Entry-name key: OPC part names compare without regard to ASCII case."""
    return name.translate(_ASCII_LOWER)


_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def open_drawing(path: Path) -> tuple[Package, str]:
    """Open ``path`` and return ``(package, document_part)``; raise on a non-drawing."""
    pkg = Package(path)
    try:
        doc = pkg.first_target("", "/document")
        if not doc or not pkg.has(doc) or not _key(doc).startswith("visio/"):
            raise BadInput(f"{pkg.name}: no Visio document part (not a .vsdx/.vsdm drawing)",
                           details={"filename": pkg.name})
    except BaseException:
        pkg.close()
        raise
    return pkg, doc
