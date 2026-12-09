# How `vsdx2md.py` reads a Visio package

Read this when an answer depends on why a value came out as it did: a missing arrow, a text
that differs from the picture, an element in an unexpected lane, a link end `by position`.

## The package

A `.vsdx` (or macro-enabled `.vsdm`) is a ZIP of XML parts. The converter follows
`_rels/.rels` to `visio/document.xml`, then its relationships to the pages, the masters and the
theme. It reads with the standard library only. The size on disk and the ZIP end record are
checked before the ZIP is opened, the entry list when it opens, and each part when it is read,
before it is parsed:

| Input | Exit |
| :--- | :--- |
| A binary (OLE/CFB) file: `.vsd`, `.vss`, `.vst`, or a password-protected package | 3 |
| Not a ZIP; a ZIP without a Visio document part; a package without pages (a stencil) | 1 |
| A file over 256 MiB on disk; an end record that announces over 10 000 entries; a central directory over 4 MiB | 1 |
| Over 256 MiB declared in all; an encrypted entry | 1 |
| An entry packed other than stored or deflated; entry names that differ only in case | 1 |
| A part over 64 MiB, with a DOCTYPE, or in UTF-16 | 1 |
| A part over 2 000 000 elements (4 000 000 in all parts), or nested deeper than 200 | 1 |
| A damaged entry; malformed XML; a shape ID that is not one to ten digits, or that repeats on its page | 1 |

Parts that the converter never reads, such as pictures and embedded objects, are not checked.
The work and output limits are listed in SKILL.md §6.

## One shape, resolved

A shape on a page stores only what differs from its master. Each cell resolves in order:

1. the shape instance;
2. its master shape (a group member uses the master shape named by its `MasterShape`);
3. the style-sheet chain of the cell's category: `LineStyle` for line and arrow cells,
   `FillStyle` for fill and shadow cells, `TextStyle` for character, paragraph, tab and
   text-block cells. Any other cell, geometry included, belongs to no style and resolves from
   the instance and the master shape only. An instance whose style for a category differs
   from its master's skips the master for that category.

A style chain is followed until a sheet repeats, or for at most 64 sheets, so a chain
A → B → A ends. Text comes from
the instance, otherwise from the master. Fields show their displayed value, otherwise the
value of their `Field` row.
Shape Data merges the master's rows with the instance's; a row is left out when it is
invisible, empty or `No Formula`. The label is the row's `Label`, otherwise its name.

A master's name is its `NameU` without a trailing `.NN`: copies `Process.12` and `Process`
are one master.

## Themed values

Many current stencils, the flowchart shapes among them, store `Themed` instead of a value.
The converter resolves arrowheads and the line pattern through the theme line style:

- the theme part is the one whose scheme matches the shape's or the page's connector scheme
  index, or the page's theme index; a document with one theme part uses it;
- `QuickStyleLineMatrix` = N selects line style N of the connector line styles (of the shape
  line styles when `QuickStyleType` = 1).

What stays unresolved is marked: a direction `theme` (`→ (theme)` in Markdown, its source and
target a guess, see **Direction** below), a colour or pattern `theme`, a themed weight left out.
Variant styles (matrix values of 100 and above) are not resolved.

## Elements, links, containers

Every shape carries an ID of one to ten digits that no other shape of its page repeats; the
output cites shapes by it. The first matching rule classifies a shape:

1. **Link**: a 1D shape (it has `BeginX`) at the top level, or a nested 1D shape with an end
   glued to a shape that exists and is no guide. Other nested 1D shapes are drawing, such as
   legend samples.
2. **Ignored**: a guide.
3. **Container**: `msvStructureType` = `Container`; a lane for category `Swimlane`, a phase for
   `Phase`. List and heading shapes are structure; their sub-shapes are never elements.
4. **Image element**: a `Foreign` shape (picture, OLE object). Its content is not read.
5. **Split group**: a group that holds a glued link end. Its members become elements of their
   own. A member covering at least 90 % of the group's box is the group's body: glue on the
   group goes to the body.
6. **Element**: any other shape with text, Shape Data or a glued end. A group element's text
   joins its members' texts. Shapes with none of these are decoration (`stats.skipped`).

**Link ends.** Glue (the `Connects` part) names the shape an end is attached to; the end goes
to that shape or its nearest ancestor that is an element, a container or a link. An unglued
end attaches to the nearest element within 0.15 in (0 inside a box; the smaller box wins a
tie) and is marked `by position`. An end with nothing in reach is dangling.

**Direction.** An end arrow alone: begin → end. A begin arrow alone: end → begin. Both: `↔`.
None: `—`. An arrowhead from the theme that cannot be resolved: `→ (theme)`. That link points to
an end whose arrowhead resolved; failing that, away from an end that resolved to none; with both
ends unresolved, from begin to end. The table always prints the source on the left.

**Containers.** Membership comes from the container references Visio writes
(`DEPENDSON` in the `Relationships` formula): a type-1 reference on a container names a
member, a type-4 reference on a shape names a container that holds it. A reference to another
container adds no member, so two containers that list each other end with no members from it.
A container that no element names and that lists nothing itself holds every element whose box
centre lies inside its box and whose box is smaller than its own. Its own type-4 reference to
an outer container does not count as a list. An element can be in a lane and a phase at once.
The title is the container's heading text.

## Geometry

Boxes are axis-aligned, in page inches, origin at the bottom left, through every parent
group's position, rotation and flip. A scaled drawing (say 1:10) is converted to paper inches,
which is also what LibreOffice renders.

## Limits

- Binary `.vsd` is not read (exit 3); Visio objects embedded in Word, Excel or PowerPoint files
  are not extracted.
- Images and OLE objects are elements without content (`uninterpreted-shape`).
- Text formatting, fonts and colours of shapes are not reported; only links carry a style.
- Layer visibility is not applied: a shape on a hidden layer is read like any other.
  Comments, data graphics and data-source links are not read.
- Glue to a guide counts as no glue; the end is then attached by position or dangling.
- A connector whose route visually ends elsewhere than its end point is read by its end point.
