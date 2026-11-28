---
id: WI-035
type: work-item
status: done
opened_at: 2026-11-28
slug: wi-035-xlsx-recalc-write-values-into-original
effort: M
value: 'recalc stops deleting threaded comments and rewriting every part of the workbook; only cached values change'
source: anthropics/skills upstream comparison 2026-11-28 (commit 1780c5e, xlsx/scripts/recalc.py)
resolved_at: 2026-11-28
resolved_by: 'xlsx_recalc.py splice_values writes LibreOffice''s computed <v>/t into the original package (not_computed; LibreOffice-output fallback with a note); tests/test_xlsx_recalc_splice.py; formula-recalc-gotchas.md ''What recalc writes'''
---

# WI-035 — xlsx_recalc: write recomputed values into the original instead of replacing the workbook

> **Resolution.** Done 2026-11-28. LibreOffice still computes a copy (`--convert-to`, `OOXMLRecalcMode=0`, cached-value check); `splice_values` then rewrites only `<v>`/`t` of formula cells in the original and copies every other member unchanged (order, compression, timestamps), atomically. On the fixture of this record 16 of 17 parts stay byte-identical, `threadedComments1.xml` and `personList.xml` included; `sheet1.xml` changes only in the `<v>` of its 8 formula cells (D3 = 90, `_xlfn.XLOOKUP` = 90). Formulas that read another workbook, or that LibreOffice returns `#NAME?` for while holding a value, keep their value and are listed under `not_computed`. When splicing is impossible (macro state differs between input and output, non-UTF-8 or DTD sheet part, Strict OOXML) the LibreOffice output is written as before, with a `Note:` and `rewritten_by_libreoffice` in `--json`. `test_e2e.sh` now runs `test_xlsx_recalc_verify`, `test_xlsx_recalc_splice`, `test_xlsx_add_chart_xml`.

## Verdict

`xlsx_recalc.py` replaces the input with the file LibreOffice wrote
(`shutil.move(produced, output_path)`). Everything LibreOffice does not round-trip is lost,
and every part it does round-trip is rewritten in LibreOffice's own form.

Measured on 2026-11-28 (LibreOffice 26.2.4.2, openpyxl 3.1.5) on a workbook built by this
skill: formulas, a defined name, a data validation, two conditional formats, a bar chart
(`xlsx_add_chart.py`) and a threaded comment (`xlsx_add_comment.py --threaded`):

| Part | Before | After `xlsx_recalc.py` |
|---|---|---|
| `xl/threadedComments1.xml` | present | **deleted** |
| `xl/persons/personList.xml` | present | **deleted** |
| `xl/worksheets/sheet1.xml` | 2 462 B | 5 553 B, rewritten |
| `xl/styles.xml` | 2 606 B | 6 247 B, rewritten |
| `xl/charts/chart1.xml` | 1 302 B | 4 845 B, rewritten, plus `style1.xml`, `colors1.xml` |

The skill's own pipeline `xlsx_add_comment.py --threaded` → `xlsx_recalc.py` therefore drops
the Excel-365 comment layer that the first step wrote. The claim in
`references/formula-recalc-gotchas.md` §"Interaction with tracked changes and merged cells"
("performs a plain load-recalculate-save round-trip") understates this.

## Fix

Keep the computation path: `soffice --convert-to` with the `OOXMLRecalcMode=0` profile seed and
the cached-value verification (the macro path stays retired, see the LibreOffice 26.2 history
in the script's docstring). Change what is written:

1. LibreOffice converts a **copy** in a temp directory.
2. Read the computed `<v>` (and the cell `t` type) of every formula cell from the copy.
3. Splice those values into the **original** worksheet parts, byte-level: only the `<v>` and the
   `t` attribute of formula cells change. Every other part of the package is copied unchanged.
4. Formulas that LibreOffice cannot evaluate keep the value they held:
   a call to a function LibreOffice lacks (it returns `#NAME?` for it) and a reference to
   another workbook (`[1]Sheet!A1`). They are listed in the JSON summary as `not_computed`
   instead of being overwritten with `#NAME?`.
5. Write atomically (temp file + `os.replace`); on any failure the destination is untouched.

The upstream design (values spliced into the original) is the reference; the implementation is
written for this codebase (defusedxml, `_errors` envelopes, `_soffice.convert_to`), no upstream
code is copied.

## Acceptance

- The fixture above keeps `threadedComments1.xml`, `personList.xml` and byte-identical
  `styles.xml`, chart and drawing parts after recalc; only worksheet parts differ, and only in
  `<v>`/`t` of formula cells.
- Cached values are correct (`=B3*C3` → 90) and `--scan-errors` still reports errors.
- A cell LibreOffice cannot evaluate keeps its previous cached value and appears in
  `not_computed` in `--json` output.
- Existing xlsx E2E and unit suites pass; `formula-recalc-gotchas.md` describes the new
  behaviour.
