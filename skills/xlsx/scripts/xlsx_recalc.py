#!/usr/bin/env python3
"""Force formula recalculation in an .xlsx via headless LibreOffice.

Why this is needed: `openpyxl` saves formulas as *strings* with no
cached value. Consumers that read the file with `data_only=True` see
`None` until some spreadsheet engine opens and resaves the workbook.

How it works: LibreOffice recalculates a COPY. The workbook is
converted with `soffice --convert-to` into a temp directory while the
throwaway LibreOffice profile is seeded with `OOXMLRecalcMode=0`
("recalculate always on load"), so missing AND stale cached values are
both recomputed. The copy is then VERIFIED: if it contains formula
cells and none of them came back with a cached value, the script exits
non-zero instead of pretending success.

Only the computed values go into the workbook itself (WI-035): for
every formula cell of the ORIGINAL package, the `<v>` and the `t`
attribute are replaced with what LibreOffice computed; every other byte
of the worksheet and every other part of the package is copied
unchanged. Threaded comments, the person list, charts, styles, slicers
and everything else LibreOffice would drop or rewrite stay as they
were. Cells of an array formula's range that the package has no `<c>`
element for are added with their value and no style.

Formulas LibreOffice cannot evaluate keep the value they held and are
listed as `not_computed`:

- a reference to another workbook (`[1]Sheet!A1`, or a defined name
  that resolves to one) — never overwritten, whatever LibreOffice
  made of it;
- a formula LibreOffice evaluates to `#NAME?` (a function it lacks)
  while the file held a non-error value. Without a previous value
  LibreOffice's `#NAME?` is written, and `--scan-errors` reports it.

A formula that depends on a `not_computed` cell gets LibreOffice's
value, often an error; `--scan-errors` reports it.

Honest scope — the workbook is written the old way, as LibreOffice
re-saved it (parts LibreOffice does not keep are lost), with a note on
stderr, when the values cannot be spliced in: the input's macro-enabled
state differs from the output extension (`.xlsm` → `.xlsx` or back), a
worksheet part is not UTF-8 or declares a DTD, or the package is in
Strict OOXML.

History: the previous implementation drove a one-shot StarBasic macro
(`macro:///Standard.Module1.RecalcAndSave`) installed into a second
user profile passed via `-env:UserInstallation=`. LibreOffice 26.2
honours only the FIRST `-env:UserInstallation=` argument and drops
CLI macro dispatch on cold profiles, so the macro never ran — soffice
exited 0, the script printed "Recalculated.", and every formula cell
silently stayed `None`. The `--convert-to` path has no macro-security
or profile-ordering surface and behaves deterministically. Until
WI-035 the script then REPLACED the workbook with LibreOffice's output,
which deleted `xl/threadedComments*.xml` and `xl/persons/personList.xml`
and rewrote every sheet, style and chart part.

After recalculation the script (optionally) scans every cell for
formula errors (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`,
`#NUM!`, `#NULL!`) and reports them.

Usage:
    python3 xlsx_recalc.py input.xlsx [--output out.xlsx]
                                       [--timeout 120]
                                       [--scan-errors]
                                       [--json]

If `--output` is omitted, the input file is rewritten in place. Every
write goes through a temp file and `os.replace`: on any failure the
destination is left as it was.
"""

from __future__ import annotations

import _venv_bootstrap  # self-bootstrap into scripts/.venv (TASK 019; replicated per CLAUDE.md §2)
_venv_bootstrap.reexec_into_venv(requires=("defusedxml",), _file=__file__)

import argparse
import bisect
import html
import math
import os
import posixpath
import re
import shutil
import sys
import tempfile
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.parsers import expat
from xml.sax.saxutils import escape as xml_escape

from defusedxml.ElementTree import fromstring as defused_fromstring  # type: ignore
from defusedxml.ElementTree import iterparse as defused_iterparse  # type: ignore
from openpyxl import load_workbook  # type: ignore

from _errors import add_json_errors_argument, install_human_channel, report_error, write_json_stdout
from _soffice import SofficeError, convert_to as soffice_convert_to
from office._encryption import EncryptedFileError, assert_not_encrypted
from office._macros import MACRO_EXTENSIONS, is_macro_enabled_file, warn_if_macros_will_be_dropped


# Written into the throwaway profile that `_soffice.run` owns.
# OOXMLRecalcMode=0 → "Recalculate always" when loading Excel formats;
# LibreOffice's default keeps whatever cached values are in the file,
# so a stale (wrong) cache would survive a plain --convert-to pass.
RECALC_PROFILE_SEED = {
    "user/registrymodifications.xcu": (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry"'
        ' xmlns:xs="http://www.w3.org/2001/XMLSchema">\n'
        ' <item oor:path="/org.openoffice.Office.Calc/Formula/Load">'
        '<prop oor:name="OOXMLRecalcMode" oor:op="fuse">'
        "<value>0</value></prop></item>\n"
        "</oor:items>\n"
    ),
}

ERROR_TOKENS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}


class RecalcVerificationError(RuntimeError):
    """soffice exited 0 but the output workbook was not recalculated."""


