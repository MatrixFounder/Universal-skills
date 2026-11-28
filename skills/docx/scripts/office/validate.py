#!/usr/bin/env python3
"""CLI validator for OOXML containers (.docx / .xlsx / .pptx).

Picks the right validator by extension, runs it, and prints either a
human report or a JSON object (`--json`).

Usage (module):
    python -m office.validate file.docx [--strict] [--json] [--schemas-dir <path>]
Usage (script):
    python office/validate.py file.docx

Exit codes:
    0 — no errors (warnings allowed unless --strict)
    1 — errors present (or warnings present when --strict)
    2 — input missing or unknown extension
    3 — input is a CFB container (password-protected OOXML or legacy
        .doc/.xls/.ppt). Same exit code and message as every other
        reader in the office skills (cross-3 consistency).
"""

from __future__ import annotations

import os as _os, sys as _sys  # self-bootstrap prelude (TASK 019) — MUST precede heavy imports
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # scripts/
import _venv_bootstrap  # noqa: E402  (replicated per CLAUDE.md §2)
_venv_bootstrap.reexec_into_venv(requires=("lxml",), _file=__file__)

import argparse
import shlex
import sys
import zipfile
from pathlib import Path

# `scripts/` is already on sys.path from the bootstrap prelude above, which is
# also how `_venv_bootstrap` is reached; `_errors` is the same replicated tier.
from _errors import install_human_channel, write_json_stdout  # noqa: E402

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from office._encryption import EncryptedFileError, assert_not_encrypted
    from office.validators.base import ValidationReport
    from office.validators.docx import DocxValidator
    from office.validators.pptx import PptxValidator
    from office.validators.redlining import RedliningValidator
    from office.validators.xlsx import XlsxValidator
else:
    from ._encryption import EncryptedFileError, assert_not_encrypted
    from .validators.base import ValidationReport
    from .validators.docx import DocxValidator
    from .validators.pptx import PptxValidator
    from .validators.redlining import RedliningValidator
    from .validators.xlsx import XlsxValidator


_VALIDATOR_BY_EXT = {
    ".docx": DocxValidator,
    ".xlsx": XlsxValidator,
    ".pptx": PptxValidator,
}


# 2026-05-12 scratch-leak follow-up: package members MUST live under the
# canonical OOXML hierarchy (ECMA-376 §11.3.10). Any other entry is a
# scratch artefact that some writers may emit by accident (real-world
# repro: docx_replace.py --insert-after leaked `insert.docx` and
# `insert_unpacked/` into the ZIP, which Microsoft Word refused to open
# while LibreOffice silently tolerated). Whitelist per format:
_ALLOWED_PREFIXES_BY_EXT = {
    ".docx": ("[Content_Types].xml", "_rels/", "word/", "docProps/", "customXml/"),
    ".xlsx": ("[Content_Types].xml", "_rels/", "xl/", "docProps/", "customXml/"),
    ".pptx": ("[Content_Types].xml", "_rels/", "ppt/", "docProps/", "customXml/"),
}


def _check_package_structure(
    path: Path, allowed_prefixes: tuple[str, ...],
) -> list[str]:
    """Return one warning per ZIP entry that is NOT under an allowed
    OOXML prefix. Empty list means the package is structurally clean.

    Failure modes are silenced: a non-ZIP / corrupt file is the per-format
    validator's job to diagnose, not ours.
    """
    leaks: list[str] = []
    try:
        with zipfile.ZipFile(str(path), "r") as zf:
            for name in zf.namelist():
                if not any(name.startswith(p) for p in allowed_prefixes):
                    leaks.append(name)
    except (zipfile.BadZipFile, OSError):
        return []
    return leaks


def _folder_entries(path: Path) -> list[str]:
    """Return the names of ZIP folder entries (`word/`, `_rels/`, …).

    An OPC package consists of parts; Office writes no folder entries, but
    JSZip-based writers (docx-js, pptxgenjs) add one per folder (WI-038).
    A non-ZIP / corrupt file is the per-format validator's job, not ours.
    """
    try:
        with zipfile.ZipFile(str(path), "r") as zf:
            return [info.filename for info in zf.infolist() if info.is_dir()]
    except (zipfile.BadZipFile, OSError):
        return []


# Upper bound of one printed finding. Long enough for an XSD message or a
# quoted paragraph, short enough that one finding cannot flood the report.
_MAX_LINE = 1000


def _one_line(text: str, limit: int = _MAX_LINE) -> str:
    """Render a finding as exactly one line (WI-042).

    Findings quote strings from the package — member names, XML parser
    messages — which are untrusted. Every non-printable character (newline,
    carriage return, ANSI escape, bidi override) is replaced by its escape,
    so it is shown instead of acting on the report. Printable non-ASCII text
    such as a Cyrillic file name is kept; the human channel already degrades
    it for a narrow locale.
    """
    out = "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode("ascii")
        for c in text
    )
    if len(out) > limit:
        out = f"{out[:limit]}... (+{len(out) - limit} chars)"
    return out


