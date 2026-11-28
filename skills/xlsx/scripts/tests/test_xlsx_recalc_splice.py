"""Unit tests for xlsx_recalc.splice_values — no LibreOffice needed (WI-035).

`xlsx_recalc.py` used to replace the workbook with the file LibreOffice
wrote, which deleted every part LibreOffice does not round-trip (threaded
comments, the person list) and rewrote every other one. It now takes the
values LibreOffice computed on a copy and writes them into the ORIGINAL
package: only `<v>` and the `t` attribute of formula cells change.

These tests drive the splice with hand-built packages standing in for
LibreOffice's copy, so the byte-level contract is checked without soffice.

Run:
    cd skills/xlsx/scripts
    ./.venv/bin/python -m unittest tests.test_xlsx_recalc_splice
"""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent  # skills/xlsx/scripts
sys.path.insert(0, str(SCRIPTS))

from xlsx_recalc import (  # noqa: E402
    RecalcSpliceError,
    SpliceUnsupported,
    splice_values,
)

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
WS_TYPE = RELS + "/worksheet"
SST_TYPE = RELS + "/sharedStrings"

CT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    "</Types>"
)


def build(
    path: Path,
    sheets: list[tuple[str, str, str]],
    *,
    shared: list[str] | None = None,
    extra: dict[str, bytes] | None = None,
    defined_names: str = "",
    prefix: str = "",
) -> Path:
    """Write a minimal .xlsx: sheets = [(name, part file name, <sheetData> inner XML)].

    `prefix` writes the worksheet parts with a namespace prefix (`x:`) to
    exercise prefixed SpreadsheetML.
    """
    sheet_entries, rel_entries = [], []
    for i, (name, part, _) in enumerate(sheets, start=1):
        sheet_entries.append(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>')
        rel_entries.append(
            f'<Relationship Id="rId{i}" Type="{WS_TYPE}" Target="worksheets/{part}"/>'
        )
    if shared is not None:
        rel_entries.append(
            f'<Relationship Id="rIdS" Type="{SST_TYPE}" Target="sharedStrings.xml"/>'
        )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<workbook xmlns="{MAIN}" xmlns:r="{RELS}"><sheets>{"".join(sheet_entries)}</sheets>'
        f"{defined_names}</workbook>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr(
            "_rels/.rels",
            f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="{PKG}">'
            f'<Relationship Id="rId1" Type="{RELS}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        z.writestr("xl/workbook.xml", workbook)
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="{PKG}">'
            f'{"".join(rel_entries)}</Relationships>',
        )
        for _, part, data in sheets:
            if prefix:
                xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    f'<{prefix}worksheet xmlns:{prefix[:-1]}="{MAIN}">'
                    f"<{prefix}sheetData>{data}</{prefix}sheetData></{prefix}worksheet>"
                )
            else:
                xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    f'<worksheet xmlns="{MAIN}"><sheetData>{data}</sheetData></worksheet>'
                )
            z.writestr(f"xl/worksheets/{part}", xml)
        if shared is not None:
            items = "".join(f"<si><t>{s}</t></si>" for s in shared)
            z.writestr(
                "xl/sharedStrings.xml",
                f'<?xml version="1.0" encoding="UTF-8"?>\n<sst xmlns="{MAIN}" '
                f'count="{len(shared)}" uniqueCount="{len(shared)}">{items}</sst>',
            )
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


def sheet_xml(path: Path, part: str = "xl/worksheets/sheet1.xml") -> str:
    with zipfile.ZipFile(path) as z:
        return z.read(part).decode("utf-8")


def members(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


class SpliceCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="recalc-splice-")
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def splice(self, original: Path, computed: Path, name: str = "out.xlsx"):
        out = self.tmp / name
        result = splice_values(original, computed, out)
        return out, result


