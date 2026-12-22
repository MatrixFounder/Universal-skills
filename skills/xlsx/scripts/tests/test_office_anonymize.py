#!/usr/bin/env python3
"""office_anonymize.py on workbooks written and read by openpyxl. The core suite is in the docx skill."""
from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import openpyxl  # noqa: E402
from openpyxl.comments import Comment  # noqa: E402
from openpyxl.worksheet.datavalidation import DataValidation  # noqa: E402
from openpyxl.worksheet.table import Table  # noqa: E402
from openpyxl.workbook.defined_name import DefinedName  # noqa: E402
from office_anonymize import BadReplacement, Dictionary, office, package_findings  # noqa: E402

RULES = Dictionary({"replace": [{"find": "Jane Roe", "replace": "Person 1"}, {"find": "Acme", "replace": "Client A"},
                           {"find": "sheet", "replace": "list"}, {"find": "sum", "replace": "total"}]})


def saved(book):
    raw = io.BytesIO()
    book.save(raw)
    return raw.getvalue()


class Workbooks(unittest.TestCase):
    def test_workbook_still_opens_and_refers_to_the_same_cells(self):
        book = openpyxl.Workbook()
        plan = book.active
        plan.title = "Acme"
        plan.append(["Acme sum", "Number"])
        plan.append(["Jane Roe", 20])
        plan["A2"].comment = Comment("Ask Jane Roe", "Jane Roe")
        plan.add_table(Table(displayName="AcmeTable", ref="A1:B2"))
        plan["D1"].number_format = '0 "Acme"'
        check = DataValidation(type="list", formula1='"Acme,Other"', prompt="Acme only")
        plan.add_data_validation(check)
        check.add("C1")
        other = book.create_sheet("Sheet two")
        other["A1"] = '=SUM(Acme!B2)&"Acme"&Acme_range'
        other["A2"] = "=SUM(AcmeTable[Number])"
        other["A3"].hyperlink = "https://acme.test/?q=Acme"
        book.defined_names["Acme_range"] = DefinedName("Acme_range", attr_text="Acme!$A$1")
        raw = saved(book)
        self.assertIn("author", {h["kind"] for h in package_findings(raw, Dictionary())})

        new, _ = office(raw, RULES)
        # The words "sheet" and "sum" are left where Excel needs them. No name is left.
        hits = package_findings(new, RULES)
        self.assertEqual({h["kind"] for h in hits}, {"dictionary?"})
        self.assertNotRegex(str(hits), "Jane|Roe|Acme")
        result = openpyxl.load_workbook(io.BytesIO(new))
        self.assertEqual(result.sheetnames, ["Client A", "list two"])
        plan, other = result.worksheets
        self.assertEqual([c.value for c in plan[1]][:2] + [plan["A2"].value, plan["B2"].value],
                         ["Client A total", "Number", "Person 1", 20])
        self.assertEqual((plan["A2"].comment.author, plan["A2"].comment.text), ("Person 1", "Ask Person 1"))
        self.assertEqual(list(plan.tables), ["Client_ATable"])
        self.assertEqual(plan.tables["Client_ATable"].tableColumns[0].name, "Client A total")
        self.assertEqual(plan["D1"].number_format, '0 "Client A"')
        rule = plan.data_validations.dataValidation[0]
        self.assertEqual((rule.formula1, rule.prompt), ('"Client A,Other"', "Client A only"))
        self.assertEqual(other["A1"].value, "=SUM('Client A'!B2)&\"Client A\"&Client_A_range")
        self.assertEqual(other["A2"].value, "=SUM(Client_ATable[Number])")
        self.assertEqual(result.defined_names["Client_A_range"].attr_text, "'Client A'!$A$1")

    def test_names_that_excel_writes_with_escapes(self):
        book = openpyxl.Workbook()
        plan = book.active
        plan.title = "Plan"
        plan.oddHeader.left.text, plan.oddHeader.center.text = "Acme", "Jane Roe"
        plan.oddFooter.right.text = "Page &P"
        book.create_sheet("O'Brien")["A1"] = 5
        plan["A1"] = "='O''Brien'!A1*2"
        plan["A2"].hyperlink = "https://portal.test/Jane%20Roe/plan.xlsx"
        plan["A3"] = "Jane\nRoe"
        words = Dictionary({"replace": [{"find": a, "replace": b, "word": True} for a, b in (
            ("Jane Roe", "Person 1"), ("Acme", "R&D"), ("O'Brien", "Person 2"))]})
        new, _ = office(saved(book), words)
        self.assertEqual(package_findings(new, words), [])
        result = openpyxl.load_workbook(io.BytesIO(new))
        plan = result.worksheets[0]
        self.assertEqual(result.sheetnames, ["Plan", "Person 2"])
        self.assertEqual((plan.oddHeader.left.text, plan.oddHeader.center.text, plan.oddFooter.right.text), ("R&&D", "Person 1", "Page &P"))
        self.assertEqual((plan["A1"].value, plan["A3"].value), ("='Person 2'!A1*2", "Person 1"))
        self.assertEqual(plan["A2"].hyperlink.target, "https://portal.test/Person%201/plan.xlsx")

    def test_two_columns_cannot_get_one_name(self):
        book = openpyxl.Workbook()
        book.active.append(["Jane Roe", "J. Roe"])
        book.active.append([1, 2])
        book.active.add_table(Table(displayName="Hours", ref="A1:B2"))
        pair = Dictionary({"replace": [{"find": "Jane Roe", "replace": "Person 1"}, {"find": "J. Roe", "replace": "Person 1"}]})
        with self.assertRaisesRegex(BadReplacement, "columns of a table"):
            office(saved(book), pair)


if __name__ == "__main__":
    unittest.main()
