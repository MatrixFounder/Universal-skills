"""R3 — elements, links, link ends, direction, containers."""
from __future__ import annotations

from vsdx2md import model as m

from . import _builder as b
from ._common import TempDirCase


def two_boxes(*links, connects=()):
    return [b.shape(1, x=1, y=1, text="A"), b.shape(2, x=4, y=1, text="B"), *links], connects


class Links(TempDirCase):
    def test_glued_ends_both_cells(self):
        shapes, conn = two_boxes(b.line(3, 1.5, 1, 3.5, 1, end_arrow=4),
                                 connects=[(3, "BeginX", 1), (3, "EndX", 2)])
        lk = self.page(shapes, conn).links[0]
        self.assertEqual((lk.source.target, lk.target.target), ("1", "2"))
        self.assertEqual((lk.source.how, lk.target.how), (m.GLUED, m.GLUED))
        self.assertEqual(lk.direction, m.FORWARD)

    def test_direction_rules(self):
        cases = {(0, 4): (m.FORWARD, "1", "2"), (4, 0): (m.FORWARD, "2", "1"),
                 (4, 4): (m.BOTH, "1", "2"), (0, 0): (m.NONE, "1", "2"),
                 ("Themed", "Themed"): (m.THEME, "1", "2")}
        for (ba, ea), (direction, src, dst) in cases.items():
            with self.subTest(begin=ba, end=ea):
                shapes, conn = two_boxes(b.line(3, 1.5, 1, 3.5, 1, begin_arrow=ba, end_arrow=ea),
                                         connects=[(3, "BeginX", 1), (3, "EndX", 2)])
                lk = self.page(shapes, conn).links[0]
                self.assertEqual((lk.direction, lk.source.target, lk.target.target),
                                 (direction, src, dst))

    def test_themed_arrows_resolve_through_the_theme(self):
        """QuickStyleLineMatrix N selects entry N of the connector line styles."""
        th = b.theme(59, connector=[(0, 0, 1), (0, 4, 9), (0, 4, 1)])
        style = ('<StyleSheet ID="9" NameU="Connector">' + b.cell("QuickStyleLineMatrix", 1)
                 + b.cell("BeginArrow", "Themed", "THEMEVAL()")
                 + b.cell("EndArrow", "Themed", "THEMEVAL()")
                 + b.cell("LinePattern", "Themed", "THEMEVAL()") + "</StyleSheet>")
        ln = b.line(3, 1.5, 1, 3.5, 1).replace('<Shape ID="3"', '<Shape ID="3" LineStyle="9"')
        shapes, conn = two_boxes(ln, connects=[(3, "BeginX", 1), (3, "EndX", 2)])
        cells = b.cell("ConnectorSchemeIndex", 59)
        p = self.drawing([b.Page("P", shapes, conn)], styles=style, themes=[th],
                         page_cells=cells).pages[0]
        lk = p.links[0]
        self.assertEqual((lk.direction, lk.source.target, lk.style.pattern),
                         (m.FORWARD, "1", "9"))
        variant = style.replace(b.cell("QuickStyleLineMatrix", 1),
                                b.cell("QuickStyleLineMatrix", 101))
        p = self.drawing([b.Page("P", shapes, conn)], styles=variant, themes=[th],
                         page_cells=cells).pages[0]
        self.assertEqual(p.links[0].direction, m.THEME)
        p = self.drawing([b.Page("P", shapes, conn)], styles=style).pages[0]
        self.assertEqual(p.links[0].direction, m.THEME)

    def test_unreadable_arrow_values_mean_no_arrow(self):
        """R3.10: a value that is neither a finite number nor Themed counts as no arrow."""
        cases = {("abc", "inf"): m.NONE, ("nan", 4): m.FORWARD, ("1e999", "x"): m.NONE}
        for (ba, ea), direction in cases.items():
            with self.subTest(begin=ba, end=ea):
                shapes, conn = two_boxes(b.line(3, 1.5, 1, 3.5, 1, begin_arrow=ba, end_arrow=ea),
                                         connects=[(3, "BeginX", 1), (3, "EndX", 2)])
                self.assertEqual(self.page(shapes, conn).links[0].direction, direction)

    def test_missing_arrow_cells_mean_no_arrow(self):
        shapes, conn = two_boxes(b.line(3, 1.5, 1, 3.5, 1),
                                 connects=[(3, "BeginX", 1), (3, "EndX", 2)])
        self.assertEqual(self.page(shapes, conn).links[0].direction, m.NONE)

    def test_position_attachment_within_tolerance(self):
        """T-2: a loose end 0.10 in from a box attaches by position."""
        shapes, _ = two_boxes(b.line(3, 1.6, 1, 3.4, 1, end_arrow=1))
        lk = self.page(shapes).links[0]
        self.assertEqual((lk.source.how, lk.target.how), (m.POSITION, m.POSITION))
        self.assertEqual((lk.source.target, lk.target.target), ("1", "2"))
        self.assertAlmostEqual(lk.source.distance, 0.10, places=6)

    def test_dangling_beyond_tolerance(self):
        shapes, _ = two_boxes(b.line(3, 1.7, 1, 3.5, 1, end_arrow=1))
        lk = self.page(shapes).links[0]
        self.assertEqual(lk.source.how, m.DANGLING)
        self.assertIsNone(lk.source.target)

    def test_position_prefers_nearest_then_smallest(self):
        big = b.shape(1, x=5, y=5, w=6, h=6, text="frame")
        small = b.shape(2, x=5, y=5, w=1, h=1, text="inner")
        far = b.shape(4, x=1, y=1, text="far")
        lk = self.page([big, small, far, b.line(3, 1.5, 1, 5, 5)]).links[0]
        self.assertEqual(lk.target.target, "2")

    def test_end_inside_a_rectangle_attaches_to_it(self):
        """T-7, D16: inside the frame (distance 0) beats 0.05 in from the box inside it."""
        frame = b.shape(1, x=5, y=5, w=6, h=6, text="frame")          # 2..8
        inner = b.shape(2, x=5, y=5, w=1, h=1, text="inner")          # 4.5..5.5
        lk = self.page([frame, inner, b.line(3, 0.2, 0.2, 5.55, 5)]).links[0]
        self.assertEqual((lk.target.target, lk.target.how, lk.target.distance),
                         ("1", m.POSITION, 0.0))

    def test_end_inside_a_label_attaches_to_it(self):
        """T-7, D16: inside a text label (distance 0) beats 0.05 in from the box beside it.

        The label is the larger shape, so a rule that ranks the smaller box first fails here."""
        box = b.shape(1, x=3, y=3, w=1, h=1, text="box")              # x 2.5..3.5, 1 sq in
        label = b.shape(2, x=4.52, y=3, w=2, h=1, text="label")       # x 3.52..5.52, 2 sq in
        lk = self.page([box, label, b.line(3, 0.2, 0.2, 3.55, 3)]).links[0]
        self.assertEqual((lk.target.target, lk.target.distance), ("2", 0.0))

    def test_containers_are_not_position_candidates(self):
        lane = b.shape(1, x=5, y=5, w=6, h=6, extra=b.user(msvStructureType="Container",
                                                          msvShapeCategories="Swimlane"),
                       text="Lane")
        p = self.page([lane, b.shape(2, x=1, y=1, text="A"), b.line(3, 1.5, 1, 4, 5)])
        self.assertEqual(p.links[0].target.how, m.DANGLING)

    def test_glue_to_container_and_to_link(self):
        lane = b.shape(1, x=5, y=5, w=4, h=4, extra=b.user(msvStructureType="Container"),
                       text="Box")
        shapes = [lane, b.shape(2, x=1, y=1, text="A"), b.line(3, 1.5, 1, 3, 5),
                  b.line(4, 1, 1.25, 1, 3)]
        p = self.page(shapes, [(3, "BeginX", 2), (3, "EndX", 1), (4, "EndX", 3)])
        ends = {lk.id: (lk.target.target, lk.target.target_kind) for lk in p.links}
        self.assertEqual(ends["3"], ("1", "container"))
        self.assertEqual(ends["4"], ("3", "link"))

    def test_nested_line_is_a_link_only_when_glued(self):
        legend = b.shape(10, x=5, y=5, w=2, h=2, type="Group", children=[
            b.line(11, 0.2, 0.2, 1.8, 0.2), b.shape(12, x=1, y=1, w=1, h=0.3, text="legend")])
        p = self.page([legend])
        self.assertEqual(p.links, [])
        glued = b.shape(10, x=5, y=5, w=2, h=2, type="Group", children=[
            b.line(11, 0.2, 0.2, 1.8, 0.2), b.shape(12, x=1, y=1, w=1, h=0.3, text="x")])
        p = self.page([glued, b.shape(1, x=1, y=1, text="A")], [(11, "EndX", 1)])
        self.assertEqual([lk.id for lk in p.links], ["11"])

    def test_link_label_and_style(self):
        shapes, conn = two_boxes(b.line(3, 1.5, 1, 3.5, 1, text="yes", end_arrow=1, cells={
            "LineColor": "#FF0000", "LinePattern": 2, "LineWeight": 0.0138889}),
            connects=[(3, "BeginX", 1), (3, "EndX", 2)])
        lk = self.page(shapes, conn).links[0]
        self.assertEqual(lk.label, "yes")
        self.assertEqual((lk.style.color, lk.style.pattern, lk.style.weight_pt),
                         ("#ff0000", "2", 1.0))

    def test_guides_and_empty_shapes_are_skipped(self):
        p = self.page([b.shape(1, type="Guide", text="g"), b.shape(2), b.shape(3, text="t")])
        self.assertEqual([e.id for e in p.elements], ["3"])
        self.assertEqual(p.stats["skipped"], 1)


