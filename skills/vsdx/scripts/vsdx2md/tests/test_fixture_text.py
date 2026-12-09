"""The committed fixtures carry placeholders and stencil strings only (TASK 032 R11.6-R11.8).

The fixtures are anonymized copies of private diagrams. This test reads the strings of R11.6 in
every XML part of every fixture and applies the rules of R11.7 to them:

- a line with a letter is a placeholder «Текст NNN» or a line of ``fixture_allowlist.txt``;
- no string holds a dotted-quad address;
- a line without letters in shape text or in an untyped Shape Data value has at most 6
  characters;
- no fixture holds a typed Shape Data value.

A failure names the part, the carrier, the rule and the line. Decide whether the line is a
Microsoft stencil, template, theme or rule string (allowlist it) or text that the anonymizer
missed (fix ``anonymize_vsdx.py`` and regenerate the fixture). R11.8 adds the package checks:
no thumbnail, every ``docProps`` date fixed, every ZIP entry time 1980-01-01 00:00, and XML and
``.rels`` parts only: a picture, an embedded object or a VBA project can carry text that this
test cannot read (S-25).
"""
from __future__ import annotations

import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from ._common import EXAMPLES

ALLOWLIST = Path(__file__).with_name("fixture_allowlist.txt")
NS_V = "http://schemas.microsoft.com/office/visio/2012/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"

LETTER = re.compile(r"[^\W\d_]")
LINE_BREAK = re.compile(r"[\n\r\u2028\u2029\x0b]")
PLACEHOLDER = re.compile(r"Текст \d{3}")
LITERAL = re.compile(r'"((?:[^"]|"")*)"')
NAME_SUFFIX = re.compile(r"\.\d+$")
_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
DOTTED_QUAD = re.compile(rf"(?<![\d.]){_OCTET}(?:\.{_OCTET}){{3}}(?!\d|\.\d)")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FIXED_DATE = "2026-01-01T00:00:00Z"
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
LETTERLESS_MAX = 6

# R11.6: the attributes the test does not read, each with its reason.
STRUCTURAL = {
    # identifiers and references
    "ID", "IX", "UniqueID", "BaseID", "Id", "{%s}id" % NS_R,
    "Master", "MasterShape", "LineStyle", "FillStyle", "TextStyle",
    # schema names (the N of Cell, Section, Trigger and of other rows: see attribute_carrier)
    "T", "Type",
    # units and errors
    "U", "E",
    # package metadata
    "ContentType", "Extension", "PartName", XML_SPACE, XSI_TYPE,
}
CONNECT_CELLS = {"FromSheet", "FromCell", "FromPart", "ToSheet", "ToCell", "ToPart"}
SCHEMA_N = {"Cell", "Section", "Trigger"}
DRAWINGML_ENUMS = {"val", "lastClr", "cap", "cmpd", "algn", "flip", "script"}  # and colours
ROW_SECTIONS = {"User", "Property", "Hyperlink", "Layer", "Actions"}
NAMES = {"Name", "NameU"}

# R11.7: strings that no re: line of the allowlist may match.
PROBES = ("2024-03-15T10:20:30Z", "2025-12-31", "10.20.30.40", "192.168.1.1",
          "+7 495 123-45-67", "8 (800) 555-35-35", "Иванов", "Привет", "John Smith", "Smith")