class TestValuesWritten(SpliceCase):
    def test_numeric_value_written_and_other_parts_identical(self) -> None:
        extra = {"xl/threadedComments/threadedComment1.xml": b"<keep-me/>"}
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml", '<row r="1"><c r="A1"><v>2</v></c><c r="B1" s="3"><f>A1*3</f><v></v></c></row>')],
            extra=extra,
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml", '<row r="1"><c r="A1"><v>2</v></c><c r="B1" s="9" t="n"><f aca="false">A1*3</f><v>6</v></c></row>')],
        )
        out, result = self.splice(orig, comp)
        xml = sheet_xml(out)
        self.assertIn('<c r="B1" s="3"><f>A1*3</f><v>6</v></c>', xml)
        self.assertEqual(result.updated, 1)
        self.assertEqual(result.not_computed, [])
        before, after = members(orig), members(out)
        self.assertEqual(list(before), list(after), "member order changed")
        for name in before:
            if name != "xl/worksheets/sheet1.xml":
                self.assertEqual(before[name], after[name], f"{name} changed")

    def test_string_boolean_error_results(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="A1"><f>"a"&amp;"&lt;b"</f><v></v></c>'
              '<c r="B1"><f>1=1</f><v></v></c><c r="C1"><f>1/0</f><v></v></c></row>')],
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="A1" t="str"><f>"a"&amp;"&lt;b"</f><v>a&lt;b</v></c>'
              '<c r="B1" t="b"><f>1=1</f><v>1</v></c><c r="C1" t="e"><f>1/0</f><v>#DIV/0!</v></c></row>')],
        )
        out, result = self.splice(orig, comp)
        xml = sheet_xml(out)
        self.assertIn('<c r="A1" t="str"><f>"a"&amp;"&lt;b"</f><v>a&lt;b</v></c>', xml)
        self.assertIn('<c r="B1" t="b"><f>1=1</f><v>1</v></c>', xml)
        self.assertIn('<c r="C1" t="e"><f>1/0</f><v>#DIV/0!</v></c>', xml)
        self.assertEqual(result.updated, 3)

    def test_shared_and_inline_string_results_become_str(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml", '<row r="1"><c r="A1"><f>T("x")</f><v></v></c><c r="B1"><f>T("y")</f></c></row>')],
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="A1" t="s"><f>T("x")</f><v>0</v></c>'
              '<c r="B1" t="inlineStr"><f>T("y")</f><is><t>y&amp;z</t></is></c></row>')],
            shared=["x &amp; co"],
        )
        out, _ = self.splice(orig, comp)
        xml = sheet_xml(out)
        self.assertIn('<c r="A1" t="str"><f>T("x")</f><v>x &amp; co</v></c>', xml)
        self.assertIn('<c r="B1" t="str"><f>T("y")</f><v>y&amp;z</v></c>', xml)

    def test_stale_value_replaced_and_t_attribute_dropped(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml", '<row r="1"><c r="A1" t="str" vm="1"><f>1+1</f><v>stale</v></c></row>')],
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml", '<row r="1"><c r="A1"><f>1+1</f><v>2</v></c></row>')],
        )
        out, _ = self.splice(orig, comp)
        self.assertIn('<c r="A1"><f>1+1</f><v>2</v></c>', sheet_xml(out))

    def test_shared_formula_dependents_get_values(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="A1"><v>1</v></c><c r="B1"><f t="shared" ref="B1:B2" si="0">A1*2</f><v></v></c></row>'
              '<row r="2"><c r="A2"><v>5</v></c><c r="B2"><f t="shared" si="0"/><v></v></c></row>')],
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="A1"><v>1</v></c><c r="B1"><f>A1*2</f><v>2</v></c></row>'
              '<row r="2"><c r="A2"><v>5</v></c><c r="B2"><f>A2*2</f><v>10</v></c></row>')],
        )
        out, result = self.splice(orig, comp)
        xml = sheet_xml(out)
        self.assertIn('<c r="B1"><f t="shared" ref="B1:B2" si="0">A1*2</f><v>2</v></c>', xml)
        self.assertIn('<c r="B2"><f t="shared" si="0"/><v>10</v></c>', xml)
        self.assertEqual(result.updated, 2)

    def test_self_closing_formula_cell_and_prefixed_namespace(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml", '<x:row r="1"><x:c r="A1" s="1"><x:f>2+2</x:f></x:c></x:row>')],
            prefix="x:",
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml", '<row r="1"><c r="A1"><f>2+2</f><v>4</v></c></row>')],
        )
        out, _ = self.splice(orig, comp)
        self.assertIn('<x:c r="A1" s="1"><x:f>2+2</x:f><x:v>4</x:v></x:c>', sheet_xml(out))


