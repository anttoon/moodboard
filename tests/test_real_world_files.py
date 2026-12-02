"""Boards as they arrive from the outside world: Notepad, a failed download.

Each case here was found by taking real published material — GOV.UK's colour
page, WCAG 2.2 — and running it through the gate the way a person would: save
the board in a Windows editor, download a photo, point a ref at it. Nothing
below is a shape anyone would type on purpose, which is exactly why it is
worth a test: the gate is the last step before a board is believed.
"""

from __future__ import annotations

import base64
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "moodboard" / "tools" / "check.py"
SVG = ROOT / "moodboard" / "examples" / "media" / "rim-light.svg"

# A real 1x1 PNG: the bytes matter, not the picture.
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8AAAwAB/AH3l1QAAAAASUVORK5CYII="
)

# What a blocked or failed download leaves behind, byte for byte in its opening.
ERROR_PAGE = (
    b"<!DOCTYPE html>\n<html><head><title>Wikimedia Error</title></head>"
    b"<body><h1>Our servers are currently under maintenance.</h1></body></html>\n"
)

BOARD = """mood/1 {bid}
[meta]
title {title}
scope test/realworld
owner photographer
date 2026-12-02
[brief]
intent a board a photographer would file, saved the way a browser saves files
scale one hero at 600 wide
material published colours and a downloaded photograph
[refs]
r1 img @0,0 600x400 {media} by=human tags=hero "the ridge, downloaded and never opened"
r2 color @620,0 300x200 #1D70B8 by=human tags=link "the published link colour, blue on white"
r3 url @0,220 300x200 https://design-system.service.gov.uk/styles/colour/ by=human tags=source "where the colour came from"
r4 text @620,220 300x200 - by=human tags=hero "what the board is about: Matterhorn at dusk"
"""


def run(*args: object) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *map(str, args)], capture_output=True, text=True, timeout=120
    )


