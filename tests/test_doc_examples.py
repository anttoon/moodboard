"""The profile examples in the docs are executable, or they are wrong.

A rule language documented with untested snippets rots in a month: someone adds
a section, the docs keep teaching the old one, and the first person to copy a line
gets an error. So every fenced block in the docs that looks like a profile is
parsed here, and every rule in it is applied to a real board.

Blocks that are a sketch — a shape, not a file — say so in their first line, and
are skipped by that word rather than by a directory allowlist.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "moodboard"))

import moodfmt  # noqa: E402
import moodprofile  # noqa: E402

BOARD = ROOT / "examples" / "studio" / "boards" / "invitation.mood"
DOCS = ROOT / "docs"


def profile_blocks(text: str) -> list[str]:
    blocks = re.findall(r"```[a-z]*\n(.*?)```", text, re.S)
    return [b for b in blocks if "[require]" in b or "[forbid]" in b]


class DocExamplesParse(unittest.TestCase):
    def test_every_profile_block_in_the_docs_parses(self) -> None:
        board = moodfmt.load(BOARD)
        checked = 0
        for doc in sorted(DOCS.glob("*.md")):
            for block in profile_blocks(doc.read_text()):
                first = block.strip().splitlines()[0] if block.strip() else ""
                if "sketch" in first.lower():
                    continue
                with self.subTest(doc=doc.name, block=first[:40]):
                    rules = moodprofile.parse_profile(block, f"{doc.name}")
                    self.assertTrue(rules)
                    moodprofile.evaluate(board, rules)  # every rule must be applicable
                    checked += 1
        self.assertGreaterEqual(checked, 2, "expected at least two runnable profile examples in the docs")

    def test_the_sketch_is_labelled_as_one(self) -> None:
        text = (DOCS / "profiles.md").read_text()
        sketches = [b for b in profile_blocks(text) if "sketch" in b.strip().splitlines()[0].lower()]
        self.assertTrue(sketches, "a block that is not a real profile has to say so in its first line")


if __name__ == "__main__":
    unittest.main()
