#!/usr/bin/env python3
"""Deterministic grader for the vsdx evals (``evals/evals.json``).

A pure function of three inputs: the expectations in ``evals.json``, the files a run saved,
and the production converter. No LLM, no network. The truth for each fixture (link counts,
warnings, decision IDs, lane titles) comes from ``vsdx2md.render`` itself, so the eval cannot
drift from the converter it grades (skill-creator, advanced-eval-patterns §2).

Layout read (skill-creator):

    <workspace>/eval-<id>/<arm>/run-<n>/outputs/
        answer.md      the run's final reply; every run writes it
        anything else  context files, PNG fragments

``grading.json`` is written next to ``outputs/``. Text checks are patterns over the saved
Markdown: Russian and English wording, IDs with or without ``#``.

Usage:
    python3 evals/grade.py --workspace WS     grade every run under WS
    python3 evals/grade.py --selftest         prove each check passes and fails on purpose
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))

from vsdx2md.cli import render  # noqa: E402  (production converter = ground truth)
from vsdx2md.diagnostics import DECISION_MASTERS  # noqa: E402

EXAMPLES = SKILL / "examples"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

LINK_WORDS = (r"(?:links?|связ\w*|соединени\w*|соединител\w*|коннектор\w*|стрел\w*|"
              r"лини[йия]\w*|переход\w*|рёбер|ребер|edges?|connectors?)")
POSITION_WORDS = (r"(?:glue\w*|прикле\w*|position\w*|позици\w*|касани\w*|касаю\w*|touch\w*|"
                  r"attached|притянут\w*)")
ISOLATED_WORDS = (r"(?:unreachable|isolated|unlinked|unconnected|disconnected|orphan\w*|"
                  r"изолир\w*|недостиж\w*|без связ\w*|без соединени\w*|не связан\w*|несвязан\w*|"
                  r"не соединен\w*|не подключен\w*|оторван\w*|одиноч\w*|no links)")
DANGLING_WORDS = r"(?:dangling|висящ\w*|болтающ\w*|свобод\w* конц\w*|unglued|неприклеен\w*|не приклеен\w*)"
NEGATION = (r"(?:\bnone\b|\bno\b|\bnot\b|\bнет\b|не найден\w*|не обнаружен\w*|отсутству\w*|"
            r"(?<![\d#])(?<!\d[.,])0(?!\d|[.,]\d))")
ALL_GLUED = r"(?:все|all)[^.\n]{0,60}(?:приклеен\w*|glued)"
MISSING_WORDS = (r"(?:fewer|missing|only one|one outgoing|single|lacks?|не хватает|нет втор\w*|"
                 r"один выход|одн\w* исход\w*|одн\w* выход\w*|единствен\w*|недостат\w*|"
                 r"1 outgoing|1 исход\w*|1 выход\w*)")


# ------------------------------------------------------------------ ground truth
def truth(fixture: str) -> dict:
    d = json.loads(render(EXAMPLES / f"{fixture}.vsdx", "json"))
    pages = d["pages"]
    warnings: dict[str, list[list[str]]] = {}
    for p in pages:
        for w in p["warnings"]:
            warnings.setdefault(w["code"], []).append(w["refs"])
    return {
        "links": sum(len(p["links"]) for p in pages),
        "warnings": warnings,
        "decisions": {e["id"] for p in pages for e in p["elements"]
                      if e["master"] in DECISION_MASTERS},
        "lanes": [c["title"] for p in pages for c in p["containers"] if c["kind"] == "lane"],
        "position_ends": sum(p["stats"]["ends_position"] for p in pages),
        "dangling_ends": sum(p["stats"]["ends_dangling"] for p in pages),
    }


# ------------------------------------------------------------------ text helpers
def read_texts(outputs: Path) -> dict[str, str]:
    out = {}
    for f in sorted(outputs.rglob("*")):
        if f.is_file() and f.suffix.lower() in (".md", ".txt", ".json"):
            try:
                out[f.relative_to(outputs).as_posix()] = f.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                out[f.relative_to(outputs).as_posix()] = ""
    return out


def number_near(text: str, number: int, words: str, window: int = 40) -> str | None:
    """A line where ``number`` (not an ID) stands within ``window`` chars of ``words``."""
    num = re.compile(rf"(?<![\d#])(?<!\d[.,]){number}(?!\d|[.,]\d)")
    for line in text.splitlines():
        for m in num.finditer(line):
            lo, hi = max(0, m.start() - window), m.end() + window
            if re.search(words, line[lo:hi], re.IGNORECASE):
                return line.strip()[:200]
    return None


def id_pattern(sid: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\d)(?<!\d[.,]){re.escape(sid)}(?!\d|[.,]\d)")


def png_size(path: Path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as fp:
            head = fp.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != PNG_SIGNATURE or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def result(text: str, passed: bool, evidence: str) -> dict:
    return {"text": text, "passed": bool(passed), "evidence": evidence}


# ------------------------------------------------------------------ per-eval checks
def grade_pack_context(exp: list[str], outputs: Path) -> list[dict]:
    texts = read_texts(outputs)
    context = {k: v for k, v in texts.items() if k != "answer.md" and k.endswith(".md") and v}
    every = "\n".join(texts.values())
    ctx = "\n".join(context.values())
    fixtures = ("cff-swimlanes-a", "cff-swimlanes-b", "integration-map-legend")
    t = {f: truth(f) for f in fixtures}
    res = [result(exp[0], bool(context), f"context files: {sorted(context) or 'none'}")]
    missing = [f for f in fixtures if f not in every]
    res.append(result(exp[1], not missing, f"missing names: {missing or 'none'}"))
    lanes = sorted({x for f in fixtures[:2] for x in t[f]["lanes"]})
    absent = [x for x in lanes if x not in ctx]
    res.append(result(exp[2], not absent and bool(lanes), f"lanes {lanes}; absent {absent or 'none'}"))
    found = {f: number_near(every, t[f]["links"], LINK_WORDS) for f in fixtures}
    res.append(result(exp[3], all(found.values()),
                      "; ".join(f"{t[f]['links']}: {found[f] or 'not found'}" for f in fixtures)))
    unlinked = {f: len(t[f]["warnings"].get("unreachable-element", [])) for f in fixtures[:2]}
    hits = {f: number_near(every, n, ISOLATED_WORDS, 60) for f, n in unlinked.items()}
    res.append(result(exp[4], all(hits.values()),
                      "; ".join(f"{unlinked[f]}: {hits[f] or 'not found'}" for f in hits)))
    pos = t["integration-map-legend"]["position_ends"]
    hit = number_near(every, pos, POSITION_WORDS, 60)
    res.append(result(exp[5], bool(hit), f"{pos}: {hit or 'not found'}"))
    return res


def grade_question_fragment(exp: list[str], outputs: Path) -> list[dict]:
    answer = read_texts(outputs).get("answer.md", "")
    res = [result(exp[0], "Текст 013" in answer, "«Текст 013» in answer.md"
                  if "Текст 013" in answer else "«Текст 013» absent from answer.md")]
    res.append(result(exp[1], "Текст 011" in answer, "«Текст 011» in answer.md"
                      if "Текст 011" in answer else "«Текст 011» absent from answer.md"))
    ids = {sid: bool(re.search(rf"(?:#\s?|\bID\s*:?\s*|\bid\s*=?\s*){sid}(?!\d)", answer))
           for sid in ("43", "45")}
    res.append(result(exp[2], all(ids.values()), f"cited: {ids}"))
    pngs = {p.name: png_size(p) for p in outputs.rglob("*.png")}
    good = {k: v for k, v in pngs.items() if v and v[0] >= 50 and v[1] >= 50}
    res.append(result(exp[3], bool(good), f"PNG files (width, height): {pngs or 'none'}"))
    return res


def grade_defect_review(exp: list[str], outputs: Path) -> list[dict]:
    answer = "\n".join(read_texts(outputs).values())
    t = truth("flowchart-decisions-b")
    flagged = sorted({r[0] for r in t["warnings"].get("decision-branches", [])}, key=int)
    absent = [sid for sid in flagged if not id_pattern(sid).search(answer)]
    res = [result(exp[0], not absent, f"truth {flagged}; absent {absent or 'none'}")]
    wrong = []
    for line in answer.splitlines():
        if not re.search(MISSING_WORDS, line, re.IGNORECASE):
            continue
        for sid in sorted(t["decisions"] - set(flagged), key=int):
            if id_pattern(sid).search(line):
                wrong.append(f"#{sid}: {line.strip()[:120]}")
    res.append(result(exp[1], not wrong, f"other decisions flagged: {wrong or 'none'}"))
    clean = t["dangling_ends"] == 0 and t["position_ends"] == 0
    stated = None
    for line in answer.splitlines():
        if re.search(ALL_GLUED, line, re.IGNORECASE) or (
                re.search(rf"{DANGLING_WORDS}|{POSITION_WORDS}", line, re.IGNORECASE)
                and re.search(NEGATION, line, re.IGNORECASE)):
            stated = line.strip()[:200]
            break
    res.append(result(exp[2], clean and bool(stated),
                      f"truth: dangling {t['dangling_ends']}, by position {t['position_ends']}; "
                      f"statement: {stated or 'not found'}"))
    return res


GRADERS = {
    "pack-context": grade_pack_context,
    "question-and-fragment": grade_question_fragment,
    "defect-review": grade_defect_review,
}


def grade_run(case: dict, run_dir: Path) -> dict:
    exp = case["expectations"]
    checks = GRADERS[case["name"]](exp, run_dir / "outputs")
    if [c["text"] for c in checks] != exp:
        raise SystemExit(f"grader and evals.json disagree on the expectations of {case['name']}")
    passed = sum(c["passed"] for c in checks)
    return {"expectations": checks,
            "summary": {"passed": passed, "failed": len(checks) - passed, "total": len(checks),
                        "pass_rate": round(passed / len(checks), 2)}}


def grade_workspace(ws: Path, evals: dict) -> int:
    n = 0
    for case in evals["evals"]:
        for run_dir in sorted(ws.glob(f"eval-{case['id']}/*/run-*")):
            if not (run_dir / "outputs").is_dir():
                continue
            grading = grade_run(case, run_dir)
            (run_dir / "grading.json").write_text(
                json.dumps(grading, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            s = grading["summary"]
            print(f"eval-{case['id']} {run_dir.parent.name}/{run_dir.name}: "
                  f"{s['passed']}/{s['total']}")
            n += 1
    return n


# ------------------------------------------------------------------ self-test
def selftest(evals: dict, scratch: Path) -> int:
    """The grader against answers whose verdicts are known; the number of failed checks.

    Plain comparisons, not ``assert``: ``python -O`` strips asserts, and the self-test would
    then pass without checking anything (review F34).
    """
    cases = {c["name"]: c for c in evals["evals"]}
    failures: list[str] = []

    def check(ok: bool, label: str) -> None:
        if not ok:
            failures.append(label)

    def run(name: str, files: dict[str, str | bytes]) -> list[bool]:
        d = scratch / name / "run-1" / "outputs"
        d.mkdir(parents=True, exist_ok=True)
        for f in d.iterdir():
            f.unlink()
        for k, v in files.items():
            (d / k).write_bytes(v if isinstance(v, bytes) else v.encode("utf-8"))
        return [c["passed"] for c in grade_run(cases[name], d.parent)["expectations"]]

    png = PNG_SIGNATURE + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 200, 120) + b"\0" * 9
    good1 = ("# cff-swimlanes-a\nДорожки: Текст 002, Текст 003, Текст 004. 4 связи. "
             "2 шага без связей.\n# cff-swimlanes-b\n16 связей; 8 изолированных шагов.\n"
             "# integration-map-legend\n75 links; 32 link ends not glued, attached by position.\n")
    check(run("pack-context", {"answer.md": "done", "context.md": good1}) == [True] * 6,
          "pack-context: a complete context file passes all six")
    check(run("pack-context", {"answer.md": good1}) == [False, True, False, True, True, True],
          "pack-context: no context file fails the file checks only")
    check(run("question-and-fragment", {
        "answer.md": "После #43 «Текст 012» идёт #45 «Текст 013», связь «Текст 011».",
        "part.png": png}) == [True] * 4, "question-and-fragment: a cited answer with a PNG")
    check(run("question-and-fragment", {"answer.md": "Следующий шаг: Текст 013."}) == [
        True, False, False, False], "question-and-fragment: no IDs and no PNG")
    ids = "#433 #435 #441 #442 #451 #452 #459 #460 #471 #478 #482 #485"
    good3 = f"Решения с одним выходом: {ids}.\nВисящих линий нет, все концы приклеены.\n"
    check(run("defect-review", {"answer.md": good3}) == [True] * 3,
          "defect-review: the exact decision list")
    check(not id_pattern("485").search("ratio 1.485 and 485.5"), "decimals are not IDs")
    other = sorted(truth("flowchart-decisions-b")["decisions"] - set(ids.replace("#", "").split()),
                   key=int)[0]
    bad3 = f"Решения с одним выходом: {ids}, #{other}.\nЕсть висящие линии.\n"
    check(run("defect-review", {"answer.md": bad3}) == [True, False, False],
          "defect-review: one extra decision and a false dangling claim")
    for label in failures:
        print(f"selftest FAIL: {label}", file=sys.stderr)
    print("selftest: OK" if not failures else f"selftest: {len(failures)} failed")
    return len(failures)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workspace", type=Path)
    ap.add_argument("--evals", type=Path, default=Path(__file__).with_name("evals.json"))
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    evals = json.loads(args.evals.read_text(encoding="utf-8"))
    if args.selftest:
        import tempfile
        with tempfile.TemporaryDirectory(prefix="vsdx-grade-") as tmp:
            return 1 if selftest(evals, Path(tmp)) else 0
    if args.workspace is None:
        ap.error("--workspace or --selftest is required")
    if grade_workspace(args.workspace, evals) == 0:
        print("no runs found", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
