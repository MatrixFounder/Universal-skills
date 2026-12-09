# Review: TASK 032 `vsdx-skill`, round 2

| Field | Value |
| :--- | :--- |
| Date | 2026-12-09 |
| Reviewer | Task Reviewer (agent, read-only) |
| Status | APPROVED WITH COMMENTS |
| Tree fingerprint | `252281e914ef` (copied from the brief; this role cannot compute one) |
| Artifact | `docs/TASK.md`, revision 2, on base revision `9208d2b`; archived as `docs/tasks/task-032-vsdx-skill.md` |
| Previous round | `docs/reviews/task-032-review.md` (BLOCKING, fingerprint `f765377dfdd2`) |

## 1. General assessment

Revision 2 fixes both blockers from round 1.

- **B-1.** Themed arrows now resolve through the document theme (§3 R2.6–R2.7), which matches the orchestrator's correction to round 1.
  - AC-7 requires every link in both flowcharts to read `forward`.
  - AC-8 fixes the `decision-branches` counts at 22 and 12. The test works out the expected sets from the XML by an independent route.
- **B-2.** The fixture text test reads every XML part of every fixture and rejects any fixture that has a thumbnail part (§3 R11.6–R11.8, AC-27).

The other round-1 findings:
- All nine MAJOR findings are resolved.
- 16 of the 17 MINOR findings are resolved.
  - For m-7, revision 2 adopted the wording that round 1 suggested, and that wording does not work: the passport counts images but names none of them.
  - M-12 explains the cause and replaces the wording.
- Every fixture number I could check matches the supplied measurements.
- The rewrite added no contradiction to the rules for classification, direction or attachment.

The author decisions D11–D13, together with OQ-3, are an acceptable way to proceed without the user.
- **D11** reads the file rather than choosing a preference: the theme gives every flowchart connector an end arrow.
- **D12** changes no measured fixture result.
  - Every fixture link has an arrow.
  - The only undirected links are the five `both` links on the integration map, and they raise no decision or reachability warning.
  - Only T-6 exercises the rule.
- **D13** is based on a measured case: on `cff-swimlanes-b`, 14 of the 18 `On-page reference` markers have no links.
- **OQ-3** records that the user may override these decisions. m-21 asks it to record two more facts.

New findings:
- **M-10.** The anonymization check misses some kinds of content, and nothing checks the repository outside the fixtures.
- **M-11.** When a connector end is not glued, the attachment rule favours an element that encloses the end point. No AC lists the 32 targets on the integration map.
- **M-12.** R6 and R3 disagree about images inside groups and containers. As a result, UC-3 A1 cannot be carried out.
- **M-13.** Four behaviours that use cases and decisions rely on have no acceptance check.
- Thirteen MINOR findings, m-18..m-30.

Numbering continues from round 1, so no ID repeats across the two records. No finding is BLOCKING: each one is a local edit and needs no new decision from the user.

## 2. Evidence

**Register scan (supplied).**
- Result: `0 warn / 1 info — advisory, exit 0`. All 9 detectors are live.
- The info entry is "exactly" in §3 R3.6 ("exactly one member element"). This is a counting use, and the lexicon keeps it.
- Sentences: `456, mean 9.7, max 28 (limit 35)`. The widest table cell is 100 characters (limit 120).
- I read the 26 worklist sections for rules 3, 4 and 6 and found no defect.

**Reference resolver (supplied).**
- Result: `OK: 1 of 1 reference(s) … resolve`, and `section ordinals — 1 checked (1 passed, 0 failed), 7 NOT examined (no adjacent target)`.
- I checked the seven unexamined ordinals by hand. CLAUDE.md §2 and §3, `docs/CONTRIBUTING.md` §3, and `docs/ARCHITECTURE.md` §0, §5.1 and §5.2 all exist and contain what the TASK cites.

**Measurements (supplied):** `measure_task.txt`, `measure_claims.txt`, `measure_pattern.txt`.
- Every fixture number in §2, D7, D11, D13, AC-1..AC-9, AC-11 and AC-16 matches.
- AC-20 says "Measured: 0.03 s". The supplied run shows 0.023 s, which is within timing noise.

