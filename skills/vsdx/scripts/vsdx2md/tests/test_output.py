"""R4/R5 — Markdown and JSON output."""
from __future__ import annotations

import json

from vsdx2md import emit_json, emit_md

from . import _builder as b
from ._common import TempDirCase

LANE = b.user(msvStructureType="Container", msvShapeCategories="Swimlane")


class Markdown(TempDirCase):
    def sample(self):
        shapes = [b.shape(1, x=1, y=1, text="A | pipe\nsecond line"),
                  b.shape(2, x=4, y=1, text="B", extra=b.props(("Owner", "Owner", "ops"))),
                  b.line(3, 1.5, 1, 3.5, 1, end_arrow=1, text="go")]
        return self.drawing([b.Page("Main", shapes, [(3, "BeginX", 1), (3, "EndX", 2)])])

    def test_cells_escape_pipes_and_breaks(self):
        md = emit_md.render(self.sample())
        self.assertIn("| #1 | — | A \\| pipe<br>second line |", md)
        self.assertIn("Owner: ops", md)
        self.assertIn("| #3 | #1 «A | pipe second line» | → | #2 «B» | go |".replace(
            "A | pipe", "A \\| pipe"), md)

    def test_cells_escape_backslashes(self):
        """R4.11: a backslash is escaped like a pipe."""
        d = self.drawing([b.Page("Main", [b.shape(1, text="C:\\temp | x")])])
        self.assertIn("| #1 | — | C:\\\\temp \\| x |", emit_md.render(d))

    def test_markdown_holds_no_boxes_and_json_does(self):
        """R4.12: the box of #1 (0.5..1.5, 0.75..1.25) is in the JSON only."""
        d = self.sample()
        md = emit_md.render(d)
        box = emit_json.to_dict(d)["pages"][0]["elements"][0]["bbox"]
        self.assertEqual(box, [0.5, 0.75, 1.5, 1.25])
        for number in ("0.75", "1.25", "bbox"):
            self.assertNotIn(number, md)

    def test_brief_is_the_passport_only(self):
        d = self.sample()
        brief = emit_md.render(d, brief=True)
        self.assertNotIn("## Page", brief)
        self.assertTrue(emit_md.render(d).startswith(brief.rstrip("\n")))

    def test_passport_is_capped(self):
        """AC-15, synthetic half: 40 pages, at most 30 lines; the cap is pinned apart."""
        self.assertEqual(emit_md.PASSPORT_MAX_LINES, 30)
        pages = [b.Page(f"P{i}", [b.shape(i * 10 + 1, x=1, y=1, w=2, h=2, text=f"Lane {i}",
                                          extra=LANE)]) for i in range(40)]
        d = self.drawing(pages)
        lines = emit_md.passport(d)
        self.assertLessEqual(len(lines), 30)
        self.assertIn("more pages", "\n".join(lines))

    def test_background_and_field_output(self):
        """R11.9, AC-36: the background and field cases assert their Markdown and JSON."""
        front = b.Page("Front", [b.shape(1, raw_text="<Text>No <fld IX='0'>7</fld></Text>")],
                       back_page=1)
        back = b.Page("Back", [b.shape(1, text="Footer")], background=True)
        d = self.drawing([front, back])
        md = emit_md.render(d)
        for line in ("Visio drawing: 2 pages (1 background), 2 elements, 0 links, 0 containers.",
                     "- Page 1 — Front: 1 element, 0 links, 0 containers",
                     "- Page 2 — Back (background): 1 element, 0 links, 0 containers",
                     "## Page 1 — Front", "## Page 2 — Back (background)",
                     "| #1 | — | No 7 |"):
            self.assertIn(line, md)
        self.assertIn("· background page «Back»", md.split("## Page 2")[0])
        self.assertNotIn("background page", md.split("## Page 2")[1])
        doc = json.loads(json.dumps(emit_json.to_dict(d)))
        self.assertEqual([(p["background"], p["background_page"]) for p in doc["pages"]],
                         [(False, "Back"), (True, None)])
        self.assertEqual(doc["pages"][0]["elements"][0]["text"], "No 7")

    def test_reference_format(self):
        md = emit_md.render(self.sample())
        self.assertRegex(md, r"\| #2 \| — \| B \|")


class Json(TempDirCase):
    def test_schema_and_shape(self):
        shapes = [b.shape(1, x=1, y=1, text="A"), b.shape(2, x=4, y=1, text="B"),
                  b.line(3, 1.5, 1, 3.6, 1, end_arrow=1)]
        d = self.drawing([b.Page("Main", shapes, [(3, "BeginX", 1)])])
        doc = json.loads(json.dumps(emit_json.to_dict(d)))
        self.assertEqual(doc["schema"], "vsdx2md/1")
        page = doc["pages"][0]
        self.assertEqual(set(page), {"index", "id", "name", "name_u", "background",
                                     "background_page", "width_in", "height_in", "stats",
                                     "elements", "links", "containers", "warnings"})
        lk = page["links"][0]
        self.assertEqual(set(lk), {"id", "master", "label", "direction", "style", "from", "to"})
        self.assertEqual((lk["from"]["how"], lk["to"]["how"]), ("glued", "position"))
        self.assertEqual(page["elements"][0]["bbox"], [0.5, 0.75, 1.5, 1.25])
        self.assertEqual(page["warnings"][0]["code"], "attached-by-position")
