#!/usr/bin/env python3
"""office_anonymize.py: the core on synthetic packages of every format, and the command line on real .docx files.

The script is replicated to xlsx and pptx; their suites open its results with openpyxl and python-pptx.
All names are invented.
"""
from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import docx  # noqa: E402
from office_anonymize import (  # noqa: E402
    MAX_DEPTH, BadReplacement, Dictionary, UnreadablePackage, office, package_findings, unseen)

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
GUID = "f1b61845-55c4-48e0-baa0-d3d20ea03942"
RULES = Dictionary({"replace": [
    {"find": "jane.roe@acme.test", "replace": "person1@example.com"},
    {"find": "Jane Roe", "replace": "Person 1", "word": True},
    {"find": "Roe", "replace": "Person 1", "word": True},
    {"regex": "acme", "replace": "Company", "ignore_case": True, "case": "preserve"},
]})


def package(parts):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        for name, value in parts.items():
            z.writestr(name, value)
    return raw.getvalue()


def part(raw, name):
    return zipfile.ZipFile(io.BytesIO(raw)).read(name).decode("utf-8")


def rules(*pairs):
    return Dictionary({"replace": [{"find": a, "replace": b} for a, b in pairs]})


def body(*paragraphs):
    return f"<w:document {W}><w:body>" + "".join(f"<w:p>{p}</w:p>" for p in paragraphs) + "</w:body></w:document>"


def run(text):
    return f"<w:r><w:t>{text}</w:t></w:r>"


def lines(xml):
    root = ET.fromstring(xml)
    return ["".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")) for p in root.iter() if p.tag.endswith("}p")]


def kinds(raw, dictionary=Dictionary()):
    return {hit["kind"] for hit in package_findings(raw, dictionary)}