class RecalcSpliceError(RuntimeError):
    """The computed values cannot be written into the workbook; nothing was written."""


class SpliceUnsupported(RecalcSpliceError):
    """The package cannot be edited byte-level; recalc falls back to LibreOffice's output."""


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def verify_cached_values(path: Path) -> None:
    """Raise RecalcVerificationError when recalculation clearly did not run.

    A recalculated workbook stores a cached result — a `<v>` element —
    for every formula cell. If the file has formula cells and NOT ONE
    of them carries a `<v>`, the recalculation pass was a silent no-op
    (the LibreOffice 26.2 failure mode this script used to miss).

    The check is XML-level rather than openpyxl's `data_only` values,
    and has to thread a needle:

    - openpyxl writes formula cells as `<c><f>…</f><v></v></c>` — an
      EMPTY `<v>` with no `t` attribute. That is the uncached state
      (a numeric cache can never be empty).
    - LibreOffice caches a formula evaluating to an empty string as
      `<c t="str"><f>…</f><v></v></c>` — an empty `<v>` WITH
      `t="str"`. openpyxl's `data_only` reports that as None, so a
      value-based check would false-fail an all-blank-producing
      template even though LibreOffice did recalculate it.

    A formula cell therefore counts as cached iff its `<v>` has
    non-empty text, or is empty while the cell is string-typed.
    """
    total_formula_cells = 0
    with zipfile.ZipFile(str(path)) as z:
        sheet_parts = [
            name for name in z.namelist()
            if name.startswith("xl/worksheets/")
            and name.endswith(".xml")
            and "/_rels/" not in name
        ]
        for part in sheet_parts:
            with z.open(part) as fh:
                for _event, elem in defused_iterparse(fh):
                    if _local_name(elem.tag) != "c":
                        continue
                    children = {_local_name(child.tag): child for child in elem}
                    if "f" not in children:
                        elem.clear()
                        continue
                    v_elem = children.get("v")
                    if v_elem is not None and (
                        (v_elem.text or "") != ""
                        or elem.get("t") in ("str", "inlineStr")
                    ):
                        return  # at least one cached formula → recalc ran
                    total_formula_cells += 1
                    elem.clear()
    if total_formula_cells == 0:
        return
    raise RecalcVerificationError(
        f"LibreOffice exited 0 but none of the {total_formula_cells} "
        f"formula cell(s) in {path.name} carries a cached <v> value — "
        "recalculation did not happen. Check `soffice --version` (this "
        "script is validated against LibreOffice 26.2) and retry with a "
        "larger --timeout; the input file was left untouched."
    )


# --------------------------------------------------------------------------
# Package model: which worksheet part holds which sheet.
# --------------------------------------------------------------------------

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


@dataclass
class _Book:
    sheets: list[tuple[str, str]]          # (sheet name, worksheet part name), workbook order
    shared_strings: str | None             # part name of the shared-string table
    defined_names: list[tuple[str, str]]   # (name, formula text)


def _part_target(source_part: str, target: str) -> str:
    target = urllib.parse.unquote(target)
    if target.startswith("/"):
        path = target.lstrip("/")
    else:
        path = posixpath.join(posixpath.dirname(source_part), target)
    return posixpath.normpath(path)


def _rels_part(part: str) -> str:
    folder, name = posixpath.split(part)
    return posixpath.join(folder, "_rels", f"{name}.rels")


def _read_book(z: zipfile.ZipFile) -> _Book:
    names = set(z.namelist())
    if "_rels/.rels" not in names:
        raise RecalcSpliceError("the package has no _rels/.rels")
    workbook_part = None
    for rel in defused_fromstring(z.read("_rels/.rels")):
        if rel.get("Type", "").endswith("/officeDocument"):
            workbook_part = _part_target("", rel.get("Target", ""))
            break
    if workbook_part is None or workbook_part not in names:
        raise RecalcSpliceError("the package names no workbook part")
    root = defused_fromstring(z.read(workbook_part))
    namespace = root.tag[1:].partition("}")[0] if root.tag.startswith("{") else ""
    if namespace != _MAIN_NS:
        raise SpliceUnsupported(
            f"the workbook is in the namespace {namespace!r} (Strict OOXML?), "
            "which this script does not edit"
        )
    rels: dict[str, tuple[str, str, str]] = {}
    rels_name = _rels_part(workbook_part)
    if rels_name in names:
        for rel in defused_fromstring(z.read(rels_name)):
            rels[rel.get("Id", "")] = (
                rel.get("Type", ""), rel.get("Target", ""), rel.get("TargetMode", ""),
            )
    sheets = []
    for sheet in root.iter(f"{{{_MAIN_NS}}}sheet"):
        rel_type, target, mode = rels.get(sheet.get(f"{{{_DOC_REL_NS}}}id", ""), ("", "", ""))
        if rel_type.endswith("/worksheet") and mode != "External":
            sheets.append((sheet.get("name", ""), _part_target(workbook_part, target)))
    shared = next(
        (_part_target(workbook_part, t) for rt, t, m in rels.values()
         if rt.endswith("/sharedStrings") and m != "External"),
        None,
    )
    if shared is not None and shared not in names:
        shared = None
    defined = [
        (dn.get("name", ""), dn.text or "")
        for dn in root.iter(f"{{{_MAIN_NS}}}definedName")
    ]
    return _Book(sheets, shared, defined)


