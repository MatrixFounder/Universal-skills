"""Markdown output: a passport, then one section per page (TASK 032 R4).

The passport is at most ``PASSPORT_MAX_LINES`` lines, so a reader of a pack of documents can
stop after it. Page sections carry the full detail: elements, links, containers, warnings.
Element references are ``#<shape ID>``; IDs are unique within a page.

Every string from the drawing passes through :mod:`.sanitize` (R4.11): a name, a title or a
warning stays on one line, a table cell escapes ``|`` and ``\\``, and none of them carries a
control character, raw HTML or image syntax. Two lists grow with the product of two counts and
are capped: an ``In`` cell lists ``IN_MAX`` containers and a container lists ``MEMBERS_MAX``
members, each followed by ``… N more``. The JSON lists all of them.
"""
from __future__ import annotations

from collections import Counter

from . import model as m
from .diagnostics import CODES, is_decision
from .sanitize import inline_md, one_line, strip_controls

PASSPORT_MAX_LINES = 30
PASSPORT_MAX_PAGES = 12
SHORT = 40           # characters of a text or a title quoted in a reference
NAME_MAX = 100       # characters of a file or page name in a heading or a list line
IN_MAX = 12          # containers in one ``In`` cell
MEMBERS_MAX = 200    # members listed for one container
_ARROW = {m.FORWARD: "→", m.BOTH: "↔", m.NONE: "—", m.THEME: "→ (theme)"}


def cell(text: str) -> str:
    """One table cell (R4.11): ``\\`` and ``|`` escaped, every line break as ``<br>``, no
    control characters, no raw HTML, no image syntax."""
    out = "<br>".join(inline_md(strip_controls(line).replace("\\", "\\\\").replace("|", "\\|"))
                      for line in (text or "").splitlines())
    return out or "—"


def short(text: str, limit: int = SHORT) -> str:
    """``text`` on one line without control characters, cut at ``limit``; not escaped."""
    return one_line(text, limit)


def quoted(text: str) -> str:
    s = short(text) if text else ""
    return f"«{s}»" if s else ""


def name(text: str | None) -> str:
    """A file, page or lane name outside a table: one line, cut, no HTML or image syntax."""
    return inline_md(one_line(text or "", NAME_MAX))


def _page_title(p: m.Page) -> str:
    title = name(p.name or p.name_u) or f"Page {p.index}"
    return f"Page {p.index} — {title}" + (" (background)" if p.background else "")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def passport(d: m.Drawing) -> list[str]:
    """At most ``PASSPORT_MAX_LINES`` lines (R4.1-R4.5)."""
    pages = d.pages
    total = Counter()
    for p in pages:
        total.update(p.stats)
    lines = [f"# {name(d.file)}", "",
             f"Visio drawing: {_plural(len(pages), 'page')}"
             + (f" ({sum(1 for p in pages if p.background)} background)"
                if any(p.background for p in pages) else "")
             + f", {_plural(total['elements'], 'element')}, {_plural(total['links'], 'link')}, "
             f"{_plural(total['containers'], 'container')}.", ""]
    for p in pages[:PASSPORT_MAX_PAGES]:
        st = p.stats
        lines.append(f"- {_page_title(p)}: {_plural(st.get('elements', 0), 'element')}, "
                     f"{_plural(st.get('links', 0), 'link')}, "
                     f"{_plural(st.get('containers', 0), 'container')}")
    if len(pages) > PASSPORT_MAX_PAGES:
        lines.append(f"- … {len(pages) - PASSPORT_MAX_PAGES} more pages")
    lanes = [c.title or f"#{c.id}" for p in pages for c in p.containers if c.kind == "lane"]
    if lanes:
        shown = ", ".join(f"«{inline_md(short(t, 30))}»" for t in lanes[:12])
        lines.append(f"- Lanes ({len(lanes)}): {shown}" + (" …" if len(lanes) > 12 else ""))
    structures = Counter()
    for p in pages:
        structures["decisions"] += sum(1 for e in p.elements if is_decision(e))
        structures["lanes"] += sum(1 for c in p.containers if c.kind == "lane")
        structures["phases"] += sum(1 for c in p.containers if c.kind == "phase")
        structures["containers"] += sum(1 for c in p.containers if c.kind == "container")
        structures["groups"] += p.stats.get("groups", 0)
        structures["images"] += p.stats.get("images", 0)
    found = [f"{k} {v}" for k, v in structures.items() if v]
    lines.append("- Structures: " + (", ".join(found) if found else "none"))
    lines.append(f"- Link ends: {total['ends_glued']} glued, {total['ends_position']} attached "
                 f"by position, {total['ends_dangling']} dangling")
    codes = Counter(w.code for p in pages for w in p.warnings)
    lines.append("- Warnings: " + (", ".join(f"{c} {codes[c]}" for c in CODES if codes[c])
                                   if codes else "none"))
    themed = sum(1 for p in pages for lk in p.links if lk.direction == m.THEME)
    if themed:
        lines.append(f"- Direction: {_plural(themed, 'link')} with unresolved arrowheads from "
                     "the theme; source and target are a guess")
    return lines[:PASSPORT_MAX_LINES]


class _Containers:
    """Containers of one page by ID, in page order: lookups without a scan per row."""

    def __init__(self, p: m.Page) -> None:
        self.by_id: dict[str, list[tuple[int, m.Container]]] = {}
        for pos, c in enumerate(p.containers):
            self.by_id.setdefault(c.id, []).append((pos, c))

    def first(self, cid: str) -> m.Container | None:
        found = self.by_id.get(cid)
        return found[0][1] if found else None

    def holding(self, e: m.Element) -> list[m.Container]:
        """Every container of ``e``: lanes, then phases, then containers, each in page order."""
        hits = {pos: c for cid in set(e.containers) for pos, c in self.by_id.get(cid, ())}
        return [c for pos, c in sorted(hits.items(),
                                       key=lambda pc: (_KIND_ORDER.get(pc[1].kind, 3), pc[0]))]