**Fixture carriers (supplied):** `fixture_carriers.txt`, read in full.
- Apart from the placeholders and the branch words, it contains Microsoft stencil, template, theme and validation-rule strings.
- It also contains five `TimeEdited` values in `docProps/custom.xml`. These are the accepted R11.5 gap.
- The dump lists only strings that contain a letter, and only the carriers that R11.6 names. It therefore cannot show the cases in M-10.
- No cell in any fixture holds the category `Decision`. This matters for m-21.

**Staged code read.**
- Files: in `tmp/vsdx-dev/scripts/`, the `vsdx2md/` package, `vsdx_fragment.py`, the `vsdx2md.py` shim, `test_fixtures.py` and `test_warnings.py`; also `tmp/vsdx-tools/anonymize_vsdx.py`.
- Unit tests (supplied): `Ran 83 tests … OK`.
- One implementation note, not a TASK defect: the staged AC-8 derivation (`_decisions_from_connects`) reads a themed arrow in drawing order and does not read the theme, although AC-8 requires the theme. On these fixtures both readings give the same sets.

**Repository files read.**
- CLAUDE.md §2–§3; `docs/CONTRIBUTING.md` §3; `docs/ARCHITECTURE.md` §0 and §5.
- `scripts/sync-plugins.sh`; `.github/workflows/office-skills.yml`; `tests/run_all_e2e.sh`; `tests/test_symlink_invocation.sh`.
- `skills/docx/scripts/{_errors,_venv_bootstrap,preview,_outside_links}.py` and `skills/docx/scripts/office/_encryption.py`.
- `skills/html/scripts/tests/test_e2e.sh`.

**NOT RUN.**
- This role has no execution tool, so I could not open the fixtures' compressed parts. M-10's digit-only and attribute cases and M-11's targets are therefore unverified risks, not confirmed defects.
- m-23 rests on my knowledge of CPython's `zipfile` source, not on a run.
- m-21's reading of `GLUEDSHAPES` rests on Visio's documented flags, not on a run.

**Skipped:** the `skill-session-state` §3 script. It does not apply to a read-only role.

## 3. Comments

### BLOCKING

None.

### MAJOR

**M-10. The anonymization check misses some kinds of content, and nothing checks the repository outside the fixtures.**

- **Location:** §3 R11.2–R11.8; §6 AC-27; §5 D6.
- **Findings:**
  1. **Files other than the fixtures are never checked.**
     - R11.2, R11.3, and the R11.4 clause "holds no original string" have no acceptance check, because AC-27 reads only the fixtures.
     - The allowlist, the anonymizer, `references/fixtures.md`, the tests, the archived TASK and the reviews are all written by agents that have read the originals.
     - All of these files are committed to a public repository (`scripts/sync-plugins.sh`, line 35).
  2. **Digit-only identifiers pass.**
     - R11.7 tests only lines that contain a letter, so an IPv4 address, a phone number or an account number passes.
     - R11.5 replaces letterless lines longer than 6 characters. However, the staged anonymizer keeps two kinds of value:
       - Shape Data values whose unit `U` is anything other than `STR` (`anonymize_vsdx.py`, line 156);
       - User values that contain no Cyrillic (line 169).
     - Nothing checks either result.
  3. **R11.6 reads only a fixed list of attributes.** These carriers go unread:
     - the `Initials` and `ResolutionID` of comment authors;
     - the `Category` of validation rules;
     - the attributes of linked data, such as `ConnectionString`.

     The five fixtures contain none of these parts, except `validation.xml` in two fixtures, which holds Microsoft rule text. The gap matters for fixtures added later.
  4. **R11.7 places no limit on the allowlist's `re:` lines.** A general date pattern on the allowlist would let dates through, such as the `TimeEdited` values of the accepted R11.5 gap.
  5. **`--verify` skips short lines.** It searches only for replaced lines of 3 or more characters (`anonymize_vsdx.py`, line 400), while R11.4 says "every replaced line".
