"""Regressions of the adversarial review of anonymize_vsdx.py (TASK 032 R11.4-R11.5).

Every original here is synthetic and built by ``_builder``. The planted strings are nonsense
words, so a test that finds one in the tool's output has found a leak, not a coincidence. Each
test names the finding it locks (F10-F40, S-25, PERF-20-PERF-28).
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import time
import tracemalloc
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from unittest import mock

from . import _builder as b
from ._common import SCRIPTS, TempDirCase, limit_s

import anonymize_vsdx as a  # noqa: E402  (SCRIPTS is on sys.path through _common)

ANONYMIZE = SCRIPTS / "anonymize_vsdx.py"
FIXTURE_TEXT = SCRIPTS / "vsdx2md" / "tests" / "test_fixture_text.py"
SECRET = "Ыкщзх Жвбюф 4471"
LATIN = "Qzxvw Plkjh 9931"
COMMENT = "Вжухт Цыфрк 8812"
LABEL = "Пырщь Юмень"
YO = "Ёжкин Щёлкъ"                    # «Ё» and «ё»: the NFC and NFD spellings differ
FILE_SECRET = "Хрюмз Тывщъ"
SECRETS = (SECRET, LATIN, COMMENT, LABEL, YO, FILE_SECRET)
NS_CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
NS_DC = "http://purl.org/dc/elements/1.1/"
REL_DOC = "http://schemas.microsoft.com/visio/2010/relationships/document"
REL_THUMB = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"


def run(*args, env: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(env or os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-I", str(ANONYMIZE), *map(str, args)],
                          capture_output=True, env=env, timeout=300)


def rich_files(page_name: str = "Page-1") -> dict:
    """A drawing whose secrets sit in the carriers the anonymizer replaces and reports."""
    shapes = [
        b.shape(1, text=SECRET, attrs={"Name": LATIN}, cells={"Comment": COMMENT},
                extra=b.props(("Owner", LABEL, SECRET)) + b.user(Note=f"{SECRET} заметка")),
        b.shape(2, x=3.0, text=f"{YO}\nДа"),
    ]
    files = b.parts([b.Page(page_name, shapes)])
    files["docProps/core.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties xmlns:cp="{NS_CP}" '
        f'xmlns:dc="{NS_DC}"><dc:title>{SECRET}</dc:title><dc:creator>{LABEL}</dc:creator>'
        "</cp:coreProperties>")
    return files


def rewrite(src: Path, dst: Path, part: str, change) -> Path:
    """A copy of the package ``src`` with ``part`` passed through ``change`` (str -> str)."""
    with zipfile.ZipFile(src) as z:
        files = {n: z.read(n) for n in z.namelist()}
    text = files[part].decode("utf-8")
    changed = change(text)
    assert changed != text, "the planted change did not apply"
    files[part] = changed.encode("utf-8")
    return b.write(dst, files)


def part_text(path: Path, part: str) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read(part).decode("utf-8")


class ScanInputs(TempDirCase):
    """F12, F13: an ORIG_DIR or PATH that yields nothing is an error, not «0 hit(s)»."""

    def original_dir(self) -> Path:
        orig = self.tmp / "orig"
        orig.mkdir()
        b.build(orig / "plan.vsdx", [b.Page("Page-1", [b.shape(1, text=SECRET)])])
        return orig

    def test_scan_refuses_an_orig_dir_without_originals(self):
        orig = self.tmp / "orig"
        orig.mkdir()
        (orig / "notes.txt").write_text("not a drawing", encoding="utf-8")
        target = self.tmp / "target.txt"
        target.write_text("plain words", encoding="utf-8")
        proc = run("--scan", orig, target)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertEqual(len(proc.stderr.splitlines()), 1, proc.stderr)
        self.assertIn(b"no Visio file", proc.stderr)

    def test_scan_walks_orig_dir_recursively(self):
        orig = self.tmp / "orig"
        (orig / "a" / "b").mkdir(parents=True)
        b.build(orig / "a" / "b" / "plan.vsdx", [b.Page("Page-1", [b.shape(1, text=SECRET)])])
        target = self.tmp / "notes.md"
        target.write_text(f"see {SECRET}\n", encoding="utf-8")
        proc = run("--scan", orig, target)
        out = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 1, out + proc.stderr.decode("utf-8"))
        self.assertTrue(out.startswith("scan: 1 originals"), out)
        self.assertIn("original 1, replaced line", out)

    def test_scan_refuses_paths_without_files(self):
        orig = self.original_dir()
        empty = self.tmp / "empty"
        (empty / ".git").mkdir(parents=True)
        (empty / ".git" / "HEAD").write_text(SECRET, encoding="utf-8")   # pruned: not a file
        proc = run("--scan", orig, empty)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(b"no file", proc.stderr)

    def test_scan_takes_the_names_of_binary_originals(self):
        """F13: a .vsd original adds its name; its content is not read."""
        orig = self.tmp / "orig"
        orig.mkdir()
        (orig / f"{FILE_SECRET}.vsd").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(64))
        target = self.tmp / "notes.md"
        target.write_text(f"draft of {FILE_SECRET}\n", encoding="utf-8")
        proc = run("--scan", orig, target)
        out = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 1, out + proc.stderr.decode("utf-8"))
        self.assertIn("original 1, file name", out)
        self.assertNotIn(FILE_SECRET, out)


class VerifyCopies(TempDirCase):
    """F15, F11, F33: --verify takes what must go from SRC alone."""

    def setUp(self) -> None:
        super().setUp()
        self.src = b.write(self.tmp / "orig.vsdx", rich_files())

    def anonymized(self):
        dst = self.tmp / "copy.vsdx"
        mapping = a.anonymize(self.src, dst).map
        self.assertEqual(a.verify(self.src, dst)[0], [])
        return dst, mapping

    def test_verify_refuses_the_same_file(self):
        self.assertEqual(a.verify(self.src, self.src)[0], ["SRC and DST are the same file"])
        link = self.tmp / "link.vsdx"
        os.link(self.src, link)
        self.assertTrue(a.verify(self.src, link)[0])
        self.assertEqual(run("--verify", self.src, self.src).returncode, 1)

    def test_verify_fails_a_copy_that_keeps_the_text(self):
        copy = self.tmp / "copy.vsdx"
        shutil.copyfile(self.src, copy)
        self.assertEqual(a.verify(self.src, copy)[0], ["DST is a byte copy of SRC"])
        self.assertEqual(run("--verify", self.src, copy).returncode, 1)
        stored = self.tmp / "stored.vsdx"        # the same parts, other bytes
        with zipfile.ZipFile(self.src) as zin, zipfile.ZipFile(stored, "w") as zout:
            for name in zin.namelist():
                zout.writestr(name, zin.read(name))
        problems = a.verify(self.src, stored)[0]
        self.assertTrue([p for p in problems if p.startswith("LEAK")], problems)
        self.assertEqual(run("--verify", self.src, stored).returncode, 1)

    def test_verify_finds_a_restored_comment_cell(self):
        dst, mapping = self.anonymized()
        page = "visio/pages/page1.xml"
        leaky = rewrite(dst, self.tmp / "leaky.vsdx", page, lambda t: t.replace(
            f'N="Comment" V="{mapping[COMMENT]}"', f'N="Comment" V="{COMMENT}"'))
        problems = a.verify(self.src, leaky)[0]
        self.assertTrue([p for p in problems if p.startswith("LEAK: comment cell")], problems)

    def test_verify_searches_every_spelling(self):
        """F11: the NFD and the JSON-escaped spelling of a line are leaks as well."""
        dst, mapping = self.anonymized()
        page = "visio/pages/page1.xml"
        for spelling in (unicodedata.normalize("NFD", YO), json.dumps(YO)[1:-1]):
            with self.subTest(spelling=spelling.encode("ascii", "backslashreplace")):
                leaky = rewrite(dst, self.tmp / "leaky.vsdx", page,
                                lambda t: t.replace(mapping[YO], spelling, 1))
                problems = a.verify(self.src, leaky)[0]
                self.assertTrue([p for p in problems if p.startswith("LEAK")], problems)

    def test_verify_counts_cyrillic_left_outside_the_carriers(self):
        """F15: a Cyrillic line that a part holding the user's content keeps, in a carrier that
        neither the anonymizer nor --verify replaces (a shape's Data1 element), is a problem."""
        src = b.build(self.tmp / "data1.vsdx", [b.Page("Page-1", [
            b.shape(1, text="Ввод данных", extra=f"<Data1>{LABEL}</Data1>")])])
        dst = self.tmp / "data1-copy.vsdx"
        a.anonymize(src, dst)
        problems = a.verify(src, dst)[0]
        self.assertEqual(problems, ["RESIDUE: visio/pages/page1.xml keeps a Cyrillic line that "
                                    f"no carrier replaces, {a._shown(LABEL)}"])
        proc = run("--verify", src, dst)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(b"1 problem(s)", proc.stdout)
        self.assertNotIn(LABEL.encode("utf-8"), proc.stdout + proc.stderr)

    def test_verify_flags_a_comment_in_the_copy(self):
        """F33: ElementTree drops comments, so verify looks for them on its own."""
        dst, _mapping = self.anonymized()
        leaky = rewrite(dst, self.tmp / "leaky.vsdx", "visio/document.xml",
                        lambda t: t.replace("?>", "?><!-- note -->", 1))
        problems = a.verify(self.src, leaky)[0]
        self.assertTrue([p for p in problems if "comment" in p], problems)


class Output(TempDirCase):
    """F10 / S-10: no mode prints an original string or a path given to it."""

    def test_no_mode_prints_an_original_string(self):
        orig = self.tmp / "orig"
        orig.mkdir()
        src = b.write(orig / f"{FILE_SECRET}.vsdx", rich_files(page_name=SECRET))
        dst = self.tmp / f"{FILE_SECRET} copy.vsdx"
        outputs = [run(src, dst)]
        self.assertEqual(outputs[0].returncode, 0, outputs[0].stderr)
        outputs.append(run("--verify", src, dst))
        byte_copy = self.tmp / "byte-copy.vsdx"
        shutil.copyfile(src, byte_copy)
        outputs.append(run("--verify", src, byte_copy))
        with zipfile.ZipFile(dst) as z:
            page = z.read("visio/pages/page1.xml").decode("utf-8")
        mapping = a.anonymize(src, self.tmp / "again.vsdx").map
        planted = (page.replace(mapping[SECRET], SECRET + "!", 1)
                   .replace(f'V="{mapping[COMMENT]}"', f'V="{COMMENT}"')
                   .replace(f'Name="{mapping[LATIN]}"', f'Name="{LATIN}"'))
        leaky = rewrite(dst, self.tmp / "leaky.vsdx", "visio/pages/page1.xml", lambda t: planted)
        outputs.append(run("--verify", src, leaky))
        targets = self.tmp / "targets"
        (targets / SECRET).mkdir(parents=True)
        (targets / SECRET / "notes.md").write_text(f"{SECRET}\n{LATIN}\n{YO}\n", encoding="utf-8")
        (targets / f"{FILE_SECRET} draft.txt").write_text(COMMENT, encoding="utf-8")
        outputs.append(run("--scan", orig, targets))
        outputs.append(run(self.tmp / f"{SECRET}.vsdx", self.tmp / "x.vsdx"))
        outputs.append(run("--verify", src, self.tmp / f"{SECRET} missing.vsdx"))
        outputs.append(run("--scan", self.tmp / f"{SECRET} dir", targets))
        self.assertEqual([p.returncode for p in outputs], [0, 0, 1, 1, 1, 1, 1, 1])
        for number, proc in enumerate(outputs):
            text = (proc.stdout + proc.stderr).decode("utf-8")
            for secret in SECRETS:
                for probe in {secret, secret[:8], unicodedata.normalize("NFD", secret)[:8]}:
                    with self.subTest(run=number, probe=probe.encode("ascii", "backslashreplace")):
                        self.assertNotIn(probe, text)

    def test_default_mode_refuses_to_overwrite_the_original(self):
        src = b.write(self.tmp / "orig.vsdx", rich_files())
        before = src.read_bytes()
        hard = self.tmp / "hard.vsdx"
        os.link(src, hard)
        soft = self.tmp / "soft.vsdx"
        soft.symlink_to(src)
        for dst in (src, hard, soft):
            with self.subTest(dst=dst.name):
                proc = run(src, dst)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(src.read_bytes(), before)
                with self.assertRaises(a.BadInput):
                    a.anonymize(src, dst)
                self.assertEqual(src.read_bytes(), before)


class Package(TempDirCase):
    """F14, F33, S-25, F16, PERF-28: what the copy holds and how often a part is read."""

    def test_thumbnail_parts_follow_the_relationship(self):
        """F14: an absolute target and a thumbnail of another name go, with their relationships."""
        files = b.parts([b.Page("Page-1", [b.shape(1, text=SECRET)])])
        files["_rels/.rels"] = b._rels([("rId1", REL_DOC, "visio/document.xml"),
                                        ("rId2", REL_THUMB, "/docProps/thumbnail.wmf")])
        files["docProps/thumbnail.wmf"] = b"\xd7\xcd\xc6\x9a" + SECRET.encode("utf-16-le")
        files["visio/_rels/document.xml.rels"] = files["visio/_rels/document.xml.rels"].replace(
            "</Relationships>",
            f'<Relationship Id="rIdP" Type="{REL_THUMB}" Target="../docProps/preview.png"/>'
            "</Relationships>")
        files["docProps/preview.png"] = b"\x89PNG\r\n\x1a\n" + SECRET.encode("utf-8")
        files["[Content_Types].xml"] = files["[Content_Types].xml"].replace(
            "</Types>", '<Default Extension="wmf" ContentType="image/x-wmf"/><Override '
            'PartName="/docProps/preview.png" ContentType="image/png"/></Types>')
        src = b.write(self.tmp / "orig.vsdx", files)
        dst = self.tmp / "copy.vsdx"
        a.anonymize(src, dst)
        with zipfile.ZipFile(dst) as z:
            names = z.namelist()
            rels = [z.read(n) for n in names if n.endswith(".rels")]
            types = z.read("[Content_Types].xml")
        self.assertNotIn("docProps/thumbnail.wmf", names)
        self.assertNotIn("docProps/preview.png", names)
        self.assertFalse([r for r in rels if b"thumbnail" in r or b"preview" in r])
        self.assertNotIn(b"preview.png", types)
        self.assertEqual(a.verify(src, dst)[0], [])

    def test_comments_and_processing_instructions_do_not_survive(self):
        """F33: a part that the transform leaves alone is written anew all the same."""
        files = b.parts([b.Page("Page-1", [b.shape(1, text="Да")])])
        files["visio/document.xml"] = files["visio/document.xml"].replace(
            "?>", f"?><!-- {SECRET} --><?keep {LATIN}?>", 1)
        files["[Content_Types].xml"] = files["[Content_Types].xml"].replace(
            "</Types>", f"<!-- {COMMENT} --></Types>")
        src = b.write(self.tmp / "orig.vsdx", files)
        dst = self.tmp / "copy.vsdx"
        a.anonymize(src, dst)
        with zipfile.ZipFile(dst) as z:
            for name in z.namelist():
                data = z.read(name)
                with self.subTest(part=name):
                    self.assertNotIn(b"<!--", data)
                    self.assertNotIn(b"<?keep", data)
                    for secret in (SECRET, LATIN, COMMENT):
                        self.assertNotIn(secret.encode("utf-8"), data)
        self.assertEqual(a.verify(src, dst)[0], [])

    def test_a_part_that_is_not_xml_is_refused(self):
        """S-25: a picture can carry text the anonymizer cannot replace; the copy is not made."""
        files = rich_files()
        files["visio/media/image1.png"] = b"\x89PNG\r\n\x1a\n" + SECRET.encode("utf-8")
        src = b.write(self.tmp / "orig.vsdx", files)
        dst = self.tmp / "copy.vsdx"
        proc = run(src, dst)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertEqual(len(proc.stderr.splitlines()), 1, proc.stderr)
        self.assertIn(b"not XML", proc.stderr)
        self.assertFalse(dst.exists())
        with self.assertRaises(a.BadInput):
            a.anonymize(src, dst)

    def test_unreadable_xml_encodings_end_in_one_line(self):
        """F16: expat refuses shift_jis (ValueError) and an unknown name (LookupError)."""
        good = b.write(self.tmp / "good.vsdx", rich_files())
        good_copy = self.tmp / "good-copy.vsdx"
        a.anonymize(good, good_copy)
        for encoding in ("shift_jis", "x-unknown"):
            files = rich_files()
            files["visio/document.xml"] = (f'<?xml version="1.0" encoding="{encoding}"?>'
                                           f'<VisioDocument xmlns="{b.NS_V}"/>')
            orig = self.tmp / encoding
            orig.mkdir()
            src = b.write(orig / "plan.vsdx", files)
            target = self.tmp / "notes.md"
            target.write_text("plain words", encoding="utf-8")
            for args in ((src, self.tmp / "out.vsdx"), ("--verify", src, good_copy),
                         ("--verify", good, src)):
                with self.subTest(encoding=encoding, mode=args[0]):
                    proc = run(*args)
                    self.assertEqual(proc.returncode, 1, proc.stdout)
                    self.assertNotIn(b"Traceback", proc.stderr)
                    self.assertLessEqual(len(proc.stderr.splitlines()), 1, proc.stderr)
            with self.subTest(encoding=encoding, mode="--scan"):
                proc = run("--scan", orig, target)
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertNotIn(b"Traceback", proc.stderr)
                self.assertIn(b"error: original 1:", proc.stdout)

    def test_each_part_is_read_once(self):
        """PERF-28: one read (and one parse) per part; namelist is not rebuilt per part."""
        process = b.Master(1, "Process", [b.shape(5, text="Ввод данных")])
        src = b.build(self.tmp / "orig.vsdx", [
            b.Page(SECRET, [b.shape(i, x=float(i), master=1, text=f"{SECRET} {i}")
                            for i in range(1, 6)])], [process])
        dst = self.tmp / "copy.vsdx"
        reads = Counter()
        real_read, real_namelist = zipfile.ZipFile.read, zipfile.ZipFile.namelist

        def counting_read(z, name, pwd=None):
            reads[(z.filename, getattr(name, "filename", name))] += 1
            return real_read(z, name, pwd)

        with mock.patch.object(zipfile.ZipFile, "read", counting_read):
            a.anonymize(src, dst)
        self.assertEqual(set(reads.values()), {1}, reads)
        reads.clear()
        with mock.patch.object(zipfile.ZipFile, "read", counting_read), \
                mock.patch.object(zipfile.ZipFile, "namelist", autospec=True,
                                  side_effect=real_namelist) as namelist:
            problems = a.verify(src, dst)[0]
        self.assertEqual(problems, [])
        self.assertEqual(set(reads.values()), {1}, reads)
        self.assertLessEqual(namelist.call_count, 2)


class ScanPaths(TempDirCase):
    """F35, PERF-26, PERF-27: paths, originals, known entries, limits of the walk."""

    def setUp(self) -> None:
        super().setUp()
        self.orig = self.tmp / "orig"
        self.orig.mkdir()
        b.build(self.orig / "plan.vsdx", [b.Page("Page-1", [
            b.shape(1, text=SECRET), b.shape(2, x=3.0, text=LATIN)])])
        self.targets = self.tmp / "targets"
        self.targets.mkdir()

    def scan_main(self, *paths) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = a.main(["--scan", str(self.orig), *map(str, paths)])
        return code, out.getvalue()

    def test_a_line_in_a_path_is_a_hit_and_is_redacted(self):
        (self.targets / SECRET).mkdir()
        (self.targets / SECRET / "readme.txt").write_text("plain words\n", encoding="utf-8")
        proc = run("--scan", self.orig, self.targets)
        out = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 1, out + proc.stderr.decode("utf-8"))
        self.assertIn("replaced line in a path", out)
        self.assertIn("<original 1 line>", out)
        self.assertNotIn(SECRET, out)

    def test_strings_that_overlap_in_a_path_leave_no_fragment(self):
        """F35: two lines that overlap in one path component are redacted as one span."""
        orig = self.tmp / "orig2"
        orig.mkdir()
        head, tail = COMMENT[:11], COMMENT[6:]           # they share the middle word
        b.build(orig / "plan.vsdx", [b.Page("Page-1", [
            b.shape(1, text=head), b.shape(2, x=3.0, text=tail)])])
        (self.targets / f"{COMMENT}.txt").write_text("plain words\n", encoding="utf-8")
        hits, _counts, errors = a.scan(orig, [self.targets])
        self.assertEqual((len(hits), errors), (2, []))
        for hit in hits:
            shown = hit.split(": original ", 1)[0]
            self.assertTrue(shown.endswith("<original 1 line>.txt"), shown)
            for word in COMMENT.split():
                self.assertNotIn(word, shown)

    def test_scan_reads_the_originals_without_making_copies(self):
        """PERF-26: the lines come from the original; no anonymize() and no verify() per file."""
        target = self.targets / "notes.md"
        target.write_text(f"{SECRET}\n", encoding="utf-8")
        with mock.patch.object(a, "anonymize", side_effect=AssertionError("copy made")), \
                mock.patch.object(a, "verify", side_effect=AssertionError("verify run")):
            hits, counts, errors = a.scan(self.orig, [target])
        self.assertEqual((len(hits), errors), (1, []))
        self.assertEqual(counts["files"], 1)

    def test_known_lookup_hashes_each_string_once(self):
        """PERF-26: SHA-256 runs once per string, not once per --known entry."""
        target = self.targets / "notes.md"
        target.write_text(f"{SECRET}\n{LATIN}\n{SECRET}\n", encoding="utf-8")
        known = {hashlib.sha256(f"unrelated {i}".encode()).hexdigest()[:12] for i in range(40)}
        real = hashlib.sha256
        calls = []

        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        with mock.patch.object(a.hashlib, "sha256", counting):
            hits, counts, errors = a.scan(self.orig, [target], known)
        self.assertEqual((len(hits), errors), (2, []))
        self.assertLessEqual(len(calls), 4)
        self.assertEqual(counts["unused known entries"], 40)

    def test_value_lines_of_several_hits(self):
        target = self.targets / "notes.md"
        target.write_text(f"a\nb\n{SECRET}\nc\n{LATIN}\n", encoding="utf-8")
        hits, _counts, _errors = a.scan(self.orig, [target])
        self.assertEqual(sorted(h.rsplit(", ", 1)[1] for h in hits),
                         ["value line 3", "value line 5"])

    def test_the_walk_does_not_enter_tool_directories(self):
        """PERF-27: .git, .venv, node_modules and __pycache__ are pruned, not walked."""
        for tool in sorted(a.PRUNE):
            (self.targets / tool / "deep").mkdir(parents=True)
            (self.targets / tool / "deep" / "x.txt").write_text(SECRET, encoding="utf-8")
        (self.targets / "README.md").write_text("plain words\n", encoding="utf-8")
        self.assertEqual(a.PRUNE, frozenset({".git", ".venv", "node_modules", "__pycache__"}))
        opened = []
        real = os.scandir

        def spy(path=".", *rest):
            opened.append(os.fspath(path))
            return real(path, *rest)

        with mock.patch.object(a.os, "scandir", spy):
            hits, counts, errors = a.scan(self.orig, [self.targets])
        self.assertEqual((hits, errors, counts["files"]), ([], [], 1))
        self.assertFalse([p for p in opened if set(Path(p).parts) & a.PRUNE], opened)

    def test_a_member_over_the_cap_is_an_error_not_a_read(self):
        """PERF-27: a member that declares more than 64 MiB is reported, not decompressed."""
        self.assertEqual(a.MAX_BYTES, 64 * 1024 * 1024)
        target = self.targets / "big.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as z:
            z.writestr("big.txt", b"tiny")
        data = bytearray(target.read_bytes())
        at = data.rindex(b"PK\x01\x02") + 24          # uncompressed size, central directory
        data[at:at + 4] = (64 * 1024 * 1024 + 1).to_bytes(4, "little")
        target.write_bytes(bytes(data))
        code, out = self.scan_main(target)
        self.assertEqual(code, 1, out)
        self.assertIn("error:", out)
        self.assertIn("over 64 MiB", out)

    def test_a_member_compressed_otherwise_is_an_error(self):
        """PERF-27: Visio writes stored and deflated members only; bzip2 is not opened."""
        target = self.targets / "packed.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_BZIP2) as z:
            z.writestr("note.txt", f"{SECRET}\n")
        code, out = self.scan_main(target)
        self.assertEqual(code, 1, out)
        self.assertIn(f"compression method {zipfile.ZIP_BZIP2}", out)

    def test_memory_error_is_one_error_line(self):
        """PERF-27: a file that does not fit is reported, and the scan goes on."""
        (self.targets / "huge.bin").write_bytes(b"x")
        (self.targets / "notes.md").write_text(f"{SECRET}\n", encoding="utf-8")
        real = Path.read_bytes

        def read_bytes(path):
            if path.name == "huge.bin":
                raise MemoryError
            return real(path)

        with mock.patch.object(Path, "read_bytes", read_bytes):
            code, out = self.scan_main(self.targets)
        self.assertEqual(code, 1, out)
        self.assertIn("huge.bin: does not fit in memory", out)
        self.assertIn("1 hit(s)", out)


