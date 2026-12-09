# Warning codes of `vsdx2md.py`

Each page section ends with `### Warnings`. A line is `` `code` message ``; JSON carries
`{"code", "refs", "message"}`, where `refs` lists the IDs the warning is about. The passport
counts the warnings per code.

| Code | Condition | `refs` |
| :--- | :--- | :--- |
| `dangling-end` | A link end has no glue and no element within 0.15 in (containers are no candidates) | the link |
| `attached-by-position` | A link end has no glue; it was attached to the nearest element within 0.15 in | the link, the element |
| `decision-branches` | A decision element has fewer than 2 branches | the decision |
| `unreachable-element` | On a flow page: a linked element no start element reaches, or an isolated element | the element |
| `uninterpreted-shape` | An image or embedded OLE object (`Type="Foreign"`), element or not: its content is not read | the image element; for an image that is no element, the element or container that holds it, or nothing |

## Terms

- **Decision element**: master `Decision` or `Diamond`, or the category `Decision`
  (`User.msvShapeCategories`). Any page with such an element is a flow page, an integration
  map included.
- **Directed link**: direction `forward`, or `theme` (an arrowhead the theme gives that the
  converter cannot resolve; read begin → end). `both` and `none` links are undirected.
- **Branches of a decision**: its outgoing directed links plus its undirected links. When no
  directed link enters the decision, one undirected link is its entry and is not a branch.
- **Terminator**: master `Start/End` or `Terminator`, or the category `Start/End`.
- **Start element**: a terminator, or a linked element that no directed link enters. A
  sub-flow that begins at an ordinary step therefore has a start, and is not reported.
- **Flow page**: a page with at least one link, and a decision element or a terminator.
  `unreachable-element` runs on flow pages only.
- **Reachable**: on a path from a start element, along directed links forward and undirected
  links both ways.
- **Isolated element**: an element without links whose master has more linked than unlinked
  elements on the page. An element without a master is never isolated: titles, notes and
  callouts usually have none. Images and elements inside other elements take no part.

## Messages

From the fixtures:

```text
link #89: the target end is not glued; it touches #193 «Текст 050 Текст 051 Текст 052 Текст 053…» (0.00 in away)
decision #546 «Текст 197» has 1 outgoing link
#27 «Текст 007 Текст 008 Текст 009» has no links, while 3 of 5 «Process» shapes on the page are linked
```

From synthetic test drawings (no fixture has these cases):

```text
link #3: the target end is attached to nothing (it lies at x=4.50, y=1.00 in)
decision #2 «D» has 1 outgoing link (2 links without direction, one taken as its entry)
#7 «C» is not reachable from a start element
#5: image or embedded object; its content is not read
#12 holds an image or embedded object (shape ID 14); its content is not read
image or embedded object (shape ID 9) outside any element; its content is not read
```

## How to report a warning

1. Quote the code and the IDs, then explain the condition with the terms above.
2. `attached-by-position` is usually a drawing slip: the line was dropped next to the shape, not
   glued to it. The graph uses the attachment; say that the connection is probable, not drawn.
3. `decision-branches` reports what is drawn. A branch may be missing, or two branches may
   share one line. The author decides which.
4. `unreachable-element` on a linked element points at a cycle without an entry or at a link
   drawn the wrong way. On an isolated element it points at a step that was never connected.
5. `uninterpreted-shape`: say that the picture was not read. Offer `vsdx_fragment.py` to show it.

## Measured on the fixtures (2026-12-09)

| Fixture | Warnings |
| :--- | :--- |
| `flowchart-decisions-a` | `decision-branches` 22, `attached-by-position` 1 |
| `flowchart-decisions-b` | `decision-branches` 12 |
| `cff-swimlanes-a` | `unreachable-element` 2 |
| `cff-swimlanes-b` | `unreachable-element` 8 |
| `integration-map-legend` | `attached-by-position` 32 |

The flagged decisions of the flowcharts were checked against the drawing: they lack the branch
the reader expects. On `cff-swimlanes-b`, 14 numbered `On-page reference` markers without links
are not reported: the page links 4 of its 18 markers, so the marker master is not a flow step.
