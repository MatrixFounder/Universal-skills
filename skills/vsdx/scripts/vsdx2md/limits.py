"""Work and output limits: what the byte limits of ``package`` do not bound (TASK 032 R1).

Visio states content once and lets inheritance repeat it: a master's text appears in every
instance, a style chain is walked for every cell lookup, a container is listed in every
member's row. A package of a few hundred KB within every byte limit can therefore expand into
minutes of work or gigabytes of output. These limits bound that work. Each refusal is
``BadInput`` and names the limit.

The constants are read at call time (``limits.MAX_…``), so a test can move a limit.
"""
from __future__ import annotations

from .exceptions import BadInput

MAX_PAGES = 1_000                   # entries in pages.xml
MAX_SHAPES = 100_000                # shapes of all pages, nested shapes included
MAX_TEXT_CHARS = 4_096              # one element text, link label or container title
MAX_VALUE_CHARS = 1_024             # one Shape Data label or value, one hyperlink field
MAX_DATA_ROWS = 100                 # Shape Data rows, and hyperlinks, per element
MAX_TOTAL_TEXT = 32 * 1024 * 1024   # characters of text, labels and values per drawing
MAX_STYLE_DEPTH = 64                # style sheets followed in one chain
MAX_WORK = 5_000_000                # steps: box candidates, rows merged (×4), references
MAX_MEMBERSHIPS = 200_000           # container-element pairs per page
MAX_COORDINATE = 1e9                # |cell value| used in geometry; larger values are clamped
MIN_SCALE, MAX_SCALE = 1e-9, 1e9    # PageScale / DrawingScale outside → 1


def cut(text: str, limit: int) -> str:
    """``text`` cut at ``limit`` characters, with a marker that says how many were cut."""
    if len(text) <= limit:
        return text
    return f"{text[:limit]} … [{len(text) - limit} more characters]"


class Budget:
    """Steps of work and characters of text spent on one drawing."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.work = 0
        self.text = 0

    def spend(self, steps: int) -> None:
        self.work += steps
        if self.work > MAX_WORK:
            raise BadInput(
                f"{self.name}: the drawing needs more than {MAX_WORK} steps of work (work "
                "limit); its shapes repeat the same boxes, rows or references too often",
                details={"filename": self.name, "limit": "MAX_WORK"})

    def charge(self, chars: int) -> None:
        self.text += chars
        if self.text > MAX_TOTAL_TEXT:
            raise BadInput(
                f"{self.name}: the drawing holds more than {MAX_TOTAL_TEXT} characters of text "
                "(text limit)",
                details={"filename": self.name, "limit": "MAX_TOTAL_TEXT"})


__all__ = ["Budget", "cut", "MAX_PAGES", "MAX_SHAPES", "MAX_TEXT_CHARS", "MAX_VALUE_CHARS",
           "MAX_DATA_ROWS", "MAX_TOTAL_TEXT", "MAX_STYLE_DEPTH", "MAX_WORK", "MAX_MEMBERSHIPS",
           "MAX_COORDINATE", "MIN_SCALE", "MAX_SCALE"]
