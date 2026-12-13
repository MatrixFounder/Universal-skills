"""Grouped colours, themes and body YAML blocks in `check-contrast`.

The exporter nests a grouped colour. Read without flattening, every token of a
`light:` / `dark:` palette was "unreadable", no pair was gated and the run exited
0 over a 1.68:1 dark theme. These tests hold the names, the theme split and the
pairing in place without the network; `test_e2e.sh` covers the same file through
the real CLI.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent


def _load(filename, name):
    loader = importlib.machinery.SourceFileLoader(name, str(SCRIPTS / filename))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


C = _load("check-contrast", "design_md_check_contrast_groups")


def _pairs(*names):
    return {(fg, bg) for fg, bg, _, _ in C.Palette(list(names)).intended()[0]}


def _why(*names):
    return {(fg, bg): why
            for fg, bg, _, why in C.Palette(list(names)).intended()[0]}


class TestFlattenColors(unittest.TestCase):
    def test_flat_palette_is_unchanged(self):
        self.assertEqual(C.flatten_colors({"primary": "#111111", "surface": "#fff"}),
                         [("primary", "#111111"), ("surface", "#fff")])

    def test_nested_groups_become_dotted_names(self):
        tree = {"dark": {"surface": "#000000", "brand": {"primary": "#123456"}}}
        self.assertEqual(C.flatten_colors(tree),
                         [("dark.surface", "#000000"),
                          ("dark.brand.primary", "#123456")])

    def test_default_is_the_token_that_shares_the_group_name(self):
        tree = {"primary": {"DEFAULT": "#1b4d3e", "light": "#7fb39c"}}
        self.assertEqual(C.flatten_colors(tree),
                         [("primary", "#1b4d3e"), ("primary.light", "#7fb39c")])


class TestThemes(unittest.TestCase):
    def test_ungrouped_names_pair_exactly_as_before(self):
        names = ["primary", "on-primary", "surface", "on-surface", "outline"]
        pairs, notes = C.intended_pairs(dict.fromkeys(names))
        self.assertEqual(C.Palette(names).intended(), (pairs, []))
        self.assertEqual(notes, [])
        self.assertEqual(C.Palette(names).themes, [])

    def test_each_theme_is_paired_on_its_own(self):
        got = _pairs("light.surface", "light.on-surface",
                     "dark.surface", "dark.on-surface")
        self.assertEqual(got, {("light.on-surface", "light.surface"),
                               ("dark.on-surface", "dark.surface")})

    def test_a_theme_takes_from_the_top_level_what_it_does_not_define(self):
        why = _why("outline", "light.surface", "dark.surface", "dark.outline")
        self.assertEqual(set(why), {("outline", "light.surface"),
                                    ("dark.outline", "dark.surface")})
        self.assertIn("takes its foreground from the top level",
                      why[("outline", "light.surface")])

    def test_a_partial_dark_theme_is_checked_against_the_inherited_text(self):
        got = _pairs("surface", "on-surface", "dark.surface")
        self.assertIn(("on-surface", "dark.surface"), got)

    def test_tokens_of_two_themes_never_meet(self):
        p = C.Palette(["outline", "light.surface", "dark.on-surface", "dark.surface"])
        self.assertFalse(p.coexist("dark.on-surface", "light.surface"))
        self.assertTrue(p.coexist("outline", "light.surface"))

    def test_an_overridden_token_does_not_reach_the_theme(self):
        p = C.Palette(["on-surface", "surface", "dark.on-surface", "dark.surface"])
        self.assertFalse(p.coexist("on-surface", "dark.surface"))

    def test_a_group_that_defines_its_own_surface_is_a_theme(self):
        self.assertEqual(C.Palette(["sepia.surface", "sepia.on-surface"]).themes,
                         ["sepia"])

    def test_a_group_without_a_surface_is_not_a_theme(self):
        p = C.Palette(["primary", "on-primary", "chart.primary"])
        self.assertEqual(p.themes, [])
        self.assertEqual(p.intended()[0],
                         C.intended_pairs({"primary": 0, "on-primary": 0})[0])
        self.assertTrue(p.coexist("on-primary", "chart.primary"))

    def test_a_role_word_is_part_of_the_name_and_not_a_group(self):
        p = C.Palette(["text.muted", "primary", "primary.light"])
        self.assertEqual(p.role["text.muted"], "text-muted")
        self.assertEqual(p.role["primary.light"], "primary-light")
        self.assertEqual(p.themes, [])
        self.assertEqual(C.classify(p.role["text.muted"], None)[0], "fg")

    def test_a_group_holding_on_tokens_is_a_group_whatever_its_name(self):
        self.assertEqual(_pairs("base.surface", "base.on-surface"),
                         {("base.on-surface", "base.surface")})

    def test_nested_groups(self):
        got = _pairs("light.surface", "light.brand.primary", "light.brand.on-primary",
                     "dark.surface", "dark.brand.primary", "dark.brand.on-primary")
        self.assertEqual(got, {("light.brand.on-primary", "light.brand.primary"),
                               ("dark.brand.on-primary", "dark.brand.primary")})

    def test_a_token_with_no_base_is_named_once_and_in_full(self):
        _, notes = C.Palette(["light.surface", "dark.surface",
                              "dark.on-accent", "on-brand"]).intended()
        self.assertEqual(sorted(notes), [
            "'dark.on-accent' has no base token 'dark.accent' to sit on.",
            "'on-brand' has no base token 'brand' to sit on."])

    def test_a_shared_text_token_paired_inside_a_theme_raises_no_note(self):
        _, notes = C.Palette(["on-primary", "light.primary",
                              "dark.primary"]).intended()
        self.assertEqual(notes, [])


class TestYamlBlocks(unittest.TestCase):
    def _components(self, text):
        fd, path = tempfile.mkstemp(suffix=".md")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            return C.read_components(path)
        finally:
            os.unlink(path)

    FRONT = "---\nname: X\n---\n\n"
    BLOCK = "components:\n  chip:\n    backgroundColor: \"#fff\"\n"

    def test_components_in_the_frontmatter(self):
        comps, status = self._components("---\nname: X\n%s---\n" % self.BLOCK)
        self.assertEqual((sorted(comps), status), (["chip"], "read"))

    def test_components_in_a_body_yaml_block(self):
        for lang in ("yaml", "yml"):
            comps, status = self._components(
                self.FRONT + "```%s\n%s```\n" % (lang, self.BLOCK))
            self.assertEqual((sorted(comps), status), (["chip"], "read"), lang)

    def test_components_with_no_frontmatter_at_all(self):
        comps, status = self._components("## Components\n\n~~~yaml\n%s~~~\n" % self.BLOCK)
        self.assertEqual((sorted(comps), status), (["chip"], "read"))

    def test_an_indented_fence_loses_its_own_indent(self):
        body = "".join("  " + line + "\n" for line in self.BLOCK.splitlines())
        comps, _ = self._components(self.FRONT + "- item\n\n  ```yaml\n%s  ```\n" % body)
        self.assertEqual(sorted(comps), ["chip"])

    def test_a_yaml_fence_inside_a_longer_fence_is_text(self):
        comps, status = self._components(
            self.FRONT + "````markdown\n```yaml\n%s```\n````\n" % self.BLOCK)
        self.assertEqual((comps, status), ({}, "absent"))

    def test_another_language_is_not_read(self):
        _, status = self._components(self.FRONT + "```json\n%s```\n" % self.BLOCK)
        self.assertEqual(status, "absent")

    def test_no_yaml_at_all(self):
        self.assertEqual(self._components("# Only prose\n"), ({}, "no-yaml"))


if __name__ == "__main__":
    unittest.main()
