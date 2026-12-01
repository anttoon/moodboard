"""One review, four surfaces: they must not disagree.

The HTML packet, the markdown a PR comment carries, the inline comments GitHub
anchors, and the JSON a bot branches on are all views of the same `Review`. If
any two of them say different things about the same board, this file fails.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "moodboard"))

import moodfmt  # noqa: E402
import moodprofile  # noqa: E402
import review_formats  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "studio"
MAIN, RED, GREEN = FIX / "main.mood", FIX / "red.mood", FIX / "green.mood"
PROFILE = FIX / "brand.moodprofile"


def review(new=RED, old=MAIN, render=False) -> review_formats.Review:
    return review_formats.build_review(
        old, new, PROFILE, "boards/invitation.mood", "Invitation board", "feat/headline-depth", render=render
    )


class ShapeTests(unittest.TestCase):
    def test_findings_are_the_profile_verdict(self) -> None:
        r = review()
        self.assertEqual(len(r.findings), 3)
        self.assertEqual(r.verdict, "changes-requested")
        self.assertFalse(r.clean)

    def test_clean_board_approves(self) -> None:
        r = review(new=GREEN)
        self.assertEqual(r.verdict, "approved")
        self.assertEqual(r.check_state, "passed")

    def test_findings_come_out_in_a_stable_order(self) -> None:
        a = [f.message for f in review().findings]
        b = [f.message for f in review().findings]
        self.assertEqual(a, b)
        self.assertEqual([f.line for f in review().findings], sorted(f.line for f in review().findings))

    def test_diff_describes_the_change_in_design_terms(self) -> None:
        kinds = {(c.kind, c.ref_id) for c in review().diff.changes}
        self.assertIn(("edited", "r2"), kinds)
        self.assertTrue(any(c.ref_id == "intent" for c in review().diff.brief))


class JsonTests(unittest.TestCase):
    def test_json_round_trips(self) -> None:
        data = json.loads(json.dumps(review().to_json()))
        self.assertEqual(data["verdict"], "changes-requested")
        self.assertEqual(len(data["findings"]), 3)
        self.assertEqual(data["findings"][0]["rule"], "forbid brief elegant")

    def test_json_and_html_agree_on_the_count(self) -> None:
        r = review(render=True)
        data = r.to_json()
        self.assertEqual(len(data["findings"]), r.to_html().count("class='fmsg'"))


class MarkdownTests(unittest.TestCase):
    def test_markdown_names_every_finding(self) -> None:
        md = review().to_markdown()
        for f in review().findings:
            self.assertIn(f.rule, md)
        self.assertIn("Changes requested", md)

    def test_markdown_carries_the_reason_not_just_the_rule(self) -> None:
        self.assertIn("a word that means nothing to a builder", review().to_markdown())

    def test_markdown_escapes_table_pipes(self) -> None:
        md = review().to_markdown()
        rows = [ln for ln in md.splitlines() if ln.startswith("| `")]
        for row in rows:
            self.assertEqual(row.count("|"), 4, row)


class GithubTests(unittest.TestCase):
    def test_verdict_is_a_request_for_changes(self) -> None:
        payload = review().to_github()
        self.assertEqual(payload["event"], "REQUEST_CHANGES")
        self.assertEqual(payload["verdict"], "changes-requested")

    def test_inline_comments_anchor_to_the_lines_with_findings(self) -> None:
        payload = review().to_github()
        self.assertEqual([c["line"] for c in payload["comments"]], [12, 12])
        self.assertTrue(all(c["path"] == "boards/invitation.mood" for c in payload["comments"]))

    def test_brief_findings_live_in_the_body_not_in_a_line_comment(self) -> None:
        payload = review().to_github()
        self.assertIn("forbid brief elegant", payload["body"])
        self.assertNotIn("brief elegant", " ".join(c["body"] for c in payload["comments"]))

    def test_clean_review_approves_with_no_comments(self) -> None:
        payload = review(new=GREEN).to_github()
        self.assertEqual(payload["event"], "APPROVE")
        self.assertEqual(payload["comments"], [])


class HtmlTests(unittest.TestCase):
    def test_render_fills_every_placeholder(self) -> None:
        r = review(render=True)
        page = r.to_html()
        leftovers = [tok for tok in page.split("{") if tok.split("}")[0].isidentifier()]
        self.assertEqual(leftovers, [])
        self.assertIn("Invitation board", page)
        self.assertIn("Changes requested", page)

    def test_render_escapes_board_text(self) -> None:
        self.assertNotIn("<script>alert", review(render=True).to_html())

    def test_board_frames_are_inlined(self) -> None:
        page = review(render=True).to_html()
        self.assertEqual(page.count("<iframe srcdoc="), 2)

    def test_html_without_rendering_is_an_error_not_a_blank_page(self) -> None:
        with self.assertRaises(ValueError):
            review().to_html()


if __name__ == "__main__":
    unittest.main()