class Core(unittest.TestCase):
    def clean(self, raw, dictionary):
        """Anonymize, then check that nothing is left and that a second run changes nothing."""
        new, _ = office(raw, dictionary)
        self.assertEqual(package_findings(new, dictionary), [])
        self.assertEqual(office(new, dictionary), (new, {}))
        return new

    def test_metadata_needs_no_dictionary(self):
        printer = r"\\print-server\floor-2".encode("utf-16-le").ljust(64, b"\0")
        raw = package({
            "docProps/core.xml": '<c:coreProperties xmlns:c="c" xmlns:d="d"><d:title>Plan</d:title>'
                                 '<d:creator xml:lang="en">Jane</d:creator><c:lastModifiedBy>jr</c:lastModifiedBy></c:coreProperties>',
            "docProps/app.xml": r"<Properties><Template>C:\Users\jroe\Plan.dotx</Template><Company>Acme</Company>"
                                "<Manager>John</Manager></Properties>",
            "docProps/custom.xml": '<Properties><property pid="2" name="MSIP_Label_1_SiteId"><v>tenant</v></property>'
                                   f'<property pid="3" name="_dlc_DocIdItemGuid"><lpwstr>{GUID}</lpwstr></property>'
                                   '<property pid="4" name="Keep"><v>yes</v></property></Properties>',
            "word/people.xml": f'<w15:people xmlns:w15="w"><w15:presenceInfo w15:userId="S::a@example.com::{GUID}"/></w15:people>',
            "word/_rels/settings.xml.rels": '<Relationships><Relationship Id="r1" TargetMode="External" '
                                            'Target="file:///C:/Users/jroe/Normal.dotm"/></Relationships>',
            "word/printerSettings1.bin": printer + b"driver data",
            "xl/workbook.xml": '<workbook><mc:AlternateContent xmlns:mc="m"><mc:Choice><x:absPath xmlns:x="x" url="C:\\jroe"/>'
                               "</mc:Choice></mc:AlternateContent><sheets/></workbook>",
        })
        self.assertEqual(kinds(raw), {"properties", "SharePoint ID", "account ID", "user path", "printer path"})
        new = self.clean(raw, Dictionary())
        with zipfile.ZipFile(io.BytesIO(new)) as z:
            everything = b"\n".join(z.read(n) for n in z.namelist())
            self.assertTrue(z.read("word/printerSettings1.bin").endswith(b"driver data"))
            self.assertEqual(len(z.read("word/printerSettings1.bin")), len(printer) + 11)
        for secret in ("Jane", "jroe", "jr<", "Acme", "John", "tenant", GUID, "absPath"):
            self.assertNotIn(secret.encode(), everything)
        self.assertIn(b"<d:title>Plan</d:title>", everything)
        self.assertIn(b'name="Keep"', everything)

    def test_text_divided_by_runs_changes_breaks_and_spaces(self):
        deleted = '<w:del w:id="1"><w:r><w:delText>-and-</w:delText></w:r></w:del>'
        raw = package({"word/document.xml": body(
            run("By Jane") + run(" Roe, ac") + run("me.test"), run("Jane ") + deleted + run("Roe"),
            run("Jane") + "<w:r><w:br/></w:r>" + run("Roe"), run("Jane\u00a0Roe"), run("Jane") + run(" Roe and") + run(" co"),
            run("Roebuck, Monroe"))})
        new = part(self.clean(raw, RULES), "word/document.xml")
        self.assertEqual(lines(new), ["By Person 1, company.test", "Person 1", "Person 1", "Person 1", "Person 1 and co",
                                      "Roebuck, Monroe"])
        # The end of a name was cut off, so the next word now starts with a space that Word must keep.
        self.assertIn('<w:t xml:space="preserve"> and</w:t>', new)

    def test_markup_is_not_text(self):
        words = rules(*((w, "Team 1") for w in ("body", "center", "sheet", "sum", "p", "author", "rId1")))
        xml = body('<w:pPr><w:pStyle w:val="Acme"/><w:jc w:val="center"/></w:pPr>' + run("Body")
                   + '<w:r><w:instrText xml:space="preserve"> AUTHOR "sum" \\* MERGEFORMAT </w:instrText></w:r>')
        new = part(office(package({"word/document.xml": xml}), words)[0], "word/document.xml")
        self.assertEqual(new, xml.replace(">Body<", ">Team 1<").replace('"sum"', '"Team 1"'))
        rels = ('<Relationships><Relationship Id="rId1" Type="http://acme/type" Target="acme.xml"/><Relationship Id="rId2" '
                'Type="http://acme/type" Target="https://acme.test/%41cme" TargetMode="External"/></Relationships>')
        new = part(office(package({"word/_rels/document.xml.rels": rels}), RULES)[0], "word/_rels/document.xml.rels")
        self.assertEqual(new, rels.replace("https://acme.test/%41cme", "https://company.test/Company"))

    def test_special_characters(self):
        pair = rules(('Roe & "Sons"', 'R&D <"1">'))
        raw = package({"word/document.xml": body('<w:hyperlink w:tooltip="Roe &amp; &quot;Sons&quot;">'
                                                 + run('Roe &#38; "Sons"') + "</w:hyperlink>")})
        root = ET.fromstring(part(self.clean(raw, pair), "word/document.xml"))
        self.assertEqual("".join(root.itertext()), 'R&D <"1">')
        self.assertIn('R&D <"1">', [v for e in root.iter() for v in e.attrib.values()])

    def test_authors_wherever_the_program_puts_them(self):
        parts = {
            "word/comments.xml": f'<w:comments {W}><w:comment w:author="Jane Roe" w:initials="JR"/></w:comments>',
            "ppt/commentAuthors.xml": '<p:cmAuthorLst xmlns:p="p"><p:cmAuthor name="Jane Roe" initials="JR"/></p:cmAuthorLst>',
            "ppt/authors.xml": '<a:authorLst xmlns:a="a"><a:author name="Jane Roe" initials="JR"/></a:authorLst>',
            "xl/persons/person.xml": '<personList><person displayName="Jane Roe" id="{1}"/></personList>',
            "xl/comments/comment1.xml": "<comments><authors><author>Jane Roe</author></authors></comments>"}
        raw = package(parts)
        self.assertEqual([h["part"] for h in package_findings(raw, Dictionary()) if h["kind"] == "author"], list(parts))
        new = self.clean(raw, RULES)
        for name in parts:
            self.assertIn("Person 1", part(new, name))
            self.assertNotIn("JR", part(new, name))

    def test_workbook_names_follow_their_use(self):
        def book(*sheets):
            return package({
                "xl/workbook.xml": "<workbook><sheets>" + "".join(f'<sheet name="{s}"/>' for s in sheets) + "</sheets><definedNames>"
                                   "<definedName name=\"Roe_plan\">'Roe plan'!$A$1</definedName></definedNames></workbook>",
                "xl/worksheets/sheet1.xml": '<worksheet><c r="A1" t="str"><f>Roe!A1&amp;SUM(Roe_plan)&amp;"Roe"</f><v>Roe</v></c>'
                                            '<hyperlink ref="A1" location="Roe!A1"/></worksheet>'})
        pair = rules(("Roe", "Person 1"), ("Doe", "Person 1"))
        new = self.clean(book("Roe", "Roe plan"), pair)
        self.assertIn('<sheet name="Person 1"/><sheet name="Person 1 plan"/>', part(new, "xl/workbook.xml"))
        self.assertIn("<definedName name=\"Person_1_plan\">'Person 1 plan'!$A$1<", part(new, "xl/workbook.xml"))
        self.assertIn("<f>'Person 1'!A1&amp;SUM(Person_1_plan)&amp;\"Person 1\"</f><v>Person 1</v>",
                      part(new, "xl/worksheets/sheet1.xml"))
        self.assertIn("location=\"'Person 1'!A1\"", part(new, "xl/worksheets/sheet1.xml"))
        for sheets in (("Roe", "Doe"), ("Roe and a long name of a sheet",)):
            with self.subTest(sheets=sheets), self.assertRaises(BadReplacement) as error:
                office(book(*sheets), pair)
            self.assertNotIn("Roe", str(error.exception))

    def test_numbers_and_internal_names_are_reported_not_broken(self):
        sheet = '<worksheet><sheetPr codeName="Acme"/><c r="A1"><v>4512</v></c><c r="A2" t="s"><v>45</v></c></worksheet>'
        raw = package({"xl/worksheets/sheet1.xml": sheet})
        for pair in (("4512", "client"), ("Acme", "Company")):
            with self.subTest(pair=pair):
                self.assertEqual(office(raw, rules(pair)), (raw, {}))
                self.assertEqual(kinds(raw, rules(pair)), {"dictionary?"})

    def test_attachments_and_packed_drawings(self):
        shape = package({"drs/downrev.xml": '<a:cNvPr xmlns:a="a" name="Jane Roe"/>'})
        book = package({"xl/sharedStrings.xml": "<sst><si><t>Jane Roe</t></si></sst>"})
        raw = package({"word/embeddings/book.xlsx": book, "word/embeddings/oleObject1.bin": book, "word/document.xml":
                       f'<w:document {W} xmlns:o="o"><w:rect o:gfxdata="{base64.b64encode(shape).decode()}"/></w:document>'})
        self.assertTrue({"word/embeddings/book.xlsx!xl/sharedStrings.xml", "word/embeddings/oleObject1.bin!xl/sharedStrings.xml",
                         "word/document.xml!drs/downrev.xml"} <= {h["part"] for h in package_findings(raw, RULES)})
        self.clean(raw, RULES)

    def test_preview_is_removed_and_the_rest_is_counted(self):
        relation = '<Relationship Id="r{}" Type="http://schemas.openxmlformats.org/{}" Target="{}"/>'
        raw = package({
            "[Content_Types].xml": '<Types><Override PartName="/docProps/thumbnail.jpeg"/><Default Extension="jpeg"/></Types>',
            "_rels/.rels": "<Relationships>" + relation.format(1, "officeDocument", "word/document.xml")
                           + relation.format(2, "package/2006/relationships/metadata/thumbnail", "docProps/thumbnail.jpeg")
                           + "</Relationships>",
            "docProps/thumbnail.jpeg": b"\xff\xd8\xff", "word/media/image1.png": b"\x89PNG", "word/media/image2.svg": b"<svg/>",
            "word/vbaProject.bin": b"1", "word/embeddings/oleObject1.bin": b"\xd0\xcf\x11\xe0", "word/fonts/font1.odttf": b"1"})
        self.assertEqual(kinds(raw), {"thumbnail"})
        new = self.clean(raw, Dictionary())
        self.assertNotIn("thumbnail", part(new, "_rels/.rels") + part(new, "[Content_Types].xml"))
        self.assertNotIn("docProps/thumbnail.jpeg", zipfile.ZipFile(io.BytesIO(new)).namelist())
        self.assertEqual(unseen(new), {"picture": 2, "macros": 1, "embedded object": 1})

    def test_what_cannot_be_read_is_never_clean(self):
        deep = package({"word/document.xml": body(run("x"))})
        for _ in range(MAX_DEPTH):
            deep = package({"a.xlsx": deep})
        values = {"damaged": b"PKbroken", "binary workbook": package({"xl/workbook.bin": b"1"}),
                  "OpenDocument": package({"META-INF/manifest.xml": "<m/>"}), "too deep": package({"a.xlsx": deep}),
                  "locked attachment": package({"word/embeddings/a.xlsx": b"\xd0\xcf\x11\xe0"}),
                  "entities": package({"word/document.xml": '<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>'}),
                  "malformed": package({"word/document.xml": "<a><b></a>"}),
                  "encoding": package({"word/document.xml": b'<?xml version="1.0"?><a>\xff</a>'})}
        for name, raw in values.items():
            with self.subTest(name=name):
                self.assertEqual(kinds(raw), {"unreadable"})
                with self.assertRaises(UnreadablePackage):
                    office(raw, Dictionary())
        utf16 = '<?xml version="1.0" encoding="UTF-16"?><a>Jane Roe</a>'.encode("utf-16")
        new, _ = office(package({"customXml/item1.xml": utf16}), RULES)
        self.assertIn("<a>Person 1</a>", zipfile.ZipFile(io.BytesIO(new)).read("customXml/item1.xml").decode("utf-16"))

    def test_names_written_with_escapes(self):
        pairs = rules(("Jane Roe", "Person 1"), ("O'Brien", "Person 2"), ("Roe & Sons", "2B"), ("Ромашка", "Company"))
        rel = '<Relationships><Relationship Id="r1" TargetMode="{}" Target="{}"/></Relationships>'
        cases = {
            "word/_rels/document.xml.rels": (
                rel.format("External", "https://x.test/100%25/Jane%20Roe/%D0%A0%D0%BE%D0%BC%D0%B0%D1%88%D0%BA%D0%B0?q=Jane+Roe&amp;n=1+2"),
                rel.format("External", "https://x.test/100%25/Person%201/Company?q=Jane+Roe&amp;n=1+2")),
            "xl/drawings/_rels/drawing1.xml.rels": (rel.format("Internal", "#'Jane Roe'!A1"), rel.format("Internal", "#'Person 1'!A1")),
            "xl/tables/table1.xml": ('<table><tableColumn name="Jane_x000a_Roe"/><tableColumn name="a_x000a_b"/></table>',
                                     '<table><tableColumn name="Person 1"/><tableColumn name="a_x000a_b"/></table>'),
            "xl/worksheets/sheet1.xml": (
                "<worksheet><f>'O''Brien'!A1+T[O''Brien]&amp;\"a \"\"b\"\"\"</f><oddHeader>&amp;LJane Roe&amp;R&amp;\"Arial,Bold\"&amp;10Roe &amp;&amp; Sons &amp;P"
                "</oddHeader></worksheet>",
                "<worksheet><f>'Person 2'!A1+T[Person 2]&amp;\"a \"\"b\"\"\"</f><oddHeader>&amp;LPerson 1&amp;R&amp;\"Arial,Bold\"&amp;10 2B &amp;P"
                "</oddHeader></worksheet>"),
            "word/document.xml": (body(run("Ja\u00adne Roe, cafe\u0301")), body(run("Person 1, cafe\u0301")))}
        for name, (old, expected) in cases.items():
            with self.subTest(name=name):
                raw = package({name: old})
                self.assertIn("dictionary", kinds(raw, pairs))
                new, _ = office(raw, pairs)
                self.assertEqual(part(new, name), expected)
        plus = package({"word/_rels/document.xml.rels": rel.format("External", "https://x.test/?q=Jane+Roe&amp;n=1+2")})
        self.assertIn("?q=Person%201&amp;n=1+2", part(self.clean(plus, pairs), "word/_rels/document.xml.rels"))

    def test_words_that_cannot_be_replaced_are_named(self):
        query = package({"Formulas/Section1.m": 'File.Contents("C:\\Users\\jroe\\Acme.xlsx")'})
        blob = base64.b64encode(bytes(4) + len(query).to_bytes(4, "little") + query + bytes(4)).decode()
        only = Dictionary({"replace": [{"find": "Acme", "replace": "Company", "word": True}]})
        cases = {
            "xl/slicerCaches/slicerCache1.xml": '<slicerCacheDefinition name="Slicer_Acme"/>',
            "customUI/customUI.xml": '<customUI><button onAction="Acme.Run"/></customUI>',
            "customXml/item1.xml": '<a xmlns="http://acme.test/x"/>',
            "word/fontTable.xml": f'<w:fonts {W}><w:font w:name="Acme Sans"/></w:fonts>',
            "word/document.xml": f"<w:document {W}><w:p><?note Acme?></w:p></w:document>"}
        for name, xml in cases.items():
            with self.subTest(name=name):
                raw = package({name: xml})
                self.assertEqual(office(raw, only)[0], raw)
                hits = package_findings(raw, only)
                self.assertEqual([(h["kind"], h["part"]) for h in hits], [("dictionary?", name)])
                allowed = Dictionary({"allow": [hits[0]["value"]], "replace": [{"find": "Acme", "replace": "Company", "word": True}]})
                self.assertEqual(package_findings(raw, allowed), [])
        raw = package({"customXml/item1.xml": f"<DataMashup>{blob}</DataMashup>"})
        self.assertEqual(office(raw, only)[0], raw)
        self.assertEqual({(h["kind"], h["part"]) for h in package_findings(raw, only)},
                         {(kind, "customXml/item1.xml!Formulas/Section1.m") for kind in ("dictionary", "user path")})
        self.assertEqual(unseen(raw), {"Power Query": 1})

    def test_people_and_places_in_metadata(self):
        prop = '<property name="{}"><vt:lpwstr>{}</vt:lpwstr></property>'
        path = "C:\\Users\\jroe\\a"
        raw = package({
            "docMetadata/LabelInfo.xml": f'<c:labelList xmlns:c="c"><c:label id="{{{GUID}}}" siteId="{{{GUID}}}"/></c:labelList>',
            "docProps/custom.xml": "<Properties>" + prop.format("SharedWithUsers", "14;#Jane Roe") + prop.format("_dlc_DocId", "ACME-1")
                                   + prop.format("display_urn:schemas-microsoft-com:office:office#Editor", "Jane Roe") + "</Properties>",
            "customXml/item1.xml": "<p><_dlc_DocIdUrl><Url>https://acme.test/x</Url></_dlc_DocIdUrl><UserInfo><DisplayName>Jane Roe"
                                   "</DisplayName></UserInfo><Product><DisplayName>Blue bicycle</DisplayName></Product></p>",
            "word/people.xml": f'<w:people {W}><w:presenceInfo w:userId="S-1-5-21-1111-2222-3333-1001"/></w:people>',
            "word/document.xml": body(f'<w:docPr descr="{path}"/><w:r><w:instrText> LINK Excel.Sheet.12 "{path}"</w:instrText></w:r>'
                                      + run("GET /users/42/orders")),
            "xl/externalLinks/_rels/externalLink1.xml.rels": '<Relationships><Relationship Id="r" TargetMode="External" '
                                                             'Target="../../Users/jroe/a.xlsx"/></Relationships>'})
        self.assertEqual(kinds(raw), {"properties", "account ID", "user path"})
        new = self.clean(raw, Dictionary())
        with zipfile.ZipFile(io.BytesIO(new)) as z:
            text = "".join(z.read(n).decode("utf-8") for n in z.namelist())
        for word in ("Roe", "jroe", "ACME", "acme", GUID, "1111"):
            self.assertNotIn(word, text)
        self.assertIn("GET /users/42/orders", text)
        self.assertIn("<DisplayName>Blue bicycle</DisplayName>", text)

    def test_both_readings_of_tracked_changes_stay_complete(self):
        dictionary = Dictionary({"replace": [{"find": a, "replace": b, "word": True} for a, b in (
            ("Jane Roe", "Person 1"), ("Janet Roe", "Person 2"), ("Acme", "Company"))]})
        deleted, inserted = "<w:del><w:r><w:delText>{}</w:delText></w:r></w:del>", "<w:{0}><w:r><w:t>{1}</w:t></w:r></w:{0}>"
        for runs, after, before in (
                (run("By ") + deleted.format("Jane ") + run("Roe at Acme"), "By Person 1 at Company", "By Person 1 at Company"),
                (run("By ") + deleted.format("Jane ") + inserted.format("ins", "Janet ") + run("Roe, Acme"),
                 "By Person 2, Company", "By Person 1, Company"),
                (run("Jane ") + inserted.format("ins", "Q. ") + run("Roe"), "Person 1Q. ", "Person 1"),
                (run("Jane ") + inserted.format("moveFrom", "Q. ") + run("Roe"), "Person 1", "Person 1Q. "),
                (inserted.format("moveTo", "Acme") + inserted.format("moveFrom", "Acme"), "Company", "Company")):
            with self.subTest(runs=runs):
                new = part(self.clean(package({"word/document.xml": body(runs)}), dictionary), "word/document.xml")
                p = ET.fromstring(new)[0][0]
                got = tuple("".join("".join(r.itertext()) for r in p if r.tag.rpartition("}")[2] not in hidden)
                            for hidden in (("del", "moveFrom"), ("ins", "moveTo")))
                self.assertEqual(got, (after, before))

    def test_fonts_and_built_in_styles_are_not_names(self):
        words = Dictionary({"replace": [{"find": w, "replace": "Person 1", "word": True} for w in ("Roman", "Strong", "Title")]})
        raw = package({"word/styles.xml": f'<w:styles {W}><w:rFonts w:ascii="Times New Roman"/><w:style w:styleId="Strong"><w:name w:val="Strong"/>'
                                          '</w:style><w:pStyle w:val="TitleChar"/></w:styles>',
                       "xl/styles.xml": '<styleSheet><font><name val="Times New Roman"/></font></styleSheet>'})
        self.assertEqual(self.clean(raw, words), raw)

    def test_formulas_with_pseudonyms_that_look_like_addresses(self):
        parts = {"xl/workbook.xml": '<workbook><sheet name="Acme"/><sheet name="Globex"/><definedName name="Acme">Acme!$A$1</definedName></workbook>',
                 "xl/worksheets/sheet1.xml": '<worksheet><f>Acme+[1]Acme!A1+SUM(Acme:Globex!A1)+INDIRECT("Acme!A1")+T[@Acme]+T[#Data]+AcmeRate(1)</f></worksheet>'}
        for name, expected in (("Org1", "_Org1+'[1]Org1'!A1+SUM('Org1:B 2'!A1)+INDIRECT(\"'Org1'!A1\")+T[@Org1]+T[#Data]+Org1Rate(1)"),
                               ("3M", "_3M+'[1]3M'!A1+SUM('3M:B 2'!A1)+INDIRECT(\"'3M'!A1\")+T[@3M]+T[#Data]+_3MRate(1)"),
                               ("O'N #1", "O_N__1+'[1]O''N #1'!A1+SUM('O''N #1:B 2'!A1)+INDIRECT(\"'O''N #1'!A1\")+T[@O''N '#1]+T[#Data]+O_N__1Rate(1)")):
            with self.subTest(name=name):
                new = self.clean(package(parts), rules(("Acme", name), ("Globex", "B 2")))
                self.assertEqual(ET.fromstring(part(new, "xl/worksheets/sheet1.xml"))[0].text, expected)
                self.assertIn(f'<definedName name="{expected.partition("+")[0]}">', part(new, "xl/workbook.xml"))

    def test_field_codes_keep_their_syntax(self):
        pairs = rules(("Orion", "Vega"), ("Acme", 'Orion "X"'), ("merge", "no"))
        for old, expected in ((' HYPERLINK \\l "Acme_terms" ', ' HYPERLINK \\l "Orion__X__terms" '),
                              (" MERGEFIELD Acme \\* MERGEFORMAT ", ' MERGEFIELD "Orion \\"X\\"" \\* MERGEFORMAT '),
                              (' HYPERLINK "https://acme.test/a" ', ' HYPERLINK "https://Orion%20%22X%22.test/a" '),
                              (" REF Acme_1 \\h ", " REF Orion__X__1 \\h ")):
            with self.subTest(old=old):
                raw = package({"word/document.xml": body(f"<w:r><w:instrText>{old}</w:instrText></w:r>")})
                self.assertEqual("".join(ET.fromstring(part(office(raw, pairs)[0], "word/document.xml")).itertext()), expected)

    def test_expressions_that_look_around(self):
        for regex in (r"(?<!\S)Acme(?!\S)", r"^Acme$", r"Acme\Z", r"(?<!.)Acme"):
            with self.subTest(regex=regex):
                raw = package({"xl/sharedStrings.xml": "<sst><si><t>a</t></si><si><t>Acme</t></si><si><t>b</t></si></sst>"})
                new = self.clean(raw, Dictionary({"replace": [{"regex": regex, "replace": "Company"}]}))
                self.assertIn("<t>Company</t>", part(new, "xl/sharedStrings.xml"))

    def test_longer_names_come_first_in_links_too(self):
        dictionary = Dictionary({"replace": [{"find": a, "replace": b, "word": True} for a, b in (
            ("Jane Roe", "Person 1"), ("Roe", "Person 2"), ("Jane", "Person 3"), ("Acme", "Company 1"), ("Ромашка", "Компания 1"))]})
        rel = '<Relationships><Relationship Id="r" TargetMode="External" Target="{}"/></Relationships>'
        for old, expected in (("https://x.test/find?q=Jane+Roe&amp;n=1+2", "https://x.test/find?q=Person%201&amp;n=1+2"),
                              ("file:///C:\\Docs\\Jane Roe\\plan.docx", "file:///C:\\Docs\\Person%201\\plan.docx"),
                              ("https://x.test/Jane%20Roe/Acme/Roe", "https://x.test/Person%201/Company%201/Person%202")):
            with self.subTest(old=old):
                new = self.clean(package({"word/_rels/document.xml.rels": rel.format(old)}), dictionary)
                self.assertEqual(part(new, "word/_rels/document.xml.rels"), rel.format(expected))
        # A per cent sign or a plus does not make a text a link.
        for old, expected in (("Jane Roe(50%)", "Person 1(50%)"), ("Доля:Ромашка-50%", "Доля:Компания 1-50%"), ("ok?Acme+Jane", "ok?Company 1+Person 3")):
            self.assertEqual(dictionary.text(old), expected)

    def test_two_reviewers_and_two_codes_in_one_field(self):
        raw = package({"word/document.xml": body(
            "<w:ins><w:del><w:r><w:delText>Jane Roe</w:delText></w:r></w:del></w:ins><w:del><w:r><w:delInstrText> HYPERLINK "
            '"https://acme.test/a" </w:delInstrText></w:r></w:del><w:ins><w:r><w:instrText> HYPERLINK "https://acme.test/b" </w:instrText></w:r></w:ins>')})
        new = part(self.clean(raw, RULES), "word/document.xml")
        self.assertEqual(list(ET.fromstring(new).itertext()),
                         ["Person 1", ' HYPERLINK "https://company.test/a" ', ' HYPERLINK "https://company.test/b" '])

    def test_a_rule_typed_with_composed_or_divided_letters(self):
        for form in ("NFC", "NFD"):
            for text in ("NFC", "NFD"):
                dictionary = rules((unicodedata.normalize(form, "Юрий Ёлкин"), "Person 1"))
                self.assertEqual(dictionary.text(unicodedata.normalize(text, "Юрий Ёлкин")), "Person 1")

    def test_ordinary_files_give_no_false_alarm(self):
        dictionary = Dictionary({"replace": [{"find": w, "replace": "Person 1", "word": True} for w in ("Roman", "Black", "Page", "Left")]})
        raw = package({"word/fontTable.xml": f'<w:fonts {W}><w:font w:name="Times New Roman"><w:family w:val="roman"/></w:font></w:fonts>',
                       "word/document.xml": body('<w:r><w:br w:type="page"/></w:r><w:color w:val="black"/><v:rect xmlns:v="v" style="margin-left:1pt"/>'),
                       "xl/worksheets/sheet1.xml": '<worksheet><oddHeader>&amp;"Times New Roman,Bold"Plan</oddHeader></worksheet>',
                       # Another program wrote a name that Excel would shorten. No rule touches it.
                       "xl/workbook.xml": '<workbook><sheet name="Quarterly overview of all regions 2026"/><sheet name="Black"/></workbook>'})
        self.assertIn('<sheet name="Person 1"/>', part(self.clean(raw, dictionary), "xl/workbook.xml"))

    def test_replacements_that_would_break_the_file_are_refused(self):
        same = rules(("Roe", "Client"), ("Doe", "Client"), ("Ann", "Person " + "1"*20))
        cases = {
            "word/styles.xml": f'<w:styles {W}><w:style w:styleId="Roe"/><w:style w:styleId="Doe"/></w:styles>',
            "word/document.xml": f'<w:document {W}><w:dropDownList><w:listItem w:value="Roe"/><w:listItem w:value="Doe"/></w:dropDownList></w:document>',
            "xl/pivotCache/pivotCacheDefinition1.xml": '<pivotCacheDefinition><sharedItems><s v="Roe"/><s v="Doe"/></sharedItems></pivotCacheDefinition>',
            "xl/worksheets/sheet1.xml": '<worksheet><formula1>"' + ",".join(["Ann"]*20) + '"</formula1></worksheet>'}
        for name, xml in cases.items():
            with self.subTest(name=name), self.assertRaisesRegex(BadReplacement, "own replacement|longer than 255"):
                office(package({name: xml}), same)

    def test_hostile_packages_end_quickly(self):
        wide = package({"[Content_Types].xml": "<T/>"})
        for _ in range(3):  # 4096 packages. The number of copies is the danger, not the depth.
            wide = package({f"{n}.docx": wide for n in range(16)})
        self.assertIn("unreadable", kinds(wide))
        for name, xml in (("word/a.xml", "<" + '""'*20000), ("word/a.xml", "<a " + "b"*60000 + ' c="1"/>'), ("word/a.xml", "<a>" + "a-"*60000 + "</a>"),
                          ("docProps/custom.xml", "<property "*8000), ("word/a.xml", f"<a>&#{'9'*5000};</a>")):
            package_findings(package({name: xml}), Dictionary())
        with self.assertRaises(UnreadablePackage) as error:
            office(package({"word/embeddings/Jane Roe.xlsx": b"PKbroken"}), Dictionary())
        self.assertNotIn("Jane", str(error.exception))

    def test_old_encodings_and_drawings(self):
        for encoding in ("shift_jis", "gb2312"):
            raw = package({"customXml/item1.xml": f'<?xml version="1.0" encoding="{encoding}"?><a>Acme</a>'.encode(encoding)})
            self.assertIn("<a>Company</a>", part(self.clean(raw, RULES), "customXml/item1.xml"))
        raw = package({"xl/drawings/vmlDrawing1.vml": "<xml><div><font>Jane</font><font> <b>Roe</b></font><br>Acme</div></xml>"})
        self.assertIn("<font>Person 1</font>", part(self.clean(raw, RULES), "xl/drawings/vmlDrawing1.vml"))

    def test_guesses(self):
        text = "Hans Mueller, Мария Иванова, Петров И.И., +44 20 7946 0958, 8 (495) 123-45-67; Max Length, 1.2.2026, +100 500"
        hits = [(h["kind"], h["value"]) for h in package_findings(package({"word/document.xml": body(run(text))}), Dictionary())]
        self.assertEqual(sorted(hits), sorted([("name?", "Hans Mueller"), ("name?", "Мария Иванова"), ("name?", "Петров И.И."),
                                               ("phone?", "+44 20 7946 0958"), ("phone?", "8 (495) 123-45-67")]))

    def test_dictionary_mistakes(self):
        for item in ({"find": "a"}, {"find": " ", "replace": "b"}, {"find": "a", "regex": "a", "replace": "b"},
                     {"regex": "(", "replace": "b"}, {"regex": "a*", "replace": "b"}, {"regex": "a", "replace": r"\2"},
                     {"find": "a", "replace": "b", "ignorecase": True}, {"find": "a", "replace": "b", "case": "keep"},
                     {"find": "a", "replace": "b", "paths": "*.docx"}, {"find": "a", "replace": "b", "word": "yes"}):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, "dictionary rule 1"):
                Dictionary({"replace": [item]})
        for data in ([], {"replace": {}}, {"allow": [["a"]]}, {"rules": []}):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "the dictionary is an object"):
                Dictionary(data)