- **Fix:**
  - Add a local AC that the maintainer runs before the first fixture commit:
    - `--verify` reports 0 problems for each of the five original/copy pairs;
    - a scan of every staged and tracked file (`git ls-files`) finds no original file name and no replaced line of 3 or more characters;
    - `references/fixtures.md` records both results.
  - Extend R11.7:
    - a letterless line of 7 or more characters fails in element text and in untyped Shape Data values;
    - a dotted-quad address fails in every string.
  - State in R11.5 what the anonymizer does with typed Shape Data values and with User values.
  - Make R11.6 read every attribute except a named list of structural ones: IDs, indexes, cell and section names, units, flags, and master and style references. Keep the row names that R11.6 already reads.
  - In R11.8, assert directly that every `docProps` date equals `2026-01-01T00:00:00Z` and that every ZIP entry has the fixed timestamp. This check then does not depend on the allowlist.
  - Require each `re:` line to be anchored and to name its Microsoft source in a comment. Include the allowlist in the local scan.
  - Make R11.4 match the 3-character floor, or check shorter lines as whole-line matches.

**M-11. When a connector end is not glued, the attachment rule favours an element that encloses the end point. No AC lists the targets on the integration map.**

- **Location:** §3 R3.14; §6 AC-3, AC-5; §5 D7.
- **Text:** "Distance is 0 inside a box. Among elements at the same distance, the smaller box wins. Every element is a candidate; containers are not."
- **Finding:**
  - An end that lies inside a large element is at distance 0 from it. A smaller element 0.03 in away therefore loses.
  - Integration maps produce this case in two common ways:
    - a zone drawn as a plain rectangle with text, which is a candidate because it is not a Visio container;
    - a protocol label placed at a line's end, whose box contains the end point.
  - The 32 position-attached ends that justify D7 are on `integration-map-legend`. AC-3 fixes their count, but no AC names their targets the way AC-5 does for the single end on `flowchart-decisions-a`. Wrong targets would pass every AC.
  - I could not inspect the targets, so this is an unverified risk on the user's main diagram family.
  - The measured maximum distance of 0.0366 in does not settle the question, because an end inside a zone measures 0.
- **Fix:**
  - Fix the 32 (link, end, target) triples in an AC from an independent probe, as AC-5 does, and inspect a sample through `vsdx_fragment.py`.
  - Add synthetic cases with expected targets:
    - an end inside a zone rectangle, 0.05 in from a box inside that zone;
    - an end inside a small text label, 0.05 in from a box.
  - If the probe or the cases show the problem, refine R3.14. One option: when one candidate's box contains another candidate's box, the contained candidate wins.
  - Record the cost of that option: a line drawn on purpose to a zone, ending within 0.15 in of a box inside it, would then attach to that box.

**M-12. R6 and R3 disagree about images inside groups and containers. As a result, UC-3 A1 cannot be carried out.**

- **Location:** §3 R3.4, R3.5, R3.7, R4.4, R6 (opening line and the `uninterpreted-shape` row); §4 UC-3 A1.
- **Finding:**
  - R6 states the `uninterpreted-shape` condition per shape: "A `Type="Foreign"` shape … carries content the converter does not read". But every warning carries element references.
  - A `Foreign` sub-shape is not an element when it belongs to a group that is not split (R3.7), or to a container or structure shape (R3.4). The TASK does not say whether such a sub-shape gets the warning.
  - The staged code and the passport disagree:
    - the code warns only for image elements (`diagnostics.py`, `kind == "image"`);
    - the passport's image count (R4.4) counts every `Foreign` shape.

    So a picture grouped with its label is counted but never warned. This misses part of the agreed warning for content the converter does not read, and integration maps often group a logo with its label.
  - UC-3 A1 ("names the images that the passport counts") depends on that gap and cannot be carried out. The passport counts images but names none, and the page sections list no shape that is not an element.
  - Round 1 proposed this wording in m-7. The proposal was wrong.
