"""R2 — cells, text, Shape Data, hyperlinks, geometry."""
from __future__ import annotations

import math

from . import _builder as b
from ._common import TempDirCase

PROCESS = b.Master(2, "Process", [b.shape(5, x=0.5, y=0.25, w=1.0, h=0.5, cells={
    "LineColor": "#112233"}, extra=b.props(("Cost", "Cost", "10"), ("Owner", "", "ops"),
                                            ("Hidden", "Hidden", "x", True)))])
GROUPM = b.Master(3, "Box.12", [b.shape(7, type="Group", w=2, h=1, children=[
    b.shape(8, x=1, y=0.5, w=2, h=1, name_u="Body", text="master body"),
    b.shape(9, x=1, y=0.9, w=1, h=0.2, name_u="Sheet.9")])])


class Resolution(TempDirCase):
    def test_instance_inherits_master_cells_and_rows(self):
        p = self.drawing([b.Page("P", [b.shape(1, x=3, y=3, master=2, text="Step")])],
                         masters=[PROCESS]).pages[0]
        e = p.element("1")
        self.assertEqual(e.master, "Process")
        self.assertEqual([(f.label, f.value) for f in e.data], [("Cost", "10"), ("Owner", "ops")])
        self.assertEqual(e.bbox, (2.5, 2.75, 3.5, 3.25))

    def test_instance_row_overrides_master_row(self):
        s = b.shape(1, x=3, y=3, master=2, text="S", extra=b.section("Property", [
            ("Cost", {"Value": "99"}), ("Owner", {"Value": ""})]))
        e = self.drawing([b.Page("P", [s])], masters=[PROCESS]).pages[0].element("1")
        self.assertEqual([(f.label, f.value) for f in e.data], [("Cost", "99")])

    def test_no_formula_value_is_hidden(self):
        s = b.shape(1, text="S", extra=b.section("Property", [
            ("A", {"Label": "A", "Value": ("0", "No Formula")})]))
        self.assertEqual(self.page([s]).element("1").data, [])

    def test_hidden_and_absent_rows(self):
        """R2.12: Invisible = 1, an empty value and No Formula omit a Shape Data row; a User row
        with No Formula counts as absent, so this shape is no container."""
        s = b.shape(1, text="S", extra=b.section("Property", [
            ("Shown", {"Label": "Shown", "Value": "yes"}),
            ("Hidden", {"Label": "Hidden", "Value": "x", "Invisible": 1}),
            ("Empty", {"Label": "Empty", "Value": ""}),
            ("Gone", {"Label": "Gone", "Value": ("0", "No Formula")})])
            + b.section("User", [("msvStructureType", {"Value": ("Container", "No Formula")})]))
        p = self.page([s])
        self.assertEqual(p.containers, [])
        self.assertEqual([(f.label, f.value) for f in p.element("1").data], [("Shown", "yes")])

    def test_master_text_and_member_master_shape(self):
        g = b.shape(1, x=4, y=4, master=3, type="Group", cells={"Width": 2, "Height": 1},
                    children=[b.shape(2, master_shape=8), b.shape(3, master_shape=9,
                                                                  text="member")])
        p = self.drawing([b.Page("P", [g])], masters=[GROUPM]).pages[0]
        e = p.element("1")
        self.assertEqual(e.master, "Box")
        self.assertEqual(e.text, "master body\nmember")

    def test_field_and_line_breaks(self):
        raw = ("<Text>Order <fld IX='0'>42</fld> second<cp IX='0'/> third\n\n"
               "<fld IX='1'></fld></Text>")
        s = b.shape(1, raw_text=raw, extra=b.section("Field", [("#1", {"Value": "from field"})]))
        self.assertEqual(self.page([s]).element("1").text,
                         "Order 42\nsecond\nthird\nfrom field")

    def test_hyperlink_rows(self):
        s = b.shape(1, text="Doc", extra=b.section("Hyperlink", [
            ("Row_1", {"Address": "https://example.org/a", "SubAddress": "p2",
                       "Description": "spec"})]))
        h = self.page([s]).element("1").hyperlinks
        self.assertEqual([(x.address, x.subaddress, x.description) for x in h],
                         [("https://example.org/a", "p2", "spec")])

    def test_rotation_flip_and_group_transform(self):
        child = b.shape(2, x=1, y=0.5, w=1, h=0.5, text="inner",
                        cells={"Angle": math.pi / 2, "FlipX": 1})
        g = b.shape(1, x=5, y=5, w=2, h=1, type="Group", children=[child], text="")
        p = self.page([g])
        e = p.element("1")
        self.assertEqual(e.text, "inner")
        for got, want in zip(e.bbox, (4.0, 4.5, 6.0, 5.5)):
            self.assertAlmostEqual(got, want, places=6)
        rot = self.page([b.shape(1, x=2, y=2, w=2, h=1, text="r",
                                 cells={"Angle": math.pi / 2})]).element("1")
        for got, want in zip(rot.bbox, (1.5, 1.0, 2.5, 3.0)):
            self.assertAlmostEqual(got, want, places=6)

    def test_drawing_scale(self):
        p = self.page([b.shape(1, x=40, y=20, w=20, h=10, text="big")], page_scale=1,
                      drawing_scale=10, width=110, height=85)
        for got, want in zip(p.element("1").bbox, (3.0, 1.5, 5.0, 2.5)):
            self.assertAlmostEqual(got, want, places=6)
        self.assertAlmostEqual(p.width, 11.0)
        self.assertAlmostEqual(p.height, 8.5)

    def test_style_chain_by_category(self):
        styles = ('<StyleSheet ID="3" NameU="Base">' + b.cell("LineColor", "#aa0000")
                  + b.cell("LineWeight", 0.02) + "</StyleSheet>"
                  '<StyleSheet ID="4" NameU="Child" LineStyle="3" TextStyle="9">'
                  + b.cell("LinePattern", 2) + "</StyleSheet>"
                  '<StyleSheet ID="9" NameU="Text">' + b.cell("LineColor", "#00ff00")
                  + "</StyleSheet>")
        ln = b.line(3, 1, 1, 3, 1, end_arrow=1, extra="").replace('<Shape ID="3"',
                                                                  '<Shape ID="3" LineStyle="4" TextStyle="9"')
        d = self.drawing([b.Page("P", [ln])], styles=styles)
        st = d.pages[0].links[0].style
        self.assertEqual((st.color, st.pattern, st.weight_pt), ("#aa0000", "2", 1.44))

    def test_instance_style_overrides_master(self):
        styles = '<StyleSheet ID="7" NameU="Red">' + b.cell("LineColor", "#ff0000") + "</StyleSheet>"
        m = b.Master(4, "Arrow", [b.line(5, 0, 0, 1, 0, end_arrow=1,
                                         cells={"LineColor": "#0000ff"})])
        inst = b.line(1, 1, 1, 3, 1).replace('<Shape ID="1"', '<Shape ID="1" Master="4" LineStyle="7"')
        plain = b.line(2, 1, 2, 3, 2).replace('<Shape ID="2"', '<Shape ID="2" Master="4"')
        d = self.drawing([b.Page("P", [inst, plain])], masters=[m], styles=styles)
        colors = {lk.id: lk.style.color for lk in d.pages[0].links}
        self.assertEqual(colors, {"1": "#ff0000", "2": "#0000ff"})

    def test_color_index_and_document_colors(self):
        colors = '<ColorEntry IX="24" RGB="#ABCDEF"/>'
        lines = [b.line(1, 0, 0, 1, 0, cells={"LineColor": 2}),
                 b.line(2, 0, 1, 1, 1, cells={"LineColor": 24})]
        d = self.drawing([b.Page("P", lines)], colors=colors)
        self.assertEqual([lk.style.color for lk in d.pages[0].links], ["#ff0000", "#abcdef"])
