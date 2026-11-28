"""Package and design hygiene of md2pptx.js and outline2pptx.js.

WI-038 — the .pptx has no ZIP folder entries (JSZip adds one per folder).
WI-041 — no decorative bars (left-edge stripe, rule under the title,
         header bar, quote side line); every text shape carries
         `txBox="1"`, so screen readers announce it as a text box.

Needs node + the skill's node_modules; skips without them.

Run from inside the skill:
    cd skills/pptx/scripts
    ./.venv/bin/python -m unittest tests.test_pptx_writer_package
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree

SCRIPTS = Path(__file__).resolve().parent.parent
EXAMPLE = SCRIPTS.parent / "examples" / "fixture-slides.md"
NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}
EMU_PER_INCH = 914400

OUTLINE = """# Deck title

## First section
### Sub point
- bullet one

## Second section
"""


def _node_ready() -> bool:
    return shutil.which("node") is not None and (SCRIPTS / "node_modules" / "pptxgenjs").is_dir()


@unittest.skipUnless(_node_ready(), "needs node and skills/pptx/scripts/node_modules")
class TestWriterPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="pptx-writer-package-"))
        outline = cls.tmp / "outline.md"
        outline.write_text(OUTLINE, encoding="utf-8")
        cls.outputs = {}
        for script, src in (("md2pptx.js", EXAMPLE), ("outline2pptx.js", outline)):
            out = cls.tmp / f"{script}.pptx"
            subprocess.run(["node", script, str(src), str(out)], cwd=SCRIPTS, check=True,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=300)
            cls.outputs[script] = out

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _slides(self, script: str):
        with zipfile.ZipFile(self.outputs[script]) as z:
            names = sorted(n for n in z.namelist()
                           if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            return [(n, etree.fromstring(z.read(n))) for n in names]

    def test_no_folder_entries(self) -> None:
        for script, out in self.outputs.items():
            with zipfile.ZipFile(out) as z:
                folders = [i.filename for i in z.infolist() if i.is_dir()]
                self.assertIn("ppt/presentation.xml", z.namelist(), script)
            self.assertEqual(folders, [], script)

    def test_text_shapes_are_text_boxes(self) -> None:
        for script in self.outputs:
            for name, root in self._slides(script):
                for sp in root.iterfind(".//p:sp", NS):
                    text = "".join(sp.itertext()).strip()
                    if not text or sp.find(".//p:nvPr/p:ph", NS) is not None:
                        continue
                    flag = sp.find("p:nvSpPr/p:cNvSpPr", NS).get("txBox")
                    self.assertEqual(flag, "1", f"{script} {name}: {text[:40]!r}")

    def test_no_decorative_bars(self) -> None:
        """A text-less rectangle thinner than 0.25 in is a stripe or a rule."""
        thin = 0.25 * EMU_PER_INCH
        for script in self.outputs:
            for name, root in self._slides(script):
                for sp in root.iterfind(".//p:sp", NS):
                    if "".join(sp.itertext()).strip():
                        continue
                    geom = sp.find(".//a:prstGeom", NS)
                    ext = sp.find("p:spPr/a:xfrm/a:ext", NS)
                    if geom is None or ext is None or geom.get("prst") != "rect":
                        continue
                    cx, cy = int(ext.get("cx")), int(ext.get("cy"))
                    self.assertFalse(min(cx, cy) < thin,
                                     f"{script} {name}: bar {cx / EMU_PER_INCH:.2f} x "
                                     f"{cy / EMU_PER_INCH:.2f} in")


if __name__ == "__main__":
    unittest.main()
