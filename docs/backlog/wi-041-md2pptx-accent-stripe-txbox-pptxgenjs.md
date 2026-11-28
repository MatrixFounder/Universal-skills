---
id: WI-041
type: work-item
status: open
opened_at: 2026-11-28
slug: wi-041-md2pptx-accent-stripe-txbox-pptxgenjs
effort: M
value: 'md2pptx decks drop the two decorations upstream now calls a hallmark of AI-generated slides, read as text boxes to screen readers, and build on the current pptxgenjs'
source: anthropics/skills upstream comparison 2026-11-28 (commit 1780c5e, pptx SKILL.md Avoid list and pptxgenjs gotchas)
---

# WI-041 — md2pptx: accent stripe and title underline, no txBox, pptxgenjs 3.12

> **Progress 2026-11-28 — implemented, one acceptance step left.** `md2pptx.js` no longer draws the left-edge stripe, the title rule or the quote side line (the quote sits on a `quoteFill` tint `EFF6FF`: 4.75:1 for the quote colour, where `accentLight` gave 4.24:1); `outline2pptx.js` no longer draws its header bar and title rule; every `addText` carries `isTextBox: true`; pptxgenjs `^4.0.1` (release notes 3.12→4.0.1: no change to the API used; CJS `require` resolves through the new `exports` map), jszip `^3.10.2`; `design-principles.md` §"No decorative bars or stripes"; `tests/test_pptx_writer_package.py`. pptx E2E 50/0. **Left:** the visual golden `tests/visual/goldens/pptx/fixture-slides.png` changes by design and must be regenerated with the `update_goldens` `workflow_dispatch` after push (ImageMagick is absent on this Mac, so the local compare was skipped); close this record when that lands.

## Verdict

1. `md2pptx.js` draws a vertical accent bar on every slide (`drawAccentStripe`) and a short bar
   under every title. Upstream's pptx guidance now lists both under "NEVER": accent lines under
   titles and decorative stripes along a slide edge "read as AI-generated filler".
   `references/design-principles.md` §"Accent-bar overlays" presents the left-edge bar as a
   common motif.
2. `addText` is called without `isTextBox: true`, so the shapes lack `txBox="1"` and screen
   readers announce them as graphics (upstream gotcha; no visual change).
3. `package.json` pins `pptxgenjs ^3.12.0` (installed 3.12.0); the current release is 4.0.1
   (`npm view pptxgenjs version`, 2026-11-28).

## Fix

- Remove the stripe and the title underline; the title keeps its accent colour, so slides keep
  a visual anchor through colour and whitespace.
- Pass `isTextBox: true` on every non-placeholder `addText` in `md2pptx.js` and
  `outline2pptx.js`.
- Upgrade to pptxgenjs 4.0.1 (lockfile), after reading its changelog for breaking changes; keep
  3.12 only if 4.x breaks a requirement, and say which.
- Rewrite `design-principles.md` §"Accent-bar overlays" into an "Avoid" note.

## Acceptance

- No full-height or under-title bar shapes in a generated deck; text shapes carry `txBox="1"`.
- pptx E2E passes on the upgraded library.
- The visual golden `tests/visual/goldens/pptx/fixture-slides.png` changes by design: it is
  regenerated through the `update_goldens` `workflow_dispatch` (Linux baseline), not on macOS.