def _shared_strings(z: zipfile.ZipFile, part: str | None) -> list[str]:
    if part is None:
        return []
    strings = []
    for si in defused_fromstring(z.read(part)):
        if _local_name(si.tag) != "si":
            continue
        pieces = []
        for child in si:
            name = _local_name(child.tag)
            if name == "t":
                pieces.append(child.text or "")
            elif name == "r":
                pieces.extend(t.text or "" for t in child if _local_name(t.tag) == "t")
        strings.append("".join(pieces))
    return strings


# --------------------------------------------------------------------------
# Byte-level scan of one worksheet part.
# --------------------------------------------------------------------------

_XML_DECL_ENCODING_RE = re.compile(rb"""^(?:\xef\xbb\xbf)?\s*<\?xml[^>]*?encoding\s*=\s*["']([^"']+)""")
# The rest of a start tag after its name, quote-aware: '>' may appear inside an attribute value.
_TAG_REST_RE = re.compile(rb"""(?:[^>"']|"[^"]*"|'[^']*')*>""")
_PREFIX_RE = re.compile(rb"<([A-Za-z_][\w.\-]*:)?")
_REF_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]+)$")
_T_VM_ATTR_RE = re.compile(rb"""\s(?:t|vm)\s*=\s*(?:"[^"]*"|'[^']*')""")
_SPANS_ATTR_RE = re.compile(rb"""\sspans\s*=\s*(?:"[^"]*"|'[^']*')""")
MAX_ARRAY_CELLS = 1_000_000


def _cell_address(ref: str) -> tuple[int, int] | None:
    match = _REF_RE.match(ref.strip())
    if match is None:
        return None
    column = 0
    for letter in match.group(1).upper():
        column = column * 26 + ord(letter) - ord("A") + 1
    return int(match.group(2)), column


def _coordinate(row: int, column: int) -> str:
    letters = ""
    while column:
        column, index = divmod(column - 1, 26)
        letters = chr(ord("A") + index) + letters
    return f"{letters}{row}"


def _range(ref: str) -> tuple[int, int, int, int] | None:
    first, _, last = ref.partition(":")
    top_left = _cell_address(first)
    bottom_right = _cell_address(last) if last else top_left
    if top_left is None or bottom_right is None:
        return None
    (top, left), (bottom, right) = top_left, bottom_right
    if bottom < top or right < left:
        return None
    return top, left, bottom, right


@dataclass
class _Cell:
    row: int
    col: int
    start: int                  # offset of '<' of the start tag
    tag_end: int                # offset just after the start tag
    empty: bool                 # <c .../>
    prefix: bytes
    t: str
    inner_end: int = 0          # offset of the end tag (== tag_end when empty)
    end: int = 0                # offset just after the element
    f: dict[str, str] | None = None
    f_text: str = ""
    f_span: tuple[int, int] | None = None
    v_span: tuple[int, int] | None = None
    v_raw: bytes | None = None
    is_span: tuple[int, int] | None = None
    is_text: str = ""


@dataclass
class _Row:
    row: int
    start: int
    tag_end: int
    empty: bool
    prefix: bytes
    inner_end: int = 0
    end: int = 0


@dataclass
class _Sheet:
    cells: dict[tuple[int, int], _Cell] = field(default_factory=dict)
    rows: list[_Row] = field(default_factory=list)
    sheet_data_end_tag: int | None = None
    arrays: list[tuple[tuple[int, int, int, int], tuple[int, int]]] = field(default_factory=list)


def _sheet_bytes(z: zipfile.ZipFile, part: str) -> bytes:
    data = z.read(part)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data[:200]:
        raise SpliceUnsupported(f"{part} is not UTF-8")
    declared = _XML_DECL_ENCODING_RE.match(data[:300])
    if declared and declared.group(1).lower().replace(b"-", b"").replace(b"_", b"") != b"utf8":
        raise SpliceUnsupported(f"{part} is not UTF-8")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise SpliceUnsupported(f"{part} declares a DTD")
    return data


def _start_tag(data: bytes, start: int) -> tuple[int, bool, bytes]:
    """End offset, self-closing flag and namespace prefix of the start tag at `start`."""
    prefix_match = _PREFIX_RE.match(data, start)
    prefix = (prefix_match.group(1) or b"") if prefix_match else b""
    rest = _TAG_REST_RE.match(data, start + 1)
    if rest is None:
        raise RecalcSpliceError("unterminated start tag")
    end = rest.end()
    return end, data[end - 2:end] == b"/>", prefix


