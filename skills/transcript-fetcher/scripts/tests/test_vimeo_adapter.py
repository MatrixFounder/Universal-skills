"""Tests for the Vimeo adapter (offline; yt-dlp is scripted).

The ladder itself is shared with YouTube and covered by
``test_youtube_adapter``. Here: URL ids, which address and which track names
yt-dlp is asked for, what Vimeo's own yt-dlp wording means
(:data:`vimeo.VIMEO`), and that the shared failure handling —
kept cause, empty tracks, one network retry, ``--debug`` — reaches Vimeo
(TF-YT-1, docs/issues/tf-yt-1-youtube-failure-cause-lost.md).

yt-dlp is replaced at ``yt.run_in_process_group``, the one door both
adapters use, so no test here can reach the network.
"""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_SCRIPTS = _HERE.parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import _fake_ytdlp as fx  # noqa: E402
from _fake_ytdlp import NO_SUBS, VTT_EMPTY, VTT_TEXT, fake_ytdlp  # noqa: E402
from sources import vimeo as vm  # noqa: E402
from sources import youtube as yt  # noqa: E402
from sources._stat import (  # noqa: E402
    SourceAuthError,
    SourceRateLimitError,
    TranscriptFetchError,
)

URL = "https://player.vimeo.com/video/5"
# What yt-dlp prints with --ignore-no-formats-error when no manifest loaded.
NO_FORMATS = f"{fx.WARN_NO_FORMATS}\n{fx.WARN_FORMAT}"


class _VimeoCase(unittest.TestCase):
    def _run(self, *steps, previous=None, **kwargs):
        self.fake = fake_ytdlp(*steps)
        self.stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.txt"
            if previous is not None:
                out.write_text(previous, encoding="utf-8")
            with mock.patch.object(yt, "run_in_process_group", side_effect=self.fake), \
                 mock.patch.object(yt.time, "sleep") as sleep, \
                 contextlib.redirect_stderr(self.stderr):
                try:
                    return vm.fetch_vimeo_transcript(kwargs.pop("url", URL), out, **kwargs)
                finally:
                    self.sleeps = len(sleep.call_args_list)
                    self.files = {
                        p.name: p.read_text(encoding="utf-8") for p in Path(td).iterdir()
                    }

    def _fails(self, exc, *steps, **kwargs):
        with self.assertRaises(exc) as ctx:
            self._run(*steps, **kwargs)
        self.assertNotIn("YouTube", f"{ctx.exception} {ctx.exception.remediation}")
        return ctx.exception


class TestVideoIdExtraction(unittest.TestCase):
    def test_canonical(self) -> None:
        self.assertEqual(vm.extract_vimeo_id("https://vimeo.com/76979871"), "76979871")

    def test_player(self) -> None:
        self.assertEqual(
            vm.extract_vimeo_id("https://player.vimeo.com/video/76979871"),
            "76979871",
        )

    def test_channel(self) -> None:
        self.assertEqual(
            vm.extract_vimeo_id("https://vimeo.com/channels/staffpicks/143603739"),
            "143603739",
        )

    def test_unknown_returns_none(self) -> None:
        self.assertIsNone(vm.extract_vimeo_id("https://example.com/x"))


