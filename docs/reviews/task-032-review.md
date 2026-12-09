# Review: TASK 032 `vsdx-skill`

| Field | Value |
| :--- | :--- |
| Date | 2026-12-09 |
| Reviewer | Task Reviewer (agent, read-only) |
| Status | BLOCKING |
| Tree fingerprint | `f765377dfdd2` (quoted from the brief; this role cannot compute one) |
| Artifact | `docs/TASK.md`, base revision `9208d2b`; archived as `docs/tasks/task-032-vsdx-skill.md` |

## 1. General assessment

What the TASK has:
- **RTM:** 11 requirements with 3–6 sub-features each.
- **Use cases:** four, each with every section.
- **Decisions and scope:** nine decisions and an explicit out-of-scope list.
- **Acceptance criteria:** 18, carrying measured fixture numbers. AC-1..AC-5 match the measurements I was given.
- **Traceability:** every user request maps to a TASK location (section 5).

Two defects block it:

- **B-1.** On both flowchart fixtures every link resolves as undirected.
  - As a result, `decision-branches` and `unreachable-element` fire on every decision and every element.
  - AC-7 is computed by the same rule, so it cannot catch this.
- **B-2.** AC-16 verifies the anonymization on shape text only. The fixtures go into the repository.

Nine MAJOR findings follow:
- themed cell values;
- the passport line limit;
- the group rules;
- a gap between attachment and dangling;
- the fragment's page numbering;
- AC-13;
- licence registration;
- the scope of `unreachable-element`;
- geometry checks.

## 2. Evidence

- **Register scan (supplied by the orchestrator):**
  - Result: `0 warn / 0 info — advisory, exit 0`. All 9 detectors are `live`.
  - `sentences: 235, mean 9.4, max 21 (limit 35)`, so the text is not close to the limit.
  - I read all 26 worklist sections for rules 3, 4 and 6 and found no defect.
  - "passport" is defined by R4.1–R4.4. The repository already uses the word: `docs/Manuals/summarizing-meetings_manual.md` line 341.
- **Reference resolver (supplied by the orchestrator):** `OK: 1 of 1 reference(s) in 1 document(s) resolve against the working tree.` and `note: section ordinals — 1 checked (1 passed, 0 failed), 1 NOT examined (no adjacent target)`.
- **Figures:** the TASK has none, so checklist §8 does not apply.
- **What I read:**
  - the probe outputs of the session;
  - the measurement script of the session;
  - style, master and geometry cells of the extracted originals. No private text is reproduced here.
- **NOT RUN:** the compressed parts of the five fixtures; I have no execution tool. B-2 therefore concerns what the TASK verifies, not a confirmed leak.
- **Skipped:** the `skill-session-state` §3 script, which does not apply to a read-only role.

## 3. Comments

### BLOCKING

**B-1. On both flowchart fixtures every link resolves as undirected. `decision-branches` and `unreachable-element` then fire on every decision and every element, and AC-7 cannot detect it.**

- **Location:**
  - R2.1 (line 98);
  - R3.12–R3.13 (lines 127–128);
  - R6 table (lines 168–169) and R6 terms (lines 175, 178);
  - AC-7 (line 352).
- **Text:**
  - R3.13: "no arrows give an undirected link".
  - R6: "fewer than 2 outgoing links" and "has outgoing links and no incoming".
  - AC-7: "a set the test derives from `Connects` and arrow cells".
- **Evidence:**
  - Graph probe, line 3: `arrowheads (BeginArrow,EndArrow): {(None, None): 150}` on flowchart-decisions-a and `{(None, None): 127}` on -b. No connector sets an arrow cell.
  - The original of -a: neither `page1.xml` nor the `Dynamic connector` master contains an `Arrow` cell.
    - The master shape has `LineStyle='3'` (`Normal`).
    - `Normal` has `LineStyle='6'` (`Theme`).
    - `Theme` sets `BeginArrow` and `EndArrow` to `V='0'`.
  - The original of -b has the same master and style chain.
  - So under R2.1 the arrows resolve to 0/0, and R3.13 makes every link undirected.
  - Neither flowchart has a `Start/End` or `Terminator` master (probe, line 1).