def _scan_sheet(data: bytes, wanted: set[tuple[int, int]] | None = None) -> _Sheet:
    """Byte offsets of the rows and of the relevant cells of one worksheet part.

    `wanted is None` (the original): keep formula cells, and every cell of
    a row that an array formula seen so far reaches into (needed to place a
    missing array cell). Otherwise (the copy): keep the cells in `wanted`.
    """
    sheet = _Sheet()
    parser = expat.ParserCreate(namespace_separator="}")
    stack: list[tuple[str, bool]] = []      # (local name, in the SpreadsheetML namespace)
    state = {"row": 0, "col": 0}
    cell: list[_Cell | None] = [None]
    row_rec: list[_Row | None] = [None]
    child: list[tuple[str, int, int, bool] | None] = [None]   # (local, start, tag_end, empty)
    text: list[str] = []
    # Rows a multi-cell array range reaches into. A single-cell array (the
    # common legacy CSE formula) never needs a cell inserted, so it adds none.
    array_rows: set[int] = set()

    def keep(c: _Cell) -> bool:
        if wanted is not None:
            return (c.row, c.col) in wanted
        if c.f is not None:
            return True
        return c.row in array_rows

    def start(name: str, attrs: dict[str, str]) -> None:
        ns, _, local = name.rpartition("}")
        main = ns == _MAIN_NS
        depth = len(stack)
        parent = stack[-1] if stack else ("", False)
        idx = parser.CurrentByteIndex
        if main and depth == 2 and parent == ("sheetData", True) and local == "row":
            tag_end, empty, prefix = _start_tag(data, idx)
            number = attrs.get("r")
            state["row"] = int(number) if number and number.isdigit() else state["row"] + 1
            state["col"] = 0
            rec = _Row(state["row"], idx, tag_end, empty, prefix)
            if empty:
                rec.inner_end = rec.end = tag_end
            sheet.rows.append(rec)
            row_rec[0] = rec
        elif main and depth == 3 and parent == ("row", True) and local == "c":
            tag_end, empty, prefix = _start_tag(data, idx)
            address = _cell_address(attrs.get("r", ""))
            if address is None:
                address = (state["row"], state["col"] + 1)
            state["col"] = address[1]
            cell[0] = _Cell(address[0], address[1], idx, tag_end, empty, prefix, attrs.get("t", "n"))
        elif main and depth == 4 and parent == ("c", True) and local in ("f", "v", "is"):
            tag_end, empty, _ = _start_tag(data, idx)
            child[0] = (local, idx, tag_end, empty)
            if local == "f" and cell[0] is not None:
                cell[0].f = dict(attrs)
                text.clear()
        stack.append((local, main))

    def chars(content: str) -> None:
        if not stack or cell[0] is None:
            return
        local, _ = stack[-1]
        if local == "f" and len(stack) == 5:
            text.append(content)
        elif local == "t" and len(stack) >= 6 and stack[4][0] == "is" and all(
            name != "rPh" for name, _ in stack[5:]
        ):
            cell[0].is_text += content

    def end(name: str) -> None:
        local, main = stack.pop()
        depth = len(stack)
        idx = parser.CurrentByteIndex
        if not main:
            return
        if depth == 1 and local == "sheetData":
            sheet.sheet_data_end_tag = idx
        elif depth == 2 and local == "row" and row_rec[0] is not None:
            rec = row_rec[0]
            if not rec.empty:
                rec.inner_end = idx
                rec.end = data.index(b">", idx) + 1
            row_rec[0] = None
        elif depth == 3 and local == "c" and cell[0] is not None:
            c = cell[0]
            if c.empty:
                c.inner_end = c.end = c.tag_end
            else:
                c.inner_end = idx
                c.end = data.index(b">", idx) + 1
            if c.f is not None and c.f.get("t") in ("array", "dataTable"):
                bounds = _range(c.f.get("ref", ""))
                if bounds is not None:
                    sheet.arrays.append((bounds, (c.row, c.col)))
                    top, left, bottom, right = bounds
                    if (top, left) != (bottom, right) and len(array_rows) < MAX_ARRAY_CELLS:
                        array_rows.update(range(top, min(bottom, top + MAX_ARRAY_CELLS) + 1))
            if keep(c):
                sheet.cells[(c.row, c.col)] = c
            cell[0] = None
        elif depth == 4 and child[0] is not None and cell[0] is not None:
            kind, s, tag_end, empty = child[0]
            stop = tag_end if empty else data.index(b">", idx) + 1
            if kind == "f":
                cell[0].f_span = (s, stop)
                cell[0].f_text = "".join(text)
            elif kind == "v":
                cell[0].v_span = (s, stop)
                cell[0].v_raw = b"" if empty else data[tag_end:idx]
            elif kind == "is":
                cell[0].is_span = (s, stop)
            child[0] = None

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = chars
    try:
        parser.Parse(data, True)
    except expat.ExpatError as exc:
        raise RecalcSpliceError(f"worksheet XML is not well-formed: {exc}") from None
    return sheet


# --------------------------------------------------------------------------
# Deciding and writing the new values.
# --------------------------------------------------------------------------

