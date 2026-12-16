"""The skill's own documents: every relative link resolves, anchors included.

SKILL.md routes the agent into references/ through links such as
`./references/node_mcp_server_v2.md#verify-your-server`. A renamed heading or
file turns that into a dead end without any error, so the anchors are checked
against GitHub's heading slugs, which is how the files are rendered.
"""

import re
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2]
# A link's text may wrap onto the next line but never spans a blank line, as in Markdown itself.
LINK = re.compile(r"\[(?:[^\]\n]|\n(?!\n))*\]\((?!https?://|mailto:)([^)\s]+)\)")
FENCE = re.compile(r"^```")


def github_slug(heading: str) -> str:
    """GitHub's anchor for a heading: lowercase, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"`", "", heading.strip().lower())
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    found, seen, in_code = set(), {}, False
    for line in path.read_text(encoding="utf-8").splitlines():
        if FENCE.match(line):
            in_code = not in_code
            continue
        match = None if in_code else re.match(r"^#{1,6} (.+)$", line)
        if match:
            slug = github_slug(match.group(1))
            count = seen.get(slug, 0)
            found.add(slug if count == 0 else f"{slug}-{count}")
            seen[slug] = count + 1
    return found


def prose(text: str) -> str:
    """The text with every fenced block blanked, line for line, so line numbers stay true."""
    kept, in_code = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            in_code = not in_code
            kept.append("")
        else:
            kept.append("" if in_code else line)
    return "\n".join(kept)


def links(path: Path):
    """Every relative link outside fenced blocks, a link whose text wraps onto the next line included."""
    text = prose(path.read_text(encoding="utf-8"))
    for match in LINK.finditer(text):
        yield text.count("\n", 0, match.start()) + 1, match.group(1)


class RelativeLinksTest(unittest.TestCase):
    def test_every_relative_link_and_anchor_resolves(self):
        documents = [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]
        broken = []
        for doc in documents:
            for number, target in links(doc):
                file_part, _, anchor = target.partition("#")
                dest = (doc.parent / file_part).resolve() if file_part else doc
                if not dest.exists():
                    broken.append(f"{doc.name}:{number}: {target} (no such file)")
                elif anchor and dest.suffix == ".md" and anchor not in anchors(dest):
                    broken.append(f"{doc.name}:{number}: {target} (no heading with that anchor)")
        self.assertEqual(broken, [], "\n".join(broken))

    def test_a_link_whose_text_wraps_is_found_and_a_fenced_one_is_not(self):
        with tempfile.TemporaryDirectory() as folder:
            doc = Path(folder) / "doc.md"
            doc.write_text(
                "One line.\n"
                "See the [field\n"
                "notes](./missing.md#gone) here.\n"
                "```\n"
                "[fenced](./also-missing.md)\n"
                "```\n"
                "[plain](./third.md)\n",
                encoding="utf-8",
            )
            self.assertEqual(list(links(doc)), [(2, "./missing.md#gone"), (7, "./third.md")])

    def test_slug_matches_github_for_the_headings_we_link(self):
        self.assertEqual(github_slug("v1 → v2 at a Glance"), "v1--v2-at-a-glance")
        self.assertEqual(github_slug("Verify Your Server"), "verify-your-server")
        self.assertEqual(github_slug("Output: Markdown, JSON, and structuredContent"),
                         "output-markdown-json-and-structuredcontent")


if __name__ == "__main__":
    unittest.main()