class _Labels:
    """Quoted texts and titles of one page, each built once however often it is referenced."""

    def __init__(self, p: m.Page) -> None:
        self.p = p
        self._texts: dict[str, str] = {}
        self._titles: dict[int, str] = {}

    def text(self, e: m.Element) -> str:
        got = self._texts.get(e.id)
        if got is None:
            got = self._texts[e.id] = quoted(e.text)
        return got

    def title(self, c: m.Container) -> str:
        got = self._titles.get(id(c))
        if got is None:
            got = self._titles[id(c)] = quoted(c.title)
        return got


def _ref(p: m.Page, eid: str | None, kind: str | None, cs: _Containers, lb: _Labels) -> str:
    if eid is None:
        return "(nothing)"
    if kind == "element":
        e = p.element(eid)
        return f"#{eid} {lb.text(e)}".rstrip() if e is not None else f"#{eid}"
    if kind == "container":
        c = cs.first(eid)
        return f"#{eid} {c.kind} {lb.title(c)}".rstrip() if c is not None else f"#{eid}"
    return f"#{eid} (link)"


def _end_cell(p: m.Page, end: m.End, cs: _Containers, lb: _Labels) -> str:
    base = _ref(p, end.target, end.target_kind, cs, lb)
    if end.how == m.POSITION:
        return f"{base} (by position)"
    if end.how == m.DANGLING:
        return f"(nothing at {end.x:.2f}, {end.y:.2f})"
    return base


def _style(s: m.Style) -> str:
    parts = []
    if s.color:
        parts.append(s.color)
    if s.pattern and s.pattern not in ("1", "theme"):
        parts.append(f"pattern {s.pattern}")
    if s.weight_pt is not None:
        parts.append(f"{s.weight_pt:g} pt")
    return " ".join(parts)


_KIND_ORDER = {"lane": 0, "phase": 1, "container": 2}


def _in(p: m.Page, e: m.Element, cs: _Containers, lb: _Labels) -> str:
    """R4.9: the containers of ``e`` (at most ``IN_MAX``), ``inside #ID``, ``group #ID``."""
    held = cs.holding(e)
    out = [f"{c.kind} {lb.title(c) or '#' + c.id}" for c in held[:IN_MAX]]
    if len(held) > IN_MAX:
        out.append(f"… {len(held) - IN_MAX} more containers")
    if e.inside:
        out.append(f"inside #{e.inside}")
    if e.group and e.group != e.inside and p.element(e.group) is not None:
        out.append(f"group #{e.group}")
    return "; ".join(out)


def _data(e: m.Element) -> str:
    parts = [f"{f.label}: {f.value}" for f in e.data]
    parts += [f"link: {h.address or ''}{'#' + h.subaddress if h.subaddress else ''}"
              + (f" ({h.description})" if h.description else "") for h in e.hyperlinks]
    return "; ".join(parts)


def page_section(p: m.Page) -> list[str]:
    st = p.stats
    cs = _Containers(p)
    lb = _Labels(p)
    out = ["", f"## {_page_title(p)}", "",
           f"Size {p.width:.2f} × {p.height:.2f} in · {_plural(st.get('elements', 0), 'element')}"
           f" · {_plural(st.get('links', 0), 'link')} · "
           f"{_plural(st.get('containers', 0), 'container')}"
           + (f" · background page «{name(p.background_page)}»" if p.background_page else "")]
    if p.elements:
        out += ["", f"### Elements ({len(p.elements)})", "",
                "| ID | Master | Text | In | Data |", "| --- | --- | --- | --- | --- |"]
        for e in p.elements:
            master = e.master or ("image" if e.kind == "image" else "")
            out.append(f"| #{e.id} | {cell(master)} | {cell(e.text)} | {cell(_in(p, e, cs, lb))} "
                       f"| {cell(_data(e))} |")
    if p.links:
        out += ["", f"### Links ({len(p.links)})", "",
                "| ID | From | Dir | To | Label | Style |",
                "| --- | --- | --- | --- | --- | --- |"]
        for lk in p.links:
            out.append(f"| #{lk.id} | {cell(_end_cell(p, lk.source, cs, lb))} "
                       f"| {_ARROW[lk.direction]} | {cell(_end_cell(p, lk.target, cs, lb))} "
                       f"| {cell(lk.label)} "
                       f"| {cell(_style(lk.style))} |")
    if p.containers:
        out += ["", f"### Containers ({len(p.containers)})", ""]
        for c in p.containers:
            members = ", ".join(f"#{x}" for x in c.members[:MEMBERS_MAX]) or "no members"
            if len(c.members) > MEMBERS_MAX:
                members += f", … {len(c.members) - MEMBERS_MAX} more"
            head = " ".join(x for x in (c.kind, f"#{c.id}", inline_md(lb.title(c))) if x)
            out.append(f"- {head}: {members}")
    out += ["", f"### Warnings ({len(p.warnings)})", ""]
    if p.warnings:
        out += [f"- `{w.code}` {inline_md(one_line(w.message))}" for w in p.warnings]
    else:
        out.append("- none")
    return out


def render(d: m.Drawing, brief: bool = False) -> str:
    lines = passport(d)
    if not brief:
        for p in d.pages:
            lines += page_section(p)
    return "\n".join(lines).rstrip() + "\n"
