"""R11.4: anonymize_vsdx.py --verify and --scan, on synthetic originals only.

The original built here carries a name with «ё» (its NFC and NFD spellings differ), a line of two
characters (the whole-line rule) and a line with «&» (XML and JSON spell it differently). Each
appears twice, so a copy can keep one occurrence while the other is replaced.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path

from . import _builder as b
from ._common import SCRIPTS, TempDirCase, env_ascii

import anonymize_vsdx as a  # noqa: E402  (SCRIPTS is on sys.path through _common)

ANONYMIZE = SCRIPTS / "anonymize_vsdx.py"
NAME = "Пётр Ёлкин"
SHORT = "HR"
AMP = "R&D отдел"
ORIGINAL = "Схема отдела"


def run(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(env or os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(ANONYMIZE), *args], capture_output=True,
                          env=env, timeout=300)


class Anonymizer(TempDirCase):
    def original(self) -> Path:
        folder = self.tmp / "orig"
        folder.mkdir()
        shapes = [b.shape(i, x=1.0 + i, text=t) for i, t in
                  enumerate((NAME, SHORT, AMP, NAME, SHORT, AMP), start=1)]
        b.build(folder / f"{ORIGINAL}.vsdx", [b.Page("Page-1", shapes)])  # a default name stays
        return folder

    def test_help_under_ascii_locale(self):
        proc = run("--help", env=env_ascii())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b"--scan", proc.stdout)

    def test_verify_reports_a_kept_occurrence_by_both_rules(self):
        """A line of 3+ characters anywhere in a value; a shorter one as a whole line."""
        src = self.original() / f"{ORIGINAL}.vsdx"
        dst = self.tmp / "copy.vsdx"
        mapping = a.anonymize(src, dst).map
        problems, pairs, _residue, replaced = a.verify(src, dst)
        self.assertEqual((problems, pairs), ([], 3))
        self.assertEqual(replaced, {NAME, SHORT, AMP})
        page = "visio/pages/page1.xml"
        with zipfile.ZipFile(dst) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        text = parts[page].decode("utf-8")
        for secret, kept in ((SHORT, SHORT), (NAME, f"Привет, {NAME}!")):
            with self.subTest(secret=secret):
                at = text.rindex(mapping[secret])
                planted = text[:at] + kept + text[at + len(mapping[secret]):]
                leaky = self.tmp / "leaky.vsdx"
                with zipfile.ZipFile(leaky, "w") as z:
                    for n, data in parts.items():
                        z.writestr(n, planted.encode("utf-8") if n == page else data)
                leaks = [p for p in a.verify(src, leaky)[0] if p.startswith("LEAK")]
                # F10: a problem names the kind, the length and the fingerprint, never the line
                self.assertEqual(leaks, [f"LEAK: shape text, {len(secret)} chars, sha256 "
                                         f"{a.fingerprint(secret)}, still in {page}"])

    def test_short_rule_needs_a_whole_line(self):
        """R11.4, on the search that --verify and --scan run."""
        needles = a.Needles()
        needles.add(SHORT, "short")
        needles.add("Ёлк", "long")
        self.assertEqual(set(needles.search(f"x\n {SHORT} \ny")), {"short"})
        self.assertEqual(needles.search("HRM and HR-team"), {})
        self.assertEqual(set(needles.search("x Ёлкин y")), {"long"})

    def test_spellings(self):
        forms = a.spellings(AMP)
        self.assertIn("R&amp;D отдел", forms)
        self.assertIn(json.dumps(AMP)[1:-1], forms)
        self.assertIn(unicodedata.normalize("NFD", NAME), a.spellings(NAME))

    def targets(self) -> Path:
        t = self.tmp / "targets"
        (t / "zip").mkdir(parents=True)
        (t / "notes.md").write_text(f"Встреча: {unicodedata.normalize('NFD', NAME)}.\n",
                                    encoding="utf-8")
        (t / "escaped.txt").write_text(json.dumps({"k": AMP}), encoding="utf-8")
        (t / "markup.html").write_text("<p>R&amp;D отдел</p>", encoding="utf-8")
        (t / "short.xml").write_text(f'<a v="{SHORT}"/>', encoding="utf-8")
        (t / "no-short.xml").write_text('<a v="HRM and HR-team"/>', encoding="utf-8")
        (t / f"{ORIGINAL} - copy.txt").write_text("nothing inside", encoding="utf-8")
        with zipfile.ZipFile(t / "zip" / "pack.zip", "w") as z:
            z.writestr("inner/part.xml", f"<a>{NAME}</a>")
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "secret.md").write_text(NAME, encoding="utf-8")
        (t / "link").symlink_to(outside, target_is_directory=True)
        (t / "file-link").symlink_to(outside / "secret.md")
        return t

    def test_scan_finds_each_spelling_and_prints_no_string(self):
        orig, targets = self.original(), self.targets()
        proc = run("--scan", str(orig), str(targets))
        out = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 1, out + proc.stderr.decode("utf-8"))
        hits = {line.strip().split(": original", 1)[0].replace(str(targets) + os.sep, "")
                for line in out.splitlines()[1:]}
        # The ZIP is stored, not deflated: its own bytes hold the part's text as well.
        self.assertEqual(hits, {"notes.md", "escaped.txt", "markup.html", "short.xml",
                                "<original 1 name> - copy.txt", f"zip{os.sep}pack.zip",
                                f"zip{os.sep}pack.zip:inner/part.xml"})
        for secret in (NAME, unicodedata.normalize("NFD", NAME), AMP, ORIGINAL):
            self.assertNotIn(secret, out)
        self.assertIn("file name in a path", out)

    def test_known_strings_are_counted_not_reported(self):
        orig, targets = self.original(), self.targets()
        known = self.tmp / "known.txt"
        known.write_text(f"# reviewed\n{a.fingerprint(SHORT)}  a two-letter department code\n"
                         "0123456789ab  matches nothing\n", encoding="utf-8")
        out = run("--scan", str(orig), str(targets / "short.xml"), "--known", str(known))
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn(b"0 hit(s); 1 known string(s) matched 1 time(s); 1 known entr(ies) "
                      b"matched nothing", out.stdout)

    def test_scan_error_names_no_file(self):
        proc = run("--scan", str(self.tmp / ORIGINAL), str(self.tmp))
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn(ORIGINAL, proc.stderr.decode("utf-8"))
        self.assertIn(b"FileNotFoundError", proc.stderr)

    def test_usage_errors_exit_2(self):
        for args in (["--scan", "dir"], ["only-one"], ["a", "b", "--known", "k"]):
            with self.subTest(args=args):
                self.assertEqual(run(*args).returncode, 2)


if __name__ == "__main__":
    import unittest
    unittest.main()
