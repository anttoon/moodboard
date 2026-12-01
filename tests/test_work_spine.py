"""The spine: what the board is for, and the one objection rounds make possible.

`[work]` is optional and additive. A board that does not use it must serialize
byte-identically — that is the acceptance line, not a nicety — and a board that
does use it must be able to fail validation for the right reasons.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for sub in ("moodboard", "moodboard/tools"):
    sys.path.insert(0, str(ROOT / sub))

import moodfmt  # noqa: E402
import moodprofile  # noqa: E402
import reviewer  # noqa: E402

BASE = """mood/1 invite

[meta]
title Invite

[brief]
intent an invitation worth sending, with depth behind the type

{work}[refs]
r1 text @0,0 400x300 - by=human tags=form "one sheet, generous margins"
r2 text @400,0 400x300 - by=human tags=copy "date, place, by when, in plain words"
"""

GOOD_WORK = """[work]
direction quiet, printed, no celebration graphics
target one A5 card, front and back; screen and print
bar she sends it without editing a word
rounds 3

"""


def parse(text: str) -> moodfmt.Board:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "b.mood"
        p.write_text(text)
        return moodfmt.load(p)


class Parsing(unittest.TestCase):
    def test_round_trip(self) -> None:
        text = BASE.format(work=GOOD_WORK)
        board = parse(text)
        self.assertEqual(board.work["bar"], "she sends it without editing a word")
        self.assertEqual(moodfmt.serialize(board), text)

    def test_absent_block_changes_nothing(self) -> None:
        text = BASE.format(work="")
        board = parse(text)
        self.assertEqual(board.work, {})
        self.assertEqual(moodfmt.serialize(board), text)

    def test_the_digest_carries_the_spine(self) -> None:
        out = moodfmt.brief(parse(BASE.format(work=GOOD_WORK)))
        self.assertIn("the work (what done means here):", out)
        self.assertIn("bar: she sends it without editing a word", out)

    def test_it_sits_between_brief_and_refs(self) -> None:
        text = BASE.format(work=GOOD_WORK)
        self.assertLess(text.index("[brief]"), text.index("[work]"))
        self.assertLess(text.index("[work]"), text.index("[refs]"))


class Validation(unittest.TestCase):
    def bad(self, work: str) -> str:
        with self.assertRaises(moodfmt.MoodError) as ctx:
            parse(BASE.format(work=work))
        return str(ctx.exception)

    def test_target_is_required(self) -> None:
        work = GOOD_WORK.replace("target one A5 card, front and back; screen and print\n", "")
        self.assertIn("has no target", self.bad(work))

    def test_a_bar_is_a_sentence(self) -> None:
        work = GOOD_WORK.replace(
            "bar she sends it without editing a word",
            "bar " + " ".join(["word"] * 15),
        )
        self.assertIn("15 words", self.bad(work))

    def test_rounds_is_a_number(self) -> None:
        self.assertIn("whole number", self.bad(GOOD_WORK.replace("rounds 3", "rounds three")))


class ProfileAndReviewer(unittest.TestCase):
    def test_a_profile_can_reach_the_spine(self) -> None:
        board = parse(BASE.format(work=GOOD_WORK.replace("quiet, printed", "quiet, premium")))
        rules = moodprofile.parse_profile('forbid phrase premium "say what is good, not how it feels"')
        findings = moodprofile.evaluate(board, rules)
        self.assertEqual([f.subject for f in findings], ["direction"])

    def test_the_same_rule_reads_the_brief(self) -> None:
        text = BASE.format(work=GOOD_WORK).replace("depth behind the type", "a premium feel")
        rules = moodprofile.parse_profile('forbid phrase premium "say what is good"')
        self.assertEqual([f.subject for f in moodprofile.evaluate(parse(text), rules)], ["intent"])

    def test_rounds_without_evidence_is_an_objection(self) -> None:
        v = reviewer.StubReviewer().review(parse(BASE.format(work=GOOD_WORK)), [])
        self.assertEqual([f.rule for f in v.findings], ["verdict.self"])

    def test_a_round_that_left_a_trace_is_accepted(self) -> None:
        text = BASE.format(work=GOOD_WORK).replace("tags=form", "tags=form,round")
        v = reviewer.StubReviewer().review(parse(text), [])
        self.assertEqual(v.findings, [])

    def test_one_round_needs_no_record(self) -> None:
        v = reviewer.StubReviewer().review(parse(BASE.format(work=GOOD_WORK.replace("rounds 3", "rounds 1"))), [])
        self.assertEqual(v.findings, [])


if __name__ == "__main__":
    unittest.main()