class TestArrayFormulas(SpliceCase):
    def test_existing_and_missing_array_cells_filled(self) -> None:
        # Master E1 spans E1:E3. E2 exists without a value; E3 and its row are missing.
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml",
              '<row r="1" spans="1:5"><c r="A1"><v>1</v></c><c r="E1"><f t="array" ref="E1:E3">A1:A3*10</f><v></v></c></row>'
              '<row r="2"><c r="A2"><v>2</v></c><c r="E2"/></row>'
              '<row r="4"><c r="A4"><v>9</v></c></row>')],
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="A1"><v>1</v></c><c r="E1"><f t="array" ref="E1:E3">A1:A3*10</f><v>10</v></c></row>'
              '<row r="2"><c r="A2"><v>2</v></c><c r="E2"><v>20</v></c></row>'
              '<row r="3"><c r="E3"><v>0</v></c></row>'
              '<row r="4"><c r="A4"><v>9</v></c></row>')],
        )
        out, _ = self.splice(orig, comp)
        xml = sheet_xml(out)
        self.assertIn('<c r="E1"><f t="array" ref="E1:E3">A1:A3*10</f><v>10</v></c>', xml)
        self.assertIn('<c r="E2"><v>20</v></c>', xml)
        self.assertIn('<row r="3"><c r="E3"><v>0</v></c></row><row r="4">', xml)

    def test_missing_array_cell_inserted_in_column_order(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="B1"><f t="array" ref="B1:B2">A1:A2</f><v></v></c></row>'
              '<row r="2"><c r="A2"><v>7</v></c><c r="D2"><v>8</v></c></row>')],
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="B1"><f t="array" ref="B1:B2">A1:A2</f><v>0</v></c></row>'
              '<row r="2"><c r="A2"><v>7</v></c><c r="B2"><v>7</v></c><c r="D2"><v>8</v></c></row>')],
        )
        out, _ = self.splice(orig, comp)
        self.assertIn(
            '<row r="2"><c r="A2"><v>7</v></c><c r="B2"><v>7</v></c><c r="D2"><v>8</v></c></row>',
            sheet_xml(out),
        )


