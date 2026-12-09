"""Acceptance on the anonymized fixtures in ``examples/``.

AC-1..AC-9, AC-11, AC-15 (fixture half), AC-16, AC-20 and AC-31 (fixture half). The synthetic
halves live in ``test_output.py`` (AC-15) and ``test_graph.py`` (AC-31); the fixture text rules
of AC-27 in ``test_fixture_text.py``.
"""
from __future__ import annotations

import re
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict

from vsdx2md import emit_json, emit_md, model as m
from vsdx2md.package import V

from ._common import EXAMPLES, limit_s, read_drawing

NAMES = ("flowchart-decisions-a", "flowchart-decisions-b", "cff-swimlanes-a", "cff-swimlanes-b",
         "integration-map-legend")
LINKS = (150, 127, 4, 16, 75)
GLUED = (299, 254, 8, 32, 118)
POSITION = (1, 0, 0, 0, 32)
FLOWCHARTS = ("flowchart-decisions-a", "flowchart-decisions-b")
VT = "{http://schemas.microsoft.com/office/visio/2012/theme}"

# AC-31: (link, end, target) of every end that integration-map-legend attaches by position;
# the end is named as in the JSON output.
# Review 2 checked #37 and #1050: they start on the edge of box #7, 0.118 in from box #8 inside
# it, and attach to #7 (D16: nearest first, distance 0 inside a box).
POSITION_TRIPLES = {
    ("23", "from", "18"), ("23", "to", "21"), ("24", "from", "21"),
    ("24", "to", "18"), ("37", "from", "7"), ("37", "to", "38"),
    ("58", "from", "51"), ("58", "to", "56"), ("62", "from", "36"),
    ("62", "to", "60"), ("64", "to", "60"), ("68", "from", "60"),
    ("1037", "from", "1116"), ("1037", "to", "17"), ("1041", "from", "18"),
    ("1041", "to", "21"), ("1042", "from", "21"), ("1042", "to", "18"),
    ("1046", "from", "8"), ("1050", "from", "7"), ("1050", "to", "38"),
    ("1062", "from", "36"), ("1062", "to", "60"), ("1080", "from", "8"),
    ("1085", "from", "87"), ("1124", "from", "1123"), ("1132", "from", "1286"),
    ("1132", "to", "1113"), ("1133", "from", "1113"), ("1133", "to", "1286"),
    ("1269", "to", "1286"), ("1360", "from", "1288"),
}


def fixture(name):
    return EXAMPLES / f"{name}.vsdx"


