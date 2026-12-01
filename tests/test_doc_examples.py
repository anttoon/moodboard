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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _layout import doc  # noqa: E402


HEREDOC_RE = re.compile(r"<<-?'?([A-Z]+)'?\n(.*?)\n\1\n", re.S)


def profile_blocks(text: str) -> list[str]:
    """Every fenced block that is a profile — including one written by a heredoc.

    `quickstart.md` teaches the profile as a shell step (`cat > design/brand.moodprofile
    <<'EOF' … EOF`) because that is how a reader saves it, and a profile in a
    tutorial has to be the thing they end up with, not a fragment beside it.
    """
    blocks = re.findall(r"```[a-z]*\n(.*?)```", text, re.S)
    found: list[str] = []
    for block in blocks:
        if "[require]" not in block and "[forbid]" not in block:
            continue
        heredoc = HEREDOC_RE.search(block)
        found.append(heredoc.group(2) if heredoc else block)
    return found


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
        text = doc("moodboard-profiles.md").read_text()
        sketches = [b for b in profile_blocks(text) if "sketch" in b.strip().splitlines()[0].lower()]
        self.assertTrue(sketches, "a block that is not a real profile has to say so in its first line")


if __name__ == "__main__":
    unittest.main()
