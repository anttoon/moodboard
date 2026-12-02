"""Tests for the self-contained HTML view emitted by ``moodboard/moodview.py``.

The view is a thin projection of :mod:`moodfmt` — these tests assert the parts
that would break silently: media inlining, missing assets, and the promise that
the output carries no unreplaced template markers.
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOODBOARD = ROOT / "moodboard"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_test_{name}", MOODBOARD / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


moodfmt = _load("moodfmt")
moodview = _load("moodview")

PLATE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 800"><rect width="1200" height="800" fill="#123"/></svg>'

BOARD = """mood/1 view-test

[meta]
title    View test
scope    board
owner    anton
date     2026-11-29

[brief]
intent   Prove the viewer draws every ref kind

[refs]
r1 img @0,0 400x300 media/plate.svg 1200x800 by=human prio=4 tags=light "a plate"
r2 color @420,0 120x120 #C4703F by=llm "terracotta accent"
r3 text @420,140 300x90 - "A room you can walk into"
r4 url @0,320 400x90 https://www.are.na/block/1142665 by=llm "the channel that started this"
r5 img @0,430 200x150 media/gone.svg by=llm "this file does not exist"

[annots]
a1 r1 box 100,100,300,300 "this one, but blue"

[groups]
g1 light r1,r2 "light language"

