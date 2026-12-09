"""R6 — each warning code fires on its constructed case and on no clean case (AC-10)."""
from __future__ import annotations

from collections import Counter

from vsdx2md.diagnostics import CODES

from . import _builder as b
from ._common import TempDirCase

START = b.Master(1, "Start/End", [b.shape(5, w=1, h=0.5)])
DECISION = b.Master(2, "Decision", [b.shape(5, w=1, h=1)])
PROCESS = b.Master(3, "Process", [b.shape(5, w=1, h=0.5)])
MASTERS = [START, DECISION, PROCESS]


def arrow(sid, a, bb, x0, x1, y=1.0):
    return b.line(sid, x0, y, x1, y, end_arrow=1), [(sid, "BeginX", a), (sid, "EndX", bb)]


class Warnings(TempDirCase):
    def codes(self, shapes, connects=(), masters=MASTERS):
        d = self.drawing([b.Page("P", list(shapes), list(connects))], masters=masters)
        return Counter(w.code for w in d.pages[0].warnings), d.pages[0]

    def clean_flow(self):
        """start → decision → (two branches) → end: no warning."""
        shapes = [b.shape(1, x=1, y=1, master=1, text="Start"),
                  b.shape(2, x=3, y=1, master=2, text="OK?"),
                  b.shape(3, x=5, y=2, master=3, text="Yes path"),
                  b.shape(4, x=5, y=0, master=3, text="No path"),
                  b.shape(6, x=7, y=1, master=1, text="End")]
        conn = []
        for sid, a, z in ((10, 1, 2), (11, 2, 3), (12, 2, 4), (13, 3, 6), (14, 4, 6)):
            ln, c = arrow(sid, a, z, 0, 1)
            shapes.append(ln)
            conn += c
        return shapes, conn

    def test_clean_flow_has_no_warning(self):
        got, _ = self.codes(*self.clean_flow())
        self.assertEqual(got, Counter())

    def test_dangling_end(self):
        shapes, conn = self.clean_flow()
        shapes.append(b.line(20, 20, 20, 25, 20, end_arrow=1))
        got, p = self.codes(shapes, conn)
        self.assertEqual(got["dangling-end"], 2)
        self.assertEqual(sum(got.values()), 2)

    def test_attached_by_position(self):
        shapes, conn = self.clean_flow()
        shapes.append(b.line(21, 7.6, 1, 9, 1))
        shapes.append(b.shape(22, x=9.5, y=1, text="note"))
        got, p = self.codes(shapes, conn)
        self.assertEqual(got["attached-by-position"], 2)
        refs = [w.refs for w in p.warnings if w.code == "attached-by-position"]
        self.assertIn(["21", "6"], refs)

    def test_decision_branches(self):
        shapes, conn = self.clean_flow()
        conn = [c for c in conn if c[0] != 12]
        shapes = [s for s in shapes if 'ID="12"' not in s and 'ID="4"' not in s]
        conn = [c for c in conn if c[0] != 14]
        shapes = [s for s in shapes if 'ID="14"' not in s]
        got, p = self.codes(shapes, conn)
        self.assertEqual(got, Counter({"decision-branches": 1}))
        self.assertEqual([w.refs for w in p.warnings], [["2"]])

    def test_unreachable_cycle_without_entry(self):
        """T-3: a cycle with no entry on a flow page → one warning per member."""
        shapes, conn = self.clean_flow()
        shapes += [b.shape(30, x=1, y=5, master=3, text="loop a"),
                   b.shape(31, x=3, y=5, master=3, text="loop b")]
        for sid, a, z in ((32, 30, 31), (33, 31, 30)):
            ln, c = arrow(sid, a, z, 0, 1, y=5)
            shapes.append(ln)
            conn += c
        got, p = self.codes(shapes, conn)
        self.assertEqual(got, Counter({"unreachable-element": 2}))
        self.assertEqual(sorted(w.refs[0] for w in p.warnings), ["30", "31"])

    def test_unlinked_step_of_a_linked_master(self):
        shapes, conn = self.clean_flow()
        shapes.append(b.shape(40, x=9, y=5, master=3, text="forgotten"))
        got, p = self.codes(shapes, conn)
        self.assertEqual(got, Counter({"unreachable-element": 1}))
        self.assertIn("2 of 3", p.warnings[0].message)

    def test_mostly_unlinked_master_is_a_marker(self):
        shapes, conn = self.clean_flow()
        shapes += [b.shape(40 + i, x=9, y=i, master=3, text=f"note {i}") for i in range(3)]
        got, _ = self.codes(shapes, conn)
        self.assertEqual(got, Counter())

    def test_not_a_flow_page(self):
        shapes = [b.shape(1, x=1, y=1, text="A"), b.shape(2, x=3, y=1, text="B"),
                  b.shape(3, x=5, y=1, text="island")]
        ln, conn = arrow(4, 1, 2, 1.5, 2.5)
        got, _ = self.codes(shapes + [ln], conn)
        self.assertEqual(got, Counter())

    def test_both_and_none_links_walk_both_ways(self):
        shapes = [b.shape(1, x=1, y=1, master=1, text="Start"),
                  b.shape(2, x=3, y=1, master=3, text="A"),
                  b.shape(3, x=5, y=1, master=3, text="B")]
        l1, c1 = arrow(10, 1, 2, 1.5, 2.5)
        l2 = b.line(11, 5.5, 1, 3.5, 1)           # no arrows, drawn B → A
        got, _ = self.codes(shapes + [l1, l2], c1 + [(11, "BeginX", 3), (11, "EndX", 2)])
        self.assertEqual(got, Counter())

    def test_arrowless_decision_takes_one_link_as_entry(self):
        """T-6: one entry and one exit without arrows → one branch → warning."""
        shapes = [b.shape(1, x=1, y=1, master=3, text="A"),
                  b.shape(2, x=3, y=1, master=2, text="OK?"),
                  b.shape(3, x=5, y=1, master=3, text="B"),
                  b.line(10, 1.5, 1, 2.5, 1), b.line(11, 3.5, 1, 4.5, 1)]
        conn = [(10, "BeginX", 1), (10, "EndX", 2), (11, "BeginX", 2), (11, "EndX", 3)]
        got, p = self.codes(shapes, conn)
        self.assertEqual(got, Counter({"decision-branches": 1}))
        self.assertIn("one taken as its entry", p.warnings[0].message)
        shapes.append(b.shape(4, x=5, y=3, master=3, text="C"))
        shapes.append(b.line(12, 3.5, 1.2, 4.5, 3))
        got, _ = self.codes(shapes, conn + [(12, "BeginX", 2), (12, "EndX", 4)])
        self.assertEqual(got, Counter())

    def test_arrowless_flow_page_has_no_unreachable(self):
        """Without directed links every linked element is a start: nothing is unreachable."""
        shapes = [b.shape(1, x=1, y=1, master=2, text="Q?"), b.shape(2, x=3, y=1, text="A"),
                  b.shape(3, x=3, y=3, text="B"), b.shape(4, x=-1, y=1, text="In"),
                  b.line(10, 1.5, 1, 2.5, 1), b.line(11, 1, 1.5, 3, 2.75),
                  b.line(12, -0.5, 1, 0.5, 1)]
        conn = [(10, "BeginX", 1), (10, "EndX", 2), (11, "BeginX", 1), (11, "EndX", 3),
                (12, "BeginX", 4), (12, "EndX", 1)]
        got, _ = self.codes(shapes, conn)
        self.assertEqual(got, Counter())

    def test_uninterpreted_shape(self):
        shapes, conn = self.clean_flow()
        shapes.append(b.shape(50, x=9, y=5, type="Foreign"))
        got, p = self.codes(shapes, conn)
        self.assertEqual(got, Counter({"uninterpreted-shape": 1}))
        self.assertEqual(p.element("50").kind, "image")

    def test_image_grouped_with_its_label(self):
        """T-8, AC-10: an image that is not an element is warned through its holder."""
        shapes, conn = self.clean_flow()
        shapes.append(b.shape(60, x=9, y=5, w=2, h=1, type="Group", children=[
            b.shape(61, x=0.5, y=0.5, w=1, h=1, type="Foreign"),
            b.shape(62, x=1.5, y=0.5, w=1, h=0.5, text="CRM")]))
        got, p = self.codes(shapes, conn)
        self.assertEqual(got, Counter({"uninterpreted-shape": 1}))
        w = [x for x in p.warnings if x.code == "uninterpreted-shape"][0]
        self.assertEqual(w.refs, ["60"])
        self.assertIn("shape ID 61", w.message)
        self.assertEqual(p.stats["images"], 1)

    def test_image_inside_a_container_and_in_a_skipped_group(self):
        shapes = [b.shape(70, x=3, y=3, w=4, h=3, text="Zone",
                          extra=b.user(msvStructureType="Container"),
                          children=[b.shape(71, x=1, y=1, w=1, h=1, type="Foreign")]),
                  b.shape(80, x=9, y=3, w=2, h=1, type="Group",
                          children=[b.shape(81, x=1, y=0.5, w=1, h=1, type="Foreign")])]
        got, p = self.codes(shapes)
        refs = sorted((tuple(x.refs), x.message) for x in p.warnings)
        self.assertEqual(got, Counter({"uninterpreted-shape": 2}))
        self.assertEqual([r for r, _ in refs], [(), ("70",)])
        self.assertIn("shape ID 81", refs[0][1])
        self.assertIn("shape ID 71", refs[1][1])

    def test_decision_and_terminator_by_category(self):
        """m-21: Visio's flowchart categories mark custom masters as decisions and ends."""
        custom = b.Master(9, "Развилка", [b.shape(5, w=1, h=1,
                                                   extra=b.user(msvShapeCategories="Decision"))])
        ends = b.Master(8, "Начало", [b.shape(5, w=1, h=0.5,
                                               extra=b.user(msvShapeCategories="Start/End"))])
        shapes = [b.shape(1, x=1, y=1, master=8, text="Start"),
                  b.shape(2, x=3, y=1, master=9, text="OK?"),
                  b.shape(3, x=5, y=1, master=3, text="Next")]
        conn = []
        for sid, a, z in ((10, 1, 2), (11, 2, 3)):
            ln, c = arrow(sid, a, z, 0, 1)
            shapes.append(ln)
            conn += c
        shapes.append(b.shape(4, x=7, y=4, master=3, text="Lost"))
        shapes.append(b.shape(6, x=8, y=4, master=3, text="Also lost"))
        d = self.drawing([b.Page("P", shapes, conn)], masters=[custom, ends, PROCESS])
        got = Counter(w.code for w in d.pages[0].warnings)
        self.assertEqual(got["decision-branches"], 1)        # the custom decision has 1 exit
        self.assertNotIn("1", {r for w in d.pages[0].warnings for r in w.refs
                               if w.code == "unreachable-element"})

    def test_element_without_master_is_never_isolated(self):
        """m-20(a): R6 isolation is defined through the master; none means no report."""
        shapes, conn = self.clean_flow()
        shapes += [b.shape(90, x=9, y=9, text="free note"), b.shape(91, x=11, y=9, text="n2")]
        got, _ = self.codes(shapes, conn)
        self.assertEqual(got, Counter())

    def test_every_code_is_covered(self):
        tested = {"dangling-end", "attached-by-position", "decision-branches",
                  "unreachable-element", "uninterpreted-shape"}
        self.assertEqual(tested, set(CODES))
