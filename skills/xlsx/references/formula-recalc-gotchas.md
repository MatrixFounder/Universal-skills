# Formula recalculation gotchas

Every Excel/LibreOffice feature that makes spreadsheets *useful*
depends on cached formula values: chart data sources, conditional
formatting, pivot inputs, external consumers reading the file with
`openpyxl(data_only=True)`. When cached values go stale (or never
existed), everything downstream silently breaks.

## The failure mode in one sentence

`openpyxl` writes `.xlsx` files with formulas stored as text strings
and *no cached values*. Anything that consumes the file without
opening and saving it in an actual spreadsheet application sees
`None` where numbers should be.

## How to tell if a file has stale values

1. Open with openpyxl in `data_only=True`.
2. For any cell with a formula, `cell.value` is the cached value if
   one was stored, or `None` if not.

```python
from openpyxl import load_workbook
wb = load_workbook("file.xlsx", data_only=True)
ws = wb.active
print(ws["B2"].value)  # 42.0 if fresh, None if stale
```

## Engines that *do* recalculate

| Tool | Command | Notes |
|---|---|---|
| LibreOffice (this skill) | `python3 scripts/xlsx_recalc.py file.xlsx` | Headless `soffice --convert-to` of a **copy** with `OOXMLRecalcMode=0` seeded into a throw-away profile ("recalculate always on load"), a self-verification pass on the copy, then only the computed values are written into the original — see [What recalc writes](#what-recalc-writes). |
| Microsoft Excel | Opening and saving the file in the desktop app | Not scriptable without COM/AppleScript. |
| Gnumeric (`ssconvert`) | `ssconvert file.xlsx file.xlsx` | Another GPL CLI option; not as feature-complete as LibreOffice. |
| `xlwings` (Python+Excel) | `xlwings.Book(path).save()` | Requires Excel installed; macOS + Windows only. |

`xlsx_recalc.py` is the recommended path on any machine where
LibreOffice is available.

### Why not a StarBasic macro (LibreOffice 26.2 gotcha)

Until 2026-07 `xlsx_recalc.py` drove a one-shot StarBasic macro
(`macro:///Standard.Module1.RecalcAndSave`) installed into a second
user profile passed via `-env:UserInstallation=`. LibreOffice 26.2
broke that silently, twice over:

1. Only the FIRST `-env:UserInstallation=` on the command line is
   honoured — the macro was installed into a profile LibreOffice
   never read.
2. Even with the macro in the right profile, cold (fresh) profiles
   drop the CLI `macro:///` dispatch during first-run initialisation.

In both cases `soffice` exits 0, so the script reported success while
every formula cell stayed `None`. The `--convert-to` path has neither
failure mode, and the script now verifies its output at the XML level
(at least one formula cell must carry a cached `<v>`) and exits
non-zero otherwise — the total silent no-op that shipped on 26.2
cannot pass unnoticed again. Do not reintroduce `macro:///`-based
flows for xlsx work.

Note for plain `--convert-to` users: LibreOffice's DEFAULT load mode
keeps whatever cached values are already in the file, so a stale
(wrong) cache survives an un-seeded conversion. The `OOXMLRecalcMode=0`
profile seed is what forces a true recalculation.

## Engines that do *not* recalculate

- `pandas.read_excel` — just reads the cached value. If none exists,
  `NaN`.
- `openpyxl` on its own — never computes formulas.
- `xlsxwriter` — write-only, no recalc.

## Common symptoms

| Symptom | Root cause |
|---|---|
| "My pivot table shows no data." | Cached values are None; pivot source is formulas. Run `xlsx_recalc.py`. |
| "My chart looks empty." | Same. |
| "`pandas.read_excel` returns NaN for formula columns." | Same. |
| "Two consecutive runs of openpyxl code keep the old cached values." | openpyxl preserves whatever cache was in the file on read; it doesn't update it on save. Run `xlsx_recalc.py` after any write. |

## Performance of `xlsx_recalc.py`

Rule of thumb: 1–3 seconds of overhead for launching LibreOffice plus
~20ms per thousand cells of actual recalc. For files up to ~50k cells
the script finishes in under five seconds. For larger sheets consider
increasing `--timeout` and running it as a single pass over a batch
of files rather than per-file.

## Error cells after recalc

`xlsx_recalc.py --scan-errors` reports cells containing `#REF!`,
`#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`, `#NUM!`, or `#NULL!`. Any of
these in a model you are about to ship is usually a red flag —
investigate before delivering.

## Cross-sheet reference syntax

Excel/OOXML uses `!` (not `.`) as the sheet-to-cell separator. A
formula pointing at another sheet reads `=Sheet1!A1`, not `Sheet1.A1`
or `'Sheet 1'.A1` (the latter two are LibreOffice Calc's native syntax
and *only* render correctly inside `.ods`; writing them into an
`.xlsx` yields `#NAME?` after recalc). When the sheet name contains a
space, punctuation, or begins with a digit, wrap it in single quotes:
`='Sheet With Space'!A1` or `='Q1 2024'!B2`. `openpyxl` does not
rewrite this for you — emit the quoted form from the start.

## What recalc writes

LibreOffice recalculates a **copy** in a temp directory. Only the
values it computed go into your workbook: for each formula cell, the
`<v>` element and the cell's `t` attribute. Every other byte of the
worksheet parts, and every other part of the package, is copied
unchanged — styles, charts, drawings, legacy and threaded comments,
the person list, data validation, conditional formats, defined names.
Cells of an array formula's range that the file has no `<c>` element
for are added, with their value and no style. Every write goes through
a temp file and `os.replace`, so a failed run leaves the destination
as it was.

Measured on 2026-11-28 (LibreOffice 26.2.4.2) on a workbook built by
this skill — formulas, a defined name, a data validation, a data-bar
format, a chart from `xlsx_add_chart.py` and a threaded comment from
`xlsx_add_comment.py --threaded`: 16 of 17 package parts came back
byte-identical; `xl/worksheets/sheet1.xml` differed only in the `<v>`
of its 8 formula cells. Before this change (WI-035) the script replaced
the workbook with LibreOffice's output, which deleted
`xl/threadedComments1.xml` and `xl/persons/personList.xml` and
rewrote the sheet (2 462 → 5 553 bytes), `styles.xml` and the chart.

**`not_computed`.** Some formulas keep the value they held, and
`--json` lists them under `not_computed` (the human output prints
them too):

- a formula that reads another workbook (`='[1]Returns Analysis'!$B$2`,
  or a defined name that resolves to one). The `[1]` names a separate
  file that is rarely present, so whatever LibreOffice computes for it
  is not trusted. After an openpyxl save such a cell holds nothing
  until Excel opens the file; read the original with `data_only=True`
  for its number;
- a formula LibreOffice evaluates to `#NAME?` — a function it lacks,
  see the table below — while the file held a non-error value (Excel
  computed it). Without a previous value, LibreOffice's `#NAME?` is
  written and `--scan-errors` reports it.

A formula that depends on a `not_computed` cell gets LibreOffice's
value, usually `#NAME?`. `--scan-errors` reports that cell. Leave the
formula as it is and tell the user that Excel will compute it.

**Fallback.** The workbook is written as LibreOffice re-saved it — the
pre-WI-035 behaviour, so threaded comments, slicers and other parts
LibreOffice drops are lost — with a `Note:` on stderr and
`"rewritten_by_libreoffice"` in `--json` output when the values cannot
be spliced in: the input's macro-enabled state differs from the output
extension (`.xlsm` → `.xlsx`, or `.xlsx` → `.xlsm`), a worksheet part is
not UTF-8 or declares a DTD, or the package is Strict OOXML.

Still validate the file before and after with `office/validate.py` if
the workbook is important — the structural checks are fast.

## Formulas LibreOffice evaluates differently (measured 2026-11-28)

openpyxl writes the formula string into the XML **verbatim**, and Excel
stores every post-2007 function name with a prefix (its UI hides it).
All results below are from `xlsx_recalc.py` on LibreOffice 26.2.4.2,
on formulas written by openpyxl 3.1.5 into cells with no cached value.

| Formula as written | Result | Rule |
|---|---|---|
| `TEXTJOIN(…)`, `CONCAT(…)`, `IFS(…)`, `SWITCH(…)`, `MAXIFS(…)`, `MINIFS(…)`, `XLOOKUP(…)` — bare | `#NAME?` | Write the prefix: `_xlfn.TEXTJOIN`, `_xlfn.CONCAT`, `_xlfn.IFS`, `_xlfn.SWITCH`, `_xlfn.MAXIFS`, `_xlfn.MINIFS`, `_xlfn.XLOOKUP` — each evaluated correctly. |
| `_xlfn.XLOOKUP`, `_xlfn.XMATCH`, `_xlfn.LET` (`_xlpm.` parameters), `_xlfn.TEXTBEFORE` | correct value | Usable on LibreOffice 26.2. Upstream (anthropics/skills) reports `#NAME?` for them on an older LibreOffice — not measured here; Excel 2019 and earlier lack them. |
| `_xlfn._xlws.SORT`, `_xlfn.UNIQUE`, `_xlfn._xlws.FILTER`, `_xlfn.SEQUENCE`, `_xlfn.TEXTSPLIT`, `_xlfn.VSTACK`, `_xlfn.TAKE` | first element only | These spill. openpyxl writes no spill metadata, so only the formula's own cell gets a value (`SORT(B1:B4)` → `1` in D1, D2:D4 stay empty) and `--scan-errors` reports nothing. Sort, filter and de-duplicate in Python, or use `INDEX`/`MATCH`. |
| `_xlfn.REGEXTEST`, `_xlfn.GROUPBY`, `_xlfn.PERCENTOF`, `_xlfn.TRIMRANGE`, `_xlfn.IMAGE`, `_xlfn.ARRAYTOTEXT` | `#NAME?` | LibreOffice 26.2 lacks them. In a file Excel computed, recalc keeps their values as `not_computed`. |
| `_xlfn.LAMBDA(_xlpm.x,_xlpm.x+1)(2)` | `#VALUE!` | Immediately invoked LAMBDA is not evaluated. |
| `SUM(B1:B4` — missing `)` | computes `11`, **no error** | LibreOffice closes the bracket; the malformed formula stays in the file as written, and Excel may offer to repair it. Count the brackets yourself. |
| `ROUND(B1)` — too few arguments | computes `3`, no error | Same: Excel rejects what LibreOffice accepts. |

Prefer Excel-2007-era functions (`SUMIFS`, `INDEX`, `MATCH`,
`IFERROR`, `SUMPRODUCT`) when the file must compute the same
everywhere. A green recalc proves that the formulas *evaluate*, not
that they are *right*: an off-by-one range yields a clean file with
wrong numbers, so check two or three cells by hand before building out
a grid.