- **Fix:**
  - Use one set in R4.4 and R6: every `Type="Foreign"` shape on the page.
  - A warning for a shape that is not an element names its shape ID and the element or container that holds it.
  - UC-3 A1 then becomes "No warnings → the agent reports none".
  - Add a grouped image to the AC-10 synthetic cases.

**M-13. Four behaviours that use cases and decisions rely on have no acceptance check.**

- **Location:** §3 R2.4, R3.17, R7.6, R7.11, R8.15; §4 UC-1 postconditions, UC-2 A1; §5 D2, D9.
- **Finding:**

  | Requirement | What depends on it | Why it needs a check |
  | :--- | :--- | :--- |
  | R2.4, R3.17 | Round-1 m-13 (cycle guards) | An untrusted package must not hang the call through a style chain A → B → A, or through two containers that name each other. R11.10 builds only the R1 error cases. |
  | R7.6 ("A failed run leaves neither file") | UC-1 postcondition | |
  | R7.11 ("runs without the skill venv") | D2 and D9, which give it as their reason | |
  | R8.15 (`ToolMissing` with a hint) | UC-2 A1 | |
- **Fix:** add one AC line for each.
  - A synthetic cyclic style chain, and two containers that reference each other, convert with exit 0 within the AC-20 time limit.
  - A file-mode run whose final rename fails, for example because `OUTPUT` is an existing directory, exits 1 and leaves no `OUTPUT.partial`.
  - `vsdx2md.py` converts a fixture under `python3 -I -S`. This works because the shim puts its own directory on `sys.path`.
  - `vsdx_fragment.py` exits 1 with `ToolMissing` and an install hint when LibreOffice is unreachable.
    - The staged script falls back to absolute `soffice` paths, so changing `PATH` alone does not hide LibreOffice.
    - The test needs an injection point to make LibreOffice unreachable.

### MINOR

**m-18. AC-22 and the two LibreOffice versions** (§3 R8.4; §6 AC-21, AC-22).
- R8.4 states the order in which LibreOffice writes pages. The staged fragment records that order as measured on LibreOffice 26.2 only.
- CI installs LibreOffice 7.3 from the ubuntu-22.04 archive.
- AC-21 says it must pass under both the CI and the local LibreOffice; AC-22 does not. Add the same statement to AC-22.

**m-19. Gaps in the JSON contract** (§3 R3.11, R3.21, R5.5; §6 AC-11).
- **`pattern` type.** AC-11 writes `pattern` as `1` and `16`, R3.21 also allows `theme`, and the staged code writes strings. State the JSON type.
- **`from` and `to`.** R5.5 does not say whether they follow R3.11. For a link with only a begin arrow, the staged output puts the 1D shape's end point in `from`. State that:
  - for `forward`, `from` → `to` follows the arrow;
  - otherwise `from` is the begin point and `to` the end point.

**m-20. Small gaps in the rules** (§3 R2.6, R2.7, R3.6, R3.21, R6 terms).
- **(a) Elements without a master.**
  - R6 defines an isolated element through "its master" and says nothing about an element that has no master. The staged code never reports one.
  - AC-9's values come from that code, so a reading that counted such elements could change them.
  - Add: "An element without a master is never isolated."
- **(b) A split group's own Shape Data.** R3.6 drops this data in two cases:
  - the group has a body;
  - the group has neither its own text nor a glued end.

  Say where that data goes.
- **(c) Out-of-range theme index.** R2.7 does not cover a value N from 1 to 99 that lies beyond the end of the list. The staged code gives `theme`; state that.
- **(d) Themed weight.** R2.6 says "Other themed cells are reported as `theme`", while R3.21 omits a themed weight. Name R3.21 as the exception.

**m-21. Flow heuristics and OQ-3** (§3 R6 terms; §5 D12; §9 OQ-3).
- **Detecting decisions and terminators.**
  - R6 recognizes decisions and terminators by master identity alone (R2.18).
  - Visio's own flowchart rule set is present in `visio/validation.xml` in two fixtures. It selects these shapes by category first (`HASCATEGORY("Decision")`, `HASCATEGORY("Start/End")`), then by universal master name.
  - Accepting the R2.19 categories as an alternative would cover custom masters, whose `NameU` carries the author's own name and language.
  - No cell in the fixtures holds the category `Decision`, so the category must be added alongside the master test, not replace it.