class CommandLine(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source, self.target = self.folder / "plan.docx", self.folder / "out" / "plan.docx"
        self.dictionary = self.folder / "names.json"
        self.dictionary.write_text(json.dumps({"replace": [{"find": "Jane Roe", "replace": "Person 1"},
                                                           {"find": "Acme", "replace": "Company"}]}), encoding="utf-8")
        document = docx.Document()
        document.core_properties.author = "Jane Roe"
        paragraph = document.add_paragraph("Agreed with Jane")
        paragraph.add_run(" Roe").bold = True
        document.add_table(1, 1).cell(0, 0).text = "Acme budget"
        document.sections[0].header.paragraphs[0].text = "Acme"
        document.save(self.source)

    def call(self, *args):
        done = subprocess.run([sys.executable, str(SCRIPTS / "office_anonymize.py"), *map(str, args)], capture_output=True)
        return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")

    def test_check_apply_check(self):
        code, out, _ = self.call("check", self.source, "--dictionary", self.dictionary)
        self.assertEqual(code, 10)
        self.assertIn("dictionary", {h["kind"] for h in json.loads(out)["findings"]})
        before = self.source.read_bytes()
        code, out, err = self.call("apply", self.source, self.target, "--dictionary", self.dictionary)
        self.assertEqual((code, json.loads(out)["findings"], err), (0, [], ""))
        self.assertEqual(self.source.read_bytes(), before)
        result = docx.Document(self.target)
        self.assertEqual([p.text for p in result.paragraphs], ["Agreed with Person 1"])
        self.assertEqual(result.tables[0].cell(0, 0).text, "Company budget")
        self.assertEqual(result.sections[0].header.paragraphs[0].text, "Company")
        self.assertEqual(result.core_properties.author, "")
        self.assertEqual(self.call("check", self.target, "--dictionary", self.dictionary)[0], 0)

    def test_what_is_left_after_apply(self):
        code, out, _ = self.call("apply", self.source, self.folder / "Acme.docx", "--dictionary", self.dictionary)
        self.assertEqual((code, [h["kind"] for h in json.loads(out)["findings"]]), (10, ["file name"]))
        with zipfile.ZipFile(self.source, "a") as z:
            z.writestr("word/media/image1.png", b"\x89PNG")
        code, out, _ = self.call("apply", self.source, self.target, "--dictionary", self.dictionary)
        self.assertEqual((code, json.loads(out)["look_at"]), (12, {"picture": 1}))

    def test_refusals_write_nothing(self):
        locked = self.folder / "locked.docx"
        locked.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600))
        text = self.folder / "text.docx"
        text.write_text("Jane Roe", encoding="utf-8")
        archive = self.folder / "zip.docx"
        archive.write_bytes(package({"a.txt": "Jane Roe"}))
        wrong = self.folder / "wrong.json"
        wrong.write_text('{"replace": [{"find": "Jane Roe"}]}', encoding="utf-8")
        cases = [(3, "EncryptedFileError", locked, self.target), (3, "UnreadablePackage", text, self.target),
                 (3, "UnreadablePackage", archive, self.target), (6, "SelfOverwriteRefused", self.source, self.source),
                 (2, "UsageError", self.source, self.folder / "plan.docm"), (11, "FileNotFound", self.folder / "no.docx", self.target),
                 (2, "InvalidDictionary", self.source, self.target, "--dictionary", wrong),
                 (11, "FileNotFound", self.source, self.target, "--dictionary", self.folder / "no.json")]
        for code, kind, *args in cases:
            with self.subTest(kind=kind, args=args):
                got, out, err = self.call("apply", *args, "--json-errors")
                envelope = json.loads(err)
                self.assertEqual((got, out, envelope["code"], envelope["type"]), (code, "", code, kind))
                self.assertNotIn("Jane Roe", err)
                self.assertFalse(self.target.exists())

    def test_a_failed_write_keeps_the_previous_file(self):
        self.target.parent.mkdir()
        self.target.write_bytes(b"previous")
        self.target.chmod(0o444)
        code, _, err = self.call("apply", self.source, self.target, "--dictionary", self.dictionary, "--json-errors")
        self.assertEqual((code, json.loads(err)["type"], self.target.read_bytes()), (1, "PermissionError", b"previous"))
        self.assertEqual([p.name for p in self.target.parent.iterdir()], [self.target.name])

    def test_dictionary_visible_to_git(self):
        subprocess.run(["git", "init", "-q", str(self.folder)], check=True)
        self.assertIn("git does not ignore", self.call("check", self.source, "--dictionary", self.dictionary)[2])
        code, out, err = self.call("check", self.source, "--dictionary", self.dictionary, "--json-errors")
        self.assertEqual((err, len(json.loads(out)["warnings"])), ("", 1))
        (self.folder / ".gitignore").write_text("names.json\n", encoding="utf-8")
        self.assertEqual(self.call("check", self.source, "--dictionary", self.dictionary)[2], "")


if __name__ == "__main__":
    unittest.main()