class Groups(TempDirCase):
    def test_group_without_glue_is_one_element(self):
        g = b.shape(1, x=3, y=3, w=2, h=1, type="Group", text="Title", children=[
            b.shape(2, x=1, y=0.25, w=2, h=0.5, text="line one"),
            b.shape(3, x=1, y=0.75, w=2, h=0.5, text="line two")])
        p = self.page([g])
        self.assertEqual([(e.id, e.kind, e.text) for e in p.elements],
                         [("1", "group", "Title\nline one\nline two")])

    def test_group_with_glue_is_split_and_redirects_to_body(self):
        body = b.shape(2, x=1, y=0.5, w=2, h=1, text="System")
        comp = b.shape(3, x=1, y=0.75, w=1, h=0.3, text="Component")
        g = b.shape(1, x=5, y=5, w=2, h=1, type="Group", children=[body, comp])
        other = b.shape(4, x=1, y=1, text="Other")
        shapes = [g, other, b.line(5, 1.5, 1, 4, 5), b.line(6, 1, 1.25, 5, 5.2)]
        p = self.page(shapes, [(5, "BeginX", 4), (5, "EndX", 1), (6, "BeginX", 4),
                               (6, "EndX", 3)])
        ids = {e.id for e in p.elements}
        self.assertEqual(ids, {"2", "3", "4"})
        ends = {lk.id: lk.target.target for lk in p.links}
        self.assertEqual(ends, {"5": "2", "6": "3"})
        self.assertEqual(p.element("3").inside, "2")
        self.assertEqual(p.element("2").group, "1")

    def test_group_with_own_text_stays_an_element(self):
        g = b.shape(1, x=5, y=5, w=2, h=1, type="Group", text="Group text", children=[
            b.shape(2, x=1, y=0.5, w=2, h=1, text="body"),
            b.shape(3, x=0.5, y=0.5, w=0.5, h=0.5, text="port")])
        p = self.page([g, b.shape(4, x=1, y=1, text="X"), b.line(5, 1.5, 1, 4.25, 5)],
                      [(5, "BeginX", 4), (5, "EndX", 3)])
        self.assertIn("1", {e.id for e in p.elements})
        self.assertEqual(p.links[0].target.target, "3")

    def test_split_group_with_own_shape_data_is_an_element(self):
        """R3.6: own Shape Data makes a split group without a body an element."""
        g = b.shape(1, x=5, y=5, w=4, h=2, type="Group", extra=b.props(("Owner", "Owner", "Ops")),
                    children=[b.shape(2, x=1, y=1, w=1, h=0.5, text="a"),
                              b.shape(3, x=3, y=1, w=1, h=0.5, text="b")])
        p = self.page([g, b.shape(4, x=1, y=1, text="X"), b.line(5, 1.5, 1, 4, 5)],
                      [(5, "BeginX", 4), (5, "EndX", 2)])
        self.assertEqual([(f.name, f.value) for f in p.element("1").data], [("Owner", "Ops")])

    def test_group_redirected_to_its_body_passes_its_shape_data(self):
        """R3.6: the body takes the group's rows; a row the body defines keeps its value."""
        body = b.shape(2, x=1, y=0.5, w=2, h=1, text="System",
                       extra=b.props(("Owner", "Owner", "Body owner")))
        comp = b.shape(3, x=1, y=0.75, w=1, h=0.3, text="Component")
        g = b.shape(1, x=5, y=5, w=2, h=1, type="Group", children=[body, comp],
                    extra=b.props(("Owner", "Owner", "Group owner"), ("Zone", "Zone", "DMZ")))
        p = self.page([g, b.shape(4, x=1, y=1, text="Other"), b.line(5, 1.5, 1, 4, 5),
                       b.line(6, 1, 1.25, 5, 5.2)],
                      [(5, "BeginX", 4), (5, "EndX", 1), (6, "BeginX", 4), (6, "EndX", 3)])
        self.assertNotIn("1", {e.id for e in p.elements})
        self.assertEqual(p.links[0].target.target, "2")
        self.assertEqual([(f.name, f.value) for f in p.element("2").data],
                         [("Owner", "Body owner"), ("Zone", "DMZ")])


