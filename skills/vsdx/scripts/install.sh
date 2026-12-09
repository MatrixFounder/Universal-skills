#!/usr/bin/env bash
# Bootstrap local dependencies for the vsdx skill.
#
# Creates:
#   scripts/.venv/  — Python venv with requirements.txt (Pillow)
#
# vsdx2md.py needs none of this: it runs on the Python standard library.
# vsdx_fragment.py and preview.py need the venv and these system tools,
# which this script only CHECKS and prints install hints for:
#   - python3 3.11+
#   - soffice   (LibreOffice)
#   - pdftoppm, pdfinfo  (Poppler)
#
# Idempotent; safe to re-run.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

missing_host=0

say()     { printf '[install.sh] %s\n'   "$*"; }
warn()    { printf '[install.sh] WARN: %s\n' "$*" >&2; }
die()     { printf '[install.sh] ERROR: %s\n' "$*" >&2; exit 1; }

say "Checking host tools..."

# --- python3 ---
if ! command -v python3 >/dev/null 2>&1; then
    die "python3 not found. Install Python 3.11+."
fi
PY_VER=$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')
case "$PY_VER" in
    3.1[1-9]|3.[2-9][0-9]) ;;
    *) die "Python 3.11+ required; found $PY_VER." ;;
esac
say "python3: $PY_VER"

# --- soffice (LibreOffice) ---
find_soffice() {
    for p in \
        "$(command -v soffice 2>/dev/null || true)" \
        /Applications/LibreOffice.app/Contents/MacOS/soffice \
        /opt/homebrew/bin/soffice \
        /usr/local/bin/soffice \
        /usr/bin/soffice ; do
        if [ -n "$p" ] && [ -x "$p" ]; then
            echo "$p"
            return 0
        fi
    done
    return 1
}

if SOFFICE=$(find_soffice); then
    say "soffice: $SOFFICE"
else
    warn "soffice (LibreOffice) NOT FOUND on PATH or in standard locations."
    warn "Required by:  vsdx_fragment.py, preview.py"
    warn "Install:"
    warn "  macOS:   brew install --cask libreoffice"
    warn "  Debian:  sudo apt install libreoffice --no-install-recommends"
    warn "  Fedora:  sudo dnf install libreoffice"
    warn "Re-run this script after installing to verify."
    missing_host=1
fi

# --- pdftoppm and pdfinfo (Poppler) ---
for tool in pdftoppm pdfinfo; do
    if command -v "$tool" >/dev/null 2>&1; then
        say "$tool: $("$tool" -v 2>&1 | head -1)"
    else
        warn "$tool (Poppler) NOT FOUND on PATH."
        warn "Required by:  vsdx_fragment.py, preview.py"
        warn "Install:"
        warn "  macOS:   brew install poppler"
        warn "  Debian:  sudo apt install poppler-utils"
        missing_host=1
    fi
done

# --- Python venv ---
# `venv --clear` empties the directory it is given: through a symbolic link that is the link's
# target, which may be anything (review S-29). A linked .venv is refused, never cleared.
if [ -L ".venv" ]; then
    die "scripts/.venv is a symbolic link; remove the link and re-run (it is never cleared)."
fi
if [ ! -x ".venv/bin/python" ]; then
    say "Creating Python venv at scripts/.venv/..."
    # --clear: a .venv whose interpreter symlink dangles (Python upgraded or
    # moved) fails the -x test above, and a plain `venv` over it dies with ENOENT.
    python3 -m venv --clear .venv
else
    say "Python venv already exists at scripts/.venv/"
fi
# Versions: requirements.txt names the current stable line with a floor and the date it was
# checked, as every skill of this repository does; there is no hash lock. Installing takes
# what PyPI serves under that floor (review S-29, accepted and documented).
./.venv/bin/python -m pip install --quiet --upgrade pip
say "Installing Python requirements into scripts/.venv/ ..."
./.venv/bin/pip install --quiet -r requirements.txt

echo ""
if [ "$missing_host" -eq 0 ]; then
    say "All dependencies installed and verified."
else
    warn "Local deps OK, but some system tools are missing (see warnings above)."
    warn "Commands that need them will fail with a clear error until you install them."
fi
echo ""
say "Usage:"
say "  python3 scripts/vsdx2md.py DIAGRAM.vsdx OUT.md                 # no venv needed"
say "  python3 scripts/vsdx2md.py DIAGRAM.vsdx OUT.json --format json"
say "  python3 scripts/vsdx_fragment.py DIAGRAM.vsdx PART.png --shapes 12,15"
say "  python3 scripts/preview.py DIAGRAM.vsdx GRID.jpg"
