#!/usr/bin/env python3
"""The generated plugin manifests and the marketplace catalog say what the skills are.

`scripts/sync-plugins.sh` generates `plugins/<name>/` and `.claude-plugin/marketplace.json`
from `skills/`. Three defects reached the published catalog before this test existed:

- Licence. A skill with its own `LICENSE` file is Proprietary (CLAUDE.md §3, License
  hygiene); every other skill inherits the root Apache-2.0 `LICENSE`. The script mapped a fixed
  list of names, `html` became Proprietary without joining it, and its manifest declared
  Apache-2.0 (`docs/issues/plugin-html-manifest-license.md`).
- Placeholder metadata. A skill without an entry in the script's `metadata_for()` was
  published as "Skill: <name>" in the category `other`; four skills were.
- Hand-made plugins. The script claimed to keep a plugin it did not generate, then failed its
  own drift check on it, because the catalog lists generated plugins only.

The `CommittedTree` tests read the committed tree. The `Generator` tests run a copy of the
script on fixture repositories, with skill names the script has never listed.
"""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "sync-plugins.sh"
CATALOG = REPO / ".claude-plugin" / "marketplace.json"
README = REPO / "README.md"

PROPRIETARY = "LicenseRef-Proprietary"
APACHE = "Apache-2.0"
PROPRIETARY_FIRST_LINE = "PROPRIETARY LICENSE"
PLACEHOLDER_CATEGORY = "other"
README_TABLE_INTRO = "Available plugins (by category):"

# The skills that carried their own proprietary LICENSE on 2026-12-09. A LICENSE file removed
# from one of them would flip the expectation below to Apache-2.0 and keep the other tests
# green; this list fails instead.
KNOWN_PROPRIETARY = ("docx", "xlsx", "pptx", "pdf", "vsdx", "html")


def expected_license(skill_dir):
    """The SPDX id a skill's own files call for, or None for a LICENSE this test cannot name."""
    lic = skill_dir / "LICENSE"
    if not lic.exists():
        return APACHE
    with open(lic, encoding="utf-8") as f:
        first = f.readline()
    return PROPRIETARY if first.startswith(PROPRIETARY_FIRST_LINE) else None


def frontmatter_license(skill_md):
    """The `license:` value of a SKILL.md frontmatter, or None when it has none."""
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("license:"):
            return line.split(":", 1)[1].strip()
    return None


def committed_skills():
    return sorted(p.parent for p in (REPO / "skills").glob("*/SKILL.md"))


def read_manifest(root, name):
    manifest = root / "plugins" / name / ".claude-plugin" / "plugin.json"
    return json.loads(manifest.read_text(encoding="utf-8"))


def readme_categories(text):
    """{category: {plugin, ...}} from the README table under README_TABLE_INTRO."""
    lines = text.splitlines()
    start = lines.index(README_TABLE_INTRO)
    table = {}
    for line in lines[start + 1:]:
        if not line.strip():
            if table:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 2 or not cells[0].startswith("`"):
            continue
        table[cells[0].strip("`")] = set(re.findall(r"`([^`]+)`", cells[1]))
    return table


class CommittedTree(unittest.TestCase):
    def test_each_manifest_declares_the_licence_of_its_skill(self):
        skills = committed_skills()
        self.assertGreater(len(skills), 0, "no skills/*/SKILL.md found")
        problems = []
        for skill in skills:
            name = skill.name
            want = expected_license(skill)
            if want is None:
                problems.append(f"{name}: LICENSE is neither the proprietary licence nor absent")
                continue
            if not (REPO / "plugins" / name / ".claude-plugin" / "plugin.json").is_file():
                problems.append(f"{name}: no plugin manifest; run scripts/sync-plugins.sh")
                continue
            got = read_manifest(REPO, name).get("license")
            if got != want:
                problems.append(f"{name}: plugin.json declares {got!r}, the skill is {want}")
            declared = frontmatter_license(skill / "SKILL.md")
            if declared is not None and declared != want:
                problems.append(f"{name}: SKILL.md declares {declared!r}, the skill is {want}")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_the_known_proprietary_skills_keep_their_licence_file(self):
        for name in KNOWN_PROPRIETARY:
            with self.subTest(skill=name):
                self.assertEqual(expected_license(REPO / "skills" / name), PROPRIETARY)

    def test_each_manifest_carries_curated_metadata(self):
        problems = []
        for skill in committed_skills():
            name = skill.name
            manifest = read_manifest(REPO, name)
            if manifest.get("description") == f"Skill: {name}":
                problems.append(f"{name}: placeholder description; add it to metadata_for()")
            if manifest.get("category") == PLACEHOLDER_CATEGORY:
                problems.append(f"{name}: category {PLACEHOLDER_CATEGORY!r}; add it to metadata_for()")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_the_readme_lists_each_plugin_under_its_catalog_category(self):
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        want = {}
        for plugin in catalog["plugins"]:
            want.setdefault(plugin["category"], set()).add(plugin["name"])
        got = readme_categories(README.read_text(encoding="utf-8"))
        self.assertEqual(got, want, "the README plugin table differs from the catalog")


