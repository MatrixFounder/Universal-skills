#!/usr/bin/env python3
"""office_anonymize.py on presentations written and read by python-pptx. The core suite is in the docx skill."""
from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from pptx import Presentation  # noqa: E402
from pptx.chart.data import CategoryChartData  # noqa: E402
from pptx.enum.chart import XL_CHART_TYPE  # noqa: E402
from pptx.util import Inches  # noqa: E402
from office_anonymize import Dictionary, office, package_findings  # noqa: E402

RULES = Dictionary({"replace": [{"find": "Jane Roe", "replace": "Person 1"}, {"find": "Acme", "replace": "R&D"},
                           {"find": "body", "replace": "corpus"}, {"find": "title", "replace": "head"}]})


class Presentations(unittest.TestCase):
    def test_presentation_still_opens(self):
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = "Acme title"
        paragraph = slide.placeholders[1].text_frame.paragraphs[0]
        for text in ("By Jane", " Roe", "\v", "Body"):
            paragraph.add_run().text = text
        slide.shapes.title.name = "Acme box"
        slide.notes_slide.notes_text_frame.text = "Jane Roe agreed"
        data = CategoryChartData()
        data.categories = ["Acme", "Other"]
        data.add_series("Jane Roe", (1, 2))
        slide.shapes.add_chart(XL_CHART_TYPE.PIE, 0, 0, Inches(3), Inches(3), data)
        raw = io.BytesIO()
        deck.save(raw)

        new, changed = office(raw.getvalue(), RULES)
        # The words "body" and "title" are left where PowerPoint needs them. No name is left.
        hits = package_findings(new, RULES)
        self.assertEqual({h["kind"] for h in hits}, {"dictionary?"})
        self.assertNotRegex(str(hits), "Jane|Roe|Acme")
        # The numbers of a chart live in a workbook inside the presentation.
        self.assertTrue(any(name.startswith("ppt/embeddings/") for name in changed))
        slide = Presentation(io.BytesIO(new)).slides[0]
        self.assertEqual((slide.shapes.title.text, slide.shapes.title.name), ("R&D head", "R&D box"))
        self.assertIn("By Person 1", slide.placeholders[1].text_frame.text)
        self.assertIn("corpus", slide.placeholders[1].text_frame.text)
        self.assertEqual(slide.notes_slide.notes_text_frame.text, "Person 1 agreed")
        chart = next(s.chart for s in slide.shapes if s.has_chart)
        self.assertEqual(list(chart.plots[0].categories), ["R&D", "Other"])
        self.assertEqual([(s.name, tuple(s.values)) for s in chart.plots[0].series], [("Person 1", (1.0, 2.0))])


if __name__ == "__main__":
    unittest.main()
