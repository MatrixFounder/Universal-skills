"""Write the code examples of a reference guide to files, so a test can build and run them.

    python extract_examples.py GUIDE.md OUT_DIR "HEADING=relative/path" [...]

For each pair, takes the FIRST fenced code block after the line that is exactly
HEADING (e.g. "## Complete Example") and before the next heading of the same or
a higher level, and writes it to OUT_DIR/relative/path. `{service}` becomes
`example`, so a template block is valid as written.

Exits 1 and names the heading when one has no code block: a guide edit that
moves or drops an example must fail the check, not shrink it.
"""

import re
import sys
from pathlib import Path

FENCE = re.compile(r"^```")
HEADING = re.compile(r"^(#{1,6}) ")


def block_after(lines: list[str], heading: str) -> str | None:
    level = len(heading.split(" ", 1)[0])
    try:
        start = lines.index(heading) + 1
    except ValueError:
        return None
    body = None
    for line in lines[start:]:
        if body is None:
            match = HEADING.match(line)
            if match and len(match.group(1)) <= level:
                return None
            if FENCE.match(line):
                body = []
        elif FENCE.match(line):
            return "\n".join(body) + "\n"
        else:
            body.append(line)
    return None


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    guide, out_dir, pairs = Path(argv[0]), Path(argv[1]), argv[2:]
    lines = guide.read_text(encoding="utf-8").splitlines()
    for pair in pairs:
        heading, _, target = pair.partition("=")
        code = block_after(lines, heading)
        if code is None:
            print(f"{guide.name}: no code block under {heading!r}", file=sys.stderr)
            return 1
        path = out_dir / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code.replace("{service}", "example"), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
