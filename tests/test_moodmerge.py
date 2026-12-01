"""Three-way merge: both authors' work has to land, and nothing may vanish quietly."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "moodboard") not in sys.path:
    sys.path.insert(0, str(ROOT / "moodboard"))

import moodfmt  # noqa: E402
import moodmerge  # noqa: E402

BASE = """mood/1 demo

[meta]
title Demo

[brief]
intent one sentence about the demo
avoid neon

[refs]
r1 img @10,20 100x80 a.png 100x80 by=llm prio=2
r2 img @200,20 120x90 b.png 120x90 by=llm

[annots]
a1 r1 box 10,20,30,40 "top edge is too bright"

[groups]
g1 light r1 "the pair"

[links]
l1 r1 -> r2 "compare"
"""


def parse(text: str) -> moodfmt.Board:
    return moodfmt.parse(text, "test")


def with_ref(text: str, line: str) -> str:
    """Append one ref line to the ``[refs]`` block."""
    lines = text.splitlines()
    i = lines.index("[refs]")
    j = i + 1
    while j < len(lines) and lines[j].strip() and not lines[j].startswith("["):
        j += 1
    lines.insert(j, line)
    return "\n".join(lines) + "\n"


class MergeTest(unittest.TestCase):
    def test_disjoint_edits_both_land(self) -> None:
        # the human annotates and moves a card; the model adds a ref
        mine = BASE.replace('"top edge is too bright"', '"top edge is too bright, raise the key light"')
        mine = mine.replace("r1 img @10,20", "r1 img @40,60")
        theirs = with_ref(BASE, "r3 img @400,20 90x70 c.png 90x70 by=llm")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertTrue(got.clean, got.conflicts)
        r1 = got.board.ref("r1")
        self.assertEqual((r1.x, r1.y), (40, 60))
        self.assertIn("raise the key light", got.board.annots[0].note)
        self.assertIsNotNone(got.board.ref("r3"), "the model's new ref was dropped")
        self.assertEqual(got.landed["refs"], 3)

    def test_same_field_changed_both_ways_keeps_mine_and_says_so(self) -> None:
        mine = BASE.replace("r2 img @200,20", "r2 img @210,20")
        theirs = BASE.replace("r2 img @200,20", "r2 img @260,20")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertEqual(got.board.ref("r2").x, 210)
        self.assertEqual(len(got.conflicts), 1)
        self.assertIn("r2", got.conflicts[0])
        self.assertIn("x differs", got.conflicts[0])

    def test_same_edit_on_both_sides_is_not_a_conflict(self) -> None:
        both = BASE.replace("[refs]\n", "[refs]\n")
        mine = BASE.replace('by=llm prio=2', 'by=human prio=1')
        theirs = BASE.replace('by=llm prio=2', 'by=human prio=1')
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertTrue(got.clean, got.conflicts)
        self.assertEqual(got.board.ref("r1").prio, "1")

    def test_attrs_merge_key_by_key(self) -> None:
        # they raise the priority, I add a tag: neither should lose
        mine = BASE.replace("r1 img @10,20 100x80 a.png 100x80 by=llm prio=2",
                            "r1 img @10,20 100x80 a.png 100x80 by=llm prio=2 tags=wall")
        theirs = BASE.replace("r1 img @10,20 100x80 a.png 100x80 by=llm prio=2",
                              "r1 img @10,20 100x80 a.png 100x80 by=llm prio=1")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        r1 = got.board.ref("r1")
        self.assertEqual(r1.prio, "1", "the other author's priority change was dropped")
        self.assertEqual(r1.tags, ["wall"], "my tag was dropped")
        self.assertTrue(got.clean, got.conflicts)

    def test_delete_of_untouched_entity_stands(self) -> None:
        mine = BASE.replace('l1 r1 -> r2 "compare"', 'l1 r1 -> r2 "compare side by side"')
        theirs = BASE.replace("r2 img @200,20 120x90 b.png 120x90 by=llm\n", "")
        theirs = theirs.replace('l1 r1 -> r2 "compare"\n', "")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertIsNone(got.board.ref("r2"))
        self.assertEqual(got.board.links, [])
        self.assertEqual([m for g in got.board.groups for m in g.members], ["r1"])

    def test_delete_versus_edit_keeps_the_edit_and_reports(self) -> None:
        mine = BASE.replace("b.png 120x90 by=llm", "b.png 120x90 by=llm focus=quiet-corner")
        theirs = BASE.replace("r2 img @200,20 120x90 b.png 120x90 by=llm\n", "")
        theirs = theirs.replace('l1 r1 -> r2 "compare"\n', "")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertIsNotNone(got.board.ref("r2"), "an edited card was deleted out from under the author")
        self.assertTrue(any("deleted there" in c for c in got.conflicts), got.conflicts)

    def test_annot_on_a_ref_the_other_side_deleted_is_dropped_loudly(self) -> None:
        # I annotate r2 while the model removes r2 from the board
        mine = BASE.replace(
            "a1 r1 box 10,20,30,40",
            'a2 r2 box 0,0,10,10 "keep this corner"\na1 r1 box 10,20,30,40',
        )
        theirs = BASE.replace("r2 img @200,20 120x90 b.png 120x90 by=llm\n", "")
        theirs = theirs.replace('l1 r1 -> r2 "compare"\n', "")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertIsNone(got.board.ref("r2"))
        self.assertNotIn("a2", [a.id for a in got.board.annots])
        self.assertTrue(any("dropped" in c for c in got.conflicts), got.conflicts)

    def test_brief_is_steering_text_and_merges_by_key(self) -> None:
        mine = BASE.replace("avoid neon", "avoid neon\npalette grey, warm white")
        theirs = BASE.replace("intent one sentence about the demo", "intent a hallway with two quiet cameras")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertEqual(got.board.brief["intent"], "a hallway with two quiet cameras")
        self.assertEqual(got.board.brief["palette"], "grey, warm white")
        self.assertIn("palette", got.board.brief_order)
        self.assertTrue(got.clean, got.conflicts)

    def test_merged_document_round_trips_through_serialize(self) -> None:
        mine = BASE.replace("r1 img @10,20", "r1 img @40,60")
        theirs = with_ref(BASE, "r3 img @400,20 90x70 c.png 90x70 by=llm")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        text = moodfmt.serialize(got.board)
        again = moodfmt.parse(text, "round")
        self.assertEqual(moodfmt.serialize(again), text)
        self.assertEqual([r.id for r in again.refs], ["r1", "r2", "r3"])

    def test_empty_sides_are_not_a_crash(self) -> None:
        got = moodmerge.merge_texts(BASE, BASE, BASE)
        self.assertTrue(got.clean)
        self.assertEqual(moodfmt.serialize(got.board), moodfmt.serialize(parse(BASE)))

    def test_two_different_boards_are_refused_rather_than_spliced(self) -> None:
        # the page is one board and the file on disk is another: field-by-field
        # merging would invent a third board that exists on neither side
        theirs = BASE.replace("mood/1 demo", "mood/1 someone-elses-board", 1)
        # the class, not the identity: several test modules load moodfmt by path,
        # so under discover "moodfmt.MoodError" can be a second copy of the class
        with self.assertRaises(Exception) as caught:
            moodmerge.merge_texts(BASE, BASE, theirs)
        self.assertEqual(type(caught.exception).__name__, "MoodError")
        self.assertIn("different boards", str(caught.exception))

    def test_a_link_orphaned_by_a_delete_is_dropped_loudly(self) -> None:
        # r2 goes away and takes a link with it: the merge must not report clean
        mine = BASE.replace('l1 r1 -> r2 "compare"', 'l1 r1 -> r2 "compare side by side"')
        theirs = BASE.replace("r2 img @200,20 120x90 b.png 120x90 by=llm\n", "")
        theirs = theirs.replace('l1 r1 -> r2 "compare"\n', "")
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertTrue(any("link" in c and "dropped" in c for c in got.conflicts), got.conflicts)
        self.assertFalse(got.clean)


class PreferTest(unittest.TestCase):
    """A clash is a decision, not a verdict: the caller can settle it either way."""

    def conflicted(self) -> tuple[str, str]:
        mine = BASE.replace("r1 img @10,20", "r1 img @40,20")
        theirs = BASE.replace("r1 img @10,20", "r1 img @70,20")
        return mine, theirs

    def test_clash_is_structured_and_names_the_key(self) -> None:
        mine, theirs = self.conflicted()
        got = moodmerge.merge_texts(BASE, mine, theirs)
        self.assertEqual(len(got.clashes), 1)
        clash = got.clashes[0]
        self.assertEqual(clash.key, "ref r1|x")
        self.assertEqual((clash.mine, clash.theirs, clash.took), ("40", "70", "mine"))
        self.assertIn("kept mine (40) over theirs (70)", got.conflicts[0])

    def test_prefer_hands_one_field_to_the_other_author(self) -> None:
        mine, theirs = self.conflicted()
        got = moodmerge.merge_texts(BASE, mine, theirs, prefer=["ref r1|x"])
        ref = {r.id: r for r in got.board.refs}["r1"]
        self.assertEqual(ref.x, 70)
        self.assertEqual(got.taken_from_disk, 1)
        self.assertEqual(got.clashes[0].took, "theirs")
        # y was untouched by both sides, so it must not have moved with x
        self.assertEqual(ref.y, 20)
        self.assertTrue(got.clean, "a settled clash is no longer an open conflict")

    def test_prefer_only_moves_the_field_it_names(self) -> None:
        mine = BASE.replace("r1 img @10,20", "r1 img @40,20")
        theirs = BASE.replace("r1 img @10,20", "r1 img @70,60")
        got = moodmerge.merge_texts(BASE, mine, theirs, prefer=["ref r1|y"])
        ref = {r.id: r for r in got.board.refs}["r1"]
        self.assertEqual((ref.x, ref.y), (40, 60))
        self.assertEqual(len(got.conflicts), 1)
        self.assertIn("ref r1: x differs", got.conflicts[0])

    def test_unknown_prefer_keys_change_nothing(self) -> None:
        mine, theirs = self.conflicted()
        plain = moodmerge.merge_texts(BASE, mine, theirs)
        noisy = moodmerge.merge_texts(BASE, mine, theirs, prefer=["ref r9|x", "nonsense"])
        self.assertEqual(moodfmt.serialize(plain.board), moodfmt.serialize(noisy.board))

    def test_delete_versus_edit_can_be_settled_either_way(self) -> None:
        dropped = BASE.replace('a1 r1 box 10,20,30,40 "top edge is too bright"\n', "")
        reworded = BASE.replace("top edge is too bright", "top edge is blown out")
        kept = moodmerge.merge_texts(BASE, dropped, reworded)
        self.assertEqual([a.id for a in kept.board.annots], ["a1"])
        self.assertEqual(kept.board.annots[0].note, "top edge is blown out")
        # "theirs" here means the edited annotation survives my delete
        restored = moodmerge.merge_texts(BASE, dropped, reworded, prefer=["annot a1|*"])
        self.assertEqual([a.id for a in restored.board.annots], ["a1"])
        self.assertEqual(len(restored.settled), 1)
        # "!key" is the other direction: my delete stands
        gone = moodmerge.merge_texts(BASE, dropped, reworded, prefer=["!annot a1|*"])
        self.assertEqual([a.id for a in gone.board.annots], [])
        self.assertTrue(gone.clean)


if __name__ == "__main__":
    unittest.main()