class TestRequestedAddress(_VimeoCase):
    """Without cookies a vimeo.com video page is read through the player."""

    PLAYER = "https://player.vimeo.com/video/"

    def test_player_url(self) -> None:
        for url, expected in (
            ("https://vimeo.com/5", "5"),
            ("http://www.vimeo.com/5/", "5"),
            ("https://vimeo.com/5?share=copy#t=10s", "5"),
            # Unlisted: without the hash the player answers HTTP 401.
            ("https://vimeo.com/5/abcdef1234?share=copy", "5?h=abcdef1234"),
            ("https://vimeo.com/channels/staffpicks/5", "5"),
        ):
            with self.subTest(url):
                self.assertEqual(vm._player_url(url), self.PLAYER + expected)

    def test_other_pages_are_requested_as_given(self) -> None:
        for url in (
            URL,
            "https://vimeo.com/event/5",
            "https://vimeo.com/event/5/abcdef1234",
            "https://vimeo.com/showcase/7/video/5",
            "https://vimeo.com/groups/travelhd/videos/5",
            "https://vimeo.com/ondemand/5",
            "https://vimeo.com/channels/staffpicks",
            "https://notvimeo.com/5",
        ):
            with self.subTest(url):
                self.assertIsNone(vm._player_url(url))
                self._run({"vtt": VTT_TEXT}, url=url)
                self.assertEqual(self.fake.calls[0][-1], url)

    def test_stat_and_errors_keep_the_given_url(self) -> None:
        url = "https://vimeo.com/5/abcdef1234"
        stat = self._run({"vtt": VTT_TEXT}, url=url, debug=True)
        self.assertEqual(self.fake.calls[0][-1], f"{self.PLAYER}5?h=abcdef1234")
        self.assertEqual((stat.url, stat.video_id), (url, "5"))
        self.assertIn("instead of https://vimeo.com/5", self.stderr.getvalue())
        stat = self._run({"info": {"title": "T"}}, url=url, description_only=True)
        self.assertEqual(self.fake.calls[0][-1], f"{self.PLAYER}5?h=abcdef1234")
        self.assertIn(url, self.files[Path(stat.description_path).name])
        e = self._fails(SourceAuthError, {"rc": 1, "err": fx.VM_401}, url=url)
        self.assertIn(url, str(e))
        self.assertNotIn("player.vimeo.com", str(e))

    def test_cookies_keep_the_vimeo_page(self) -> None:
        url = "https://vimeo.com/5"
        self._run({"vtt": VTT_TEXT}, url=url, cookies_file=Path("c.txt"))
        self.assertEqual(self.fake.calls[0][-1], url)


class TestLadderNames(unittest.TestCase):
    """Vimeo's auto-generated track is ``<lang>-x-autogen``."""

    def test_translation(self) -> None:
        for name, given, expected in (
            ("--lang en repeats auto:en",
             (("manual", "en"), ("auto", "en"), ("auto", "en")),
             (("manual", "en"), ("auto", "en-x-autogen"))),
            ("the YouTube ladder for ru", yt.DEFAULT_FALLBACK_RU,
             (("manual", "ru"), ("auto", "ru-x-autogen"), ("auto", "en-x-autogen"))),
            ("the track named outright",
             (("manual", "en-x-autogen"), ("auto", "en-x-autogen")),
             (("auto", "en-x-autogen"),)),
        ):
            with self.subTest(name):
                self.assertEqual(vm._vimeo_ladder(given), expected)


class TestSubprocessShape(_VimeoCase):
    def test_subtitle_argv(self) -> None:
        self._run(
            {"vtt": VTT_TEXT}, cookies_file=Path("c.txt"),
            fallback_ladder=(("auto", "en"),),
        )
        args = self.fake.calls[0]
        self.assertEqual(args[-2:], ["--", URL])
        # yt-dlp lists Vimeo's auto-generated tracks among the manual ones.
        self.assertEqual(args[args.index("--sub-langs") + 1], "en-x-autogen")
        self.assertIn("--write-subs", args)
        self.assertNotIn("--write-auto-subs", args)
        self.assertEqual(args[args.index("--cookies") + 1], "c.txt")
        # Without it yt-dlp writes no VTT when the manifests are refused.
        self.assertIn("--ignore-no-formats-error", args)

    def test_metadata_argv(self) -> None:
        self._run({"info": {"title": "T"}}, description_only=True)
        args = self.fake.calls[0]
        self.assertEqual(args[-2:], ["--", URL])
        self.assertIn("--ignore-no-formats-error", args)

    def test_generator_ladder_is_listed_in_the_error(self) -> None:
        ladder = (step for step in (("manual", "en"), ("auto", "en")))
        e = self._fails(TranscriptFetchError, {"out": NO_SUBS}, fallback_ladder=ladder)
        self.assertIn("manual:en", str(e))
        self.assertIn("auto:en", str(e))
        self.assertEqual(len(self.fake.calls), 2)


