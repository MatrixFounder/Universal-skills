---
id: PLUGIN-HTML-LICENSE
type: known-issue
status: fixed
opened_at: 2026-12-09
category: correctness
severity: SEV-3
slug: plugin-html-manifest-license
component: scripts/sync-plugins.sh
resolved_at: 2026-12-09
resolved_by: manual fix 2026-12-09 (branch fix/html-plugin-license)
---

# Generated `plugins/html/` manifest declares Apache-2.0 while the `html` skill is Proprietary

> **Resolved 2026-12-09 (branch `fix/html-plugin-license`).** `license_for()` reads
> `skills/<name>/LICENSE` instead of a list of names. A file that starts with
> `PROPRIETARY LICENSE` gives `LicenseRef-Proprietary`, no file gives `Apache-2.0`, and any
> other `LICENSE` stops the run before it writes. The regenerated
> `plugins/html/.claude-plugin/plugin.json` declares `LicenseRef-Proprietary`; the
> marketplace catalog has no licence field and did not change. Regression test:
> `tests/test_plugin_manifests.py`, CI step "plugin-manifest guard". It checks every committed
> manifest and `SKILL.md` against the skill's files and runs the script on fixture
> repositories.

**Location:** `scripts/sync-plugins.sh` (`license_for()`), generated
`plugins/html/.claude-plugin/plugin.json`.

**Symptom.** The plugin manifest of `html` reads `"license": "Apache-2.0"`. The skill itself is
Proprietary, All Rights Reserved: `skills/html/LICENSE` and `NOTICE` govern it (CLAUDE.md §3,
License hygiene). A user who installs the plugin from the marketplace reads terms that the
skill does not grant.

**Root cause.** `license_for()` maps `docx|xlsx|pptx|pdf|vsdx` to `LicenseRef-Proprietary` and
every other skill to `Apache-2.0`. `html` became Proprietary with TASK 022/027, and the mapping
was not changed with it.

**Reproduction.**

```bash
grep '"license"' plugins/html/.claude-plugin/plugin.json   # "Apache-2.0"
head -1 skills/html/LICENSE                                # the proprietary licence
```

**Workaround.** None in the generated files: `scripts/sync-plugins.sh` rewrites them on every run.
`skills/html/LICENSE` is the binding text.

**Fix path.** Add `html` to the Proprietary arm of `license_for()`, run `scripts/sync-plugins.sh`,
and commit the regenerated `plugins/html/.claude-plugin/plugin.json` with its marketplace entry.
A check that maps every skill with its own `LICENSE` file to `LicenseRef-Proprietary` would keep
the next Proprietary skill from repeating this.

**Related.** Found while TASK 032 added `vsdx` to the same mapping; TASK 032 §8 keeps the fix out
of that task's scope.

**Do-not.** Do not hand-edit `plugins/html/`: the next sync overwrites it.
