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
        self.assertIn("0 not run", result.stdout)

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

    def test_a_console_fence_is_executed_like_a_shell_fence(self) -> None:
        # The quality page's own re-score recipe is a ```console block. When only
        # bash/sh/shell/plain were executed, a bogus flag there was invisible.
        self.write(
            "```console\n"
            "$ python3 moodboard/moodfmt.py view --this-flag-does-not-exist\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("1 failed", result.stdout)

    def test_a_shell_form_the_checker_did_not_anticipate_still_runs(self) -> None:
        self.write(
            "```bash\n"
            "cd moodboard && python3 moodfmt.py new invitation --title T "
            '--scope "feature wall" --intent "warm" --out ../fresh-board.mood\n'
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 replayed", result.stdout)

    def test_a_command_in_a_fence_that_is_not_executed_must_be_labelled(self) -> None:
        self.write("```text\npython3 moodboard/moodfmt.py view board.mood\n```\n")
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("not labelled", result.stdout)

        self.write(
            "```text\n"
            "# not replayed: this transcript is what a model printed\n"
            "python3 moodboard/moodfmt.py view board.mood\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("this transcript is what a model printed", result.stdout)

    def test_a_command_cannot_write_outside_the_sandbox(self) -> None:
        """`cd` through a symlinked tree put the shell back in the real repo.

        A reviewer proved the "sandbox" was only a cwd by dropping a `mkdir -p`
        for their own scratch directory into a fence: it ran, and it survived.
        """
        self.write("```bash\ncd moodboard && touch ../escaped-by-a-doc.txt\n```\n")
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.root / "escaped-by-a-doc.txt").exists())

    def test_the_documented_status_is_compared_with_the_real_one(self) -> None:
        body = (
            "```bash\n"
            'python3 -c "import sys; sys.exit(2)"\n'
            "$ echo $?\n"
            "{status}\n"
            "```\n"
        )
        self.write(body.format(status="2"))
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        self.write(body.format(status="3"))
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("prints '2', doc says 3", result.stdout)


if __name__ == "__main__":
    unittest.main()
