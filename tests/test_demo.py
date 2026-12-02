"""The demo is the first thing anyone runs, so it is the first thing that breaks.

These tests run it the way a stranger does: from a directory that is not the
repo, with nothing set in the environment. A demo that only works from the
author's cwd, or that dies on its own fixture paths, is a broken front door.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ENTRY = REPO / "moodboard" / "moodlens.py"


def run_demo(cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = {k: v for k, v in os.environ.items() if k not in {"CLAUDE_SKILLS_DIR", "MOODLENS_SKILLS_DIR"}}
    merged["NO_COLOR"] = "1"
    merged.update(env or {})
    return subprocess.run(
        [sys.executable, str(ENTRY), "demo"],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=300,
        env=merged,
    )


class DemoFromAnywhere(unittest.TestCase):
    """Demo runs are ~25s each (the critic is a real model call), so run twice."""

    plain: subprocess.CompletedProcess[str]
    with_skills: subprocess.CompletedProcess[str]

    @classmethod
    def setUpClass(cls) -> None:
        # The directories outlive the run on purpose: "nothing is written into
        # that directory" is a claim about the directory afterwards, and a
        # TemporaryDirectory deleted in the same block deletes the evidence.
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        cls.plain_dir = root / "plain"
        cls.plain_dir.mkdir()
        cls.skills_dir = root / "skills"
        cls.skills_dir.mkdir()
        cls.with_skills_dir = root / "with-skills"
        cls.with_skills_dir.mkdir()
        cls.plain = run_demo(cls.plain_dir)
        cls.with_skills = run_demo(cls.with_skills_dir, {"CLAUDE_SKILLS_DIR": str(cls.skills_dir)})

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_nothing_is_written_into_the_directory_it_runs_in(self) -> None:
        for name, directory in (
            ("plain", self.plain_dir),
            ("with-skills", self.with_skills_dir),
            ("skills", self.skills_dir),
        ):
            entries = sorted(p.name for p in directory.iterdir())
            self.assertEqual(entries, [], f"the demo wrote into the {name} directory: {entries}")

    def test_runs_from_a_directory_that_is_not_the_repo(self) -> None:
        proc = self.plain
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.assertIn("1.", proc.stdout)
        self.assertIn("4.", proc.stdout)

    def test_shows_all_four_steps(self) -> None:
        proc = self.plain
        for step in ("1.", "2.", "3.", "4."):
            self.assertRegex(proc.stdout, rf"(?m)^\s*{re.escape(step)} ")

    def test_step_four_is_deterministic_and_never_claims_approval(self) -> None:
        # The interesting property is not which state it lands in, but that the
        # state is named and that no lens which failed to run is counted as a pass.
        proc = self.plain
        self.assertIn("needs $CLAUDE_SKILLS_DIR", proc.stdout)
        self.assertNotIn("approved", proc.stdout.lower())
        self.assertIn("not 4", proc.stdout)

    def test_step_four_ignores_a_skills_dir_the_caller_happens_to_have(self) -> None:
        # A machine with CLAUDE_SKILLS_DIR exported must still see the demo's
        # first-missing-thing state, or the demo silently becomes a login test.
        proc = self.with_skills
        self.assertIn("needs $CLAUDE_SKILLS_DIR", proc.stdout)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])

    def test_every_example_the_demo_names_exists(self) -> None:
        proc = self.plain
        for rel in re.findall(r"examples/[a-z0-9-]+\.mood", proc.stdout):
            candidates = [REPO / rel, REPO / "moodboard" / rel]
            self.assertTrue(
                any(c.is_file() for c in candidates),
                f"demo names {rel} but no such board exists",
            )


if __name__ == "__main__":
    unittest.main()