- **Diamonds outside flowcharts.** A `Diamond` drawn on an integration map makes that page a flow page.
- **Sub-flows that start at an ordinary step.**
  - Every linked element without a directed incoming link is a start element. `unreachable-element` therefore cannot report a sub-flow that begins at an ordinary step.
  - Visio's rule set reports that case: a flowchart shape with no incoming connector that is not a start or end shape.
  - Record this as a limit, or add it to OQ-3.
- **How Visio counts branches.** Visio's `TooFewOutConns` rule counts a decision's outgoing connectors with `GLUEDSHAPES(2)`, that is, by which shape the connector's begin point is glued to. That is drawing order whatever the arrowheads show — the option D12 rejects.
- **What OQ-3 should carry.** OQ-3 should record this evidence and name the ACs that change under each override: T-6 for D12, AC-9 for D13.

**m-22. The message R9.2 produces** (§3 R1.4, R9.2; §6 AC-25).
- In the docx, xlsx and pptx copies, a CFB `.vsdx` goes through `office._encryption`.
- That module's message names `.doc/.xls/.ppt` and `.docx/.xlsx/.pptx` (`skills/docx/scripts/office/_encryption.py`, lines 44–55).
- Route Visio suffixes through the standard-library, Visio-aware branch in all five copies, with the two causes from R1.4.

**m-23. The "inflated" row of AC-19** (§3 R1.10; §6 AC-19).
- CPython's `zipfile` stops reading each member at its declared `file_size` and then checks the CRC. The inflated bytes therefore never exceed the declared sizes.
- A member whose size is declared too small has two possible outcomes:
  - it fails as a damaged entry (exit 1, `BadInput`);
  - if its CRC was forged to match the truncated data, it reads truncated.
- So the second R1.10 check cannot fire, and the row passes for a different reason. State that outcome or drop the row; the check can stay as defence in depth.

**m-24. R7.6 against R7.10 in the fragment** (§3 R7.6, R7.10, R8.13, R8.14).
- The fragment writes the PNG first, then prints the path.
- If stdout is closed, the run exits 1 and leaves the PNG on disk, which R7.6 forbids.
- The `write_path_stdout` docstring (`skills/docx/scripts/_errors.py`, lines 173–192) describes the risk that a caller then deletes real output.
- State in R8.13 which rule wins. One option: keep the PNG and exit 1 with `OutputWriteFailed`.

**m-25. The replication check and the documentation** (§3 R10.7, R10.11, R10.13; §6 AC-26).
- **AC-26 is checked only once.**
  - In CI, only `skills/html/scripts/tests/test_e2e.sh` (lines 39–46) runs a `diff -q` check, and only for the html copies.
  - `docs/ARCHITECTURE.md` §5.1 nevertheless says that CI checks every copy with `diff -q`.
  - Put the AC-26 check into the vsdx `test_e2e.sh` (R11.13).
- **R10.7.** `_venv_bootstrap.py` is missing from the CLAUDE.md §2 four-skill list and from `docs/CONTRIBUTING.md` §3 (lines 143–145). Add it to both.
- **R10.11.** The §5.1 table has no row for `_outside_links.py`, which vsdx copies. Add one.
- **R10.13** changes the helper docstrings, but other skill counts and lists will still be out of date:
  - `skills/docx/scripts/_errors.py` line 292 ("the four skills");
  - `skills/docx/scripts/tests/test_errors_human.py` line 9 and `test_errors_stdout.py` line 4 ("xlsx, pptx, pdf and html").

  Name them in R10.13 and in §7 Files.

