# vsdx — eval stand

Behaviour evals for the `vsdx` skill: three prompts, one per use case of TASK 032, each run
with the skill and without it (skill-creator, minimal tier: 3 prompts, 1 iteration).

| id | name | use case | what it proves |
|---|---|---|---|
| 1 | `pack-context` | UC-1 | Context from a pack of three drawings: lanes, link counts, defects, saved to a file |
| 2 | `question-and-fragment` | UC-2 | The next step after a named step, its link label, `#ID` citations and a PNG fragment |
| 3 | `defect-review` | UC-3 | The 12 decisions with fewer than two branches of `flowchart-decisions-b`, no false alarms, no glue defects |

## Layout

- `evals.json` — prompts, input files (fixtures from `examples/`) and expectations.
- `grade.py` — deterministic grader. Ground truth comes from `vsdx2md.render` on the
  fixtures, so the eval follows the converter. `--selftest` passes and fails each check on
  purpose.
- `reports/` — the benchmark of each iteration (`benchmark.json`, `benchmark.md`) and the
  per-run gradings.

## How to run one iteration

1. For each eval, start two fresh subagents in one turn: one told to use the skill at
   `skills/vsdx/`, one told that no skill is available and not to read `skills/`. Each copies
   the input files into its own run directory and writes its final reply to
   `outputs/answer.md`, with any other file it makes in `outputs/`.
2. Record `total_tokens` and `duration_ms` of each subagent in `run-1/timing.json`.
3. Grade: `python3 evals/grade.py --workspace <ws>/iteration-N`.
4. Aggregate with skill-creator:
   `python3 <skill-creator>/scripts/aggregate_benchmark.py <ws>/iteration-N --skill-name vsdx`.
5. Copy `benchmark.json`, `benchmark.md` and the `grading.json` files into
   `reports/iteration-N/`. Name each grading `eval-<id>-<configuration>.grading.json`.
   The aggregator writes `skill_path` as the placeholder `<path/to/skill>`: set it to
   `skills/vsdx` in the copy.