@unittest.skipUnless(fixture(NAMES[0]).exists(), "fixtures not present")
class Fixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = {n: read_drawing(fixture(n)) for n in NAMES}

    def stat(self, name, key):
        return sum(p.stats[key] for p in self.d[name].pages)

    def codes(self, name):
        return Counter(w.code for p in self.d[name].pages for w in p.warnings)

    def test_ac1_to_ac4_link_counts(self):
        for name, links, glued, pos in zip(NAMES, LINKS, GLUED, POSITION):
            with self.subTest(name=name):
                self.assertEqual(self.stat(name, "links"), links)
                self.assertEqual(self.stat(name, "ends_glued"), glued)
                self.assertEqual(self.stat(name, "ends_position"), pos)
                self.assertEqual(self.codes(name)["attached-by-position"], pos)
                self.assertEqual(self.codes(name)["dangling-end"], 0)
                self.assertEqual(glued + pos + self.stat(name, "ends_dangling"), 2 * links)

    def test_ac5_position_warning(self):
        ws = [w for w in self.d["flowchart-decisions-a"].pages[0].warnings
              if w.code == "attached-by-position"]
        self.assertEqual([w.refs for w in ws], [["89", "193"]])

    def test_ac6_lanes(self):
        for name in ("cff-swimlanes-a", "cff-swimlanes-b"):
            with self.subTest(name=name):
                p = self.d[name].pages[0]
                lanes = [c for c in p.containers if c.kind == "lane"]
                self.assertEqual(len(lanes), 3)
                checked = 0
                for e in p.elements:
                    fn = [f.value for f in e.data if f.name in ("Function", "Функция")
                          or f.label in ("Function", "Функция")]
                    if not fn:
                        continue
                    holders = [c for c in lanes if e.id in c.members]
                    self.assertEqual([c.title for c in holders], fn[:1], e.id)
                    checked += 1
                self.assertGreater(checked, 0)

    def test_ac7_flowchart_links_are_forward(self):
        for name in FLOWCHARTS:
            with self.subTest(name=name):
                directions = Counter(lk.direction for p in self.d[name].pages for lk in p.links)
                self.assertEqual(directions, Counter({m.FORWARD: self.stat(name, "links")}))

    def test_ac8_decision_branches_match_connects(self):
        for name, count in zip(FLOWCHARTS, (22, 12)):
            with self.subTest(name=name):
                got = {w.refs[0] for p in self.d[name].pages for w in p.warnings
                       if w.code == "decision-branches"}
                self.assertEqual(len(got), count)
                self.assertEqual(self.codes(name)["decision-branches"], count)
                self.assertEqual(got, _decisions_from_connects(fixture(name)))

    def test_ac9_unreachable_elements(self):
        for name, count in zip(NAMES[:4], (0, 0, 2, 8)):
            with self.subTest(name=name):
                self.assertEqual(self.codes(name)["unreachable-element"], count)
        for name in ("cff-swimlanes-a", "cff-swimlanes-b"):
            self.assertEqual(set(self.codes(name)), {"unreachable-element"}, name)

    def test_ac11_theme_line_patterns(self):
        """121 links take pattern 1 from the theme; the 6 that set LinePattern 16 keep it."""
        name = "flowchart-decisions-b"
        links = [lk for p in emit_json.to_dict(self.d[name])["pages"] for lk in p["links"]]
        by_pattern = Counter(lk["style"]["pattern"] for lk in links)
        self.assertEqual(by_pattern, Counter({"1": 121, "16": 6}))
        self.assertEqual({(lk["style"]["color"], lk["style"]["weight_pt"]) for lk in links},
                         {("theme", None)})
        with zipfile.ZipFile(fixture(name)) as z:
            page = ET.fromstring(z.read("visio/pages/page1.xml"))
        own = {sh.get("ID") for sh in page.find(V + "Shapes").findall(V + "Shape")
               for c in sh.findall(V + "Cell") if c.get("N") == "LinePattern" and c.get("V") == "16"}
        self.assertEqual({lk["id"] for lk in links if lk["style"]["pattern"] == "16"}, own)

    def test_ac15_ac16_passport_and_size(self):
        for name in NAMES:
            with self.subTest(name=name):
                d = self.d[name]
                self.assertLessEqual(len(emit_md.passport(d)), 30)
                md = emit_md.render(d).encode("utf-8")
                self.assertLessEqual(len(md) * 16, sum(p.xml_bytes for p in d.pages))

    def test_ac20_largest_fixture_converts_in_under_2s(self):
        start = time.perf_counter()
        d = read_drawing(fixture("integration-map-legend"))
        emit_md.render(d)
        emit_json.to_dict(d)
        elapsed = time.perf_counter() - start
        print(f"\n    AC-20 integration-map-legend: {elapsed:.3f} s, limit {limit_s(2.0):.1f} s",
              end="", flush=True)
        self.assertLess(elapsed, limit_s(2.0))

    def test_ac31_position_triples(self):
        got = {(lk.id, side, end.target) for p in self.d["integration-map-legend"].pages
               for lk in p.links for side, end in (("from", lk.source), ("to", lk.target))
               if end.how == m.POSITION}
        self.assertEqual(len(POSITION_TRIPLES), 32)
        self.assertEqual(got, POSITION_TRIPLES)


def _theme_arrows(z: zipfile.ZipFile) -> dict[str, list[tuple[str, str]]]:
    """``schemeEnum`` → the (start, end) arrow of each ``vt:fmtConnectorSchemeLineStyles`` entry."""
    themes = {}
    for name in z.namelist():
        if not re.fullmatch(r"visio/theme/theme\d+\.xml", name):
            continue
        root = ET.fromstring(z.read(name))
        scheme = root.find(f".//{VT}schemeID")
        styles = root.find(f".//{VT}fmtConnectorSchemeLineStyles")
        entries = []
        for ls in (styles.findall(VT + "lineStyle") if styles is not None else []):
            lx = ls.find(VT + "lineEx")
            entries.append(("0", "0") if lx is None else (lx.get("start"), lx.get("end")))
        themes[scheme.get("schemeEnum") if scheme is not None else name] = entries
    return themes