**m-26. Records** (§8; §3 R11.14; §6 AC-30; §7 Files).
- §8 says the html manifest licence is "recorded for a separate fix" but names no record. Name it (`docs/issues/` or `docs/KNOWN_ISSUES.md`) and list it in Files.
- R11.14 and AC-30 name `docs/reviews/vdd-adversarial-032.md`. Existing records follow the pattern `docs/reviews/task-002-vdd-adversarial.md`, so use `docs/reviews/task-032-vdd-adversarial.md`.

**m-27. The entry points for R11.11** (§3 R7.8, R11.11).
- Name them: `vsdx2md.py`, `vsdx_fragment.py`, `anonymize_vsdx.py` and the `preview.py` copy.
- The staged anonymizer would fail the R11.11 locale run:
  - it has no argparse `--help`;
  - it prints a Cyrillic docstring;
  - it does not call `install_human_channel()`.
- State that R7.8 applies to the anonymizer, or move it out of `scripts/`.

**m-28. A sanity check for AC-8** (§6 AC-8).
- AC-8 flags 22 of the 67 decisions on `flowchart-decisions-a`.
- Its derivation uses R6's definition of "outgoing", so it confirms the code, not how the drawing is read.
- Before the counts are frozen, look at five of the flagged decisions through `vsdx_fragment.py`.

**m-29. Smaller requirements without a check** (§3).
- R1.4, R2.9, R2.12, R2.14, R3.18, R3.22, R4.11, R4.12, R7.10 and R8.2 have no AC.
- R11.9 builds the field and background cases but states no expected output.
- One unit-test line for each closes this.

**m-30. Manual and stated limits** (§3 R10.4; §7 Files).
- `docs/Manuals/office-skills_manual.md` covers the four office skills, and `html` has its own manual. Add a vsdx section, or record that SKILL.md and `references/` are the only documentation.
- R10.4 should also require a limits section covering the §8 behaviours, each locked by a regression test (CLAUDE.md §3, "Honest scope").

## 4. Checklist results

| Item | Result |
| :--- | :--- |
| Requirements covered | All eight requests and the two agreed items are traced. Request 7 has gaps in its check (M-10) |
| No unrequested scope | None found. R9 and the docstring edits are backed by D14 and D15 |
| Solves the core problem | Yes for flowcharts and swimlanes. Targets on the integration map are unverified (M-11) |
| Use-case structure | UC-1..UC-4 complete |
| Alternative scenarios | Present. UC-3 A1 cannot be carried out (M-12) |
| Criteria verifiable | AC-19 "inflated" row (m-23); AC-27 depends on the allowlist (M-10); AC-22 and LibreOffice versions (m-18) |
| Terminology | Consistent and defined |
| Architecture fit | Matches the repository; documentation gaps (m-25) |
| Internal consistency | R6 against R3 (M-12); R7.6 against R7.10 (m-24); R2.6 against R3.21 (m-20) |
| Performance | AC-20: 2 s limit, measured 0.023 s |
| Security | Input limits present; cycle guards untested (M-13) |
| Dependency advisories | No version named. When Pillow is pinned, check the current release line on the registry and record the date |
| Register | 0 warn, 1 info (kept) |
| References | 1 of 1 resolves; 7 section ordinals checked by hand |
| Figures | None |
| RTM | Present, 3–6 sub-features per row |

## 5. Round-1 findings in revision 2

