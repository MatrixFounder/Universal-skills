"""Build the graph of one page: elements, links, containers (TASK 032 R3).

Classification of a shape (resolved through its master, see ``shapes.Resolver``); the first
rule that applies decides:

* 1D (``BeginX`` resolves) → a link, if it is top-level or glued (R3.1);
* ``Type="Guide"`` → ignored (R3.2);
* ``msvStructureType`` = Container → a container; Swimlane → lane, Phase → phase (R3.3);
* ``msvStructureType`` = List or Heading → structure: not an element, walked for containers
  (R3.4);
* ``Type="Foreign"`` → an image element (R3.5);
* any other 2D shape → an element when it has text, Shape Data or a glued end (R3.7).

A group without link ends inside it is one element whose text joins its members' texts. A
group with link ends inside is split: each member with text or link ends is an element of its
own (R3.6-R3.7). Glue on such a group resolves to its *body* — the member whose box covers at
least ``BODY_COVER`` of the group's box — when one exists.

Every shape on a page carries an ``ID`` of one to ten ASCII digits that no other shape of the
page repeats (the VSDX schema declares it a required ``xs:unsignedInt``); any other ID is
``BadInput``. The ID is what the output prints as ``#ID``, and what every lookup keys on.

Work that one shape can repeat — box candidates, merged rows, ``DEPENDSON`` terms, container
memberships — is charged to the drawing's ``limits.Budget``.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from . import limits
from . import model as m
from .exceptions import BadInput
from .package import R_ID, Package, V
from .shapes import IDENTITY, Node, Resolver, apply, compose, num, small_int, stem, truthy

ATTACH_TOLERANCE = 0.15       # inches on paper (R3.14, D7)
BODY_COVER = 0.9              # share of a group's area its body member covers
CONTAINS_SLACK = 0.01         # inches; a member box may overhang its holder by this much
_SHEET_REF = re.compile(r"Sheet\.(\d+)!")
_SHEET_NAME = re.compile(r"Sheet\.\d+")
_DEPENDSON = re.compile(r"DEPENDSON\(\s*([0-9]{1,9})\s*,([^()]*(?:\([^()]*\)[^()]*)*)\)")
_SHAPE_ID = re.compile(r"[0-9]{1,10}")


def _area(b: m.BBox) -> float:
    return max(b[2] - b[0], 0.0) * max(b[3] - b[1], 0.0)


def _contains(outer: m.BBox, inner: m.BBox, slack: float = CONTAINS_SLACK) -> bool:
    return (outer[0] - slack <= inner[0] and outer[1] - slack <= inner[1]
            and inner[2] <= outer[2] + slack and inner[3] <= outer[3] + slack)


def _distance(b: m.BBox, x: float, y: float) -> float:
    dx = max(b[0] - x, 0.0, x - b[2])
    dy = max(b[1] - y, 0.0, y - b[3])
    return (dx * dx + dy * dy) ** 0.5


class _BoxIndex:
    """Which boxes, grown by ``margin``, contain a point — without a scan of every box.

    A box goes into a grid whose cell is the smallest power of two (at least 1 in) that the
    grown box fits in, so it covers at most 2 × 2 cells of that level. The cells holding the
    point at every level yield a superset of the boxes containing it; callers apply their exact
    test to the candidates. Candidates come back as indices in input order, so a caller that
    keeps the first of equal results gets the same answer as a scan. Boxes with non-finite
    coordinates are always candidates.

    Each grown edge moves out by a further ``PAD`` × (1 + |edge|): a caller's own arithmetic
    (a distance, a sum) may round a point across an edge by a few ulps, and a point a few ulps
    outside a cell boundary would otherwise miss the box.

    Used for attachment by position (R3.14), container membership by geometry (R3.18) and
    the smallest holder inside a split group (R3.6), which would otherwise compare every pair.
    """

    MAX_LEVEL = 1000                      # 2**1000 in; larger boxes are always candidates
    PAD = 1e-9                            # relative edge pad, far above rounding error

    def __init__(self, boxes: list[m.BBox], margin: float) -> None:
        self.levels: dict[int, dict[tuple[int, int], list[int]]] = defaultdict(
            lambda: defaultdict(list))
        self.always: list[int] = []
        self.count = len(boxes)
        for i, b in enumerate(boxes):
            x0, y0, x1, y1 = b[0] - margin, b[1] - margin, b[2] + margin, b[3] + margin
            x0, y0 = x0 - self.PAD * (1.0 + abs(x0)), y0 - self.PAD * (1.0 + abs(y0))
            x1, y1 = x1 + self.PAD * (1.0 + abs(x1)), y1 + self.PAD * (1.0 + abs(y1))
            size = max(x1 - x0, y1 - y0, 1.0)
            if not all(math.isfinite(v) for v in (x0, y0, x1, y1, size)):
                self.always.append(i)
                continue
            level = math.ceil(math.log2(size))
            if level > self.MAX_LEVEL:
                self.always.append(i)
                continue
            cell = 2.0 ** level
            grid = self.levels[level]
            for cx in range(math.floor(x0 / cell), math.floor(x1 / cell) + 1):
                for cy in range(math.floor(y0 / cell), math.floor(y1 / cell) + 1):
                    grid[(cx, cy)].append(i)

    def candidates(self, x: float, y: float, budget: limits.Budget | None = None) -> list[int]:
        """Indices of the boxes that may hold ``(x, y)``; their count is charged to ``budget``."""
        hits: set[int] = set(self.always)
        if math.isfinite(x) and math.isfinite(y):
            for level, grid in self.levels.items():
                cell = 2.0 ** level
                hits.update(grid.get((math.floor(x / cell), math.floor(y / cell)), ()))
        if budget is not None:
            budget.spend(len(hits) + 1)
        return sorted(hits)


def _dependson(formula: str) -> dict[int, list[str]]:
    """``DEPENDSON(t, Sheet.N!SheetRef(), …)`` terms of a Relationships formula → {t: [N…]}.

    Each referenced sheet is listed once per type, in formula order.
    """
    out: dict[int, list[str]] = defaultdict(list)
    for t, args in _DEPENDSON.findall(formula or ""):
        out[int(t)].extend(_SHEET_REF.findall(args))
    return {t: list(dict.fromkeys(refs)) for t, refs in out.items()}


class PageBuilder:
    def __init__(self, resolver: Resolver, pkg: Package, part: str, page: m.Page,
                 scale: float, schemes: tuple[str, ...] = ()) -> None:
        self.r = resolver
        self.pkg = pkg
        self.part = part
        self.page = page
        self.scale = scale
        self.schemes = schemes            # page ConnectorSchemeIndex, ThemeIndex
        self.nodes: dict[str, Node] = {}
        self.abs: dict[str, tuple] = {}
        self.box: dict[str, m.BBox] = {}
        self.is1d: dict[str, bool] = {}
        self.glue: dict[str, dict[str, str]] = defaultdict(dict)   # link id → {BeginX: to}
        self.glued_targets: set[str] = set()
        self.element_ids: dict[str, m.Element] = {}
        self.container_ids: dict[str, m.Container] = {}
        self.link_nodes: list[Node] = []
        self.redirect: dict[str, str] = {}      # split group id → body member id
        self.link_ids: set[str] = set()         # shapes that are links (R3.1)
        self.glue_inside: set[str] = set()      # groups with a glued non-1D shape below them
        self.split_ids: set[str] = set()        # split groups that became elements
        self.joined: set[str] = set()           # ... whose text joins their members' texts
        self.skipped = 0
        self._deps: dict[str, dict[int, list[str]]] = {}
        self._attach: _BoxIndex | None = None   # element boxes, built at the first unglued end

    # ------------------------------------------------------------------ geometry
    def _walk_geometry(self, nodes: list[Node], parent_t=IDENTITY) -> None:
        for n in nodes:
            sid = n.elem.get("ID")
            if sid is None or not _SHAPE_ID.fullmatch(sid):
                raise BadInput(f"{self.pkg.name}: page {self.page.index}: a shape ID is missing "
                               "or is not a number of at most 10 digits",
                               details={"filename": self.pkg.name, "page": self.page.index})
            if sid in self.nodes:
                raise BadInput(f"{self.pkg.name}: page {self.page.index}: shape ID {sid} appears "
                               "twice", details={"filename": self.pkg.name, "page": self.page.index})
            self.nodes[n.id] = n
            t = compose(parent_t, self.r.local_transform(n))
            self.abs[n.id] = (parent_t, t)
            self.is1d[n.id] = self.r.cell(n, "BeginX") is not None
            if self.is1d[n.id]:
                bx, by = self._point(n, "BeginX", "BeginY")
                ex, ey = self._point(n, "EndX", "EndY")
                self.box[n.id] = (min(bx, ex), min(by, ey), max(bx, ex), max(by, ey))
            else:
                w, h = self.r.size(n)
                pts = [apply(t, x, y) for x, y in ((0, 0), (w, 0), (0, h), (w, h))]
                xs = [p[0] * self.scale for p in pts]
                ys = [p[1] * self.scale for p in pts]
                self.box[n.id] = (min(xs), min(ys), max(xs), max(ys))
            self._walk_geometry(n.children, t)

    def _point(self, n: Node, cx: str, cy: str) -> tuple[float, float]:
        parent_t = self.abs[n.id][0]
        x, y = apply(parent_t, num(self.r.cell(n, cx)), num(self.r.cell(n, cy)))
        return x * self.scale, y * self.scale

    # ------------------------------------------------------------------ classification
    def _has_glue_inside(self, n: Node) -> bool:
        return n.id in self.glue_inside

    def _mark_glue_inside(self) -> None:
        """Every ancestor of a glued 2D shape holds glue inside: one walk up per target."""
        for ts in self.glued_targets:
            node = self.nodes.get(ts)
            if node is None or self.is1d[ts]:
                continue
            p = node.parent
            while p is not None and p.id not in self.glue_inside:
                self.glue_inside.add(p.id)
                p = p.parent

    def _gather_text(self, n: Node) -> str:
        def texts():
            yield self.r.own_text(n)
            for d in n.descendants():
                self.r.budget.spend(1)
                if not self.is1d[d.id]:
                    yield self.r.own_text(d)
        return _join_cut(texts())

    def _charge(self, *texts: str) -> None:
        self.r.budget.charge(sum(len(t) for t in texts if t))

    def _master_name(self, n: Node) -> str:
        """The master name, cut at ``limits.MAX_VALUE_CHARS`` like any other name."""
        if n.mshape is None or n.master is None:
            return ""
        sub = n.mshape.get("NameU") or ""
        if n.elem.get("MasterShape") and sub and not _SHEET_NAME.fullmatch(sub):
            return limits.cut(stem(sub), limits.MAX_VALUE_CHARS)
        return limits.cut(n.master.name_u, limits.MAX_VALUE_CHARS)

    def _make_element(self, n: Node, text: str, kind: str, group: str | None) -> m.Element:
        e = m.Element(
            id=n.id, master=self._master_name(n), kind=kind, text=text, bbox=self.box[n.id],
            data=[m.DataField(lbl, name, val) for lbl, name, val in self.r.shape_data(n)],
            hyperlinks=[m.Hyperlink(a, s, d) for a, s, d in self.r.hyperlinks(n)],
            group=group, categories=sorted(self.r.categories(n)),
        )
        # Every string the output carries is charged, row names and sub-addresses included:
        # a master's rows reach every instance.
        self._charge(text, e.master, *(f.label for f in e.data), *(f.name for f in e.data),
                     *(f.value for f in e.data), *(h.address for h in e.hyperlinks),
                     *(h.subaddress for h in e.hyperlinks),
                     *(h.description for h in e.hyperlinks))
        self.element_ids[n.id] = e
        self.page.elements.append(e)
        return e

    def _make_container(self, n: Node) -> None:
        cats = self.r.categories(n)
        kind = "lane" if "Swimlane" in cats else "phase" if "Phase" in cats else "container"
        title = (self.r.user(n, "visHeadingText") or "").strip() or self.r.own_text(n)
        if not title:
            for d in n.descendants():
                self.r.budget.spend(1)
                if self.r.structure_type(d) == "Heading":
                    title = self.r.own_text(d)
                    if title:
                        break
        title = limits.cut(title.replace("\n", " "), limits.MAX_TEXT_CHARS)
        self._charge(title)
        c = m.Container(n.id, kind, title, self.box[n.id])
        self.container_ids[n.id] = c
        self.page.containers.append(c)

    def _visit(self, n: Node, group: str | None) -> None:
        if self.is1d[n.id] or n.type == "Guide":
            return
        st = self.r.structure_type(n)
        if st == "Container":
            self._make_container(n)
            for c in n.children:
                self._visit_structure(c)
            return
        if st in ("List", "Heading"):
            for c in n.children:
                self._visit_structure(c)
            return
        if n.type == "Foreign":
            self._make_element(n, self.r.own_text(n), "image", group)
            return
        if n.children and self._has_glue_inside(n):
            self._split_group(n, group)
            return
        text = self._gather_text(n) if n.children else self.r.own_text(n)
        if text or n.id in self.glued_targets or self.r.shape_data(n):
            self._make_element(n, text, "group" if n.type == "Group" else "shape", group)
        else:
            self.skipped += 1
        for c in n.children:                     # containers drawn inside a group (R3.3)
            self._visit_structure(c)

    def _visit_structure(self, n: Node) -> None:
        """Inside lists, headings and containers only nested containers matter."""
        if self.is1d[n.id]:
            return
        if self.r.structure_type(n) == "Container":
            self._make_container(n)
        for c in n.children:
            self._visit_structure(c)

    def _split_group(self, g: Node, group: str | None) -> None:
        top = group or g.id
        before = len(self.page.elements)
        for c in g.children:
            self._visit(c, top)
        members = [e for e in self.page.elements[before:]]
        gbox = self.box[g.id]
        body = None
        if _area(gbox) > 0:
            covering = [e for e in members if e.group == top and
                        _area(e.bbox) >= BODY_COVER * _area(gbox) and _contains(gbox, e.bbox, 0.05)]
            if len(covering) == 1:
                body = covering[0]
        own = self.r.own_text(g)
        own_data = self.r.shape_data(g)
        if body is not None and not own:
            self.redirect[g.id] = body.id
            # R3.6: the body takes the group's Shape Data rows that it does not define itself.
            defined = {f.name for f in body.data}
            body.data += [m.DataField(lbl, name, val) for lbl, name, val in own_data
                          if name not in defined]
        elif own or own_data or g.id in self.glued_targets:
            # A nested split group's joined text already repeats its members: each member's
            # text is joined once, at every level (S-02).
            rest = own or _join_cut(e.text for e in members
                                    if e.text and e.id not in self.joined)
            self._make_element(g, rest, "group", group)
            self.split_ids.add(g.id)
            if not own:
                self.joined.add(g.id)
        if group is None:
            self._holders(members)

    def _holders(self, members: list[m.Element]) -> None:
        """``inside``: the smallest member box that holds a member, once per top-level group.

        A holder contains the member's lower-left corner; a stored corner, unlike a centre,
        cannot overflow or round. An element made for a split group is no holder: its members
        belong to it as a group, not as a box drawn inside another box.
        """
        holds = [h for h in members if h.id not in self.split_ids]
        index = _BoxIndex([h.bbox for h in holds], CONTAINS_SLACK)
        for e in members:
            if e.inside is not None:
                continue
            holders = [h for h in (holds[i] for i in index.candidates(e.bbox[0], e.bbox[1],
                                                                      self.r.budget))
                       if h is not e and _area(h.bbox) > _area(e.bbox)
                       and _contains(h.bbox, e.bbox)]
            if holders:
                e.inside = min(holders, key=lambda h: _area(h.bbox)).id

    # ------------------------------------------------------------------ links
    def _owner(self, sid: str | None) -> tuple[str | None, str | None]:
        """The element, container or link that ``sid`` or its nearest ancestor is (R3.9).

        A 1D shape that is not a link is drawing: the walk goes on to its parent. Each shape is
        visited once, so the walk ends whatever the parent chain holds.
        """
        seen: set[str] = set()
        while sid is not None and sid not in seen:
            seen.add(sid)
            if sid in self.element_ids:
                return sid, "element"
            if sid in self.redirect:
                return self.redirect[sid], "element"
            if sid in self.container_ids:
                return sid, "container"
            if sid in self.link_ids:
                return sid, "link"
            n = self.nodes.get(sid)
            sid = n.parent.id if n is not None and n.parent is not None else None
        return None, None

    def _end(self, link: Node, which: str) -> m.End:
        cx, cy = ("BeginX", "BeginY") if which == "BeginX" else ("EndX", "EndY")
        x, y = self._point(link, cx, cy)
        to = self.glue.get(link.id, {}).get(which)
        if to is not None:
            target, kind = self._owner(to)
            if target is not None:
                return m.End(target, kind, m.GLUED, x, y)
        if self._attach is None:
            self._attach = _BoxIndex([e.bbox for e in self.page.elements], ATTACH_TOLERANCE)
        best = None
        for i in self._attach.candidates(x, y, self.r.budget):
            e = self.page.elements[i]
            d = _distance(e.bbox, x, y)
            if d <= ATTACH_TOLERANCE:
                key = (round(d, 6), _area(e.bbox))
                if best is None or key < best[0]:
                    best = (key, e, d)
        if best is not None:
            return m.End(best[1].id, "element", m.POSITION, x, y, best[2])
        return m.End(None, None, m.DANGLING, x, y)

    def _arrow(self, n: Node, name: str) -> int | None:
        """Arrow index at one end; ``None`` when the theme gives it and cannot be read.

        A missing cell, and a value that is neither a finite number nor ``Themed``, count as no
        arrow (R3.10).
        """
        v = self.r.cell(n, name)
        if v == "Themed":
            lx = self.r.theme_line(n, self.schemes)
            if lx is None:
                return None
            return lx.start if name == "BeginArrow" else lx.end
        return int(num(v, 0.0))

    def _style(self, n: Node) -> m.Style:
        color = self.r.color(self.r.cell(n, "LineColor"))
        pattern = self.r.cell(n, "LinePattern") or ""
        if pattern == "Themed":
            lx = self.r.theme_line(n, self.schemes)
            pattern = lx.pattern if lx is not None and lx.pattern else "theme"
        if pattern != "theme" and small_int(pattern) is None:
            pattern = ""                # R5.5: a pattern number, ``theme`` or empty
        w = self.r.cell(n, "LineWeight")
        weight = None if w in (None, "Themed") else round(num(w) * 72, 2)
        return m.Style(color, pattern, weight)

    def _make_link(self, n: Node) -> m.Link:
        begin, end = self._end(n, "BeginX"), self._end(n, "EndX")
        b, e = self._arrow(n, "BeginArrow"), self._arrow(n, "EndArrow")
        if b is None or e is None:
            # R3.13: read toward the end that has an arrow, or the only end that may have one.
            reverse = (b is not None and b > 0) or (e is not None and e == 0)
            direction, src, dst = (m.THEME, end, begin) if reverse else (m.THEME, begin, end)
        elif b > 0 and e > 0:
            direction, src, dst = m.BOTH, begin, end
        elif e > 0:
            direction, src, dst = m.FORWARD, begin, end
        elif b > 0:
            direction, src, dst = m.FORWARD, end, begin
        else:
            direction, src, dst = m.NONE, begin, end
        label = self.r.own_text(n)
        master = self._master_name(n)
        self._charge(label, master)
        return m.Link(n.id, master, label, direction, src, dst, self._style(n))

    # ------------------------------------------------------------------ containers
    def _refs(self, n: Node) -> dict[int, list[str]]:
        """``DEPENDSON`` terms of a shape's Relationships formula, parsed once per formula."""
        formula = self.r.formula(n, "Relationships")
        got = self._deps.get(formula)
        if got is None:
            got = _dependson(formula)
            self.r.budget.spend(1 + sum(len(v) for v in got.values()))
            self._deps[formula] = got
        return got

    def _membership(self) -> None:
        pairs = 0

        def count(n: int = 1) -> None:
            nonlocal pairs
            pairs += n
            if pairs > limits.MAX_MEMBERSHIPS:
                raise BadInput(f"{self.pkg.name}: page {self.page.index} has more than "
                               f"{limits.MAX_MEMBERSHIPS} container memberships (membership "
                               "limit)", details={"filename": self.pkg.name,
                                                  "limit": "MAX_MEMBERSHIPS"})

        explicit: dict[str, set[str]] = defaultdict(set)     # container → members
        owners: dict[str, tuple[str | None, str | None]] = {}

        def owner(sid: str) -> tuple[str | None, str | None]:
            if sid not in owners:
                owners[sid] = self._owner(sid)
            return owners[sid]

        for sid, n in self.nodes.items():
            deps = self._refs(n)
            if not deps:
                continue
            refs = deps.get(4, [])
            if refs:
                self.r.budget.spend(len(refs))
            for ref in refs:                                 # n is a member of ref
                if ref in self.container_ids:
                    found, kind = owner(sid)
                    if kind == "element" and found not in explicit[ref]:
                        count()
                        explicit[ref].add(found)
            if sid in self.container_ids:
                for ref in deps.get(1, []):                  # n contains ref
                    found, kind = owner(ref)
                    if kind == "element" and found not in explicit[sid]:
                        count()
                        explicit[sid].add(found)
        # R3.18: a container lists its members with type-1 references; a type-4 reference on
        # the container itself only says which container holds it (F7).
        described = {sid for sid in self.container_ids if self._refs(self.nodes[sid]).get(1)}
        # Containers without references hold the elements whose box centre they contain.
        geometric = [c for cid, c in self.container_ids.items()
                     if cid not in explicit and cid not in described]
        by_geometry: dict[str, set[str]] = defaultdict(set)
        if geometric:
            index = _BoxIndex([c.bbox for c in geometric], 0.0)
            for e in self.page.elements:
                cx, cy = (e.bbox[0] + e.bbox[2]) / 2, (e.bbox[1] + e.bbox[3]) / 2
                for i in index.candidates(cx, cy, self.r.budget):
                    c = geometric[i]
                    if c.bbox[0] <= cx <= c.bbox[2] and c.bbox[1] <= cy <= c.bbox[3] \
                            and _area(e.bbox) < _area(c.bbox):
                        count()
                        by_geometry[c.id].add(e.id)
        for cid, c in self.container_ids.items():
            members = explicit.get(cid, set()) if cid in explicit or cid in described \
                else by_geometry.get(cid, set())
            c.members = sorted(members, key=_id_key)
        holding: dict[str, list[m.Container]] = defaultdict(list)
        for c in self.page.containers:
            for mid in c.members:
                holding[mid].append(c)
        for e in self.page.elements:
            e.containers = [c.id for c in sorted(holding.get(e.id, ()),
                                                 key=lambda c: _area(c.bbox))]

    # ------------------------------------------------------------------ main
    def build(self) -> m.Page:
        root = self.pkg.xml(self.part)
        tree = self.r.build_tree(root.find(V + "Shapes"))
        self._walk_geometry(tree)
        connects = root.find(V + "Connects")
        for c in (connects.findall(V + "Connect") if connects is not None else []):
            fs, fc, ts = c.get("FromSheet"), c.get("FromCell"), c.get("ToSheet")
            if fs and ts and fc in ("BeginX", "EndX") and self.is1d.get(fs):
                self.glue[fs][fc] = ts
                self.glued_targets.add(ts)
        self._mark_glue_inside()
        for n in tree:
            self._visit(n, None)
        # Links: every top-level 1D shape, and nested ones glued to something the page holds
        # (R3.1). A nested unglued line is drawing, such as a legend sample; so is one whose
        # glue names a missing shape or a guide (F37).
        self.link_ids = {n.id for n in self.nodes.values() if self.is1d[n.id] and n.parent is None}
        for n in self.nodes.values():
            if self.is1d[n.id] and n.parent is not None and n.id in self.glue:
                if any(self._owner(t)[0] is not None for t in self.glue[n.id].values()):
                    self.link_ids.add(n.id)
        self.link_nodes = [n for n in self.nodes.values() if n.id in self.link_ids]
        self.page.links = [self._make_link(n) for n in self.link_nodes]
        self._membership()
        # Images and OLE objects that are not elements: each is reported with the element,
        # container or link that holds it (R6 ``uninterpreted-shape``).
        self.page.foreign = [
            (n.id, self._owner(n.parent.id)[0] if n.parent is not None else None)
            for n in self.nodes.values() if n.type == "Foreign" and n.id not in self.element_ids]
        self.page.elements.sort(key=lambda e: (-round((e.bbox[1] + e.bbox[3]) / 2, 1),
                                               e.bbox[0], _id_key(e.id)))
        ends = [x for lk in self.page.links for x in (lk.source, lk.target)]
        self.page.stats = {
            "shapes": len(self.nodes),
            "elements": len(self.page.elements),
            "links": len(self.page.links),
            "containers": len(self.page.containers),
            "ends_glued": sum(1 for x in ends if x.how == m.GLUED),
            "ends_position": sum(1 for x in ends if x.how == m.POSITION),
            "ends_dangling": sum(1 for x in ends if x.how == m.DANGLING),
            "groups": sum(1 for n in self.nodes.values() if n.type == "Group"),
            "images": sum(1 for n in self.nodes.values() if n.type == "Foreign"),
            "skipped": self.skipped,
        }
        return self.page