_STRING_LITERAL_RE = re.compile(r'"(?:[^"]|"")*"')
# `[n]` followed by an optional sheet name and `!`: `[1]Sheet!A1`, `'[1]My Sheet'!A1`, `[1]!Name`.
# A table column (`Table1[2020]`, `[[#This Row],[2020]]`) is never followed by `!`.
_EXTERNAL_RE = re.compile(r"\[\d+\][^\[\]!\"(),;]*!")
_NAME_TOKEN_RE = re.compile(r"(?<![\w.!\]'])([A-Za-z_\\][\w.]*)(?![\w(!\[])")
_NAME_ERROR = ("e", b"#NAME?")


def _external_names(book: _Book) -> set[str]:
    return {
        name.lower() for name, text in book.defined_names
        if _EXTERNAL_RE.search(_STRING_LITERAL_RE.sub("", text))
    }


def _reads_another_workbook(formula: str, external_names: set[str]) -> bool:
    plain = _STRING_LITERAL_RE.sub("", formula)
    if _EXTERNAL_RE.search(plain):
        return True
    return bool(external_names) and any(
        token.lower() in external_names for token in _NAME_TOKEN_RE.findall(plain)
    )


def _computed(cell: _Cell | None, strings: list[str]) -> tuple[str, bytes] | None:
    """The value LibreOffice stored for a cell, as (t, XML-ready <v> content)."""
    if cell is None:
        return None
    kind = cell.t or "n"
    if kind == "s":
        try:
            text = strings[int(cell.v_raw or b"")]
        except (ValueError, IndexError):
            return None
        return "str", xml_escape(text).encode("utf-8")
    if kind == "inlineStr":
        return "str", xml_escape(cell.is_text).encode("utf-8")
    if cell.v_raw is None:
        return None
    if kind == "str":
        return "str", cell.v_raw
    if cell.v_raw.strip() == b"":
        return None
    return kind, cell.v_raw.strip()


def _holds_value(cell: _Cell) -> bool:
    return cell.v_raw is not None and (cell.v_raw.strip() != b"" or cell.t == "str")


def _same_value(cell: _Cell, new: tuple[str, bytes]) -> bool:
    if not _holds_value(cell):
        return False
    old_kind, new_kind, old = cell.t or "n", new[0], cell.v_raw or b""
    if old_kind != new_kind:
        return False
    if old_kind == "n":
        try:
            return math.isclose(float(old), float(new[1]), rel_tol=1e-14, abs_tol=0.0)
        except ValueError:
            return old.strip() == new[1]
    return html.unescape(old.decode("utf-8")) == html.unescape(new[1].decode("utf-8"))


def _value_element(prefix: bytes, raw: bytes) -> bytes:
    return b"<%sv>%s</%sv>" % (prefix, raw, prefix)


def _rewritten_cell(data: bytes, cell: _Cell, new: tuple[str, bytes]) -> bytes:
    kind, raw = new
    head = data[cell.start:cell.tag_end]
    head = head[:-2] if cell.empty else head[:-1]
    head = _T_VM_ATTR_RE.sub(b"", head).rstrip()
    if kind != "n":
        head += b' t="' + kind.encode("ascii") + b'"'
    head += b">"
    p = cell.prefix
    edits = [span for span in (cell.v_span, cell.is_span) if span is not None]
    insert_at = cell.f_span[1] if cell.f_span is not None else cell.tag_end
    out, cursor = [], cell.tag_end
    for s, e in sorted(edits + [(insert_at, insert_at)]):
        out.append(data[cursor:s] if s >= cursor else b"")
        if (s, e) == (insert_at, insert_at):
            out.append(_value_element(p, raw))
        cursor = max(cursor, e)
    out.append(data[cursor:cell.inner_end])
    return head + b"".join(out) + b"</%sc>" % p


def _new_cell(prefix: bytes, row: int, column: int, new: tuple[str, bytes]) -> bytes:
    kind, raw = new
    type_attr = b"" if kind == "n" else b' t="' + kind.encode("ascii") + b'"'
    return b'<%sc r="%s"%s>%s</%sc>' % (
        prefix, _coordinate(row, column).encode("ascii"), type_attr, _value_element(prefix, raw), prefix,
    )


@dataclass
class SpliceResult:
    updated: int = 0
    not_computed: list[str] = field(default_factory=list)


