# Fixtures

`examples/` holds five anonymized Visio drawings. The tests pin their counts, and the skill's
examples quote their output. The originals are not in the repository.

## What each fixture shows

| Fixture | Family | What it exercises |
| :--- | :--- | :--- |
| `cff-swimlanes-a.vsdx` | Cross-functional flowchart | Lanes and phases from container references; isolated steps |
| `cff-swimlanes-b.vsdx` | Cross-functional flowchart | Six phases, 48 steps; isolated steps |
| `flowchart-decisions-a.vsdx` | Flowchart | Themed arrowheads; decisions with one branch; an end attached by position |
| `flowchart-decisions-b.vsdx` | Flowchart | Themed arrowheads and patterns; decisions with one branch |
| `integration-map-legend.vsdx` | System map | Split groups; elements inside elements; 11 legend line samples, not links; ends by position |

## Pinned counts

Measured 2026-12-09 with `vsdx2md.py --format json`. Each drawing has one page.

| Fixture | Elements | Links | Containers | Ends glued / by position / dangling | Warnings |
| :--- | ---: | ---: | ---: | :--- | :--- |
| `cff-swimlanes-a` | 14 | 4 | 7 | 8 / 0 / 0 | `unreachable-element` 2 |
| `cff-swimlanes-b` | 48 | 16 | 10 | 32 / 0 / 0 | `unreachable-element` 8 |
| `flowchart-decisions-a` | 132 | 150 | 0 | 299 / 1 / 0 | `attached-by-position` 1, `decision-branches` 22 |
| `flowchart-decisions-b` | 105 | 127 | 0 | 254 / 0 / 0 | `decision-branches` 12 |
| `integration-map-legend` | 83 | 75 | 0 | 118 / 32 / 0 | `attached-by-position` 32 |

All links of the two flowcharts take their arrowheads from the theme and resolve to `forward`;
none is left at `theme`. The system map has 70 one-way and 5 two-way links.

## How the copies were made

`scripts/anonymize_vsdx.py SRC.vsdx DST.vsdx` writes a copy in which business text is replaced
and the structure is kept:

- Every text line becomes a placeholder `Текст NNN`. The same line always gets the same
  placeholder within a file, so a step's Shape Data `Function` still matches its lane title.
- Replaced: shape text in pages and masters, page names (default names stay), Shape Data
  values, labels and prompts, layer names, comments and hyperlinks.
- A User value is replaced when it holds a Cyrillic letter or a replaced line. Other User
  values stay: Latin ones carry structure, such as `msvStructureType`. Shape names are
  replaced unless they are Microsoft stencil strings.
- Typed Shape Data values (a unit other than `STR`) stay. No fixture holds one, and the
  fixture text test fails on one.
- Emptied: the author, editor, title, subject, keywords, description, category, company,
  manager and hyperlink base of the document properties, and a window or template path that
  runs through a `Users` folder. Every date there becomes `2026-01-01T00:00:00Z`.
- Removed: every part that a thumbnail relationship points to, whatever its name, and
  `docProps/thumbnail.*`, with the relationships and content-type overrides that name them.
- Kept: step numbers (lines without letters, at most 6 characters), the branch words
  Да/Нет/Выход/Yes/No, and the strings Microsoft stencils put into their shapes.

The copy holds XML parts only. An original with another part (a picture, an embedded object, a
VBA project) is refused with exit 1: such a part can carry text that the tool cannot replace.
Remove it in Visio and save again. Every XML part is written anew, so no comment, processing
instruction or document type declaration survives. A DST that names SRC, by path or by link, is
refused with exit 2. The tool prints `anonymized: N distinct lines replaced, M reported`, then a
`reported:` line for each replaced Shape Data label, prompt or format, User value, layer name,
hyperlink or field cell, Comment cell, shape name and custom property.

No mode prints an original string or a path it was given. A line is named by its kind, its
length and its fingerprint: the first 12 hex digits of its SHA-256. A failure prints one line,
the reason without the file, and exits 1; a usage error exits 2. The fingerprint is not keyed,
so it stays the same from run to run; the `--known` file relies on that. A short line can be
recovered from its fingerprint by trying candidates. The output of every mode therefore stays
with the maintainer, like the known file: it does not go into an issue, a commit or a review.

`--verify SRC.vsdx DST.vsdx` checks a copy against its original without reusing the transform.
It refuses SRC and DST that are one file or equal bytes. From SRC alone it takes the lines that
the copy must not keep: every line of the carriers above, less the kept lines and the stencil
strings. Each must be absent from every part of the copy in five spellings: raw, XML-escaped,
JSON-escaped, NFC and NFD. A line of 3 or more characters counts anywhere in a value; a shorter
line counts only as a whole line of a value. Then it walks both XML trees, allows differences
only in text and the listed cells, reports a carrier line left unchanged and checks that the
replacement is one-to-one. These are problems too:

- a part of the copy that is not XML, or that holds a comment, a processing instruction or a
  document type declaration;
- a part list other than the original's less the thumbnail parts;
- residue: a line with a Cyrillic letter that the pages, `windows.xml`, `comments.xml` or the
  document properties of the copy keep. Exempt are placeholders, kept lines, stencil strings,
  default page names and the headings of `app.xml`. A residue line sits in a carrier that the
  tool does not know. Masters, themes, styles and validation rules hold stencil strings and are
  not searched for residue.

It prints `verify: N replaced lines checked, M original lines searched, K problem(s)` and up to
50 problems, such as `LEAK: KIND, LENGTH chars, sha256 FINGERPRINT, still in PART` or
`RESIDUE: PART keeps a Cyrillic line that no carrier replaces, LENGTH chars, sha256 FINGERPRINT`.
It exits 0 without a problem and 1 with one, or when an input cannot be read.

