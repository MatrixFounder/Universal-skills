# ARCHITECTURE: vsdx skill — Visio .vsdx → citable Markdown/JSON context, fragments, defect warnings

> **Status:** Shipped
> **License:** Proprietary, All Rights Reserved
> **Skill tier:** 2
> **Tasks realised:** TASK 032 (vsdx skill)
> **Replication role:** vsdx is a *consumer* of four docx-mastered helpers: `scripts/preview.py`,
> `scripts/_errors.py`, `scripts/_outside_links.py` and `scripts/_venv_bootstrap.py` are
> byte-identical copies (CLAUDE.md §2). vsdx carries no `office/` and no `_soffice.py`. The
> `vsdx2md/` package, `vsdx2md.py`, `vsdx_fragment.py` and `anonymize_vsdx.py` are vsdx-only.
>
> **Index edit exception.** Registering this chunk changed two more places of
> `docs/ARCHITECTURE.md` than its §0 rule allows: the vsdx rows of §5.1 (replication topology)
> and §5.2 (licensing). Both tables describe every office skill; leaving vsdx out would make them
> wrong. TASK 032 R10.11 records the exception.

---

## 1. Purpose & Scope

An agent that receives a pack of files often finds Visio drawings among them: process maps,
swimlane diagrams, system maps. A page render shows boxes, not which arrow ends where, and the
raw XML stores only what differs from the masters, style sheets and theme. The skill resolves
that inheritance once, in a script, and gives the agent a compact graph to cite.

**What it does:**

- Convert a `.vsdx`/`.vsdm` drawing to Markdown (`vsdx2md.py`): a passport of at most 30 lines,
  then per page the elements, links, containers and warnings. `--brief` emits the passport.
- Emit the same graph as one-line JSON, schema `vsdx2md/1`, with bounding boxes in page inches.
- Report drawing defects: dangling link ends, ends attached by position, decisions with fewer
  than two branches, unreachable or isolated elements, images and OLE objects not read.
- Render the area around chosen shapes as a PNG with outlines (`vsdx_fragment.py`).
- Render every page as one grid (`preview.py`, shared with the other office skills).
- Refuse binary or protected files (exit 3) and hostile packages (exit 1) before parsing.

**What it deliberately does NOT do:** parse binary `.vsd`/`.vss`/`.vst`; extract Visio objects
embedded in Office documents; create or edit drawings; export BPMN or apply notation profiles;
generate registers or documentation (TASK 032 §8).

## 2. Functional Architecture

| Use case | Script | Result |
| :--- | :--- | :--- |
| UC-1 Context from a pack of files | `vsdx2md.py` per file | One Markdown file per drawing; a failing file does not stop the batch |
| UC-2 Question about one diagram | `vsdx2md.py`, then `vsdx_fragment.py` | An answer citing `#ID` and text; a PNG of the part discussed |
| UC-3 Defect review | `vsdx2md.py` | Warnings by code with element references |
| UC-4 Fixture maintenance | `anonymize_vsdx.py` | An anonymized copy and its verification |

## 3. System Architecture

### 3.1 File / module layout

```text
skills/vsdx/
├── SKILL.md, LICENSE, NOTICE
├── evals/evals.json
├── examples/                      five anonymized fixtures
├── references/                    package-model, output-formats, warning-codes, fixtures
└── scripts/
    ├── vsdx2md.py                 shim → vsdx2md.main (stdlib only)
    ├── vsdx2md/
    │   ├── cli.py                 argparse, path checks, atomic write, error routing
    │   ├── package.py             OPC lookup, CFB/ZIP/DOCTYPE/UTF-16/size refusals
    │   ├── limits.py              work and text budget, cuts (R1)
    │   ├── sanitize.py            control and bidi characters out, Markdown escapes
    │   ├── shapes.py              cell inheritance, themes, text, Shape Data, geometry
    │   ├── graph.py               classification, links, glue, attachment, containers
    │   ├── diagnostics.py         warning codes
    │   ├── emit_md.py, emit_json.py
    │   ├── model.py, exceptions.py
    │   └── tests/                 unit, CLI, fragment, fixture-text tests + allowlist
    ├── vsdx_fragment.py           LibreOffice → PDF → pdftoppm crop → Pillow outline
    ├── anonymize_vsdx.py          maintainer tool (fixtures)
    ├── preview.py, _errors.py, _outside_links.py, _venv_bootstrap.py   docx copies
    ├── requirements.txt           Pillow (fragment and preview only)
    ├── install.sh
    └── tests/test_e2e.sh          CI entry point
```

### 3.2 Runtime model

`vsdx2md.py` is a single process on the standard library: no venv, no system tool. It reads the
ZIP once, parses each part with `xml.etree.ElementTree` after the DOCTYPE and encoding checks,
and builds the whole drawing in memory. `integration-map-legend` (1357 KiB of page XML)
converts in under 0.1 s, interpreter start included (measured 2026-12-09).

