"""Package hygiene of the Node writers md2docx.js and html2docx.js.

WI-038 — the .docx has no ZIP folder entries (JSZip adds one per folder).
WI-040 — every style id is defined once (docx-js writes its own Heading1–6,
and the writers used to add Heading1–3 a second time), every heading style
keeps with the next paragraph, and Markdown `#####`/`######` reach
Heading5/Heading6.

Needs node + the skill's node_modules; skips without them.

Run from inside the skill:
    cd skills/docx/scripts
    ./.venv/bin/python -m unittest tests.test_docx_writer_package
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path

from lxml import etree

SCRIPTS = Path(__file__).resolve().parent.parent
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

MARKDOWN = """# One

Text one.

## Two

### Three

#### Four

##### Five

###### Six

Last paragraph.
"""

HTML = """<!doctype html><html><head><meta charset="utf-8"><title>t</title></head><body>
<h1>One</h1><p>Text one.</p><h2>Two</h2><h3>Three</h3><h4>Four</h4><h5>Five</h5><h6>Six</h6>
<p>Last paragraph.</p></body></html>
"""


def _node_ready() -> bool:
    return shutil.which("node") is not None and (SCRIPTS / "node_modules" / "docx").is_dir()


@unittest.skipUnless(_node_ready(), "needs node and skills/docx/scripts/node_modules")
class TestWriterPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="docx-writer-package-"))
        md = cls.tmp / "in.md"
        md.write_text(MARKDOWN, encoding="utf-8")
        html = cls.tmp / "in.html"
        html.write_text(HTML, encoding="utf-8")
        cls.outputs = {}
        for script, src in (("md2docx.js", md), ("html2docx.js", html)):
            out = cls.tmp / f"{script}.docx"
            subprocess.run(["node", script, str(src), str(out)], cwd=SCRIPTS, check=True,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=180)
            cls.outputs[script] = out

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _styles(self, script: str):
        with zipfile.ZipFile(self.outputs[script]) as z:
            return etree.fromstring(z.read("word/styles.xml"))

    def _style(self, script: str, style_id: str):
        found = [s for s in self._styles(script).iter(f"{W}style") if s.get(f"{W}styleId") == style_id]
        self.assertEqual(len(found), 1, f"{script}: {style_id} defined {len(found)} times")
        return found[0]

    def test_no_folder_entries(self) -> None:
        for script, out in self.outputs.items():
            with zipfile.ZipFile(out) as z:
                folders = [i.filename for i in z.infolist() if i.is_dir()]
            self.assertEqual(folders, [], script)

    def test_parts_still_complete(self) -> None:
        for script, out in self.outputs.items():
            with zipfile.ZipFile(out) as z:
                names = set(z.namelist())
            for part in ("[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"):
                self.assertIn(part, names, script)

    def test_every_style_id_defined_once(self) -> None:
        for script in self.outputs:
            ids = Counter(s.get(f"{W}styleId") for s in self._styles(script).iter(f"{W}style"))
            repeated = sorted(i for i, n in ids.items() if n > 1)
            self.assertEqual(repeated, [], script)

    def test_headings_keep_with_next(self) -> None:
        for script in self.outputs:
            for level in range(1, 7):
                ppr = self._style(script, f"Heading{level}").find(f"{W}pPr")
                self.assertIsNotNone(ppr, f"{script} Heading{level}: no pPr")
                self.assertIsNotNone(ppr.find(f"{W}keepNext"), f"{script} Heading{level}")
                self.assertIsNotNone(ppr.find(f"{W}keepLines"), f"{script} Heading{level}")

    def test_heading1_keeps_its_look(self) -> None:
        for script in self.outputs:
            style = self._style(script, "Heading1")
            rpr, ppr = style.find(f"{W}rPr"), style.find(f"{W}pPr")
            self.assertEqual(rpr.find(f"{W}sz").get(f"{W}val"), "32", script)
            self.assertIsNotNone(rpr.find(f"{W}b"), script)
            self.assertEqual(rpr.find(f"{W}rFonts").get(f"{W}ascii"), "Arial", script)
            spacing = ppr.find(f"{W}spacing")
            self.assertEqual((spacing.get(f"{W}before"), spacing.get(f"{W}after")), ("240", "240"))
            self.assertEqual(ppr.find(f"{W}outlineLvl").get(f"{W}val"), "0", script)

    def test_deep_headings_reach_their_level(self) -> None:
        for script, out in self.outputs.items():
            with zipfile.ZipFile(out) as z:
                doc = etree.fromstring(z.read("word/document.xml"))
            used = [p.get(f"{W}val") for p in doc.iter(f"{W}pStyle")]
            for level in range(1, 7):
                self.assertIn(f"Heading{level}", used, f"{script}: {used}")


if __name__ == "__main__":
    unittest.main()
