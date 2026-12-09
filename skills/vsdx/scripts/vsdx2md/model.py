"""Data model of one parsed drawing: pages, elements, links, containers, warnings.

Coordinates are page inches on paper (drawing units × PageScale / DrawingScale), origin at
the bottom-left corner of the page, as Visio stores them. A bounding box is
``(x0, y0, x1, y1)`` with ``x0 <= x1`` and ``y0 <= y1``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

BBox = tuple[float, float, float, float]

# Link direction after normalisation: ``source`` → ``target`` for FORWARD and THEME.
FORWARD = "forward"        # an arrowhead at the target end only
BOTH = "both"              # arrowheads at both ends
NONE = "none"              # explicitly no arrowheads
THEME = "theme"            # unresolved arrowheads from the theme; orientation per R3.13

# How a link end found its shape.
GLUED = "glued"            # a Connects row glues the end
POSITION = "position"      # no glue; the end lies within the tolerance of an element
DANGLING = "dangling"      # no glue and no element near the end


@dataclass
class DataField:
    label: str
    name: str
    value: str


@dataclass
class Hyperlink:
    address: str
    subaddress: str
    description: str


@dataclass
class Element:
    id: str
    master: str            # master NameU stem, "" for a shape without master
    kind: str              # "shape", "group" or "image"
    text: str
    bbox: BBox
    data: list[DataField] = field(default_factory=list)
    hyperlinks: list[Hyperlink] = field(default_factory=list)
    containers: list[str] = field(default_factory=list)   # container IDs, outermost last
    inside: str | None = None      # ID of the element whose box holds this one (same group)
    group: str | None = None       # ID of the top-level group this element belongs to
    categories: list[str] = field(default_factory=list)   # User.msvShapeCategories (R2.19)


@dataclass
class End:
    target: str | None     # element, container or link ID
    target_kind: str | None  # "element", "container", "link" or None
    how: str               # GLUED, POSITION or DANGLING
    x: float
    y: float
    distance: float = 0.0  # inches to the target box, POSITION only


@dataclass
class Style:
    color: str             # "#rrggbb", "theme" or ""
    pattern: str           # Visio LinePattern number, "theme" or ""
    weight_pt: float | None


@dataclass
class Link:
    id: str
    master: str
    label: str
    direction: str         # FORWARD, BOTH, NONE or THEME
    source: End            # after normalisation: the arrow points source → target
    target: End
    style: Style


@dataclass
class Container:
    id: str
    kind: str              # "lane", "phase", "container"
    title: str
    bbox: BBox
    members: list[str] = field(default_factory=list)   # element IDs


@dataclass
class Warning:
    code: str
    refs: list[str]
    message: str


@dataclass
class Page:
    index: int             # 1-based position in pages.xml
    id: str
    name: str
    name_u: str
    background: bool
    background_page: str | None   # name of the background page this page uses
    width: float
    height: float
    elements: list[Element] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    containers: list[Container] = field(default_factory=list)
    warnings: list[Warning] = field(default_factory=list)
    xml_bytes: int = 0
    stats: dict[str, int] = field(default_factory=dict)
    # Type="Foreign" shapes that are not elements: (shape ID, ID of the element, container or
    # link that holds it, or None) — R6 ``uninterpreted-shape``.
    foreign: list[tuple[str, str | None]] = field(default_factory=list)
    _index: dict[str, Element] = field(default_factory=dict, repr=False, compare=False)
    _indexed: int = field(default=-1, repr=False, compare=False)

    def element(self, eid: str) -> Element | None:
        """The first element with ``eid``; the index follows appends to ``elements``."""
        if self._indexed != len(self.elements):
            self._index = {}
            for e in self.elements:
                self._index.setdefault(e.id, e)
            self._indexed = len(self.elements)
        return self._index.get(eid)


@dataclass
class Drawing:
    file: str
    pages: list[Page] = field(default_factory=list)

    @property
    def foreground(self) -> list[Page]:
        return [p for p in self.pages if not p.background]
