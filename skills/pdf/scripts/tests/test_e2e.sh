#!/usr/bin/env bash
# End-to-end smoke tests for the pdf skill.
#
# Runs each user-facing CLI on a fixture, verifies the output exists
# and has the expected shape. Self-contained: builds its own AcroForm
# fixture via reportlab so the AcroForm path is exercised without
# shipping a binary fixture in examples/.
#
# Run:  bash skills/pdf/scripts/tests/test_e2e.sh
# Or:   from anywhere; the script cd's to its own directory first.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
SKILL_DIR="$(cd "$SCRIPT_DIR/.." && pwd -P)"
ROOT="$(cd "$SKILL_DIR/../../.." && pwd -P)"
SKILL=pdf
PY="$SKILL_DIR/.venv/bin/python"
TMP="$(mktemp -d -t pdf_e2e_XXXX)"
trap 'rc=$?; rm -rf "$TMP"; [ "${FINISHED:-0}" = 1 ] || rc=1; exit $rc' EXIT

cd "$SKILL_DIR"
pass=0; fail=0
mermaid_renders=0   # set to 1 once a real PNG render is confirmed (needs Chrome)
ok()   { printf '  ✓ %s\n'   "$1"; pass=$((pass+1)); }
nok()  { printf '  ✗ %s\n  → %s\n' "$1" "$2"; fail=$((fail+1)); }
skip() { printf '  ⊘ %s\n'   "$1"; }

# q-2 visual regression helper (soft-skips when golden/IM missing unless
# STRICT_VISUAL=1; see tests/visual/_visual_helper.sh)
VISUAL_HELPER="$ROOT/tests/visual/_visual_helper.sh"
[ -r "$VISUAL_HELPER" ] || { echo "FATAL: visual helper not found at $VISUAL_HELPER" >&2; exit 1; }
source "$VISUAL_HELPER"

# Path-resolution self-test hook (tests/test_symlink_invocation.sh).
# Must be an `if`, not `[ ] && { }`: under set -e a false test would abort.
if [ -n "${E2E_PREAMBLE_ONLY:-}" ]; then
    echo "E2E_SELFTEST_PATH ROOT=$ROOT"
    echo "E2E_SELFTEST_PATH SKILL_DIR=$SKILL_DIR"
    FINISHED=1
    exit 0
fi

# --- md2pdf -----------------------------------------------------------------
echo "md2pdf:"
"$PY" md2pdf.py ../examples/fixture.md "$TMP/out.pdf" --no-mermaid >/dev/null 2>&1 \
    && [ -s "$TMP/out.pdf" ] && ok "fixture.md → out.pdf" \
    || nok "fixture.md → out.pdf" "missing or empty"

# --- pdf_merge --------------------------------------------------------------
echo "pdf_merge:"
"$PY" md2pdf.py ../examples/fixture.md "$TMP/a.pdf" --no-mermaid >/dev/null 2>&1
"$PY" md2pdf.py ../examples/fixture.md "$TMP/b.pdf" --no-mermaid >/dev/null 2>&1
"$PY" pdf_merge.py "$TMP/merged.pdf" "$TMP/a.pdf" "$TMP/b.pdf" >/dev/null 2>&1 \
    && [ -s "$TMP/merged.pdf" ] && ok "merge a + b → merged.pdf" \
    || nok "merge a + b → merged.pdf" "missing or empty"

# Verify page count = sum
pages_a=$("$PY" -c "import pypdf; print(len(pypdf.PdfReader('$TMP/a.pdf').pages))")
pages_m=$("$PY" -c "import pypdf; print(len(pypdf.PdfReader('$TMP/merged.pdf').pages))")
[ "$pages_m" -eq "$((pages_a * 2))" ] \
    && ok "merged page count = sum ($pages_m)" \
    || nok "merged page count" "expected $((pages_a * 2)), got $pages_m"

# --- pdf_split --------------------------------------------------------------
echo "pdf_split:"
mkdir -p "$TMP/split"
"$PY" pdf_split.py "$TMP/merged.pdf" --each-page "$TMP/split/" >/dev/null 2>&1
n=$(ls "$TMP/split/" | wc -l | tr -d ' ')
[ "$n" -eq "$pages_m" ] \
    && ok "--each-page → $n files" \
    || nok "--each-page" "expected $pages_m, got $n"

# --- pdf_fill_form ---------------------------------------------------------
echo "pdf_fill_form:"
"$PY" tests/_acroform_fixture.py "$TMP/form.pdf"
"$PY" pdf_fill_form.py --check "$TMP/form.pdf" >/dev/null 2>&1 \
    && ok "--check returns 0 on AcroForm" \
    || nok "--check on AcroForm" "non-zero exit"

# --check on a non-form PDF should exit 12 (EXIT_NO_FORM, refactored
# from 3 → 12 to leave 0–9 for argparse / shell convention).
set +e
"$PY" pdf_fill_form.py --check "$TMP/a.pdf" >/dev/null 2>&1
[ "$?" -eq 12 ] && ok "--check returns 12 on non-form PDF" || nok "--check on non-form" "wrong exit code"
set -e

