---
id: WI-036
type: work-item
status: done
opened_at: 2026-11-28
slug: wi-036-redlining-false-positives-paragraph-insert-and-moves
effort: M
value: 'office/validate.py --compare-to passes correctly tracked redlines instead of flagging the most common tracked change'
source: anthropics/skills upstream comparison 2026-11-28 (commit 1780c5e, office/validators/redlining.py)
resolved_at: 2026-11-28
resolved_by: 'office/validators/redlining.py: w:moveFrom/w:moveTo as deletion/insertion, inserted paragraph marks joined per part (_join_inserted_marks); office/tests/test_redlining.py TestRedliningParagraphMarksAndMoves; replicated to xlsx/pptx'
---

# WI-036 — redlining validator: false positives on a tracked paragraph insertion and on native moves

> **Resolution.** Done 2026-11-28. Nine tests: tracked new paragraph (both XML forms Word writes), tracked split, tracked paragraph deletion and tracked native move pass; each control with one untracked edit fails; move containers count for author coverage. The three fixtures of this record now give: pass, pass, `Unmarked rewrite`. `office/tests/test_redlining.py` was not run by CI before; `skills/docx/scripts/tests/test_e2e.sh` now runs it.

## Verdict

`office/validators/redlining.py` reconstructs the original text of the edited document
paragraph by paragraph and compares it with the original. Two correctly tracked edits are
reported as untracked:

| Edited document (tracked correctly) | Reported |
|---|---|
| New paragraph: `<w:pPr><w:rPr><w:ins/></w:rPr></w:pPr>` + runs inside `<w:ins>` | `Unmarked insertion around paragraph 2: … ''` |
| Paragraph moved with Word's move tracking: `<w:moveFrom>` at the old place, `<w:moveTo>` at the new one | `Unmarked insertion around paragraph 1: … 'Gamma paragraph.'` |
| Control: text changed without `<w:ins>`/`<w:del>` | `Unmarked rewrite` (correct) |

Measured on 2026-11-28 with hand-built fixtures. Causes:

1. A paragraph whose mark is inserted did not exist in the original, but the reconstruction
   still emits it as an (empty) line, so the diff sees one extra line.
2. `w:moveFrom` / `w:moveTo` are not handled: text under both is treated as plain text, so the
   moved paragraph appears twice in the reconstruction.

The same root as (1) applies to a tracked paragraph split (inserted mark inside an existing
paragraph): the reconstruction shows two lines where the original had one.

`office/tests/test_redlining.py` covers only insertions inside a paragraph.

## Fix

- Treat `w:moveFrom` like `w:del` (original only) and `w:moveTo` like `w:ins` (edited only),
  including their paragraph-mark forms in `w:pPr/w:rPr`.
- When a paragraph's mark is inserted (`w:pPr/w:rPr/w:ins` or `w:moveTo`), the original view
  joins that paragraph with the next one; a paragraph whose mark and runs are all inserted
  contributes nothing to the original view.
- Tests first: tracked new paragraph, tracked paragraph split, tracked move, and a control
  untracked edit next to each.

## Acceptance

- The three cases above: the two tracked ones pass, the untracked control fails.
- All existing `test_redlining.py` cases still pass.
- Change made in `skills/docx/scripts/office/` and replicated to xlsx/pptx per CLAUDE.md §2.
