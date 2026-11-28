#!/usr/bin/env bash
# mcp-builder E2E entrypoint.
#
#   1. unittest: the evaluation harness (evaluation.py + connections.py), the
#      Python v2 guide's examples run as written (tests/test_py_guide.py, against a
#      local fake of the Example API), and the skill's documents (links and
#      anchors). The harness runs against a real
#      local MCP server (tests/fixtures/fixture_server.py, stdio and Streamable
#      HTTP) and a local fake of the Claude API reached through ANTHROPIC_BASE_URL:
#      no API key, no billed call. See tests/test_harness.py for the defect each
#      test class pins down.
#   2. tests/check_ts_guide.sh: the TypeScript v2 guide's examples, npm-installed,
#      built with strict tsc and run. Needs node, npm and registry access.
#
# Needs scripts/.venv (bash scripts/install.sh). A missing venv or npm FAILS
# rather than skips: a green gate that tested nothing is worse than a red one.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"   # scripts/
SKILL="$(cd "$HERE/.." && pwd -P)"                            # skills/mcp-builder/
trap 'rc=$?; [ "${FINISHED:-0}" = 1 ] || rc=1; exit $rc' EXIT
cd "$HERE"

# Path-resolution self-test hook for the repo-root tests/test_symlink_invocation.sh,
# which runs every skills/*/scripts/tests/test_e2e.sh through a symlinked install.
if [ -n "${E2E_PREAMBLE_ONLY:-}" ]; then
    echo "E2E_SELFTEST_PATH SKILL=$SKILL"
    echo "E2E_SELFTEST_PATH HERE=$HERE"
    FINISHED=1
    exit 0
fi

PY="$HERE/.venv/bin/python"
if [ ! -x "$PY" ]; then
    echo "FAIL  no venv at $PY -- run: bash $HERE/install.sh" >&2
    exit 1
fi

out="$("$PY" -m unittest discover -s tests -v 2>&1)"
rc=$?
printf '%s\n' "$out"

# `discover` exits 0 when it finds nothing; that must not pass.
ran="$(printf '%s\n' "$out" | sed -n 's/^Ran \([0-9][0-9]*\) tests\{0,1\} in .*/\1/p' | tail -1)"
if [ -z "$ran" ] || [ "$ran" -eq 0 ]; then
    echo "FAIL  unittest discovered no tests" >&2
    exit 1
fi
[ "$rc" -eq 0 ] || exit "$rc"

# The TypeScript v2 guide's examples, built and run as written (needs node + npm).
PY="$PY" bash "$HERE/tests/check_ts_guide.sh" || exit 1

FINISHED=1
exit 0