`vsdx_fragment.py` re-execs into `scripts/.venv` (`_venv_bootstrap`) for Pillow; `--help` and
the error envelope work without it, because Pillow is imported only to draw. It builds the
graph of page N alone and takes the boxes of the chosen shapes. From the file handle that
`vsdx2md` opened and checked, never from a second open of INPUT, it writes a copy whose
`pages.xml` holds page N alone, without its `BackPage` (R8.4, D17). The names keep Visio's
spelling: elements without a prefix and `r:id` as a literal attribute; LibreOffice 26.2
renders an empty page for the `ns0:` prefixes that ElementTree invents. The copy must pass
`_outside_links.check_parts`, and `without_outside_links` cuts every outside link, hyperlinks
included. LibreOffice converts that copy to PDF with a throwaway profile, in a session of its
own: a timeout kills the whole process group. The PDF has one page whatever page order a
version writes; another page count exits 1 with `RenderFailed`. `pdfinfo` gives the page size,
which also stands in for a drawing page without one. `pdftoppm -f 1 -l 1 -x/-y/-W/-H` renders
only the crop, clamped to the page and at least one pixel each way. Pillow draws the outlines,
and the PNG is written atomically. When stdout refuses the path afterwards, the PNG stays and
the run exits 1 with `OutputWriteFailed` (D18).

### 3.3 Pipeline

```mermaid
flowchart LR
  A[".vsdx"] --> B["package.py<br/>refusals, OPC parts"]
  B --> C["shapes.py<br/>Resolver: master, styles, theme"]
  C --> D["graph.py<br/>elements, links, containers"]
  D --> E["diagnostics.py<br/>warnings"]
  E --> F["emit_md.py / emit_json.py"]
  D --> G["vsdx_fragment.py<br/>boxes → crop"]
```

## 4. Data Model

`model.py` holds plain dataclasses; JSON is their direct projection (`emit_json.to_dict`).
A page's `index` is its 1-based position in `pages.xml`; its four lists are `elements`,
`links`, `containers` and `warnings`.

| Class | Fields |
| :--- | :--- |
| `Drawing` | `file`, `pages` |
| `Page` | `index`, `id`, `name`, `name_u`, `background`, `background_page`, `width`, `height`, `stats` and the four lists |
| `Element` | `id`, `master`, `kind` (`shape`/`group`/`image`), `text`, `bbox`, `data`, `hyperlinks`, `containers`, `inside`, `group` |
| `Link` | `id`, `master`, `label`, `direction`, `source`, `target` (`End`), `style` |
| `End` | `target`, `target_kind`, `how` (`glued`/`position`/`dangling`), `x`, `y`, `distance` |
| `Style` | `color`, `pattern`, `weight_pt` |
| `Container` | `id`, `kind` (`lane`/`phase`/`container`), `title`, `bbox`, `members` |
| `Warning` | `code`, `refs`, `message` |

Coordinates are paper inches (drawing units × PageScale/DrawingScale), origin bottom left.
After normalisation a directed link points `source → target`; `theme` means the arrowheads come
from a theme style the resolver could not read. Such a link points to an end whose arrowhead
resolved; failing that, away from an end that resolved to none; with both ends unresolved,
from begin to end (R3.13). Its source and target are a guess, and the passport says so.

## 5. Interfaces

### 5.1 CLI surface

| Command | Exit codes |
| :--- | :--- |
| `vsdx2md.py INPUT [OUTPUT\|-] [--format md\|json] [--brief] [--json-errors]` | 0; 1 `BadInput`/`OutputWriteFailed`/`InternalError`; 2 usage, a missing INPUT included; 3 `LegacyOrProtectedFile`; 6 `SelfOverwriteRefused` |
| `vsdx_fragment.py INPUT OUTPUT.png --shapes IDS [--page N] [--margin IN] [--dpi N] [--no-outline] [--soffice-timeout SEC] [--json-errors]` | as above, plus 1 `ToolMissing`/`RenderFailed`; `OUTPUT` `-` is a usage error (2) |
| `preview.py INPUT OUTPUT.jpg [...]` | shared contract (`skills/docx/scripts/preview.py`); for Visio names see R9 |
| `anonymize_vsdx.py SRC DST`; `--verify SRC DST`; `--scan ORIG_DIR PATH... [--known FILE]` | 0; 1 on a problem, hit or error; 2 usage, and `DST` = `SRC` |

### 5.2 Output channels

- Markdown and JSON on stdout are a machine channel: UTF-8 bytes under any locale
  (`write_text_stdout`); the fragment path goes through `write_path_stdout`.
- Human messages go to stderr through `install_human_channel()`; `--json-errors` gives one
  ASCII JSON line.
- Messages name files by basename only.

## 6. Cross-cutting Concerns

### 6.1 Untrusted input

`package.Package` refuses in this order:

1. the first 8 bytes carry the CFB signature → exit 3;
2. before `zipfile` opens the file: over 256 MiB on disk, or a ZIP end record (ZIP64
   included) that announces more than 10 000 entries or a central directory over 4 MiB →
   exit 1;
