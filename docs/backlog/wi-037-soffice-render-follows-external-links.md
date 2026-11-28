---
id: WI-037
type: work-item
status: done
opened_at: 2026-11-28
slug: wi-037-soffice-render-follows-external-links
effort: M
value: 'rendering an untrusted .docx/.pptx/.xlsx no longer pulls local or remote files into the PDF/PNG'
source: anthropics/skills upstream comparison 2026-11-28 (commit e4bb5d9, office/soffice.py _without_outside_links)
resolved_at: 2026-11-28
resolved_by: '_outside_links.py (new, docx master, replicated with preview.py to xlsx/pptx/pdf) used by _soffice.run() and preview.py; tests/test_outside_links.py; replication protocol in CLAUDE.md, AGENTS.md, GEMINI.md, docs/CONTRIBUTING.md'
---

# WI-037 — LibreOffice render follows the external links of an untrusted document

> **Resolution.** Done 2026-11-28. Measured before the fix: LibreOffice also fetched an `http://127.0.0.1:<port>/x.png` picture (2 GET requests) and embedded it, so the cut is by relationship type (hyperlinks kept), not by scheme. 17 tests: unit rules (file, http, UNC, scheme-in-Internal, broken and DTD `.rels`, namespace, untouched input) and three LibreOffice renders — `_soffice.convert_to` and `preview._convert_via_soffice` embed no image, a loopback server receives no request, the external hyperlink is still in the PDF. With the cut disabled the render tests fail.

## Verdict

When LibreOffice draws a document (`--convert-to pdf`), it loads the targets of the package's
external relationships. Measured on 2026-11-28 (LibreOffice 26.2.4.2): a `.docx` whose picture
is `<a:blip r:link="rId5"/>` with
`<Relationship Id="rId5" Type="…/image" Target="file:///…/local_secret.png" TargetMode="External"/>`,
converted with `_soffice.convert_to(..., "pdf")`, produced a PDF that embeds that local file
(`pdfimages -list`: one 64×64 RGB image).

Consequences for an agent that previews documents from other parties:

- local file inclusion: any image file readable by the user lands in the rendered PDF/PNG;
- network fetches during rendering (an `http://` target, a UNC path `\\host\share` on Windows).

Render paths affected:

- `_soffice.py` `convert_to()` / `run()` — `pptx_to_pdf.py`, `pptx_thumbnails.py`, docx/xlsx
  conversions (docx/xlsx/pptx copies).
- `preview.py` — calls `soffice` directly, not through `_soffice.py` (docx/xlsx/pptx/pdf copies).

## Fix

A shared, stdlib-only helper replicated with `preview.py` (docx master → xlsx, pptx, pdf):

- Before a **drawn** output (pdf, png, jpg, svg, …), copy the package to a temp directory and
  rewrite every `.rels` relationship with `TargetMode="External"` whose type is not
  `…/hyperlink` to `Target="about:blank"`. Hyperlinks stay (they are not fetched while drawing
  and must keep working in the PDF). An unparseable `.rels` part is replaced by an empty
  `<Relationships/>`.
- Leave the input untouched; if nothing needs rewriting, use the input as is.
- Conversions to a document format (docx → docx accept-changes, xlsx recalc) are not drawn and
  keep their links.

Differs from upstream, which keeps every `http(s)`/`mailto` external target: this keeps
hyperlinks by **type** instead, so remote pictures are cut too. Honest scope: field codes that
fetch by themselves (`INCLUDEPICTURE`, `INCLUDETEXT`) are not relationships and are not covered.

## Acceptance

- The fixture above renders without the linked image through both `_soffice.convert_to` and
  `preview.py`; a hyperlink to an external URL is still a link annotation in the PDF.
- Regression tests for both paths; replicated files `diff -q` clean; CLAUDE.md, GEMINI.md and
  CONTRIBUTING list the new helper in the 4-skill replication set.
