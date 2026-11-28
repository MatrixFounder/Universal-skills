# openpyxl vs pandas: when to reach for which

Both libraries read and write `.xlsx`. They have different sweet
spots, and mixing them correctly is what most "why doesn't my number
show up" problems come down to.

## `pandas.read_excel` / `DataFrame.to_excel`

Strengths:
- Fast, vectorised, handles large tabular data with a one-liner.
- Great for ETL: pivot, filter, join, export.
- Preserves numeric types out of the box.

Weaknesses:
- `to_excel` discards most formatting. Fonts, colours, borders, number
  formats, and column widths are lost.
- Formulas can only be written as strings (identical to openpyxl), but
  with `to_excel` you don't get structured access to `cell.value =
  "=SUM(A1:A10)"`.
- Merged cells and multi-level headers are fragile; reading a file
  that Word-style-merges the first two rows often yields `NaN` in
  places you don't expect.

Rule of thumb: use pandas for "ingest a CSV, reshape, write a simple
tabular .xlsx". The moment someone asks for colour coding, a frozen
header, or a chart, switch to openpyxl.

## `openpyxl` (writing)

Strengths:
- Full control over styling: fonts, fills, borders, number formats.
- Named styles, merged cells, freeze panes, auto-filter, conditional
  formatting, data validation, charts, images.
- You can write formulas as plain strings (`cell.value = "=A1+B1"`) —
  LibreOffice or Excel will recalculate them on next open. For
  headless recalc use `xlsx_recalc.py`.

Weaknesses:
- Verbose for large tabular loads. A 10k-row spreadsheet takes tens of
  seconds with `ws.append(row)`.
- Writes formulas as strings only; the cached numeric value is always
  None until a spreadsheet engine opens and saves the file.

## `openpyxl` (reading)

Two modes:

- Default: reads formulas as strings. `cell.value` for a formula cell
  returns `"=SUM(A1:A10)"`.
- `data_only=True`: reads the *last cached value*. If the file was
  last saved by Excel or LibreOffice, you get numbers. If the file was
  last saved by openpyxl itself, you get `None`.

`xlsx_validate.py` uses `data_only=True` on purpose — a file saved by
openpyxl without a recalc pass will show as "no errors" because every
cell is `None`. The `--fail-empty` flag catches that situation.

## The `data_only=True` destruction trap

`load_workbook(path, data_only=True)` loads the cached numeric values
only — the returned workbook contains **no formulas**. If you then
call `wb.save(path)` on that workbook, every formula is permanently
gone from the file, replaced by the cached numbers (or by `None` if no
cache existed). This silently destroys weeks of modelling work.

Rule: only pass `data_only=True` when you are strictly reading. For
any code path that may save, use the default `data_only=False`, which
preserves formula strings intact. Treat `data_only=True` as
read-only-from-here-on — never hand that workbook object to code that
could call `.save()`.

## DataFrame-to-Excel index off-by-one

`pandas` DataFrames are 0-indexed; `openpyxl` worksheets are 1-indexed,
and conventionally row 1 holds the header. DataFrame row 5 lands on
Excel row 6 when written with `index=False` and no header, or row 7
when headers are present. When you compute a formula range from
pandas positions, account for both offsets:

```python
excel_row = df_row + 2   # +1 for 1-indexing, +1 for header row
cell = ws.cell(row=excel_row, column=1, value=f"=SUM(B2:B{excel_row-1})")
```

Skipping the header offset is the single most common bug in
pandas-feeding-openpyxl pipelines: the resulting formula range is one
row short and silently drops the last data row from every sum.

## Common mixed-use pattern

```python
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill

df = pd.read_csv("input.csv", dtype=str, keep_default_na=False)
df.to_excel("tmp.xlsx", index=False, engine="openpyxl")

wb = load_workbook("tmp.xlsx")
ws = wb.active
for cell in ws[1]:
    cell.font = Font(bold=True)
    cell.fill = PatternFill("solid", fgColor="F2F2F2")
ws.freeze_panes = "A2"
wb.save("styled.xlsx")
```

`csv2xlsx.py` does essentially this in a single pass. Use the script
when it covers the case; inline code when you need something more
specific (multi-sheet, conditional formatting, charts).

## Never use `xlsxwriter` and `openpyxl` on the same file

`xlsxwriter` is another popular library — it creates `.xlsx` but
cannot read or modify them. If you accidentally open an
`xlsxwriter`-created file with `openpyxl`, and save it, you'll lose
some formatting because the two libraries track styles slightly
differently. Pick one library for the lifetime of the file.

## Preserving text vs number semantics

Leading zeros and long numeric IDs (credit card numbers, phone
numbers, account numbers) must stay as strings, or Excel silently
turns them into scientific notation. `csv2xlsx.py` detects this by
checking whether the first non-empty value in a column starts with a
zero and keeps the whole column as text if so. If you write your own
converter, either pass `dtype=str` to `pandas.read_csv` for the
affected columns, or set `cell.number_format = "@"` (text format) in
openpyxl.

## openpyxl traps (measured on openpyxl 3.1.5, 2026-11-28)

Each item below was reproduced on this machine on 2026-11-28; how it
looks in Excel itself was not checked here (the LibreOffice preview
hides several of these).

- **Saving a workbook someone gave you drops its text boxes, shapes and
  slicers.** A text box (`<sp>` in `xl/drawings/drawing1.xml`) and an
  `xl/slicers/slicer1.xml` part were both gone after
  `load_workbook(p).save(q)`; the chart in the same drawing survived.
  Before saving an upload, look for `<xdr:sp ` or `<sp ` in
  `xl/drawings/*.xml` and for an `xl/slicers/` part. If you find
  either, tell the user, or edit the sheet XML directly
  (`office/unpack.py` → edit → `office/pack.py`).
- **Partly bold or italic cell text is flattened.** A cell holding
  `plain ` + **`bold`** loads as the `str` `'plain bold'`, and saving
  that workbook writes it back as plain text, so the bold is gone for
  good. `load_workbook(p, rich_text=True)` returns a `CellRichText`
  and keeps the runs.
- **A formula never gets a number format.** `ws["A1"] =
  "=DATE(2024,1,1)"` leaves `number_format` at `General`, so the date
  shows as `45292` and `=0.3` shows as `0.3`, not `30%`. A Python
  `datetime.date` value does get `yyyy-mm-dd`. Set `number_format` on
  every new formula cell.
- **Charts state too little.** openpyxl 3.1 writes no `delete="0"` on
  the axes, no `roundedCorners="0"` and no `overlay="0"` on the legend
  and the title. `xlsx_add_chart.py` sets all of them; a chart you
  build yourself needs `chart.roundedCorners = False`,
  `chart.legend.overlay = False`, `chart.title.overlay = False` (when
  it has a title) and, for charts with axes, `chart.x_axis.delete =
  False` and `chart.y_axis.delete = False`.
- **A `DateAxis` leaves the value axis pointing at an axis that does
  not exist.** With `chart.x_axis = DateAxis()` the date axis gets
  `axId 500`, but the value axis keeps `crossAx 10`, the id of the text
  axis that was replaced. Set `chart.y_axis.crossAx = 500`. Upstream
  (anthropics/skills) reports that Excel otherwise offers to repair the
  file.