- **Consequence under the TASK as written:**
  - No link is outgoing, so `decision-branches` fires on every `Diamond` element: 67 on -a and 51 on -b.
  - No element qualifies as a start element, so `unreachable-element` fires on every element of both pages.
  - AC-7 builds its expected set with the same arrow rule, so it matches that output and passes.
  - The other reading counts an undirected link as outgoing at both ends. It hides a decision that has one incoming and one outgoing link, which is the defect the user asked to find.
- **Fix:**
  - Decide how a link without arrows counts. The decision belongs to the user, because it sets what the third goal reports on the user's own flowcharts.
  - One option, with evidence: read such links begin → end and call it a `drawn` direction. Under that reading the probe finds exactly one entry on each flowchart: `569` and `547`, both Circles (graph probe, line 10).
  - Carry the choice as its own direction value in R3, R4.8 and R5.4. The output then never claims an arrow the diagram does not draw.
  - Replace AC-7 with values measured by an independent probe under the chosen rule: the `decision-branches` set and the `unreachable-element` count on both flowchart fixtures.
  - Add a T-obligation on a synthetic arrowless flow that fails when R6 ignores arrowless links.

**B-2. AC-16 checks shape text only. The other text carriers of a fixture are not verified before the fixtures enter the repository.**

- **Location:** AC-16 (line 361); R11.1–R11.2 (lines 226–227); Files, line 387 (the anonymizer to be committed).
- **Text:** "Every shape text line matches `Текст NNN`, a number, a branch word or a stencil string".
- **Evidence:**
  - The user asked for anonymized copies (request 7).
  - The office-skill source is published for audit (CLAUDE.md §3), and `scripts/sync-plugins.sh` line 35 names the public GitHub repository. A committed string stays in history.
  - The session's own text probe lists text carriers outside shape text:
    - User rows and Property rows;
    - layer names and hyperlinks;
    - `Comment` cells and string literals in formulas;
    - `docProps/*`, `document.xml` and page names.
  - `User.visHeadingText` holds a cached copy of the lane title, with `F='SHAPETEXT(Sheet.7!TheText)'` in the CFF swimlane master.
    - One CFF original carries 3 instance rows of it.
    - R3.19 reads this cell first.
    - If the cache is not scrubbed, the original titles get published, and AC-6 compares them with the anonymized `Function` values.
  - All five fixtures still contain `docProps/core.xml`, `app.xml` and `custom.xml` (seen in the ZIP directory). The originals hold author- and company-type elements in those parts. No thumbnail part remains.
  - AC-16's word classes are undefined. Both flowcharts keep `Выход` (9 and 18 exits, graph probe line 10). It is neither `Текст NNN` nor a number, and the TASK does not say whether it is a "branch word" or a "stencil string".
- **Fix:**
  - Replace AC-16 with a check over every XML part of every fixture, covering:
    - element text;
    - `Name` and `NameU` of shapes, masters and pages, and layer names;
    - every `Cell V` in `User`, `Property` and `Hyperlink` rows and in `Comment` cells;
    - string literals in `F`;
    - `docProps/*`, `windows.xml`, `validation.xml`, and `comments.xml` if present;
    - the absence of `docProps/thumbnail.*`.
  - List the allowed words in the TASK, or name the file that holds them.
  - Require that the provenance `README.md` and the committed anonymizer contain no original string and no original file name.
  - Add a local check against the `tmp19/` originals; CI does not have them.

### MAJOR

**M-1. Cell resolution can end in the literal value `Themed`, and R3.12 and R3.21 have no rule for it.**

- **Location:** R2.1 (line 98), R3.12 (line 127), R3.21 (line 136).
- **Text:** "the instance, its master shape, the style sheet chain"; "the line pattern number".
- **Evidence:**
  - In both flowchart originals, the `Theme` style (ID 6), reached through `Normal`, holds `LinePattern V='Themed'`.
  - Connectors that do not set `LinePattern` themselves — most of them, #89 included — therefore resolve their pattern to `Themed`, not to a number.
  - In both originals the `Connector` style (ID 9) holds its arrows as `V='Themed' F='THEMEVAL()'`. A link that inherits that style has an arrow R3.12 cannot read.
  - The integration map's styles resolve to numbers.
- **Fix:**
  - State the rule. Either resolve themed cells through `visio/theme/theme*.xml` and name what is read, or emit `themed` and record that as a known limit.
  - Say what direction a themed arrow gives.
  - Add an AC on the style column of a flowchart fixture, and a synthetic case with a `THEMEVAL()` arrow.

