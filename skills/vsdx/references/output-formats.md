# Output formats of `vsdx2md.py`

`vsdx2md.py` emits one drawing as Markdown (the default) or as JSON (`--format json`). Both
carry the same graph. The Markdown is for reading and citing; the JSON is for filtering and
traversal, and holds the geometry that the Markdown leaves out.

## Markdown

### Passport

The passport opens the document and is at most 30 lines, so a reader of a pack can stop after
it. `--brief` emits the passport only.

```text
# cff-swimlanes-a.vsdx

Visio drawing: 1 page, 14 elements, 4 links, 7 containers.

- Page 1 — Страница-1: 14 elements, 4 links, 7 containers
- Lanes (3): «Текст 002», «Текст 003», «Текст 004»
- Structures: lanes 3, phases 3, containers 1, groups 7
- Link ends: 8 glued, 0 attached by position, 0 dangling
- Warnings: unreachable-element 2
```

- The page lines list the first 12 pages; one more line gives the number of the others.
  Background pages are marked `(background)`.
- `Lanes` lists up to 12 lane titles, each cut to 30 characters.
- `Structures` counts decisions, lanes, phases, containers, groups and images; a zero count is
  left out.
- `Warnings` gives the count per code, or `none`.
- When links take their arrowheads from the theme, one more line counts them:
  `- Direction: N links with unresolved arrowheads from the theme; source and target are a
  guess`. The guess: the link points to an end whose arrowhead resolved; failing
  that, away from an end that resolved to no arrowhead; with both ends unresolved, from begin
  to end.
  The graph treats such a link as directed from its begin to its end; the drawing itself does
  not confirm that direction.

### Page section

Each page has a section `## Page N — <name>` with a size line, then four parts. The size line
reads `Size 11.69 × 8.27 in · 14 elements · 4 links · 7 containers` and names the background
page, when the page has one.

**Elements**: one row per element, top to bottom, then left to right.

```text
| ID | Master | Text | In | Data |
| --- | --- | --- | --- | --- |
| #43 | Start/End | Текст 012 | lane «Текст 003»; phase «Текст 006» | Функция: Текст 003 |
```

- `ID` is the Visio shape ID, unique within the page. `vsdx_fragment.py --shapes` takes it.
- `In` lists lanes, then phases, then containers. `inside #ID` names the element that holds a
  member; `group #ID` names a group that is itself an element.
- `Master` is the master name; an image without a master shows `image`.
- `Data` lists the non-empty Shape Data as `label: value`, then each hyperlink as
  `link: address#subaddress (description)`.

**Links**: one row per link.

```text
| ID | From | Dir | To | Label | Style |
| --- | --- | --- | --- | --- | --- |
| #33 | #43 «Текст 012» | → | #45 «Текст 013» | Текст 011 | #5b9bd5 1 pt |
| #77 | #30 «Текст 010» | → | #68 «Текст 018 Текст 019» | — | #5b9bd5 pattern 2 1 pt |
```

- `Dir`: `→` from the left column to the right one; `↔` both ways; `—` no arrowhead;
  `→ (theme)` an arrowhead the theme defines and the converter could not resolve.
- An end names an element as `#ID «text»`, a container as `#ID lane «title»`, and another link
  as `#ID (link)`. An end that is not glued shows `(by position)` after the shape it touches,
  or `(nothing at x, y)` in page inches.
- `Style`: the line colour, `pattern N` unless the pattern is 1 (solid) or unresolved, and the
  weight in points. `theme` stands for an unresolved themed value.

**Containers**: one line per lane, phase or container with its title and members.

```text
- lane #8 «Текст 003»: #27, #43, #55, #63, #65, #66
- phase #21: no members
```

**Warnings**: one line per warning, the code and then the message
([warning-codes.md](warning-codes.md)); `- none` when the page has none.

Table cells escape `|` and `\` and write line breaks as `<br>`. An empty cell is `—`. A text in
«» is cut to 40 characters with `…`; the `Text` column holds the full text.

## JSON (`--format json`)

One document on one line, UTF-8, `"schema": "vsdx2md/1"`. The shape, one entry per list:

```text
{"schema": "vsdx2md/1", "file": "cff-swimlanes-a.vsdx", "pages": [{
  "index": 1, "id": "4", "name": "Страница-1", "name_u": "Page-1",
  "background": false, "background_page": null, "width_in": 11.693, "height_in": 8.268,
  "stats": {"shapes": 42, "elements": 14, "links": 4, "containers": 7, "ends_glued": 8,
            "ends_position": 0, "ends_dangling": 0, "groups": 7, "images": 0, "skipped": 0},
  "elements": [{"id": "55", "master": "On-page reference", "kind": "shape", "text": "1",
                "bbox": [x0, y0, x1, y1], "containers": ["8", "57"], "inside": null, "group": null,
                "data": [{"label": "Function", "name": "Function", "value": "Текст 003"}],
                "hyperlinks": []}],
  "links": [{"id": "33", "master": "Dynamic connector", "label": "Текст 011",
             "direction": "forward",
             "style": {"color": "#5b9bd5", "pattern": "1", "weight_pt": 1.0},
             "from": {"ref": "43", "kind": "element", "how": "glued",
                      "x": 3.14, "y": 6.204, "distance": 0.0},
             "to": {...}}],
  "containers": [{"id": "1", "kind": "container", "title": "Текст 001",
                  "bbox": [x0, y0, x1, y1], "members": []}],
  "warnings": [{"code": "unreachable-element", "refs": ["27"], "message": "..."}]}]}
```

- IDs are strings. `bbox` is `[x0, y0, x1, y1]` in page inches, origin at the bottom left,
  3 decimals.
- `kind` of an element: `shape`, `group` or `image`. `kind` of a container: `lane`, `phase` or
  `container`.
- `direction`: `forward`, `both`, `none` or `theme`.
- `style.color` is `#rrggbb`, `theme` or empty; `style.pattern` is the pattern number as a
  string, `theme` or empty; `style.weight_pt` is `null` for a themed weight.
- A hyperlink carries `address`, `subaddress` and `description`.
- An end: `ref` is the ID it attaches to, `null` when dangling. `kind` is `element`,
  `container`, `link` or `null`. `how` is `glued`, `position` or `dangling`. `x`, `y` is the
  end point in page inches. `distance` is the gap to the box of a shape attached by position.
- `stats.skipped` counts 2D shapes with no text, no Shape Data and no glue: decoration, not
  elements.

## Choosing a format

| Task | Format |
| :--- | :--- |
| Context for a later task, a pack of files | Markdown; `--brief` for a large pack |
| A question about one diagram | Markdown; JSON when the answer needs a traversal |
| Geometry, nearest shapes, own checks | JSON |