def _id_key(sid: str) -> tuple[int, int, str]:
    """Numeric shape IDs in numeric order, then any other ID in text order."""
    k = small_int(sid)
    return (0, k, sid) if k is not None else (1, 0, sid)


def build_drawing(pkg: Package, document_part: str, resolver: Resolver | None = None, *,
                  only: int | None = None) -> m.Drawing:
    """Read every page of the document in ``pages.xml`` order (R3.22).

    ``only`` = N builds the graph of page N alone; the other pages keep their names, sizes
    and flags but no shapes. ``vsdx_fragment.py`` draws one page (review PERF-21).
    """
    r = resolver or Resolver(pkg, document_part)
    drawing = m.Drawing(pkg.name)
    pages_part = pkg.first_target(document_part, "/pages")
    if not pages_part or not pkg.has(pages_part):
        raise BadInput(f"{pkg.name}: the drawing has no pages (a stencil or template part?)",
                       details={"filename": pkg.name})
    page_els = pkg.xml(pages_part).findall(V + "Page")
    if not page_els:
        raise BadInput(f"{pkg.name}: the drawing has no pages", details={"filename": pkg.name})
    if len(page_els) > limits.MAX_PAGES:
        raise BadInput(f"{pkg.name}: the drawing has {len(page_els)} pages; the limit is "
                       f"{limits.MAX_PAGES} (page limit)",
                       details={"filename": pkg.name, "limit": "MAX_PAGES"})
    used: set[str] = set()

    def page_name(value: str | None) -> str:
        return limits.cut(value or "", limits.MAX_VALUE_CHARS)

    names_by_id = {p.get("ID"): page_name(p.get("Name") or p.get("NameU")) for p in page_els}
    for index, p in enumerate(page_els, start=1):
        sheet = p.find(V + "PageSheet")
        cells: dict[str, str | None] = {}
        if sheet is not None:
            ps_node = Node(sheet, None, None, None)
            for name in ("PageWidth", "PageHeight", "PageScale", "DrawingScale",
                         "ConnectorSchemeIndex", "ThemeIndex"):
                cells[name] = r.cell(ps_node, name)
        schemes = tuple((cells.get(k) or "").strip()
                        for k in ("ConnectorSchemeIndex", "ThemeIndex"))
        page_scale = num(cells.get("PageScale"), 1.0)
        drawing_scale = num(cells.get("DrawingScale"), 1.0)
        scale = page_scale / drawing_scale if page_scale > 0 and drawing_scale > 0 else 1.0
        if not limits.MIN_SCALE <= scale <= limits.MAX_SCALE:
            scale = 1.0                     # a scale no drawing uses would overflow the boxes
        rel = p.find(V + "Rel")
        part = pkg.rel_target(pages_part, rel.get(R_ID) or "") if rel is not None else None
        page = m.Page(
            index=index, id=page_name(p.get("ID")),
            name=page_name(p.get("Name") or p.get("NameU")),
            name_u=page_name(p.get("NameU")), background=truthy(p.get("Background")),
            background_page=names_by_id.get(p.get("BackPage")) if p.get("BackPage") else None,
            # PageWidth/PageHeight are drawing units too (measured: LibreOffice draws a
            # 110 in page at 1:10 as an 11 in PDF page).
            width=num(cells.get("PageWidth")) * scale, height=num(cells.get("PageHeight")) * scale,
        )
        r.budget.charge(len(page.id) + len(page.name) + len(page.name_u)
                        + len(page.background_page or ""))
        if part and pkg.has(part) and (only is None or index == only):
            part_name = pkg.part_name(part) or part
            if part_name in used:
                raise BadInput(f"{pkg.name}: page part {part_name} is used by two pages",
                               details={"filename": pkg.name, "part": part_name})
            used.add(part_name)
            PageBuilder(r, pkg, part, page, scale, schemes).build()
            page.xml_bytes = pkg.size(part)
            r.end_page()
            pkg.forget(part)                # the page's tree is no longer needed
        drawing.pages.append(page)
    return drawing


def _join_cut(texts, limit: int | None = None) -> str:
    """Join non-empty ``texts`` with line breaks, stopping once ``limit`` characters are past."""
    limit = limits.MAX_TEXT_CHARS if limit is None else limit
    parts: list[str] = []
    size = 0
    for t in texts:
        if not t:
            continue
        if size > limit:
            return f"{chr(10).join(parts)[:limit]} … [cut at {limit} characters]"
        parts.append(t)
        size += len(t) + 1
    return limits.cut("\n".join(parts), limit)


__all__ = ["build_drawing", "PageBuilder", "ATTACH_TOLERANCE"]
