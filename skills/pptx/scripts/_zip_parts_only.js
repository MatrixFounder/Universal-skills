// Repack a generated OOXML package without ZIP folder entries (WI-038).
//
// docx-js and pptxgenjs write through JSZip, which adds an entry for every
// folder ("word/", "ppt/slides/", "_rels/", ...). An OPC package consists of
// parts only and Office never writes folder entries; Word opened through a
// cloud co-editing service has been reported to refuse such files. The
// parts are copied unchanged, in their original order, with their dates.
//
// Used by md2docx.js / html2docx.js (docx) and md2pptx.js / outline2pptx.js
// (pptx). The two skills carry identical copies; edit the docx one and copy.

"use strict";

const JSZip = require("jszip");

async function withoutFolderEntries(buffer) {
    const source = await JSZip.loadAsync(buffer);
    const names = Object.keys(source.files);
    const parts = names.filter((name) => !source.files[name].dir);
    if (parts.length === names.length) return buffer;
    const out = new JSZip();
    for (const name of parts) {
        const entry = source.files[name];
        out.file(name, await entry.async("nodebuffer"), {
            binary: true,
            createFolders: false,
            date: entry.date,
        });
    }
    return out.generateAsync({
        type: "nodebuffer",
        compression: "DEFLATE",
        compressionOptions: { level: 6 },
    });
}

module.exports = { withoutFolderEntries };