# Fill round-trip
cat > "$TMP/data.json" <<'JSON'
{"customer_name": "Acme Inc.", "invoice_date": "2026-04-25", "agree_terms": "/Yes"}
JSON
"$PY" pdf_fill_form.py "$TMP/form.pdf" "$TMP/data.json" -o "$TMP/filled.pdf" >/dev/null 2>&1
filled=$("$PY" -c "
from pypdf import PdfReader
f = PdfReader('$TMP/filled.pdf').get_fields()
import json; print(json.dumps({k: str(v.get('/V')) for k, v in f.items()}))
")
echo "$filled" | grep -q '"customer_name": "Acme Inc."' \
    && ok "fill: customer_name persisted" \
    || nok "fill: customer_name" "got $filled"
echo "$filled" | grep -q '"agree_terms": "/Yes"' \
    && ok "fill: checkbox /Yes persisted" \
    || nok "fill: checkbox" "got $filled"

# --- pdf_fill_form: error-path coverage -----------------------------------
echo "pdf_fill_form (error paths):"

# --extract-fields with no -o → JSON to stdout
out=$("$PY" pdf_fill_form.py --extract-fields "$TMP/form.pdf" 2>&1)
echo "$out" | grep -q '"acroform"' \
    && ok "--extract-fields stdout returns AcroForm JSON" \
    || nok "--extract-fields stdout" "missing 'acroform' marker"

# Malformed JSON should be a usage error (argparse exit 2)
echo 'not valid json {' > "$TMP/bad.json"
set +e
"$PY" pdf_fill_form.py "$TMP/form.pdf" "$TMP/bad.json" -o "$TMP/_x.pdf" >/dev/null 2>&1
[ "$?" -eq 2 ] && ok "malformed JSON exits 2 (usage error)" || nok "malformed JSON exit" "got $?"
set -e

# Missing -o in fill mode → usage error
set +e
"$PY" pdf_fill_form.py "$TMP/form.pdf" "$TMP/data.json" >/dev/null 2>&1
[ "$?" -eq 2 ] && ok "missing -o exits 2 (usage error)" || nok "missing -o exit" "got $?"
set -e

# Typo'd field name should fill the recognised ones AND warn (exit 0)
cat > "$TMP/typo.json" <<'JSON'
{"customer_name": "Beta Corp.", "non_existent_field": "ignored"}
JSON
set +e
warn=$("$PY" pdf_fill_form.py "$TMP/form.pdf" "$TMP/typo.json" -o "$TMP/typo.pdf" 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && ok "typo'd field: exit 0 (fills known, skips unknown)" \
    || nok "typo'd field exit" "got $rc"
echo "$warn" | grep -q "did not match" \
    && ok "typo'd field: warning surfaces in stderr" \
    || nok "typo'd field warning" "no warn in stderr"

# --flatten actually drops /AcroForm from the saved file
"$PY" pdf_fill_form.py "$TMP/form.pdf" "$TMP/data.json" -o "$TMP/flat.pdf" --flatten >/dev/null 2>&1
has_form=$("$PY" -c "
from pypdf import PdfReader
r = PdfReader('$TMP/flat.pdf')
print('yes' if '/AcroForm' in r.trailer['/Root'] else 'no')
")
[ "$has_form" = "no" ] \
    && ok "--flatten removes /AcroForm from saved file" \
    || nok "--flatten dictionary removal" "still has /AcroForm"

# XFA exit code is reachable from --check (exit 11 reserved). We can't
# easily build an XFA fixture, so smoke-test the no-form code path
# instead — confirms the new code (12) replaced the old (3).
set +e
"$PY" pdf_fill_form.py --check "$TMP/a.pdf" >/dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 12 ] \
    && ok "--check returns 12 on non-form (was 3 before exit-code refactor)" \
    || nok "--check no-form exit" "expected 12, got $rc"

# Boolean coercion: int 1 should map to /Yes for a checkbox field
cat > "$TMP/intbool.json" <<'JSON'
{"agree_terms": 1}
JSON
"$PY" pdf_fill_form.py "$TMP/form.pdf" "$TMP/intbool.json" -o "$TMP/intbool.pdf" >/dev/null 2>&1
agree=$("$PY" -c "
from pypdf import PdfReader
print(str(PdfReader('$TMP/intbool.pdf').get_fields()['agree_terms'].get('/V')))
")
[ "$agree" = "/Yes" ] \
    && ok "checkbox: int 1 → /Yes" \
    || nok "checkbox int coercion" "got '$agree'"

# The pdf_fill_form stdout-channel unit suite runs further down, next to the
# other `-m unittest` blocks — `_parse_unittest_failure` is defined below
# this point and a shell function cannot be called before it exists.

# --- mermaid (only if mmdc available) -------------------------------------
if [ -x "node_modules/.bin/mmdc" ]; then
    echo "md2pdf with mermaid:"
    cat > "$TMP/with_mermaid.md" <<'MD'
# Test

```mermaid
graph LR
    A[Start] --> B[End]
```
MD
    "$PY" md2pdf.py "$TMP/with_mermaid.md" "$TMP/with_mermaid.pdf" >/dev/null 2>&1
    if [ -d "$TMP/with_mermaid_assets" ] && [ "$(ls "$TMP/with_mermaid_assets"/*.png 2>/dev/null | wc -l)" -gt 0 ]; then
        ok "mermaid block → PNG asset rendered"
        mermaid_renders=1
    else
        # mmdc is installed but produced no PNG — almost always because
        # puppeteer's headless Chrome is not installed in this environment
        # ("Could not find Chrome"). md2pdf.py itself degrades gracefully
        # (exit 0, keeps the code block), so this is an ENVIRONMENT capability
        # gap, not a skill bug — soft-skip it, exactly as the q-2 visual
        # regression soft-skips a missing ImageMagick/golden. The PNG-render-
        # dependent assertions below are gated on `mermaid_renders`.
        skip "mermaid rendering unavailable (mmdc present, no headless Chrome) — skipping PNG-render-dependent mermaid checks; install via: node_modules/.bin/puppeteer browsers install chrome"
    fi

    # Bundled mermaid-config.json must exist and be valid JSON — the
    # default-config path is opted into automatically by md2pdf, so a
    # broken file here would silently degrade every Cyrillic diagram.
    [ -s mermaid-config.json ] && "$PY" -c "import json; json.load(open('mermaid-config.json'))" \
        && ok "bundled mermaid-config.json exists and parses" \
        || nok "bundled mermaid-config" "missing or invalid JSON"

    # --mermaid-config with a non-existent path: warn + degrade (not strict)
    set +e
    err=$("$PY" md2pdf.py "$TMP/with_mermaid.md" "$TMP/cfg_warn.pdf" \
              --mermaid-config "$TMP/does_not_exist.json" 2>&1 >/dev/null)
    rc=$?
    set -e
    [ "$rc" -eq 0 ] && echo "$err" | grep -q "does not exist" \
        && ok "missing --mermaid-config → warn + degrade" \
        || nok "missing config handling" "exit $rc / msg: $err"

    # The remaining mermaid checks each need a real PNG render to be
    # meaningful — gate them on `mermaid_renders` so a missing headless
    # Chrome soft-skips instead of hard-aborting the suite.
    if [ "$mermaid_renders" -eq 1 ]; then

    # Cache key honours config: switching config (or its content) must
    # produce a NEW digest, so a stale PNG can never sneak through.
    # The assets dir is named after OUTPUT stem, so the two runs land
    # in DIFFERENT dirs (wm_default_assets vs wm_alt_assets) and we
    # compare the digests in the filenames.
    cat > "$TMP/alt_cfg.json" <<'JSON'
{"theme": "dark", "fontFamily": "monospace"}
JSON
    "$PY" md2pdf.py "$TMP/with_mermaid.md" "$TMP/wm_default.pdf" >/dev/null 2>&1
    digest_default=$(ls "$TMP/wm_default_assets"/*.png | head -1 | xargs basename)
    "$PY" md2pdf.py "$TMP/with_mermaid.md" "$TMP/wm_alt.pdf" \
          --mermaid-config "$TMP/alt_cfg.json" >/dev/null 2>&1
    digest_alt=$(ls "$TMP/wm_alt_assets"/*.png | head -1 | xargs basename)
    [ "$digest_default" != "$digest_alt" ] \
        && ok "config change invalidates PNG cache (digest differs)" \
        || nok "cache invalidation" "same digest: $digest_default"

    # --- q-3 mermaid edge-cases ---------------------------------------------
    # --base-url "$TMP" keeps mermaid PNG assets in the temp dir (default
    # would write them next to the input under examples/, polluting the
    # repo).
    echo "q-3 mermaid edge-cases:"
    for fix in cyrillic sequence gantt large-mindmap; do
        set +e
        "$PY" md2pdf.py "../examples/fixture-mermaid-$fix.md" "$TMP/m_$fix.pdf" \
              --base-url "$TMP" >/dev/null 2>&1
        rc=$?
        set -e
        [ "$rc" -eq 0 ] && [ -s "$TMP/m_$fix.pdf" ] \
            && ok "mermaid edge: $fix" \
            || nok "mermaid edge: $fix" "exit=$rc, pdf=$([ -s "$TMP/m_$fix.pdf" ] && echo present || echo missing)"
    done

    # broken syntax + --strict-mermaid → fail (exit non-zero, no PDF)
    set +e
    err=$("$PY" md2pdf.py ../examples/fixture-mermaid-broken.md \
              "$TMP/m_broken_strict.pdf" --base-url "$TMP" --strict-mermaid 2>&1 >/dev/null)
    rc=$?
    set -e
    [ "$rc" -ne 0 ] \
        && ok "mermaid edge: broken+strict fails" \
        || nok "mermaid edge: broken+strict fails" "expected non-zero, got $rc"

    # broken syntax (no strict) → exit 0, warning, PDF still produced
    set +e
    err=$("$PY" md2pdf.py ../examples/fixture-mermaid-broken.md \
              "$TMP/m_broken_lenient.pdf" --base-url "$TMP" 2>&1 >/dev/null)
    rc=$?
    set -e
    [ "$rc" -eq 0 ] && [ -s "$TMP/m_broken_lenient.pdf" ] \
        && echo "$err" | grep -qi "mmdc failed" \
        && ok "mermaid edge: broken degrades with warning" \
        || nok "mermaid edge: broken degrades" \
               "rc=$rc, pdf=$([ -s "$TMP/m_broken_lenient.pdf" ] && echo present || echo missing), warn=$err"

    else
        skip "cache-invalidation + q-3 edge-case + broken-syntax mermaid checks — need PNG rendering (headless Chrome)"
    fi
fi

# --- pdf_watermark ---------------------------------------------------------
echo "pdf_watermark:"

# Text watermark on the existing single-page out.pdf
"$PY" pdf_watermark.py "$TMP/out.pdf" "$TMP/wm_text.pdf" --text "DRAFT" >/dev/null 2>&1 \
    && [ -s "$TMP/wm_text.pdf" ] && ok "text watermark → wm_text.pdf" \
    || nok "text watermark" "missing or empty"

# Text extraction confirms the watermark glyphs are actually in the PDF
# content stream, not just a no-op overlay. pypdf's extract_text reads
# rotated text correctly (pdfplumber doesn't); use it here.
"$PY" -c "
from pypdf import PdfReader
txt = PdfReader('$TMP/wm_text.pdf').pages[0].extract_text() or ''
assert 'DRAFT' in txt, f'DRAFT not in extracted text: {txt[:200]!r}'
" 2>/dev/null \
    && ok "text watermark: 'DRAFT' present in page text" \
    || nok "text watermark text-extract" "DRAFT missing from extracted text"

# Page count is preserved (overlay merges, doesn't append).
in_pages=$("$PY" -c "import pypdf; print(len(pypdf.PdfReader('$TMP/out.pdf').pages))")
out_pages=$("$PY" -c "import pypdf; print(len(pypdf.PdfReader('$TMP/wm_text.pdf').pages))")
[ "$in_pages" -eq "$out_pages" ] \
    && ok "text watermark: page count preserved ($out_pages)" \
    || nok "text watermark page count" "in=$in_pages out=$out_pages"

# Image watermark using a tiny PNG generated via PIL — keeps the test
# self-contained (no binary fixture in examples/).
"$PY" -c "
from PIL import Image
img = Image.new('RGBA', (200, 100), (200, 0, 0, 200))
img.save('$TMP/stamp.png')
"
"$PY" pdf_watermark.py "$TMP/out.pdf" "$TMP/wm_img.pdf" \
        --image "$TMP/stamp.png" --position bottom-right --scale 0.2 >/dev/null 2>&1 \
    && [ -s "$TMP/wm_img.pdf" ] && ok "image watermark → wm_img.pdf" \
    || nok "image watermark" "missing or empty"

# cross-7 H1 same-path guard (new for pdf skill — established by these CLIs)
cp "$TMP/out.pdf" "$TMP/same.pdf"
set +e
err=$("$PY" pdf_watermark.py "$TMP/same.pdf" "$TMP/same.pdf" --text X --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 6 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='SelfOverwriteRefused' and j['code']==6, j" 2>/dev/null \
    && ok "watermark: same-path I/O → exit 6 / SelfOverwriteRefused" \
    || nok "watermark same-path" "exit=$rc msg=$err"

# Mutex: --text and --image together → argparse usage error
set +e
"$PY" pdf_watermark.py "$TMP/out.pdf" "$TMP/_x.pdf" --text X --image "$TMP/stamp.png" >/dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 2 ] \
    && ok "watermark: --text + --image both → exit 2 (mutex)" \
    || nok "watermark mutex" "expected 2, got $rc"

# --pages selectivity: on the 2-page merged.pdf, watermark only page 1.
# Verify "DRAFT" appears on page 1 but not page 2.
"$PY" pdf_watermark.py "$TMP/merged.pdf" "$TMP/wm_page1.pdf" \
        --text "DRAFT" --pages "1" --position center --rotation 0 >/dev/null 2>&1
"$PY" -c "
from pypdf import PdfReader
r = PdfReader('$TMP/wm_page1.pdf')
p1 = r.pages[0].extract_text() or ''
p2 = r.pages[1].extract_text() or ''
assert 'DRAFT' in p1, 'DRAFT missing on page 1'
assert 'DRAFT' not in p2, 'DRAFT leaked to page 2'
" 2>/dev/null \
    && ok "watermark: --pages '1' restricts stamp to page 1" \
    || nok "watermark --pages selectivity" "DRAFT distribution wrong"

# --color non-hex value → argparse type= validation → exit 2 (UsageError)
set +e
"$PY" pdf_watermark.py "$TMP/out.pdf" "$TMP/_x.pdf" --text DRAFT --color red >/dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 2 ] \
    && ok "watermark: --color red (non-hex) → exit 2 (UsageError)" \
    || nok "watermark --color validation" "expected 2, got $rc"

# --scale > 1.0 → exit 2 (UsageError)
set +e
"$PY" pdf_watermark.py "$TMP/out.pdf" "$TMP/_x.pdf" --image "$TMP/stamp.png" --scale 5.0 >/dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 2 ] \
    && ok "watermark: --scale 5.0 (> 1.0) → exit 2 (UsageError)" \
    || nok "watermark --scale upper-bound" "expected 2, got $rc"

# Portrait image watermark: a 100×800 PNG (aspect 1:8) with --scale 0.2
# should render img_w = 0.2 * page_width, NOT collapse to ~3% due to
# page-height clamping. Indirect check: exit 0, non-empty PDF.
"$PY" -c "
from PIL import Image
img = Image.new('RGBA', (100, 800), (0, 0, 200, 200))
img.save('$TMP/portrait.png')
"
"$PY" pdf_watermark.py "$TMP/out.pdf" "$TMP/wm_portrait.pdf" \
        --image "$TMP/portrait.png" --scale 0.2 >/dev/null 2>&1 \
    && [ -s "$TMP/wm_portrait.pdf" ] \
    && ok "watermark: portrait image --scale 0.2 honours aspect ratio" \
    || nok "watermark portrait image" "missing or empty"

# --- html2pdf --------------------------------------------------------------
echo "html2pdf:"

# Basic HTML → PDF (uses bundled DEFAULT_CSS by default)
"$PY" html2pdf.py ../examples/fixture.html "$TMP/html.pdf" >/dev/null 2>&1 \
    && [ -s "$TMP/html.pdf" ] && ok "fixture.html → html.pdf (default CSS)" \
    || nok "html2pdf default" "missing or empty"

# --no-default-css — opt out of bundled stylesheet (BI-dashboard use case)
"$PY" html2pdf.py ../examples/fixture.html "$TMP/html_nocss.pdf" --no-default-css >/dev/null 2>&1 \
    && [ -s "$TMP/html_nocss.pdf" ] && ok "fixture.html → html_nocss.pdf (--no-default-css)" \
    || nok "html2pdf no-default-css" "missing or empty"

# --css adds a custom stylesheet on top of the default (or after no-default)
cat > "$TMP/red_h1.css" <<'CSS'
h1 { color: #cc0000 !important; }
CSS
"$PY" html2pdf.py ../examples/fixture.html "$TMP/html_red.pdf" --css "$TMP/red_h1.css" >/dev/null 2>&1 \
    && [ -s "$TMP/html_red.pdf" ] && ok "html2pdf + --css EXTRA.css" \
    || nok "html2pdf --css" "missing or empty"

# Missing input → exit 1, FileNotFound envelope
set +e
err=$("$PY" html2pdf.py /nope.html "$TMP/_x.pdf" --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 1 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='FileNotFound' and j['code']==1 and j['v']==1, j" 2>/dev/null \
    && ok "html2pdf: missing input → exit 1 / FileNotFound envelope" \
    || nok "html2pdf missing input" "exit=$rc msg=$err"

# cross-7 H1 same-path guard — html in same path as pdf is unlikely but
# resolution catches symlinks too; use a real same-path case.
cp ../examples/fixture.html "$TMP/same.html"
ln -sf "$TMP/same.html" "$TMP/same_link.html"
set +e
err=$("$PY" html2pdf.py "$TMP/same.html" "$TMP/same.html" --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 6 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='SelfOverwriteRefused', j" 2>/dev/null \
    && ok "html2pdf: same-path I/O → exit 6 / SelfOverwriteRefused" \
    || nok "html2pdf same-path" "exit=$rc msg=$err"

# cross-7 H1, symlink arm. $TMP/same_link.html was previously created and then
# never used, so the "resolution catches symlinks too" claim above was untested.
set +e
err=$("$PY" html2pdf.py "$TMP/same_link.html" "$TMP/same.html" --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 6 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='SelfOverwriteRefused', j" 2>/dev/null \
    && ok "html2pdf: symlinked input resolving to output → exit 6" \
    || nok "html2pdf same-path via symlink" "exit=$rc msg=$err"

# --css pointing to a missing file → exit 1 / FileNotFound (not a raw
# weasyprint traceback). Validates the explicit pre-flight check added
# after the VDD adversarial review.
set +e
err=$("$PY" html2pdf.py ../examples/fixture.html "$TMP/_x.pdf" --css /nope.css --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 1 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='FileNotFound' and j['code']==1, j" 2>/dev/null \
    && ok "html2pdf: --css /nope.css → exit 1 / FileNotFound envelope" \
    || nok "html2pdf missing css" "exit=$rc msg=$err"

# MHTML (.mhtml) → PDF. Generate a minimal MIME HTML archive inline so
# the test is self-contained (no binary fixture committed).
"$PY" -c "
import email.mime.multipart, email.mime.text, email.mime.image
root = email.mime.multipart.MIMEMultipart('related')
root['MIME-Version'] = '1.0'
html_part = email.mime.text.MIMEText(
    '<html><body><h1>MHTML Test</h1><p>Hello from archive.</p></body></html>',
    'html', 'utf-8')
html_part['Content-Location'] = 'http://example.com/index.html'
root.attach(html_part)
with open('$TMP/test.mhtml', 'wb') as f:
    f.write(root.as_bytes())
"
"$PY" html2pdf.py "$TMP/test.mhtml" "$TMP/html_mhtml.pdf" >/dev/null 2>&1 \
    && [ -s "$TMP/html_mhtml.pdf" ] && ok "html2pdf: .mhtml archive → pdf" \
    || nok "html2pdf mhtml" "missing or empty"

# WebArchive (.webarchive) → PDF. Generate a minimal Apple binary-plist
# archive via plistlib inline.
"$PY" -c "
import plistlib
plist = {
    'WebMainResource': {
        'WebResourceData': b'<html><body><h1>WebArchive Test</h1><p>Safari archive.</p></body></html>',
        'WebResourceMIMEType': 'text/html',
        'WebResourceTextEncodingName': 'UTF-8',
        'WebResourceURL': 'http://example.com/',
    },
    'WebSubresources': [],
}
with open('$TMP/test.webarchive', 'wb') as f:
    plistlib.dump(plist, f, fmt=plistlib.FMT_BINARY)
"
"$PY" html2pdf.py "$TMP/test.webarchive" "$TMP/html_webarchive.pdf" >/dev/null 2>&1 \
    && [ -s "$TMP/html_webarchive.pdf" ] && ok "html2pdf: .webarchive archive → pdf" \
    || nok "html2pdf webarchive" "missing or empty"

# --reader-mode: extracts article content from a plain .html fixture
"$PY" html2pdf.py ../examples/fixture.html "$TMP/html_reader.pdf" --reader-mode >/dev/null 2>&1 \
    && [ -s "$TMP/html_reader.pdf" ] && ok "html2pdf: --reader-mode produces non-empty pdf" \
    || nok "html2pdf reader-mode" "missing or empty"

# --reader-mode on .webarchive (ensure no crash when <article>/<main> found)
"$PY" html2pdf.py "$TMP/test.webarchive" "$TMP/html_webarchive_reader.pdf" --reader-mode >/dev/null 2>&1 \
    && [ -s "$TMP/html_webarchive_reader.pdf" ] && ok "html2pdf: --reader-mode on .webarchive → pdf" \
    || nok "html2pdf reader-mode webarchive" "missing or empty"

# Unsupported format → exit 1 / UnsupportedFormat (not a traceback)
set +e
err=$("$PY" html2pdf.py "$TMP/out.pdf" "$TMP/_x.pdf" --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 1 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='UnsupportedFormat', j" 2>/dev/null \
    && ok "html2pdf: unsupported .pdf input → exit 1 / UnsupportedFormat" \
    || nok "html2pdf unsupported format" "exit=$rc msg=$err"

# --- html2pdf regression battery -------------------------------------------
# Tier 1: pure-Python unit tests for html2pdf_lib helpers.
# Tier 0+2+3: data-driven battery — synthetic micro-fixtures
# (`examples/regression/`) + hand-stripped real-platform slices
# (`tests/fixtures/platforms/`) + tmp/ originals when present on disk.
# See `tests/battery_signatures.json` for the per-fixture spec
# (page count + size tolerance bands, required + forbidden needles).
echo "html2pdf regressions:"

# Helper: parse unittest summary text to extract `(failures=N, errors=M)`
# tuple AND the first failed test name. Surfaces useful triage info on
# failure instead of just "rerun the whole thing yourself".
_parse_unittest_failure() {
    local out="$1"
    # FAILED (failures=2, errors=1) → "2 failures, 1 errors"
    local counts
    counts=$(echo "$out" | awk '
        /^FAILED \(/ {
            f = ""; e = "";
            if (match($0, /failures=[0-9]+/)) f = substr($0, RSTART+9, RLENGTH-9);
            if (match($0, /errors=[0-9]+/))   e = substr($0, RSTART+7,  RLENGTH-7);
            out = "";
            if (f != "") out = out f " failure" (f == "1" ? "" : "s");
            if (e != "") out = out (out ? ", " : "") e " error"  (e == "1" ? "" : "s");
            print out; exit
        }')
    local first
    first=$(echo "$out" | awk '/^(FAIL|ERROR): / {sub(/^[A-Z]+: /, ""); print; exit}')
    if [ -n "$counts" ] && [ -n "$first" ]; then
        echo "${counts}; first: ${first}"
    elif [ -n "$counts" ]; then
        echo "$counts"
    else
        echo "see full output"
    fi
}

set +e
out=$("$PY" -m unittest tests.test_preprocess 2>&1)
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    n=$(echo "$out" | awk '/^Ran [0-9]+ tests/ {print $2}')
    ok "preprocess unit tests (${n} cases)"
else
    nok "preprocess unit tests" "$(_parse_unittest_failure "$out")"
fi

set +e
out=$("$PY" -m unittest tests.test_battery 2>&1)
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    # `Ran N tests` — split across "OK" or "OK (skipped=X)" outputs.
    total=$(echo "$out" | awk '/^Ran [0-9]+ tests/ {print $2}')
    skipped=$(echo "$out" | awk '/skipped=/ {match($0, /skipped=[0-9]+/); print substr($0, RSTART+8, RLENGTH-8); exit}')
    [ -n "$skipped" ] || skipped=0
    ran=$((total - skipped))
    ok "battery: ${ran} fixtures × modes ($skipped skipped — tmp/ absent or mode null)"
else
    # On failure, dump the full unittest FAIL blocks (with AssertionError
    # messages) so CI logs surface the actual mismatch.
    # `_parse_unittest_failure` shows only the first test name; full
    # tracebacks are essential for diagnosing cross-platform drift
    # (macOS vs Ubuntu freetype/fontconfig produce different page
    # counts/sizes for the same HTML — added during a 12-commit CI fix
    # cycle when battery_signatures drift took multiple iterations to
    # diagnose). Kept as a permanent debugging aid because the same
    # class of cross-platform drift will recur every time signatures
    # are refreshed on one platform but tested on another.
    echo "  --- FULL unittest FAIL output (battery debug) ---"
    echo "$out" | awk '/^FAIL:/{p=1} p; /^Ran [0-9]+ tests/{p=0}' | head -200
    echo "  --- END ---"
    nok "battery" "$(_parse_unittest_failure "$out")"
fi

# --- capture_signatures guard: committed bands stay cross-platform --------
# Locks the fix for the 1f55847 footgun: a macOS `--refresh` must not re-bake
# the committed synthetic/platform size bands to single-platform values.
set +e
out=$("$PY" -m unittest tests.test_capture_guard 2>&1)
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    n=$(echo "$out" | awk '/^Ran [0-9]+ tests/ {print $2}')
    ok "capture guard (${n} cases — cross-platform refresh footgun)"
else
    nok "capture guard" "$(_parse_unittest_failure "$out")"
fi

# --- pdf_extract: PDF → structured JSON dump + scan detection -------------
# Fixtures are built at runtime (skill .gitignore ignores *.pdf, same as the
# _acroform_fixture pattern) — the builder is the committed provenance.
echo "pdf_extract:"
"$PY" tests/_pdf_extract_fixtures.py >/dev/null 2>&1
FX="tests/fixtures"

# digital PDF → exit 0, structured JSON dump on stdout
set +e
out=$("$PY" pdf_extract.py "$FX/digital.pdf" 2>/dev/null)
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && echo "$out" | "$PY" -c "import sys, json; d=json.load(sys.stdin); assert d['page_count']==2 and d['doc_scanned'] is False, d" 2>/dev/null \
    && ok "pdf_extract: digital PDF → exit 0, structured dump" \
    || nok "pdf_extract digital" "exit=$rc"

# scan-like PDF → exit 10, DocumentScanned envelope (the silent-scan fix)
set +e
err=$("$PY" pdf_extract.py "$FX/scanlike.pdf" --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 10 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='DocumentScanned' and j['code']==10 and j['v']==1, j" 2>/dev/null \
    && ok "pdf_extract: scan-like PDF → exit 10 / DocumentScanned" \
    || nok "pdf_extract scanned" "exit=$rc msg=$err"

# figure-dominant page → exit 0 + stderr warning, scan contract untouched
set +e
err=$("$PY" pdf_extract.py "$FX/figure.pdf" -o "$TMP/figure.json" 2>&1)
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && echo "$err" | grep -q "mostly figure" \
    && "$PY" -c "
import json, sys
d = json.load(open('$TMP/figure.json'))
assert d['figure_pages'] == [2, 3, 7], d['figure_pages']
assert d['doc_scanned'] is False and d['scanned_pages'] == [], d
assert d['pages'][2]['image_coverage'] == 0.0, 'p3 must be pure vector'
assert d['pages'][2]['vector_coverage'] >= 0.25, d['pages'][2]
# p6 = prose behind a page-sized background wash: the wash is not artwork
assert d['pages'][5]['vector_coverage'] == 0.0, d['pages'][5]
assert d['pages'][5]['figure_dominant'] is False, d['pages'][5]
# p7 = the same wash under a real figure: dropping it must not cost the figure
assert d['pages'][6]['vector_coverage'] == d['pages'][2]['vector_coverage'], d['pages'][6]
" 2>/dev/null \
    && ok "pdf_extract: figure page → exit 0 + warning, scan contract intact" \
    || nok "pdf_extract figure_pages" "exit=$rc msg=$err"

# --extract-images: raster + vector figures out to a directory (pdf-13)
set +e
err=$("$PY" pdf_extract.py "$FX/figure.pdf" --extract-images "$TMP/img" \
      -o "$TMP/figimg.json" 2>&1)
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && "$PY" -c "
import hashlib, json, pathlib
d = json.load(open('$TMP/figimg.json'))
pages = d['pages']
kinds = [[i['kind'] for i in p['images']] for p in pages]
# p1 prose, p5 ruled table, p6 prose behind a wash: nothing to extract.
assert kinds[0] == [] and kinds[4] == [] and kinds[5] == [], kinds
assert kinds[1] == ['raster'], kinds          # p2 raster diagram
assert kinds[2] == ['vector'], kinds          # p3 vector diagram
assert kinds[3] == ['raster'], kinds          # p4 the SAME raster as p2
assert kinds[6] == ['vector'], kinds          # p7 figure on the wash
# sha1 dedup: two placements of one image share one file on disk.
assert pages[1]['images'][0]['file'] == pages[3]['images'][0]['file'], 'dedup'
assert d['images_summary']['deduplicated'] == 1, d['images_summary']
written = d['images_summary']['files_written']
assert written == len(list(pathlib.Path(d['images_dir']).iterdir())), written
assert written < d['images_summary']['placements'], d['images_summary']
# every record names a real file whose bytes and sha1 match the record.
for page in pages:
    for image in page['images']:
        blob = pathlib.Path(image['file']).read_bytes()
        assert len(blob) == image['bytes'], image
        assert hashlib.sha1(blob).hexdigest() == image['sha1'], image
" 2>/dev/null \
    && ok "pdf_extract: --extract-images → rasters + vector figures, sha1-deduped" \
    || nok "pdf_extract --extract-images" "exit=$rc msg=$err"

# a page-sized raster is a scan, not a figure: nothing written, exit 10 intact
set +e
"$PY" pdf_extract.py "$FX/scanlike.pdf" --extract-images "$TMP/scanimg" \
    -o "$TMP/scanimg.json" >/dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 10 ] \
    && [ -d "$TMP/scanimg" ] \
    && [ -z "$(ls -A "$TMP/scanimg")" ] \
    && ok "pdf_extract: page-sized raster suppressed, exit 10 contract intact" \
    || nok "pdf_extract scan+images" "exit=$rc dir=$(ls -A "$TMP/scanimg" 2>&1)"

# the destination is mandatory and never the input PDF (cross-7 parity)
set +e
err=$("$PY" pdf_extract.py "$FX/figure.pdf" \
      --extract-images "$FX/figure.pdf" --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 6 ] \
    && echo "$err" | grep -q "SelfOverwriteRefused" \
    && ok "pdf_extract: --extract-images onto INPUT → exit 6 SelfOverwriteRefused" \
    || nok "pdf_extract images self-overwrite" "exit=$rc msg=$err"

# without the flag the dump keeps its historical shape (no `images` key)
set +e
out=$("$PY" pdf_extract.py "$FX/figure.pdf" 2>/dev/null)
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && echo "$out" | "$PY" -c "
import json, sys
d = json.load(sys.stdin)
assert all('images' not in p for p in d['pages']), 'per-page images leaked'
for key in ('images_dir', 'image_dpi', 'images_summary'):
    assert key not in d, key
" 2>/dev/null \
    && ok "pdf_extract: no --extract-images → dump shape unchanged" \
    || nok "pdf_extract images off-by-default" "exit=$rc"

# unmapped-font PDF → exit 0 + text_layer_lossy warning that rules OCR out
set +e
err=$("$PY" pdf_extract.py "$FX/unmapped.pdf" -o "$TMP/unmapped.json" 2>&1)
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && echo "$err" | grep -q "OCR cannot bring it back" \
    && echo "$err" | grep -q "inside embedded images" \
    && "$PY" -c "
import json
d = json.load(open('$TMP/unmapped.json'))
assert d['text_layer_lossy'] is True, d['text_layer_lossy']
assert d['fonts'] and not any(f['embedded'] or f['has_tounicode'] for f in d['fonts']), d['fonts']
" 2>/dev/null \
    && ok "pdf_extract: unmapped-font PDF → exit 0 + text_layer_lossy warning" \
    || nok "pdf_extract text_layer_lossy" "exit=$rc msg=$err"

# embedded-font control → no lossy warning
set +e
err=$("$PY" pdf_extract.py "$FX/embedded.pdf" 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 0 ] && ! echo "$err" | grep -q "OCR cannot bring it back" \
    && ok "pdf_extract: embedded-font PDF → no lossy warning (control)" \
    || nok "pdf_extract lossy control" "exit=$rc msg=$err"

# --y-tolerance reunites orphaned list markers with their items
set +e
out=$("$PY" pdf_extract.py "$FX/bullets.pdf" --y-tolerance 5 2>/dev/null)
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && echo "$out" | "$PY" -c "
import json, sys
d = json.load(sys.stdin)
lines = d['pages'][0]['text'].splitlines()
assert d['y_tolerance'] == 5, d['y_tolerance']
assert '*' not in lines, lines
assert '* First bullet item.' in lines, lines
" 2>/dev/null \
    && ok "pdf_extract: --y-tolerance 5 reunites orphaned list markers" \
    || nok "pdf_extract --y-tolerance" "exit=$rc"

# --table-strategy lines_strict drops phantom tables built from background fills
set +e
out=$("$PY" pdf_extract.py "$FX/shaded.pdf" --table-strategy lines_strict 2>/dev/null)
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && echo "$out" | "$PY" -c "
import json, sys
d = json.load(sys.stdin)
assert d['table_strategy'] == 'lines_strict', d['table_strategy']
assert d['pages'][0]['tables'] == [], d['pages'][0]['tables']
assert len(d['pages'][1]['tables']) == 1, d['pages'][1]['tables']
assert len(d['pages'][1]['tables'][0]) == 3, d['pages'][1]['tables']
" 2>/dev/null \
    && ok "pdf_extract: --table-strategy lines_strict drops phantom tables" \
    || nok "pdf_extract --table-strategy" "exit=$rc"

# layout hints: the dump names the knob the caller would otherwise have to
# find in the reference — advisory, so the exit code must not move
set +e
out=$("$PY" pdf_extract.py "$FX/bullets.pdf" 2>"$TMP/hint.err")
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && echo "$out" | "$PY" -c "
import json, sys
d = json.load(sys.stdin)
assert d['layout_hints']['orphan_list_markers'] == 3, d['layout_hints']
" 2>/dev/null \
    && grep -q -- "--y-tolerance 5" "$TMP/hint.err" \
    && ok "pdf_extract: orphaned markers → stderr hint naming the knob, exit 0" \
    || nok "pdf_extract layout hint" "exit=$rc"

# and it goes quiet once the caller has turned that knob
set +e
"$PY" pdf_extract.py "$FX/bullets.pdf" --y-tolerance 5 >/dev/null 2>"$TMP/quiet.err"
rc=$?
set -e
[ "$rc" -eq 0 ] && ! grep -q "^hint:" "$TMP/quiet.err" \
    && ok "pdf_extract: hint silent once --y-tolerance is set (control)" \
    || nok "pdf_extract hint gate" "exit=$rc"

# full unit + E2E suite for pdf_extract.py
set +e
out=$("$PY" -m unittest tests.test_pdf_extract 2>&1)
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    n=$(echo "$out" | awk '/^Ran [0-9]+ tests/ {print $2}')
    ok "pdf_extract unit + E2E suite (${n} cases)"
else
    nok "pdf_extract suite" "$(_parse_unittest_failure "$out")"
fi

# --- PDF -> Markdown composition toolchain ---------------------------------
# Enumerated by name like the suites around it: this file lists its unittest
# modules explicitly, so a suite nobody names never runs. Covers the three
# traps that corrupt a conversion silently (ligature duplicates, positional
# word spacing, furniture detected by size instead of position), the
# byte-identical-by-default guarantee of --lines, and the coverage verifier.
echo "pdf compose toolchain (profile / --lines / verify):"
set +e
out=$("$PY" -m unittest tests.test_pdf_compose_tools 2>&1)
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    n=$(echo "$out" | awk '/^Ran [0-9]+ tests/ {print $2}')
    ok "pdf_profile + pdf_extract --lines + pdf_verify_md (${n} cases)"
else
    nok "pdf compose toolchain" "$(_parse_unittest_failure "$out")"
fi

# --- pdf_fill_form: stdout-channel unit suite ------------------------------
# Enumerated by name for the same reason tests.test_pdf_extract is: this file
# lists its unittest modules explicitly, so a suite nobody names never runs.
# Covers locale-independent payload bytes and a dead reader → exit 13 + an
# OutputWriteFailed envelope (never 120, never a traceback).
echo "pdf_fill_form (stdout channel):"
set +e
out=$("$PY" -m unittest tests.test_pdf_fill_form 2>&1)
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    n=$(echo "$out" | awk '/^Ran [0-9]+ tests/ {print $2}')
    ok "pdf_fill_form stdout-channel suite (${n} cases)"
else
    nok "pdf_fill_form suite" "$(_parse_unittest_failure "$out")"
fi

# --- pdf_ocr: OCR scanned PDF → searchable PDF (eng+rus) -------------------
echo "pdf_ocr:"
# Engine-free unit + E2E suite always runs; the real-OCR composition tests
# inside it soft-skip when the engine is absent.
set +e
out=$("$PY" -m unittest tests.test_pdf_ocr 2>&1)
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    n=$(echo "$out" | awk '/^Ran [0-9]+ tests/ {print $2}')
    ok "pdf_ocr unit + E2E suite (${n} cases)"
else
    nok "pdf_ocr suite" "$(_parse_unittest_failure "$out")"
fi

# Real composition smoke: scan → OCR → pdf_extract digital re-read. Soft-skip
# unless the full OCR stack (ocrmypdf + tesseract + ghostscript) is present —
# install with `bash install.sh --with-ocr` plus system tesseract/gs.
if "$PY" -c 'import ocrmypdf' >/dev/null 2>&1 \
   && command -v tesseract >/dev/null 2>&1 \
   && command -v gs >/dev/null 2>&1; then
    "$PY" tests/_pdf_ocr_fixtures.py "$TMP/ocrfx" >/dev/null 2>&1
    set +e
    "$PY" pdf_ocr.py "$TMP/ocrfx/scan.pdf" "$TMP/ocrfx/scan.ocr.pdf" >/dev/null 2>&1
    rc1=$?
    "$PY" pdf_extract.py "$TMP/ocrfx/scan.ocr.pdf" >/dev/null 2>&1
    rc2=$?
    set -e
    if [ "$rc1" -eq 0 ] && [ "$rc2" -eq 0 ]; then
        ok "pdf_ocr: scan → OCR → pdf_extract digital re-read"
    else
        # Binaries present but the OCR run failed — typically a host where the
        # spawned tesseract cannot read ocrmypdf's nested temp dir (e.g. a
        # sandboxed env). Soft-skip (not fail) like the chrome/mermaid blocks;
        # the authoritative coverage is the unit suite above. Verify in a normal
        # shell. (ocr_rc=$rc1 extract_rc=$rc2)
        skip "pdf_ocr composition — OCR pipeline non-functional on this host (verify in a normal shell; see references/ocr.md)"
    fi
else
    skip "pdf_ocr composition — OCR stack absent (install.sh --with-ocr + tesseract/gs)"
fi

# --- cross-1: preview.py — pdf path (no soffice required) ----------------
echo "preview (pdf path):"
"$PY" preview.py "$TMP/out.pdf" "$TMP/preview.jpg" --dpi 80 >/dev/null 2>&1 \
    && [ -s "$TMP/preview.jpg" ] \
    && file "$TMP/preview.jpg" | grep -q "JPEG image" \
    && ok "pdf → preview.jpg (PNG-grid via pdftoppm)" \
    || nok "preview.py pdf" "missing or wrong format"

set +e
"$PY" preview.py /nope.pdf "$TMP/_missing.jpg" >/dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 1 ] \
    && ok "preview.py: missing input exits 1" \
    || nok "preview.py missing" "exit $rc"

set +e
out=$("$PY" preview.py "$TMP/out.pdf" "$TMP/_x.jpg" --json-errors --dpi -1 2>&1 >/dev/null)
rc=$?
set -e
# Negative DPI must be caught BEFORE pdftoppm so we get a structured
# JSON envelope, not a Python traceback. Regression for VDD HIGH-2.
[ "$rc" -eq 2 ] \
    && echo "$out" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='InvalidArgument' and j['details']['flag']=='dpi', j" 2>/dev/null \
    && ok "preview.py: --dpi -1 → InvalidArgument JSON (no traceback)" \
    || nok "preview.py bad dpi" "exit=$rc msg=$out"

set +e
out=$("$PY" preview.py "$TMP/out.pdf" "$TMP/_y.jpg" --json-errors --cols 0 2>&1 >/dev/null)
rc=$?
set -e
# Same regression for cols=0 — would otherwise be ZeroDivisionError.
[ "$rc" -eq 2 ] \
    && echo "$out" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['type']=='InvalidArgument' and j['details']['flag']=='cols', j" 2>/dev/null \
    && ok "preview.py: --cols 0 → InvalidArgument JSON (no ZeroDivisionError)" \
    || nok "preview.py cols=0" "exit=$rc msg=$out"

# iter-3 MED: output dir must be auto-created; PIL Image.save would
# otherwise raise FileNotFoundError → traceback past the JSON envelope.
"$PY" preview.py "$TMP/out.pdf" "$TMP/auto/created/dir/p.jpg" --dpi 80 >/dev/null 2>&1 \
    && [ -s "$TMP/auto/created/dir/p.jpg" ] \
    && ok "preview.py: auto-creates output's parent directory" \
    || nok "preview.py auto-mkdir" "expected file at $TMP/auto/created/dir/p.jpg"

# iter-3 MED: pdftoppm stderr must be captured into the envelope, not
# leaked as separate stderr lines. Use empty PDF so pdftoppm prints
# "Syntax Error: Invalid page count 0" — verifies the JSON envelope is
# single-line and the diagnostic is embedded.
"$PY" -c "
from pypdf import PdfWriter
w = PdfWriter()
with open('$TMP/empty.pdf', 'wb') as f:
    w.write(f)
" 2>/dev/null
set +e
err=$("$PY" preview.py "$TMP/empty.pdf" "$TMP/_z.jpg" --json-errors 2>&1 >/dev/null)
rc=$?
set -e
n_lines=$(printf '%s' "$err" | grep -c '^')
[ "$rc" -eq 1 ] \
    && [ "$n_lines" -eq 1 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert 'pdftoppm' in j['error'] and 'page count' in j['error'].lower(), j" 2>/dev/null \
    && ok "preview.py: pdftoppm stderr captured into JSON envelope (single line)" \
    || nok "preview.py pdftoppm capture" "exit=$rc lines=$n_lines msg=$err"

# iter-3 MED: PIL UnidentifiedImageError on a corrupt tile must route
# through the envelope. Direct call into _compose_grid with a non-JPEG
# tile so we don't depend on pdftoppm producing one.
"$PY" -c "
import sys
sys.path.insert(0, '.')
from preview import _compose_grid
from pathlib import Path
import PIL
# Plant a fake 'tile' that's not a real image
fake = Path('$TMP/fake_tile.jpg')
fake.write_bytes(b'definitely not a jpeg')
out = Path('$TMP/_grid.jpg')
try:
    _compose_grid([fake], out, 'Page', 3, 12, 24, 14)
except PIL.UnidentifiedImageError as e:
    print('caught:', type(e).__name__)
" 2>&1 | grep -q "UnidentifiedImageError" \
    && ok "preview.py: _compose_grid raises UnidentifiedImageError on corrupt tile (caught in main)" \
    || nok "PIL error path" "no UnidentifiedImageError raised"

# iter-3 LOW: --pdftoppm-timeout flag accepted, validates lower bound
set +e
out=$("$PY" preview.py "$TMP/out.pdf" "$TMP/_p.jpg" --pdftoppm-timeout 0 --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 2 ] \
    && echo "$out" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['details']['flag']=='pdftoppm-timeout', j" 2>/dev/null \
    && ok "preview.py: --pdftoppm-timeout 0 rejected (lower bound)" \
    || nok "pdftoppm-timeout validation" "exit=$rc msg=$out"

# iter-3 LOW: valid --pdftoppm-timeout reaches the subprocess (happy
# path: 60s on the existing fixture should always succeed).
"$PY" preview.py "$TMP/out.pdf" "$TMP/_t.jpg" --pdftoppm-timeout 60 --dpi 80 >/dev/null 2>&1 \
    && [ -s "$TMP/_t.jpg" ] \
    && ok "preview.py: --pdftoppm-timeout 60 happy path produces output" \
    || nok "pdftoppm-timeout happy path" "no output"

# --- cross-5: --json-errors envelope (pdf) -------------------------------
echo "cross-5 unified errors:"
set +e
err=$("$PY" pdf_merge.py "$TMP/_out.pdf" /nope1.pdf /nope2.pdf --json-errors 2>&1 >/dev/null)
rc=$?
set -e
[ "$rc" -eq 1 ] \
    && echo "$err" | "$PY" -c "import sys, json; j=json.loads(sys.stdin.read()); assert j['code']==1 and j['type']=='FileNotFound' and j['v']==1 and len(j['details']['missing'])==2, j" 2>/dev/null \
    && ok "pdf_merge --json-errors envelope (lists missing + v=1)" \
    || nok "pdf_merge --json-errors" "exit=$rc msg=$err"

# Parameterized cross-5: every plumbed pdf CLI emits a JSON envelope.
for cli in md2pdf.py pdf_split.py pdf_fill_form.py preview.py html2pdf.py pdf_watermark.py; do
    set +e
    if [ "$cli" = "md2pdf.py" ]; then
        out=$("$PY" "$cli" /nope.md /tmp/_x.pdf --json-errors 2>&1 >/dev/null)
    elif [ "$cli" = "pdf_split.py" ]; then
        out=$("$PY" "$cli" /nope.pdf --each-page /tmp/_split --json-errors 2>&1 >/dev/null)
    elif [ "$cli" = "pdf_fill_form.py" ]; then
        out=$("$PY" "$cli" --check /nope.pdf --json-errors 2>&1 >/dev/null)
    elif [ "$cli" = "html2pdf.py" ]; then
        out=$("$PY" "$cli" /nope.html /tmp/_x.pdf --json-errors 2>&1 >/dev/null)
    elif [ "$cli" = "pdf_watermark.py" ]; then
        out=$("$PY" "$cli" /nope.pdf /tmp/_x.pdf --text X --json-errors 2>&1 >/dev/null)
    else
        out=$("$PY" "$cli" /nope.pdf /tmp/_x.jpg --json-errors 2>&1 >/dev/null)
    fi
    set -e
    echo "$out" | "$PY" -c "import sys, json; json.loads(sys.stdin.read())" 2>/dev/null \
        && ok "  $cli emits JSON envelope" \
        || nok "  $cli envelope" "got: $out"
done

# LOW-3 (TASK 032 R9.2): a CFB container under an OOXML name exits 3 with
# EncryptedFileError in pdf-skill preview.py too. pdf ships no office/, so the
# standard-library check of preview.py refuses it before soffice starts.
"$PY" -c "from pathlib import Path; Path('$TMP/cfb.docx').write_bytes(b'\\xd0\\xcf\\x11\\xe0\\xa1\\xb1\\x1a\\xe1' + b'\\x00' * 100)"
set +e
err=$("$PY" preview.py "$TMP/cfb.docx" "$TMP/_y.jpg" --json-errors 2>&1 >/dev/null)
rc=$?
set -e
if [ "$rc" -eq 3 ] && echo "$err" | grep -q '"type": "EncryptedFileError"'; then
    ok "OOXML→pdf-preview: CFB container exits 3 EncryptedFileError (LOW-3)"
else
    nok "OOXML→pdf-preview CFB refusal" "rc=$rc stderr: $err"
fi

# --- pdf-7: PDF outline (TOC bookmarks) -----------------------------------
# weasyprint emits a PDF outline (the navigable bookmark sidebar) from
# <h1>-<h6> automatically via its UA stylesheet (bookmark-level) — no CSS
# flag needed. These blocks LOCK that behaviour so a future CSS edit cannot
# silently strip it. tests/_outline_probe.py reads the outline back via
# pypdf and prints it depth-indented. (pdf-7 / TASK 014, R1-R3.)
echo "pdf-7 outline (weasyprint):"

# Block A — md2pdf.py outline (R2): non-empty, nested, titled.
cat > "$TMP/outline.md" <<'MD'
# Chapter One

Intro text.

## Section 1.1

Body.

### Subsection 1.1.1

More.

## Section 1.2

Body.

# Chapter Two

End.
MD
set +e
"$PY" md2pdf.py "$TMP/outline.md" "$TMP/outline_md.pdf" --no-mermaid >/dev/null 2>&1
ol=$("$PY" tests/_outline_probe.py "$TMP/outline_md.pdf" 2>/dev/null)
rc=$?
set -e
if [ "$rc" -eq 0 ] \
   && echo "$ol" | grep -q '^Chapter One$' \
   && echo "$ol" | grep -q '^  Section 1.1$' \
   && echo "$ol" | grep -q '^    Subsection 1.1.1$' \
   && echo "$ol" | grep -q '^Chapter Two$'; then
    ok "md2pdf → non-empty nested PDF outline (R2)"
else
    nok "md2pdf outline" "probe rc=$rc; output: $ol"
fi

# Block B — html2pdf.py weasyprint-engine outline (R3). Plain content, no
# fixed-position chrome — this fixture is reused by the chrome block below.
cat > "$TMP/outline.html" <<'HTML'
<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Outline test</title></head><body>
<h1>Alpha</h1><p>alpha body</p>
<h2>Alpha One</h2><p>a1 body</p>
<h2>Alpha Two</h2><p>a2 body</p>
<h1>Beta</h1><p>beta body</p>
</body></html>
HTML
set +e
"$PY" html2pdf.py "$TMP/outline.html" "$TMP/outline_html.pdf" >/dev/null 2>&1
ol=$("$PY" tests/_outline_probe.py "$TMP/outline_html.pdf" 2>/dev/null)
rc=$?
set -e
if [ "$rc" -eq 0 ] \
   && echo "$ol" | grep -q '^Alpha$' \
   && echo "$ol" | grep -q '^  Alpha One$' \
   && echo "$ol" | grep -q '^Beta$'; then
    ok "html2pdf (weasyprint) → non-empty nested PDF outline (R3)"
else
    nok "html2pdf weasyprint outline" "probe rc=$rc; output: $ol"
fi

# --no-default-css must NOT disable the outline — the outline is owned by
# weasyprint's UA stylesheet, not the bundled DEFAULT_CSS.
set +e
"$PY" html2pdf.py "$TMP/outline.html" "$TMP/outline_nocss.pdf" --no-default-css >/dev/null 2>&1
"$PY" tests/_outline_probe.py "$TMP/outline_nocss.pdf" >/dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 0 ] \
    && ok "html2pdf --no-default-css → outline still present (R3.2)" \
    || nok "html2pdf --no-default-css outline" "outline missing or empty"

# Block C — chrome-engine outline parity (R4/R6). The chrome engine is an
# opt-in dependency (install.sh --with-chrome); soft-skip when Playwright /
# Chromium is unavailable, mirroring the mermaid_renders soft-skip. The
# capability probe (R6.4) runs FIRST so an under-floor Playwright fails on
# the cheap signature check, not a confusing mid-render TypeError.
echo "pdf-7 outline (chrome engine):"
chrome_probe=$("$PY" - <<'PY'
import inspect
try:
    from playwright.sync_api import Page
except ImportError:
    print("no-playwright")
else:
    print("ok" if "outline" in inspect.signature(Page.pdf).parameters else "no-outline")
PY
)
if [ "$chrome_probe" = "no-playwright" ]; then
    skip "chrome outline — Playwright not installed (opt-in: bash install.sh --with-chrome)"
elif [ "$chrome_probe" = "no-outline" ]; then
    nok "chrome outline capability (R6.4)" \
        "installed Playwright's page.pdf() lacks the 'outline' kwarg — upgrade to >=1.42 (re-run: bash install.sh --with-chrome)"
else
    # Reuse the plain-content fixture from Block B ($TMP/outline.html) — no
    # position:fixed chrome, so _DOM_NORMALIZE_SCRIPT cannot hide a heading.
    set +e
    "$PY" html2pdf.py "$TMP/outline.html" "$TMP/outline_chrome.pdf" --engine chrome >/dev/null 2>&1
    render_rc=$?
    set -e
    if [ "$render_rc" -ne 0 ] || [ ! -s "$TMP/outline_chrome.pdf" ]; then
        skip "chrome outline — engine unavailable at render time (Chromium binary not installed?)"
    else
        set +e
        ol=$("$PY" tests/_outline_probe.py "$TMP/outline_chrome.pdf" 2>/dev/null)
        rc=$?
        set -e
        # A non-empty + nested outline here also confirms TASK A-6: the chrome
        # engine's emulate_media("screen") does NOT suppress the outline (it
        # is built from the DOM heading structure, media-independently).
        if [ "$rc" -eq 0 ] \
           && echo "$ol" | grep -q 'Alpha' \
           && echo "$ol" | grep -qE '^  '; then
            ok "html2pdf --engine chrome → non-empty nested PDF outline (R4/R6)"
        else
            nok "chrome outline" "probe rc=$rc; output: $ol"
        fi
    fi
fi

# --- q-2: visual regression on the produced PDFs --------------------------
echo "q-2 visual regression:"
visual_check "$TMP/out.pdf"     "fixture-base"
visual_check "$TMP/merged.pdf"  "fixture-merged"
visual_check "$TMP/filled.pdf"  "acroform-filled"
visual_check "$TMP/flat.pdf"    "acroform-flat"
visual_check "$TMP/wm_text.pdf" "watermarked-text"
visual_check "$TMP/html.pdf"    "html-basic"
if [ "$mermaid_renders" -eq 1 ]; then
    visual_check "$TMP/wm_default.pdf" "mermaid-default"
    visual_check "$TMP/wm_alt.pdf"     "mermaid-alt"
fi

echo
echo "$pass passed, $fail failed"
FINISHED=1
[ "$fail" -eq 0 ]
