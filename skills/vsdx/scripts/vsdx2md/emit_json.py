"""JSON output, schema ``vsdx2md/1`` (TASK 032 R5).

Shape of the document::

    {"schema": "vsdx2md/1", "file": str,
     "pages": [{"index", "id", "name", "name_u", "background", "background_page",
                "width_in", "height_in", "stats": {...},
                "elements": [{"id", "master", "kind", "text", "bbox", "containers", "inside",
                              "group", "data": [{"label", "name", "value"}],
                              "hyperlinks": [{"address", "subaddress", "description"}]}],
                "links": [{"id", "master", "label", "direction", "style": {"color", "pattern",
                           "weight_pt"}, "from": END, "to": END}],
                "containers": [{"id", "kind", "title", "bbox", "members"}],
                "warnings": [{"code", "refs", "message"}]}]}

    END = {"ref", "kind", "how", "x", "y", "distance"}

``bbox`` is ``[x0, y0, x1, y1]`` in page inches, origin at the bottom left, 3 decimals.
"""
from __future__ import annotations

from . import model as m

SCHEMA = "vsdx2md/1"


def _r(v: float) -> float:
    return round(v, 3)


def _bbox(b: m.BBox) -> list[float]:
    return [_r(x) for x in b]


def _end(e: m.End) -> dict:
    return {"ref": e.target, "kind": e.target_kind, "how": e.how, "x": _r(e.x), "y": _r(e.y),
            "distance": _r(e.distance)}


def to_dict(d: m.Drawing) -> dict:
    pages = []
    for p in d.pages:
        pages.append({
            "index": p.index, "id": p.id, "name": p.name, "name_u": p.name_u,
            "background": p.background, "background_page": p.background_page,
            "width_in": _r(p.width), "height_in": _r(p.height), "stats": dict(p.stats),
            "elements": [{
                "id": e.id, "master": e.master, "kind": e.kind, "text": e.text,
                "bbox": _bbox(e.bbox), "containers": list(e.containers), "inside": e.inside,
                "group": e.group,
                "data": [{"label": f.label, "name": f.name, "value": f.value} for f in e.data],
                "hyperlinks": [{"address": h.address, "subaddress": h.subaddress,
                                "description": h.description} for h in e.hyperlinks],
            } for e in p.elements],
            "links": [{
                "id": lk.id, "master": lk.master, "label": lk.label, "direction": lk.direction,
                "style": {"color": lk.style.color, "pattern": lk.style.pattern,
                          "weight_pt": lk.style.weight_pt},
                "from": _end(lk.source), "to": _end(lk.target),
            } for lk in p.links],
            "containers": [{"id": c.id, "kind": c.kind, "title": c.title, "bbox": _bbox(c.bbox),
                            "members": list(c.members)} for c in p.containers],
            "warnings": [{"code": w.code, "refs": list(w.refs), "message": w.message}
                         for w in p.warnings],
        })
    return {"schema": SCHEMA, "file": d.file, "pages": pages}
