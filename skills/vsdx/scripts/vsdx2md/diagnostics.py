"""Diagram defect warnings (TASK 032 R6).

Codes, one condition each:

* ``dangling-end`` — a link end has no glue and no element within the attachment tolerance;
* ``attached-by-position`` — a link end has no glue and was attached by position;
* ``decision-branches`` — a decision element has fewer than two branches;
* ``unreachable-element`` — on a flow page, a linked element that no start element reaches,
  or an element without links whose master is linked on most of its instances on the page (a
  master the page mostly leaves unlinked serves as a marker or a note, not as a flow step);
  an element without a master is never reported as isolated. A start-master element without
  links is tested for isolation like any other (review F4);
* ``uninterpreted-shape`` — every image or OLE object (``Type="Foreign"``) on the page, element
  or not: its content is not read. One that is not an element is named by its shape ID and
  referenced through the element, container or link that holds it.

Decisions and terminators are recognized by master (``Decision``/``Diamond``,
``Start/End``/``Terminator``) or by category (``Decision``, ``Start/End``; R2.19), so custom
masters that carry Visio's flowchart categories count too.

Orientation used by the flow checks: a link runs source → target. For ``theme`` links the
source is the guess of R3.13: the link points to an end whose arrowhead resolved, else away from
an end that resolved to none, else from begin to end. ``both`` and ``none`` links are walked
both ways. A
directed link from an element to itself enters it, so that element is no start (review F30).

Messages quote texts and master names on one line without control characters; the Markdown
writer escapes them further.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque

from . import model as m
from .sanitize import one_line

DECISION_MASTERS = {"Decision", "Diamond"}
START_MASTERS = {"Start/End", "Terminator"}
DECISION_CATEGORY = "Decision"
START_CATEGORY = "Start/End"
CODES = ("dangling-end", "attached-by-position", "decision-branches", "unreachable-element",
         "uninterpreted-shape")


def _short(text: str, limit: int = 40) -> str:
    return one_line(text, limit)


def _label(e: m.Element | None, eid: str) -> str:
    text = _short(e.text) if e is not None and e.text else ""
    return f"#{eid} «{text}»" if text else f"#{eid}"


def is_decision(e: m.Element) -> bool:
    return e.master in DECISION_MASTERS or DECISION_CATEGORY in e.categories


def is_terminator(e: m.Element) -> bool:
    return e.master in START_MASTERS or START_CATEGORY in e.categories


def page_warnings(page: m.Page) -> list[m.Warning]:
    out: list[m.Warning] = []
    by_id = {e.id: e for e in page.elements}
    labels: dict[str, str] = {}

    def label(eid: str) -> str:
        """``_label`` once per element: one element may be the target of every link end."""
        got = labels.get(eid)
        if got is None:
            got = labels[eid] = _label(by_id.get(eid), eid)
        return got

    # --- link ends -----------------------------------------------------------------------
    for lk in page.links:
        for role, end in (("source", lk.source), ("target", lk.target)):
            if end.how == m.DANGLING:
                out.append(m.Warning("dangling-end", [lk.id],
                                     f"link #{lk.id}: the {role} end is attached to nothing "
                                     f"(it lies at x={end.x:.2f}, y={end.y:.2f} in)"))
            elif end.how == m.POSITION and end.target is not None:
                out.append(m.Warning("attached-by-position", [lk.id, end.target],
                                     f"link #{lk.id}: the {role} end is not glued; it touches "
                                     f"{label(end.target)} "
                                     f"({end.distance:.2f} in away)"))

    # --- adjacency over elements -----------------------------------------------------------
    # A directed link (forward, or theme as R3.13 orients it) runs source → target. A link
    # with arrows at both ends or none cannot tell its entry: it is walked both ways.
    directed = (m.FORWARD, m.THEME)
    out_directed: dict[str, int] = defaultdict(int)
    in_directed: dict[str, int] = defaultdict(int)
    undirected: dict[str, int] = defaultdict(int)
    nxt: dict[str, set[str]] = defaultdict(set)
    linked: set[str] = set()
    for lk in page.links:
        s = lk.source.target if lk.source.target_kind == "element" else None
        t = lk.target.target if lk.target.target_kind == "element" else None
        linked.update(x for x in (s, t) if x is not None)
        if lk.direction in directed:
            if s is not None:
                out_directed[s] += 1
            if t is not None:               # a link from X to X enters X (F30)
                in_directed[t] += 1
            if s is not None and t is not None:
                nxt[s].add(t)
        else:
            for x in {s, t} - {None}:
                undirected[x] += 1
            if s is not None and t is not None:
                nxt[s].add(t)
                nxt[t].add(s)

    # --- decisions ---------------------------------------------------------------------------
    # Branches = outgoing directed links + undirected links, less one undirected link taken as
    # the entry when no directed link enters the decision.
    decisions = [e for e in page.elements if is_decision(e)]
    for e in decisions:
        und = undirected.get(e.id, 0)
        entry = 1 if und and not in_directed.get(e.id) else 0
        n = out_directed.get(e.id, 0) + und - entry
        if n < 2:
            why = (f" ({und} link{'' if und == 1 else 's'} without direction, one taken as "
                   "its entry)") if entry else ""
            out.append(m.Warning("decision-branches", [e.id],
                                 f"decision {label(e.id)} has {n} outgoing "
                                 f"link{'' if n == 1 else 's'}{why}"))

    # --- reachability on flow pages ----------------------------------------------------------
    # Starts: start-master elements, and linked elements that no directed link enters.
    starts_by_master = [e for e in page.elements if is_terminator(e)]
    if (decisions or starts_by_master) and page.links:
        starts = {e.id for e in starts_by_master}
        starts |= {x for x in linked if not in_directed.get(x)}
        seen = set(starts)
        queue = deque(starts)
        while queue:
            cur = queue.popleft()
            for t in nxt.get(cur, ()):
                if t not in seen:
                    seen.add(t)
                    queue.append(t)
        steps = [e for e in page.elements if e.kind != "image" and e.inside is None]
        linked_n = Counter(e.master for e in steps if e.master and e.id in linked)
        unlinked_n = Counter(e.master for e in steps if e.master and e.id not in linked)
        for e in steps:
            if e.id in linked:
                if e.id not in seen:
                    out.append(m.Warning("unreachable-element", [e.id],
                                         f"{label(e.id)} is not reachable from a start element"))
            # Isolation does not depend on reachability: an unlinked start-master element is a
            # start, and so was in ``seen``, yet it is as isolated as any other (F4).
            elif e.master and linked_n[e.master] > unlinked_n[e.master]:
                total = linked_n[e.master] + unlinked_n[e.master]
                out.append(m.Warning("unreachable-element", [e.id],
                                     f"{label(e.id)} has no links, while "
                                     f"{linked_n[e.master]} of {total} "
                                     f"«{one_line(e.master, 40)}» shapes on the page are linked"))

    # --- images and OLE objects ----------------------------------------------------------------
    for e in page.elements:
        if e.kind == "image":
            out.append(m.Warning("uninterpreted-shape", [e.id],
                                 f"#{e.id}: image or embedded object; its content is not read"))
    for sid, holder in page.foreign:
        if holder is None:
            out.append(m.Warning("uninterpreted-shape", [],
                                 f"image or embedded object (shape ID {sid}) outside any element; "
                                 "its content is not read"))
        else:
            out.append(m.Warning("uninterpreted-shape", [holder],
                                 f"#{holder} holds an image or embedded object (shape ID {sid}); "
                                 "its content is not read"))
    return out


def annotate(drawing: m.Drawing) -> m.Drawing:
    for page in drawing.pages:
        page.warnings = page_warnings(page)
    return drawing
