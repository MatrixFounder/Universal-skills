---
id: WI-042
type: work-item
status: done
opened_at: 2026-11-28
slug: wi-042-validate-escape-untrusted-strings
effort: S
value: 'a package cannot forge or hide lines of the validator report through the names of its parts'
source: anthropics/skills upstream comparison 2026-11-28 (commit 1780c5e, office/helpers one_line)
resolved_at: 2026-11-28
resolved_by: 'office/validate.py _one_line at the human-report boundary; office/tests/test_validate_output.py; replicated to xlsx/pptx'
---

# WI-042 — office/validate.py: untrusted strings printed unescaped

> **Resolution.** Done 2026-11-28. Realistic vector found while writing the test: `Target="missing&#10;OK&#10;"` in a `.rels` part printed a line `OK` in default mode; an ESC/CR in a member name did the same under `--strict`. Both now stay inside one escaped line; with `_one_line` disabled the two tests fail. Lines are capped at 1000 characters.

## Verdict

The human report of `office/validate.py` prints each finding with `print(f"ERROR: {err}")`.
Many findings interpolate strings taken from the package without `!r`: ZIP member names
(`{name}: parse error`, `{rel_path}`, `{sheet_part}`, `{slide_part}`) and XML parser messages.
A member name with a newline, a carriage return or an ANSI escape sequence therefore controls
the report: it can start a new line (`OK`), overwrite the current one (`\r`, `ESC[2K`) or hide
text. An agent reads this report as the verdict.

Findings built with `!r` and the `--json` output (JSON escapes control characters) are not
affected.

## Fix

At the print boundary of the human report, render every finding on one line: replace each
non-printable character with its escape (`\n`, `\x1b`, …), keep printable non-ASCII text
(Cyrillic file names stay readable; the locale channel already degrades them), and cap a line
at a fixed length. One helper in `office/`, used by `validate.py`.

## Acceptance

- A package with a member named `word/a.xml\nOK` (invalid XML) produces one `ERROR:` line that
  shows `\n`, and no line equal to `OK` (test).
- Cyrillic member names print unchanged under a UTF-8 locale.
- `office/` change replicated per CLAUDE.md §2; locale `--help` gates stay green.