def _decisions_from_connects(path):
    """Independent derivation for AC-8: top-level shapes, Connects rows, arrow cells, theme.

    An arrow cell resolves through the instance, its master's top shape, then the ``LineStyle``
    chain of the document's style sheets. A ``Themed`` arrow takes ``start``/``end`` of entry N of
    the connector line styles, N = ``QuickStyleLineMatrix``, in the theme part whose
    ``schemeEnum`` equals the shape's ``ConnectorSchemeIndex``, else the page's, else its
    ``ThemeIndex``. Every themed arrow of the two flowcharts resolves; one that does not fails.
    """
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read("visio/document.xml"))
        styles = {st.get("ID"): st for st in doc.iter(V + "StyleSheet")}
        masters = {}
        mroot = ET.fromstring(z.read("visio/masters/masters.xml"))
        rels = ET.fromstring(z.read("visio/masters/_rels/masters.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels}
        rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        for mm in mroot.findall(V + "Master"):
            part = ET.fromstring(z.read("visio/masters/" + targets[mm.find(V + "Rel").get(rid)]))
            top = part.find(V + "Shapes").find(V + "Shape")
            masters[mm.get("ID")] = (re.sub(r"\.\d+$", "", mm.get("NameU")), top)
        page = ET.fromstring(z.read("visio/pages/page1.xml"))
        sheet = ET.fromstring(z.read("visio/pages/pages.xml")).find(V + "Page").find(
            V + "PageSheet")
        themes = _theme_arrows(z)

    def own(src, name):
        for c in src.findall(V + "Cell"):
            if c.get("N") == name and c.get("V") is not None:
                return c.get("V")
        return None

    def cellv(shape, name):
        mtop = masters.get(shape.get("Master"), (None, None))[1]
        for src in (shape, mtop):
            if src is not None and own(src, name) is not None:
                return own(src, name)
        sid = shape.get("LineStyle") or (mtop.get("LineStyle") if mtop is not None else None)
        seen = set()
        while sid in styles and sid not in seen:
            seen.add(sid)
            if own(styles[sid], name) is not None:
                return own(styles[sid], name)
            sid = styles[sid].get("LineStyle")
        return None

    def arrow(shape, name):
        value = cellv(shape, name)
        if value != "Themed":
            return int(float(value or 0))
        mtop = masters.get(shape.get("Master"), (None, None))[1]
        scheme = next((v for v in (own(shape, "ConnectorSchemeIndex"),
                                   own(mtop, "ConnectorSchemeIndex") if mtop is not None else None,
                                   own(sheet, "ConnectorSchemeIndex"), own(sheet, "ThemeIndex"))
                       if v in themes), None)
        entries = themes[scheme] if scheme else next(iter(themes.values()))
        n = int(float(cellv(shape, "QuickStyleLineMatrix")))
        assert 1 <= n < len(entries), (shape.get("ID"), name, n)
        return int(entries[n][0 if name == "BeginArrow" else 1])

    top_of = {}
    tops = page.find(V + "Shapes").findall(V + "Shape")
    for t in tops:
        for s in t.iter(V + "Shape"):
            top_of[s.get("ID")] = t.get("ID")
    decisions = {t.get("ID") for t in tops
                 if masters.get(t.get("Master"), ("",))[0] in ("Decision", "Diamond")}
    ends = defaultdict(dict)
    for c in page.iter(V + "Connect"):
        if c.get("FromCell") in ("BeginX", "EndX"):
            ends[c.get("FromSheet")][c.get("FromCell")] = top_of.get(c.get("ToSheet"))
    out = Counter()
    by_id = {t.get("ID"): t for t in tops}
    for lid, e in ends.items():
        line = by_id.get(lid)
        if line is None or cellv(line, "BeginX") is None:
            continue
        bi, ei = arrow(line, "BeginArrow"), arrow(line, "EndArrow")
        begin, end = e.get("BeginX"), e.get("EndX")
        srcs = [begin, end] if (bi > 0) == (ei > 0) else [begin] if ei > 0 else [end]
        for s in srcs:
            out[s] += 1
    return {d for d in decisions if out[d] < 2}
