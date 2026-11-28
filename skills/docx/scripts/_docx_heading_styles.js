// Heading styles shared by md2docx.js and html2docx.js (WI-040).
//
// Passed as docx-js `styles.default.heading1` … `heading6`, which REPLACE
// docx-js's own built-in heading styles. Declaring them instead through
// `styles.paragraphStyles` with the ids "Heading1"… wrote each style twice
// into word/styles.xml (docx-js's default, then ours): Word applies the
// last definition, but the package breaks the one-id-one-style rule and a
// reader that takes the first one renders docx-js's blue default.
//
// Every level keeps with the next paragraph (`keepNext`) and is never split
// across pages (`keepLines`), so a heading cannot end a page alone.
// Sizes are half-points (24 = 12 pt, the body size); spacing is twips.

"use strict";

function heading(size, before, after, outlineLevel, italics = false) {
    return {
        run: { size, bold: true, italics, font: "Arial" },
        paragraph: {
            spacing: { before, after },
            outlineLevel,
            keepNext: true,
            keepLines: true,
        },
    };
}

const HEADING_STYLES = {
    heading1: heading(32, 240, 240, 0),
    heading2: heading(28, 180, 180, 1),
    heading3: heading(24, 120, 120, 2),
    heading4: heading(24, 120, 60, 3, true),
    heading5: heading(22, 120, 60, 4),
    heading6: heading(22, 120, 60, 5, true),
};

module.exports = { HEADING_STYLES };
