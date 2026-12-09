"""Shape resolution: cell inheritance, text, Shape Data, hyperlinks and page geometry.

A Visio shape stores only what differs from its master. A cell therefore resolves in this
order (TASK 032 R2.1):

1. the instance's own ``<Cell>``;
2. the master shape it points at — the master's top shape for a top-level instance, or the
   shape named by ``MasterShape`` for a member of a group instance (R2.5);
3. the style sheet chain of the cell's category: ``LineStyle`` for line cells (``Line*``,
   ``BeginArrow``, ``EndArrow``, ``QuickStyleLine*``, ``QuickStyleType``,
   ``QuickStyleVariation``), ``FillStyle`` for fill and shadow cells, ``TextStyle`` for text
   format cells (``Char*``, ``Para*``, ``Tabs*`` and the text block cells such as
   ``LeftMargin`` or ``VerticalAlign``); each style sheet names its parent through the same
   attribute, and a chain is followed for at most ``limits.MAX_STYLE_DEPTH`` sheets
   (R2.2-R2.4). Any other cell — geometry, ``BeginX``, ``Relationships`` — belongs to no
   style category and resolves from the instance and the master shape only.

An instance whose style attribute for a category differs from its master shape's takes that
category from its own style, not from the master: applying a style replaces the inherited
master values.

Repetition is paid once (TASK 032 R1): the merged rows of a master section, a master's text
and Shape Data, and a style lookup are computed once and shared by every instance that does
not override them. A text is cut at ``limits.MAX_TEXT_CHARS`` characters, a Shape Data value
at ``limits.MAX_VALUE_CHARS``, an element's Shape Data at ``limits.MAX_DATA_ROWS`` rows. Cell
values are clamped to ±``limits.MAX_COORDINATE``, so geometry stays finite.

A cell whose value is the literal ``Themed`` takes its value from the document theme.
:meth:`Resolver.theme_line` resolves the line cells a link needs — ``BeginArrow``,
``EndArrow``, ``LinePattern`` — from the theme part's ``vt:fmtConnectorSchemeLineStyles`` (or
``vt:fmtSchemeLineStyles`` for a shape whose ``QuickStyleType`` is 1):

* the theme is the document theme part whose ``vt:schemeID/@schemeEnum`` equals the
  shape's ``ConnectorSchemeIndex`` (instance, then master), else the page's
  ``ConnectorSchemeIndex`` or ``ThemeIndex``; a document with one theme part uses it;
* ``QuickStyleLineMatrix`` = N selects entry N of that list: the Visio list carries one more
  entry than the DrawingML ``a:lnStyleLst`` of the same scheme, so entry 0 is a leading entry
  and the theme styles 1..len-1 follow it;
* variant quick styles (N ≥ 100) and every other cell are not resolved: the caller receives
  ``None`` and keeps ``"Themed"``.
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from . import limits
from .exceptions import BadInput
from .package import Package, R_ID, V

NS_VT = "http://schemas.microsoft.com/office/visio/2012/theme"
VT = "{%s}" % NS_VT
_SCHEME_INHERIT = {"", "0", "65534", "65535"}     # 65534: follow the page; 0: no theme

_SUFFIX = re.compile(r"\.\d+$")
_RGB = re.compile(r"#[0-9A-Fa-f]{6}")
_LINE_BREAKS = re.compile(r"\r\n|[\r\u2028\u2029\x0b]")
STYLE_ATTRS = ("LineStyle", "FillStyle", "TextStyle")
_LINE_CELLS = ("Line", "BeginArrow", "EndArrow", "Rounding", "Compound", "QuickStyleLine",
               "QuickStyleType", "QuickStyleVariation")
_FILL_CELLS = ("Fill", "Shdw", "QuickStyleFill", "QuickStyleShadow")
_TEXT_CELLS = ("Char", "Para", "Tabs", "QuickStyleFont", "LeftMargin", "RightMargin",
               "TopMargin", "BottomMargin", "VerticalAlign", "TextBkgnd", "TextDirection",
               "DefaultTabStop")


def style_attr(cell_name: str) -> str | None:
    """The style attribute that governs ``cell_name``; ``None`` for a cell no style holds."""
    if cell_name.startswith(_LINE_CELLS):
        return "LineStyle"
    if cell_name.startswith(_FILL_CELLS):
        return "FillStyle"
    if cell_name.startswith(_TEXT_CELLS):
        return "TextStyle"
    return None

# Visio's default 24-entry colour table; a document's <Colors> section overrides it.
DEFAULT_COLORS = (
    "#000000", "#ffffff", "#ff0000", "#00ff00", "#0000ff", "#ffff00", "#ff00ff", "#00ffff",
    "#800000", "#008000", "#000080", "#808000", "#800080", "#008080", "#c0c0c0", "#e6e6e6",
    "#cdcdcd", "#b3b3b3", "#9a9a9a", "#808080", "#666666", "#4d4d4d", "#333333", "#1a1a1a",
)

Affine = tuple[float, float, float, float, float, float]   # x' = a x + c y + e; y' = b x + d y + f
IDENTITY: Affine = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def stem(name: str | None) -> str:
    """Master identity: ``NameU`` without the ``.NN`` suffix Visio appends to copies (R2.18)."""
    return _SUFFIX.sub("", name or "")


def small_int(value: str | None, digits: int = 18) -> int | None:
    """``int(value)`` for ASCII decimal digits only, at most ``digits`` of them; else ``None``.

    ``str.isdigit`` alone admits ``²``, which ``int`` refuses, and ``int`` refuses any string
    longer than 4300 digits: both would end a run on a hostile attribute.
    """
    if value and len(value) <= digits and value.isascii() and value.isdigit():
        return int(value)
    return None


def num(value: str | None, default: float = 0.0) -> float:
    """A finite float clamped to ±``limits.MAX_COORDINATE``; ``default`` when unreadable."""
    if value is None:
        return default
    try:
        out = float(value)
    except ValueError:
        return default
    if not math.isfinite(out):
        return default
    bound = limits.MAX_COORDINATE
    return bound if out > bound else -bound if out < -bound else out


def truthy(value: str | None) -> bool:
    return (value or "").strip().upper() in ("1", "TRUE")


def compose(p: Affine, q: Affine) -> Affine:
    """Return ``p ∘ q``: apply ``q`` first, then ``p``."""
    a1, b1, c1, d1, e1, f1 = p
    a2, b2, c2, d2, e2, f2 = q
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def apply(t: Affine, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = t
    return a * x + c * y + e, b * x + d * y + f


def normalize_text(raw: str) -> str:
    """Line breaks → ``\\n``; trailing blanks and empty lines dropped (R2.10)."""
    lines = [ln.strip() for ln in _LINE_BREAKS.sub("\n", raw).split("\n")]
    return "\n".join(ln for ln in lines if ln)


@dataclass(frozen=True)
class LineEx:
    """One theme line style: arrow indices at both ends and the line pattern."""

    start: int
    end: int
    pattern: str


def _line_styles(root: ET.Element, tag: str) -> list[LineEx]:
    el = root.find(f".//{VT}{tag}")
    out: list[LineEx] = []
    if el is None:
        return out
    for ls in el.findall(VT + "lineStyle"):
        lx = ls.find(VT + "lineEx")
        if lx is None:
            out.append(LineEx(0, 0, ""))
            continue
        out.append(LineEx(int(num(lx.get("start"))), int(num(lx.get("end"))),
                          lx.get("pattern") or ""))
    return out


@dataclass
class MasterDef:
    id: str
    name_u: str          # stem of NameU
    name: str
    shapes: dict[str, ET.Element] = field(default_factory=dict)
    top: ET.Element | None = None


@dataclass
class Node:
    """One shape occurrence on a page, with its resolved master shape and parent."""

    elem: ET.Element
    parent: "Node | None"
    master: MasterDef | None
    mshape: ET.Element | None
    children: list["Node"] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.elem.get("ID") or ""

    @property
    def type(self) -> str:
        return self.elem.get("Type") or "Shape"

    @property
    def depth(self) -> int:
        d, p = 0, self.parent
        while p is not None:
            d, p = d + 1, p.parent
        return d

    def descendants(self):
        """Every shape below this one, depth first, in document order (no recursion)."""
        stack = list(reversed(self.children))
        while stack:
            c = stack.pop()
            yield c
            stack.extend(reversed(c.children))


class Resolver:
    """Document-level lookups shared by every page: masters, style sheets, colours."""

    def __init__(self, pkg: Package, document_part: str) -> None:
        self.pkg = pkg
        self.document_part = document_part
        self.masters: dict[str, MasterDef] = {}
        self.styles: dict[str, ET.Element] = {}
        self.colors: dict[int, str] = dict(enumerate(DEFAULT_COLORS))
        self.budget = limits.Budget(pkg.name)
        self.shapes = 0
        # Caches keyed by id(): valid while the keyed elements live. Page elements die when a
        # page is released, so ``end_page`` clears the page-scoped ones.
        self._cells_cache: dict[int, dict[str, ET.Element]] = {}
        self._sections_cache: dict[int, dict[str, list[ET.Element]]] = {}
        self._rows_cache: dict[tuple, dict[str, dict[str, ET.Element]]] = {}
        self._text_cache: dict[tuple, str] = {}
        self._data_cache: dict[tuple, list[tuple[str, str, str]]] = {}
        self._master_rows: dict[tuple, dict[str, dict[str, ET.Element]]] = {}
        self._style_memo: dict[tuple, ET.Element | None] = {}
        doc = pkg.xml(document_part)
        for st in doc.iter(V + "StyleSheet"):
            if st.get("ID") is not None:
                self.styles[st.get("ID")] = st
        for ce in doc.iter(V + "ColorEntry"):
            ix, rgb = ce.get("IX"), ce.get("RGB")
            i = small_int(ix)
            if i is not None and rgb and _RGB.fullmatch(rgb):   # a dict: a huge index is one entry
                self.colors[i] = rgb.lower()
        masters_part = pkg.first_target(document_part, "/masters")
        indexed: dict[str, tuple[ET.Element | None, dict[str, ET.Element]]] = {}
        if masters_part and pkg.has(masters_part):
            for m in pkg.xml(masters_part).findall(V + "Master"):
                md = MasterDef(m.get("ID") or "", stem(m.get("NameU") or m.get("Name")),
                               m.get("Name") or "")
                rel = m.find(V + "Rel")
                part = pkg.rel_target(masters_part, rel.get(R_ID)) if rel is not None else None
                if part and pkg.has(part):
                    if part not in indexed:          # masters that share a part index it once
                        root = pkg.xml(part)
                        top = None
                        shapes_el = root.find(V + "Shapes")
                        if shapes_el is not None:
                            tops = shapes_el.findall(V + "Shape")
                            top = tops[0] if tops else None
                        by_id = {s.get("ID"): s for s in root.iter(V + "Shape")
                                 if s.get("ID") is not None}
                        indexed[part] = (top, by_id)
                    md.top, md.shapes = indexed[part]
                self.masters[md.id] = md
        # Theme parts: schemeEnum → {"connector": [...], "shape": [...]} (see the module doc).
        self.themes: dict[str, dict[str, list[LineEx]]] = {}
        self._theme_parts: list[dict[str, list[LineEx]]] = []
        theme_targets: set[str] = set()
        for rel in pkg.rels(document_part):
            if rel.external or not rel.type.endswith("/theme") or not pkg.has(rel.target):
                continue
            if rel.target in theme_targets:      # one part, however many relationships
                continue
            theme_targets.add(rel.target)
            root = pkg.xml(rel.target)
            lists = {"connector": _line_styles(root, "fmtConnectorSchemeLineStyles"),
                     "shape": _line_styles(root, "fmtSchemeLineStyles")}
            self._theme_parts.append(lists)
            for sid in root.iter(VT + "schemeID"):
                enum = (sid.get("schemeEnum") or "").strip()
                if enum and enum not in self.themes:
                    self.themes[enum] = lists

    # ------------------------------------------------------------------ tree
    def build_tree(self, shapes_el: ET.Element | None, parent: Node | None = None) -> list[Node]:
        out: list[Node] = []
        if shapes_el is None:
            return out
        for s in shapes_el.findall(V + "Shape"):
            self.shapes += 1
            if self.shapes > limits.MAX_SHAPES:
                raise BadInput(f"{self.pkg.name}: the drawing has more than {limits.MAX_SHAPES} "
                               "shapes (shape limit)",
                               details={"filename": self.pkg.name, "limit": "MAX_SHAPES"})
            master = self.masters.get(s.get("Master") or "")
            if master is None and parent is not None:
                master = parent.master        # members inherit the instance's master
            mshape = None
            if master is not None:
                ms = s.get("MasterShape")
                if ms:
                    mshape = master.shapes.get(ms)
                elif s.get("Master"):
                    mshape = master.top
            node = Node(s, parent, master, mshape)
            node.children = self.build_tree(s.find(V + "Shapes"), node)
            out.append(node)
        return out

    # ------------------------------------------------------------------ cells
    def _cells(self, elem: ET.Element) -> dict[str, ET.Element]:
        key = id(elem)
        got = self._cells_cache.get(key)
        if got is None:
            got = {c.get("N"): c for c in elem.findall(V + "Cell") if c.get("N")}
            self._cells_cache[key] = got
        return got

    def _styled(self, sid: str, attr: str, name: str) -> ET.Element | None:
        """``name`` from the style chain of ``attr`` that starts at sheet ``sid``.

        Each sheet once (a cycle stops), at most ``limits.MAX_STYLE_DEPTH`` sheets; the answer
        is kept for the next shape that starts at the same sheet.
        """
        key = (sid, attr, name)
        if key in self._style_memo:
            return self._style_memo[key]
        found = None
        seen: set[str] = set()
        cur: str | None = sid
        while (cur is not None and cur not in seen and cur in self.styles
               and len(seen) < limits.MAX_STYLE_DEPTH):
            seen.add(cur)
            st = self.styles[cur]
            c = self._cells(st).get(name)
            if c is not None and c.get("V") is not None:
                found = c
                break
            cur = st.get(attr)
        self._style_memo[key] = found
        return found

    def cell_el(self, node: Node, name: str) -> ET.Element | None:
        """The effective ``<Cell>`` element for ``name`` (instance → master → styles)."""
        attr = style_attr(name)
        if attr is None:
            return self._own_cell_el(node, name)
        own_style = node.elem.get(attr)
        use_master = node.mshape is not None and (
            own_style is None or own_style == node.mshape.get(attr))
        for src in (node.elem, node.mshape if use_master else None):
            if src is not None:
                c = self._cells(src).get(name)
                if c is not None and c.get("V") is not None:
                    return c
        sid = own_style
        if sid is None and node.mshape is not None:
            sid = node.mshape.get(attr)
        return self._styled(sid, attr, name) if sid is not None else None

    def _own_cell_el(self, node: Node, name: str) -> ET.Element | None:
        for src in (node.elem, node.mshape):
            if src is not None:
                c = self._cells(src).get(name)
                if c is not None and c.get("V") is not None:
                    return c
        return None

    def cell(self, node: Node, name: str) -> str | None:
        c = self.cell_el(node, name)
        return None if c is None else c.get("V")

    def _own_cell(self, node: Node, name: str) -> str | None:
        """Instance, then master shape; style sheets are not consulted."""
        c = self._own_cell_el(node, name)
        return None if c is None else c.get("V")

    def theme_line(self, node: Node, page_schemes: tuple[str, ...] = ()) -> LineEx | None:
        """The theme line style of ``node``, or ``None`` when it cannot be resolved."""
        if not self._theme_parts:
            return None
        matrix = num(self.cell(node, "QuickStyleLineMatrix"), -1.0)
        if matrix < 1 or matrix != int(matrix):
            return None
        lists = None
        own = (self._own_cell(node, "ConnectorSchemeIndex") or "").strip()
        for key in (own, *page_schemes):
            if key not in _SCHEME_INHERIT and key in self.themes:
                lists = self.themes[key]
                break
        if lists is None and len(self._theme_parts) == 1:
            lists = self._theme_parts[0]
        if lists is None:
            return None
        kind = "shape" if num(self.cell(node, "QuickStyleType")) == 1 else "connector"
        styles = lists[kind]
        n = int(matrix)
        return styles[n] if n < len(styles) else None

    def formula(self, node: Node, name: str) -> str:
        for src in (node.elem, node.mshape):
            if src is not None:
                c = self._cells(src).get(name)
                if c is not None and c.get("F"):
                    return c.get("F") or ""
        return ""

    def color(self, value: str | None) -> str:
        """``#rrggbb``, ``theme`` or ``""`` (R5.5): an RGB value, or an index into the document
        colour table. Any other value, such as an index the table lacks, gives ``""``."""
        if value is None:
            return ""
        if value == "Themed":
            return "theme"
        if _RGB.fullmatch(value):
            return value.lower()
        i = small_int(value)
        if i is not None and i in self.colors:
            return self.colors[i]
        return ""

    # ------------------------------------------------------------------ sections
    def end_page(self) -> None:
        """Forget what is keyed by page elements: the page's trees are about to be released."""
        self._cells_cache.clear()
        self._sections_cache.clear()
        self._rows_cache.clear()
        self._text_cache.clear()
        self._data_cache.clear()

    def _sections(self, elem: ET.Element) -> dict[str, list[ET.Element]]:
        got = self._sections_cache.get(id(elem))
        if got is None:
            got = {}
            for sec in elem.findall(V + "Section"):
                got.setdefault(sec.get("N") or "", []).append(sec)
            self._sections_cache[id(elem)] = got
        return got

    def _merge(self, merged: dict[str, dict[str, ET.Element]], sections: list[ET.Element],
               shared: bool) -> None:
        """Overlay ``sections`` on ``merged``; ``shared`` inner dicts are copied, not changed."""
        for sec in sections:
            if truthy(sec.get("Del")):
                merged.clear()
                continue
            rows = sec.findall(V + "Row")
            self.budget.spend(4 * len(rows))   # a row costs about four candidates
            for row in rows:
                key = row.get("N") or row.get("IX") or ""
                if truthy(row.get("Del")):
                    merged.pop(key, None)
                    continue
                cells = merged.get(key)
                if cells is None:
                    cells = {}
                elif shared:
                    cells = dict(cells)
                merged[key] = cells
                for c in row.findall(V + "Cell"):
                    if c.get("N"):
                        cells[c.get("N")] = c

    def row_map(self, node: Node, section: str) -> dict[str, dict[str, ET.Element]]:
        """Rows of ``section`` with master rows overridden cell by cell (R2.11), by row key.

        The master's rows are merged once per master shape; an instance that has no section
        of that name shares them. Callers must not change the result.
        """
        key = (id(node.elem), id(node.mshape), section)
        got = self._rows_cache.get(key)
        if got is not None:
            return got
        base: dict[str, dict[str, ET.Element]] = {}
        if node.mshape is not None:
            mkey = (id(node.mshape), section)
            cached = self._master_rows.get(mkey)
            if cached is None:
                cached = {}
                self._merge(cached, self._sections(node.mshape).get(section, []), shared=False)
                self._master_rows[mkey] = cached
            base = cached
        own = self._sections(node.elem).get(section)
        if own:
            self.budget.spend(len(base))
            got = dict(base)
            self._merge(got, own, shared=True)
        else:
            got = base
        self._rows_cache[key] = got
        return got

    def rows(self, node: Node, section: str) -> list[tuple[str, dict[str, ET.Element]]]:
        """Rows of ``section`` with master rows overridden cell by cell (R2.11)."""
        return list(self.row_map(node, section).items())

    def _overrides(self, node: Node, section: str) -> bool:
        return bool(self._sections(node.elem).get(section))

    def user(self, node: Node, row_name: str) -> str | None:
        """Value of a User row; ``None`` when absent or when its formula is ``No Formula``.

        ``F="No Formula"`` marks a blanked cell whose ``V`` is a stale default, such as the
        ``visHeadingText`` = ``0`` of the CFF Container master.
        """
        cells = self.row_map(node, "User").get(row_name)
        if cells is None or "Value" not in cells:
            return None
        vc = cells["Value"]
        if (vc.get("F") or "") == "No Formula":
            return None
        return vc.get("V")

    def categories(self, node: Node) -> set[str]:
        return {c.strip() for c in (self.user(node, "msvShapeCategories") or "").split(";")
                if c.strip()}

    def structure_type(self, node: Node) -> str:
        return (self.user(node, "msvStructureType") or "").strip()

    def shape_data(self, node: Node) -> list[tuple[str, str, str]]:
        """``(label, row name, value)`` of visible rows with a value (R2.11-R2.13).

        At most ``limits.MAX_DATA_ROWS`` rows, each label and value cut at
        ``limits.MAX_VALUE_CHARS``; a last row ``("…", "", "N more rows not shown")`` counts
        the rest. Shared by the instances of a master that do not override its rows.
        """
        key = (id(node.elem) if self._overrides(node, "Property") else None, id(node.mshape))
        got = self._data_cache.get(key)
        if got is not None:
            return got
        out: list[tuple[str, str, str]] = []
        more = 0
        for row, cells in self.row_map(node, "Property").items():
            inv = cells.get("Invisible")
            if inv is not None and truthy(inv.get("V")):
                continue
            vc = cells.get("Value")
            if vc is None:
                continue
            value = vc.get("V") or ""
            # A master default such as V="0" F="No Formula" is shown empty by Visio.
            if not value.strip() or (vc.get("F") or "") == "No Formula":
                continue
            if len(out) >= limits.MAX_DATA_ROWS:
                more += 1
                continue
            label = (cells["Label"].get("V") if "Label" in cells else "") or row
            out.append((limits.cut(label, limits.MAX_VALUE_CHARS),
                        row[:limits.MAX_VALUE_CHARS], limits.cut(value, limits.MAX_VALUE_CHARS)))
        if more:
            out.append(("…", "", f"{more} more rows not shown"))
        self._data_cache[key] = out
        return out

    def hyperlinks(self, node: Node) -> list[tuple[str, str, str]]:
        """``(address, subaddress, description)``; at most ``limits.MAX_DATA_ROWS`` of them."""
        out: list[tuple[str, str, str]] = []
        more = 0
        for cells in self.row_map(node, "Hyperlink").values():
            def v(n: str) -> str:
                return limits.cut((cells[n].get("V") or "") if n in cells else "",
                                  limits.MAX_VALUE_CHARS)
            if v("Address") or v("SubAddress"):
                if len(out) >= limits.MAX_DATA_ROWS:
                    more += 1
                    continue
                out.append((v("Address"), v("SubAddress"), v("Description")))
        if more:
            out.append(("", "", f"{more} more hyperlinks not shown"))
        return out

    # ------------------------------------------------------------------ text
    def own_text(self, node: Node) -> str:
        """Text of the shape itself: the instance ``<Text>``, else the master's (R2.8-R2.10).

        Cut at ``limits.MAX_TEXT_CHARS``. A master's text is built once for all the instances
        that do not override the master's fields.
        """
        t = node.elem.find(V + "Text")
        if t is None and node.mshape is not None:
            t = node.mshape.find(V + "Text")
        if t is None:
            return ""
        fields_from = node.elem if self._overrides(node, "Field") else node.mshape
        key = (id(t), id(fields_from))
        got = self._text_cache.get(key)
        if got is None:
            got = self._build_text(node, t)
            self._text_cache[key] = got
        return got

    def _build_text(self, node: Node, t: ET.Element) -> str:
        """Read at most 4 × ``MAX_TEXT_CHARS`` raw characters, normalise, then cut."""
        room = 4 * limits.MAX_TEXT_CHARS
        parts: list[str] = []
        fields: dict[str, dict[str, ET.Element]] | None = None

        def add(piece: str) -> None:
            nonlocal room
            if piece:
                if room > 0:
                    parts.append(piece[:room])
                room -= len(piece)

        add(t.text or "")
        for child in t:
            if room < 0:
                break
            if local(child.tag) == "fld":
                shown: list[str] = []
                size = 0
                for piece in child.itertext():
                    shown.append(piece)
                    size += len(piece)
                    if size > room:
                        break
                value = "".join(shown)
                if not value:
                    if fields is None:
                        fields = self.row_map(node, "Field")
                    ix = child.get("IX")
                    cells = fields.get(ix) if ix is not None else None
                    if cells is not None and "Value" in cells:
                        value = cells["Value"].get("V") or ""
                add(value)
            add(child.tail or "")
        text = normalize_text("".join(parts))
        if room < 0:
            return f"{text[:limits.MAX_TEXT_CHARS]} … [cut at {limits.MAX_TEXT_CHARS} characters]"
        return limits.cut(text, limits.MAX_TEXT_CHARS)

    # ------------------------------------------------------------------ geometry
    def local_transform(self, node: Node) -> Affine:
        w = num(self.cell(node, "Width"))
        h = num(self.cell(node, "Height"))
        px, py = num(self.cell(node, "PinX")), num(self.cell(node, "PinY"))
        lx = num(self.cell(node, "LocPinX"), w / 2)
        ly = num(self.cell(node, "LocPinY"), h / 2)
        ang = num(self.cell(node, "Angle"))
        sx = -1.0 if truthy(self.cell(node, "FlipX")) else 1.0
        sy = -1.0 if truthy(self.cell(node, "FlipY")) else 1.0
        cos, sin = math.cos(ang), math.sin(ang)
        a, b, c, d = cos * sx, sin * sx, -sin * sy, cos * sy
        return (a, b, c, d, px - (a * lx + c * ly), py - (b * lx + d * ly))

    def size(self, node: Node) -> tuple[float, float]:
        return num(self.cell(node, "Width")), num(self.cell(node, "Height"))
