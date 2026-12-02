"""The profile gate: two front doors, one contract.

`tools/check.py --profile` and `moodreview check` must agree on everything a
pipeline can branch on — the four exit codes, the finding text, and the order
findings come out in. These tests are the agreement.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "moodboard" / "tools" / "check.py"
REVIEW = ROOT / "moodboard" / "moodreview.py"
FIX = Path(__file__).resolve().parent / "fixtures" / "studio"
MAIN, RED, GREEN = FIX / "main.mood", FIX / "red.mood", FIX / "green.mood"
PROFILE = FIX / "brand.moodprofile"


def run(*args: object) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *map(str, args)], capture_output=True, text=True, timeout=120
    )


class CheckProfile(unittest.TestCase):
    def test_clean_board_passes(self) -> None:
        r = run(CHECK, GREEN, "--profile", PROFILE, "--quiet")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_findings_exit_four(self) -> None:
        r = run(CHECK, RED, "--profile", PROFILE, "--quiet")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("forbid tag gradient", r.stdout)

    def test_exit_four_is_not_three(self) -> None:
        """A profile finding is not a packaging failure; the codes are distinct."""
        clean = run(CHECK, RED, "--quiet")
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)

    def test_a_broken_render_promise_exits_three(self) -> None:
        """Code 3 belongs to `tools/check.py`, not to `moodreview`, and it is tested.

        The render promise is a ref that names media nobody generated: the board
        parses, every rule passes, and the artefact it describes cannot be built.
        That is a different failure from a profile finding (4) and from a board
        that will not parse (2), and a pipeline that treats them the same ships
        the wrong thing.
        """
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "unbuilt.mood"
            board.write_text(
                "mood/1 unbuilt\n\n"
                "[meta]\ntitle unbuilt\nscope feature deck\n\n"
                "[brief]\nintent a deck that has not been rendered yet\n\n"
                "[refs]\nr1 img @0,0 100x100 media/never-generated.svg 1200x800\n"
            )
            r = run(CHECK, board, "--quiet")
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertIn("media", r.stdout)
            self.assertIn("never-generated.svg", r.stdout)

    def test_reason_travels_with_the_finding(self) -> None:
        r = run(CHECK, RED, "--profile", PROFILE, "--quiet")
        self.assertIn("a word that means nothing to a builder", r.stdout)

    def test_json_report_carries_the_finding(self) -> None:
        r = run(CHECK, RED, "--profile", PROFILE, "--json")
        self.assertEqual(r.returncode, 4)
        data = json.loads(r.stdout)
        self.assertFalse(data["ok"])
        self.assertEqual(data["exit"], 4)
        profile = [c for c in data["boards"][0]["checks"] if c["check"] == "profile"]
        self.assertTrue(profile)
        self.assertTrue(all(not c["ok"] for c in profile))

    def test_unparseable_board_still_exit_two(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.mood"
            broken.write_text(".mood nope\n")
            r = run(CHECK, broken, "--profile", PROFILE, "--json")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_broken_profile_is_a_usage_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.moodprofile"
            bad.write_text("[opinions]\nrefs >= 2\n")
            r = run(CHECK, GREEN, "--profile", bad)
        self.assertEqual(r.returncode, 2)
        self.assertIn("profile", r.stderr.lower())

    def test_missing_profile_is_a_usage_error(self) -> None:
        r = run(CHECK, GREEN, "--profile", FIX / "nope.moodprofile")
        self.assertEqual(r.returncode, 2)


class MoodreviewAgrees(unittest.TestCase):
    def test_findings_exit_four(self) -> None:
        r = run(REVIEW, "check", RED, "--profile", PROFILE)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)

    def test_clean_exits_zero(self) -> None:
        r = run(REVIEW, "check", GREEN, "--profile", PROFILE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_both_doors_print_the_same_lines(self) -> None:
        a = run(REVIEW, "check", RED, "--profile", PROFILE)
        b = run(CHECK, RED, "--profile", PROFILE, "--quiet")
        review_lines = [ln for ln in a.stdout.splitlines() if ln.strip()]
        check_lines = [
            ln.split("FAIL profile       ", 1)[1]
            for ln in b.stdout.splitlines()
            if "FAIL profile" in ln
        ]
        self.assertEqual(len(review_lines), 3)
        self.assertEqual(review_lines, check_lines)

    def test_order_is_stable(self) -> None:
        first = run(REVIEW, "check", RED, "--profile", PROFILE).stdout
        second = run(REVIEW, "check", RED, "--profile", PROFILE).stdout
        self.assertEqual(first, second)

    def test_unparseable_board_exit_two(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.mood"
            broken.write_text(".mood nope\n")
            r = run(REVIEW, "check", broken, "--profile", PROFILE)
        self.assertEqual(r.returncode, 2)


class AProfileTypoIsReadable(unittest.TestCase):
    """Somebody writing their own profile will type a metric that does not exist.

    A Python traceback is not an answer; the profile is a file they can fix, and
    the exit code says so (2, "cannot read the profile") in both front doors.
    """

    def run_with_profile(self, text: str) -> tuple[subprocess.CompletedProcess, subprocess.CompletedProcess]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "typo.moodprofile"
            path.write_text(text)
            a = run(CHECK, GREEN, "--profile", path, "--quiet")
            b = run(REVIEW, "check", GREEN, "--profile", path)
        return a, b

    def test_a_comparison_with_no_value_is_exit_two(self) -> None:
        a, b = self.run_with_profile(".moodprofile typo@1\n\n[require]\nrefs >=\n")
        for r in (a, b):
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stderr + r.stdout)
        self.assertIn("needs a value", a.stderr + a.stdout)

    def test_an_unknown_metric_is_exit_two(self) -> None:
        a, b = self.run_with_profile(
            '.moodprofile typo@1\n\n[require]\ncontrast >= 4.5 "WCAG 2.2 asks for 4.5:1"\n'
        )
        for r in (a, b):
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stderr + r.stdout)
        self.assertIn("unknown metric 'contrast'", a.stderr + a.stdout)

    def test_the_message_names_what_can_be_counted(self) -> None:
        a, _ = self.run_with_profile(
            '.moodprofile typo@1\n\n[require]\ncontrast >= 4.5 "WCAG 2.2 asks for 4.5:1"\n'
        )
        text = a.stderr + a.stdout
        for noun in ("refs", "colors", "tags.", "by."):
            self.assertIn(noun, text)


if __name__ == "__main__":
    unittest.main()
