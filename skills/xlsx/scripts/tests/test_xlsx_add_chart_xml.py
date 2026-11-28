"""Chart XML written by xlsx_add_chart.py states what Excel would otherwise default (WI-039).

openpyxl 3.1 writes no `<c:delete val="0"/>` on the axes, no
`<c:roundedCorners val="0"/>` and no `<c:overlay val="0"/>` on the legend
and the title. Excel then hides the axes, rounds the frame and may draw
the legend or title over the plot. The LibreOffice preview shows none of
this, so the XML itself is asserted here.

Run:
    cd skills/xlsx/scripts
    ./.venv/bin/python -m unittest tests.test_xlsx_add_chart_xml
"""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
sys.path.insert(0, str(SCRIPTS))

from openpyxl import Workbook  # noqa: E402

from xlsx_add_chart import add_chart  # noqa: E402


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(element, name):
    return next((c for c in element if _local(c.tag) == name), None)


def _val(element, name):
    found = _child(element, name) if element is not None else None
    return None if found is None else found.get("val")


class TestChartXml(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="add-chart-xml-")
        self.tmp = Path(self._tmp.name)
        wb = Workbook()
        ws = wb.active
        ws.append(["Month", "Sales"])
        for i, v in enumerate([10, 20, 15, 30], start=1):
            ws.append([f"M{i}", v])
        self.src = self.tmp / "in.xlsx"
        wb.save(str(self.src))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _chart(self, chart_type: str, title: str | None = "Sales"):
        out = self.tmp / f"{chart_type}.xlsx"
        add_chart(
            self.src, out, chart_type=chart_type, data_range="B1:B5",
            categories_range="A2:A5", title=title, sheet_name=None, anchor=None,
        )
        with zipfile.ZipFile(out) as z:
            return ET.fromstring(z.read("xl/charts/chart1.xml"))

    def _plot_chart(self, root):
        chart = _child(root, "chart")
        return chart, _child(chart, "plotArea")

    def test_frame_legend_and_title_explicit_for_every_type(self) -> None:
        for chart_type in ("bar", "line", "pie"):
            with self.subTest(chart_type):
                root = self._chart(chart_type)
                self.assertEqual(_val(root, "roundedCorners"), "0")
                chart, _ = self._plot_chart(root)
                self.assertEqual(_val(_child(chart, "legend"), "overlay"), "0")
                self.assertEqual(_val(_child(chart, "title"), "overlay"), "0")

    def test_axes_not_deleted_on_bar_and_line(self) -> None:
        for chart_type in ("bar", "line"):
            with self.subTest(chart_type):
                _, plot = self._plot_chart(self._chart(chart_type))
                axes = [c for c in plot if _local(c.tag) in ("catAx", "valAx", "dateAx")]
                self.assertEqual(len(axes), 2)
                for axis in axes:
                    self.assertEqual(_val(axis, "delete"), "0", _local(axis.tag))

    def test_pie_has_no_axes(self) -> None:
        _, plot = self._plot_chart(self._chart("pie"))
        self.assertFalse([c for c in plot if _local(c.tag) in ("catAx", "valAx")])

    def test_no_title_means_no_title_element(self) -> None:
        chart, _ = self._plot_chart(self._chart("bar", title=None))
        self.assertIsNone(_child(chart, "title"))


if __name__ == "__main__":
    unittest.main()