def _splice_sheet(
    data: bytes,
    original: _Sheet,
    copy: _Sheet,
    strings: list[str],
    sheet_name: str,
    external_names: set[str],
    result: SpliceResult,
) -> bytes | None:
    array_cells: dict[tuple[int, int], tuple[int, int]] = {}
    for (top, left, bottom, right), master in original.arrays:
        if len(array_cells) + (bottom - top + 1) * (right - left + 1) > MAX_ARRAY_CELLS:
            continue
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                if (r, c) != master:
                    array_cells.setdefault((r, c), master)

    edits: list[tuple[int, int, bytes]] = []
    shared_text: dict[str, str] = {}
    verdicts: dict[tuple[int, int], bool] = {}   # formula cell → reads another workbook

    for key, cell in original.cells.items():
        if cell.f is None and key not in array_cells:
            continue
        if cell.f is not None:
            formula = cell.f_text
            si = cell.f.get("si")
            if cell.f.get("t") == "shared" and si is not None:
                if formula.strip():
                    shared_text[si] = formula
                else:
                    formula = shared_text.get(si, "")
            external = _reads_another_workbook(formula, external_names)
            verdicts[key] = external
        else:
            external = verdicts.get(array_cells[key], False)
        where = f"{sheet_name}!{_coordinate(*key)}"
        if external:
            result.not_computed.append(where)
            continue
        new = _computed(copy.cells.get(key), strings)
        if new is None:
            continue
        if new == _NAME_ERROR and _holds_value(cell) and cell.t != "e":
            result.not_computed.append(where)
            continue
        if _same_value(cell, new):
            continue
        edits.append((cell.start, cell.end, _rewritten_cell(data, cell, new)))
        result.updated += 1

    # Cells of an array range that the package has no <c> element for.
    missing: dict[int, list[tuple[int, bytes]]] = {}
    row_prefix: dict[int, bytes] = {}
    for (r, c), master in sorted(array_cells.items()):
        if (r, c) in original.cells or verdicts.get(master, False):
            continue
        new = _computed(copy.cells.get((r, c)), strings)
        if new is None:
            continue
        prefix = original.cells[master].prefix if master in original.cells else b""
        missing.setdefault(r, []).append((c, _new_cell(prefix, r, c, new)))
        row_prefix.setdefault(r, prefix)
        result.updated += 1

    rows = {rec.row: rec for rec in original.rows}
    row_numbers = [rec.row for rec in original.rows]      # document order == ascending
    cells_by_row: dict[int, list[_Cell]] = {}
    if missing:
        for c in original.cells.values():
            if c.row in missing:
                cells_by_row.setdefault(c.row, []).append(c)
    row_inserts: dict[int, list[bytes]] = {}
    for r, new_cells in sorted(missing.items()):
        rec = rows.get(r)
        if rec is None:
            index = bisect.bisect_right(row_numbers, r)
            following = original.rows[index] if index < len(original.rows) else None
            at = following.start if following is not None else original.sheet_data_end_tag
            if at is None:
                continue
            p = row_prefix[r]
            row_inserts.setdefault(at, []).append(
                b'<%srow r="%d">%s</%srow>' % (p, r, b"".join(b for _, b in new_cells), p)
            )
            continue
        head = _SPANS_ATTR_RE.sub(b"", data[rec.start:rec.tag_end])
        if rec.empty:
            head = head[:-2].rstrip() + b">"
            body = b"".join(b for _, b in new_cells)
            edits.append((rec.start, rec.end, head + body + b"</%srow>" % rec.prefix))
            continue
        if head != data[rec.start:rec.tag_end]:
            edits.append((rec.start, rec.tag_end, head))
        in_row = sorted(cells_by_row.get(r, ()), key=lambda c: c.col)
        grouped: dict[int, list[bytes]] = {}
        for column, cell_bytes in new_cells:
            following = next((c for c in in_row if c.col > column), None)
            at = following.start if following is not None else rec.inner_end
            grouped.setdefault(at, []).append(cell_bytes)
        for at, pieces in grouped.items():
            edits.append((at, at, b"".join(pieces)))
    for at, pieces in row_inserts.items():
        edits.append((at, at, b"".join(pieces)))

    if not edits:
        return None
    edits.sort(key=lambda e: (e[0], e[1] - e[0]))
    out, cursor = [], 0
    for s, e, replacement in edits:
        if s < cursor:
            raise RecalcSpliceError(f"overlapping edits in sheet {sheet_name!r}")
        out.append(data[cursor:s])
        out.append(replacement)
        cursor = e
    out.append(data[cursor:])
    new_data = b"".join(out)
    try:
        expat.ParserCreate().Parse(new_data, True)
    except expat.ExpatError as exc:
        raise RecalcSpliceError(f"writing values into sheet {sheet_name!r} broke its XML: {exc}") from None
    return new_data


def _replace_file(destination: Path, write) -> Path:
    """Write a temp file next to `destination` with `write(fh)`; `_commit` moves it into place."""
    fd, tmp_name = tempfile.mkstemp(dir=str(destination.parent), prefix=f".{destination.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            write(fh)
        return tmp
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _commit(tmp: Path, destination: Path, mode_from: Path) -> None:
    try:
        shutil.copymode(str(destination if destination.exists() else mode_from), str(tmp))
        os.replace(str(tmp), str(destination))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _write_package(source: Path, parts: dict[str, bytes], destination: Path) -> None:
    def write(fh) -> None:
        with zipfile.ZipFile(str(source)) as zin, zipfile.ZipFile(fh, "w") as zout:
            zout.comment = zin.comment
            for info in zin.infolist():
                entry = zipfile.ZipInfo(info.filename, info.date_time)
                entry.compress_type = info.compress_type
                entry.external_attr = info.external_attr
                entry.create_system = info.create_system
                entry.comment = info.comment
                if info.filename in parts:
                    zout.writestr(entry, parts[info.filename])
                    continue
                big = info.file_size >= zipfile.ZIP64_LIMIT
                with zin.open(info) as src, zout.open(entry, "w", force_zip64=big) as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)

    _commit(_replace_file(destination, write), destination, source)


