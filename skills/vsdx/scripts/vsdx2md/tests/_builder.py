"""Synthetic Visio packages for the tests (TASK 032 R11.3-R11.4).

The builder writes the parts a Visio 2013+ drawing needs and nothing more: content types,
package and document relationships, ``pages.xml`` with one part per page, optional masters
and style sheets. Shapes are written as XML strings by :func:`shape` and :func:`line`, so a
test states exactly the cells it relies on.

Example::

    page = Page("Flow", [shape(1, x=1, y=1, text="A"), shape(2, x=4, y=1, text="B"),
                         line(3, 1.5, 1, 3.5, 1, end_arrow=1)],
                connects=[(3, "BeginX", 1), (3, "EndX", 2)])
    build(path, [page])
"""
from __future__ import annotations

import math
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

NS_V = "http://schemas.microsoft.com/office/visio/2012/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PR = "http://schemas.openxmlformats.org/package/2006/relationships"
RT = "http://schemas.microsoft.com/visio/2010/relationships"
ROOT_ATTRS = f'xmlns="{NS_V}" xmlns:r="{NS_R}" xml:space="preserve"'


def cell(name: str, value, formula: str | None = None) -> str:
    f = f" F={quoteattr(formula)}" if formula is not None else ""
    return f"<Cell N={quoteattr(name)} V={quoteattr(str(value))}{f}/>"


def section(name: str, rows: list[tuple[str, dict]]) -> str:
    """``rows`` = ``[(row name or IX, {cell: value or (value, formula)})]``."""
    out = [f"<Section N={quoteattr(name)}>"]
    for key, cells in rows:
        attr = f"IX={quoteattr(key[1:])}" if key.startswith("#") else f"N={quoteattr(key)}"
        out.append(f"<Row {attr}>")
        for n, v in cells.items():
            out.append(cell(n, *v) if isinstance(v, tuple) else cell(n, v))
        out.append("</Row>")
    out.append("</Section>")
    return "".join(out)


def props(*rows: tuple) -> str:
    """Shape Data: ``(name, label, value)`` or ``(name, label, value, invisible)``."""
    return section("Property", [
        (r[0], {"Label": r[1], "Value": r[2], **({"Invisible": 1} if len(r) > 3 and r[3]
                                                   else {})}) for r in rows])


def user(**values) -> str:
    return section("User", [(k, {"Value": v}) for k, v in values.items()])


def text_xml(text: str | None) -> str:
    if text is None:
        return ""
    return f"<Text>{escape(text)}</Text>"


def rect_geometry(w: float, h: float) -> str:
    """A closed rectangle Geometry section, so LibreOffice draws the fill."""
    pts = [(0, 0), (w, 0), (w, h), (0, h), (0, 0)]
    rows = "".join(f'<Row T="{"MoveTo" if i == 0 else "LineTo"}" IX="{i + 1}">'
                   f'{cell("X", x)}{cell("Y", y)}</Row>' for i, (x, y) in enumerate(pts))
    return f'<Section N="Geometry" IX="0">{cell("NoFill", 0)}{cell("NoLine", 0)}{rows}</Section>'


def shape(sid, *, x=1.0, y=1.0, w=1.0, h=0.5, text=None, master=None, master_shape=None,
          type=None, name_u=None, cells: dict | None = None, extra: str = "",
          children: list[str] = (), attrs: dict | None = None, raw_text: str | None = None,
          fill: str | None = None) -> str:
    """A 2D shape; ``x``/``y`` are the pin, the local pin is the box centre.

    ``fill`` = ``#rrggbb`` adds a rectangle geometry with that solid fill and no line.
    """
    if fill is not None:
        cells = {"FillForegnd": fill, "FillBkgnd": fill, "FillPattern": 1, "LinePattern": 0,
                 **(cells or {})}
        extra = rect_geometry(w, h) + extra
    a = {"ID": sid}
    if type:
        a["Type"] = type
    if master is not None:
        a["Master"] = master
    if master_shape is not None:
        a["MasterShape"] = master_shape
    if name_u:
        a["NameU"] = name_u
    a.update(attrs or {})
    head = " ".join(f"{k}={quoteattr(str(v))}" for k, v in a.items())
    cs = {"PinX": x, "PinY": y, "Width": w, "Height": h, "LocPinX": w / 2, "LocPinY": h / 2}
    if master is not None or master_shape is not None:
        cs = {}
        cs.update({"PinX": x, "PinY": y})
    cs.update(cells or {})
    body = "".join(cell(k, *v) if isinstance(v, tuple) else cell(k, v) for k, v in cs.items())
    kids = f"<Shapes>{''.join(children)}</Shapes>" if children else ""
    txt = raw_text if raw_text is not None else text_xml(text)
    return f"<Shape {head}>{body}{extra}{txt}{kids}</Shape>"