**M-2. A 30-line passport cannot hold per-page counts for a long document.**

- **Location:** R4.1–R4.3 (lines 141–143); AC-9 (line 354).
- **Text:** "a passport of at most 30 lines"; "per-page counts of elements and links"; "lane titles".
- **Finding:**
  - The number of page lines grows with the page count.
  - Every fixture has one page, so AC-9 cannot detect an overflow.
  - Multi-page files are most likely in UC-1, where the user hands over a pack of files.
- **Fix:**
  - State a truncation rule, for example: the first N pages, then one "K more pages" line, plus a cap on lane titles.
  - Add a synthetic 40-page package to AC-9.

**M-3. The group rules contradict each other and the container rules.**

- **Location:** R3.2 (line 117); R3.5–R3.8 (lines 120–123).
- **Text:**
  - R3.6: "A group is one element unless one of its members has a link end".
  - R3.8: "the texts of members that are not elements".
  - R3.5: "that has text or link ends".
- **Finding:**
  - R3.8 assumes a group element that has element members, which R3.6 rules out.
  - When a member has a link end, no rule says whether the group stays an element, or where its other members' text goes.
  - R3.6 has no text or link condition, so a textless decorative group becomes an element, which contradicts R3.5.
  - R3.6 does not exempt containers. In both CFF fixtures the swimlanes and the CFF container are groups.
  - No AC states the elements expected from any group case, and the integration map has 34 groups.
- **Fix:**
  - Write one ordered rule set:
    1. Containers and structure shapes are classified first.
    2. A group is an element when it, or a member that is not an element, has text or a link end.
    3. A member with a link end is an additional element.
    4. The text of members that are not elements joins the nearest group element.
  - Add expected outputs for the group cases R11.3 builds.

**M-4. A loose end next to an element without text is neither attached nor dangling.**

- **Location:** R3.14 (line 129); R6 `dangling-end` (line 166).
- **Text:** "the smallest element with text whose box lies within 0.15 in"; "no glue and no element within 0.15 in".
- **Finding:**
  - Take an end within 0.15 in of elements that have no text, and of no element that has text.
  - It fails R3.14 and also fails the `dangling-end` condition.
  - R4.8 and R5.4 then have no attachment value for it.
  - Entry `569` on flowchart-decisions-a is such an element: a Circle with no text.
- **Fix:**
  - Define `dangling-end` as "no glue and not attached by R3.14".
  - Add to AC-2..AC-4 the per-fixture check glued + by position + dangling = 2 × links. It holds on the measured numbers: 300, 254, 8, 32, 150.

**M-5. `--page N` is not tied to the page numbers the agent reads.**

- **Location:** R8.2 (line 195), R8.6 (line 199), R3.22 (line 137), UC-2 A2 (line 276).
- **Text:** "`--page N` (default 1)"; "PDF page K is the K-th foreground page"; "background pages are marked and kept"; "the agent passes `--page 2`".
- **Finding:**
  - The TASK does not say whether N counts pages in `pages.xml` order, which is how the output lists them, background pages included, or counts foreground pages only.
  - If a background page comes before page 2, the fragment crops a different page. The picture is wrong and nothing fails.
  - R8.6 states how LibreOffice behaves without a measurement or an AC, and every fixture has one page.
- **Fix:**
  - Define N as the page number printed in the Markdown and JSON, and define how N maps to K.
  - Refuse a background page with exit 1.
  - Add an AC on a synthetic package with two foreground pages and one background page, each with its own coloured box, rendered through LibreOffice.

**M-6. AC-13 checks the crop arithmetic, not the picture.**

- **Location:** AC-13 (line 358); R8.3 and R8.7 (lines 196, 200).
- **Text:** "the PNG holds the expected crop rectangle ±2 px".
- **Finding:**
  - The crop and the outline are both computed from the parsed boxes.
  - A PNG of the expected size passes even if LibreOffice draws the page at another offset or scale.
  - No fixture page is scaled: every original has `PageScale` equal to `DrawingScale`. So R2.12 is not exercised.
- **Fix:**
  - In a synthetic package, give one shape a unique fill at known coordinates, and make one page scaled 1:10.
  - Assert that the fill's pixels lie inside the computed box, ±2 px.
  - State that the check must pass on CI's LibreOffice (`ubuntu-22.04` apt) and on the local 26.2, or compare the two renders against each other.

