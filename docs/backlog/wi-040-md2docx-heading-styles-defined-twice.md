---
id: WI-040
type: work-item
status: done
opened_at: 2026-11-28
slug: wi-040-md2docx-heading-styles-defined-twice
effort: S
value: 'md2docx output has one definition per heading style, and headings stay with the paragraph that follows'
source: anthropics/skills upstream comparison 2026-11-28 (commit 1780c5e, docx SKILL.md heading gotcha and validators/docx.py validate_style_ids)
resolved_at: 2026-11-28
resolved_by: '_docx_heading_styles.js passed as styles.default.heading1-6 in md2docx.js and html2docx.js; md2docx maps ##### and ###### to Heading5/6; tests/test_docx_writer_package.py'
---

# WI-040 — md2docx: Heading1–3 defined twice, no keepNext

> **Resolution.** Done 2026-11-28. Scope widened: `html2docx.js` carried the same duplicate Heading1–3 block. Every style id is now defined once, Heading1–6 carry `keepNext` and `keepLines`, Heading1–3 keep size, weight, font and spacing. LibreOffice renders `examples/fixture-simple.md` pixel-identical before and after (it also applied the last definition), so the docx visual golden does not change.

## Verdict

`md2docx.js` declares `Heading1`–`Heading3` in `styles.paragraphStyles`. docx-js also writes its
built-in `Heading1`–`Heading6`, so `word/styles.xml` (measured 2026-11-28) holds **two**
`<w:style w:styleId="Heading1">` (and 2, 3). Word applies the last definition, which is the
script's, so the visible result is as intended; the package is still invalid by the
one-id-one-style rule, and a reader that takes the first definition renders the docx-js default
(blue `2E74B5`, no font). Upstream added a validator check for exactly this case.

Also:

- no heading style sets `keepNext`, so a heading can end a page with its text on the next one;
- `####` and deeper map to `Heading4` with the docx-js default style (no font, no spacing).

## Fix

Style headings through the docx-js `styles.default.heading1` … `heading6` (and `title`)
properties instead of `paragraphStyles` with the same ids: each with its font, size, bold,
`spacing.before`/`after`, `keepNext: true` and `keepLines: true`.

## Acceptance

- `word/styles.xml` of an `md2docx.js` output defines each style id once (test).
- Heading1–6 carry `w:keepNext`; Heading1–3 keep their current size, weight, font and spacing.
- docx E2E passes; visual golden unchanged or regenerated with a note.