def splice_values(original: Path, computed: Path, output: Path) -> SpliceResult:
    """Write the values of `computed` (LibreOffice's copy) into `original`, saved as `output`.

    Raises SpliceUnsupported when the package cannot be edited byte-level
    and RecalcSpliceError when the values cannot be matched to it; in both
    cases nothing is written.
    """
    original, computed, output = Path(original), Path(computed), Path(output)
    result = SpliceResult()
    parts: dict[str, bytes] = {}
    with zipfile.ZipFile(str(original)) as zo, zipfile.ZipFile(str(computed)) as zc:
        book = _read_book(zo)
        copy_book = _read_book(zc)
        copy_parts = {name: part for name, part in copy_book.sheets}
        copy_parts_folded = {name.casefold(): part for name, part in copy_book.sheets}
        strings: list[str] | None = None
        external_names = _external_names(book)
        for sheet_name, part in book.sheets:
            data = _sheet_bytes(zo, part)
            scan = _scan_sheet(data)
            if not scan.cells:
                continue
            copy_part = copy_parts.get(sheet_name) or copy_parts_folded.get(sheet_name.casefold())
            if copy_part is None:
                raise RecalcSpliceError(
                    f"LibreOffice's copy has no sheet called {sheet_name!r}, so the values of "
                    "its formulas cannot be written; the workbook was left untouched"
                )
            wanted = set(scan.cells)
            for (top, left, bottom, right), _ in scan.arrays:
                if (bottom - top + 1) * (right - left + 1) <= MAX_ARRAY_CELLS:
                    wanted.update((r, c) for r in range(top, bottom + 1) for c in range(left, right + 1))
            copy_scan = _scan_sheet(_sheet_bytes(zc, copy_part), wanted)
            if strings is None:
                strings = _shared_strings(zc, copy_book.shared_strings)
            new = _splice_sheet(data, scan, copy_scan, strings, sheet_name, external_names, result)
            if new is not None:
                parts[part] = new

    if parts:
        _write_package(original, parts, output)
    elif output.resolve() != original.resolve():
        _commit(_replace_file(output, lambda fh: fh.write(original.read_bytes())), output, original)
    return result


# --------------------------------------------------------------------------
# Orchestration.
# --------------------------------------------------------------------------

@dataclass
class RecalcResult:
    not_computed: list[str] = field(default_factory=list)
    updated: int = 0
    rewritten_because: str | None = None   # set when LibreOffice's output was written instead


def _macro_state_differs(input_path: Path, output_path: Path) -> str | None:
    in_macro = is_macro_enabled_file(input_path)
    out_macro = output_path.suffix.lower() in MACRO_EXTENSIONS
    if in_macro == out_macro:
        return None
    if in_macro:
        return f"{input_path.name} is macro-enabled and {output_path.name} is not"
    return f"{output_path.name} is a macro-enabled format and {input_path.name} is not macro-enabled"