**M-7. Nothing requires the right licence in the generated plugin manifest or in the architecture index.**

- **Location:** R10.7 and R10.9 (lines 220, 222); Files, line 396.
- **Text:** "list `vsdx` as Proprietary"; "the plugin marketplace list the skill".
- **Evidence:**
  - `scripts/sync-plugins.sh` line 201 maps only `docx|xlsx|pptx|pdf` to `LicenseRef-Proprietary`. Every other skill gets `Apache-2.0`.
  - The Proprietary `html` skill already shows the result:
    - `plugins/html/.claude-plugin/plugin.json` line 11 holds `"license": "Apache-2.0"`;
    - its catalogue entry reads "Skill: html";
    - `plugins/` is not git-ignored, so these files are committed.
  - `docs/ARCHITECTURE.md` §5.2 (line 227) calls every skill "except the office four and `html`" Apache-2.0.
    - Its §0 (lines 36–38) allows exactly two edits for a new chunk.
    - So "list the skill" leaves §5.1 (lines 212–213) and §5.2 wrong for vsdx.
- **Fix:**
  - Require `license_for()` to return `LicenseRef-Proprietary` for `vsdx`, and `metadata_for()` to have a `vsdx` entry.
  - Add an AC on the generated `plugins/vsdx/.claude-plugin/plugin.json`.
  - Require the vsdx rows in ARCHITECTURE.md §5.1 and §5.2, stated as an exception to its §0.
  - List `plugins/vsdx/` in Files.
  - Record the `html` manifest problem separately, or fix it here if the user agrees.

**M-8. `unreachable-element` reports every unlinked element on a flow page.**

- **Location:** R6 (lines 169, 175–178).
- **Text:** "On a flow page, an element is not reachable from any start element".
- **Finding:**
  - An element without links is never a start element, and nothing reaches it.
  - So every title, note and callout on a flow page is reported.
  - Example: #5 on flowchart-decisions-a, a 19.5 × 0.59 in band with text, no master and no `Connects` row.
  - The user asked for unreachable nodes of the flow. The TASK does not decide whether isolated elements count as such nodes, and no AC pins the count on a fixture.
- **Fix:**
  - Decide whether the code covers only elements with at least one link: ask the user, or record a D-entry.
  - Pin the measured count on both flowchart fixtures, together with B-1.

**M-9. The geometry rules have no check.**

- **Location:** R2.11–R2.12 (lines 108–110); R11.3 (lines 228–229).
- **Text:** "through every parent group"; "multiplied by `PageScale` / `DrawingScale`".
- **Finding:**
  - Bounding boxes drive R3.14, R3.18, R5.3 and R8.7.
  - R11.3 lists "multi-page, background, group, container and field" cases. None is rotated, flipped, nested in a transformed group, or scaled.
  - Two fixtures have one rotated shape each, and no fixture has a scaled page.
  - No AC or T-obligation states an expected box.
  - These requirements also have no check at all: R1.6, R4.11 `--brief`, R5.1 schema string, R8.9, R9.2, R9.3.
- **Fix:**
  - Add synthetic cases with expected boxes: a 90° rotation, `FlipX` inside a rotated group, and a 1:10 page.
  - Add one AC line for each requirement listed above.

### MINOR

- **m-1.** §2 line 73 says "In an integration map, 32 connector ends carry no glue".
  - The page holds 86 1D shapes with 54 unglued ends (probe: glued both 55, one end 8, unglued 23).
  - 32 is the count on the 75 top-level connectors. Say so.
- **m-2.** R3.14 says "smallest", but the measurement script, which produced AC-3 and AC-5, picks the nearest box and breaks ties by area.
  - The counts do not depend on this. AC-5's `#193` holds under both rules: the end lies inside #193, and the nearest other box among shapes pinned within about 2 in is about 0.6 in away.
  - Targets on the integration map can differ. State which rule was measured, or re-measure.
- **m-3.** D5 (line 328) names the private `.vsd` sample by its file name, and the TASK is archived to `docs/tasks/` and committed. Write "the binary `.vsd` sample in `tmp19/`" instead.
- **m-4.** The lists of files disagree.
  - D1 (lines 318–320) names three helpers; Meta (lines 34–36) and Files (line 385) name four, adding `_venv_bootstrap.py`.
  - The helpers' docstrings name the skills that hold copies: `_errors.py` line 33, `preview.py` line 16, `_outside_links.py` lines 33–35.
    - If those docstrings are updated, the `html` copies of `_errors.py` and `_venv_bootstrap.py` change too, and Files must list them.
    - If they are not updated, they go out of date.
  - `THIRD_PARTY_NOTICES.md` (Files, line 393) has no requirement behind it, and Meta (lines 31–32) omits it and `marketplace.json`.