def line(sid, bx, by, ex, ey, *, text=None, begin_arrow=None, end_arrow=None, master=None,
         cells: dict | None = None, extra: str = "") -> str:
    """A 1D shape from (bx, by) to (ex, ey) in its parent's coordinates."""
    length = math.hypot(ex - bx, ey - by)
    cs = {"BeginX": bx, "BeginY": by, "EndX": ex, "EndY": ey, "PinX": (bx + ex) / 2,
          "PinY": (by + ey) / 2, "Width": length, "Height": 0, "LocPinX": length / 2,
          "LocPinY": 0, "Angle": math.atan2(ey - by, ex - bx)}
    if begin_arrow is not None:
        cs["BeginArrow"] = begin_arrow
    if end_arrow is not None:
        cs["EndArrow"] = end_arrow
    cs.update(cells or {})
    a = f' Master="{master}"' if master is not None else ""
    body = "".join(cell(k, *v) if isinstance(v, tuple) else cell(k, v) for k, v in cs.items())
    return f'<Shape ID="{sid}"{a}>{body}{extra}{text_xml(text)}</Shape>'


@dataclass
class Page:
    name: str
    shapes: list[str] = field(default_factory=list)
    connects: list[tuple] = field(default_factory=list)   # (from id, BeginX|EndX, to id)
    width: float = 11.0
    height: float = 8.5
    background: bool = False
    back_page: int | None = None          # index into the page list
    page_scale: float | None = None
    drawing_scale: float | None = None
    name_u: str | None = None
    raw: str | None = None                # replaces the whole page part


@dataclass
class Master:
    id: int
    name_u: str
    shapes: list[str]                     # the master part's top-level shapes


NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_VT = "http://schemas.microsoft.com/office/visio/2012/theme"
RT_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"


def theme(enum: int, connector: list[tuple] = (), shape: list[tuple] = ()) -> str:
    """A theme part: ``connector``/``shape`` = ``[(start, end, pattern), ...]`` line styles."""
    def styles(tag, rows):
        body = "".join(f'<vt:lineStyle><vt:lineEx rndg="0" start="{a}" startSize="2" end="{z}" '
                       f'endSize="2" pattern="{pat}"/></vt:lineStyle>' for a, z, pat in rows)
        return f"<vt:{tag}>{body}</vt:{tag}>"
    return (f'<?xml version="1.0" encoding="UTF-8"?><a:theme xmlns:a="{NS_A}" '
            f'xmlns:vt="{NS_VT}" name="T{enum}"><a:themeElements><a:extLst><a:ext uri="x">'
            f'<vt:schemeID schemeEnum="{enum}" schemeGUID="{{00000000-0000-0000-0000-'
            f'000000000000}}"/></a:ext></a:extLst></a:themeElements><a:extLst><a:ext uri="y">'
            f"<vt:lineStyles>{styles('fmtConnectorSchemeLineStyles', connector)}"
            f"{styles('fmtSchemeLineStyles', shape)}</vt:lineStyles></a:ext></a:extLst>"
            "</a:theme>")


def _rels(rels: list[tuple[str, str, str]]) -> str:
    body = "".join(f'<Relationship Id="{rid}" Type="{t}" Target="{target}"/>'
                   for rid, t, target in rels)
    return f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{NS_PR}">{body}</Relationships>'


def _page_part(p: Page) -> str:
    if p.raw is not None:
        return p.raw
    conn = "".join(f'<Connect FromSheet="{f}" FromCell="{c}" ToSheet="{t}"/>'
                   for f, c, t in p.connects)
    connects = f"<Connects>{conn}</Connects>" if p.connects else ""
    return (f'<?xml version="1.0" encoding="UTF-8"?><PageContents {ROOT_ATTRS}>'
            f"<Shapes>{''.join(p.shapes)}</Shapes>{connects}</PageContents>")