class TestNotComputed(SpliceCase):
    def test_name_error_keeps_previous_value(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="A1"><f>_xlfn.NEWFUNC(1)</f><v>42</v></c>'
              '<c r="B1"><f>_xlfn.NEWFUNC(2)</f><v></v></c></row>')],
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml",
              '<row r="1"><c r="A1" t="e"><f>_xlfn.NEWFUNC(1)</f><v>#NAME?</v></c>'
              '<c r="B1" t="e"><f>_xlfn.NEWFUNC(2)</f><v>#NAME?</v></c></row>')],
        )
        out, result = self.splice(orig, comp)
        xml = sheet_xml(out)
        self.assertIn('<c r="A1"><f>_xlfn.NEWFUNC(1)</f><v>42</v></c>', xml)
        # No previous value to keep: LibreOffice's error is written and reported.
        self.assertIn('<c r="B1" t="e"><f>_xlfn.NEWFUNC(2)</f><v>#NAME?</v></c>', xml)
        self.assertEqual(result.not_computed, ["S!A1"])

    def test_external_workbook_reference_is_never_overwritten(self) -> None:
        names = '<definedNames><definedName name="Ext">[1]Rates!$B$2</definedName></definedNames>'
        orig = build(
            self.tmp / "o.xlsx",
            [("S", "sheet1.xml",
              "<row r=\"1\"><c r=\"A1\"><f>'[1]Returns Analysis'!$B$2</f><v>0.15</v></c>"
              '<c r="B1"><f>Ext*2</f><v>3</v></c>'
              '<c r="C1"><f>"[1]x!"&amp;"y"</f><v></v></c>'
              '<c r="D1"><f>Table1[[#This Row],[2020]]</f><v></v></c></row>')],
            defined_names=names,
        )
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml",
              "<row r=\"1\"><c r=\"A1\" t=\"e\"><f>'[1]Returns Analysis'!$B$2</f><v>#REF!</v></c>"
              '<c r="B1" t="e"><f>Ext*2</f><v>#REF!</v></c>'
              '<c r="C1" t="str"><f>"[1]x!"&amp;"y"</f><v>[1]x!y</v></c>'
              '<c r="D1"><f>Table1[[#This Row],[2020]]</f><v>5</v></c></row>')],
        )
        out, result = self.splice(orig, comp)
        xml = sheet_xml(out)
        self.assertIn("<c r=\"A1\"><f>'[1]Returns Analysis'!$B$2</f><v>0.15</v></c>", xml)
        self.assertIn('<c r="B1"><f>Ext*2</f><v>3</v></c>', xml)
        # A "[1]…!" inside a string literal and a table column called 2020 are not links.
        self.assertIn('<v>[1]x!y</v>', xml)
        self.assertIn('<c r="D1"><f>Table1[[#This Row],[2020]]</f><v>5</v></c>', xml)
        self.assertEqual(result.not_computed, ["S!A1", "S!B1"])