| Finding | Where in revision 2 | Disposition |
| :--- | :--- | :--- |
| B-1 | R2.6–R2.7, R3.10–R3.13, R6 terms, D11, D12, AC-7, AC-8, T-6, OQ-3 | Resolved |
| B-2 | R11.2–R11.8, AC-27 | Resolved for the fixture XML; remaining gaps in M-10 |
| M-1 | R2.6–R2.7, R3.13, R3.21, AC-11, AC-12, §8 | Resolved |
| M-2 | R4.1–R4.3, AC-15 | Resolved |
| M-3 | R3.1–R3.7, AC-13 | Resolved (see m-20b) |
| M-4 | R3.14–R3.16, AC-4 | Resolved |
| M-5 | R8.3–R8.5, AC-22, UC-2 A2 | Resolved (see m-18) |
| M-6 | AC-21 | Resolved |
| M-7 | R10.10–R10.11, AC-28, §8 | Resolved (see m-25, m-26) |
| M-8 | R6, D13, AC-9, OQ-3 | Resolved as an author decision (see m-20a) |
| M-9 | AC-14, R11.9, AC-17, AC-19, AC-23, AC-25 | Resolved |
| m-1 | §2 | Resolved |
| m-2 | R3.14 | Resolved; the new rule raises M-11 |
| m-3 | D5 | Resolved |
| m-4 | Meta, D1, R10.12–R10.13, D15, Files | Resolved |
| m-5 | AC-18, R11.12 | Resolved |
| m-6 | AC-19, R1.4 | Resolved |
| m-7 | UC-3 A1 | Round-1 suggestion adopted, but the suggestion does not work (M-12) |
| m-8 | D10, §8 | Resolved |
| m-9 | R7.11 | Resolved |
| m-10 | R8.6, R8.14–R8.15, AC-23 | Resolved |
| m-11 | R9.2, AC-25 | Resolved (see m-22) |
| m-12 | R3.18–R3.19, R4.9 | Resolved |
| m-13 | R2.2, R2.4, R3.17, §8 | Resolved in the text; untested (M-13) |
| m-14 | R6 table, AC-3 | Resolved |
| m-15 | AC-20 | Resolved |
| m-16 | D14 | Resolved |
| m-17 | AC-16, AC-26, AC-30, AC-6 | Resolved |

## 6. User requests

| # | Request | Where in the TASK | Result |
| :--- | :--- | :--- | :--- |
| 1 | Analyse architecture and integration diagrams with a universal parser | Driver, §2, R2–R3 | Covered; M-11 |
| 1 | BPMN export (later removed by the user) | D3, §8 | Recorded |
| 1 | Documentation generators (later removed by the user) | D10, §8 | Recorded |
| 2 | Fifth office skill, Proprietary, own standard-library parser | Meta, D1, D2, R7.11, R10.6, R10.8, R10.10, AC-28 | Covered; M-13 |
| 3 | Consumer is an agent answering a chat question; any diagram family | UC-2, R8 | Covered; m-21 |
| 4 | Context from a mixed pack of files | UC-1, R4, AC-15 | Covered |
| 5 | No separate generators now | D10, §8 | Covered |
| 6 | Visio embedded in office documents deferred | D4, §8 | Covered |
| 7 | Anonymized fixture copies | D6, R11.1–R11.8, AC-27 | Covered for the fixture XML; M-10 |
| 8 | Use skill-creator; finish with an adversarial review | R10.1–R10.2, R11.14, AC-29–AC-30 | Covered; m-26 |
| — | Defect warnings (agreed) | R6, AC-8–AC-10, T-2, T-3, T-6 | Covered; M-12, m-21 |
| — | Per-file error for a binary `.vsd` (agreed) | R1.3–R1.4, D5, UC-1 A1, AC-19, T-4 | Covered |
| — | Stage 2 items deferred | §8 | Covered |

## 7. Final recommendation

1. **Status: APPROVED WITH COMMENTS.** No finding is BLOCKING, and B-1 and B-2 are resolved.
2. **Before the Architecture phase**, fold M-10..M-13 into revision 3. They are local edits and need no new decision from the user.
3. **The MINOR findings** are at the analyst's discretion. m-19 and m-20(a) are cheap to fix and affect ACs and consumers.
4. **A full re-review is not needed** if revision 3 is limited to these edits. The orchestrator checks the diff against this list and records a new fingerprint.
5. **During implementation:**
   - pin the targets on the integration map and inspect a sample (M-11);
   - run the repository-wide local scan before the first fixture commit (M-10).

```json
{"has_critical_issues": false}
```
## Orchestrator verification (2026-12-09, after the review)

Tree fingerprint recomputed on return: `252281e914ef`, equal to the brief. The tree did not
change during the review.

The review marks four items NOT RUN because its role has no execution tool. The orchestrator
ran them on the staged implementation and on the five fixture candidates.

