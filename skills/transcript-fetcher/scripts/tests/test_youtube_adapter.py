"""Adapter-level tests for the YouTube source.

By default these tests are OFFLINE and never call yt-dlp over the
network. They cover:

- Video-id extraction across URL forms.
- The ``_build_ladder`` helper used by the CLI.
- The ``TranscriptStat.to_dict`` serialisation contract.
- ``_find_new_vtt`` ignores stale files (snapshot behaviour).
- ``fetch_youtube_transcript`` materialises the fallback ladder so a
  generator can be passed safely.
- yt-dlp argv contains a ``--`` separator before the URL and
  ``--ignore-no-formats-error``.
- Attempt classification from full yt-dlp output (exit 0 with a 403
  warning included), the ladder's choice of final error, the single
  network retry, empty tracks, and redaction of diagnostics
  (TF-YT-1, docs/issues/tf-yt-1-youtube-failure-cause-lost.md).

yt-dlp is replaced at ``yt.run_in_process_group`` — the one door every
call goes through — so no test here can reach the network.

An optional end-to-end test that DOES call yt-dlp is gated behind the
environment variable ``TRANSCRIPT_FETCHER_E2E=1``.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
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

from sources import youtube as yt  # noqa: E402
from sources.youtube import (  # noqa: E402
    DEFAULT_FALLBACK_RU,
    TranscriptFetchError,
    TranscriptStat,
    extract_video_id,
    fetch_youtube_transcript,
    write_stat_sidecar,
)
from fetch import _build_ladder  # noqa: E402
from sources._stat import SourceAuthError, SourceRateLimitError  # noqa: E402
from _fake_ytdlp import (  # noqa: E402
    ERR_403,
    ERR_429,
    ERR_DNS,
    ERR_FORMAT,
    NO_SUBS,
    VTT_EMPTY,
    VTT_TEXT,
    WARN_403,
    WARN_FORMAT,
    WARN_IMAGES,
    fake_ytdlp,
)


class TestVideoIdExtraction(unittest.TestCase):
    def test_short_form(self) -> None:
        self.assertEqual(
            extract_video_id("https://youtu.be/NSVTpCfBMK8"),
            "NSVTpCfBMK8",
        )

    def test_watch_form(self) -> None:
        self.assertEqual(
            extract_video_id("https://www.youtube.com/watch?v=NSVTpCfBMK8&t=42"),
            "NSVTpCfBMK8",
        )

    def test_shorts_form(self) -> None:
        self.assertEqual(
            extract_video_id("https://youtube.com/shorts/NSVTpCfBMK8"),
            "NSVTpCfBMK8",
        )

    def test_embed_form(self) -> None:
        self.assertEqual(
            extract_video_id("https://www.youtube.com/embed/NSVTpCfBMK8"),
            "NSVTpCfBMK8",
        )

    def test_unknown_returns_none(self) -> None:
        self.assertIsNone(extract_video_id("https://example.com/video/abc"))


class TestLadderBuilder(unittest.TestCase):
    def test_default_ru_ladder(self) -> None:
        self.assertEqual(_build_ladder("manual", "ru"), DEFAULT_FALLBACK_RU)

    def test_auto_first_for_ru(self) -> None:
        ladder = _build_ladder("auto", "ru")
        self.assertEqual(ladder[0], ("auto", "ru-orig"))
        self.assertEqual(ladder[-1], ("auto", "en"))

    def test_non_ru_lang_skips_lang_orig(self) -> None:
        ladder = _build_ladder("manual", "es")
        kinds_langs = list(ladder)
        self.assertNotIn(("auto", "es-orig"), kinds_langs)
        self.assertIn(("manual", "es"), kinds_langs)
        self.assertIn(("auto", "es"), kinds_langs)
        self.assertIn(("auto", "en"), kinds_langs)

    def test_english_fallback_is_not_repeated_for_lang_en(self) -> None:
        self.assertEqual(
            _build_ladder("manual", "en"), (("manual", "en"), ("auto", "en"))
        )
        self.assertEqual(
            _build_ladder("auto", "en"), (("auto", "en"), ("manual", "en"))
        )


class TestStatSerialisation(unittest.TestCase):
    def test_to_dict_round_trip(self) -> None:
        stat = TranscriptStat(
            source="youtube",
            url="https://youtu.be/abc",
            video_id="abc",
            output_path="/tmp/out.txt",
            chosen_track_kind="auto",
            chosen_track_lang="ru-orig",
            char_count=12345,
            speaker_turn_count=4,
            quality_flag=None,
            notes=["got auto:ru-orig -> abc.ru-orig.vtt"],
        )
        d = stat.to_dict()
        again = json.loads(json.dumps(d, ensure_ascii=False))
        self.assertEqual(again["source"], "youtube")
        self.assertEqual(again["chosen_track_lang"], "ru-orig")
        self.assertEqual(again["speaker_turn_count"], 4)
        self.assertIsNone(again["quality_flag"])

    def test_write_stat_sidecar(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            plain = Path(td) / "out.txt"
            plain.write_text("hello", encoding="utf-8")
            stat = TranscriptStat(
                source="youtube",
                url="https://youtu.be/abc",
                video_id="abc",
                output_path=str(plain),
                chosen_track_kind="manual",
                chosen_track_lang="ru",
                char_count=5,
                speaker_turn_count=0,
            )
            sidecar = write_stat_sidecar(stat, plain)
            self.assertTrue(sidecar.exists())
            payload = json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertEqual(payload["video_id"], "abc")


class TestFindNewVtt(unittest.TestCase):
    """Snapshot behaviour: pre-existing VTTs are NOT returned."""

    def test_returns_only_files_not_in_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            workdir = Path(td)
            stale = workdir / "stale.ru.vtt"
            stale.write_text("WEBVTT\n", encoding="utf-8")
            snapshot = {p.resolve() for p in workdir.glob("*.vtt")}
            self.assertIn(stale.resolve(), snapshot)
            # No new file yet -> None
            self.assertIsNone(yt._find_new_vtt(workdir, "ru", snapshot))
            # Add a "new" file matching the lang.
            fresh = workdir / "fresh.ru.vtt"
            fresh.write_text("WEBVTT\n", encoding="utf-8")
            found = yt._find_new_vtt(workdir, "ru", snapshot)
            self.assertEqual(found, fresh)
            self.assertNotEqual(found, stale)

    def test_ignores_other_languages(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            workdir = Path(td)
            (workdir / "abc.en.vtt").write_text("WEBVTT\n", encoding="utf-8")
            snapshot = set()
            self.assertIsNone(yt._find_new_vtt(workdir, "ru", snapshot))


class TestLadderMaterialisation(unittest.TestCase):
    """Generators passed as fallback_ladder must work and be re-iterable
    for the error path."""

    def test_generator_ladder_failure_message_lists_what_was_tried(self) -> None:
        # Build a generator (single-use iterator). The function must
        # materialise it so the error path can list what was attempted.
        def gen():
            yield ("manual", "ru")
            yield ("auto", "ru")

        fake = fake_ytdlp({"out": NO_SUBS})
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.txt"
            with mock.patch.object(yt, "run_in_process_group", side_effect=fake):
                with self.assertRaises(TranscriptFetchError) as ctx:
                    fetch_youtube_transcript(
                        "https://youtu.be/abc",
                        out,
                        fallback_ladder=gen(),
                        workdir=Path(td) / "workdir",
                    )
                msg = str(ctx.exception)
                self.assertIn("manual:ru", msg)
                self.assertIn("auto:ru", msg)
            self.assertEqual(len(fake.calls), 2)


class TestSubprocessArgvShape(unittest.TestCase):
    """Verify the subprocess argv shape — `--` before URL, expected flags."""

    def test_argv_includes_double_dash_before_url(self) -> None:
        captured: dict = {}

        def fake_run(args, **kwargs):
            captured["args"] = args
            # Pretend yt-dlp succeeded but produced no file.
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as td:
            workdir = Path(td)
            with mock.patch.object(yt, "run_in_process_group",
                                   side_effect=fake_run):
                yt._try_download_subtitle(
                    url="https://youtu.be/abc",
                    lang="ru",
                    kind="auto",
                    workdir=workdir,
                    pre_existing=set(),
                    yt_dlp_bin=None,
                    timeout_sec=30,
                )
        args = captured["args"]
        # `--` must come immediately before the URL (the last element).
        self.assertEqual(args[-1], "https://youtu.be/abc")
        self.assertEqual(args[-2], "--")
        self.assertIn("--write-auto-subs", args)
        self.assertIn("--skip-download", args)
        self.assertIn("--ignore-no-formats-error", args)


class TestRateLimitSurfacedInNote(unittest.TestCase):
    """When yt-dlp returns rc!=0 with a rate-limit phrase, the note
    must reflect that — not silently say 'no subtitle returned'."""

    def test_rate_limit_recorded_in_note(self) -> None:
        def fake_run(args, **kwargs):
            return mock.Mock(
                returncode=1,
                stdout="",
                stderr="ERROR: HTTP Error 429: Too Many Requests",
            )

        with tempfile.TemporaryDirectory() as td:
            workdir = Path(td)
            with mock.patch.object(yt, "run_in_process_group",
                                   side_effect=fake_run):
                ok, vtt, note = yt._try_download_subtitle(
                    url="https://youtu.be/abc",
                    lang="ru",
                    kind="auto",
                    workdir=workdir,
                    pre_existing=set(),
                    yt_dlp_bin=None,
                    timeout_sec=30,
                )
        self.assertFalse(ok)
        self.assertIsNone(vtt)
        self.assertIn("rate-limit", note)
        self.assertIn("429", note)
        self.assertNotEqual(note, "no subtitle returned for auto:ru")


class TestDescriptionMetadata(unittest.TestCase):
    """The --with-description path enriches the stat and writes a sidecar."""

    def test_description_only_writes_sidecar_and_zeros_transcript(self) -> None:
        info = json.loads(
            (_HERE / "fixtures" / "youtube_info_sample.json").read_text(
                encoding="utf-8"
            )
        )
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.txt"
            workdir = Path(td) / "wd"
            workdir.mkdir()
            ok = yt.YtDlpAttempt(
                request="metadata", kind=None, lang=None, outcome="ok",
                stage="metadata",
            )
            with mock.patch.object(
                yt, "_fetch_video_info_attempt", return_value=(info, ok)
            ):
                stat = fetch_youtube_transcript(
                    "https://youtu.be/NSVTpCfBMK8",
                    out,
                    workdir=workdir,
                    with_description=True,
                    description_only=True,
                )
            self.assertEqual(stat.char_count, 0)
            self.assertEqual(stat.title, "Sample Lecture for Test Fixture")
            self.assertEqual(stat.uploader, "Sample Channel")
            self.assertEqual(stat.upload_date, "2025-01-14")
            self.assertEqual(stat.duration_sec, 3120)
            self.assertTrue(stat.description_path)
            self.assertFalse(out.exists())
            md = Path(stat.description_path).read_text(encoding="utf-8")
            self.assertIn("source: youtube", md)
            self.assertIn("# Sample Lecture for Test Fixture", md)
            self.assertIn("A short description.", md)


class TestNoFormatsFlag(unittest.TestCase):
    def test_metadata_call_has_the_flag(self) -> None:
        fake = fake_ytdlp({"info": {"title": "T"}})
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(yt, "run_in_process_group", side_effect=fake):
                fetch_youtube_transcript(
                    "https://youtu.be/abc", Path(td) / "o.txt",
                    with_description=True, description_only=True,
                )
        self.assertIn("--ignore-no-formats-error", fake.calls[0])


class TestAttemptClassification(unittest.TestCase):
    """``_analyse_ytdlp_output``: what one yt-dlp call means."""

    CASES = (
        # name, rc, stdout, stderr, outcome, stage, http_status
        ("403 warning, no data, exit 0", 0, NO_SUBS,
         "\n".join((WARN_403, WARN_IMAGES, WARN_FORMAT)),
         "auth", "player_api", 403),
        ("403 warning, format error, exit 1", 1, "",
         "\n".join((WARN_403, WARN_IMAGES, ERR_FORMAT)),
         "auth", "player_api", 403),
        ("403 warning but formats came back: the list was checked", 0, NO_SUBS,
         WARN_403, "missing", "subtitle_list", None),
        ("403 error on the API page", 1, "", ERR_403, "auth", "player_api", 403),
        ("401 error on the webpage", 1, "",
         "ERROR: [youtube] a: Unable to download webpage: HTTP Error 401: Unauthorized",
         "auth", "webpage", 401),
        ("429 on the subtitle file", 1, "", ERR_429,
         "rate_limit", "subtitle_download", 429),
        # --ignore-no-formats-error turns these playability errors into
        # warnings with exit 0 — they must not read as "no subtitles".
        ("bot check downgraded to a warning", 0, NO_SUBS,
         "WARNING: [youtube] a: Sign in to confirm you're not a bot. Use "
         "--cookies-from-browser\n" + WARN_FORMAT,
         "rate_limit", "unknown", None),
        ("session rate limit", 0, NO_SUBS,
         "WARNING: [youtube] a: Video unavailable. This content isn't available, "
         "try again later. The current session has been rate-limited by YouTube\n"
         + WARN_FORMAT, "rate_limit", "unknown", None),
        ("video unavailable", 1, "", "ERROR: [youtube] a: Video unavailable",
         "unavailable", "unknown", None),
        ("age gate needs sign-in", 1, "",
         "ERROR: [youtube] a: Sign in to confirm your age. This video may be "
         "inappropriate", "auth", "unknown", None),
        ("private video needs sign-in", 1, "",
         "ERROR: [youtube] a: Private video. Sign in if you've been granted access",
         "auth", "unknown", None),
        # YouTube writes the apostrophe as U+2019; yt-dlp passes it through.
        ("bot check with a typographic apostrophe", 0, NO_SUBS,
         "WARNING: [youtube] a: Sign in to confirm you\u2019re not a bot.\n" + WARN_FORMAT,
         "rate_limit", "unknown", None),
        ("session limit with a typographic apostrophe", 0, NO_SUBS,
         "WARNING: [youtube] a: This content isn\u2019t available, try again later.\n"
         + WARN_FORMAT, "rate_limit", "unknown", None),
        ("login message outranks another client's bare 403", 0, NO_SUBS,
         "\n".join((WARN_403, "WARNING: [youtube] a: Sign in to confirm your age",
                    WARN_FORMAT)), "auth", "unknown", None),
        ("'unavailable' outranks another client's bare 403", 0, NO_SUBS,
         "\n".join((WARN_403, "WARNING: [youtube] a: Video unavailable", WARN_FORMAT)),
         "unavailable", "unknown", None),
        ("scheduled stream", 0, NO_SUBS,
         "WARNING: [youtube] a: This live event will begin in 3 hours\n" + WARN_FORMAT,
         "unavailable", "unknown", None),
        ("no formats, reason not in our lists", 0, NO_SUBS,
         "WARNING: [youtube] a: Some brand new reason\n" + WARN_FORMAT,
         "error", "unknown", None),
        ("no formats, only an advisory about formats", 0, NO_SUBS,
         "WARNING: [youtube] No supported JavaScript runtime could be found.\n"
         + WARN_FORMAT, "missing", "subtitle_list", None),
        ("yt-dlp dropped caption tracks", 0, NO_SUBS,
         "WARNING: [youtube] a: There are missing subtitles languages because a PO "
         "token was not provided. Automatic captions for 157 languages are missing.",
         "withheld", "subtitle_list", None),
        ("DNS", 1, "", ERR_DNS, "network", "webpage", None),
        ("refused connection", 1, "",
         "ERROR: [youtube] a: Unable to download API page: [Errno 61] Connection refused",
         "network", "player_api", None),
        ("socket read timeout", 1, "",
         "ERROR: [youtube] a: Unable to download webpage: The read operation timed out",
         "timeout", "webpage", None),
        ("format error without a refusal", 1, "",
         "ERROR: [youtube] a: No video formats found!", "error",
         "format_selection", None),
        ("unrecognised error", 1, "", "ERROR: something new", "error", "unknown", None),
        ("exit 1 with no output", 1, "", "", "error", "unknown", None),
        ("language really absent", 0, NO_SUBS, "", "missing", "subtitle_list", None),
    )

    def test_table(self) -> None:
        for name, rc, out, err, outcome, stage, status in self.CASES:
            with self.subTest(name):
                a = yt._analyse_ytdlp_output(rc, out, err)
                self.assertEqual(a.outcome, outcome)
                self.assertEqual(a.stage, stage)
                self.assertEqual(a.http_status, status)

    def test_non_decisive_403_warning_is_kept(self) -> None:
        a = yt._analyse_ytdlp_output(0, NO_SUBS, WARN_403)
        self.assertTrue(any("403" in w for w in a.warnings), a.warnings)

    def test_advisory_warnings_are_dropped(self) -> None:
        a = yt._analyse_ytdlp_output(
            0, NO_SUBS, "WARNING: ffmpeg not found. The downloaded format may not be the best"
        )
        self.assertEqual(a.warnings, [])


class TestLadderFailureModes(unittest.TestCase):
    """End of the ladder: which exception, how many calls, which details."""

    def _run(self, *steps, **kwargs):
        fake = fake_ytdlp(*steps)
        self.fake = fake
        with tempfile.TemporaryDirectory() as td:
            self.out = Path(td) / "out.txt"
            if "previous" in kwargs:
                self.out.write_text(kwargs.pop("previous"), encoding="utf-8")
            with mock.patch.object(yt, "run_in_process_group", side_effect=fake), \
                 mock.patch.object(yt.time, "sleep") as sleep:
                try:
                    return fetch_youtube_transcript(
                        "https://youtu.be/NSVTpCfBMK8", self.out, **kwargs
                    )
                finally:
                    self.sleeps = [c.args[0] for c in sleep.call_args_list]
                    self.out_text = (
                        self.out.read_text(encoding="utf-8") if self.out.exists() else None
                    )

    def _fails(self, exc, *steps, **kwargs):
        with self.assertRaises(exc) as ctx:
            self._run(*steps, **kwargs)
        return ctx.exception

    def test_refused_everywhere_is_auth_with_all_attempts(self) -> None:
        refused = {"rc": 0, "out": NO_SUBS, "err": "\n".join((WARN_403, WARN_IMAGES))}
        e = self._fails(SourceAuthError, refused)
        self.assertEqual(len(self.fake.calls), 4)
        self.assertEqual(e.details["reason"], "auth")
        self.assertEqual([a["http_status"] for a in e.details["attempts"]], [403] * 4)
        self.assertEqual({a["stage"] for a in e.details["attempts"]}, {"player_api"})
        self.assertIn("HTTP 403 at player_api", str(e))
        # A bare 403 must not send the user to cookies or a proxy change.
        self.assertNotIn("--cookies", e.remediation)

    def test_refusal_then_success_on_a_later_track(self) -> None:
        stat = self._run({"rc": 1, "err": ERR_403}, {"vtt": VTT_TEXT})
        self.assertEqual(stat.chosen_track_lang, "ru-orig")
        self.assertIn("403", " ".join(stat.notes))

    def test_429_stops_the_ladder(self) -> None:
        e = self._fails(SourceRateLimitError, {"rc": 1, "err": ERR_429})
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(e.details["reason"], "rate_limit")
        self.assertEqual(e.details["not_tried"], ["auto:ru-orig", "auto:ru", "auto:en"])

    def test_dns_retries_once_then_stops(self) -> None:
        e = self._fails(TranscriptFetchError, {"rc": 1, "err": ERR_DNS})
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(self.sleeps, [yt.NETWORK_RETRY_PAUSE_SEC])
        self.assertEqual(e.details["reason"], "network")
        self.assertEqual([a["retry"] for a in e.details["attempts"]], [False, True])
        self.assertIn("Failed to resolve", str(e))
        self.assertIn("retry", e.remediation)

    def test_dns_recovers_on_the_retry(self) -> None:
        stat = self._run({"rc": 1, "err": ERR_DNS}, {"vtt": VTT_TEXT})
        self.assertEqual((stat.chosen_track_kind, stat.chosen_track_lang), ("manual", "ru"))
        self.assertEqual(len(self.fake.calls), 2)

    def test_timeouts_everywhere(self) -> None:
        e = self._fails(
            TranscriptFetchError,
            {"raises": subprocess.TimeoutExpired("yt-dlp", 1)}, timeout_sec=1,
        )
        self.assertEqual(len(self.fake.calls), 4)
        self.assertEqual(e.details["reason"], "timeout")
        self.assertIn("--timeout-sec", e.remediation)

    def test_timeout_then_track(self) -> None:
        stat = self._run(
            {"raises": subprocess.TimeoutExpired("yt-dlp", 1)}, {"vtt": VTT_TEXT},
            timeout_sec=1,
        )
        self.assertEqual(stat.chosen_track_lang, "ru-orig")

    def test_tracks_really_absent(self) -> None:
        e = self._fails(TranscriptFetchError, {"out": NO_SUBS})
        self.assertEqual(e.details["reason"], "no_track")
        self.assertEqual(len(e.details["attempts"]), 4)
        self.assertIsNone(e.remediation)

    def test_first_refusal_survives_later_absent_tracks(self) -> None:
        e = self._fails(
            TranscriptFetchError, {"rc": 1, "err": ERR_403}, {"out": NO_SUBS}
        )
        self.assertEqual(e.details["reason"], "no_track")
        self.assertIn("Not checked: manual:ru (auth, HTTP 403 at player_api)", str(e))
        self.assertEqual(e.details["attempts"][0]["http_status"], 403)

    def test_warning_next_to_a_valid_track_is_success(self) -> None:
        stat = self._run({"err": WARN_403, "vtt": VTT_TEXT})
        self.assertEqual(stat.char_count, 7)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertIn("HTTP Error 403", stat.notes[0])

    def test_empty_track_does_not_win(self) -> None:
        stat = self._run({"vtt": VTT_EMPTY}, {"vtt": VTT_TEXT})
        self.assertEqual(stat.chosen_track_lang, "ru-orig")
        self.assertEqual(self.out_text, "Пример.")

    def test_all_tracks_empty_keeps_the_previous_output(self) -> None:
        e = self._fails(TranscriptFetchError, {"vtt": VTT_EMPTY}, previous="earlier run")
        self.assertEqual(e.details["reason"], "empty_track")
        self.assertEqual(self.out_text, "earlier run")

    def test_empty_manual_track_does_not_hide_the_auto_one(self) -> None:
        # yt-dlp writes manual:en and auto:en to the same `<id>.en.vtt`.
        stat = self._run(
            {"vtt": VTT_EMPTY}, {"vtt": VTT_TEXT},
            fallback_ladder=(("manual", "en"), ("auto", "en")),
        )
        self.assertEqual((stat.chosen_track_kind, stat.chosen_track_lang), ("auto", "en"))

    def test_retry_that_reached_the_list_counts_as_checked(self) -> None:
        e = self._fails(
            TranscriptFetchError, {"rc": 1, "err": ERR_DNS}, {"out": NO_SUBS}
        )
        self.assertEqual(e.details["reason"], "no_track")
        self.assertNotIn("Not checked", str(e))

    def test_withheld_captions_are_not_called_absent(self) -> None:
        e = self._fails(TranscriptFetchError, {"out": NO_SUBS, "err": (
            "WARNING: [youtube] a: There are missing subtitles languages because "
            "a PO token was not provided."
        )})
        self.assertEqual(e.details["reason"], "withheld")
        self.assertNotIn("No caption track available", str(e))

    def test_unknown_reason_is_quoted(self) -> None:
        e = self._fails(TranscriptFetchError, {"rc": 1, "err": "ERROR: something new"})
        self.assertEqual(e.details["reason"], "unknown")
        self.assertIn("something new", str(e))

    def test_undecodable_track_moves_on(self) -> None:
        # One 0x98 byte: not UTF-8, not CP1251, not UTF-16.
        stat = self._run({"vtt": b"\x98"}, {"vtt": VTT_TEXT})
        self.assertEqual(stat.chosen_track_lang, "ru-orig")
        self.assertIn("subtitle_parse", stat.notes[0])

    def test_unavailable_stops_the_ladder(self) -> None:
        e = self._fails(
            TranscriptFetchError, {"rc": 1, "err": "ERROR: [youtube] a: Video unavailable"}
        )
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(e.details["reason"], "unavailable")

    def test_sign_in_requirement_points_at_cookies(self) -> None:
        e = self._fails(
            SourceAuthError,
            {"rc": 1, "err": "ERROR: [youtube] a: Sign in to confirm your age"},
        )
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(e.details["reason"], "sign_in_required")
        self.assertIn("--cookies-file", e.remediation)

    def test_missing_executable_stops_the_ladder(self) -> None:
        e = self._fails(TranscriptFetchError, {"raises": FileNotFoundError("yt-dlp")})
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(e.details["attempts"][0]["stage"], "process")

    def test_metadata_refusal_names_the_metadata_request(self) -> None:
        e = self._fails(
            SourceAuthError, {"rc": 1, "err": ERR_403},
            with_description=True, description_only=True,
        )
        self.assertEqual(e.details["request"], "metadata")
        self.assertEqual(e.details["attempts"][0]["http_status"], 403)
        self.assertIn("metadata", str(e))

    STUB = {"id": "abc", "title": "youtube video #abc", "description": None}

    def test_metadata_stub_of_a_refused_video_is_a_failure(self) -> None:
        # --ignore-no-formats-error: exit 0 and a stub info.json.
        for err, exc, reason in (
            (WARN_403, SourceAuthError, "auth"),
            ("WARNING: [youtube] a: Video unavailable", TranscriptFetchError, "unavailable"),
        ):
            with self.subTest(reason):
                e = self._fails(
                    exc, {"info": self.STUB, "err": err + "\n" + WARN_FORMAT},
                    with_description=True, description_only=True,
                )
                self.assertEqual(e.details["reason"], reason)

    def test_real_metadata_next_to_a_403_is_success(self) -> None:
        stat = self._run(
            {"info": {"title": "Real title"}, "err": WARN_403 + "\n" + WARN_FORMAT},
            with_description=True, description_only=True,
        )
        self.assertEqual(stat.title, "Real title")
        self.assertIn("403", " ".join(stat.notes))

    def test_metadata_network_failure_is_retried(self) -> None:
        stat = self._run(
            {"rc": 1, "err": ERR_DNS}, {"info": {"title": "T"}},
            with_description=True, description_only=True,
        )
        self.assertEqual(stat.title, "T")
        self.assertEqual(self.sleeps, [yt.NETWORK_RETRY_PAUSE_SEC])

    def test_transcript_survives_a_metadata_refusal(self) -> None:
        steps = [{"vtt": VTT_TEXT}, {"rc": 1, "err": ERR_403}]
        stat = self._run(*steps, with_description=True)
        self.assertEqual(stat.char_count, 7)
        self.assertIsNone(stat.description_path)
        self.assertIn("HTTP 403", " ".join(stat.notes))


class TestEnglishTranslationFlag(unittest.TestCase):
    """``english_auto_translation`` on ``auto:en``: speech or translation?"""

    EN = (("manual", "en"), ("auto", "en"))
    SPEECH = "https://www.youtube.com/api/timedtext?v=abc&kind=asr&lang=en&fmt=vtt"
    TRANSLATED = "https://www.youtube.com/api/timedtext?v=abc&kind=asr&lang=ru&fmt=vtt&tlang=en"

    def _flag(self, ladder, *urls, info=True, **kwargs):
        track = {"vtt": VTT_TEXT}
        if info:
            track["info"] = {"title": "T", "automatic_captions": {"en": [
                {"ext": ext, "url": u} for u in urls for ext in ("vtt", "json3")
            ]}}
        steps = [{"out": NO_SUBS}] * ladder.index(("auto", "en")) + [track]
        self.fake = fake_ytdlp(*steps)
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(yt, "run_in_process_group", side_effect=self.fake):
                return fetch_youtube_transcript(
                    "https://youtu.be/abc", Path(td) / "o.txt",
                    fallback_ladder=ladder, **kwargs,
                ).quality_flag

    def test_english_requested(self) -> None:
        for name, urls, flag in (
            ("English speech", (self.SPEECH,), None),
            ("a manifest track", ("https://manifest.googlevideo.com/api/x/en",), None),
            ("Russian speech, translated", (self.TRANSLATED,), "english_auto_translation"),
            # Both under one name (seen on a dubbed video): yt-dlp downloads
            # the last VTT entry.
            ("both, translation last", (self.SPEECH, self.TRANSLATED),
             "english_auto_translation"),
            ("both, speech last", (self.TRANSLATED, self.SPEECH), None),
            ("no evidence", (), "english_auto_translation"),
        ):
            for ladder in (self.EN, self.EN[::-1], (("manual", "en-US"), ("auto", "en"))):
                with self.subTest(name, ladder=ladder):
                    self.assertEqual(self._flag(ladder, *urls), flag)
            with self.subTest(name, with_description=True):
                self.assertEqual(self._flag(self.EN, *urls, with_description=True), flag)

    def test_unreadable_metadata_keeps_the_flag(self) -> None:
        self.assertEqual(self._flag(self.EN, info=False), "english_auto_translation")

    def test_other_requested_language_keeps_the_flag(self) -> None:
        self.assertEqual(
            self._flag(DEFAULT_FALLBACK_RU, self.SPEECH), "english_auto_translation"
        )

    def test_metadata_is_asked_for_only_where_it_decides(self) -> None:
        self._flag(self.EN, self.SPEECH)
        self.assertEqual(
            ["--write-info-json" in args for args in self.fake.calls], [False, True]
        )
        self._flag(DEFAULT_FALLBACK_RU, self.SPEECH)
        self.assertFalse(any("--write-info-json" in args for args in self.fake.calls))


class TestDebugOutput(unittest.TestCase):
    def _stderr(self, debug: bool) -> str:
        fake = fake_ytdlp({"out": NO_SUBS}, {"vtt": VTT_TEXT})
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(yt, "run_in_process_group", side_effect=fake), \
                 contextlib.redirect_stderr(err):
                fetch_youtube_transcript(
                    "https://youtu.be/abc", Path(td) / "o.txt", debug=debug
                )
        return err.getvalue()

    def test_debug_prints_one_line_per_attempt(self) -> None:
        text = self._stderr(debug=True)
        self.assertIn("manual:ru -> missing", text)
        self.assertIn("auto:ru-orig -> ok", text)
        self.assertIn("proxy map", text)

    def test_silent_without_debug(self) -> None:
        self.assertEqual(self._stderr(debug=False), "")


class TestRedaction(unittest.TestCase):
    """Diagnostics carry no signatures, proxy passwords, or cookies."""

    SECRETS = ("SIGNATURE1", "PATHSIG2", "proxypass", "SIDVALUE")

    def test_redact(self) -> None:
        line = (
            "ERROR: Max retries exceeded with url: "
            "https://rr1---sn-a.googlevideo.com/videoplayback/sig/PATHSIG2/x?sig=SIGNATURE1 "
            "via http://user:proxypass@127.0.0.1:1082 Cookie: SID=SIDVALUE"
        )
        text = yt._redact(line)
        for secret in self.SECRETS:
            self.assertNotIn(secret, text)
        self.assertIn("rr1---sn-a.googlevideo.com", text)
        self.assertIn("127.0.0.1:1082", text)

    def test_attempt_details_are_redacted(self) -> None:
        a = yt._analyse_ytdlp_output(
            1, "",
            "ERROR: Unable to download video subtitles for 'ru': HTTP Error 403: "
            "https://www.youtube.com/api/timedtext?v=abc&signature=SIGNATURE1\n"
            "WARNING: proxy http://user:proxypass@127.0.0.1:1082 connection reset",
        )
        dumped = json.dumps([a.detail, a.warnings])
        self.assertNotIn("SIGNATURE1", dumped)
        self.assertNotIn("proxypass", dumped)

    def test_credentials_in_odd_shapes(self) -> None:
        for text in (
            "http://user:pa(ss@h.example:1", "http://us'er:pa)ss@h.example:1",
            "proxy user:passw0rd@h.example:1 refused",
            "Max retries exceeded with url: /videoplayback?sig=passw0rd (Caused by x)",
        ):
            with self.subTest(text):
                shown = yt._redact(text)
                self.assertNotRegex(shown, r"pa\(ss|pa\)ss|passw0rd|us'er")
                self.assertNotIn("ss@", shown)

    def test_proxy_without_a_scheme_hides_credentials(self) -> None:
        for value in ("user:proxypass@127.0.0.1:1082", "http://user:proxy@pass@127.0.0.1:1082"):
            with self.subTest(value), mock.patch(
                "urllib.request.getproxies", return_value={"https": value}
            ):
                text = yt._proxy_summary()
                self.assertNotIn("pass", text)
                self.assertNotIn("user", text)
                self.assertIn("127.0.0.1:1082", text)

    def test_proxy_summary_hides_credentials(self) -> None:
        with mock.patch(
            "urllib.request.getproxies",
            return_value={"https": "http://user:proxypass@127.0.0.1:1082", "no": "localhost"},
        ):
            text = yt._proxy_summary()
        self.assertNotIn("proxypass", text)
        self.assertIn("127.0.0.1:1082", text)
        self.assertIn("localhost", text)


_HERE = Path(__file__).resolve().parent


@unittest.skipUnless(
    os.environ.get("TRANSCRIPT_FETCHER_E2E") == "1",
    "E2E network test disabled (set TRANSCRIPT_FETCHER_E2E=1 to enable)",
)
class TestYouTubeFetchE2E(unittest.TestCase):
    """Real-network smoke test. Disabled by default."""

    def test_fetch_real_video(self) -> None:
        from sources.youtube import fetch_youtube_transcript

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.txt"
            stat = fetch_youtube_transcript(
                "https://youtu.be/NSVTpCfBMK8",
                out,
            )
            self.assertGreater(stat.char_count, 1000)
            self.assertTrue(out.exists())
            self.assertGreater(out.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
