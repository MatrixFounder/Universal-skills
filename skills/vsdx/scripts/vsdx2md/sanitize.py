"""Strings from the drawing, made safe for one line of Markdown or a terminal (TASK 032 R4.11).

Page names, file names, master names and shape text come from the file. Printed as they are,
a line break forges a heading or a passport line, an ESC sequence drives the reader's
terminal, a bidi control reorders a line, and ``![…](url)`` or ``<img …>`` makes a Markdown
viewer fetch a URL. The helpers here remove control characters, collapse names to one line,
and neutralise image and HTML syntax. The JSON output keeps the text as it is: JSON escapes it.
"""
from __future__ import annotations

import re

# C0 controls other than tab and line feed, DEL, C1 controls, bidi embeddings, overrides and
# isolates, and the implicit direction marks.
_CONTROLS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e"
                       "\u2066-\u2069]")


# Line breaks and tabs that ``str.splitlines`` or a terminal honours, once controls are gone.
_BREAKS = re.compile("[\t\n\u2028\u2029]")


def strip_controls(text: str) -> str:
    return _CONTROLS.sub("", text)


def single_line(text: str) -> str:
    """Controls removed, each tab or line break replaced by a space; other spacing kept."""
    return _BREAKS.sub(" ", strip_controls(text))


def one_line(text: str, limit: int = 0) -> str:
    """Whitespace runs, line breaks included, become one space; controls are removed."""
    out = " ".join(strip_controls(text).split())
    if limit and len(out) > limit:
        out = out[: limit - 1] + "…"
    return out


def inline_md(text: str) -> str:
    """No raw HTML and no image syntax: ``<`` → ``&lt;``, ``![`` → ``!\\[``."""
    return text.replace("<", "&lt;").replace("![", "!\\[")


__all__ = ["strip_controls", "single_line", "one_line", "inline_md"]