class TestVimeoWording(unittest.TestCase):
    """One yt-dlp call -> outcome, stage, HTTP status, sign-in flag."""

    CASES = (
        # name, rc, stderr, outcome, stage, http_status, sign_in_required
        ("login", 1, fx.VM_LOGIN, "auth", "unknown", None, True),
        ("login because of the location", 1, fx.VM_LOCATION, "auth", "unknown", None, True),
        ("video password", 1, fx.VM_PASSWORD, "password", "unknown", None, False),
        ("403 or 429 told as a TLS block", 1, fx.VM_TLS, "auth", "webpage", None, False),
        ("403 with its status", 1, fx.VM_HTTP_403, "auth", "webpage", 403, False),
        ("429 with its status", 1, fx.VM_HTTP_403.replace("403", "429"),
         "rate_limit", "webpage", 429, False),
        ("401 on the player page", 1, fx.VM_401, "auth", "webpage", 401, False),
        ("403 on the player config", 1,
         "ERROR: [vimeo] 5: Unable to download JSON metadata: HTTP Error 403: Forbidden",
         "auth", "player_config", 403, False),
        ("no such video", 1, fx.VM_404, "unavailable", "webpage", 404, False),
        ("404 on a caption file is not a missing video", 1,
         "ERROR: Unable to download video subtitles for 'en': HTTP Error 404: Not Found",
         "error", "subtitle_download", 404, False),
        ("embed-only", 1, fx.VM_EMBED_ONLY, "unavailable", "unknown", None, False),
        ("event gone", 1, fx.VM_EVENT_GONE, "unavailable", "unknown", None, False),
        ("event not started, downgraded to a warning", 0,
         f"{fx.VM_WARN_SCHEDULED}\n{NO_FORMATS}", "unavailable", "unknown", None, False),
        ("429 on the caption list, formats came back", 0, fx.VM_WARN_LIST_429,
         "rate_limit", "video_api", 429, False),
        ("500 on the caption list, formats came back", 0,
         "WARNING: [vimeo] 5: Unable to download android API JSON: HTTP Error 500: x",
         "error", "subtitle_list", 500, False),
        ("manifests refused: the caption list was read", 0,
         f"{fx.VM_WARN_MANIFESTS}\n{NO_FORMATS}", "missing", "subtitle_list", None, False),
        ("original-file lookup refused: not about captions", 0,
         fx.VM_WARN_LIST_429.replace("android", "web"), "missing", "subtitle_list", None, False),
        ("no formats, reason not in our lists", 0,
         f"WARNING: [vimeo] 5: Some brand new reason\n{NO_FORMATS}",
         "error", "unknown", None, False),
        ("no formats, only the impersonation notice", 0,
         f"{fx.VM_WARN_IMPERSONATION}\n{NO_FORMATS}", "missing", "subtitle_list", None, False),
        ("DNS", 1, fx.ERR_DNS.replace("youtube", "vimeo"), "network", "webpage", None, False),
    )

    def test_table(self) -> None:
        for name, rc, err, outcome, stage, status, sign_in in self.CASES:
            with self.subTest(name):
                a = yt._analyse_ytdlp_output(rc, NO_SUBS, err, source=vm.VIMEO)
                self.assertEqual(
                    (a.outcome, a.stage, a.http_status, a.sign_in_required),
                    (outcome, stage, status, sign_in),
                )

    def test_vimeo_wording_does_not_leak_into_youtube(self) -> None:
        for err in (fx.VM_PASSWORD, fx.VM_TLS, fx.VM_404):
            with self.subTest(err[:60]):
                self.assertEqual(yt._analyse_ytdlp_output(1, "", err).outcome, "error")

    def test_impersonation_notice_is_dropped_manifest_refusal_is_kept(self) -> None:
        a = yt._analyse_ytdlp_output(
            0, NO_SUBS, f"{fx.VM_WARN_IMPERSONATION}\n{fx.VM_WARN_MANIFESTS}",
            source=vm.VIMEO,
        )
        self.assertEqual(len(a.warnings), 3)
        self.assertNotIn("impersonation", " ".join(a.warnings))


