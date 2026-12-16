# Third-Party Notices

This repository (Universal-skills) is licensed under the Apache License,
Version 2.0. See [LICENSE](LICENSE) for the full license text.

Some files bundled under `skills/*/scripts/office/schemas/` and some
dependencies used at runtime are authored by third parties and remain
under their respective licenses. No source code from Anthropic's
proprietary `docx`, `pptx`, `xlsx`, or `pdf` skills has been copied into
this repository; all implementations are original work written against
public specifications.

## Format Specifications (documents, not bundled)

Published format specifications this repository implements against. The
specification text itself is not redistributed here.

- **DESIGN.md** — an open, plain-text format for design systems (YAML
  design tokens plus a markdown rationale body).
  Publisher: Google LLC (`google-labs-code/design.md`).
  License: Apache License, Version 2.0.
  Source: https://github.com/google-labs-code/design.md
  Used by: `design-md` (the skill authors, validates and exports files in
  this format; the specification is consulted, never copied, and no
  upstream `examples/` file is redistributed).

## XML Schema Definitions

OOXML schemas are distributed unchanged from their public sources.

- **ECMA-376 / ISO/IEC 29500** (Office Open XML — WordprocessingML,
  SpreadsheetML, PresentationML, DrawingML, Open Packaging Conventions,
  Markup Compatibility Extensions)
  Publisher: Ecma International, © Ecma International and ISO/IEC.
  Source: https://ecma-international.org/publications-and-standards/standards/ecma-376/
  Ecma International publishes its standards free of charge and permits
  their copying for implementation purposes. See the Ecma Code of Conduct
  in Patent Matters and Ecma Copyright Policy.

- **Microsoft Open Specification Promise** — namespace extensions used
  by modern Microsoft Office (`w14`, `w15`, `w16cid`, `w16cex`, `w16du`,
  `w16sdtdh`, `w16sdtfl`, `w16se`, and related).
  Source: https://learn.microsoft.com/en-us/openspecs/office_standards/
  OSP text: https://learn.microsoft.com/en-us/openspecs/dev_center/ms-devcentlp/51c5a3fd-e73a-4cec-b65c-3e4094d0ea12

- **W3C Document License** — `xml.xsd` (XML namespace schema).
  Source: https://www.w3.org/2001/xml.xsd
  License: https://www.w3.org/copyright/document-license/

## Python Libraries (runtime dependencies)

Installed via `pip install -r scripts/requirements.txt` in each skill
(except where a row notes a **soft-optional** manifest such as
`requirements-ocr.txt`, installed only on demand via an `install.sh` flag).
None are bundled in this repository.