class ReadmeTableParser(unittest.TestCase):
    """The parser the README test depends on, on a table it knows the answer for."""

    def test_it_reads_the_table_under_the_intro_and_stops_at_its_end(self):
        text = "\n".join([
            "x", README_TABLE_INTRO, "",
            "| Category | Plugins |", "| :--- | :--- |",
            "| `office` | `docx`, `vsdx` |", "| `meta` | `skill-creator` |",
            "", "| `later` | `ignored` |",
        ])
        self.assertEqual(readme_categories(text),
                         {"office": {"docx", "vsdx"}, "meta": {"skill-creator"}})


class Generator(unittest.TestCase):
    """A copy of the script, run on a fixture repository it resolves as its own root."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.count = 0

    def make_repo(self, skills):
        """A fixture repository; `skills` maps a skill name to its LICENSE text or None."""
        self.count += 1
        root = Path(self._tmp.name) / f"repo{self.count}"
        (root / "scripts").mkdir(parents=True)
        shutil.copy2(SCRIPT, root / "scripts" / "sync-plugins.sh")
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin" / "marketplace.json").write_text("{}\n", encoding="utf-8")
        for name, licence in skills.items():
            skill = root / "skills" / name
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
            if licence is not None:
                (skill / "LICENSE").write_bytes(licence.encode("utf-8"))
        return root

    def run_sync(self, root):
        return subprocess.run(
            ["bash", str(root / "scripts" / "sync-plugins.sh")],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    def add_plugin(self, root, name, manifest_text):
        meta = root / "plugins" / name / ".claude-plugin"
        meta.mkdir(parents=True)
        (meta / "plugin.json").write_text(manifest_text, encoding="utf-8")

    def test_a_skill_with_the_proprietary_licence_file_is_proprietary(self):
        root = self.make_repo({
            "alpha": None,
            "beta": "PROPRIETARY LICENSE — ALL RIGHTS RESERVED\n\nCopyright holder.\n",
            "gamma": "PROPRIETARY LICENSE — ALL RIGHTS RESERVED\r\n",
            "delta": "PROPRIETARY LICENSE",
        })
        proc = self.run_sync(root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(read_manifest(root, "alpha")["license"], APACHE)
        for name in ("beta", "gamma", "delta"):
            with self.subTest(skill=name):
                self.assertEqual(read_manifest(root, name)["license"], PROPRIETARY)

    def test_a_licence_file_of_another_kind_stops_the_run_before_it_writes(self):
        cases = {
            "mit": "MIT License\n\nPermission is hereby granted.\n",
            "empty": "",
            "lowercase": "Proprietary licence\n",
        }
        for case, text in cases.items():
            with self.subTest(case=case):
                root = self.make_repo({"alpha": None, "omega": text})
                catalog = root / ".claude-plugin" / "marketplace.json"
                before = catalog.read_bytes()
                proc = self.run_sync(root)
                self.assertNotEqual(proc.returncode, 0, proc.stdout)
                self.assertIn("omega/LICENSE", proc.stderr)
                self.assertFalse((root / "plugins").exists(), "the run wrote plugins/")
                self.assertEqual(catalog.read_bytes(), before, "the run rewrote the catalog")

    def test_a_skill_without_curated_metadata_gets_a_warning(self):
        root = self.make_repo({"alpha": None})
        proc = self.run_sync(root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("alpha", proc.stderr)
        self.assertIn("metadata_for()", proc.stderr)

    def test_the_cleanup_removes_a_generated_plugin_whose_skill_is_gone(self):
        root = self.make_repo({"alpha": None})
        self.assertEqual(self.run_sync(root).returncode, 0)
        tag = read_manifest(root, "alpha")["_generator"]
        self.add_plugin(root, "orphan", json.dumps({"name": "orphan", "_generator": tag}))
        proc = self.run_sync(root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse((root / "plugins" / "orphan").exists(), proc.stdout)

    def test_a_plugin_not_made_from_skills_stops_the_run_before_it_writes(self):
        cases = {
            "untagged": json.dumps({"name": "foreign"}),
            "another tag": json.dumps({"name": "foreign", "_generator": "someone-else"}),
            "unreadable": "{not json",
        }
        for case, text in cases.items():
            with self.subTest(case=case):
                root = self.make_repo({"alpha": None})
                self.add_plugin(root, "foreign", text)
                catalog = root / ".claude-plugin" / "marketplace.json"
                before = catalog.read_bytes()
                proc = self.run_sync(root)
                self.assertNotEqual(proc.returncode, 0, proc.stdout)
                self.assertIn("plugins/foreign/", proc.stderr)
                self.assertTrue((root / "plugins" / "foreign").exists(), "the run deleted it")
                self.assertFalse((root / "plugins" / "alpha").exists(), "the run wrote plugins/")
                self.assertEqual(catalog.read_bytes(), before, "the run rewrote the catalog")


if __name__ == "__main__":
    unittest.main()