def load_allowlist(path: Path = ALLOWLIST) -> tuple[set[str], list[re.Pattern[str]]]:
    """Exact lines and ``re:`` patterns; ``#`` starts a comment line."""
    exact: set[str] = set()
    patterns: list[re.Pattern[str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if line.startswith("re:"):
            patterns.append(re.compile(line[3:]))
        else:
            exact.add(line)
    return exact, patterns


def allowlist_problems(path: Path = ALLOWLIST) -> list[str]:
    """R11.7: each ``re:`` line follows a comment that names its source and matches no probe."""
    problems = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        if not line.startswith("re:"):
            continue
        before = lines[number - 2] if number > 1 else ""
        if not (before.startswith("#") and before.strip("# ")):
            problems.append(f"line {number}: no comment line names the source of {line}")
        pattern = re.compile(line[3:])
        problems += [f"line {number}: {line} matches the probe {probe!r}"
                     for probe in PROBES if pattern.fullmatch(probe)]
    return problems


def _split(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        ns, local = tag[1:].split("}", 1)
        return ns, local
    return "", tag


def attribute_carrier(ns: str, tag: str, key: str, section: str | None) -> str | None:
    """The carrier name of one attribute, or ``None`` for a structural attribute (R11.6)."""
    if key in STRUCTURAL or (tag == "Connect" and key in CONNECT_CELLS):
        return None
    if key == "N" and tag in SCHEMA_N:
        return None
    if key == "N" and tag == "Row":
        return "row name" if section in ROW_SECTIONS else None
    if ns == NS_A and key in DRAWINGML_ENUMS:
        return None
    if key in NAMES:
        return "name"
    return key.rsplit("}", 1)[-1]


def carrier_strings(data: bytes):
    """``(carrier, string)`` for every string of R11.6 in one XML part."""
    yield from _walk(ET.fromstring(data), None, False)


def _walk(e: ET.Element, section: str | None, in_text: bool):
    ns, tag = _split(e.tag)
    if tag == "Section":
        section = e.get("N")
    in_text = in_text or (ns == NS_V and tag == "Text")
    text_carrier = "shape text" if in_text else "text"
    if e.text and tag != "Icon":          # an Icon holds a base64 bitmap
        yield text_carrier, e.text
    for key, value in e.attrib.items():
        carrier = attribute_carrier(ns, tag, key, section)
        if carrier is None:
            continue
        if key == "F":
            for literal in LITERAL.findall(value):
                yield "formula literal", literal.replace('""', '"')
        elif tag == "Cell" and key == "V" and section == "Property" and e.get("N") == "Value":
            typed = (e.get("U") or "STR") != "STR"
            yield ("typed shape data value" if typed else "shape data value"), value
        elif tag == "Cell" and key == "V":
            yield "cell value", value
        else:
            yield carrier, value
    for child in e:
        yield from _walk(child, section, in_text)
        if child.tail:
            yield text_carrier, child.tail


def unexpected_lines(fixture: Path, exact: set[str], patterns: list[re.Pattern[str]]):
    """``(part, carrier, rule, line)`` of every line that breaks a rule of R11.7."""
    def allowed(text: str) -> bool:
        return text in exact or any(p.fullmatch(text) for p in patterns)

    found = []
    with zipfile.ZipFile(fixture) as z:
        for part in z.namelist():
            if not part.endswith((".xml", ".rels")):
                continue
            for carrier, value in carrier_strings(z.read(part)):
                if carrier == "typed shape data value" and value.strip():
                    found.append((part, carrier, "typed Shape Data value", value))
                if DOTTED_QUAD.search(value):
                    found.append((part, carrier, "dotted-quad address", value))
                for line in LINE_BREAK.split(value):
                    line = line.strip()
                    if not line or PLACEHOLDER.fullmatch(line):
                        continue
                    if not LETTER.search(line):
                        if len(line) > LETTERLESS_MAX and carrier in (
                                "shape text", "shape data value", "typed shape data value"):
                            found.append((part, carrier, "letterless line over 6", line))
                        continue
                    if allowed(line) or (carrier == "name" and allowed(NAME_SUFFIX.sub("", line))):
                        continue
                    found.append((part, carrier, "letter", line))
    return found


def package_problems(fixture: Path) -> list[tuple[str, str]]:
    """R11.8: ``(part, problem)`` for a thumbnail, a docProps date and a ZIP entry time."""
    problems = []
    with zipfile.ZipFile(fixture) as z:
        for info in z.infolist():
            if info.date_time != FIXED_ZIP_TIME:
                problems.append((info.filename, f"ZIP time {info.date_time}"))
            if info.filename.startswith("docProps/thumbnail"):
                problems.append((info.filename, "thumbnail"))
            elif info.filename.startswith("docProps/") and info.filename.endswith(".xml"):
                for _carrier, value in carrier_strings(z.read(info)):
                    if DATE.search(value) and value.strip() != FIXED_DATE:
                        problems.append((info.filename, f"date {value.strip()}"))
    return problems


def non_xml_parts(fixture: Path) -> list[str]:
    """S-25: the entries of a fixture that are not XML parts. The text rules read XML parts only,
    and the anonymizer refuses an original with any other part, so a fixture holds none."""
    with zipfile.ZipFile(fixture) as z:
        return [name for name in z.namelist() if not name.endswith((".xml", ".rels"))]


def _planted(tmp: str, parts: dict[str, bytes], when=FIXED_ZIP_TIME) -> Path:
    fixture = Path(tmp) / "planted.vsdx"
    with zipfile.ZipFile(fixture, "w") as z:
        for name, data in parts.items():
            z.writestr(zipfile.ZipInfo(name, when), data)
    return fixture


class FixtureTextTest(unittest.TestCase):
    def test_fixtures_pass_the_text_rules(self) -> None:
        exact, patterns = load_allowlist()
        fixtures = sorted(EXAMPLES.glob("*.vsdx"))
        self.assertEqual(len(fixtures), 5)
        for fixture in fixtures:
            with self.subTest(fixture=fixture.name):
                self.assertEqual(unexpected_lines(fixture, exact, patterns), [])

    def test_fixtures_have_no_thumbnail_and_fixed_times(self) -> None:
        fixtures = sorted(EXAMPLES.glob("*.vsdx"))
        self.assertEqual(len(fixtures), 5)
        for fixture in fixtures:
            with self.subTest(fixture=fixture.name):
                self.assertEqual(package_problems(fixture), [])

    def test_fixtures_hold_xml_parts_only(self) -> None:
        fixtures = sorted(EXAMPLES.glob("*.vsdx"))
        self.assertEqual(len(fixtures), 5)
        for fixture in fixtures:
            with self.subTest(fixture=fixture.name):
                self.assertEqual(non_xml_parts(fixture), [])

    def test_part_check_reports_a_picture_and_a_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _planted(tmp, {"[Content_Types].xml": b"<Types/>",
                                     "_rels/.rels": b"<Relationships/>",
                                     "visio/media/": b"",
                                     "visio/media/image1.png": b"\x89PNG\r\n\x1a\n"})
            self.assertEqual(non_xml_parts(fixture), ["visio/media/", "visio/media/image1.png"])

    def test_allowlist_patterns_name_a_source_and_match_no_probe(self) -> None:
        self.assertEqual(allowlist_problems(), [])

    def test_allowlist_check_reports_a_bare_and_a_broad_pattern(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "list.txt"
            path.write_text("Exact\nre:\\d+\n# Words\nre:[^\\d]+\n", encoding="utf-8")
            problems = allowlist_problems(path)
        self.assertEqual(len([p for p in problems if "no comment line" in p]), 1)
        self.assertEqual({p.rsplit("probe ", 1)[1] for p in problems if "probe" in p},
                         {"'Иванов'", "'Привет'", "'John Smith'", "'Smith'"})

    def test_scanner_reads_every_carrier(self) -> None:
        """AC-27: a planted string in each carrier is reported; structural attributes are not."""
        part = (
            f'<VisioDocument xmlns="{NS_V}" xmlns:r="{NS_R}">'
            '<Rule Category="Planted category" Description="Planted description"/>'
            '<Shape ID="1" Type="Planted type" Name="Planted name" NameU="Planted nameu.12" '
            'Prompt="Planted prompt" Initials="Planted initials">'
            '<Section N="Property"><Row N="Planted row">'
            '<Cell N="Value" V="Planted value" F="GUARD(&quot;Planted literal&quot;)"/>'
            '</Row><Row N="Planted number"><Cell N="Value" V="1234567"/></Row>'
            '<Row N="Planted date"><Cell N="Value" V="45000.5" U="DATE"/></Row></Section>'
            '<Section N="User"><Row N="Planted user"><Cell N="Value" V="10.20.30.40" '
            'U="Planted unit"/></Row></Section>'
            '<Section N="Connection"><Row N="Planted connection row" T="Planted row type">'
            '<Cell N="Planted cell name" V="0"/></Row></Section>'
            '<Text>Текст 001\nPlanted text<cp IX="0"/>1234567<fld IX="0">Planted field</fld>'
            'Planted tail</Text></Shape>'
            '<Connect FromSheet="1" FromCell="Planted from cell" ToSheet="2" ToCell="Planted to"/>'
            '<Icon>U2VjcmV0</Icon></VisioDocument>'
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            found = unexpected_lines(_planted(tmp, {"visio/pages/page1.xml": part}), set(), [])
        by_line = {(rule, line) for _part, _carrier, rule, line in found}
        letters = {line for rule, line in by_line if rule == "letter"}
        self.assertEqual(letters, {
            "Planted category", "Planted description", "Planted name", "Planted nameu.12",
            "Planted prompt", "Planted initials", "Planted row", "Planted number",
            "Planted date", "Planted value", "Planted literal", "Planted user", "Planted text",
            "Planted field", "Planted tail"})
        self.assertEqual(by_line - {("letter", line) for line in letters}, {
            ("letterless line over 6", "1234567"),
            ("typed Shape Data value", "45000.5"),
            ("letterless line over 6", "45000.5"),
            ("dotted-quad address", "10.20.30.40"),
        })
        carriers = {(carrier, line) for _part, carrier, _rule, line in found}
        self.assertIn(("shape data value", "1234567"), carriers)
        self.assertIn(("shape text", "1234567"), carriers)
        self.assertIn(("Initials", "Planted initials"), carriers)

    def test_package_check_reports_thumbnail_date_and_zip_time(self) -> None:
        core = ('<cp:coreProperties xmlns:cp="urn:cp" xmlns:dcterms="urn:dcterms">'
                '<dcterms:created>2024-05-06T07:08:09Z</dcterms:created>'
                f'<dcterms:modified>{FIXED_DATE}</dcterms:modified></cp:coreProperties>')
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _planted(tmp, {"docProps/core.xml": core.encode("utf-8"),
                                     "docProps/thumbnail.emf": b"\0"}, (2025, 1, 2, 3, 4, 6))
            problems = package_problems(fixture)
        self.assertEqual(sorted(problems), [
            ("docProps/core.xml", "ZIP time (2025, 1, 2, 3, 4, 6)"),
            ("docProps/core.xml", "date 2024-05-06T07:08:09Z"),
            ("docProps/thumbnail.emf", "ZIP time (2025, 1, 2, 3, 4, 6)"),
            ("docProps/thumbnail.emf", "thumbnail"),
        ])


if __name__ == "__main__":
    unittest.main()
