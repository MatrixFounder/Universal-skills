---
id: WI-039
type: work-item
status: done
opened_at: 2026-11-28
slug: wi-039-xlsx-add-chart-explicit-axes-frame-legend
effort: S
value: 'charts from xlsx_add_chart.py show their axes and a square frame in Excel, not only in the LibreOffice preview'
source: anthropics/skills upstream comparison 2026-11-28 (commit 1780c5e, xlsx SKILL.md openpyxl gotchas)
resolved_at: 2026-11-28
resolved_by: 'xlsx_add_chart.py _state_excel_defaults (roundedCorners, legend/title overlay, axis delete=0 on bar/line); tests/test_xlsx_add_chart_xml.py'
---

# WI-039 — xlsx_add_chart: axes, frame and legend left to Excel's defaults

> **Resolution.** Done 2026-11-28. The chart XML of bar and line charts now carries `<c:delete val="0"/>` on both axes; all three types carry `roundedCorners val="0"` and `overlay val="0"` on legend and title. Excel rendering itself was not checked.

## Verdict

`xlsx_add_chart.py` builds the chart with openpyxl 3.1.5 defaults. The written
`xl/charts/chart1.xml` (measured 2026-11-28, bar chart with title) has:

- no `<c:delete val="0"/>` on `catAx`/`valAx` — openpyxl 3.1 no longer writes it, and Excel then
  hides the axes;
- no `<c:roundedCorners val="0"/>` — Excel draws a rounded frame;
- no `<c:overlay val="0"/>` on the legend and the title — Excel may draw them over the plot.

The LibreOffice preview does not show these differences, so `preview.py` cannot catch them.
The Excel rendering was not checked here; the XML matches the upstream gotcha list and the
known openpyxl 3.1 behaviour.

## Fix

In `xlsx_add_chart.py`, for every chart: `chart.roundedCorners = False`;
`chart.legend.overlay = False` when a legend exists; title `overlay = False` when a title is
set; for bar and line charts `x_axis.delete = False` and `y_axis.delete = False`.

## Acceptance

- The chart XML of bar, line and pie charts contains the elements above (axes only for bar and
  line); a unit test asserts it.
- Existing xlsx tests pass.