class TestFailureModes(_VimeoCase):
    """Which exception, how many yt-dlp calls, which ``details.reason``."""

    def test_refusal_is_not_called_a_missing_track(self) -> None:
        e = self._fails(SourceAuthError, {"rc": 1, "err": fx.VM_401})
        self.assertEqual(e.details["reason"], "auth")
        self.assertEqual([a["http_status"] for a in e.details["attempts"]], [401, 401])
        self.assertIn("HTTP 401 at webpage", str(e))
        self.assertNotIn("No caption track", str(e))
        self.assertNotIn("--cookies", e.remediation)

    def test_refusal_without_a_status_quotes_yt_dlp(self) -> None:
        e = self._fails(SourceAuthError, {"rc": 1, "err": fx.VM_TLS})
        self.assertIn("TLS fingerprint", str(e))
        self.assertIn("http://", e.remediation)

    def test_login_message_stops_the_ladder_and_names_the_player_url(self) -> None:
        e = self._fails(
            SourceAuthError, {"rc": 1, "err": fx.VM_LOGIN}, url="https://vimeo.com/event/5"
        )
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(e.details["reason"], "sign_in_required")
        self.assertIn("player.vimeo.com/video/", e.remediation)
        self.assertIn("--cookies-file", e.remediation)
        # yt-dlp says it for public videos too: do not blame the video.
        self.assertNotIn("Vimeo requires", str(e))

    def test_video_password(self) -> None:
        for kwargs in ({}, {"description_only": True}):
            with self.subTest(kwargs):
                e = self._fails(SourceAuthError, {"rc": 1, "err": fx.VM_PASSWORD}, **kwargs)
                self.assertEqual(len(self.fake.calls), 1)
                self.assertEqual(e.details["reason"], "password_required")
                self.assertNotIn("--cookies", e.remediation)

    def test_unavailable_stops_the_ladder(self) -> None:
        for err in (fx.VM_404, fx.VM_EMBED_ONLY):
            with self.subTest(err[:60]):
                e = self._fails(TranscriptFetchError, {"rc": 1, "err": err})
                self.assertEqual(len(self.fake.calls), 1)
                self.assertEqual(e.details["reason"], "unavailable")

    def test_429_stops_the_ladder(self) -> None:
        e = self._fails(SourceRateLimitError, {"rc": 1, "err": fx.ERR_429})
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(e.details["not_tried"], ["auto:en-x-autogen"])

    def test_dns_is_retried_once(self) -> None:
        e = self._fails(TranscriptFetchError, {"rc": 1, "err": fx.ERR_DNS})
        self.assertEqual((len(self.fake.calls), self.sleeps), (2, 1))
        self.assertEqual(e.details["reason"], "network")

    def test_timeout(self) -> None:
        e = self._fails(
            TranscriptFetchError, {"raises": subprocess.TimeoutExpired("yt-dlp", 1)}
        )
        self.assertEqual(e.details["reason"], "timeout")

    def test_tracks_really_absent(self) -> None:
        e = self._fails(TranscriptFetchError, {"out": NO_SUBS})
        self.assertEqual(e.details["reason"], "no_track")

    def test_refused_manifests_do_not_hide_an_absent_track(self) -> None:
        step = {"out": NO_SUBS, "err": f"{fx.VM_WARN_MANIFESTS}\n{NO_FORMATS}"}
        e = self._fails(TranscriptFetchError, step)
        self.assertEqual(e.details["reason"], "no_track")
        self.assertIn("HTTP 403", str(e))

    def test_refused_manifests_next_to_a_track_are_success(self) -> None:
        stat = self._run({"vtt": VTT_TEXT, "err": f"{fx.VM_WARN_MANIFESTS}\n{NO_FORMATS}"})
        self.assertEqual((stat.source, stat.char_count), ("vimeo", 7))
        self.assertIn("HTTP Error 403", stat.notes[0])

    def test_empty_tracks_keep_the_previous_output(self) -> None:
        e = self._fails(TranscriptFetchError, {"vtt": VTT_EMPTY}, previous="earlier run")
        self.assertEqual(e.details["reason"], "empty_track")
        self.assertEqual(self.files, {"out.txt": "earlier run"})

    def test_rejected_empty_file_is_not_found_again(self) -> None:
        e = self._fails(TranscriptFetchError, {"vtt": VTT_EMPTY}, {"out": NO_SUBS})
        self.assertEqual(
            [a["outcome"] for a in e.details["attempts"]], ["empty", "missing"]
        )

    def test_empty_manual_track_does_not_hide_the_auto_one(self) -> None:
        stat = self._run({"vtt": VTT_EMPTY}, {"vtt": VTT_TEXT})
        self.assertEqual(
            (stat.chosen_track_kind, stat.chosen_track_lang), ("auto", "en-x-autogen")
        )
        # The YouTube-only flag for machine translations stays off.
        self.assertIsNone(stat.quality_flag)
        self.assertEqual(self.files["out.txt"], "Пример.")


