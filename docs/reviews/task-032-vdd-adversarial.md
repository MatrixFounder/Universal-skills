# VDD Critique: TASK 032 — `vsdx` skill

- **Date:** 2026-12-09.
- **Target:** branch `feat/vsdx-skill`, uncommitted tree on `9208d2b`.
  - `skills/vsdx/`;
  - the four shared docx-master helpers and their copies;
  - the office installers;
  - the documents that TASK 032 §10 names.
- **Critics:** `critic-logic`, `critic-security` and `critic-performance` ran in parallel, each in a fresh
  context.
  - Two fixer agents then took the shared helpers and the anonymizer.
  - The builder checked each claim of the fixers against the tree.
- **Privacy:** this record names no private original, no original file name and no string from an
  original. Fixture names are the anonymized names under `skills/vsdx/examples/`.

## 1. Executive Summary

- **Verdict:** PASS, with the accepted residual risks of §3.6.
  - No CRITICAL finding remains.
  - Each confirmed finding is fixed, or accepted with a documented reason. Each fix has a test, a
    planting or a measurement.
  - The exit bar is met: CI run 3 of PR #2 passed all 8 jobs on the CI stand (§2, §3.1).
- **Confidence:** High for the local stand and for the CI stand.
- **Summary:** the critics reported 101 findings: 41 logic, 32 security and 28 performance.
  - 92 are fixed, 5 are fixed in part and 3 are accepted. P1, the CI stand, is closed.
  - A check of the shared helpers after the critics added 5 findings; all 5 are fixed (§3.5).
  - The first two CI runs added 2 findings, CI-1 and CI-2; both are fixed (§3.1).

## 2. Test Evidence (Exit Bar)

- **Command:** run from `skills/vsdx/scripts`:
  `./.venv/bin/python -X dev -W always -m unittest discover -s vsdx2md/tests -t .`
- **Result:** `Ran 280 tests`, `OK`, no warning lines.
- **Other runs, the same day:**

  | Command | Result |
  | :--- | :--- |
  | `bash tests/run_all_e2e.sh` | rc 0; 0 failed in every suite |
  | – docx | 131 + 169 passed |
  | – pptx, xlsx, pdf | 50, 149 and 98 passed |
  | – vsdx | 39 passed, the replication gate included |
  | `bash skills/html/scripts/tests/test_e2e.sh` | rc 0; 355 unit (1 skipped) and 6 E2E tests; G-1 and G-2 pass |
  | `bash tests/test_symlink_invocation.sh` | 16 passed |
  | `tests/test_subprocess_decode.py`, `tests/test_file_codec.py` | exit 0 |
  | `validate_skill.py` on docx, xlsx, pptx, pdf, vsdx, html | exit 0; 2 warnings predate TASK 032 |
  | py311 static checker over the changed Python | 383 files, 0 problems |
  | `bash -n` on the five office installers | no syntax error |
  | `--verify` on the 5 fixtures, guarded runner | 0 problems |
  | `--scan` of the repository, guarded runner | 0 hits, 0 errors (`references/fixtures.md`) |

- **Source:** run by the builder on macOS with Python 3.14.8, LibreOffice 26.2.4.2 and Poppler 26.06.
- **After the CI fixes**, the same day:

  | Command | Result |
  | :--- | :--- |
  | `bash skills/docx/scripts/tests/test_e2e.sh` | 131 + 169 passed; `test_errors_stdout` 24 of 24 |
  | `test_errors_stdout` under `LC_ALL=C`, `PYTHONUTF8=0` | 24 of 24 |
  | vsdx unit suite on performance cores, then on efficiency cores | 280 OK each; time factor 1.0 and 5.4 |
  | `bash skills/vsdx/scripts/tests/test_e2e.sh` | 39 passed |

- **CI runs** of the `office-skills` workflow on PR #2: ubuntu-22.04, Python 3.11.18,
  LibreOffice 7.3.7 and Poppler 22.02.0.

  | Run | Commit | Result |
  | :--- | :--- | :--- |
  | 48233781507 | `ec5d3d1` | docx fails in `test_errors_stdout` (CI-1); 6 jobs pass; fuzz skipped |
  | 48235064378 | `1b91758` | vsdx fails on a time limit, test not named (CI-2); 6 jobs pass; fuzz skipped |
  | 48240181799 | `09c16dd` | 8 of 8 jobs pass; time factor 2.45, so a 2.0 s limit is 4.9 s |
