"""Every rule in the grammar can fire, and every rule can stay quiet.

A profile language is only honest if each construct has a test that makes it
fail — otherwise a typo in a rule name silently passes every board. These boards
are built in code so the trigger is one obvious line away from the assertion.
"""

from __future__ import annotations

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

BASE = """mood/1 t

[meta]
title Test

[brief]
intent quiet depth

[refs]
r1 text @0,0 400x300 - by=human tags=form "a sheet"
r2 color @400,0 400x300 #EFE6D8 by=human tags=ground "paper"
r3 color @0,300 400x300 #9E3B2E by=llm tags=accent "red"
"""


def board(text: str = BASE) -> moodfmt.Board:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "b.mood"
        p.write_text(text)
        return moodfmt.load(p)


def findings(profile_text: str, text: str = BASE) -> list[moodprofile.Finding]:
    return moodprofile.evaluate(board(text), moodprofile.parse_profile(profile_text))


class RequireMetrics(unittest.TestCase):
    def test_refs_fires_and_clears(self) -> None:
        self.assertEqual(len(findings("require refs >= 3")), 0)
        self.assertEqual(len(findings("require refs >= 4")), 1)

    def test_colors_counts_only_colour_refs(self) -> None:
        self.assertEqual(len(findings("require colors <= 2")), 0)
        self.assertEqual(len(findings("require colors <= 1")), 1)

    def test_tagged_refs(self) -> None:
        self.assertEqual(len(findings("require tags.anti >= 1")), 1)
        self.assertEqual(len(findings("require tags.ground >= 1")), 0)

    def test_human_refs(self) -> None:
        self.assertEqual(len(findings("require by.human >= 2")), 0)
        self.assertEqual(len(findings("require by.human >= 3")), 1)

    def test_exact_counts(self) -> None:
        self.assertEqual(len(findings("require refs = 3")), 0)
        self.assertEqual(len(findings("require refs = 2")), 1)


class RequireNotes(unittest.TestCase):
    def test_every_ref_needs_a_note(self) -> None:
        text = BASE.replace('"red"', "")
        self.assertEqual([f.subject for f in findings("require note all", text)], ["r3"])

    def test_refs_only_leaves_groups_alone(self) -> None:
        text = BASE + """
[groups]
g1 pair r1,r2
"""
        self.assertEqual(len(findings("require note refs", text)), 0)

    def test_groups_need_a_note_too(self) -> None:
        text = BASE + """
[groups]
g1 pair r1,r2
"""
        fired = findings("require note groups", text)
        self.assertEqual([f.subject for f in fired], ["g1"])


class Forbid(unittest.TestCase):
    def test_tag(self) -> None:
        text = BASE.replace("tags=accent", "tags=accent,gradient")
        fired = findings('forbid tag gradient "the 2021 tell"', text)
        self.assertEqual([f.subject for f in fired], ["r3"])
        self.assertIn("the 2021 tell", fired[0].message)

    def test_kind(self) -> None:
        fired = findings("forbid kind text")
        self.assertEqual([f.subject for f in fired], ["r1"])

    def test_target(self) -> None:
        fired = findings("forbid target EFE6D8")
        self.assertEqual([f.subject for f in fired], ["r2"])

    def test_brief_word(self) -> None:
        fired = findings('forbid brief quiet "says nothing"')
        self.assertEqual([f.subject for f in fired], ["intent"])

    def test_word_in_a_note(self) -> None:
        fired = findings('forbid word paper "a metaphor, not a colour"')
        self.assertEqual([f.subject for f in fired], ["r2"])

    def test_clean_board_produces_nothing(self) -> None:
        self.assertEqual(findings('forbid tag gradient\nforbid kind video'), [])


class ParseErrors(unittest.TestCase):
    def bad(self, text: str) -> str:
        with self.assertRaises(moodfmt.MoodError) as ctx:
            moodprofile.parse_profile(text)
        return str(ctx.exception)

    def test_unknown_section(self) -> None:
        self.assertIn("unknown section", self.bad("[opinions]\nrefs >= 2"))

    def test_unknown_comparison(self) -> None:
        self.assertIn("comparison", self.bad("require refs >> 2"))

    def test_empty_profile(self) -> None:
        self.assertIn("no rules", self.bad("# just a comment\n"))

    def test_unknown_metric_fires_at_evaluation_not_parse(self) -> None:
        rules = moodprofile.parse_profile("require loudness >= 2")
        with self.assertRaises(moodfmt.MoodError):
            moodprofile.evaluate(board(), rules)

    def test_reason_is_optional(self) -> None:
        (rule,) = moodprofile.parse_profile("require refs >= 2")
        self.assertEqual(rule.reason, "")

    def test_reason_with_spaces_and_quotes_is_kept_whole(self) -> None:
        (rule,) = moodprofile.parse_profile('require refs >= 2 "six is the floor, "really""')
        self.assertIn("six is the floor", rule.reason)


class SchemaRoundTrip(unittest.TestCase):
    def test_json_is_serialisable_and_stable(self) -> None:
        import json

        import review_formats

        r = review_formats.build_review(
            ROOT / "tests/fixtures/studio/main.mood",
            ROOT / "tests/fixtures/studio/red.mood",
            ROOT / "tests/fixtures/studio/brand.moodprofile",
            render=False,
        )
        a = json.dumps(r.to_json(), sort_keys=True)
        b = json.dumps(review_formats.build_review(
            ROOT / "tests/fixtures/studio/main.mood",
            ROOT / "tests/fixtures/studio/red.mood",
            ROOT / "tests/fixtures/studio/brand.moodprofile",
            render=False,
        ).to_json(), sort_keys=True)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
