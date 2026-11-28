#!/usr/bin/env bash
# Build and smoke-test the examples of references/node_mcp_server_v2.md.
#
#   1. extract package.json, tsconfig.json, the one-screen server, the complete
#      example and the self-check script from the guide;
#   2. install the guide's dependencies with `npm ci` from the committed lockfile
#      tests/fixtures/ts_guide/package-lock.json, so a run is reproducible;
#   3. `npm run build` (strict tsc) and type-check the self-check script, which
#      needs the real Example API and is therefore not run;
#   4. run tests/fixtures/ts_offline_smoke.mjs against the built server, with the
#      example's API_BASE_URL pointed at a closed local port so the
#      unreachable-upstream path does not depend on DNS or a proxy.
#
# Not compiled: the Serving, Authentication, Resources and Prompts, and
# Notifications snippets, which are fragments of a larger file.
#
# Modes:
#   --update-lock                  re-resolve the guide's pins and rewrite the lockfile.
#                                  Run it whenever a pin in the guide changes. `npm ci`
#                                  fails only when a locked version no longer satisfies a
#                                  pin (raising ^4.6.7 to ^4.7.0); lowering a floor passes
#                                  silently and keeps testing the old resolution.
#   MCP_BUILDER_TS_GUIDE_FLOAT=1   ignore the lockfile and resolve the newest versions
#                                  the guide's ranges allow, as a user's `npm install` would.
#
# Needs node + npm and registry access. A missing npm FAILS: a guide nobody
# compiled is the defect this check exists for.
set -uo pipefail

TESTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REFS="$(cd "$TESTS/../../references" && pwd -P)"
LOCK="$TESTS/fixtures/ts_guide/package-lock.json"
# Absolute, because the script cd's into $WORK: a relative PY would stop resolving.
PY="$("${PY:-python3}" -c 'import sys; print(sys.executable)')" || { echo "FAIL  ts guide: no python" >&2; exit 1; }
WORK="$(mktemp -d)"
trap 'rc=$?; rm -rf "$WORK"; [ "${FINISHED:-0}" = 1 ] || rc=1; exit $rc' EXIT

fail() { echo "FAIL  ts guide: $*" >&2; exit 1; }
command -v npm >/dev/null 2>&1 || fail "npm not found on PATH"

"$PY" "$TESTS/extract_examples.py" "$REFS/node_mcp_server_v2.md" "$WORK" \
    "### package.json=package.json" \
    "### tsconfig.json=tsconfig.json" \
    "### A Server in One Screen=src/one_screen.ts" \
    "## Complete Example=src/index.ts" \
    "## Verify Your Server=scripts/smoke.ts" || fail "could not extract the examples"

cat > "$WORK/tsconfig.check.json" <<'EOF'
{ "extends": "./tsconfig.json",
  "compilerOptions": { "noEmit": true, "rootDir": "." },
  "include": ["src/**/*", "scripts/**/*"] }
EOF

cd "$WORK"
if [ "${1:-}" = "--update-lock" ]; then
    npm install --package-lock-only --no-audit --no-fund --loglevel=error || fail "npm install --package-lock-only"
    mkdir -p "$(dirname "$LOCK")"
    cp package-lock.json "$LOCK"
    echo "  ok    ts guide: lockfile rewritten at $LOCK"
fi

if [ -n "${MCP_BUILDER_TS_GUIDE_FLOAT:-}" ]; then
    npm install --no-audit --no-fund --loglevel=error >npm.log 2>&1 || { cat npm.log >&2; fail "npm install"; }
    echo "  ok    ts guide: floating install (lockfile ignored)"
else
    [ -f "$LOCK" ] || fail "no lockfile at $LOCK; run: bash $TESTS/check_ts_guide.sh --update-lock"
    cp "$LOCK" package-lock.json
    npm ci --no-audit --no-fund --loglevel=error >npm.log 2>&1 || {
        cat npm.log >&2
        fail "npm ci; if a pin in the guide changed, run: bash $TESTS/check_ts_guide.sh --update-lock"
    }
fi

npm run --silent build || fail "npm run build (tsc) on the guide's examples"
npx --no-install tsc -p tsconfig.check.json || fail "type-check of the self-check script"
echo "  ok    ts guide: built with TypeScript $(npx --no-install tsc -v | sed 's/^Version //')"

# Point the example at a port nothing listens on, so the call is refused at once.
port="$("$PY" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
base='const API_BASE_URL = "https://api.example.com/v1";'
[ "$(grep -cF "$base" src/index.ts)" = 1 ] || fail "complete example no longer declares: $base"
"$PY" - "$port" <<'EOF' || fail "could not rewrite API_BASE_URL"
import sys
from pathlib import Path
src = Path("src/index.ts")
text = src.read_text(encoding="utf-8")
src.write_text(text.replace('"https://api.example.com/v1"', f'"http://127.0.0.1:{sys.argv[1]}/v1"', 1), encoding="utf-8")
EOF
npm run --silent build || fail "rebuild with the local API_BASE_URL"

cp "$TESTS/fixtures/ts_offline_smoke.mjs" offline_smoke.mjs
node offline_smoke.mjs 2>smoke.err || { cat smoke.err >&2; fail "offline smoke against dist/index.js"; }
echo "  ok    ts guide: offline smoke against the built example"

FINISHED=1
