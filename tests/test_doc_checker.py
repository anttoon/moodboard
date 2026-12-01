"""check_docs must replay what the doc teaches, and fail when a replay breaks.

Two failures motivated these tests, both found by a reviewer who did not write
the checker:

  * a command that *creates* `board.mood` was skipped for *using* `board.mood`,
    so the tutorial's own first step never ran — and neither did the 27 steps
    after it. "0 failed" meant "0 of the interesting commands attempted".
  * because those steps were skipped, an invalid flag dropped into one of them
    still printed `0 failed`, exit 0. A skip that hides a break is worse than no
    coverage claim at all.

So: a doc that creates a file may use it later (no skip), and a broken command
inside a fence fails the check even when its neighbours pass.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "check_docs.py"


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECK), "--root", str(root), "--no-links"],
        capture_output=True,
        text=True,
        timeout=120,
    )


class DocChecker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "moodboard").symlink_to(ROOT / "moodboard")
        (self.root / "examples").symlink_to(ROOT / "examples")
        self.addCleanup(self._tmp.cleanup)

    def write(self, text: str) -> None:
        (self.root / "docs" / "tutorial.md").write_text(text, encoding="utf-8")

    def test_file_created_by_the_doc_may_be_used_later(self) -> None:
        self.write(
            "```bash\n"
            "python3 moodboard/moodfmt.py new invitation --title T "
            '--scope "feature wall" --intent "warm" --out board.mood\n'
            "python3 moodboard/moodview.py board.mood -o board.html\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("2 replayed", result.stdout)
        self.assertIn("0 skipped", result.stdout)

    def test_a_broken_command_in_a_fence_fails_the_check(self) -> None:
        self.write(
            "```bash\n"
            "python3 moodboard/moodfmt.py new invitation --title T "
            '--scope "feature wall" --intent "warm" --out board.mood\n'
            "python3 moodboard/moodview.py board.mood "
            "--render-html-that-does-not-exist board.html\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("1 failed", result.stdout)

    def test_a_documented_exit_code_is_compared_with_the_measured_one(self) -> None:
        self.write(
            "```bash\n"
            "python3 moodboard/moodfmt.py new invitation --title T "
            '--scope "feature wall" --intent "warm" --out board.mood\n'
            "python3 moodboard/moodview.py missing.mood -o board.html\n"
            "# exit 2\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_skipped_commands_are_named_not_counted(self) -> None:
        self.write("```bash\npython3 moodboard/moodfmt.py view ALPHA.mood\n```\n")
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("not run", result.stdout)
        self.assertIn("placeholder", result.stdout)


if __name__ == "__main__":
    unittest.main()