class TestPackageHandling(SpliceCase):
    def test_unchanged_values_leave_sheet_byte_identical(self) -> None:
        data = '<row r="1"><c r="A1"><f>1+1</f><v>2</v></c><c r="B1"><f>0.1+0.2</f><v>0.30000000000000004</v></c></row>'
        orig = build(self.tmp / "o.xlsx", [("S", "sheet1.xml", data)])
        comp = build(
            self.tmp / "c.xlsx",
            [("S", "sheet1.xml", '<row r="1"><c r="A1"><f>1+1</f><v>2</v></c><c r="B1"><f>0.1+0.2</f><v>0.3</v></c></row>')],
        )
        out, result = self.splice(orig, comp)
        self.assertEqual(result.updated, 0)
        self.assertEqual(members(orig), members(out))

    def test_sheets_matched_by_name_not_part(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("First", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v></v></c></row>'),
             ("Second", "sheet2.xml", '<row r="1"><c r="A1"><f>2</f><v></v></c></row>')],
        )
        # The copy lists the sheets with swapped part names.
        comp = build(
            self.tmp / "c.xlsx",
            [("First", "sheet2.xml", '<row r="1"><c r="A1"><f>1</f><v>1</v></c></row>'),
             ("Second", "sheet1.xml", '<row r="1"><c r="A1"><f>2</f><v>2</v></c></row>')],
        )
        out, _ = self.splice(orig, comp)
        self.assertIn("<v>1</v>", sheet_xml(out, "xl/worksheets/sheet1.xml"))
        self.assertIn("<v>2</v>", sheet_xml(out, "xl/worksheets/sheet2.xml"))

    def test_sheet_missing_from_copy_raises_and_writes_nothing(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("Kept", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v></v></c></row>'),
             ("Dropped", "sheet2.xml", '<row r="1"><c r="A1"><f>2</f><v></v></c></row>')],
        )
        comp = build(self.tmp / "c.xlsx", [("Kept", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v>1</v></c></row>')])
        out = self.tmp / "out.xlsx"
        with self.assertRaises(RecalcSpliceError) as ctx:
            splice_values(orig, comp, out)
        self.assertIn("Dropped", str(ctx.exception))
        self.assertFalse(out.exists())

    def test_in_place_write_is_atomic_on_failure(self) -> None:
        orig = build(
            self.tmp / "o.xlsx",
            [("Kept", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v></v></c></row>'),
             ("Dropped", "sheet2.xml", '<row r="1"><c r="A1"><f>2</f><v></v></c></row>')],
        )
        before = orig.read_bytes()
        comp = build(self.tmp / "c.xlsx", [("Kept", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v>1</v></c></row>')])
        with self.assertRaises(RecalcSpliceError):
            splice_values(orig, comp, orig)
        self.assertEqual(orig.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["c.xlsx", "o.xlsx"])

    def test_doctype_in_sheet_is_unsupported(self) -> None:
        orig = self.tmp / "o.xlsx"
        build(orig, [("S", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v></v></c></row>')])
        raw = members(orig)
        raw["xl/worksheets/sheet1.xml"] = raw["xl/worksheets/sheet1.xml"].replace(
            b"<worksheet", b'<!DOCTYPE worksheet [<!ENTITY e "x">]><worksheet', 1
        )
        with zipfile.ZipFile(orig, "w") as z:
            for name, data in raw.items():
                z.writestr(name, data)
        comp = build(self.tmp / "c.xlsx", [("S", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v>1</v></c></row>')])
        with self.assertRaises(SpliceUnsupported):
            splice_values(orig, comp, self.tmp / "out.xlsx")

    def test_compression_type_of_each_member_kept(self) -> None:
        orig = self.tmp / "o.xlsx"
        build(orig, [("S", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v></v></c></row>')])
        raw = members(orig)
        with zipfile.ZipFile(orig, "w") as z:
            for name, data in raw.items():
                method = zipfile.ZIP_STORED if name.endswith(".rels") else zipfile.ZIP_DEFLATED
                z.writestr(zipfile.ZipInfo(name, (2020, 1, 2, 3, 4, 6)), data, compress_type=method)
        comp = build(self.tmp / "c.xlsx", [("S", "sheet1.xml", '<row r="1"><c r="A1"><f>1</f><v>1</v></c></row>')])
        out, _ = self.splice(orig, comp)
        with zipfile.ZipFile(orig) as a, zipfile.ZipFile(out) as b:
            for x, y in zip(a.infolist(), b.infolist()):
                self.assertEqual((x.filename, x.compress_type, x.date_time),
                                 (y.filename, y.compress_type, y.date_time))


class TestMacroStateDecision(SpliceCase):
    def test_same_state_splices_and_crossing_state_rewrites(self) -> None:
        from xlsx_recalc import _macro_state_differs

        plain = build(self.tmp / "plain.xlsx", [("S", "sheet1.xml", "")])
        self.assertIsNone(_macro_state_differs(plain, self.tmp / "out.xlsx"))
        self.assertIn("macro-enabled format", _macro_state_differs(plain, self.tmp / "out.xlsm"))


def _have_soffice() -> bool:
    try:
        from _soffice import find_soffice

        find_soffice()
        return True
    except Exception:  # noqa: BLE001 — any failure means "not available here"
        return False


@unittest.skipUnless(_have_soffice(), "LibreOffice (soffice) not available")
class TestRecalcWithLibreOffice(SpliceCase):
    """End to end through LibreOffice (measured on 26.2; CI runs 7.3): the WI-035 measurement as a regression test."""

    def _run(self, *args: str) -> None:
        import subprocess

        proc = subprocess.run(
            [sys.executable, *args], cwd=str(SCRIPTS), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=300,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_threaded_comments_chart_and_styles_survive(self) -> None:
        from openpyxl import Workbook, load_workbook
        from openpyxl.formatting.rule import DataBarRule
        from openpyxl.workbook.defined_name import DefinedName
        from openpyxl.worksheet.datavalidation import DataValidation

        from xlsx_recalc import recalc

        wb = Workbook()
        ws = wb.active
        ws.title = "Model"
        ws.append(["Item", "Qty", "Price", "Total"])
        for i in range(2, 7):
            ws.append([f"I{i}", i, 10 * i, f"=B{i}*C{i}"])
        ws["D8"] = "=SUM(D2:D6)"
        ws["E2"] = '=_xlfn.XLOOKUP("I3",A2:A6,D2:D6)'
        ws["F2"] = "=Rate*D8"
        ws["H1"] = 0.2
        wb.defined_names["Rate"] = DefinedName("Rate", attr_text="Model!$H$1")
        dv = DataValidation(type="list", formula1='"A,B,C"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add("G2:G6")
        ws.conditional_formatting.add("D2:D6", DataBarRule(start_type="min", end_type="max", color="638EC6"))
        base = self.tmp / "base.xlsx"
        wb.save(str(base))
        charted = self.tmp / "charted.xlsx"
        src = self.tmp / "src.xlsx"
        self._run("xlsx_add_chart.py", str(base), "--type", "bar", "--data", "D1:D6",
                  "--categories", "A2:A6", "--title", "Totals", "--output", str(charted))
        self._run("xlsx_add_comment.py", str(charted), str(src), "--cell", "D8",
                  "--text", "Check total", "--author", "Reviewer", "--threaded")
        before = members(src)
        self.assertTrue(any(n.startswith("xl/threadedComments") for n in before))

        out = self.tmp / "out.xlsx"
        result = recalc(src, out, timeout=240)
        self.assertIsNone(result.rewritten_because)
        after = members(out)
        self.assertEqual(list(before), list(after))
        changed = [n for n in before if before[n] != after[n]]
        self.assertEqual(changed, ["xl/worksheets/sheet1.xml"])
        values = load_workbook(str(out), data_only=True)["Model"]
        self.assertEqual(
            [values[c].value for c in ("D2", "D3", "D8", "F2")], [40, 90, 900, 180]
        )
        # XLOOKUP exists from LibreOffice 24.8 (26.2 here: 90); the 7.3 build CI
        # installs from ubuntu-22.04 apt has no XLOOKUP and computes #NAME?.
        self.assertIn(values["E2"].value, (90, "#NAME?"))

    def test_function_libreoffice_lacks_keeps_previous_value(self) -> None:
        from openpyxl import Workbook, load_workbook

        from xlsx_recalc import recalc

        wb = Workbook()
        ws = wb.active
        ws.title = "S"
        ws["A1"] = '=_xlfn.REGEXTEST("abc","b")'   # LibreOffice 26.2: #NAME? (measured 2026-11-28)
        ws["A2"] = '=_xlfn.REGEXTEST("abc","z")'
        ws["A3"] = "=1+1"
        fresh = self.tmp / "fresh.xlsx"
        wb.save(str(fresh))
        # A1 was last computed by Excel: it holds TRUE. A2 holds nothing.
        raw = members(fresh)
        sheet = raw["xl/worksheets/sheet1.xml"].decode("utf-8")
        sheet = sheet.replace('<c r="A1">', '<c r="A1" t="b">', 1).replace(
            '<f>_xlfn.REGEXTEST("abc","b")</f><v></v>', '<f>_xlfn.REGEXTEST("abc","b")</f><v>1</v>', 1
        )
        self.assertIn("<v>1</v>", sheet)
        raw["xl/worksheets/sheet1.xml"] = sheet.encode("utf-8")
        src = self.tmp / "src.xlsx"
        with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in raw.items():
                z.writestr(name, data)

        result = recalc(src, src, timeout=240)
        self.assertEqual(result.not_computed, ["S!A1"])
        values = load_workbook(str(src), data_only=True)["S"]
        self.assertIs(values["A1"].value, True)
        self.assertEqual(values["A2"].value, "#NAME?")
        self.assertEqual(values["A3"].value, 2)


if __name__ == "__main__":
    unittest.main()
