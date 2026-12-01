"""A board for a physical product, not a screen.

The case: a bench doser — printed shell, turned dial, a bore that decides the
dose, a BOM that has to come in under 38 EUR. Nothing about it is a pixel, and
everything about the board still applies: refs, notes, a brief, a profile, a
review. What changes is *what the notes have to carry* — the process, the
tolerance, the budget — because those, not the palette, decide whether it can be
built.

If this file ever needs a screen to make sense, the format has failed at being
medium-agnostic and this test should fail with it.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "moodboard"))

import moodfmt  # noqa: E402
import moodprofile  # noqa: E402

# The engine's own module object, so MoodError identity matches what it raises
# (a second import path would create a second class with the same name).
moodfmt = moodprofile.moodfmt

STUDIO = ROOT / "examples" / "studio"
BOARD = STUDIO / "boards" / "doser.mood"
PROFILE = STUDIO / "design" / "hardware.moodprofile"
PY = sys.executable


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([PY, *args], capture_output=True, text=True, cwd=ROOT)


class TheBoardIsAPhysicalProduct(unittest.TestCase):
    def setUp(self) -> None:
        self.board = moodfmt.load(BOARD)

    def test_it_validates_and_is_canonical(self) -> None:
        self.assertEqual(run("moodboard/moodfmt.py", "validate", str(BOARD)).returncode, 0)
        self.assertEqual(run("moodboard/moodfmt.py", "fmt", "--check", str(BOARD)).returncode, 0)

    def test_the_brief_names_the_three_numbers_that_decide_the_build(self) -> None:
        for key in ("process", "tolerance", "budget"):
            self.assertTrue(self.board.brief.get(key), f"brief is missing {key}")

    def test_the_digest_a_model_builds_from_carries_them(self) -> None:
        out = run("moodboard/moodfmt.py", "brief", str(BOARD)).stdout
        self.assertIn("auger bore 12 H7", out)
        self.assertIn("38 EUR BOM", out)
        self.assertIn("printed in two halves", out)

    def test_colour_refs_are_material_calls_not_hex_dumps(self) -> None:
        shells = [r for r in self.board.refs if "shell" in r.tags]
        self.assertTrue(shells)
        for r in shells:
            self.assertIn("PETG", r.note.upper())

    def test_it_renders_static_without_a_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "hw.html"
            proc = run("moodboard/moodview.py", str(BOARD), "-o", str(out), "--mode", "static")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            page = out.read_text()
        self.assertEqual(page.count('class="ref'), 7)
        self.assertNotIn("<script", page)

    def test_json_export_keeps_the_brief(self) -> None:
        """The canvas export is lossy by design; the review is the machine format."""
        import review_formats

        data = review_formats.build_review(
            BOARD, BOARD, PROFILE, str(BOARD), "Doser", "main", render=False
        ).to_json()
        self.assertEqual(data["brief"]["tolerance"].split(";")[0], "hopper seat +0.2/-0.0 mm so it seals without a gasket")
        self.assertIn("budget", data["brief"])

    def test_the_canvas_export_is_honest_about_being_lossy(self) -> None:
        proc = run("moodboard/moodfmt.py", "json", str(BOARD))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        canvas = json.loads(proc.stdout)
        self.assertEqual(len(canvas["nodes"]), 7)
        self.assertNotIn("brief", canvas)


class TheProfileHoldsItToThat(unittest.TestCase):
    def test_the_shipping_board_is_clean(self) -> None:
        proc = run("moodboard/moodreview.py", "check", str(BOARD), "--profile", str(PROFILE))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_a_render_first_board_is_refused(self) -> None:
        """The failure mode this profile exists for: prettier, less buildable."""
        text = BOARD.read_text()
        text = text.replace(
            'r4 color @0,300 420x280 #B9BDC0 by=llm tags=metal ',
            'r4 color @0,300 420x280 #B9BDC0 by=llm tags=metal,render ',
        )
        text = text.replace(
            'r6 text @880,300 420x280 - by=human tags=nogo "not: LED ring, app pairing, glass hopper, chrome body, a logo bigger than the dial"',
            "r6 text @880,300 420x280 - by=human tags=nogo",
        )
        text = text.replace("budget 38 EUR BOM at 250 units", "budget premium, 38 EUR BOM at 250 units")
        text = text.replace("it should look handled", "it should look beautiful")
        rules = moodprofile.parse_profile(PROFILE.read_text(), str(PROFILE))
        findings = moodprofile.evaluate(moodfmt.parse(text, str(BOARD)), rules)
        got = {(f.rule, f.subject) for f in findings}
        self.assertEqual(
            got,
            {
                ("forbid tag render", "r4"),
                ("require note all", "r6"),
                ("forbid word beautiful", "r4"),
                ("forbid brief premium", "budget"),
            },
        )
        anchored = [f for f in findings if f.subject.startswith("r")]
        self.assertTrue(all(f.line for f in anchored), "a finding about a ref should name its line")
        brief = [f for f in findings if f.subject == "budget"]
        self.assertEqual([f.line for f in brief], [0], "the brief has a section, not a line")

    def test_the_rules_say_why(self) -> None:
        rules = moodprofile.parse_profile(PROFILE.read_text(), str(PROFILE))
        self.assertTrue(all(r.reason for r in rules), "a rule without a reason is a rule nobody will follow")

    def test_costing_a_physical_board_is_a_review_like_any_other(self) -> None:
        import review_formats

        r = review_formats.build_review(BOARD, BOARD, PROFILE, str(BOARD), "Doser v3", "feat/doser", render=False)
        data = json.loads(json.dumps(r.to_json()))
        self.assertTrue(data["clean"])
        self.assertEqual(data["changes"], [])
        self.assertIn("auger bore", BOARD.read_text())


class TheGrammarLetPhysicalWordsIn(unittest.TestCase):
    def test_unknown_brief_keys_still_fail(self) -> None:
        text = BOARD.read_text().replace("tolerance ", "tolerence ")
        with self.assertRaises(moodfmt.MoodError) as ctx:
            moodfmt.parse(text, str(BOARD))
        self.assertIn("tolerence", str(ctx.exception))

    def test_a_board_without_a_process_is_not_made_worse_by_the_parser(self) -> None:
        text = "\n".join(line for line in BOARD.read_text().splitlines() if not line.startswith("process "))
        board = moodfmt.parse(text, "no-process.mood")
        self.assertNotIn("process", board.brief)
        self.assertEqual(len(board.refs), 7)


if __name__ == "__main__":
    unittest.main()
