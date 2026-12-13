"""`lint` picks its REMEDY line from the finding, not from the rule id alone.

`broken-ref` names two unrelated defects (a token reference, a file reference),
and a finding with no rule id is either a rejected token value or YAML that never
parsed. A remedy for the wrong one sends the reader to the wrong line.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader("design_md_lint_remedies",
                                               str(SCRIPTS / "lint"))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
L = importlib.util.module_from_spec(_spec)
sys.modules[_loader.name] = L
_loader.exec_module(L)


class TestRemedies(unittest.TestCase):
    def test_external_reference_is_not_answered_as_a_token_reference(self):
        for severity in ("error", "warning", "info"):
            text = L.remedy_for("broken-ref", severity,
                                "External reference `@x.html` does not exist.",
                                "Components")
            self.assertEqual(text, L.EXTERNAL_REF_REMEDIES[severity])

    def test_token_reference_keeps_its_own_remedy(self):
        text = L.remedy_for("broken-ref", "error",
                            "Reference {colors.x} does not resolve to any defined token.",
                            "components.button.textColor")
        self.assertEqual(text, L.REMEDIES[("broken-ref", "error")])

    def test_a_bare_number_is_answered_with_a_unit(self):
        text = L.remedy_for(None, "error", "'0' is not a valid dimension. Include a unit "
                            "(px, rem, or em).", "typography.a.letterSpacing")
        self.assertIn("Add a unit", text)

    def test_a_rejected_value_is_not_reported_as_broken_yaml(self):
        for message in ("'null' is not a valid color. Expected a CSS color value.",
                        "'0.2s' is not a valid ms duration (e.g., 100ms, 250ms).",
                        "Something the next upstream release words differently"):
            text = L.remedy_for(None, "error", message, "colors.primary")
            self.assertEqual(text, L.NO_RULE_VALUE_FALLBACK)

    def test_a_parser_finding_has_no_path(self):
        self.assertEqual(L.remedy_for(None, "warning", "Nested mappings are not allowed"),
                         L.NO_RULE_FALLBACK)
        self.assertIn("one place only", L.remedy_for(
            None, "warning",
            "Section 'colors' is defined in both frontmatter and code block 1."))

    def test_list_rules_prints_every_defect(self):
        out = io.StringIO()
        L.print_rules(out)
        rows = [l for l in out.getvalue().splitlines()
                if l.startswith("  ") and l.split()[1:2]
                and l.split()[1] in ("error", "warning", "info")]
        self.assertEqual(len(rows), len(L.RULE_LISTING) + len(L.EXTERNAL_REF_LISTING))
        self.assertEqual(len(rows), 17)


if __name__ == "__main__":
    unittest.main()