class Search(TempDirCase):
    """PERF-20, PERF-25: the search skips what cannot start a needle, and reads bytes as bytes."""

    def test_search_skips_positions_that_start_no_needle(self):
        needles = a.Needles()
        for i in range(1, 851):
            line = f"Отдел номер {i:04d}"
            needles.add(line, (1, "replaced line", line))
        self.assertEqual(a.SHORT, 3)
        for blob in ("\\u041e" * 200_000, "x" * 1_200_000):
            with self.subTest(blob=blob[:6]):
                start = time.perf_counter()
                self.assertEqual(needles.search(blob), {})
                self.assertLess(time.perf_counter() - start, limit_s(2.0))
        escaped = json.dumps("Отдел номер 0425")[1:-1]
        self.assertEqual(set(needles.search(f"x {escaped} y")),
                         {(1, "replaced line", "Отдел номер 0425")})

    def test_a_spelling_that_composes_below_three_characters_is_found(self):
        """F11: NFC composes the three code points е + U+0308 + ж into two (ёж); that spelling
        follows the whole-line rule of a short string, the NFD one is found anywhere."""
        secret = "ёж"
        self.assertEqual(len(unicodedata.normalize("NFC", secret)), 2)
        needles = a.Needles()
        needles.add(secret, "origin")
        self.assertEqual(needles.search("x\nёж\ny"), {"origin": 2})
        self.assertEqual(needles.search("x ёж y"), {"origin": 2})
        self.assertEqual(needles.search("x ёжик y"), {})

    def test_binary_data_is_searched_as_bytes(self):
        needles = a.Needles()
        needles.add(SECRET, (1, "replaced line", SECRET))
        needles.add(LATIN, (1, "replaced line", LATIN))
        noise = random.Random(7).randbytes(2 * 1024 * 1024)
        data = (b"\0" + noise[:1001] + SECRET.encode("utf-16-le") + noise[1001:]
                + LATIN.encode("utf-8"))
        tracemalloc.start()
        try:
            found = a.find(needles, "blob.bin", data)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(set(found), {(1, "replaced line", SECRET), (1, "replaced line", LATIN)})
        self.assertLess(peak, len(data) // 2)       # no decoded copy of the data


class Source(TempDirCase):
    """F40: the line separators in regular-expression classes are escapes, not literals."""

    def test_line_separators_are_escapes_in_the_source(self):
        for path in (ANONYMIZE, FIXTURE_TEXT):
            data = path.read_bytes()
            with self.subTest(file=path.name):
                self.assertNotIn("\u2028".encode("utf-8"), data)
                self.assertNotIn("\u2029".encode("utf-8"), data)
        self.assertEqual(a.SEP.split("a\u2028b\u2029c\x0bd"),
                         ["a", "\u2028", "b", "\u2029", "c", "\x0b", "d"])


if __name__ == "__main__":
    import unittest
    unittest.main()
