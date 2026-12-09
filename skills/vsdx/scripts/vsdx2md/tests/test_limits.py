"""The limits of SKILL.md §"Limits" (TASK 032 §8, R10.4): one regression test each.

A test here passes while the limit holds. A change that lifts a limit fails its test, and the
limit then leaves SKILL.md, TASK §8 and this file together.

Locked in other files:

* a binary ``.vsd``/``.vss``/``.vst`` exits 3 — ``test_cli.Cli.test_exit_codes``,
  ``test_package``;
* a variant quick style (``QuickStyleLineMatrix`` 100 or more) and a drawing without a theme
  give the direction ``theme`` — ``test_graph.Links.test_themed_arrows_resolve_through_the_theme``;
* an unglued end inside a rectangle or a text label attaches to it — ``test_graph`` (T-7).
"""
from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter

from vsdx2md.exceptions import BadInput
from vsdx2md.package import V

from . import _builder as b
from ._common import SCRIPTS, TempDirCase, read_drawing

import anonymize_vsdx as a  # noqa: E402  (SCRIPTS is on sys.path through _common)

START = b.Master(1, "Start/End", [b.shape(5, w=1, h=0.5)])
DECISION = b.Master(2, "Decision", [b.shape(5, w=1, h=1)])
PROCESS = b.Master(3, "Process", [b.shape(5, w=1, h=0.5)])
DIAMOND = b.Master(4, "Diamond", [b.shape(5, w=1, h=1)])

# Runs in a child: importing vsdx_fragment here would let _venv_bootstrap re-exec the runner.
_PAGES_XML = """
import sys
sys.path.insert(0, sys.argv[1])
import xml.etree.ElementTree as ET
import vsdx_fragment as f
pages = ET.fromstring(open(sys.argv[2], "rb").read())
sys.stdout.buffer.write(f._pages_xml(pages, int(sys.argv[3])))
"""


def arrow(sid, a_, z, y=1.0):
    return b.line(sid, 0, y, 1, y, end_arrow=1), [(sid, "BeginX", a_), (sid, "EndX", z)]


