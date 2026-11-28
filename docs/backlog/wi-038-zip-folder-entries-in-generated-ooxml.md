---
id: WI-038
type: work-item
status: done
opened_at: 2026-11-28
slug: wi-038-zip-folder-entries-in-generated-ooxml
effort: S
value: 'generated .docx/.pptx contain only part entries, as Office writes them; validate.py reports packages that do not'
source: anthropics/skills upstream comparison 2026-11-28 (commits 1780c5e and e4bb5d9, docx SKILL.md and office/validate.py folder_entries)
resolved_at: 2026-11-28
resolved_by: '_zip_parts_only.js (docx master, identical copy in pptx) in md2docx.js, html2docx.js, md2pptx.js, outline2pptx.js; office/validate.py folder-entry warning; tests test_docx_writer_package, test_pptx_writer_package, office/tests/test_validate_output'
---

# WI-038 — generated .docx/.pptx carry ZIP folder entries

> **Resolution.** Done 2026-11-28. All four writers produce zero folder entries; `office/validate.py` prints one `WARN:` naming the count and `zip -d <file> '*/'` (an error under `--strict`). pptxgenjs 4.0.1 still writes folder entries, so the repack stays needed after WI-041's upgrade.

## Verdict

docx-js and pptxgenjs write through JSZip, which adds a ZIP entry for every folder. Measured on
2026-11-28 on a five-line Markdown file:

| Writer | Folder entries |
|---|---|
| `md2docx.js` | 4 (`word/`, `word/_rels/`, `docProps/`, `_rels/`) |
| `md2pptx.js` | 19 |

An OPC package consists of parts; folder entries are not parts. Upstream reports that Word
refused such a file when it was opened through a cloud co-editing service and now strips them
(`zip -d out.docx '*/'`) and warns about them in `validate.py`. That refusal was not reproduced
here; the entries are present either way, and removing them costs nothing.

## Fix

- Node writers (`md2docx.js`, `html2docx.js`, `md2pptx.js`, `outline2pptx.js`): repack the
  generated buffer without folder entries before writing the file (JSZip, already a dependency
  of both skills).
- `office/validate.py`: a warning naming the number of folder entries and the fix.

## Acceptance

- The four writers produce packages with zero folder entries; their E2E tests assert it.
- `office/validate.py` warns on a package with folder entries and is silent on one without.
- `office/` change replicated per CLAUDE.md §2.