3. when the ZIP opens → exit 1:
   - not a ZIP, more than 10 000 entries, or declared sizes over 256 MiB in total;
   - an encrypted entry, or a compression method other than stored or deflated;
   - two entry names that differ only in letter case;
4. per part, when it is read: over 64 MiB (a part is read up to its declared size plus one
   byte), the running total over 256 MiB, or a damaged entry → exit 1;
5. per part, before parsing: a DOCTYPE, or UTF-16 (a byte-order mark or a NUL byte in the
   first four bytes) → exit 1;
6. per part, while parsing: more than 2 000 000 elements, more than 4 000 000 in all parts,
   or nesting deeper than 200 → exit 1;
7. after the document part: no Visio document or no pages → exit 1; while the graph is built:
   a shape ID other than one to ten digits, or repeated on its page → exit 1.

Parts that the converter never reads, such as pictures, are not checked. `limits.py` bounds
work and output (R1.17, R1.18). It caps pages, shapes, container memberships and style-chain
length. A work budget counts box lookups, merged rows and references; a text budget counts
characters. Coordinates and scales are clamped, and texts, values and names are cut. Each
refusal names its limit.

Reference cycles end: a style chain stops at a sheet it has visited, and a container that
lists another container gains no member from it (AC-32).

Before LibreOffice reads a package, `check_parts` refuses it for any of these:

- a DTD or entity declaration in any part (UTF-8, UTF-16 or UTF-32);
- an entry over 64 MiB, or more than 256 MiB in all;
- an encrypted entry, or a compression method other than stored or deflated;
- duplicate entry names.

The copy that LibreOffice reads points every external relationship, hyperlinks included, to
`about:blank`. LibreOffice still parses pictures (EMF, WMF, raster) and OLE previews, without
a sandbox.

Outputs: `OUTPUT` is used as given, never resolved. `OUTPUT` or `OUTPUT.partial` that names
`INPUT` by any path or link (same file) exits 6; a symbolic link or a directory at `OUTPUT`
exits 1. `OUTPUT.partial` is created with `O_EXCL | O_NOFOLLOW`; a stale regular file there
with one link is removed first, anything else is refused. A failed run removes only the file
it created, and the finished file is renamed over `OUTPUT`.

### 6.2 Shared helpers

`preview.py`, `_errors.py`, `_outside_links.py` and `_venv_bootstrap.py` are docx-mastered.
TASK 032 taught `preview.py` the Visio formats and replaced its "pre-flight unavailable" note
with an exit-3 refusal that works without `office/`, so pdf and vsdx refuse the same CFB files
as the OOXML skills. `scripts/tests/test_e2e.sh` gates the four copies with `diff -q`.

### 6.3 Fixtures and privacy

The originals of the five fixtures are not in the repository. `anonymize_vsdx.py` replaces every
text line with `Текст NNN` and refuses an original with a non-XML part. On the maintainer's
machine, `--verify` compares a copy with its original, and `--scan` searches the repository for
original names and replaced lines. No mode prints an original string or a path it was given: a
line is named by its kind, its length and a SHA-256 prefix. In CI, `test_fixture_text.py`
reads every text carrier of every part of every fixture. Each line with letters must be a
placeholder or an allowlist line. No string may hold a dotted-quad address, and no package may
have a thumbnail, a part other than XML or a date other than the fixed one.

### 6.4 Licensing

Proprietary, like the other office skills: per-skill `LICENSE` and `NOTICE`; the plugin manifest
maps vsdx to `LicenseRef-Proprietary` (`scripts/sync-plugins.sh`).

## 7. Honest Scope & Open Questions

### 7.1 Known limitations

- Binary `.vsd`, `.vss`, `.vst` exit 3; Visio objects inside Office documents are not read.
- Images and OLE objects are elements without content (`uninterpreted-shape`).
- Variant quick styles (`QuickStyleLineMatrix` ≥ 100) and themed colours stay `theme`.
- Shapes on hidden layers are read like other shapes; layers, comments and data graphics are
  not read.
- Legend reading, floating labels next to lines and branch-label inference are not done.
- An unglued end inside a plain rectangle that encloses other elements attaches to the
  rectangle; an end inside a text label attaches to the label (D16).
- A `Diamond` master makes any page a flow page, an integration map included; a sub-flow that
  starts at an ordinary step has a start element and is not reported.
- Page-number fields in a fragment count within the single-page copy.
- `preview.py` numbers its tiles in the order LibreOffice draws the pages. On LibreOffice 26.2
  the foreground pages come first and each background page follows as a tile of its own. A
  tile number can therefore differ from the page number `vsdx2md.py` prints.
- The direction of a link whose arrowheads come from an unresolved theme style is a guess
  (R3.13).
- A connector is read by its end points, not by its route.
- `decision-branches` and `unreachable-element` follow stated rules (TASK 032 R6, D12, D13); a
  drawing that breaks them on purpose still gets the warning.

### 7.2 Open questions / future work

- Legend-aware link classes and style queries over large drawings (follow-up task).
- `preview.py` always lays out `--cols` columns, so a one-page drawing leaves two empty columns
  at the default; `--cols 1` avoids it.
