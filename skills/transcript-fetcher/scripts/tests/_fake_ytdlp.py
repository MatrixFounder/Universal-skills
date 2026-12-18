"""Scripted stand-in for yt-dlp, shared by the adapter and CLI tests.

Patch it over ``sources.youtube.run_in_process_group`` (the one door every
yt-dlp call of the YouTube and Vimeo adapters goes through) and no test can
reach the network. The message constants are yt-dlp 2026.12.12 wording
(observed live, or printed by its own extractor fed with canned HTTP answers
— see docs/issues/tf-yt-1-youtube-failure-cause-lost.md).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

NO_SUBS = "[info] There are no subtitles for the requested languages"
WARN_403 = (
    "WARNING: [youtube] NSVTpCfBMK8: Unable to download API page: HTTP Error 403: "
    "Forbidden (caused by <HTTPError 403: Forbidden>)"
)
WARN_IMAGES = (
    "WARNING: Only images are available for download. use --list-formats to see them"
)
WARN_FORMAT = "WARNING: Requested format is not available"
ERR_FORMAT = (
    "ERROR: [youtube] NSVTpCfBMK8: Requested format is not available. Use "
    "--list-formats for a list of available formats"
)
ERR_403 = "ERROR: [youtube] abc: Unable to download API page: HTTP Error 403: Forbidden"
ERR_429 = (
    "ERROR: Unable to download video subtitles for 'ru': HTTP Error 429: Too Many Requests"
)
ERR_DNS = (
    "ERROR: [youtube] abc: Unable to download webpage: Failed to resolve "
    "'www.youtube.com' ([Errno 8] nodename nor servname provided, or not known)"
)

# --- Vimeo ---
VM_LOGIN = (
    "ERROR: [vimeo] 5: The web client only works when logged-in. Use --cookies, "
    "--cookies-from-browser, --username and --password, --netrc-cmd, or --netrc "
    "(vimeo) to provide account credentials. See  https://github.com/yt-dlp/yt-dlp/"
    "wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp  for how to manually pass cookies"
)
VM_LOCATION = (
    "ERROR: [vimeo] 5: The requested video could not be found. Authentication may be "
    "needed due to your location. If your IP address is located in Europe you could "
    "try using a VPN/proxy, or else use --cookies, --cookies-from-browser"
)
VM_PASSWORD = (
    "ERROR: [vimeo] 5: This video is protected by a password, use the "
    "--video-password option"
)
# yt-dlp prints this for HTTP 403 and for HTTP 429 on the page alike.
VM_TLS = (
    "ERROR: [vimeo] 5: This request has been blocked due to its TLS fingerprint. "
    "Install a required impersonation dependency if possible, or else if you are okay "
    'with compromising your security/cookies, try replacing "https:" with "http:" in '
    "the input URL. If you are using a data center IP or VPN/proxy, your IP may be "
    "blocked."
)
VM_HTTP_403 = (
    "ERROR: [vimeo] 5: Got HTTP Error 403. If you are using a data center IP or "
    "VPN/proxy, your IP may be blocked"
)
VM_401 = (
    "ERROR: [vimeo] 5: Unable to download webpage: HTTP Error 401: Unauthorized "
    "(caused by <HTTPError 401: Unauthorized>)"
)
VM_404 = (
    "ERROR: [vimeo] 5: Unable to download webpage: HTTP Error 404: Not Found "
    "(caused by <HTTPError 404: Not Found>)"
)
VM_EMBED_ONLY = (
    "ERROR: [vimeo] 5: Cannot download embed-only video without embedding URL. Please "
    "call yt-dlp with the URL of the page that embeds this video."
)
VM_EVENT_GONE = "ERROR: [vimeo:event] 5: This event video is unavailable"
# With --ignore-no-formats-error the only Vimeo refusal that becomes a warning.
VM_WARN_SCHEDULED = (
    "WARNING: [vimeo:event] This live event is scheduled for 2099-01-01T00:00:00Z"
)
VM_WARN_LIST_429 = (
    "WARNING: [vimeo] 5: Unable to download android API JSON: HTTP Error 429: Too "
    "Many Requests"
)
VM_WARN_MANIFESTS = (
    "WARNING: [vimeo] 5: Failed to download m3u8 information: HTTP Error 403: Forbidden\n"
    "WARNING: [vimeo] 5: Unable to download JSON metadata: HTTP Error 403: Forbidden\n"
    "WARNING: [vimeo] 5: Failed to download MPD manifest: HTTP Error 403: Forbidden"
)
# Printed on every Vimeo call when curl_cffi is not installed.
VM_WARN_IMPERSONATION = (
    "WARNING: [vimeo] The extractor is attempting impersonation, but no impersonate "
    "target is available. If you encounter errors, then see  https://github.com/yt-dlp/"
    "yt-dlp#impersonation  for information on installing the required dependencies"
)
WARN_NO_FORMATS = "WARNING: No video formats found!"

VTT_TEXT = "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nПример.\n"
VTT_EMPTY = "WEBVTT\nKind: captions\nLanguage: ru\n"


def fake_ytdlp(*steps):
    """Scripted yt-dlp: step N answers call N (the last step repeats).

    A step is a dict with any of ``rc``, ``out``, ``err``, ``vtt`` (text or
    bytes written as the requested track), ``info`` (dict written as
    info.json), or ``raises`` (an exception instance).
    """
    calls: list[list[str]] = []

    def _run(args, *, timeout=None, **kwargs):
        step = steps[min(len(calls), len(steps) - 1)]
        calls.append(args)
        if "raises" in step:
            raise step["raises"]
        folder = Path(args[args.index("--output") + 1]).parent
        if "vtt" in step and "--sub-langs" in args:
            lang = args[args.index("--sub-langs") + 1]
            body = step["vtt"]
            target = folder / f"abc.{lang}.vtt"  # same name for manual and auto
            if isinstance(body, bytes):
                target.write_bytes(body)
            else:
                target.write_text(body, encoding="utf-8")
        if "info" in step:
            (folder / "abc.info.json").write_text(
                json.dumps(step["info"]), encoding="utf-8"
            )
        return subprocess.CompletedProcess(
            args, step.get("rc", 0), stdout=step.get("out", ""),
            stderr=step.get("err", ""),
        )

    _run.calls = calls
    return _run
