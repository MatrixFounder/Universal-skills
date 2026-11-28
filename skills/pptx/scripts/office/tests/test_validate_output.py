"""Tests for the human report of `office/validate.py`.

WI-038 — a package with ZIP folder entries draws one warning.
WI-042 — strings taken from the package are printed on one line, with every
non-printable character escaped, so a part name cannot add, overwrite or hide
report lines.

Part of `office/`, byte-replicated across docx/xlsx/pptx: only .docx inputs
are used, which every copy validates.

Run from inside the skill:
    cd skills/docx/scripts
    ./.venv/bin/python -m unittest office.tests.test_validate_output
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent
sys.path.insert(0, str(SCRIPTS))

from office.validate import _folder_entries, _one_line, main as validate_main  # noqa: E402
from office.tests.test_validate_package_structure import _MIN_DOCX_PARTS  # noqa: E402


def _build(parts: dict[str, str], folders: tuple[str, ...] = ()) -> Path:
    fd, name = tempfile.mkstemp(suffix=".docx")
    os.close(fd)
    with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in folders:
            z.writestr(zipfile.ZipInfo(folder), b"")
        for path, body in parts.items():
            z.writestr(path, body.encode("utf-8"))
    return Path(name)


def _run(path: Path, *extra: str) -> tuple[int, list[str]]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = validate_main([str(path), *extra])
    return rc, buf.getvalue().splitlines()


class TestFolderEntries(unittest.TestCase):
    def tearDown(self) -> None:
        for p in getattr(self, "_paths", []):
            p.unlink(missing_ok=True)

    def _make(self, folders: tuple[str, ...]) -> Path:
        path = _build(_MIN_DOCX_PARTS, folders)
        self._paths = getattr(self, "_paths", []) + [path]
        return path

    def test_folder_entries_listed(self) -> None:
        path = self._make(("_rels/", "word/"))
        self.assertEqual(_folder_entries(path), ["_rels/", "word/"])

    def test_clean_package_has_none(self) -> None:
        self.assertEqual(_folder_entries(self._make(())), [])

    def test_folder_entries_warn_once_and_exit_zero(self) -> None:
        rc, lines = _run(self._make(("_rels/", "word/", "word/_rels/")))
        self.assertEqual(rc, 0, lines)
        hits = [line for line in lines if "folder entr" in line]
        self.assertEqual(len(hits), 1, lines)
        self.assertTrue(hits[0].startswith("WARN:"), hits)
        self.assertIn("3 ZIP folder entries", hits[0])
        self.assertIn("zip -d", hits[0])

    def test_folder_entries_fail_under_strict(self) -> None:
        rc, _ = _run(self._make(("word/",)), "--strict")
        self.assertEqual(rc, 1)

    def test_clean_package_prints_no_folder_warning(self) -> None:
        rc, lines = _run(self._make(()))
        self.assertEqual(rc, 0)
        self.assertFalse(any("folder entr" in line for line in lines), lines)


class TestOneLine(unittest.TestCase):
    def test_control_characters_escaped(self) -> None:
        self.assertEqual(_one_line("a\nb\rc\x1b[2Kd\te"), "a\\nb\\rc\\x1b[2Kd\\te")

    def test_bidi_override_escaped(self) -> None:
        self.assertEqual(_one_line("x‮y"), "x\\u202ey")

    def test_printable_unicode_kept(self) -> None:
        self.assertEqual(_one_line("word/отчёт.xml — ok"), "word/отчёт.xml — ok")

    def test_long_line_capped(self) -> None:
        out = _one_line("x" * 5000)
        self.assertLess(len(out), 1100)
        self.assertTrue(out.endswith("(+4000 chars)"), out[-40:])


class TestReportCannotBeForged(unittest.TestCase):
    """Strings from the package stay inside their own report line."""

    def _report(self, parts: dict[str, str], *extra: str) -> tuple[int, list[str]]:
        path = _build(parts)
        try:
            return _run(path, *extra)
        finally:
            path.unlink(missing_ok=True)

    def test_newline_in_relationship_target_does_not_start_a_line(self) -> None:
        """Default mode: `&#10;` in an attribute is a real newline after
        parsing, and the missing-part warning quotes the target."""
        parts = dict(_MIN_DOCX_PARTS)
        parts["_rels/.rels"] = parts["_rels/.rels"].replace(
            "</Relationships>",
            '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/custom-properties" '
            'Target="missing&#10;OK&#10;"/></Relationships>',
        )
        rc, lines = self._report(parts)
        self.assertNotIn("OK", lines)
        for line in lines:
            self.assertTrue(line.startswith(("ERROR:", "WARN:")), lines)
        self.assertTrue(any("missing\\nOK\\n" in line for line in lines), lines)

    def test_escape_sequence_in_member_name_is_shown_not_sent(self) -> None:
        """--strict parses every XML member, and a parse error quotes its name."""
        parts = dict(_MIN_DOCX_PARTS)
        parts["word/b\x1b[2K\rclean.xml"] = "<not-xml"
        rc, lines = self._report(parts, "--strict")
        self.assertEqual(rc, 1, lines)
        joined = "\n".join(lines)
        self.assertNotIn("\x1b", joined)
        self.assertNotIn("\r", joined)
        self.assertIn("\\x1b[2K\\rclean.xml", joined)


if __name__ == "__main__":
    unittest.main()