def recalc(input_path: Path, output_path: Path, *, timeout: int) -> RecalcResult:
    input_path = input_path.resolve()
    output_path = output_path.resolve()
    if not input_path.is_file():
        raise FileNotFoundError(input_path)
    if output_path.is_dir():
        # The destination would otherwise be created INSIDE the
        # directory as <dir>/<input stem>.xlsx instead of at the
        # requested path.
        raise IsADirectoryError(
            f"--output points at an existing directory: {output_path}"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # .xlsm output keeps the VBA project through LibreOffice's
    # macro-enabled filter when the rewrite fallback runs; anything else
    # goes through the plain xlsx filter (macro drop is warned about
    # upstream in main()).
    target_format = "xlsm" if output_path.suffix.lower() == ".xlsm" else "xlsx"
    rewrite_reason = _macro_state_differs(input_path, output_path)

    with tempfile.TemporaryDirectory(prefix="lo-recalc-") as tmp:
        produced = soffice_convert_to(
            input_path,
            tmp,
            target_format,
            timeout=timeout,
            profile_seed=RECALC_PROFILE_SEED,
        )
        # Verify BEFORE touching output_path: on failure the
        # destination (== the input in in-place mode) stays intact.
        verify_cached_values(produced)
        if rewrite_reason is None:
            try:
                spliced = splice_values(input_path, produced, output_path)
            except SpliceUnsupported as exc:
                rewrite_reason = str(exc)
            else:
                return RecalcResult(spliced.not_computed, spliced.updated)
        _commit(
            _replace_file(output_path, lambda fh: fh.write(produced.read_bytes())),
            output_path,
            input_path,
        )
        return RecalcResult(rewritten_because=rewrite_reason)


def scan_errors(path: Path) -> dict[str, list[str]]:
    """Report cells whose data_type is 'e' (Excel error) only.

    A cell can hold the literal string "#REF!" without being a formula
    error; we use the Excel-level data type to distinguish the two.
    """
    wb = load_workbook(str(path), data_only=True, read_only=True)
    hits: dict[str, list[str]] = {}
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            for row in ws.iter_rows():
                for cell in row:
                    if cell.data_type != "e":
                        continue
                    value = cell.value
                    if isinstance(value, str) and value in ERROR_TOKENS:
                        hits.setdefault(value, []).append(f"{sheet_name}!{cell.coordinate}")
    finally:
        wb.close()
    return hits


def _stdout_closed(json_mode: bool) -> int:
    """Report a stdout that died mid-write and return this script's failure code.

    `write_json_stdout` has already pointed fd 1 at /dev/null, so the
    interpreter's shutdown flush finds nothing to retry and cannot replace the
    returned status with 120. Measured before the fix with a reader that is
    already gone (`--json | bash -c 'exit 0'`): rc 120 and two non-JSON lines
    on stderr, on a payload of just 27 bytes. Payload size is not the gate —
    it only picks the mode for a reader still alive at write time
    (`--json | head -c 20`): 27 bytes fit in the pipe buffer and never fail,
    a ~109 KB report exits 120, a ~265 KB one escapes as a raw traceback.

    The recalculated workbook is already written to --output; only the summary
    was lost. Code 1 is this script's existing failure code and is NOT specific
    to a dead pipe — under `--scan-errors` it also means "formula errors
    found". The stderr envelope's `type: OutputWriteFailed` is what separates
    the two; the bare exit code cannot.
    """
    return report_error(
        "stdout closed before the summary was written (broken pipe)",
        code=1, error_type="OutputWriteFailed",
        details={"path": "stdout"}, json_mode=json_mode,
    )


def _summary(ok: bool, errors: dict[str, list[str]], result: RecalcResult) -> dict:
    payload: dict = {"ok": ok, "errors": errors}
    if result.not_computed:
        payload["not_computed"] = result.not_computed
    if result.rewritten_because is not None:
        payload["rewritten_by_libreoffice"] = result.rewritten_because
    return payload


def _print_notes(result: RecalcResult) -> None:
    if result.not_computed:
        cells = result.not_computed
        print(
            f"Kept the previous value of {len(cells)} formula cell(s) LibreOffice could not "
            f"compute: {', '.join(cells[:10])}" + ("..." if len(cells) > 10 else "")
        )


def main(argv: list[str] | None = None) -> int:
    install_human_channel()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input", type=Path, help="Source .xlsx")
    parser.add_argument("--output", type=Path, default=None, help="Destination .xlsx (default: rewrite in place)")
    parser.add_argument("--timeout", type=int, default=120, help="soffice timeout (default 120s)")
    parser.add_argument("--scan-errors", action="store_true", help="Scan for formula-error cells after recalc")
    parser.add_argument("--json", action="store_true", help="Emit JSON summary")
    add_json_errors_argument(parser)
    args = parser.parse_args(argv)
    je = args.json_errors

    output = args.output or args.input
    warn_if_macros_will_be_dropped(args.input, output, sys.stderr)

    try:
        assert_not_encrypted(args.input)
        result = recalc(args.input, output, timeout=args.timeout)
    except EncryptedFileError as exc:
        return report_error(
            str(exc), code=3, error_type="EncryptedFileError",
            details={"path": str(args.input)}, json_mode=je,
        )
    except IsADirectoryError as exc:
        return report_error(
            str(exc), code=1, error_type="OutputIsADirectory",
            details={"path": str(output)}, json_mode=je,
        )
    except FileNotFoundError as exc:
        return report_error(
            f"Input not found: {exc}",
            code=1, error_type="FileNotFound", json_mode=je,
        )
    except SofficeError as exc:
        return report_error(
            str(exc), code=1, error_type="SofficeError", json_mode=je,
        )
    except RecalcVerificationError as exc:
        return report_error(
            str(exc), code=1, error_type="RecalcVerificationError",
            details={"path": str(args.input)}, json_mode=je,
        )
    except RecalcSpliceError as exc:
        return report_error(
            str(exc), code=1, error_type="RecalcSpliceError",
            details={"path": str(args.input)}, json_mode=je,
        )
    except OSError as exc:
        # The temp file next to the destination, or the os.replace onto it,
        # failed (read-only folder, disk full). The destination is unchanged.
        return report_error(
            f"Could not write {output}: {exc}", code=1, error_type="OutputWriteFailed",
            details={"path": str(output)}, json_mode=je,
        )

    if result.rewritten_because is not None:
        print(
            f"Note: {result.rewritten_because}; wrote the workbook as LibreOffice re-saved it, "
            "so parts LibreOffice does not keep (threaded comments, slicers, ...) are lost.",
            file=sys.stderr,
        )

    if not args.scan_errors:
        if args.json:
            try:
                write_json_stdout(_summary(True, {}, result))
            except BrokenPipeError:
                return _stdout_closed(je)
        else:
            print("Recalculated.")
            _print_notes(result)
        return 0

    errors = scan_errors(output)
    if args.json:
        try:
            write_json_stdout(_summary(not errors, errors, result), indent=2)
        except BrokenPipeError:
            return _stdout_closed(je)
    else:
        if not errors:
            print("Recalculated, no formula errors.")
        else:
            for code, cells in errors.items():
                print(f"{code}: {len(cells)} cells — {', '.join(cells[:10])}"
                      + ("..." if len(cells) > 10 else ""))
        _print_notes(result)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
