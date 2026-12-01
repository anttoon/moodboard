"""The two CLI bugs that broke the tutorial, pinned so they cannot come back.

Both were found by replaying `docs/quickstart.md` in an empty directory:

  * `moodfmt add ... text <box> "a sentence"` wrote the sentence into the target
    column unquoted, which the parser rejects — so the tool refused the board it
    had just produced, and the reader's first five minutes died on step two.
  * `moodfmt add board.mood ...` against a missing file raised a bare OSError
    with no sentence a reader could act on.

Run with: python3 -m unittest tests.test_cli_text_refs -v
"""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOODFMT_PATH = ROOT / "moodboard" / "moodfmt.py"


def _load_moodfmt():
    spec = importlib.util.spec_from_file_location("_cli_moodfmt", MOODFMT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


moodfmt = _load_moodfmt()


class TextRef(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.board = self.dir / "board.mood"
        self.run_cli(
            "new", "invitation", "--title", "Kitchen", "--scope", "feature kitchen/wall",
            "--intent", "warm, quiet", "--out", str(self.board),
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = moodfmt.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_sentence_becomes_the_note_and_target_stays_dash(self) -> None:
        code, _, err = self.run_cli(
            "add", str(self.board), "r1", "text", "0,0", "420x120",
            "plaster, not paint; the light falls before it hits the tile",
            "--by", "human", "--tags", "material",
        )
        self.assertEqual(code, 0, err)
        board = moodfmt.load(str(self.board))
        ref = board.ref("r1")
        assert ref is not None
        self.assertEqual(ref.target, "-")
        self.assertEqual(ref.note, "plaster, not paint; the light falls before it hits the tile")
        # the file on disk must load on its own terms, not only through our object
        moodfmt.parse(self.board.read_text(), str(self.board))

    def test_a_sentence_and_a_note_are_refused_with_words(self) -> None:
        code, _, err = self.run_cli(
            "add", str(self.board), "r1", "text", "0,0", "420x120", "a sentence",
            "--note", "and a reason", "--by", "human",
        )
        self.assertNotEqual(code, 0)
        self.assertIn("pass it once", err)
        # nothing was written: the board still loads and holds no refs
        board = moodfmt.parse(self.board.read_text(), str(self.board))
        self.assertEqual([r.id for r in board.refs], [])

    def test_adding_to_a_missing_board_names_the_file(self) -> None:
        missing = self.dir / "nope.mood"
        code, _, err = self.run_cli(
            "add", str(missing), "r1", "color", "0,0", "10x10", "#FFFFFF", "--by", "human",
        )
        self.assertNotEqual(code, 0)
        self.assertIn(f"no such board: {missing}", err)
        self.assertNotIn("Traceback", err)


class Remove(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.board = self.dir / "board.mood"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = moodfmt.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_removing_a_ref_takes_its_annotations_and_links(self) -> None:
        self.run_cli("new", "invitation", "--title", "T", "--scope", "s", "--intent", "i",
                     "--out", str(self.board))
        for rid, colour in (("r1", "#EFE6D8"), ("r2", "#2B2B28")):
            code, _, err = self.run_cli("add", str(self.board), rid, "color", "0,0", "100x100",
                                        colour, "--note", f"note {rid}", "--by", "human")
            self.assertEqual(code, 0, err)
        code, _, err = self.run_cli("annot", str(self.board), "a1", "r2", "--box", "0,0,10,10",
                                    "--note", "the rim")
        self.assertEqual(code, 0, err)

        code, out, err = self.run_cli("rm", str(self.board), "r2")
        self.assertEqual(code, 0, err)
        self.assertIn("removed ref r2", out)
        board = moodfmt.load(str(self.board))
        self.assertIsNone(board.ref("r2"))
        self.assertEqual([a.id for a in board.annots], [])
        moodfmt.parse(self.board.read_text(), str(self.board))

    def test_removing_an_unknown_ref_is_an_error_not_a_silent_no_op(self) -> None:
        self.run_cli("new", "invitation", "--title", "T", "--scope", "s", "--intent", "i",
                     "--out", str(self.board))
        code, _, err = self.run_cli("rm", str(self.board), "nope")
        self.assertNotEqual(code, 0)
        self.assertIn("no such ref", err)


if __name__ == "__main__":
    unittest.main()