Verification of the committed copies, 2026-12-09, with the checks above:

| Fixture | Replaced lines checked | Original lines searched | Problems |
| :--- | ---: | ---: | ---: |
| `cff-swimlanes-a` | 24 | 27 | 0 |
| `cff-swimlanes-b` | 50 | 53 | 0 |
| `flowchart-decisions-a` | 202 | 202 | 0 |
| `flowchart-decisions-b` | 142 | 142 | 0 |
| `integration-map-legend` | 345 | 347 | 0 |

`--scan ORIG_DIR PATH... [--known FILE]` takes the originals from `ORIG_DIR` and its
subdirectories. Every Visio file there (`.vsdx`, `.vsdm`, `.vssx`, `.vssm`, `.vstx`, `.vstm`,
`.vsd`, `.vss`, `.vst`, `.vdx`, `.vsx`, `.vtx`) gives its file name, with and without the
extension. Each OPC package among them (the first six extensions) also gives the lines that
`--verify` requires absent from a copy; no copy is made. `ORIG_DIR` holds originals only: an anonymized copy
under it counts as an original, and its file name becomes a string to search for.

It searches each PATH, a file or a directory, by the same two rules and in the same five
spellings. A directory is walked without `.git`, `.venv`, `node_modules` and `__pycache__`. A
ZIP is opened, and the ZIPs inside it to depth 3. A symlink is read as its link text. The scan
reads values, not markup: XML text, attributes and comments, JSON strings, other text as decoded.
Binary data and text that is not UTF-8 are also searched as bytes, in UTF-8, UTF-16LE, UTF-16BE
and CP1251, by the first rule only. Every path and ZIP part name is searched too.

A hit prints the path, each original name or line in it replaced by `<original N name>` or
`<original N line>`; then the original by its number, the kind, the length, the fingerprint and
the place: `value line N` or `byte N`. `--known FILE` lists the fingerprints of lines that the
maintainer reviewed as generic words: 8 to 64 hex digits of the SHA-256 per line, `#` starts a
comment. Their matches are counted, not reported. The file lies beside the originals and is never
committed.

These are errors, one line each, and are not searched:

- a file or ZIP member over 64 MiB, or a member compressed other than stored or deflated;
- a ZIP that does not open, or a ZIP nested deeper than 3;
- a file or folder that cannot be read, or a file that does not fit in memory;
- an original that cannot be read.

The summary reads `scan: N originals, M strings, F files, P ZIP parts: H hit(s); K known
string(s) matched T time(s); U known entr(ies) matched nothing; E error(s)`. The scan exits 0
when it finds no hit and no error, and 1 otherwise. It also exits 1 when `ORIG_DIR` holds no
Visio file, when a folder under it cannot be read and when the PATHs hold no file.

Scan of the tree, 2026-12-09, with the checks above: 8 originals gave 845 strings. The scan
read the 2426 tracked, staged and untracked files and their 399 ZIP parts: 0 hits, 0 errors.
25 known strings matched 223 times; no known entry went unused.

## How the repository checks them

The originals stay with the maintainer, so CI cannot run `--verify`.
`scripts/vsdx2md/tests/test_fixture_text.py` checks the committed copies instead. It reads
every text carrier of every part:

- element text;
- the name, prompt, description, document, target and typeface attributes;
- every cell value and the string literals in formulas;
- the names of user, Shape Data, hyperlink, layer and action rows.

Structural attributes are skipped, each for a stated reason: identifiers and references,
schema names, units, package metadata and DrawingML enumerations. The rules:

- Each line with letters is a placeholder or a line of
  `scripts/vsdx2md/tests/fixture_allowlist.txt`: exact Microsoft stencil, template, theme and
  rule-set strings, the branch words, and `re:` patterns for technical values. Each `re:` line
  follows a comment that names its source, and none matches the probe strings of the test: a
  date, an IP address, a phone number, a Cyrillic word and a Latin name.
- No string holds a dotted-quad address.
- A line without letters in shape text or an untyped Shape Data value has at most 6
  characters.
- No fixture holds a typed Shape Data value.
- No fixture has a thumbnail part, a `docProps` date other than `2026-01-01T00:00:00Z`, or a
  ZIP entry time other than 1980-01-01 00:00.
- Each fixture holds XML and `.rels` parts only: a picture, an embedded object or a VBA
  project could carry text that the scan above does not read.

The test plants a string in each carrier to prove that the scan reads it.

## Replacing a fixture

1. Anonymize: `python3 -I scripts/anonymize_vsdx.py ORIGINAL.vsdx examples/NAME.vsdx`. An
   original with a picture, an embedded object or a VBA project is refused: remove them in Visio
   and save again.
2. Verify: `python3 -I scripts/anonymize_vsdx.py --verify ORIGINAL.vsdx examples/NAME.vsdx` —
   exit 0 and `0 problem(s)`.
3. Scan the files a commit can hold, from the repository root. Exit 0, and each `scan:` line
   reads `0 hit(s)` and `0 error(s)`:

   ```bash
   git ls-files -z --cached --others --exclude-standard |
       xargs -0 python3 -I skills/vsdx/scripts/anonymize_vsdx.py --scan ORIG_DIR --known FILE
   ```

   A plain `.` would also read ignored files, `ORIG_DIR` among them. Add a fingerprint to the
   known list only for a word that ordinary text shares with the originals.
4. Run the unit tests. A new stencil string fails `test_fixture_text.py`: read it, and add it to
   the allowlist only when a stencil wrote it, not the author.
5. Update the pinned counts in the tests and in this file.
