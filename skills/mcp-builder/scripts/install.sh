#!/usr/bin/env bash
# Bootstrap the local dependencies of the mcp-builder evaluation harness.
#
# Creates:
#   scripts/.venv/   Python virtual environment with anthropic, mcp, httpx2
#
# Only evaluation.py and connections.py need it. The guides in references/ and
# the MCP servers you build with them carry their own dependencies.
#
# Idempotent: safe to re-run. Installs nothing globally.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV="$SCRIPT_DIR/.venv"
say() { printf '[install.sh] %s\n' "$*"; }
warn() { printf '[install.sh] %s\n' "$*" >&2; }

if ! command -v python3 >/dev/null 2>&1; then
    warn "ERROR: python3 not found on PATH. Install Python 3.11 or newer, then re-run."
    exit 1
fi
# mcp 2.x and anthropic 2.x accept 3.10, but their shared dependency httpx2
# requires 3.11; on 3.10 pip fails with a resolver error that names neither.
if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    warn "ERROR: Python 3.11+ required (httpx2, used by mcp 2.x); found $(python3 -V 2>&1)."
    exit 1
fi

if [ ! -x "$VENV/bin/python" ]; then
    say "creating $VENV"
    python3 -m venv "$VENV"
fi

say "installing requirements.txt"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r "$SCRIPT_DIR/requirements.txt"

say "done. Run an evaluation with:"
say "  ANTHROPIC_API_KEY=... $VENV/bin/python $SCRIPT_DIR/evaluation.py eval.xml -t stdio -c <cmd> -a <args>"
