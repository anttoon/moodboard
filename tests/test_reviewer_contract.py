"""A reviewer is an adapter with an output shape, and it fails closed.

Two things are being tested. First, that the stub objects to exactly the thing a
board does wrong — one deliberately broken board per heuristic, so a threshold
that drifts is caught here rather than in someone's review. Second, that a model
reviewer that misbehaves produces *no* objections and never a crash: the seam is
only safe if its failure mode is silence.

`green.mood` is the tuning case. It is a board considered good; the stub must
approve it. When it does not, the heuristic is wrong, not the board.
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
import reviewer_llm  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "studio"
PROFILE = ROOT / "examples" / "studio" / "design" / "brand.moodprofile"

BASE = """mood/1 t

[meta]
title T

[brief]
intent a page that holds one sentence

[refs]
r1 text @0,0 400x300 - by=human tags=form "one sheet, wide margins, nothing to scroll"
r2 text @400,0 400x300 - by=human tags=copy "date, place, by when, in plain words"
r3 text @0,300 400x300 - by=llm tags=type "serif with a cut edge, no script"
"""


def board(text: str = BASE) -> moodfmt.Board:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "b.mood"
        p.write_text(text)
        return moodfmt.load(p)


def stub(text: str = BASE) -> reviewer.Verdict:
    return reviewer.StubReviewer().review(board(text), [])


class OneBoardPerHeuristic(unittest.TestCase):
    def rules(self) -> list[str]:
        return [f.rule for f in stub().findings]

    def test_a_good_board_gets_no_objection(self) -> None:
        self.assertEqual(self.rules(), [])
        self.assertEqual(stub().state, "approved")

    def test_intent_without_a_verb(self) -> None:
        v = stub(BASE.replace("intent a page that holds one sentence", "intent quiet, roomy, soft"))
        self.assertEqual([f.rule for f in v.findings], ["bar.unobservable"])
        self.assertIn("quiet, roomy, soft", v.findings[0].message)

    def test_brief_leaning_on_a_taste_word(self) -> None:
        v = stub(BASE.replace("[refs]", "material modern oak\n\n[refs]"))
        self.assertEqual([f.rule for f in v.findings], ["brief.abstraction"])
        self.assertIn("modern", v.findings[0].message)

    def test_every_ref_from_the_model(self) -> None:
        v = stub(BASE.replace("by=human", "by=llm"))
        self.assertEqual([f.rule for f in v.findings], ["refs.monoculture"])

    def test_two_refs_that_say_the_same_thing(self) -> None:
        text = BASE.replace('"serif with a cut edge, no script"', '"date, place, by when, in plain words"')
        v = stub(text)
        self.assertEqual([f.rule for f in v.findings], ["refs.redundant"])
        self.assertIn("r3", v.findings[0].subject)

    def test_a_verb_in_a_taste_word_is_not_a_taste_word(self) -> None:
        """"needs a manual to clean" is a verb; objecting to it would be noise."""
        v = stub(BASE.replace("nothing to scroll", "nothing a man needs to clean"))
        self.assertEqual(v.findings, [])


class CombinedReviewTests(unittest.TestCase):
    def review(self, board_path: Path):
        import review_formats

        return review_formats.build_review(
            FIX / "main.mood", board_path, PROFILE, "boards/invitation.mood", "t", "b",
            render=False, reviewer=reviewer.StubReviewer(),
        )

    def test_red_gets_both_kinds_of_objection(self) -> None:
        r = self.review(FIX / "red.mood")
        self.assertEqual(len(r.findings), 3)
        self.assertGreaterEqual(len(r.reviewer_findings), 1)
        self.assertEqual(r.verdict, "changes-requested")
        self.assertEqual(r.reviewer, "stub@1")

    def test_green_is_approved_by_both(self) -> None:
        r = self.review(FIX / "green.mood")
        self.assertEqual(r.findings, [])
        self.assertEqual(r.reviewer_findings, [])
        self.assertEqual(r.verdict, "approved")
        self.assertEqual(r.reviewer_state, "approved")

    def test_the_reviewer_is_advisory_in_the_text(self) -> None:
        md = self.review(FIX / "red.mood").to_markdown()
        self.assertIn("stub@1", md)
        self.assertIn("the profile is the gate", md.lower())

    def test_json_carries_both_verdicts(self) -> None:
        data = self.review(FIX / "red.mood").to_json()
        self.assertEqual(data["verdict"], "changes-requested")
        self.assertEqual(data["reviewer"]["state"], "changes_requested")
        self.assertTrue(data["reviewer"]["findings"])


class ModelReviewerFailsClosed(unittest.TestCase):
    def run_cmd(self, script: str, name: str = "llm") -> reviewer.Verdict:
        rv = reviewer_llm.CommandReviewer(f"python3 -c {_quote(script)}", name=name)
        return rv.review(board(), [])

    def test_garbage_output_falls_back_to_the_stub(self) -> None:
        v = self.run_cmd("print('I think it is fine, actually')")
        self.assertEqual(v.state, "approved")
        self.assertIn("model reviewer unavailable", v.body)
        self.assertEqual(v.reviewer, "stub@1")

    def test_non_zero_exit_falls_back(self) -> None:
        v = self.run_cmd("import sys; print('boom'); sys.exit(3)")
        self.assertIn("exited 3", v.body)

    def test_a_contradiction_is_rejected(self) -> None:
        v = self.run_cmd(
            "import json;print(json.dumps({'state':'approved','findings':[{'message':'x','line':1}]}))"
        )
        self.assertIn("unusable", v.body)
        self.assertEqual(v.findings, [])

    def test_a_finding_without_a_message_is_rejected(self) -> None:
        v = self.run_cmd("import json;print(json.dumps({'state':'changes_requested','findings':[{'line':3}]}))")
        self.assertIn("no message", v.body)

    def test_a_valid_answer_is_used_as_is(self) -> None:
        v = self.run_cmd(
            "import json;print(json.dumps({'state':'changes_requested','body':'too vague',"
            "'findings':[{'line':12,'rule':'refs.vague','subject':'r2','message':'no numbers'}]}))"
        )
        self.assertEqual(v.reviewer, "llm")
        self.assertEqual(v.state, "changes_requested")
        self.assertEqual(v.findings[0].line, 12)


def _quote(script: str) -> str:
    import shlex

    return shlex.quote(script)


if __name__ == "__main__":
    unittest.main()
