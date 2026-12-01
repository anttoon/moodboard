"""Tests for moodboard/moodreview.py — the profile gate and the PR packet.

Run with: python3 -m unittest tests.test_moodreview -v
"""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOODREVIEW_PATH = ROOT / "moodboard" / "moodreview.py"


def _load_moodreview():
    spec = importlib.util.spec_from_file_location("moodreview", MOODREVIEW_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


moodreview = _load_moodreview()

HEADER = """mood/1 invitation

[meta]
title Seventy-Five — a dinner invitation

[brief]
intent an invitation she is proud to send, not a party template

[refs]
"""

REFS = """r1 text @0,0 420x280 - by=human tags=form "one sheet, nothing to scroll"
r2 color @440,0 420x280 #F6F1E7 by=human tags=ground "warm paper, not white"
r3 text @880,0 420x280 - by=llm tags=type "no script, no gold"
r4 color @0,300 420x280 #9E3B2E by=human tags=accent "the red of an envelope liner"
r5 text @440,300 420x280 - by=llm tags=copy "date, place, by when: plain words"
r6 text @880,300 420x280 - by=human tags=anti "not: foil, confetti, clip-art"
"""

PROFILE = """.moodprofile invitation@1
# the rules this board is judged by

[require]
note         all            "a ref without words is a picture"
refs         >= 6           "six cards is the floor for a decision"
colors       <= 3           "a palette is three colours"
tags.anti    >= 1           "say what it must not become"
by.human     >= 2           "at least two refs are hers, not the model's"

[forbid]
tag          gradient       "the 2021 tell; we ship flat colour"
brief        elegant        "a word that means nothing to a builder"
"""


def _write(dirpath: Path, board_text: str, profile_text: str = PROFILE) -> tuple[Path, Path]:
    board = dirpath / "boards" / "invitation.mood"
    profile = dirpath / "design" / "brand.moodprofile"
    board.parent.mkdir(parents=True, exist_ok=True)
    profile.parent.mkdir(parents=True, exist_ok=True)
    board.write_text(board_text, encoding="utf-8")
    profile.write_text(profile_text, encoding="utf-8")
    return board, profile


class CheckTests(unittest.TestCase):
    def run_check(self, board_text: str, profile_text: str = PROFILE) -> tuple[int, str]:
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            board, profile = _write(Path(tmp), board_text, profile_text)
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = moodreview.main(["check", str(board), "--profile", str(profile)])
        return code, out.getvalue()

    def test_clean_board_exits_zero(self):
        code, out = self.run_check(HEADER + REFS)
        self.assertEqual(code, 0, out)
        self.assertIn("clean against", out)

    def test_gradient_tag_is_a_finding(self):
        board = HEADER + REFS.replace("by=llm tags=copy", "by=llm tags=gradient")
        code, out = self.run_check(board)
        self.assertEqual(code, 1, out)
        self.assertIn("forbid tag gradient", out)
        self.assertIn("invitation.mood", out.split("forbid tag gradient")[0][-80:])

    def test_missing_note_is_a_finding(self):
        board = HEADER + REFS.replace(' "warm paper, not white"', "")
        code, out = self.run_check(board)
        self.assertEqual(code, 1, out)
        self.assertIn("require note", out)

    def test_banned_word_in_brief_is_a_finding(self):
        board = HEADER.replace("not a party template", "warm and elegant") + REFS
        code, out = self.run_check(board)
        self.assertEqual(code, 1, out)
        self.assertIn("forbid brief elegant", out)

    def test_banned_word_in_a_note_is_not_a_finding(self):
        """The ban is about the brief, not about naming the word as an anti-reference."""
        board = HEADER + REFS.replace("not: foil, confetti, clip-art", "not: foil, clip-art, anything called elegant")
        code, out = self.run_check(board)
        self.assertEqual(code, 0, out)

    def test_broken_profile_is_a_usage_error(self):
        code, out = self.run_check(HEADER + REFS, PROFILE.replace(">= 6", "nope 6"))
        self.assertEqual(code, 2, out)
        self.assertIn("profile", out.lower() + "profile")


class PacketTests(unittest.TestCase):
    def test_packet_renders_diff_finding_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            old = tmp_path / "old.mood"
            new = tmp_path / "new.mood"
            old.write_text(HEADER + REFS, encoding="utf-8")
            new.write_text(HEADER + REFS.replace("by=llm tags=copy", "by=llm tags=gradient"), encoding="utf-8")
            _, profile = _write(tmp_path, HEADER + REFS)
            out_html = tmp_path / "packet.html"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = moodreview.main(
                    [
                        "packet",
                        str(old),
                        str(new),
                        "--profile",
                        str(profile),
                        "--file",
                        "boards/invitation.mood",
                        "-o",
                        str(out_html),
                    ]
                )
            self.assertEqual(code, 1)
            html = out_html.read_text(encoding="utf-8")
            self.assertIn("Changes requested", html)
            self.assertIn("forbid tag gradient", html)
            self.assertIn("boards/invitation.mood", html)
            self.assertEqual(html.count("<tr class='cmt'>"), 1)

    def test_packet_approves_a_clean_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            old = tmp_path / "old.mood"
            new = tmp_path / "new.mood"
            old.write_text(HEADER + REFS, encoding="utf-8")
            new.write_text(HEADER + REFS.replace('"warm paper, not white"', '"warm paper, a shade deeper"'), encoding="utf-8")
            _, profile = _write(tmp_path, HEADER + REFS)
            out_html = tmp_path / "packet.html"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = moodreview.main(
                    [
                        "packet",
                        str(old),
                        str(new),
                        "--profile",
                        str(profile),
                        "--file",
                        "boards/invitation.mood",
                        "-o",
                        str(out_html),
                    ]
                )
            self.assertEqual(code, 0)
            html = out_html.read_text(encoding="utf-8")
            self.assertIn("Approved", html)
            self.assertIn("colour", html)


if __name__ == "__main__":
    unittest.main()