def _resolve_schemas_dir(cli_value: Path | None) -> Path | None:
    if cli_value is not None:
        return cli_value if cli_value.is_dir() else None
    guess = Path(__file__).resolve().parent / "schemas"
    return guess if guess.is_dir() else None


def main(argv: list[str] | None = None) -> int:
    install_human_channel()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input", type=Path, help="OOXML file to validate")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors and do full XSD validation")
    parser.add_argument("--json", action="store_true", help="Emit JSON report instead of plain text")
    parser.add_argument(
        "--schemas-dir",
        type=Path,
        default=None,
        help="Directory containing XSD schemas (default: office/schemas next to this script)",
    )
    parser.add_argument(
        "--compare-to",
        type=Path,
        default=None,
        metavar="ORIGINAL.docx",
        help="Run redlining validator: compare INPUT.docx against ORIGINAL.docx and "
             "report any text change that is not wrapped in <w:ins>/<w:del>. "
             "Catches 'editor forgot to enable Track Changes' scenarios. .docx only.",
    )
    args = parser.parse_args(argv)

    if not args.input.is_file():
        print(f"Input not found: {args.input}", file=sys.stderr)
        return 2

    # cross-3 consistency: every reader emits the same exit-3 message on a
    # CFB container (encrypted OOXML or legacy .doc/.xls/.ppt). Without this,
    # encrypted inputs fail later as "Not a ZIP-based OOXML container",
    # which gives the user a different (and misleading) remediation hint
    # than every other reader in the office skills.
    try:
        assert_not_encrypted(args.input)
    except EncryptedFileError as exc:
        print(str(exc), file=sys.stderr)
        return 3

    ext = args.input.suffix.lower()
    cls = _VALIDATOR_BY_EXT.get(ext)
    if cls is None:
        print(f"Unknown extension: {ext}", file=sys.stderr)
        return 2

    schemas_dir = _resolve_schemas_dir(args.schemas_dir)
    validator = cls(schemas_dir=schemas_dir, strict=args.strict)
    report: ValidationReport = validator.validate(args.input)

    # 2026-05-12 scratch-leak follow-up: structural package check.
    # Adds one warning per ZIP entry not under the canonical OOXML
    # hierarchy. With --strict, warnings become errors (exit 1).
    pkg_leaks = _check_package_structure(
        args.input, _ALLOWED_PREFIXES_BY_EXT[ext],
    )
    for leak in pkg_leaks:
        report.warnings.append(
            f"non-OOXML package member: {leak!r} "
            "(not under any allowed prefix; likely scratch-file leak)"
        )

    folders = _folder_entries(args.input)
    if folders:
        count = "1 ZIP folder entry" if len(folders) == 1 else f"{len(folders)} ZIP folder entries"
        shown = ", ".join(repr(f) for f in folders[:3]) + (", ..." if len(folders) > 3 else "")
        report.warnings.append(
            f"{count} ({shown}): Office writes none, and Word opened through a cloud "
            f"co-editing service may refuse the file. Remove them: "
            f"zip -d {shlex.quote(str(args.input))} '*/'"
        )

    if args.compare_to is not None:
        if ext != ".docx":
            print(f"--compare-to only supports .docx (got {ext})", file=sys.stderr)
            return 2
        redliner = RedliningValidator(schemas_dir=schemas_dir, strict=args.strict)
        redline_report = redliner.compare(args.compare_to, args.input)
        report.merge(redline_report)

    if args.json:
        try:
            write_json_stdout(report.to_dict(), indent=2)
        except BrokenPipeError:
            # `… --json | head`. write_json_stdout has already pointed fd 1 at
            # /dev/null, so the interpreter cannot replace our exit status at
            # shutdown. This script's contract is that the exit code IS the
            # verdict (0 ok / 1 errors / 2 usage), so keep it and say on stderr
            # that the report itself did not get out.
            sys.stderr.write(
                "validate: stdout closed before the report was written "
                "(broken pipe); the exit code below is still the verdict\n"
            )
    else:
        # `say`, not `print`: these lines interpolate validator messages that
        # quote OOXML member names straight from the package. A VALID .docx
        # carrying a scratch file with a non-ASCII name was enough to kill the
        # whole report under LC_ALL=C — measured rc 1 and 0 bytes where UTF-8
        # gives rc 0 and a 119-byte WARN. See docs/issues/human-cli-output-locale-class.md.
        # `_one_line`: those names are untrusted, so a newline or an escape
        # sequence in one must not start, overwrite or hide a report line (WI-042).
        for err in report.errors:
            print(f"ERROR: {_one_line(err)}")
        for warn in report.warnings:
            print(f"WARN:  {_one_line(warn)}")
        if report.ok and not report.warnings:
            print("OK")

    if report.errors:
        return 1
    if args.strict and report.warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