| Package | License | Used by |
|---|---|---|
| `lxml` | BSD-style | docx, xlsx, pptx (XML parsing, XSD validation) |
| `defusedxml` | PSF License | docx, xlsx, pptx (safe XML parsing) |
| `python-docx` | MIT | docx (template fill, document manipulation) |
| `openpyxl` | MIT-style | xlsx (workbook creation, editing, validation) |
| `pandas` | BSD-3-Clause | xlsx (tabular data loading) |
| `regex` | Apache-2.0 | xlsx (rule-eval per-cell `timeout=` parameter — stdlib `re` lacks this; xlsx-7 / `xlsx_check_rules.py`) |
| `python-dateutil` | Apache-2.0 / BSD-3-Clause dual-licensed | xlsx (`--treat-text-as-date` opt-in date parser; xlsx-7) |
| `ruamel.yaml` | MIT | xlsx (YAML 1.2 loader with event-stream alias rejection — PyYAML's `safe_load` does NOT block alias expansion; xlsx-7) |
| `python-pptx` | MIT | pptx (presentation manipulation) |
| `Pillow` | HPND | pptx (image composition for thumbnails); vsdx (fragment crops, preview grids); design-md (**optional** image decoding for `extract-palette` — without it the script falls back to its own stdlib PNG decoder) |
| `pypdf` | BSD-3-Clause | pdf (merge, split, metadata) |
| `pdfplumber` | MIT | pdf (layout-aware text/table extraction) |
| `weasyprint` | BSD-3-Clause | pdf (Markdown/HTML → PDF) |
| `markdown2` | MIT | pdf (Markdown → HTML preprocessing) |
| `ocrmypdf` | MPL-2.0 | pdf (OCR scanned PDFs → searchable PDF; **soft-optional**, installed via `scripts/requirements-ocr.txt` only with `install.sh --with-ocr`) |
| `httpx` | BSD-3-Clause | html (URL fetch transport) |
| `trafilatura` | Apache-2.0 | html (lite article + title/date/author extraction) |
| `playwright` | Apache-2.0 | html (headless Chromium engine for JS/SPA pages; **soft-optional**, installed via `scripts/requirements-chrome.txt` only with `install.sh --with-chrome`) |
| `yt-dlp` | Unlicense (public domain) | transcript-fetcher (YouTube/Vimeo/X.com metadata + caption/audio download — the only hard runtime dependency of this skill) |
| `mcp` (MCP Python SDK) | MIT | mcp-builder (`scripts/connections.py` — MCP client for the evaluation harness) |
| `anthropic` (Anthropic Python SDK) | Apache-2.0 | mcp-builder (`scripts/evaluation.py` — Claude Messages API client for the evaluation harness) |
| `httpx2` | BSD-3-Clause | mcp-builder (`scripts/connections.py` — HTTP client carrying `-H` headers on Streamable HTTP; also a dependency of `mcp` and `anthropic`) |

## JavaScript Libraries (runtime dependencies)

Installed via `npm install` in each skill's `scripts/` directory, except
where a row states it is invoked on demand via `npx`. None are bundled in
this repository.

| Package | License | Used by |
|---|---|---|
| `docx` (docx-js) | MIT | docx/md2docx.js |
| `@modelcontextprotocol/server`, `/client`, `/node`, `/express` (MCP TypeScript SDK v2); `zod`; `express`; `typescript`; `tsx` | Apache-2.0 (MCP SDK, `typescript`); MIT (`zod`, `express`, `tsx`) | mcp-builder **test only** — `scripts/tests/check_ts_guide.sh` installs them into a temporary directory from the committed `scripts/tests/fixtures/ts_guide/package-lock.json` to build the TypeScript guide's examples. Not a runtime dependency of the skill; no copy lives in this repository |
| `@google/design.md` | Apache-2.0 | design-md (`scripts/lint`, `scripts/check-contrast`) — **not installed and not bundled**: the pinned version `@google/design.md@0.5.0` is fetched and run on demand via `npx --yes`, so no copy of it lives in this repository and no `package.json` depends on it |
| `marked` | MIT | docx/md2docx.js, pptx/md2pptx.js |
| `mammoth` | Apache-2.0 | docx/docx2md.js |
| `turndown` | MIT | docx/docx2md.js (via the docx-mastered `html2md_core.js`); html (byte-identical replica) |
| `turndown-plugin-gfm` | MIT | docx/docx2md.js (via `html2md_core.js`); html (byte-identical replica) |
| `image-size` | MIT | docx/md2docx.js |
| `pptxgenjs` | MIT | pptx/md2pptx.js, pptx/outline2pptx.js |
| `jszip` | MIT OR GPL-3.0-or-later (used under MIT) | docx/md2docx.js, docx/html2docx.js, pptx/md2pptx.js, pptx/outline2pptx.js — via `_zip_parts_only.js`, which repacks the generated package without ZIP folder entries (WI-038); also a dependency of `docx` and `pptxgenjs` |
| `@mermaid-js/mermaid-cli` | MIT | docx/md2docx.js (optional mermaid rendering) |
| `katex` | MIT | pdf/katex_render.js (optional `$…$`/`$$…$$` → MathML for weasyprint); docx/_math_lib.js (own copy, `$…$`/`$$…$$` → MathML → OMML) |
| `mathml2omml` | LGPL-3.0-or-later | docx/_math_lib.js (MathML → OOXML `<m:oMath>`; dynamically-loaded npm dependency, same usage pattern as the LGPLv3 LibreOffice invocation in `_soffice.py` — never statically linked or modified) |

## External Command-Line Tools (not bundled, invoked via PATH)

| Tool | License | Used by |
|---|---|---|
| LibreOffice (`soffice`) | MPL-2.0 | docx (accept changes), xlsx (recalc), pptx (convert to PDF, thumbnails), vsdx (page → PDF: fragment, preview) |
| Poppler (`pdftoppm`, `pdfinfo`) | GPL-2.0-or-later | pptx (thumbnails); vsdx (`pdfinfo` page size and `pdftoppm` crop in `vsdx_fragment.py`) |
| Pandoc | GPL-2.0-or-later | optional alternative paths in docx/pdf |
| Tesseract OCR (`tesseract`) | Apache-2.0 | pdf (OCR engine behind `pdf_ocr.py`); pptx (OCR engine behind `pptx2md.py --ocr`, called directly per image — NOT via ocrmypdf/ghostscript). Soft-optional; needs the `eng`+`rus` language data |
| Ghostscript (`gs`) | AGPL-3.0-or-later | pdf (PDF rasterize/repair invoked by `ocrmypdf` for `pdf_ocr.py`; soft-optional) |
| Obsidian CLI (`obsidian`) | Proprietary freeware (Obsidian license; CLI ships with the desktop app ≥ 1.12) | obsidian-cli (drives the running Obsidian desktop app: link-safe rename/move, properties, tasks, daily notes, Bases, history) |
| FFmpeg (`ffmpeg`) | LGPL-2.1-or-later / GPL-2.0-or-later (build-dependent) | transcript-fetcher (**required** for X Broadcast/Space ASR — extracts a clean audio-only `m4a` from the HLS stream; also used by the `whisper`/`whisper.cpp` backends to make a 16 kHz WAV). Soft-optional; detected at runtime. |
| MacWhisper (`mw`) | Proprietary (MacWhisper app; the `mw` CLI ships with it, macOS) | transcript-fetcher (ASR backend #1 — `mw transcribe`). Soft-optional. |
| OpenAI Whisper CLI (`whisper`) | MIT | transcript-fetcher (ASR backend #2 — needs `ffmpeg`). Soft-optional. |
| whisper.cpp (`whisper-cli` / `main`) | MIT | transcript-fetcher (ASR backend #3 — needs `ffmpeg` + a ggml model via `--asr-model`). Soft-optional. |

GPL- and AGPL-licensed tools are invoked as unmodified standalone binaries
via `subprocess` (Ghostscript indirectly, through `ocrmypdf`); this
repository does not link against, modify, or redistribute them.

## External Services (opt-in, called over HTTP — no code bundled)

| Service | Terms | Used by |
|---|---|---|
| Jina Reader (`r.jina.ai`) | Jina AI Terms of Service (external API; keyless free tier, optional `JINA_API_KEY`) | html (`--engine jina` ONLY — server-side render of a JS/anti-bot page). **Opt-in**: it is never called by the default `auto` engine. No Jina code or dependency is bundled; the skill simply makes an HTTPS request, sending the **target URL** to the service. Do not use for sensitive/internal URLs. |
| Claude API (`api.anthropic.com`) | Anthropic Commercial Terms of Service (external API; requires `ANTHROPIC_API_KEY`) | mcp-builder (`scripts/evaluation.py` ONLY — runs the evaluation questions). Called only when the user runs the harness. Each request **sends the evaluation question, the server's tool definitions, and every tool result** to the service, so tool output from the server under test leaves the machine. Endpoint is configurable (`ANTHROPIC_BASE_URL`). |
| OpenAI Whisper API (`api.openai.com`) — or any OpenAI-compatible transcription server (Groq, self-hosted, …) | OpenAI API Terms (or the configured provider's terms) | transcript-fetcher (`--asr-allow-cloud` ONLY — the lowest-priority cloud ASR backend). **Opt-in**: never called without the flag AND an API key. No OpenAI code/dependency is bundled; the skill makes an HTTPS request **sending the target audio** to the service. Endpoint is configurable (`TRANSCRIPT_FETCHER_OPENAI_BASE_URL` / `…_TRANSCRIBE_ENDPOINT`). Do not use for sensitive audio. |

## Adapted Content (bundled, derived from third-party work)

| Source | License | Where |
|---|---|---|
| [anthropics/skills](https://github.com/anthropics/skills) — `skills/mcp-builder/` | Apache-2.0 | `skills/mcp-builder/`. Derived and modified, each stating so in its header or footer: `SKILL.md`, `references/evaluation.md`, `references/node_mcp_server.md`, `references/node_mcp_server_v2.md` (from upstream commit `ca45fc4`), `references/python_mcp_server.md`, `references/python_mcp_server_v2.md` (written here against the Python SDK's documentation, reusing the structure and several passages of `node_mcp_server_v2.md`), `references/mcp_best_practices.md`, `scripts/evaluation.py`, `scripts/connections.py`. Copied unmodified: `scripts/example_evaluation.xml` and `examples/evaluation_example.xml` (the inline example of upstream `SKILL.md`). Original to this repository: `references/remote_clients_field_notes.md`, `scripts/install.sh`, `scripts/tests/`, `evals/`. The Apache-2.0 text is the repository's root [`LICENSE`](LICENSE) |

## Attribution

When redistributing this repository or its skills, retain this file
alongside `LICENSE` and do not remove the attribution blocks for
ECMA-376, the Microsoft Open Specification Promise, or the W3C Document
License that ship in `skills/*/scripts/office/schemas/`.
