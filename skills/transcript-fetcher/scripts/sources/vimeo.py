"""Vimeo source adapter.

The ladder, the per-attempt records and the choice of the final error are
those of :mod:`youtube` (:func:`youtube._fetch_transcript`); this module
supplies the Vimeo URL patterns and :data:`VIMEO`, the profile with
Vimeo's yt-dlp wording. The phrases are from yt-dlp 2026.12.12
(``extractor/vimeo.py``), checked on 2026-12-19 by running that extractor.

Important differences from YouTube:

- Vimeo names an auto-generated track ``<lang>-x-autogen``, and yt-dlp lists
  it in ``subtitles``, next to the uploaded ones; ``automatic_captions`` is
  never filled. :func:`_vimeo_ladder` turns ``auto:<lang>`` (and YouTube's
  ``auto:<lang>-orig``) into that name.
- For a plain ``vimeo.com/<id>`` page without a login yt-dlp answers "The web
  client only works when logged-in" — for a public video and for an id that
  does not exist alike. Without cookies :func:`_player_url` is requested
  instead. That page has no description text and no upload date.
- HTTP 403 and 429 on the video page both arrive as "blocked due to its TLS
  fingerprint", without the status, so the two cannot be told apart.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import urlsplit

from ._stat import TranscriptStat
from .youtube import DEFAULT_TIMEOUT_SEC, YtDlpSource, _fetch_transcript


DEFAULT_FALLBACK_VIMEO = (
    ("manual", "en"),
    ("auto", "en"),
)

_AUTOGEN_SUFFIX = "-x-autogen"
# The vimeo.com pages that have a player.vimeo.com twin: /<id>, /<id>/<hash>
# (unlisted) and /channels/<name>/<id>. Showcases have their own password and
# group pages open without a login, so both are requested as given.
_VIDEO_PAGE_RE = re.compile(r"/(?:channels/[^/]+/)?(\d+)(?:/([\da-f]{10}))?/?")


VIMEO = YtDlpSource(
    key="vimeo",
    name="Vimeo",
    rate_phrases=("too many requests",),
    sign_in_phrases=(
        "only works when logged-in",
        "only available for registered users",
        "authentication may be needed due to your location",
    ),
    password_phrases=("protected by a password",),
    unavailable_phrases=(
        # Only the page and the API: a 404 on a caption file is not this.
        "unable to download webpage: http error 404",
        "api json: http error 404",
        "cannot download embed-only video",
        "this event video is unavailable",
        "this event has not been made available",
        "this live event is scheduled for",
    ),
    refused_phrases=("blocked due to its tls fingerprint",),
    # The separate request for the caption list, made with a cached API token.
    lost_list_phrases=("unable to download android api json",),
    # HLS/DASH manifests and the "original file" lookup. The caption list is
    # in the player config, which was read if these were requested.
    media_only_phrases=(
        "failed to download m3u8 information",
        "failed to download mpd manifest",
        "unable to download json metadata",
        "unable to download web api json",
    ),
    advisory_phrases=(
        "attempting impersonation",
        "formats may not yet be available",
        "cannot find video description",
        "failed to parse xml",
        "ignoring subtitle tracks",
        "generic title",
    ),
    stage_phrases=(
        ("tls fingerprint", "webpage"),
        ("got http error", "webpage"),
        ("api json", "video_api"),
        ("web token info", "video_api"),
        ("unable to download json metadata", "player_config"),
    ),
    stub_titles=("vimeo video #", "vimeo-event video #"),
    sign_in_lead="yt-dlp needs",
    auto_in_subtitles=True,
    hints={
        "sign_in_required": (
            "This does not prove that the video is private: yt-dlp says it for "
            "public vimeo.com pages too. If you know the video id, pass "
            "https://player.vimeo.com/video/<id>; otherwise pass --cookies-file "
            "with a Netscape cookies.txt from a Vimeo account that can open "
            "this video (with such a file already passed, export a fresh one)."
        ),
        "auth": (
            "The refusal concerns this particular request; on its own it proves "
            "neither an IP block nor missing cookies. An unlisted video needs "
            "its full link, vimeo.com/<id>/<hash>. Otherwise retry later and run "
            "with --debug to see every attempt. Do not switch the URL to "
            "http://, as yt-dlp suggests: it exposes cookies."
        ),
    },
)


def extract_vimeo_id(url: str) -> Optional[str]:
    """Pull a numeric Vimeo video id out of common URL shapes."""
    patterns = (
        r"vimeo\.com/(?:channels/[^/]+/)?(\d+)",
        r"player\.vimeo\.com/video/(\d+)",
    )
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None


def _player_url(url: str) -> Optional[str]:
    """The ``player.vimeo.com`` address of a ``vimeo.com`` video page.

    ``None`` when ``url`` is not one of the pages in :data:`_VIDEO_PAGE_RE`.
    An unlisted video needs its hash: without it the player answers 401.
    """
    parts = urlsplit(url)
    if (parts.hostname or "").lower() not in ("vimeo.com", "www.vimeo.com"):
        return None
    m = _VIDEO_PAGE_RE.fullmatch(parts.path)
    if m is None:
        return None
    video_id, unlisted_hash = m.groups()
    query = f"?h={unlisted_hash}" if unlisted_hash else ""
    return f"https://player.vimeo.com/video/{video_id}{query}"


def _vimeo_ladder(
    ladder: Iterable[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    """Name the auto-generated tracks the way Vimeo does; drop repeated steps."""
    steps: list[tuple[str, str]] = []
    for kind, lang in ladder:
        if lang.endswith(_AUTOGEN_SUFFIX):
            kind = "auto" if kind == "manual" else kind
        elif kind == "auto":
            lang = lang.removesuffix("-orig") + _AUTOGEN_SUFFIX
        if (kind, lang) not in steps:
            steps.append((kind, lang))
    return tuple(steps)


def fetch_vimeo_transcript(
    url: str,
    out_path: Path,
    *,
    fallback_ladder: Iterable[tuple[str, str]] = DEFAULT_FALLBACK_VIMEO,
    yt_dlp_bin: Optional[str] = None,
    workdir: Optional[Path] = None,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    cookies_file: Optional[Path] = None,
    with_description: bool = False,
    description_only: bool = False,
    debug: bool = False,
) -> TranscriptStat:
    """Fetch a Vimeo transcript via yt-dlp.

    Arguments, result and errors are those of
    :func:`youtube.fetch_youtube_transcript`, plus ``SourceAuthError`` with
    ``details.reason`` ``password_required`` for a video that has its own
    password. Ladder steps and, without cookies, the requested address are
    translated first (see the module docstring); the stat keeps ``url``.
    """
    request_url = (_player_url(url) if cookies_file is None else None) or url
    stat = _fetch_transcript(
        VIMEO, url, out_path, video_id=extract_vimeo_id(url),
        fallback_ladder=_vimeo_ladder(fallback_ladder), yt_dlp_bin=yt_dlp_bin,
        workdir=workdir, timeout_sec=timeout_sec, cookies_file=cookies_file,
        with_description=with_description, description_only=description_only,
        debug=debug, request_url=request_url,
    )
    if stat.description_path and urlsplit(request_url).hostname == "player.vimeo.com":
        stat.notes.append(
            "description: read from the player page, which has no description "
            "text and no upload date; the vimeo.com page needs --cookies-file"
        )
    return stat


__all__ = (
    "DEFAULT_FALLBACK_VIMEO",
    "VIMEO",
    "extract_vimeo_id",
    "fetch_vimeo_transcript",
)