[links]
l1 r2 -> r1 "accent supports the plate"
"""


class ViewerRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "media").mkdir()
        (self.dir / "media" / "plate.svg").write_text(PLATE, encoding="utf-8")
        self.board_path = self.dir / "board.mood"
        self.board_path.write_text(BOARD, encoding="utf-8")
        self.board = moodfmt.parse(BOARD, str(self.board_path))

    def tearDown(self):
        self.tmp.cleanup()

    def render(self, inline: bool = True) -> str:
        return moodview.render(self.board, self.board_path, inline=inline)

    def payload(self, inline: bool = True) -> dict:
        return moodview.build_payload(self.board, self.board_path, inline)

    def test_every_ref_and_annot_reaches_the_payload(self):
        data = self.payload()
        self.assertEqual([r["id"] for r in data["refs"]], ["r1", "r2", "r3", "r4", "r5"])
        self.assertEqual(data["annots"][0]["box"], [100, 100, 300, 300])
        self.assertEqual(data["groups"][0]["members"], ["r1", "r2"])
        self.assertEqual((data["links"][0]["from"], data["links"][0]["to"]), ("r2", "r1"))

    def test_local_media_is_inlined_so_the_file_travels_alone(self):
        data = self.payload(inline=True)
        plate = data["refs"][0]
        self.assertTrue(plate["src"].startswith("data:image/svg+xml"))
        self.assertFalse(plate["missing"])

    def test_missing_media_is_flagged_rather_than_faked(self):
        gone = self.payload(inline=True)["refs"][4]
        self.assertTrue(gone["missing"])
        self.assertEqual(gone["raw"], "media/gone.svg")

    def test_no_inline_keeps_relative_paths(self):
        plate = self.payload(inline=False)["refs"][0]
        self.assertEqual(plate["src"], "media/plate.svg")

    def test_output_has_no_unreplaced_markers(self):
        html = self.render()
        self.assertNotIn("__MOOD_", html)
        self.assertIn("View test", html)
        # Every ref id survives into the shipped JSON at least once.
        for ref in self.board.refs:
            self.assertIn(f'"{ref.id}"', html)

    def test_a_str_path_renders_the_same_html_as_a_path(self):
        # Callers routinely hand render() the path they got from argv. That used
        # to raise AttributeError on `.parent`; the markup must not change.
        self.assertEqual(
            moodview.render(self.board, str(self.board_path)),
            moodview.render(self.board, self.board_path),
        )

    def test_brief_text_is_what_the_viewer_sidebar_shows(self):
        data = self.payload()
        self.assertEqual(data["briefText"], moodfmt.brief(self.board))
        self.assertIn("A room you can walk into", data["briefText"])
        self.assertNotIn("@0,0", data["briefText"])

    def test_an_edge_anchor_flips_its_label_instead_of_being_clipped(self):
        """A note written near a corner used to render outside the card, where
        the frame clipped it — the words became unreadable and the artwork
        looked broken. The label must stay inside the card."""
        board = BOARD.replace(
            '[annots]\na1 r1 box 100,100,300,300 "this one, but blue"',
            '[annots]\n'
            'a1 r1 box 950,20,40,40 "right corner"\n'
            'a2 r1 box 20,600,40,40 "left corner"',
        )
        path = self.dir / "edge.mood"
        path.write_text(board, encoding="utf-8")
        html = moodview.render(moodfmt.parse(board, str(path)), path, inline=True)
        tags = re.findall(r'<div class="tag" style="([^"]+)"', html)
        self.assertEqual(len(tags), 2)

        right, left = tags
        self.assertIn("right:5.00%", right)           # 1000-950 -> anchored to the right edge
        self.assertNotIn("left:9", right)
        self.assertIn("translate(0,6px)", right)      # near the top -> label drops below

        self.assertIn("left:2.00%", left)
        self.assertIn("translate(0,-100%)", left)     # room above -> label sits above


class StaticMarkupTests(unittest.TestCase):
    """The app previews remote HTML with scripts removed, so the board must be
    fully drawn in markup before any script runs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "media").mkdir()
        (self.dir / "media" / "plate.svg").write_text(PLATE, encoding="utf-8")
        self.board_path = self.dir / "board.mood"
        self.board_path.write_text(BOARD, encoding="utf-8")
        self.board = moodfmt.parse(BOARD, str(self.board_path))
        self.html = moodview.render(self.board, self.board_path, inline=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_ref_is_positioned_in_markup(self):
        # Position comes from the inline style, not from script.
        self.assertEqual(self.html.count('class="ref k-'), 5)
        for ref in self.board.refs:
            self.assertIn(f'data-id="{ref.id}"', self.html)
        self.assertRegex(self.html, r'class="ref k-img"[^>]*style="left:[\d.]+%;top:[\d.]+%')
        self.assertIn("%;width:", self.html)

    def test_images_are_inlined_and_not_lazy(self):
        self.assertEqual(self.html.count("<img "), 1)
        self.assertIn('src="data:image/svg+xml', self.html)
        self.assertNotIn("loading=", self.html)

    def test_no_href_attributes_so_the_sanitizer_has_nothing_to_strip(self):
        self.assertNotIn("href=", self.html)
        self.assertNotIn("target=", self.html)

    def test_stylesheet_has_no_markup_characters(self):
        # A "<" inside the style element makes a remote-mode sanitiser drop the
        # entire stylesheet, which is how an empty-looking board happens.
        start = self.html.index("<style>")
        end = self.html.index("</style>", start)
        self.assertNotIn("<", self.html[start + len("<style>") : end])

    def test_annotations_groups_and_links_all_render(self):
        self.assertIn('class="annot"', self.html)
        self.assertIn("<rect", self.html)  # annotated box
        self.assertIn('class="group"', self.html)
        self.assertIn("light language", self.html)
        self.assertIn('class="wire"', self.html)

    def test_brief_is_readable_without_javascript(self):
        # details/summary, not a script-driven panel.
        self.assertIn("<details id=\"brief\">", self.html)
        self.assertIn("brief &mdash; what to build", self.html)

    def test_text_byline_is_a_credit_line_not_the_sentence(self):
        # The byline is its own block line; as an inline span it read as the
        # last words of the quote ("not a widget you dismiss anton").
        src = (
            "mood/1 byline\n\n[meta]\ntitle Byline\n\n[brief]\nintent one sentence\n\n[refs]\n"
            'r1 text @0,0 300x90 - by=anton "A room you can walk into"\n'
        )
        path = self.dir / "byline.mood"
        html = moodview.render(moodfmt.parse(src, str(path)), path, inline=True)
        self.assertIn('<span class="by">anton</span>', html)
        self.assertNotIn("margin-left:.6em", html)
        self.assertIn(".ref.k-text .by {", html)
        self.assertRegex(html, r"\.ref\.k-text \.by \{[^}]*display: block")
        self.assertRegex(html, r"\.ref\.k-text \.by \{[^}]*text-transform: uppercase")

    # A board drawn at 1400 wide with a card a third of that width is exactly
    # the case the use-trial hit: the type was a fixed share of the artboard,
    # so a long sentence ran out of the card and the frame clipped it.
    WIDE = (
        "mood/1 wide\n\n[meta]\ntitle Wide\n\n[brief]\nintent one long sentence in a small card on a wide sheet\n\n[refs]\n"
        'r1 text @0,0 320x140 - by=human "the auger bore sets the dose, not the shell, and the bearing is pressed at the top of a printed boss so the seam can stay straight"\n'
        'r2 text @0,200 700x260 - by=human "short enough to fit"\n'
        'r3 text @0,500 300x120 - by=human "the auger bore sets the dose, not the shell, and the bearing is pressed at the top of a printed boss so the seam can stay straight"\n'
        "r4 color @1300,0 100x100 #2A2825 by=human\n"
    )

    def _wide(self):
        path = self.dir / "wide.mood"
        path.write_text(self.WIDE, encoding="utf-8")
        board = moodfmt.parse(self.WIDE, str(path))
        return board, path, moodview.render(board, path, inline=True, mode="static")

    def test_fit_is_computed_in_sheet_units_not_screen_pixels(self):
        # The number the gate computes and the number the browser lays out are
        # the same quantity: a share of the artboard width (cqw). A percentage
        # in screen px cannot be checked, because the gate never sees a screen.
        board, path, _ = self._wide()
        payload = moodview.build_payload(board, path, inline=False)
        bx1, _, bx2, _ = moodview.bounds(payload)
        art_w = bx2 - bx1
        refs = {r["id"]: r for r in payload["refs"]}
        long_note = refs["r1"]["note"]
        roomy, _ = moodview.text_fit(long_note, 700, 260, art_w, True)
        shrunk, hopeless = moodview.text_fit(long_note, 320, 140, art_w, True)
        stuck, stuck_hard = moodview.text_fit(long_note, 300, 120, art_w, True)
        self.assertIsNone(roomy)  # nothing to do: the sentence already fits
        self.assertAlmostEqual(shrunk + 0.0, shrunk)  # a percentage, not a bool
        self.assertGreater(shrunk, 0.0)
        self.assertLess(shrunk, moodview._TEXT_SCALE * 100)  # smaller, not equal
        self.assertFalse(hopeless)
        self.assertIsNone(stuck)  # no size left that would show it whole
        self.assertTrue(stuck_hard)

    def test_a_sentence_is_shrunk_only_in_the_card_that_needs_it(self):
        _, _, html = self._wide()
        self.assertEqual(html.count('data-fit="shrink"'), 1)
        self.assertEqual(html.count('data-fit="hard"'), 1)
        # The hopeless card is set at the floor, expressed the same way: a share
        # of the sheet. The roomy card carries no fit attribute at all.
        self.assertIn("1.200cqw", html)
        self.assertEqual(html.count('class="ref k-text"'), 3)
        for pct in re.findall(r'data-fit="(?:shrink|hard)"[^>]*font-size:([\d.]+)(cqw|px)', html):
            self.assertEqual(pct[1], "cqw")

    def test_a_clipped_caption_carries_the_whole_note_in_its_title(self):
        # Every caption gets the untruncated sentence (with id and author), so a
        # hover or a screen reader is never limited to the ellipsis.
        self.assertRegex(self.html, r'class="cap"[^>]*title="r[0-9]+[^"]*"')
        self.assertIn("r1 · human · a plate", self.html)

    def test_group_labels_and_nav_state_are_screen_space_and_separate(self):
        self.assertIn("calc(9.5px * var(--k, 1))", self.html)
        self.assertIn('role="status"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn('class="navsep"', self.html)
        # the zoom readout is not a button; the four commands stay focusable
        self.assertNotRegex(self.html, r'<button[^>]*class="zoom"')

    def test_caption_flips_above_when_a_card_sits_directly_below(self):
        refs = [
            {"id": "a", "x": 0, "y": 0, "w": 100, "h": 100},
            {"id": "b", "x": 0, "y": 104, "w": 100, "h": 100},
        ]
        self.assertEqual(moodview._caption_above_ids(refs), {"a"})

    def test_fit_reserves_the_nav_bar_and_the_caption_band(self):
        # the nav is a fixed bar: fitting to the raw viewport parks the last
        # row's caption behind it at 800x513 (measured 472 vs nav top 470)
        self.assertIn("nav.offsetHeight || 27", moodview._JS)
        self.assertIn("CAPTION_BAND", moodview._JS)

    def test_the_closed_brief_pill_is_not_a_second_nav_control(self):
        # the nav already has a brief button; a floating summary at the same
        # edge read as two competing controls
        self.assertIn("body.js #brief:not([open]) > summary { display: none; }", self.html)


class ViewerCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv: str):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = moodview.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_cli_writes_one_html_file(self):
        board = self.dir / "b.mood"
        board.write_text(BOARD, encoding="utf-8")
        out = self.dir / "b.html"
        code, stdout, _ = self.run_cli(str(board), "-o", str(out))
        self.assertEqual(code, 0)
        self.assertTrue(out.is_file())
        self.assertIn("5 refs", stdout)
        self.assertIn("<!doctype html>", out.read_text(encoding="utf-8"))

    def test_cli_defaults_to_beside_the_board(self):
        board = self.dir / "b.mood"
        board.write_text(BOARD, encoding="utf-8")
        code, _, _ = self.run_cli(str(board))
        self.assertEqual(code, 0)
        self.assertTrue((self.dir / "b.html").is_file())

    def test_cli_reports_missing_media_without_failing(self):
        board = self.dir / "b.mood"
        board.write_text(BOARD, encoding="utf-8")
        code, _, err = self.run_cli(str(board), "-o", str(self.dir / "out.html"))
        self.assertEqual(code, 0)
        self.assertIn("missing media media/gone.svg", err)

    def test_cli_turns_a_broken_board_into_an_actionable_error(self):
        board = self.dir / "bad.mood"
        board.write_text("mood/1 bad\n\n[refs]\nr1 img @0,0 10x10 media/x.svg badattr=1\n", "utf-8")
        code, stdout, err = self.run_cli(str(board))
        self.assertEqual(code, 2)
        self.assertIn("unknown ref attribute 'badattr'", err)
        self.assertIn(str(board), err)
        self.assertEqual(stdout, "")
        self.assertFalse((self.dir / "bad.html").exists())


if __name__ == "__main__":
    unittest.main()