def parts(pages: list[Page], masters: list[Master] = (), styles: str = "",
          colors: str = "", with_pages: bool = True, themes: list[str] = (),
          page_cells: str = "") -> dict[str, str | bytes]:
    out: dict[str, str | bytes] = {}
    out["[Content_Types].xml"] = (
        '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/'
        'package/2006/content-types"><Default Extension="rels" ContentType="application/'
        'vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType='
        '"application/xml"/><Override PartName="/visio/document.xml" ContentType="application/'
        'vnd.ms-visio.drawing.main+xml"/><Override PartName="/visio/pages/pages.xml" '
        'ContentType="application/vnd.ms-visio.pages+xml"/>'
        + "".join(f'<Override PartName="/visio/pages/page{i}.xml" ContentType="application/'
                  'vnd.ms-visio.page+xml"/>' for i in range(1, len(pages) + 1))
        + ('<Override PartName="/visio/masters/masters.xml" ContentType="application/'
           'vnd.ms-visio.masters+xml"/>' if masters else "")
        + "".join(f'<Override PartName="/visio/masters/master{i}.xml" ContentType="application/'
                  'vnd.ms-visio.master+xml"/>' for i in range(1, len(masters) + 1))
        + "</Types>")
    out["_rels/.rels"] = _rels([("rId1", f"{RT}/document", "visio/document.xml")])
    out["visio/document.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8"?><VisioDocument {ROOT_ATTRS}>'
        f"{('<Colors>' + colors + '</Colors>') if colors else ''}"
        f"{('<StyleSheets>' + styles + '</StyleSheets>') if styles else ''}</VisioDocument>")
    doc_rels = []
    if with_pages:
        doc_rels.append(("rId1", f"{RT}/pages", "pages/pages.xml"))
    if masters:
        doc_rels.append(("rId2", f"{RT}/masters", "masters/masters.xml"))
    for i, th in enumerate(themes, start=1):
        doc_rels.append((f"rIdT{i}", RT_THEME, f"theme/theme{i}.xml"))
        out[f"visio/theme/theme{i}.xml"] = th
    out["visio/_rels/document.xml.rels"] = _rels(doc_rels)
    if with_pages:
        entries = []
        for i, p in enumerate(pages, start=1):
            a = {"ID": i - 1, "NameU": p.name_u or p.name, "Name": p.name}
            if p.background:
                a["Background"] = 1
            if p.back_page is not None:
                a["BackPage"] = p.back_page
            head = " ".join(f"{k}={quoteattr(str(v))}" for k, v in a.items())
            sheet = cell("PageWidth", p.width) + cell("PageHeight", p.height) + page_cells
            if p.page_scale is not None:
                sheet += cell("PageScale", p.page_scale)
            if p.drawing_scale is not None:
                sheet += cell("DrawingScale", p.drawing_scale)
            entries.append(f'<Page {head}><PageSheet>{sheet}</PageSheet>'
                           f'<Rel r:id="rId{i}"/></Page>')
            out[f"visio/pages/page{i}.xml"] = _page_part(p)
        out["visio/pages/pages.xml"] = (f'<?xml version="1.0" encoding="UTF-8"?>'
                                        f"<Pages {ROOT_ATTRS}>{''.join(entries)}</Pages>")
        out["visio/pages/_rels/pages.xml.rels"] = _rels(
            [(f"rId{i}", f"{RT}/page", f"page{i}.xml") for i in range(1, len(pages) + 1)])
    if masters:
        entries = []
        for i, mm in enumerate(masters, start=1):
            entries.append(f'<Master ID="{mm.id}" NameU={quoteattr(mm.name_u)} '
                           f'Name={quoteattr(mm.name_u)}><Rel r:id="rId{i}"/></Master>')
            out[f"visio/masters/master{i}.xml"] = (
                f'<?xml version="1.0" encoding="UTF-8"?><MasterContents {ROOT_ATTRS}>'
                f"<Shapes>{''.join(mm.shapes)}</Shapes></MasterContents>")
        out["visio/masters/masters.xml"] = (f'<?xml version="1.0" encoding="UTF-8"?>'
                                            f"<Masters {ROOT_ATTRS}>{''.join(entries)}</Masters>")
        out["visio/masters/_rels/masters.xml.rels"] = _rels(
            [(f"rId{i}", f"{RT}/master", f"master{i}.xml") for i in range(1, len(masters) + 1)])
    return out


def write(path: Path, files: dict[str, str | bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data.encode("utf-8") if isinstance(data, str) else data)
    return path


def build(path: Path, pages: list[Page], masters: list[Master] = (), styles: str = "",
          colors: str = "", with_pages: bool = True, themes: list[str] = (),
          page_cells: str = "") -> Path:
    return write(path, parts(pages, masters, styles, colors, with_pages, themes, page_cells))