class EditorsOnOtherMachines(unittest.TestCase):
    """The same board, saved by different editors, must be the same board."""

    def board(self, tmp: str, raw: bytes) -> Path:
        path = Path(tmp) / "saved.mood"
        path.write_bytes(raw)
        return path

    def check(self, raw: bytes) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media"
            media.mkdir()
            (media / "ridge.png").write_bytes(PNG_1PX)
            board = self.board(tmp, raw)
            return run(CHECK, board)

    def text(self) -> str:
        return BOARD.format(bid="saved", title="saved by an editor", media="media/ridge.png")

    def test_a_notepad_board_is_accepted(self) -> None:
        """Notepad writes a UTF-8 BOM; the file looks right on screen."""
        r = self.check(self.text().encode("utf-8-sig"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("all checks passed", r.stdout)

    def test_windows_line_endings_are_accepted(self) -> None:
        r = self.check(self.text().replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_swedish_words_and_emoji_are_accepted(self) -> None:
        """A board written at a Swedish computer, not an ASCII one."""
        board = self.text().replace("the ridge", "åsen — blå himmel ⚡🥶")
        r = self.check(board.encode("utf-8"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class MediaThatIsNotWhatItSays(unittest.TestCase):
    """A file on disk is not a picture; the names are chosen by a browser."""

    def gate(self, files: dict[str, bytes], media: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            for name, raw in files.items():
                target = Path(tmp) / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            board = Path(tmp) / "photo.mood"
            board.write_text(
                BOARD.format(bid="photo", title="matterhorn", media=media), encoding="utf-8"
            )
            return run(CHECK, board, "--json")

    def test_a_real_png_passes(self) -> None:
        r = self.gate({"media/ridge.png": PNG_1PX}, "media/ridge.png")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_repo_s_own_svg_passes(self) -> None:
        """SVG is the format the examples use; it must not be mistaken for HTML."""
        r = self.gate({"media/ridge.svg": SVG.read_bytes()}, "media/ridge.svg")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_an_error_page_saved_as_an_image_fails_readably(self) -> None:
        """The failure that started this: a download that saved the refusal."""
        r = self.gate({"media/ridge.png": ERROR_PAGE}, "media/ridge.png")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("media-readable", r.stdout)
        self.assertIn("is an HTML page, not an image", r.stdout)

    def test_a_file_with_no_image_bytes_fails_and_says_what_it_saw(self) -> None:
        r = self.gate({"media/ridge.png": b"just some text, renamed"}, "media/ridge.png")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("has no image signature", r.stdout)

    def test_a_missing_file_is_reported_as_missing_not_as_unreadable(self) -> None:
        """Two different problems, two different sentences."""
        r = self.gate({}, "media/nobody-saved-this.jpg")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("missing: media/nobody-saved-this.jpg", r.stdout)
        self.assertNotIn("not an image", r.stdout)

    def test_lenient_reports_the_same_thing_and_exits_zero(self) -> None:
        """--lenient is an opt-out from failing, never from saying."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "media").mkdir()
            (Path(tmp) / "media" / "ridge.png").write_bytes(ERROR_PAGE)
            board = Path(tmp) / "photo.mood"
            board.write_text(
                BOARD.format(bid="photo", title="matterhorn", media="media/ridge.png"),
                encoding="utf-8",
            )
            r = run(CHECK, "--lenient", board, "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("is an HTML page, not an image", r.stdout)


class SignaturesOtherThanPngAndJpeg(unittest.TestCase):
    """The formats a design folder actually holds, each with its real header.

    Nothing here is a decodable file, and that is deliberate: the gate promises
    to tell an image from an error page, not to render it. The bytes are the
    first bytes the format specification requires.
    """

    HEADERS = {
        "media/mood.webp": b"RIFF\x24\x00\x00\x00WEBPVP8 ",
        "media/phone.heic": b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00",
        "media/fresh.avif": b"\x00\x00\x00\x1cftypavif\x00\x00\x00\x00",
        "media/scan.tif": b"II*\x00\x08\x00\x00\x00",
        "media/icon.ico": b"\x00\x00\x01\x00\x01\x00",
        "media/old.bmp": b"BM\x36\x00\x00\x00",
        "media/movie.gif": b"GIF89a\x01\x00\x01\x00",
    }

    def test_every_signature_is_recognised(self) -> None:
        for name, head in self.HEADERS.items():
            with self.subTest(name=name):
                case = MediaThatIsNotWhatItSays()
                r = case.gate({name: head + b"\x00" * 60}, name)
                self.assertEqual(r.returncode, 0, f"{name}: {r.stdout}{r.stderr}")
                self.assertNotIn("not an image", r.stdout)


class TheSmallestBoardThatPasses(unittest.TestCase):
    """The floor of the format, because a spec that hides its floor wastes time.

    Found by asking what the least a board can be is: the docs claimed every
    section was optional, so a header plus one sentence should have passed and
    did not. The gate's rule is `intent` *or* `notes`, and its refusal now names
    both — a person hitting the floor should not have to read the source.
    """

    def gate(self, text: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "min.mood"
            board.write_text(text, encoding="utf-8")
            return run(CHECK, board)

    def test_header_brief_and_one_ref_is_a_whole_board(self) -> None:
        r = self.gate(
            "mood/1 minimal\n\n[brief]\nintent one colour, to see if the tool runs\n"
            "\n[refs]\na color @0,0 10x10 #112233\n"
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 refs", r.stdout)

    def test_notes_satisfies_what_intent_satisfies(self) -> None:
        r = self.gate("mood/1 minimal\n\n[brief]\nnotes thinking out loud only\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_board_with_no_sentence_names_both_ways_to_fix_it(self) -> None:
        r = self.gate("mood/1 minimal\n\n[meta]\ntitle empty\n")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("'intent <one sentence>'", r.stdout + r.stderr)
        self.assertIn("'notes <the thinking so far>'", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