- **Tree state:** commit `9208d2b` plus SHA-256
  `333aab1ac46616490d18c7f6edc9542ab06ed26cd3f9289171889103110e0815`.
  - The hash covers `git diff --binary HEAD`, then the bytes of each untracked file in path order.
  - A symlink counts as its target. This record is excluded.
  - The tree was committed as `ec5d3d1` (PR #2). The commit moved `docs/TASK.md` to
    `docs/tasks/task-032-vsdx-skill.md` and named that archive in both TASK reviews.
  - The CI fixes `1b91758` and `09c16dd` changed tests, `test_e2e.sh` and AC-37 only (CI-1, CI-2).

### 2.1 Plantings: each test was red before its fix

- **Graph and output tests** (`test_review_graph.py`) against the pre-fix modules: 24 tests, 21
  failures, 1 error.
- **Anonymizer tests** (`test_anonymize_review.py`) against the pre-fix anonymizer: 29 failures and 9
  errors on the first 27 tests; the 3 later tests failed too.
- **Anonymizer plantings in a copy:**
  - P1 prints the original line again;
  - P2 stops the walk at the top folder;
  - P3 drops the byte-copy check.
  - Each turns a test red. P3 stayed green until its message was pinned.
- **Fragment fixes reverted one at a time in a copy:** PERF-17, PERF-21, S-32, F21, S-04, F20, S-20,
  F29, F32 and S-19 each turn their test red. PERF-17 needed a stronger test first.
- **Shared-helper tests against the old modules:**
  - `_outside_links.py`: 31 failures;
  - `_soffice.py`: 1 error;
  - `_venv_bootstrap.py`: 9 failures, 1 error;
  - `preview.py`: 28 failures, 6 errors.
- **Gates:**
  - the vsdx E2E unit gate fails on a failing test that prints `OK`, and on an empty suite (F22);
  - `grade.py --selftest` fails on a broken case under `python -O` (F34);
  - `install.sh` exits 1 on a symlinked `.venv` (S-29).
- **Installers:** the docx Poppler probe, run with fake tools on `PATH`, warns without `pdfinfo`
  and passes with all three tools.
- **Input tests** (`test_review_input.py`): no clean pre-fix run was recorded. Their hostile inputs
  were measured before and after the fixes (§2.2).
- **CI fixes, planted in copies:**
  - CI-1: the old `!r` child code fails with 2 errors through the new guard. Without the guard,
    macOS passes all 24 tests.
  - CI-2: uncharged box candidates fail `test_stacked_boxes_and_lines`, and a disabled membership
    limit fails `test_stacked_containers`.
  - CI-2: a pairwise scan fails the 3 `LargeLayouts` tests: 10.5 s, about 12 s and 2.40 s against 2.0 s.
  - CI-2: the E2E unit block, run on such a copy, prints every failing test.

### 2.2 Hostile inputs measured before and after the fixes

Synthetic inputs from the critics' harness; one child process per case.

| Input | Before | After |
| :--- | :--- | :--- |
| S-02: nested split groups | 1,312,221 B of Markdown | 1,514 B |
| S-03: master text, 200 instances | 19,805,126 B; 178 MiB RSS | 856,126 B; 30 MiB RSS |
| PERF-08: style chain of 3,000, 1,000 shapes | 2.01 s | 0.06 s |
| PERF-02: one page part, 80 pages | 0.96 s; 2,488,436 B | exit 1, `BadInput` |
| PERF-03: 500, 1,000, 2,000 fields | 0.12, 0.35, 1.25 s | 0.04, 0.05, 0.05 s |
| PERF-01: 40,000 shapes | 0.88 s; 229 MiB RSS | 1.17 s; 259 MiB RSS |
| PERF-16: 970,000-character text, 8,000 links | 1.5–3 min, critic's estimate | 0.25 s |
| PERF-20: 200,000 Cyrillic characters, 850 needles | 3.9 s | 0.08 s |

PERF-01 runs about 30 % slower after the fix: the work budget charges every lookup.

## 3. Risk Analysis

Line numbers of the critic reports refer to the pre-fix tree, so this record names files and tests.
Abbreviations for the test files:

- `RI`, `RG`, `RF`: `test_review_input.py`, `test_review_graph.py`, `test_review_fragment.py`;
- `AR`, `FT`, `HO`: `test_anonymize_review.py`, `test_fixture_text.py`, `test_hostile.py`.
  - All six live in `skills/vsdx/scripts/vsdx2md/tests/`.
- `PG`, `OL`, `VB`: `test_preview_guards.py`, `test_outside_links.py`, `test_venv_bootstrap.py`.
  - All three live in `skills/docx/scripts/tests/`.

The Recommendation column states what was done: Fixed, Fixed in part, Accepted or Open.

### 3.1 Exit bar

| Severity | Confidence | Category | Issue | Impact | Recommendation | Verification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **HIGH** | High | Process | **P1** Exit-bar condition unverifiable: the CI stand is NOT RUN | Version faults show up in CI only | Closed: CI run 3 passes 8 of 8 jobs | §2 CI runs; static py311 check: 383 files, 0 problems |
| MEDIUM | High | Process | **CI-1** `test_errors_stdout` gave `python -c` non-ASCII code; Linux under `LC_ALL=C` refused it | docx failed on CI only; one test passed on the refusal | Fixed: ASCII child code; `_run()` refuses other code; the envelope test parses the envelope | CI run 2: docx passes; §2.1 |
| MEDIUM | High | Process | **CI-2** Time limits were fixed seconds of the development machine; the E2E hid the failing test | A flaky gate; an unnamed failure | Fixed: `limit_s` scales each limit; WorkBudget asserts the limit hit; the E2E prints all on failure | Efficiency cores: 3 failures before, 280 OK after; §2.1 |

The CI stand is Python 3.11, LibreOffice 7.3 and Poppler 22.02. It is NOT RUN locally: there is no
local Python 3.11, and installing one needs the user's say-so. PR #2 ran it three times: run 1
found CI-1, run 2 found CI-2, and run 3 passed.

### 3.2 Logic findings (`critic-logic`)

| Severity | Confidence | Category | Issue | Impact | Recommendation | Verification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **CRITICAL** | High | Security | **F12** `--scan` exited 0 when ORIG_DIR held no original at its top level | A privacy gate passed on nothing | Fixed: ORIG_DIR is walked recursively; no original or no file exits 1 | AR `ScanInputs` (3 tests); planting P2 |
| **CRITICAL** | High | Security | **F15** `--verify X X` passed; residue was printed, never counted | A copy that keeps the text passed | Fixed: lines to replace come from SRC alone; same file, byte copy and residue fail | AR `VerifyCopies` (4 tests); planting P3 |
| **HIGH** | High | Logic | **F1** Nested shapes that share an ID looped `_owner` forever (`graph.py`) | Hang, or a lost shape | Fixed: R1.16, a missing or repeated shape ID per page is `BadInput` | RI `ShapeIds`; planting: exit 1 |
| **HIGH** | High | Security | **F10** The anonymizer printed original strings in two of its modes | Private text in logs | Fixed: each line reads "kind, N chars, sha256 12-hex" | AR `Output.test_no_mode_prints_an_original_string`; planting P1 |
| MEDIUM | High | Logic | **F2** Large cell values overflowed to `inf` and `NaN`; JSON held `Infinity` | Invalid JSON, crash | Fixed: R1.18 clamps coordinates and scales; R5.7 bans `NaN` | RI `Geometry`; RG `OutputBounds.test_json_never_carries_nan` |
| MEDIUM | High | Logic | **F3** The self-overwrite check compared path strings (`cli.py`) | A case variant overwrote the drawing | Fixed: the same file by device and inode | RG `OutputPaths.test_case_variant_of_input` |
| MEDIUM | High | Logic | **F4** An unlinked Start/End terminator was never reported (`diagnostics.py`) | A missed warning | Fixed: the isolation test runs before the terminator skip | RG `Terminators.test_unlinked_terminator_is_isolated` |
| MEDIUM | Medium | Logic | **F8** `TextStyle` governed geometry cells (`shapes.py`) | A shape lost its master size | Fixed: R2.2, `TextStyle` governs text-format cells only | RG `StyleCategories.test_own_text_style_keeps_master_geometry` |
| MEDIUM | High | Security | **F13** `--scan` ignored the names of binary Visio originals | A file name leaked unseen | Fixed: names come from all 12 Visio extensions | AR `ScanInputs.test_scan_takes_the_names_of_binary_originals` |
| MEDIUM | Medium | Process | **F22** The E2E unit gate matched `^OK` and ignored the exit code | A failing suite passed CI | Fixed: the gate needs exit 0 and `Ran N` with N above 0 | Plantings: a red test that prints `OK`; an empty suite |
| LOW | High | Logic | **F5** Glue to a nested 1D shape that is no link named a missing link | A dangling `#ID` | Fixed: R3.9, the owner group element is the target | RG `NestedLines.test_glue_to_a_nested_line_that_is_no_link` |
| LOW | Medium | Logic | **F6** A `theme` link ignored a known arrowhead at its other end | A wrong direction | Fixed: R3.13 orientation; the passport calls it a guess | RG `ThemeDirection` (2 tests) |
| LOW | Medium | Logic | **F7** Any DEPENDSON term made a container "described" | A container lost its members | Fixed: R3.18, membership by geometry when nothing names it | RG `Containers`; HO `Cycles.test_containers_that_list_each_other` |
| LOW | High | Security | **F9** Page and file names reached the Markdown unescaped | Heading injection | Fixed: R4.11, one-line names, escaped IDs, physical line count | RG `MarkdownStructure` (5 tests) |
| LOW | High | Docs | **F11** `fixtures.md` claimed 5 spellings; `--verify` searched one | An overstated check | Fixed: `--verify` searches all 5 spellings | AR `VerifyCopies.test_verify_searches_every_spelling` |
| LOW | Medium | Security | **F14** Only one thumbnail name was dropped; a relationship could dangle | A thumbnail kept | Fixed: thumbnails follow the relationship; both are removed | AR `Package.test_thumbnail_parts_follow_the_relationship` |
| LOW | High | Logic | **F16** An unknown XML `encoding` ended in `InternalError` or a traceback | A wrong error type | Fixed: `BadInput`; one line in the anonymizer | RI `XmlEncodings`; AR `Package.test_unreadable_xml_encodings_end_in_one_line` |
| LOW | High | Logic | **F17** OUTPUT `/` raised `ValueError` | `InternalError` | Fixed: `BadInput` | RG `OutputPaths.test_output_root` |
| LOW | High | Logic | **F18** A missing INPUT exited 1, not 2 | A wrong exit code | Fixed: R7.2, a usage error exits 2 | RG `OutputPaths.test_missing_input_argument_is_usage` |
| LOW | Medium | Logic | **F19** An unreadable INPUT or a link loop ended in a write or internal error | A wrong error type | Fixed: `BadInput` | RG `OutputPaths.test_unreadable_inputs` |
| LOW | High | Logic | **F20** `pdfinfo` and `pdftoppm` had no install directories to fall back on | A fragment fails off `PATH` | Fixed: R8.15, `PATH` first, then the install directories | RF `ToolLookup`; planting |
| LOW | High | Logic | **F21** Fragment OUTPUT `-` wrote a file named `-` | A stray file | Fixed: R8.2, a usage error | RF `Refusals.test_stdout_output_is_a_usage_error`; planting |
| LOW | High | Logic | **F23** `group #ID` was hidden when `inside` was set | Lost structure | Fixed: R4.9 shows both | RG `SplitGroups.test_group_and_inside_both_shown` |
| LOW | Low | Logic | **F24** The background flag accepted only `1` and `true` | A background page missed | Fixed: `xs:boolean` with blanks | RG `Background.test_xs_boolean_with_blanks` |
| LOW | High | Docs | **F25** TASK R3.18 lacked the area condition that the code applies | Spec and code differed | Fixed: R3.18 amended | TASK §10 amendments table |
| LOW | Medium | Logic | **F26** Members of a nested split group dropped out of `unreachable-element` | A missed warning | Fixed: a nested split group holds no members | RG `SplitGroups.test_nested_split_group_is_no_holder` |
| LOW | Low | Logic | **F27** A container inside a plain group was never classified | A missed container | Fixed: it is classified | RG `Containers.test_container_inside_a_plain_group` |
| LOW | High | Logic | **F28** `open_drawing` left the ZIP file open when the first target failed | An open handle | Fixed: it closes on failure | RI `OpenDrawingCloses.test_close_on_failure` |
| LOW | Medium | Logic | **F29** A timeout orphaned `soffice.bin`; a cleanup error hid `RenderFailed` | Stray process, wrong error | Fixed: R8.16 process group; cleanup errors ignored | RF `Timeouts` (2 tests); planting |
| LOW | Low | Logic | **F30** A self-loop did not count as entering its element | A false warning | Fixed: it counts | RG `Terminators.test_self_loop_enters_its_element` |
| LOW | Low | Docs | **F31** Preview tile numbers differ from `vsdx2md.py` page numbers | A wrong `--page` | Fixed in part: R9.6 and SKILL.md §4 state the tile order | Measured on LibreOffice 26.2 only |
| LOW | High | Logic | **F32** Without the venv the fragment printed plain text; `--help` exited 1 | `--json-errors` broken | Fixed: R8.17, the envelope and `--help` work without the venv | RF `WithoutTheVenv`; VB `TestVenvAbsentDiagnostics`; planting |
| LOW | Medium | Security | **F33** XML comments and processing instructions survived in unchanged parts | Hidden text kept | Fixed: every XML part is rewritten; `--verify` flags them | AR `Package`, `VerifyCopies` (1 test each) |
| LOW | High | Process | **F34** `grade.py --selftest` was built on `assert` | `python -O` passed it | Fixed: plain comparisons | Planting: a broken case fails under `-O` |
| LOW | Medium | Security | **F35** `--scan` printed paths that hold a replaced line | Private text in a path | Fixed: such a path is a hit and is redacted | AR `ScanPaths` (2 tests) |
| LOW | Low | Logic | **F36** Relationship targets were neither decoded nor compared without case | A missed part | Fixed: percent-decoded, case-insensitive | RI `RelationshipTargets.test_encoded_and_case_variant_targets` |
| LOW | High | Logic | **F37** A nested 1D shape glued to a missing sheet became a link | A false link | Fixed: R3.1, glue to a missing shape is no glue | RG `NestedLines.test_nested_line_glued_to_nothing_is_drawing` |
| LOW | Medium | Performance | **F38** Deep nesting raised `RecursionError`; a chain cost O(D³) | `InternalError` | Fixed: R1.17, a depth limit of 200 levels | RI `ElementAndDepthLimits` (4 tests) |
| LOW | Low | Logic | **F39** A page without a size put every fragment outside the page | No fragment | Fixed: R8.10, the PDF page size is used | RF `Rendering.test_page_without_a_size`, `CropPixels` |
| LOW | High | Logic | **F40** Literal U+2028 and U+2029 sat in regex classes | Fragile source | Fixed: escapes | AR `Source.test_line_separators_are_escapes_in_the_source` |

### 3.3 Security findings (`critic-security`)

| Severity | Confidence | Category | Issue | Impact | Recommendation | Verification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **HIGH** | High | Security | **S-01** bzip2, LZMA and zstd entries inflated past the size limits | Memory exhaustion | Fixed: R1.14, stored and deflated only, no encryption, before any read | RI `CompressionMethods`; OL `TestCheckParts`; PG `TestUnsafePackage` |
| **HIGH** | High | Performance | **S-02** Nested split groups grew element text as 2^depth | An output bomb | Fixed: R1.17 text budget of 32 MiB and the work budget | RI `InheritanceMultipliers.test_nested_split_groups_text`; §2.2 |
| **HIGH** | High | Performance | **S-03** Master inheritance multiplied text per instance | Memory and output bomb | Fixed: inherited text is cut at 4,096 characters, then budgeted | RI `InheritanceMultipliers.test_master_text_is_cut`; §2.2 |
| **HIGH** | Low | Security | **S-04** `preview.py` handed XML to LibreOffice with no DTD or entity check | Entity expansion in the renderer | Fixed: R8.12 and R9.7, `check_parts` before LibreOffice | OL `TestCheckParts`; PG `TestUnsafePackage`; RF `Refusals` |
| MEDIUM | High | Performance | **S-05** The box index degraded to O(n²) for huge or non-finite boxes | CPU exhaustion | Fixed: clamped coordinates; candidates charged to the work budget | RI `Geometry`, `WorkBudget` |
| MEDIUM | High | Performance | **S-06** Style chains were walked in full on every cell lookup | CPU exhaustion | Fixed: at most 64 style sheets per chain; resolved cells cached | RI `InheritanceMultipliers.test_long_style_chain`; §2.2 |
| MEDIUM | Medium | Security | **S-07** The ZIP64 end-record check disagreed with current `zipfile` | Limits bypassed | Fixed: both record places are read; the larger values win | RI `Zip64AtTheLocatorOffset` |
| MEDIUM | High | Security | **S-08** Drawing text could forge Markdown structure | Misleading output | Fixed: R4.11 escaping and one-line headings | RG `MarkdownStructure` |
| MEDIUM | High | Security | **S-09** OUTPUT was resolved through symlinks | A write outside the folder | Fixed: R7.6, all three CLIs refuse a symlink OUTPUT | RG `OutputPaths.test_symlinked_output_is_refused`; PG `TestOutputIsWrittenSafely` |
| MEDIUM | High | Security | **S-10** The anonymizer printed original strings (as F10) | Private text in logs | Fixed with F10 | AR `Output`; planting P1 |
| MEDIUM | Medium | Security | **S-11** `preview.py` passed a relative path that could read as an option | Option injection | Fixed: R9.9, absolute paths for every tool | PG `TestArgumentsNeverReadAsOptions` |
| MEDIUM | Low | Security | **S-12** Non-OPC content under an office name skipped `_outside_links` | Outside links loaded | Fixed: R9.7, exit 3 `NotAnOpcPackage` before soffice | PG `TestNotAnOpcPackage` |
| MEDIUM | Low | Security | **S-13** `_outside_links` kept every hyperlink relationship | A remote fetch | Fixed: `keep_hyperlinks=False` for pictures | OL `test_keep_hyperlinks_false_blanks_hyperlinks_too`; PG `TestHyperlinksCutForAPicture` |
| LOW | Medium | Security | **S-14** `_cut` searched for a DTD in ASCII only | A DTD in UTF-16 | Fixed: a wide `.rels` is emptied; `check_parts` searches UTF-8/16/32 | OL `test_wide_rels_with_a_dtd_replaced_by_empty` |
| LOW | High | Performance | **S-15** Each part read inflated up to 64 MiB whatever its declared size | Wasted memory | Fixed: a read stops one byte past the declared size | RI `DeclaredSizeBoundsTheRead` |
| LOW | High | Security | **S-16** `.partial` was opened without `O_EXCL` | A write through a planted file | Fixed: `O_EXCL` and `O_NOFOLLOW`; a FIFO or a hard link is refused | RG `OutputPaths` (3 tests) |
| LOW | Medium | Logic | **S-17** A deeply nested `pages.xml` crashed `vsdx_fragment.py` | `InternalError` | Fixed: the depth limit applies before the copy | RF `Refusals.test_deeply_nested_pages_xml` |
| LOW | High | Logic | **S-18** Non-finite geometry made the JSON invalid (as F2) | Invalid JSON | Fixed with F2 | RI `Geometry` |
| LOW | Medium | Logic | **S-19** A zero-size crop rendered up to the page edge | A wrong picture | Fixed: R8.8, a crop below one pixel is refused | RF `CropPixels.test_less_than_one_pixel_is_refused`; planting |
| LOW | Medium | Security | **S-20** A timeout killed only the soffice wrapper | Stray processes | Fixed: R8.16 and R9.9, process groups and `killpg` | RF `Timeouts`; PG `TestSofficeProcessGroup`; planting |
| LOW | Low | Security | **S-21** Python and LibreOffice could read different entries of one name | Checks bypassed | Fixed: R1.14 refuses names that differ in case only | RI `DuplicateEntries`; OL `TestCheckParts.test_duplicate_names_refused` |
| LOW | Medium | Security | **S-22** Control characters reached terminals and output | Spoofed output | Fixed: C0, C1, DEL and bidi controls are removed | RG `MarkdownStructure.test_control_characters` |
| LOW | High | Performance | **S-23** The passport was bounded in items, not in lines | A `--brief` of megabytes | Fixed: names cut at 100 characters; physical lines counted | RG `MarkdownStructure`, `OutputBounds` |
| LOW | High | Security | **S-24** The Markdown carried active content; no rule said drawing text is data | Prompt injection | Fixed: HTML and image syntax escaped; SKILL.md §5 rule | RG `MarkdownStructure.test_active_markdown_is_escaped` |
| LOW | Medium | Security | **S-25** The privacy checks could not see binary or nested content | A leak in a picture | Fixed: non-XML parts refused; the scan reads bytes and nested ZIPs | AR `Package.test_a_part_that_is_not_xml_is_refused`; FT (2 tests) |
| LOW | High | Security | **S-26** `--scan` fingerprints can be recovered by a dictionary attack | Short strings exposed | Accepted: fingerprints stay stable across runs; output stays private | `anonymize_vsdx.py` docstring; `fixtures.md` |
| LOW | High | Docs | **S-27** The documents overstated when the guards run | Misplaced trust | Fixed: SKILL.md, `package-model.md` and architecture-017 say when | Reviewed in this round |
| LOW | High | Security | **S-28** The venv re-exec dropped `-I` and `-X` | Isolation lost | Fixed: the re-exec keeps `sys.orig_argv` | VB `TestReexecKeepsInterpreterFlags` |
| LOW | High | Supply chain | **S-29** pip and Pillow install unpinned; `venv --clear` follows a symlinked `.venv` | A folder emptied | Fixed in part: a symlinked `.venv` is refused; no hash lock, documented | Planting: `install.sh` exits 1 |
| LOW | Medium | Performance | **S-30** `preview.py` had no page, pixel or dpi cap | Memory exhaustion | Fixed: R9.8, dpi 1..600, 100 pages, 40 MP a page, 200 MP a grid | PG `TestSizeCaps`, `TestGridCapsInProcess` |
| LOW | High | Docs | **S-31** Safety Boundaries omitted LibreOffice's parser surface | Misplaced trust | Fixed: SKILL.md §5 names it | SKILL.md §5 |
| LOW | High | Security | **S-32** The file was checked and used through separate opens | A swap between check and use | Fixed: one open; the fragment copies from the checked descriptor | RI `OneOpen`; RF `OnePage.test_copy_comes_from_the_checked_file` |

### 3.4 Performance findings (`critic-performance`)

| Severity | Confidence | Category | Issue | Impact | Recommendation | Verification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **CRITICAL** | High | Performance | **PERF-01** The limits bounded bytes, not work | Minutes of CPU per file | Fixed: R1.15 and R1.17, element, depth, shape, page and work limits | RI `ElementAndDepthLimits`, `ShapeAndPageLimits`, `WorkBudget` |
| **CRITICAL** | High | Performance | **PERF-02** Pages that share one page part rebuilt it each time | Output times pages | Fixed: a page part used by two pages is `BadInput` | RI `ShapeAndPageLimits.test_page_part_used_twice`; §2.2 |
| **CRITICAL** | High | Performance | **PERF-03** Each `<fld>` re-merged the Field section | Quadratic time | Fixed: fields are merged once per shape | RI `InheritanceMultipliers.test_fields_are_merged_once`; §2.2 |
| **HIGH** | High | Performance | **PERF-04** Master entries that share one part re-indexed it | Repeated work | Fixed: one index per part | RI `InheritanceMultipliers.test_shared_master_part` |
| **HIGH** | High | Performance | **PERF-05** Theme relationships re-read one theme part | Repeated work | Fixed: one read per part | RI `InheritanceMultipliers.test_theme_relationships_to_one_part` |
| **HIGH** | High | Performance | **PERF-06** `rel_target` scanned the relationships linearly | Quadratic lookups | Fixed: lookup by `Id` | RI `InheritanceMultipliers.test_relationship_lookup_by_id` |
| **HIGH** | High | Performance | **PERF-07** Section rows were re-merged on every call | Repeated work | Fixed: rows are cached per shape | RI `InheritanceMultipliers.test_master_user_rows` |
| **HIGH** | High | Performance | **PERF-08** Style chains were walked in full on every miss (as S-06) | CPU exhaustion | Fixed with S-06 | RI `InheritanceMultipliers.test_long_style_chain`; §2.2 |
| **HIGH** | High | Performance | **PERF-09** Master text and Shape Data were copied into each instance | An output bomb | Fixed: text 4,096 and values 1,024 characters, 100 data rows, a text budget | RI `InheritanceMultipliers.test_master_text_is_cut` |
| **HIGH** | High | Performance | **PERF-10** `_BoxIndex` helped only spread-out layouts | Quadratic candidates | Fixed: candidates are charged to the work budget | RI `WorkBudget.test_stacked_boxes_and_lines` |
| **HIGH** | High | Performance | **PERF-11** Container membership grew as elements times containers | An output bomb | Fixed: 200,000 memberships; `In` 12 and member lists 200 | RG `OutputBounds`; RI `WorkBudget.test_stacked_containers` |
| **HIGH** | High | Performance | **PERF-12** Parse memory is about 20 times the XML; the trees stay alive | Memory exhaustion | Fixed in part: element limits bound the trees; they live until exit | RI `ElementAndDepthLimits`; §2.2: 259 MiB |
| MEDIUM | High | Performance | **PERF-13** DEPENDSON formulas were re-parsed per node and per container | Repeated work | Fixed: parsed once per shape | RI `InheritanceMultipliers.test_dependson_terms_are_read_once` |
| MEDIUM | High | Performance | **PERF-14** Duplicate container IDs made the `In` column grow as a product | An output bomb | Fixed: duplicate IDs are refused (F1); `In` is capped at 12 | RI `ShapeIds`; RG `OutputBounds` |
| MEDIUM | High | Performance | **PERF-15** Nested groups re-walked their subtree at each level | Quadratic time | Fixed: the depth limit and the work budget | RI `WorkBudget.test_broom_of_nested_groups` |
| MEDIUM | High | Performance | **PERF-16** `short()` split the whole text on every reference | Minutes for one large text | Fixed: text is cut at 4,096 characters before any reference | §2.2: 0.25 s |
| MEDIUM | High | Performance | **PERF-17** `vsdx_fragment._pages_xml` was O(P²) | Slow fragments | Fixed: only the kept page is copied | RF `OnePage.test_pages_xml_copies_only_the_kept_page`; planting |
| MEDIUM | High | Performance | **PERF-18** A timeout killed only the direct child (as S-20) | Stray processes | Fixed with S-20 | RF `Timeouts`; PG `TestSofficeProcessGroup` |
| MEDIUM | High | Process | **PERF-19** The timing tests used comfortable inputs | Quadratic paths unseen | Fixed in part: hostile inputs added; bounds are time plus the work budget | RI `InheritanceMultipliers`, `WorkBudget` |
| MEDIUM | High | Performance | **PERF-20** The anonymizer search stepped per character in Python | Slow scans | Fixed: a candidate class skips positions in C | AR `Search.test_search_skips_positions_that_start_no_needle`; §2.2 |
| LOW | High | Performance | **PERF-21** The fragment built every page to render one | Wasted work | Fixed: R8.4, page N only | RF `OnePage.test_only_the_chosen_page_is_built`; planting |
| LOW | Medium | Performance | **PERF-22** The package is rewritten twice; each call starts a fresh profile | Seconds per call | Accepted: both rewrites hold one page; a fresh profile isolates runs | `vsdx_fragment.py` |
| LOW | High | Performance | **PERF-23** Peak memory is 3 to 5 times the output size | Memory | Accepted: the text budget and the caps bound the output | RG `OutputBounds` |
| LOW | High | Performance | **PERF-24** A box query visited every level of the index | Slow queries | Fixed in part: clamped coordinates keep levels few; each query is charged | RI `WorkBudget.test_budget_is_spent` |
| LOW | Medium | Performance | **PERF-25** The scan decoded binary data three times | Memory | Fixed: bytes are searched directly | AR `Search.test_binary_data_is_searched_as_bytes` |
| LOW | High | Performance | **PERF-26** The scan ran a full `verify()` per original and hashed per entry | Slow scans | Fixed: `required_lines` once; one hash per string | AR `ScanPaths` (2 tests) |
| LOW | High | Performance | **PERF-27** The scan walked `.git` and `.venv` and read members without a cap | ZIP bomb, `MemoryError` | Fixed: a pruned walk, a 64 MiB member cap, one error line | AR `ScanPaths` (4 tests) |
| LOW | High | Performance | **PERF-28** The anonymizer parsed each part 3 or 4 times | Slow runs | Fixed: each part is read and parsed once | AR `Package.test_each_part_is_read_once` |

### 3.5 Shared-helper check after the critics

| Severity | Confidence | Category | Issue | Impact | Recommendation | Verification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| MEDIUM | High | Logic | `preview.py` let an OUTPUT that names INPUT overwrite it | Data loss | Fixed: R9.5, exit 6 `SelfOverwriteRefused`, by path or link | PG `TestOutputIsWrittenSafely.test_output_that_names_the_input_is_refused` |
| LOW | High | Logic | `python3 -I preview.py` could not import its sibling modules | An isolated run failed | Fixed: `preview.py` puts its own directory on `sys.path` | PG `TestStartsWithoutItsEnvironment`; vsdx E2E |
| LOW | High | Process | Installers probed `pdftoppm` alone, or no Poppler tool at all | A missing `pdfinfo` showed up late | Fixed: docx, xlsx, pptx and pdf probe `pdftoppm` and `pdfinfo` | Probe with fake tools; `bash -n` |
| LOW | High | Process | `test_errors_human.py` and `test_errors_stdout.py` ran in no E2E script | Untested in CI | Fixed: both join the docx unit loop | docx E2E: 17 and 24 tests |
| LOW | High | Docs | Preview usage lines, "four office skills" and the manual's preview section were stale | Wrong instructions | Fixed: five SKILL.md files, the manual and four other documents | Register scan: 0 warnings |

### 3.6 Residual risks

- **CI stand:** closed by run 3 (P1).
- **Time limits:** they rely on the reference task tracking the runner's slowdown (CI-2). A planted
  pairwise scan of the containers page exceeds its limit by only 1.2 times (2.40 s against 2.0 s).
- **LibreOffice 26.2 only:**
  - the tile order of F31;
  - S-04 was not exploitable there, and LibreOffice 7.3 was not measured.
- **`preview.py`:**
  - it does not pass `--infilter`, so LibreOffice may pick another OPC importer;
  - a ZIP whose `[Content_Types].xml` is a decoy for another format LibreOffice detects is not
    refused;
  - the grid cap is 200 MP; memory of `optimize=True` near that cap was not measured;
  - its CFB refusal messages print the path as typed;
  - its docstring names bzip2, LZMA and zstd, while the code refuses every method except stored
    and deflated.
- **`check_parts`:**
  - the DTD search covers UTF-8, UTF-16 and UTF-32, not EBCDIC;
  - duplicate-name folding ignores a leading `/` or `\`;
  - accepted false refusals: media over 64 MiB per entry or 256 MiB in total, and an SVG with the
    SVG 1.1 DOCTYPE.
- **Anonymizer:**
  - `visio/comments.xml` is no carrier: Latin text there passes, Cyrillic text fails as residue;
  - a Latin window or template path outside a Users folder is kept; `--scan` finds it only when it
    holds an original's file name;
  - the residue rule of `--verify` covers Cyrillic only;
  - binary data is searched for lines of 3 or more characters.
- **Accepted:** S-26, PERF-22, PERF-23, and the missing hash lock of S-29.
- **Fixed in part:** F31, S-29, PERF-12, PERF-19, PERF-24.
  - PERF-01 gained about 30 % run time from the work budget (§2.2).

## 4. Hallucination Check

- [x] **Files:** every file and test class named in this record exists in the tree; a script
  matched each test name against the test modules.
- [x] **Line Numbers:** this record cites no line numbers. The critics' line numbers refer to the
  pre-fix tree.
