"""Tests for the `.mood` v1 format (moodboard/moodfmt.py).

Run with: python3 -m unittest tests.test_moodfmt -v
"""

from __future__ import annotations

import importlib.util
import io
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
MOODFMT_PATH = ROOT / "moodboard" / "moodfmt.py"
EXAMPLE = ROOT / "moodboard" / "examples" / "home-automation.mood"

HEADER = "mood/1 tiny\n\n[meta]\ntitle Tiny\n\n[brief]\nintent test board\n\n"


def _load_moodfmt():
    spec = importlib.util.spec_from_file_location("_test_moodfmt", MOODFMT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


moodfmt = _load_moodfmt()


def section(name: str, *lines: str) -> str:
    return f"[{name}]\n" + "\n".join(lines) + "\n"


def board_with(*sections: str) -> str:
    return HEADER + "\n".join(sections)


class ExampleBoardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = EXAMPLE.read_text(encoding="utf-8")
        self.board = moodfmt.parse(self.text, source=str(EXAMPLE))

    def test_example_parses_with_expected_shape(self) -> None:
        self.assertEqual(self.board.id, "home-automation-floorplan")
        self.assertEqual(len(self.board.refs), 9)
        self.assertEqual(len(self.board.annots), 4)
        self.assertEqual(len(self.board.groups), 3)
        self.assertEqual(len(self.board.links), 3)

    def test_example_is_canonical(self) -> None:
        self.assertEqual(moodfmt.serialize(self.board), self.text)

    def test_every_shipped_board_is_canonical(self) -> None:
        """`fmt --check` over `examples/` must pass for every board in the tree.

        `examples/empty.mood` shipped without its final newline, so the starter
        board — the first file a reader opens — failed the repository's own
        formatter and was silently rewritten by the first `fmt`.

        The published tree ships the boards twice: `examples/` is what the docs
        quote, `moodboard/examples/` is what the tools default to. Globbing only
        the second copy left the first unchecked, so a non-canonical board a
        reader opens passed this test and failed `fmt --check` by hand. The walk
        is recursive because the tree also ships boards under
        `examples/studio/boards/` — a flat glob named "every shipped board" and
        checked five of them while two sat one directory down.
        """
        roots = (ROOT / "moodboard" / "examples", ROOT / "examples")
        examples = sorted(
            {path.resolve() for base in roots if base.is_dir() for path in base.rglob("*.mood")}
        )
        self.assertGreaterEqual(len(examples), 3)
        for path in examples:
            text = path.read_text(encoding="utf-8")
            board = moodfmt.parse(text, source=str(path))
            self.assertEqual(
                moodfmt.serialize(board), text, f"{path} is not canonical"
            )
            self.assertTrue(text.endswith("\n"), f"{path} has no trailing newline")

    def test_round_trip_is_stable(self) -> None:
        twice = moodfmt.parse(moodfmt.serialize(self.board))
        self.assertEqual(moodfmt.serialize(twice), self.text)

    def test_scope_is_a_feature(self) -> None:
        self.assertTrue(self.board.meta["scope"].startswith("feature "))

    def test_anti_reference_exists(self) -> None:
        anti = [r for r in self.board.refs if "anti" in r.attrs.get("tags", "")]
        self.assertTrue(anti, "a board must name what it must not become")

    def test_annotations_on_r1_stay_inside_the_image(self) -> None:
        annots = self.board.annotations_for("r1")
        self.assertEqual({a.shape for a in annots}, {"box", "path"})
        box = [a for a in annots if a.shape == "box"][0]
        selector = box.selector
        assert selector is not None
        x, y, w, h = selector
        self.assertTrue(all(0 <= v <= 1000 for v in (x, y, w, h)))
        self.assertIn("blue", box.note)


class BriefTests(unittest.TestCase):
    def setUp(self) -> None:
        self.board = moodfmt.parse(EXAMPLE.read_text(encoding="utf-8"))

    def test_brief_carries_every_ref_note(self) -> None:
        text = moodfmt.brief(self.board)
        for ref in self.board.refs:
            if ref.note:
                self.assertIn(ref.note, text, f"brief dropped the note for {ref.id}")

    def test_brief_inlines_annotations(self) -> None:
        text = moodfmt.brief(self.board)
        for annot in self.board.annots:
            if annot.note:
                self.assertIn(annot.note, text)

    def test_brief_drops_geometry(self) -> None:
        text = moodfmt.brief(self.board)
        self.assertNotIn("@80,64", text)
        self.assertNotIn("@600,64", text)

    def test_brief_is_much_smaller_than_the_file(self) -> None:
        raw = len(moodfmt.serialize(self.board).encode())
        digest = len(moodfmt.brief(self.board).encode())
        self.assertLess(digest, raw)
        self.assertLess(digest / raw, 0.95, "the brief should not just be the file again")


class JsonCanvasTests(unittest.TestCase):
    def setUp(self) -> None:
        self.board = moodfmt.parse(EXAMPLE.read_text(encoding="utf-8"))
        self.doc = moodfmt.to_json_canvas(self.board)

    def test_top_level_shape(self) -> None:
        self.assertIn("nodes", self.doc)
        self.assertIn("edges", self.doc)
        # group membership is exported as edges too, so count link edges by name
        ids = {link.id for link in self.board.links}
        self.assertGreaterEqual(len(self.doc["edges"]), len(self.board.links))
        self.assertTrue(ids)

    def test_every_node_has_the_required_fields(self) -> None:
        required = {"id", "type", "x", "y", "width", "height"}
        for node in self.doc["nodes"]:
            self.assertTrue(required <= set(node), node)
            self.assertIn(node["type"], {"file", "text", "group", "link"})

    def test_edges_reference_existing_nodes(self) -> None:
        ids = {node["id"] for node in self.doc["nodes"]}
        for edge in self.doc["edges"]:
            self.assertIn(edge["fromNode"], ids)
            self.assertIn(edge["toNode"], ids)


class RoundTripTests(unittest.TestCase):
    def test_one_word_notes_survive_a_round_trip(self) -> None:
        """A note is identified by its quotes, not by containing a space."""
        text = board_with(
            section("refs", 'r1 img @0,0 100x100 media/a.svg by=llm "warm"'),
            section("annots", 'a1 r1 box 0,0,1000,1000 "blue"'),
        )
        board = moodfmt.parse(text)
        self.assertEqual(board.refs[0].note, "warm")
        self.assertEqual(board.annots[0].note, "blue")
        self.assertEqual(moodfmt.parse(moodfmt.serialize(board)).refs[0].note, "warm")

    def test_quoted_attributes_are_rejected_with_a_reason(self) -> None:
        text = board_with(section("refs", 'r1 img @0,0 100x100 "media/a b.svg" by=llm'))
        with self.assertRaises(moodfmt.MoodError) as ctx:
            moodfmt.parse(text)
        self.assertIn("only the trailing note may be quoted", str(ctx.exception))


class ValidationTests(unittest.TestCase):
    def expect_error(self, text: str, needle: str) -> None:
        with self.assertRaises(moodfmt.MoodError) as ctx:
            moodfmt.parse(text)
        self.assertIn(needle, str(ctx.exception))
        self.assertIn("line", str(ctx.exception), "errors must point at a line")

    def test_bad_header_version(self) -> None:
        self.expect_error("mood/2 tiny\n", "mood/1")

    def test_bad_board_id(self) -> None:
        self.expect_error("mood/1 Bad Id\n", "id")

    def test_unknown_section(self) -> None:
        self.expect_error(HEADER + "[nonsense]\n", "nonsense")

    def test_unknown_meta_key(self) -> None:
        self.expect_error("mood/1 tiny\n\n[meta]\ncolour blue\n", "colour")

    def test_duplicate_id(self) -> None:
        text = board_with(
            section(
                "refs",
                'r1 img @0,0 100x100 media/a.svg by=llm "one"',
                'r1 img @0,0 100x100 media/b.svg by=llm "two"',
            )
        )
        self.expect_error(text, "r1")

    def test_annotation_must_reference_a_ref(self) -> None:
        text = board_with(
            section("refs", 'r1 img @0,0 100x100 media/a.svg by=llm "one"'),
            section("annots", 'a1 r9 box 0,0,10,10 "ghost"'),
        )
        self.expect_error(text, "r9")

    def test_link_must_reference_refs(self) -> None:
        text = board_with(
            section("refs", 'r1 img @0,0 100x100 media/a.svg by=llm "one"'),
            section("links", "l1 r1 -> r7"),
        )
        self.expect_error(text, "r7")

    def test_text_ref_needs_dash_target(self) -> None:
        self.expect_error(
            board_with(section("refs", 'r7 text @0,0 100x100 by=anton "sentence"')),
            "text refs take",
        )

    def test_color_ref_needs_hex(self) -> None:
        self.expect_error(
            board_with(section("refs", 'r8 color @0,0 100x100 terracotta "warm"')),
            "#RRGGBB",
        )

    def test_img_ref_needs_a_target(self) -> None:
        self.expect_error(
            board_with(section("refs", 'r1 img @0,0 100x100 - "empty"')),
            "path or URL",
        )

    def test_note_must_be_closed(self) -> None:
        self.expect_error(
            board_with(section("refs", 'r1 img @0,0 100x100 media/a.svg "unclosed')),
            "quote",
        )

    def test_annotation_permille_is_bounded(self) -> None:
        text = board_with(
            section("refs", 'r1 img @0,0 100x100 media/a.svg by=llm "one"'),
            section("annots", 'a1 r1 box 0,0,1200,10 "outside"'),
        )
        self.expect_error(text, "permille")

    def test_path_annotation_needs_two_points(self) -> None:
        text = board_with(
            section("refs", 'r1 img @0,0 100x100 media/a.svg by=llm "one"'),
            section("annots", 'a1 r1 path 10,10 "dot"'),
        )
        self.expect_error(text, "path")

    def test_bad_priority(self) -> None:
        self.expect_error(
            board_with(section("refs", 'r1 img @0,0 100x100 media/a.svg prio=9 "nine"')),
            "prio",
        )

    def test_error_reports_the_source_name(self) -> None:
        with self.assertRaises(moodfmt.MoodError) as ctx:
            moodfmt.parse("mood/1 ok\n\n[refs]\nr1 img @0,0 100x100 - \n", source="x.mood")
        self.assertIn("x.mood", str(ctx.exception))


class SizeTests(unittest.TestCase):
    """The file has to stay commit-sized; these are ceilings, not targets."""

    def test_example_board_is_under_4kb(self) -> None:
        self.assertLess(EXAMPLE.stat().st_size, 4096)

    def test_brief_of_a_twelve_ref_board_fits_a_small_context(self) -> None:
        lines = [
            f'r{i} img @{(i % 3) * 400},{(i // 3) * 300} 380x280 media/p{i}.svg '
            f'1200x800 by=llm prio=3 tags=lens{i % 4} "reason {i}: keep the tension"'
            for i in range(1, 13)
        ]
        board_text = board_with(section("refs", *lines))
        board = moodfmt.parse(board_text)
        digest = moodfmt.brief(board).encode()
        self.assertLess(len(digest), 3000, "a full board must stay inside a small prompt")


class MetaValueFidelityTests(unittest.TestCase):
    """A value the parser can read must survive being written back out.

    `[meta]`/`[brief]` take "everything after the first space" and trim it, so a
    raw re-emit silently rewrote padded, quote-leading and multi-line values.
    """

    def round_trip(self, meta: str, brief: str = "intent test board") -> None:
        text = f"mood/1 probe\n\n{section('meta', meta)}\n{section('brief', brief)}"
        board = moodfmt.parse(text)
        rewritten = moodfmt.serialize(board)
        again = moodfmt.parse(rewritten)
        self.assertEqual(again.meta, board.meta)
        self.assertEqual(again.brief, board.brief)
        self.assertEqual(moodfmt.serialize(again), rewritten, "a second pass must be a no-op")

    def test_padded_value_keeps_its_spaces(self) -> None:
        self.round_trip('title "  padded  "')

    def test_value_that_starts_with_a_quote(self) -> None:
        self.round_trip('title "\\"quoted\\""', 'intent "\\"why\\""')

    def test_backslash_and_inner_quotes_survive(self) -> None:
        self.round_trip('title "a \\\\ b and \\"c\\""')

    def test_newline_escape_stays_one_value(self) -> None:
        self.round_trip('title "two\\nlines"', 'intent "first\\nsecond"')

    def test_a_hazardous_value_is_written_quoted(self) -> None:
        padded = 'title "  padded  "'  # not inside an f-string: Python 3.11 forbids a backslash there
        board = moodfmt.parse("mood/1 probe\n\n" + section("meta", padded) + section("brief", "intent probe board"))
        self.assertIn('title "  padded  "', moodfmt.serialize(board).splitlines())


class FmtRewriteTests(unittest.TestCase):
    """`fmt` may only rewrite when the rewrite provably means the same thing."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="moodfmt-fmt-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / "board.mood"
        self.backup = self.dir / "board.mood.bak"

    def run_fmt(self, *extra: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = moodfmt.main(["fmt", str(self.path), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_a_padded_value_survives_and_the_old_file_is_kept(self) -> None:
        original = 'mood/1 probe\n\n\n[meta]\ntitle "  padded  "\n\n[brief]\nintent probe board\n\n\n'
        self.path.write_text(original, encoding="utf-8")
        code, out, _ = self.run_fmt()
        self.assertEqual(code, 0)
        rewritten = self.path.read_text(encoding="utf-8")
        self.assertEqual(moodfmt.parse(rewritten).meta["title"], "  padded  ")
        self.assertEqual(self.backup.read_text(encoding="utf-8"), original)
        self.assertIn("previous version kept as board.mood.bak", out)

    def test_a_lossy_rewrite_is_refused_without_touching_the_file(self) -> None:
        original = "mood/1 probe\n\n[meta]\ntitle padded\n\n[brief]\nintent probe board\n\n\n"
        self.path.write_text(original, encoding="utf-8")
        real = moodfmt.serialize

        def lossy(board):
            return real(board).replace("title padded", "title padded-but-shorter")

        with mock.patch.object(moodfmt, "serialize", lossy):
            code, out, err = self.run_fmt()
        self.assertEqual(code, 1, "a rewrite that changes the board must not exit 0")
        self.assertIn("refusing to rewrite", err)
        self.assertIn("nothing was changed", err)
        self.assertEqual(out, "")
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)
        self.assertFalse(self.backup.exists(), "a refused rewrite must not leave a backup")

    def test_nothing_is_written_when_the_file_is_already_canonical(self) -> None:
        self.path.write_text("mood/1 probe\n\n[meta]\ntitle padded\n\n[brief]\nintent probe board\n", encoding="utf-8")
        code, out, _ = self.run_fmt()
        self.assertEqual(code, 0)
        self.assertIn("unchanged", out)
        self.assertFalse(self.backup.exists())

    def test_check_mode_still_reports_without_writing(self) -> None:
        original = "mood/1 probe\n\n\n[meta]\ntitle padded\n\n[brief]\nintent probe board\n"
        self.path.write_text(original, encoding="utf-8")
        code, _, err = self.run_fmt("--check")
        self.assertEqual(code, 1)
        self.assertIn("not canonical", err)
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)
        self.assertFalse(self.backup.exists())


class AnnotAuthoringTests(unittest.TestCase):
    """A typo in an annotation must be correctable without hand-editing the file.

    The trial that produced this test named it the second-worst moment: `annot`
    refused the id, `rm` only knew refs, and the only remaining repair was a
    text editor. These tests pin the two ways out.
    """

    BOARD = (
        "mood/1 probe\n\n[meta]\ntitle probe\n\n[brief]\nintent a board to annotate\n\n"
        '[refs]\nr1 text @0,0 300x200 - "a sentence"\n\n[annots]\n\n[groups]\n\n[links]\n'
    )

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="moodfmt-annot-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / "board.mood"
        self.path.write_text(self.BOARD, encoding="utf-8")

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = moodfmt.main(list(argv))
            except SystemExit as exc:  # MoodError main() re-raises as SystemExit
                code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def annot(self, *extra: str) -> tuple[int, str, str]:
        return self.run_cli("annot", str(self.path), "a1", "r1", *extra)

    def test_a_refused_duplicate_names_both_ways_out(self) -> None:
        code, _, err = self.annot("--box", "30,150,290,180", "--note", "first words")
        self.assertEqual(code, 0, err)
        code, _, err = self.annot("--box", "30,150,290,180", "--note", "secnod words")
        self.assertEqual(code, 1)
        self.assertIn("--replace", err)
        self.assertIn("unannot", err)

    def test_replace_rewrites_the_words_in_place(self) -> None:
        self.annot("--box", "30,150,290,180", "--note", "secnod words")
        code, out, err = self.annot("--box", "30,150,290,180", "--note", "second words", "--replace")
        self.assertEqual(code, 0, err)
        self.assertIn("rewrote a1", out)
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(text.count('"second words"'), 1)
        self.assertNotIn("secnod", text)
        self.assertEqual(text.count("\na1 "), 1, "a rewrite must not add a second line")

    def test_unannot_removes_the_annotation_and_leaves_the_ref(self) -> None:
        self.annot("--box", "30,150,290,180", "--note", "words")
        code, out, err = self.run_cli("unannot", str(self.path), "a1")
        self.assertEqual(code, 0, err)
        self.assertIn("removed annot a1", out)
        board = moodfmt.parse(self.path.read_text(encoding="utf-8"))
        self.assertEqual(board.annots, [])
        self.assertTrue(board.ref("r1"), "removing an annotation must not touch its reference")

    def test_unannot_of_a_missing_id_fails_and_says_so(self) -> None:
        code, _, err = self.run_cli("unannot", str(self.path), "a9")
        self.assertEqual(code, 1)
        self.assertIn("no such annot 'a9'", err)
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.BOARD)

    def test_the_format_line_shape_points_at_the_flag(self) -> None:
        # `annot board a1 r1 box 30,150,290,180` reads like the file's own
        # grammar; the old error called "box" a malformed coordinate.
        code, _, err = self.run_cli(
            "annot", str(self.path), "a1", "r1", "box", "30,150,290,180", "--note", "words"
        )
        self.assertEqual(code, 1)
        self.assertIn("--box", err)
        self.assertIn("not a point", err)
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.BOARD)


if __name__ == "__main__":
    unittest.main()
