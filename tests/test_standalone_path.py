"""The standalone path and the pipeline path must give the same answer.

A designer with no git gets a checklist. CI gets an exit code and JSON. If the
two disagree, the tool is lying to one of them, so the test drives both from a
directory that is not a repository at all.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
sys.path.insert(0, str(ROOT / "moodboard"))
sys.path.insert(0, str(ROOT / "tests"))
from _layout import doc as doc_path, studio as _studio_dir  # noqa: E402

STUDIO = _studio_dir()
FIX = ROOT / "tests" / "fixtures" / "studio"

CASES = [
    (STUDIO / "boards" / "invitation.mood", STUDIO / "design" / "brand.moodprofile", 0),
    (STUDIO / "boards" / "doser.mood", STUDIO / "design" / "hardware.moodprofile", 0),
    (FIX / "green.mood", STUDIO / "design" / "brand.moodprofile", 0),
    (FIX / "red.mood", STUDIO / "design" / "brand.moodprofile", 4),
]


def run(args: list[str], cwd: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([PY, *args], capture_output=True, text=True, cwd=cwd or ROOT)


class ChecklistTests(unittest.TestCase):
    def test_it_tells_you_what_to_fix(self) -> None:
        proc = run(["moodboard/moodreview.py", "checklist", str(FIX / "red.mood"), "--profile", str(STUDIO / "design" / "brand.moodprofile")])
        self.assertEqual(proc.returncode, 4, proc.stderr)
        self.assertIn("[ ] 1.", proc.stdout)
        self.assertIn("3 point(s) to fix", proc.stdout)
        for needle in ("gradient", "elegant", "a ref without words is a picture"):
            self.assertIn(needle, proc.stdout)

    def test_a_good_board_gets_a_clean_sheet(self) -> None:
        proc = run(["moodboard/moodreview.py", "checklist", str(FIX / "green.mood"), "--profile", str(STUDIO / "design" / "brand.moodprofile")])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("[ ]", proc.stdout)
        self.assertIn("Nothing to fix", proc.stdout)

    def test_every_rule_becomes_a_question_with_its_reason(self) -> None:
        profile = STUDIO / "design" / "brand.moodprofile"
        proc = run(["moodboard/moodreview.py", "checklist", str(FIX / "green.mood"), "--profile", str(profile)])
        reasons = [ln.split('"')[1] for ln in profile.read_text().splitlines() if '"' in ln and not ln.startswith(".moodprofile")]
        for reason in reasons:
            self.assertIn(reason, proc.stdout)

    def test_it_works_with_no_repository_around_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse((Path(tmp) / ".git").exists())
            proc = run(
                [str(ROOT / "moodboard" / "moodreview.py"), "checklist",
                 str(FIX / "red.mood"), "--profile", str(STUDIO / "design" / "brand.moodprofile")],
                cwd=tmp,
            )
            self.assertEqual(proc.returncode, 4, proc.stderr)


class ParityTests(unittest.TestCase):
    def test_checklist_and_gate_agree_on_every_board(self) -> None:
        for board, profile, expected in CASES:
            with self.subTest(board=board.name):
                gate = run(["moodboard/tools/check.py", str(board), "--profile", str(profile), "--json"])
                sheet = run(["moodboard/moodreview.py", "checklist", str(board), "--profile", str(profile)])
                self.assertEqual(gate.returncode, expected, gate.stdout[-400:])
                self.assertEqual(sheet.returncode, expected, sheet.stdout[-400:])

    def test_gate_json_lists_findings_as_data(self) -> None:
        proc = run(["moodboard/tools/check.py", str(FIX / "red.mood"), "--profile", str(STUDIO / "design" / "brand.moodprofile"), "--json"])
        self.assertEqual(proc.returncode, 4)
        report = json.loads(proc.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["exit"], 4)
        findings = report["boards"][0]["findings"]
        self.assertEqual(len(findings), 3)
        for key in ("path", "line", "rule", "message"):
            self.assertIn(key, findings[0])
        self.assertEqual(sorted(f["line"] for f in findings), [0, 12, 12])

    def test_gate_json_is_empty_and_ok_when_clean(self) -> None:
        proc = run(["moodboard/tools/check.py", str(FIX / "green.mood"), "--profile", str(STUDIO / "design" / "brand.moodprofile"), "--json"])
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["boards"][0]["findings"], [])


class GeneratedDocs(unittest.TestCase):
    def test_one_numbered_line_per_rule(self) -> None:
        import moodprofile

        board, profile = STUDIO / "boards" / "invitation.mood", STUDIO / "design" / "brand.moodprofile"
        rules = moodprofile.parse_profile(profile.read_text(), str(profile))
        proc = run(["moodboard/moodreview.py", "checklist", str(board), "--profile", str(profile)])
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("[x] ") or ln.startswith("[ ] ")]
        self.assertEqual(len(lines), len(rules))
        numbers = [int(ln[4:].split(".")[0]) for ln in lines]
        self.assertEqual(numbers, list(range(1, len(rules) + 1)))

    def test_the_published_checklist_is_current(self) -> None:
        """docs/moodboard-checklist.md is output, not prose: regenerate or fail."""
        proc = run(
            [
                "moodboard/moodreview.py",
                "checklist",
                "examples/studio/boards/invitation.mood",
                "--profile",
                "examples/studio/design/brand.moodprofile",
            ]
        )
        page = doc_path("moodboard-checklist.md").read_text()
        # An opener may carry a language (`text`), so what follows the fence is the
        # info string on its own line; drop it before comparing with the output.
        blocks = [re.sub(r"\A[A-Za-z0-9_+.-]*\n", "", b.strip("\n")) for b in page.split("```")]
        published = [b for b in blocks if b.startswith("Checklist — ")]
        self.assertEqual(len(published), 1, "the page should carry exactly one generated block")
        self.assertEqual(published[0], proc.stdout.strip("\n"), "regenerate docs/moodboard-checklist.md")


if __name__ == "__main__":
    unittest.main()