- **m-5.** AC-11 (line 356) covers JSON only, but R7.8 and D8 are about Markdown on stdout. Add the Markdown case and `PYTHONUTF8=0`, as R11.5 and the CLAUDE.md repro use.
- **m-6.** AC-12 (line 357) has three gaps:
  - it omits R1.6 (a ZIP without a Visio document), which R11.4 already builds;
  - "oversize" does not say whether it means R1.8 or R1.9;
  - R1.4's advice to re-save as `.vsdx` does not fit an IRM-protected package, which is also a CFB file.
- **m-7.** UC-3 A1 (line 294) says "No warnings → … the count of uninterpreted shapes". `uninterpreted-shape` is itself a warning, so that count is always 0 there. Name the count meant, for example the images listed in the passport.
- **m-8.** §8 line 406 names only "an integration register in `.xlsx`".
  - The user's decision (request 5) also covered documentation generators, which were an original goal.
  - Name them, and record the decision as a D-entry like D3–D5.
- **m-9.** R7.9 (line 190) says "imports the standard library only".
  - Read literally, that excludes the sibling `_errors.py` and the `vsdx2md/` package, which R7.4, R7.7 and R7.8 require.
  - "bare python3" names no minimum version; CI runs 3.11.
- **m-10.** R8 leaves `vsdx_fragment.py` underspecified.
  - No rule covers bad input (CFB, not a ZIP), `--json-errors`, or `OUTPUT` = `INPUT`.
  - R8.1 says `--shapes`, while R8.7 says "elements". Say whether a link or container ID is accepted.
  - State that R1 and R7.2–R7.6 apply to it.
- **m-11.** R9.2 (line 208) names no error type.
  - The docx, xlsx and pptx copies already exit 3 with `EncryptedFileError` via `office._encryption` (`preview.py` lines 336–356).
  - The pdf and vsdx copies have no `office/`. They print a note about legacy `.doc`/`.xls`/`.ppt` files and continue.
  - Require a stdlib CFB check with one error type in all five copies.
- **m-12.** Containers are incompletely specified.
  - R3.19 gives titles to lanes only, yet R4.5 and R4.7 print containers and phases.
  - R4.7 has one "container" column, but a CFF step sits in a lane and a phase.
  - R3.18's fallback keeps only one container.
  - Give every container a title, and list all containers of an element.
- **m-13.** Robustness on untrusted packages:
  - R2.1 does not say which of `LineStyle`, `FillStyle` and `TextStyle` serves which cell.
  - Nothing stops a cycle in the style-sheet chain or in `DEPENDSON` references. In an untrusted package such a cycle hangs the call.
  - No rule covers shapes on hidden layers.
- **m-14.** For `attached-by-position` (line 167), the TASK does not say whether there is one warning per end or one per link. On integration-map-legend that is 32 versus 20. Pin the count on that fixture.
- **m-15.** No performance figure (checklist §5). State a time limit for the largest fixture (1357 KiB of page XML), or record "not measured".
- **m-16.** R9 changes the shared `preview.py` in four other skills. That change was not in the agreed Stage 1 list and has no D-entry. Record the reason: the vsdx skill ships a copy of `preview.py` that would otherwise refuse its own format.
- **m-17.** AC wording:
  - AC-10 and R4.10 should say "uncompressed bytes of the page parts", and R4.10 repeats AC-10 as a requirement that applies only to fixtures.
  - AC-15 does not list which helper must match in which skill.
  - AC-18 does not say where the review record is stored.
  - AC-6 says "step", which is not a defined term; use "element".

## 4. Checklist results