class TestDebugOutput(_VimeoCase):
    def test_debug_prints_one_line_per_attempt(self) -> None:
        self._run({"out": NO_SUBS}, {"vtt": VTT_TEXT}, debug=True)
        text = self.stderr.getvalue()
        self.assertIn("vimeo: attempt 1 (ladder of 2) manual:en -> missing", text)
        self.assertIn("auto:en-x-autogen -> ok", text)
        self.assertIn("vimeo: proxy map", text)
        self.assertNotIn("youtube", text)

    def test_silent_without_debug(self) -> None:
        self._run({"vtt": VTT_TEXT})
        self.assertEqual(self.stderr.getvalue(), "")


class TestDescriptionPath(_VimeoCase):
    """Vimeo adapter writes a .description.md via the same _description writer."""

    INFO = {
        "id": "5",
        "title": "Sample Vimeo Title",
        "description": "Vimeo description body.",
        "uploader": "Sample Channel",
        "upload_date": "20250101",
        "duration": 600,
    }

    def test_description_only_returns_stat_without_transcript(self) -> None:
        stat = self._run({"info": self.INFO}, description_only=True)
        self.assertEqual(stat.title, "Sample Vimeo Title")
        self.assertEqual(stat.duration_sec, 600)
        self.assertEqual(stat.upload_date, "2025-01-01")
        self.assertEqual(stat.char_count, 0)
        self.assertEqual(stat.source, "vimeo")
        self.assertNotIn("out.txt", self.files, "description_only must not write .txt")
        md = self.files[Path(stat.description_path).name]
        self.assertIn("source: vimeo", md)
        self.assertIn("Vimeo description body.", md)
        self.assertIn("no description text", stat.notes[-1])

    def test_vimeo_page_read_with_cookies_has_no_player_note(self) -> None:
        stat = self._run(
            {"info": self.INFO}, description_only=True,
            url="https://vimeo.com/5", cookies_file=Path("c.txt"),
        )
        self.assertNotIn("player page", " ".join(stat.notes))

    def test_refused_metadata_names_the_request(self) -> None:
        e = self._fails(SourceAuthError, {"rc": 1, "err": fx.VM_401}, description_only=True)
        self.assertEqual(e.details["request"], "metadata")
        self.assertEqual(e.details["attempts"][0]["http_status"], 401)

    def test_stub_metadata_of_an_event_that_has_not_started(self) -> None:
        step = {
            "info": {"id": "5", "title": "vimeo-event video #5"},
            "err": f"{fx.VM_WARN_SCHEDULED}\n{NO_FORMATS}",
        }
        e = self._fails(TranscriptFetchError, step, description_only=True)
        self.assertEqual(e.details["reason"], "unavailable")


if __name__ == "__main__":
    unittest.main()