**M-11, attachment targets.**
- All 32 ends attached by position are on `integration-map-legend`, page 1.
- 30 ends lie on the edge of their target (distance 0). 2 ends lie outside it, at 0.0225 in and
  0.0366 in. No end lies deep inside a target box.
- One twin pair matches the case M-11 describes. Links #37 and #1050 begin at (8.465, 10.773).
  That point is on the right edge of #7. Box #7 is drawn behind #8 and extends 0.118 in to the
  right of it and 0.275 in above it. The current rule attaches the end to #7.
- The fragment of #7, #8 and #1050 shows the line touching the edge of #7, the outer box. The
  alternative in M-11 ("the contained candidate wins") attaches the end to #8. That result is
  wrong.
- The fragment of #1286, #1112, #1133 and #1269 shows the ends at 0.0225 in and 0.0366 in
  reaching #1286. The rule selects #1286.
- Disposition: R3.14 stays. Revision 3 pins the 32 triples in an AC. It adds the zone case and
  the label case as synthetic tests with expected targets. §8 records the limit and the measured
  cost of the alternative.

**M-10, carriers on the five fixtures.**
- No text and no attribute holds a dotted-quad address.
- No Shape Data value carries a unit other than `STR`. The anonymizer replaces unitless values
  as strings.
- User values without Cyrillic are Visio values: `msvThemeColors`, `visVersion`, fold lengths,
  one colour `#f2dcda` and one stencil file name `xfunc_m.vss`.
- `docProps/custom.xml` holds `BuildNumberCreated`, `BuildNumberEdited`, `IsMetric` and
  `TimeEdited`. `TimeEdited` holds the fixed date.
- No fixture has a comments, data-connection or recordset part. `visio/validation.xml` is
  present in the two `cff-swimlanes` fixtures.
- Two `re:` lines of the allowlist use Unicode `\w` and admit a Cyrillic word:
  `re:(\.\./)?[\w/]+\.xml` and `re:Vis_\w+\.chm!#\d+`. This is an instance of M-10 item 4.
  Revision 3 restricts both lines to ASCII.
- The `--verify` floor of M-10 item 5 is confirmed: replaced lines shorter than 3 characters are
  not searched.
- The anonymizer in the implementation tree already has an argparse `--help` and calls
  `install_human_channel()`. The copy the review read predates that change (m-27).

**m-23, understated member size.** Confirmed on CPython 3.14.8 with a page part declared at half
its size:
- With the original CRC, `zipfile` raises `Bad CRC-32`. `vsdx2md.py` exits 1 with `BadInput`
  ("damaged ZIP entry").
- With a CRC computed over the truncated bytes, `zipfile` returns the truncated bytes.
  `vsdx2md.py` exits 1 with `BadInput` ("not well-formed XML").

**m-28, five flagged decisions.** The fragments of #546, #421, #298, #391 and #502 on
`flowchart-decisions-a` each show one exit. The warning holds for all five.

**Implementation note on the AC-8 derivation.** Confirmed: the derivation reads a themed arrow in
drawing order. Revision 3 of the test resolves it through the theme.

**Not run.** The reading of `GLUEDSHAPES` in m-21. It describes Visio behaviour, and the stand has
no Visio.

Disposition of each finding: see `docs/TASK.md` revision 3, section "Revision history".

## Revision 3 check (2026-12-09)

The review allows revision 3 without a full re-review when it is limited to the listed findings.
The orchestrator checked the diff of `docs/TASK.md` against the list:

- Every finding M-10..M-13 and m-18..m-30 maps to a change; §10 of the TASK lists them.
- Four changes come from the orchestrator's own measurements, and §10 marks them:
  - R1.11 and R1.13 add the ZIP end record and the size-on-disk check, with D19 and AC-19.
  - AC-37 adds the hostile layouts.
  - R10.6 separates the verbatim `LICENSE` from the adapted `NOTICE`.
- The register scan gives 0 warn. The reference check resolves 1 of 1 reference.

Tree fingerprint after revision 3, computed before this section was added: `344da4c27fe5`.