class Containers(TempDirCase):
    def _cff(self, relationships: bool):
        lane_a = b.shape(10, x=3, y=6, w=6, h=2, text="",
                         extra=b.user(msvStructureType="Container", msvShapeCategories="Swimlane",
                                      visHeadingText="Sales"))
        lane_b = b.shape(11, x=3, y=3, w=6, h=2, text="Ops",
                         extra=b.user(msvStructureType="Container",
                                      msvShapeCategories="Swimlane"))
        rel = (lambda lane: {"Relationships": ("0", f"DEPENDSON(4,Sheet.{lane}!SheetRef())")}) \
            if relationships else (lambda lane: {})
        s1 = b.shape(1, x=2, y=6, text="Order", cells=rel(10))
        s2 = b.shape(2, x=2, y=3.1, text="Ship", cells=rel(11))
        lst = b.shape(20, x=3, y=4.5, w=6, h=5, type="Group",
                      extra=b.user(msvStructureType="List"), children=[])
        return [lst, lane_a, lane_b, s1, s2]

    def test_geometry_uses_the_box_centre_and_allows_two_containers(self):
        """R3.18: a box whose centre lies inside is a member, one that only overlaps is not; one
        element sits in a lane and a phase."""
        lane = b.shape(10, x=3, y=6, w=6, h=2, text="Lane",                  # x 0..6, y 5..7
                       extra=b.user(msvStructureType="Container", msvShapeCategories="Swimlane"))
        phase = b.shape(11, x=2, y=5, w=2, h=6, text="Phase",                # x 1..3, y 2..8
                        extra=b.user(msvStructureType="Container", msvShapeCategories="Phase"))
        inside = b.shape(1, x=2, y=6, w=1, h=0.5, text="Both")
        overlapping = b.shape(2, x=6.4, y=6, w=1, h=0.5, text="Edge")       # x 5.9..6.9
        p = self.page([lane, phase, inside, overlapping])
        self.assertEqual({c.id: (c.kind, c.members) for c in p.containers},
                         {"10": ("lane", ["1"]), "11": ("phase", ["1"])})
        self.assertEqual(sorted(p.element("1").containers), ["10", "11"])
        self.assertEqual(p.element("2").containers, [])

    def test_membership_from_relationships(self):
        p = self.page(self._cff(True))
        lanes = {c.id: (c.kind, c.title, c.members) for c in p.containers}
        self.assertEqual(lanes, {"10": ("lane", "Sales", ["1"]), "11": ("lane", "Ops", ["2"])})
        self.assertEqual(p.element("1").containers, ["10"])

    def test_membership_by_geometry_without_relationships(self):
        p = self.page(self._cff(False))
        self.assertEqual({c.id: c.members for c in p.containers}, {"10": ["1"], "11": ["2"]})

    def test_relationship_overrides_geometry(self):
        shapes = self._cff(True)
        shapes[3] = b.shape(1, x=2, y=3, text="Order",
                            cells={"Relationships": ("0", "DEPENDSON(4,Sheet.10!SheetRef())")})
        p = self.page(shapes)
        self.assertEqual(p.element("1").containers, ["10"])

    def test_container_lists_members_by_dependson_1(self):
        box = b.shape(10, x=5, y=5, w=4, h=4, text="Box", extra=b.user(
            msvStructureType="Container"), cells={"Relationships": (
                "0", "DEPENDSON(1,Sheet.1!SheetRef(),Sheet.2!SheetRef())")})
        p = self.page([box, b.shape(1, x=4, y=4, text="a"), b.shape(2, x=1, y=1, text="b")])
        self.assertEqual(p.containers[0].members, ["1", "2"])

    def test_phase_and_heading_title(self):
        heading = b.shape(31, x=1, y=0.1, w=2, h=0.2, text="Phase I",
                          extra=b.user(msvStructureType="Heading"))
        users = b.section("User", [("msvStructureType", {"Value": "Container"}),
                                   ("msvShapeCategories", {"Value": "Phase"}),
                                   ("visHeadingText", {"Value": ("0", "No Formula")})])
        phase = b.shape(30, x=5, y=5, w=2, h=4, type="Group", children=[heading], extra=users)
        p = self.page([phase])
        self.assertEqual([(c.kind, c.title) for c in p.containers], [("phase", "Phase I")])
