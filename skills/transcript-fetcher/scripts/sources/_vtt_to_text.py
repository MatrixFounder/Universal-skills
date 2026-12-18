"""Convert WebVTT caption files to clean plain text.

YouTube auto-captions arrive in a verbose format: timestamps, position
cues, inline word-timing tags (`<00:00:10.000><c>...</c>`), HTML
entity-encoded `&gt;&gt;` speaker-change markers (anchored at the start
of a cue's text), and rolling-caption overlap (each new cue is a
prefix-extension of the previous, sometimes with non-prefix suffix
overlap at sentence boundaries).

This module strips all of that down to readable prose suitable for
downstream summarization, while preserving leading `>>` turn boundaries
as visible newline-prefixed paragraph breaks so a downstream LLM can
attribute statements correctly. `>>` that appears mid-cue (e.g. a
talk discussing C++ stream operators or shell redirection) is left
untouched.

Encoding fallback: tries UTF-8 first, then CP1251, then UTF-16, before
giving up. Older Russian content from non-YouTube sources sometimes
ships in CP1251.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# A WebVTT cue header line, e.g. "00:00:09.390 --> 00:00:11.350 align:start position:0%".
# WebVTT makes the hours optional ("00:09.390 --> 00:11.350").
TS_RE = re.compile(r"^(?:\d+:)?\d{2}:\d{2}\.\d{3}\s*-->\s*")
# The same header with both times captured.
_TS_TIMES_RE = re.compile(
    r"^(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})\s*-->\s*(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})"
)
# Two cues are adjacent when one starts within this many seconds of the
# previous one's end. YouTube's rolling cues touch exactly (end == start).
_ADJACENT_CUE_SEC = 0.05
# YouTube's "snapshot" cues last 10 ms; the shortest spoken cue seen in real
# auto-captions lasts 189 ms.
_SNAPSHOT_CUE_SEC = 0.05
# Inline timing/style tags YouTube interleaves into cue text
INLINE_TAG_RE = re.compile(r"<[^>]+>")
# WebVTT file-header / block-header lines we always drop
HEADER_PREFIXES = ("WEBVTT", "Kind:", "Language:", "STYLE", "NOTE", "REGION")
# Sentinel for line-leading turn markers — survives whitespace normalisation
# without colliding with any printable content.
_TURN_SENTINEL = "\x00TURN\x00"


def vtt_text_to_plain(raw: str) -> str:
    """Convert a WebVTT string to clean plain text.

    Steps:
      1. Group lines into cues (one cue = one or more text lines between
         a timestamp header and the next blank-line boundary).
      2. Drop file-header / block-header lines (``WEBVTT``, ``Kind:``,
         ``Language:``, ``STYLE``, ``NOTE``, ``REGION``).
      3. Strip inline timing tags within each cue's text.
      4. Decode HTML entities (``&gt;&gt;`` -> ``>>``, ``&amp;`` -> ``&``).
      5. Detect leading ``>>`` (speaker-turn marker) on each cue.
      6. Drop the carried-over line of rolling auto-captions (see below).
      7. Deduplicate the remaining rolling-caption overlap at the cue
         level: prefix extensions and suffix-prefix overlaps collapse.
      8. Render: cues marked as turn starts are joined with a paragraph
         break; others with a space. Mid-cue ``>>`` is preserved verbatim.

    Carried-over line. YouTube auto-captions show two lines: each cue
    repeats the line the previous cue ended with as its own FIRST line,
    and starts exactly when the previous cue ends (a 10 ms one-line
    "snapshot" cue sits between them). When a cue's first line equals the
    previous cue's last line, the two cues touch in time, and one of them is
    a snapshot, that first line is a repeat and is dropped; what is left is
    new speech and skips the word-level dedup of step 7. Captions without
    snapshot cues (human-made, Vimeo, X) never meet the rule.
    Step 7 alone needs an overlap of 3+ words, so a carried line of one or
    two words ("дальше.", "ролики посмотреть") used to be printed twice.
    The same words said again by the speaker arrive as a NEW line and are
    kept: nothing here removes a repeat by word count alone.
    """
    cleaned: list[tuple[str, bool, bool]] = []  # (text, is_turn_start, after_carry)
    prev: Optional[tuple[list[str], _Cue]] = None  # (clean lines, cue)
    for cue in _parse_cue_blocks(raw):
        lines = [ln for ln in (_clean_line(x) for x in cue.lines) if ln]
        if not lines:
            continue
        carried = (
            prev is not None
            and lines[0] == prev[0][-1]
            and (_is_snapshot(prev[1]) or _is_snapshot(cue))
            and _adjacent(prev[1].end, cue.start)
        )
        prev = (lines, cue)
        if carried:
            lines = lines[1:]
            if not lines:
                continue
        cue_text = " ".join(lines)
        is_turn = cue_text.startswith(">>")
        if is_turn:
            cue_text = cue_text[2:].lstrip()
            if not cue_text:
                # `>>` alone is a degenerate turn-start; skip — next cue
                # will carry the actual content.
                continue
        cleaned.append((cue_text, is_turn, carried))

    # Cue-level dedup: handle both prefix-extension and suffix-prefix overlap.
    deduped: list[tuple[str, bool]] = []
    for text, is_turn, after_carry in cleaned:
        if not deduped or after_carry:
            # After a carried line was dropped, the rest is new speech —
            # comparing it by words would delete a genuine repeat.
            deduped.append((text, is_turn))
            continue
        prev_text, prev_turn = deduped[-1]
        if text == prev_text:
            continue
        if prev_text.startswith(text):
            # current is a strict prefix of previous; drop current
            continue
        if text.startswith(prev_text):
            # current extends previous; replace previous, keep its turn flag
            deduped[-1] = (text, prev_turn or is_turn)
            continue
        # Suffix-prefix overlap: previous ends with N words that begin current.
        merged = _splice_suffix_prefix(prev_text, text)
        if merged is not None:
            deduped[-1] = (merged, prev_turn or is_turn)
            continue
        deduped.append((text, is_turn))

    # Render with sentinels for turn boundaries.
    parts: list[str] = []
    for i, (text, is_turn) in enumerate(deduped):
        if is_turn:
            parts.append(_TURN_SENTINEL + text)
        else:
            parts.append(text)
    joined = " ".join(parts)
    joined = re.sub(r"[ \t]+", " ", joined)
    # Convert sentinels to paragraph breaks. The first sentinel at offset 0
    # also gets a leading newline-pair, but we strip those at the end.
    out = joined.replace(_TURN_SENTINEL, "\n\n>> ")
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def vtt_file_to_plain(vtt_path: Path) -> str:
    """Read a ``.vtt`` file and convert it to plain text.

    Tries UTF-8 first, then CP1251, then UTF-16. Strips a UTF-8/UTF-16 BOM
    if present. Raises ``ValueError`` if no codec succeeds.
    """
    text, _ = _read_vtt_with_codec(vtt_path)
    return vtt_text_to_plain(text)


def vtt_file_to_plain_meta(vtt_path: Path) -> tuple[str, str]:
    """Like :func:`vtt_file_to_plain` but also returns the codec used.

    Returns ``(plain_text, codec_name)``. Callers can flag the result
    when ``codec_name`` is anything other than ``"utf-8"`` or
    ``"utf-8-sig"`` (those are the expected codecs for YouTube output).
    """
    text, codec = _read_vtt_with_codec(vtt_path)
    return vtt_text_to_plain(text), codec


def _read_vtt_with_codec(vtt_path: Path) -> tuple[str, str]:
    raw_bytes = vtt_path.read_bytes()
    text, codec = _decode_with_fallback(raw_bytes)
    if text.startswith("﻿"):
        text = text[1:]
    return text, codec


def count_speaker_turns(text: str) -> int:
    """Count `>>` speaker-turn markers in cleaned plain text.

    The first turn at the very start of the document (text starting with
    ``">> "``) is also counted, even though it has no preceding newlines.
    """
    if not text:
        return 0
    n = text.count("\n\n>> ")
    if text.startswith(">> "):
        n += 1
    return n


# --------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------- #


@dataclass
class _Cue:
    start: Optional[float]
    end: Optional[float]
    lines: list[str]  # raw text lines, inline tags not yet stripped


def _clean_line(line: str) -> str:
    """Strip inline tags, decode entities, collapse whitespace."""
    line = INLINE_TAG_RE.sub("", line)
    line = html.unescape(line)
    return re.sub(r"\s+", " ", line).strip()


def _cue_times(header: str) -> tuple[Optional[float], Optional[float]]:
    m = _TS_TIMES_RE.match(header)
    if not m:
        return None, None
    g = [int(x or 0) for x in m.groups()]
    start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
    end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
    return start, end


def _adjacent(prev_end: Optional[float], start: Optional[float]) -> bool:
    if prev_end is None or start is None:
        return False
    return abs(start - prev_end) <= _ADJACENT_CUE_SEC


def _is_snapshot(cue: _Cue) -> bool:
    if cue.start is None or cue.end is None:
        return False
    return cue.end - cue.start <= _SNAPSHOT_CUE_SEC


def _parse_cue_blocks(raw: str) -> list[_Cue]:
    """Group raw VTT lines into cues with their times and separate lines.

    A cue is opened by a timestamp header line and closed by a blank
    line (or EOF). File/block headers, cue indices, and standalone STYLE/
    NOTE/REGION blocks are skipped entirely. A whitespace-only line closes
    the cue too — YouTube's first cue of a new screen starts with one, so
    its text arrives through the snapshot cue that follows.
    """
    cues: list[_Cue] = []
    in_cue = False
    in_skip_block = False  # inside a STYLE / NOTE / REGION block
    current: list[str] = []
    times: tuple[Optional[float], Optional[float]] = (None, None)

    def _flush() -> None:
        nonlocal in_cue, current
        if in_cue and current:
            cues.append(_Cue(times[0], times[1], current))
        in_cue = False
        current = []

    for line in raw.splitlines():
        s = line.strip()
        if not s:
            _flush()
            in_skip_block = False
            continue
        if any(s.startswith(p) for p in HEADER_PREFIXES):
            # STYLE / NOTE / REGION introduce a block we drop until blank line
            if s.startswith(("STYLE", "NOTE", "REGION")):
                in_skip_block = True
            continue
        if in_skip_block:
            continue
        if s.isdigit():
            # cue index like "42" — skip
            continue
        if TS_RE.match(s):
            _flush()
            in_cue = True
            times = _cue_times(s)
            continue
        if in_cue:
            current.append(s)
    _flush()
    return cues


def _splice_suffix_prefix(prev: str, current: str) -> str | None:
    """If ``prev`` ends with words that begin ``current``, return the splice.

    Returns the merged string when the overlap is at least 3 word tokens
    (to avoid spurious matches on single short words). Returns ``None``
    when there is no qualifying overlap.
    """
    prev_words = prev.split()
    curr_words = current.split()
    max_overlap = min(len(prev_words), len(curr_words))
    # Try the longest overlap first; require >= 3 word tokens to dedup.
    for n in range(max_overlap, 2, -1):
        if prev_words[-n:] == curr_words[:n]:
            return " ".join(prev_words + curr_words[n:])
    return None


def _decode_with_fallback(raw_bytes: bytes) -> tuple[str, str]:
    """Decode VTT bytes using a small ladder of likely codecs.

    Order: UTF-8 (incl. BOM) -> CP1251 -> UTF-16 (with BOM). Returns
    ``(text, codec_name)``. Raises ``ValueError`` if none succeed.
    """
    if raw_bytes.startswith(b"\xff\xfe") or raw_bytes.startswith(b"\xfe\xff"):
        try:
            return raw_bytes.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    for codec in ("utf-8-sig", "utf-8", "cp1251", "utf-16"):
        try:
            return raw_bytes.decode(codec), codec
        except UnicodeDecodeError:
            continue
    raise ValueError(
        "Could not decode VTT bytes with utf-8, cp1251, or utf-16. "
        "Pre-convert the file to UTF-8 before passing it in."
    )
