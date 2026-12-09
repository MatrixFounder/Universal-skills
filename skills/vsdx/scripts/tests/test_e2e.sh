#!/usr/bin/env bash
# vsdx E2E entrypoint (used by the office-skills CI matrix).
#
# Run:  bash skills/vsdx/scripts/tests/test_e2e.sh
#
#   1. the unit suite (vsdx2md/tests), failing on a zero-test run;
#   2. vsdx2md.py on every fixture under the bare python3 (standard library only);
#   3. vsdx_fragment.py and preview.py on one fixture, when LibreOffice and Poppler exist;
#   4. the replication gate: every copy of the four docx-mastered helpers is byte-identical
#      to docx, and office/ and _soffice.py are not copied (CLAUDE.md §2, AC-26).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"   # scripts/
ROOT="$(cd "$HERE/../../.." && pwd -P)"                        # repo root
cd "$HERE"

# Path-resolution self-test hook (tests/test_symlink_invocation.sh).
if [ -n "${E2E_PREAMBLE_ONLY:-}" ]; then
    echo "E2E_SELFTEST_PATH ROOT=$ROOT"
    echo "E2E_SELFTEST_PATH HERE=$HERE"
    exit 0
fi

PY="./.venv/bin/python"; [ -x "$PY" ] || PY=python3
TMP="$(mktemp -d -t vsdx_e2e_XXXX)"
trap 'rc=$?; rm -rf "$TMP"; [ "${FINISHED:-0}" = 1 ] || rc=1; exit $rc' EXIT
pass=0; fail=0
ok()  { printf '  ok    %s\n' "$1"; pass=$((pass+1)); }
nok() { printf '  FAIL  %s\n        %s\n' "$1" "$2"; fail=$((fail+1)); }

# --- 1. unit suite -----------------------------------------------------------------------
# The verdict is the exit status: a test that prints a line "OK" must not pass the gate (review
# F22). A mis-renamed package makes `discover` find 0 tests and, before Python 3.12, still
# exit 0: the "Ran N" count must be positive too.
echo "== vsdx unit suite =="
out="$("$PY" -I -m unittest discover -s vsdx2md/tests -t . 2>&1)"; unit_rc=$?
# A failure prints the whole output: its tail alone held only timing lines once, and the name
# of the failing test never reached the CI log (PR #2, run 2).
if [ "$unit_rc" -eq 0 ]; then echo "$out" | tail -n 8; else echo "$out"; fi
if ! grep -qE '^Ran [1-9][0-9]* test' <<<"$out"; then
    nok "unit suite" "0 tests discovered in vsdx2md/tests"
elif [ "$unit_rc" -eq 0 ]; then
    ok "unit suite"
else
    nok "unit suite" "exit $unit_rc; see the output above"
fi

# --- 2. converter on the fixtures --------------------------------------------------------
echo "== vsdx2md.py on the fixtures (bare python3) =="
for f in ../examples/*.vsdx; do
    name="$(basename "$f" .vsdx)"
    if python3 -I vsdx2md.py "$f" "$TMP/$name.md" >/dev/null 2>"$TMP/err" && [ -s "$TMP/$name.md" ]; then
        ok "$name → Markdown"
    else
        nok "$name → Markdown" "$(head -c 400 "$TMP/err")"
    fi
    if python3 -I vsdx2md.py "$f" - --format json >"$TMP/$name.json" 2>"$TMP/err" \
        && python3 -I -c 'import json, sys; d = json.load(open(sys.argv[1], encoding="utf-8")); sys.exit(d["schema"] != "vsdx2md/1")' "$TMP/$name.json"; then
        ok "$name → JSON vsdx2md/1"
    else
        nok "$name → JSON vsdx2md/1" "$(head -c 400 "$TMP/err")"
    fi
    lines="$(python3 -I vsdx2md.py "$f" --brief 2>/dev/null | wc -l | tr -d ' ')"
    if [ "${lines:-0}" -ge 3 ] && [ "$lines" -le 30 ]; then
        ok "$name --brief: $lines lines"
    else
        nok "$name --brief" "expected 3..30 lines, got ${lines:-0}"
    fi
done

printf '\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1binary' >"$TMP/legacy.vsdx"
python3 -I vsdx2md.py "$TMP/legacy.vsdx" - --json-errors >/dev/null 2>"$TMP/err"; rc=$?
if [ "$rc" -eq 3 ] && grep -q '"type": *"LegacyOrProtectedFile"' "$TMP/err"; then
    ok "binary package → exit 3 LegacyOrProtectedFile"
else
    nok "binary package → exit 3 LegacyOrProtectedFile" "rc=$rc $(head -c 300 "$TMP/err")"
fi

# --- 3. fragment and preview -------------------------------------------------------------
echo "== vsdx_fragment.py and preview.py =="
soffice_ok=0
command -v soffice >/dev/null 2>&1 && soffice_ok=1
[ -x /Applications/LibreOffice.app/Contents/MacOS/soffice ] && soffice_ok=1
if [ "$soffice_ok" -eq 1 ] && command -v pdftoppm >/dev/null 2>&1 \
    && command -v pdfinfo >/dev/null 2>&1 && "$PY" -c 'import PIL' 2>/dev/null; then
    out="$("$PY" -I vsdx_fragment.py ../examples/cff-swimlanes-a.vsdx "$TMP/part.png" \
        --shapes 43,45 --dpi 60 2>"$TMP/err")"; rc=$?
    if [ "$rc" -eq 0 ] && [ -s "$TMP/part.png" ] && [ "$(basename "$out")" = part.png ] \
        && [ ! -e "$TMP/part.png.partial" ]; then
        ok "fragment of #43, #45 → PNG, path on stdout"
    else
        nok "fragment of #43, #45" "rc=$rc out=$out $(head -c 400 "$TMP/err")"
    fi
    # preview.py puts its own directory on sys.path, so it runs under -I like the rest.
    if "$PY" -I preview.py ../examples/flowchart-decisions-b.vsdx "$TMP/grid.jpg" >/dev/null 2>"$TMP/err" \
        && [ -s "$TMP/grid.jpg" ]; then
        ok "preview.py → JPEG grid"
    else
        nok "preview.py → JPEG grid" "$(head -c 400 "$TMP/err")"
    fi
else
    echo "  skip  LibreOffice, Poppler or Pillow missing (run install.sh)"
fi

# --- 4. replication gate -----------------------------------------------------------------
echo "== replication (diff -q against the docx master, AC-26) =="
# preview.py and _outside_links.py: xlsx, pptx, pdf, vsdx. _errors.py and
# _venv_bootstrap.py: the same four plus html (CLAUDE.md §2).
for s in xlsx pptx pdf html vsdx; do
    for h in preview.py _outside_links.py _errors.py _venv_bootstrap.py; do
        case "$s:$h" in html:preview.py|html:_outside_links.py) continue ;; esac
        if diff -q "$ROOT/skills/docx/scripts/$h" "$ROOT/skills/$s/scripts/$h" >/dev/null 2>&1; then
            ok "$s/$h is byte-identical to docx"
        else
            nok "$s/$h is byte-identical to docx" "differs or is missing"
        fi
    done
done
for x in office _soffice.py; do
    if [ -e "$HERE/$x" ]; then nok "$x is not copied" "found scripts/$x"; else ok "$x is not copied"; fi
done

echo
echo "vsdx test_e2e: $pass passed, $fail failed"
FINISHED=1
[ "$fail" -eq 0 ]
