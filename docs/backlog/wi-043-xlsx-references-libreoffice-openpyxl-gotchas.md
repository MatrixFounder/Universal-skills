---
id: WI-043
type: work-item
status: done
opened_at: 2026-11-28
slug: wi-043-xlsx-references-libreoffice-openpyxl-gotchas
effort: S
value: 'the xlsx references name the formula and openpyxl traps upstream documents, verified on this machine''s LibreOffice'
source: anthropics/skills upstream comparison 2026-11-28 (commit 1780c5e, xlsx SKILL.md)
resolved_at: 2026-11-28
resolved_by: 'formula-recalc-gotchas.md ''Formulas LibreOffice evaluates differently (measured 2026-11-28)'' and openpyxl-vs-pandas.md ''openpyxl traps'', each reproduced on LibreOffice 26.2.4.2 / openpyxl 3.1.5; SKILL.md links'
---

# WI-043 — xlsx references: LibreOffice and openpyxl gotchas are missing

> **Resolution.** Done 2026-11-28. Reproduced here: bare TEXTJOIN/CONCAT/IFS/SWITCH/MAXIFS/MINIFS/XLOOKUP → `#NAME?`, `_xlfn.` forms evaluate (XLOOKUP, XMATCH, LET, TEXTBEFORE included); SORT/UNIQUE/FILTER/SEQUENCE/TEXTSPLIT/VSTACK/TAKE fill only their own cell; REGEXTEST, GROUPBY, PERCENTOF, TRIMRANGE, IMAGE, ARRAYTOTEXT → `#NAME?`; openpyxl drops a text box and `xl/slicers/`; rich text flattens without `rich_text=True`; formula cells stay `General`; `DateAxis` keeps `crossAx 10` until set to 500. New: `=SUM(B1:B4` computes with no error and stays malformed in the file. Attributed to upstream, not reproduced: an older LibreOffice lacking XLOOKUP/LET, and Excel's repair prompt.

## Verdict

The upstream xlsx skill now documents traps that `skills/xlsx/references/` does not mention
(`grep` 2026-11-28 finds no `_xlfn`, `XLOOKUP`, `spill`, `slicer`, `rich_text`):

- post-2007 functions must be written with the `_xlfn.` prefix (openpyxl writes the formula
  verbatim; written bare they evaluate to `#NAME?`);
- dynamic-array functions (`SORT`, `FILTER`, `UNIQUE`, `SEQUENCE`, …) fill only the top-left
  cell of their range in a file without spill metadata, which openpyxl cannot write;
- saving with openpyxl drops text boxes, shapes and slicers of an uploaded workbook;
- partly bold or italic cell text is flattened unless `load_workbook(rich_text=True)`;
- every new formula cell needs its own `number_format`;
- a `DateAxis` chart needs `y_axis.crossAx = 500`.

Upstream statements about which functions LibreOffice lacks describe upstream's runtime, not
this machine: here `_xlfn.XLOOKUP` evaluated correctly on LibreOffice 26.2.4.2 (2026-11-28).
Every statement added must therefore be checked on the local LibreOffice first.

## Fix

Add a section to `references/formula-recalc-gotchas.md` (formula traps) and to
`references/openpyxl-vs-pandas.md` (openpyxl traps), each claim measured on LibreOffice 26.2 /
openpyxl 3.1.5 with the measurement date. Link both from `SKILL.md` where recalc and openpyxl
are introduced.

## Acceptance

- Each documented trap carries a reproduction that was run; claims that did not reproduce are
  either left out or stated as upstream-only.
- `validate_skill.py skills/xlsx` exits 0.