class Limits(TempDirCase):
    def flow(self, extra=(), connects=(), masters=(START, DECISION, PROCESS)):
        """start → decision → two steps → end, plus ``extra``."""
        shapes = [b.shape(1, x=1, y=1, master=1, text="Start"),
                  b.shape(2, x=3, y=1, master=2, text="OK?"),
                  b.shape(3, x=5, y=2, master=3, text="Step A"),
                  b.shape(4, x=5, y=0, master=3, text="Step B"),
                  b.shape(6, x=7, y=1, master=1, text="End"), *extra]
        conn = list(connects)
        for sid, a_, z in ((10, 1, 2), (11, 2, 3), (12, 2, 4), (13, 3, 6), (14, 4, 6)):
            ln, c = arrow(sid, a_, z)
            shapes.append(ln)
            conn += c
        page = self.drawing([b.Page("P", shapes, conn)], masters=list(masters)).pages[0]
        return page, Counter(w.code for w in page.warnings)

    def test_visio_embedded_in_an_office_document_is_not_read(self):
        """D4: a Word package that embeds a drawing exits 1; the drawing is not looked for."""
        inner = b.build(self.tmp / "inner.vsdx", [b.Page("P", [b.shape(1, text="A")])])
        doc = b.write(self.tmp / "report.docx", {
            "_rels/.rels": b._rels([("rId1", "http://schemas.openxmlformats.org/officeDocument/"
                                     "2006/relationships/officeDocument", "word/document.xml")]),
            "word/document.xml": "<w/>",
            "word/embeddings/Microsoft_Visio_Drawing.vsdx": inner.read_bytes()})
        with self.assertRaisesRegex(BadInput, "no Visio document part"):
            read_drawing(doc)

    def test_floating_label_stays_an_element(self):
        """A text over a link is not its label, and a «Да» beside a branch names no branch.
        A legend is read the same way: a set of elements, its meaning not applied."""
        page, codes = self.flow([b.shape(50, x=4, y=1.5, w=0.4, h=0.3, text="Да")])
        self.assertEqual(codes, Counter())
        self.assertEqual({lk.id: lk.label for lk in page.links if lk.id in ("11", "12")},
                         {"11": "", "12": ""})
        self.assertEqual(page.element("50").text, "Да")

    def test_shapes_on_a_hidden_layer_are_read(self):
        """Layer visibility is not read: a shape on a hidden layer is an element."""
        layer = ('<Section N="Layer"><Row IX="0"><Cell N="Name" V="Hidden"/>'
                 '<Cell N="Visible" V="0"/><Cell N="Print" V="0"/></Row></Section>')
        member = '<Section N="LayerMem"><Row IX="0"><Cell N="LayerMember" V="0"/></Row></Section>'
        d = self.drawing([b.Page("P", [b.shape(1, x=2, y=2, text="On a hidden layer",
                                               extra=member)])], page_cells=layer)
        self.assertEqual(d.pages[0].element("1").text, "On a hidden layer")

    def test_a_diamond_master_makes_a_flow_page(self):
        """Any page with a «Diamond» is a flow page, an integration map included: a cycle
        without an entry is then reported, which it is not on a page without one."""
        shapes = [b.shape(10, x=1, y=1, master=3, text="System A"),
                  b.shape(11, x=4, y=1, master=3, text="System B")]
        conn = []
        for sid, a_, z in ((20, 10, 11), (21, 11, 10)):
            ln, c = arrow(sid, a_, z)
            shapes.append(ln)
            conn += c
        masters = [PROCESS, DIAMOND]
        plain = self.drawing([b.Page("P", shapes, conn)], masters=masters).pages[0]
        self.assertEqual(plain.warnings, [])
        shapes.append(b.shape(12, x=7, y=4, master=4, text="Gateway"))
        page = self.drawing([b.Page("P", shapes, conn)], masters=masters).pages[0]
        self.assertEqual(Counter(w.code for w in page.warnings),
                         Counter({"unreachable-element": 2, "decision-branches": 1}))

    def test_sub_flow_from_an_ordinary_step_is_not_reported(self):
        """No directed link enters step 30, so it is a start element and 31 is reached."""
        ln, conn = arrow(32, 30, 31, y=5)
        _, codes = self.flow([b.shape(30, x=1, y=5, master=3, text="Sub-flow first step"),
                              b.shape(31, x=3, y=5, master=3, text="Sub-flow second step"),
                              ln], conn)
        self.assertEqual(codes, Counter())

    def test_fragment_copy_holds_page_n_alone(self):
        """R8.4: the copy that LibreOffice renders holds one page, so page-number fields in
        a fragment count within that copy: page 3 of the drawing is page 1 of the picture."""
        src = b.build(self.tmp / "three.vsdx", [
            b.Page("One", [b.shape(1, text="A")], back_page=1),
            b.Page("Back", [b.shape(1, text="B")], background=True),
            b.Page("Three", [b.shape(1, text="C")], back_page=1)])
        pages_xml = self.tmp / "pages.xml"
        with zipfile.ZipFile(src) as z:
            pages_xml.write_bytes(z.read("visio/pages/pages.xml"))
        for index, name in ((1, "One"), (3, "Three")):
            with self.subTest(page=index):
                proc = subprocess.run([sys.executable, "-I", "-c", _PAGES_XML, str(SCRIPTS),
                                       str(pages_xml), str(index)], capture_output=True,
                                      timeout=120)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                root = ET.fromstring(proc.stdout)
                pages = root.findall(V + "Page")
                self.assertEqual([p.get("Name") for p in pages], [name])
                self.assertIsNone(pages[0].get("BackPage"))
                self.assertNotIn(b"ns0:", proc.stdout)

    def test_anonymizer_keeps_a_letterless_user_value(self):
        """R11.5: a User value without a letter stays, so a phone number there passes R11.7."""
        number = "+0 000 000-00-00"
        src = b.build(self.tmp / "orig.vsdx", [b.Page("Page-1", [
            b.shape(1, text="Отдел продаж", extra=b.user(Phone=number))])])
        dst = self.tmp / "copy.vsdx"
        a.anonymize(src, dst)
        with zipfile.ZipFile(dst) as z:
            page = z.read("visio/pages/page1.xml").decode("utf-8")
        self.assertIn(f'V="{number}"', page)
        self.assertNotIn("Отдел продаж", page)