| Item | Result |
| :--- | :--- |
| Requirements covered | All eight requests traced (section 5); request 7 cannot be verified as written (B-2) |
| No unrequested scope | R9 lacks a decision record (m-16) |
| Solves the core problem | Not for the defect-warning goal on flowcharts (B-1, M-8) |
| Use-case structure | UC-1..UC-4 complete |
| Alternative scenarios | Present; UC-3 A1 contradicts itself (m-7) |
| Criteria verifiable | AC-7, AC-13, AC-16 cannot settle pass or fail (B-1, M-6, B-2) |
| Terminology | Consistent; "step" undefined (m-17) |
| Architecture fit | Helper usage matches the code; licence and index gaps (M-7) |
| Internal consistency | M-3, M-4, m-4 |
| Performance | No metric (m-15) |
| Security | CFB, DOCTYPE, size, basename and outside-link rules present; no cycle guard (m-13) |
| Dependency advisories | Not applicable |
| Register | 0 warn, all detectors live, reading pass found nothing |
| References | 1 of 1 resolve |
| Figures | None in the TASK |
| RTM | Present, 3–6 sub-features per row |

## 5. User requests

| # | Request | Where in the TASK | Result |
| :--- | :--- | :--- | :--- |
| 1 | Analyse architecture and integration diagrams; universal parser | §2, R3, Driver | Covered |
| 1 | BPMN export | D3, §8 | Removed by the user; recorded |
| 1 | Documentation generation | §8 line 406 | Not named (m-8) |
| 2 | Fifth office skill, Proprietary; own stdlib parser | D1, D2, R7.9 | Covered; licence gaps (M-7) |
| 3 | Chat consumer; any diagram family | UC-2, Driver | Covered |
| 4 | Context from a mixed pack | UC-1, R4 | Covered; passport limit (M-2) |
| 5 | No separate generators now | §8 | Covered (m-8) |
| 6 | Embedded Visio deferred | D4, §8 | Covered |
| 7 | Anonymized fixture copies | R11.1–R11.2, AC-16 | Cannot be verified as written (B-2) |
| 8 | skill-creator; closing adversarial review | R10.1–R10.2, R11.8, AC-18 | Covered |
| — | Stage 2 items deferred | §8 lines 407–408 | Covered |
| — | Defect warnings | R6 | Every decision and element flagged on both flowchart fixtures (B-1, M-8) |
| — | Binary `.vsd`: per-file error | R1.3–R1.4, D5 | Covered |

## 6. Final recommendation

1. Return the TASK to `analyst`.
2. B-1 and M-8 need user decisions on links without arrows and on isolated elements. Ask with the evidence above: under begin → end, each flowchart has exactly one entry.
3. Once the B-1 rule is chosen, measure `decision-branches` and `unreachable-element` on both flowchart fixtures with an independent probe, and pin the results in the ACs.
4. Fix B-2 before any fixture is committed.
5. Address M-1..M-9. MINOR items are at the analyst's discretion.
6. Re-review the revised TASK against a new tree fingerprint.

---

## Orchestrator verification (2026-12-09, after the review)

Tree fingerprint recomputed on return: `f765377dfdd2`, equal to the brief. The tree did not
change during the review.

**B-1, evidence corrected.** The arrow chain in B-1 was read from `visio/masters/master2.xml`.
The `Dynamic connector` master is master ID 11, part `visio/masters/master3.xml`, on both
flowchart fixtures. Its top shape carries `LineStyle="9"`. Style 9 (`Connector`) holds
`BeginArrow` and `EndArrow` as `V="Themed" F="THEMEVAL()"`, and its parent chain is 3 → 6. The
arrows therefore resolve to `Themed`, not to 0/0. The review's question stands in another form:
what direction a themed arrow gives. M-1 asks the same question.

- Style 9 sets `QuickStyleLineMatrix` = 1.
- The page sets `ConnectorSchemeIndex` = 59.
- `visio/theme/theme2.xml` carries `schemeEnum="59"`.
- Its `vt:fmtConnectorSchemeLineStyles` holds 4 `vt:lineEx` entries: entry 0 has `end="0"`,
  entries 1–3 have `end="4"`.
- The DrawingML `a:lnStyleLst` of the same scheme holds 3 entries, so the Visio list carries one
  extra leading entry, and matrix value N selects entry N. Matrix 1 gives `end="4"`: an end arrow.
- Without that resolution, the converter reads the begin → end drawing order. On both flowcharts
  that reading gives in = 1 and out ≥ 2 on 80 of 118 decisions (41 of 67 and 39 of 51).

The revised TASK resolves themed arrows through the theme (M-1) and states the fallback.

Disposition of each finding: see the revised `docs/TASK.md` and its re-review record.
