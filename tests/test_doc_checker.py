"""check_docs must replay what the doc teaches, and fail when a replay breaks.

Two failures motivated these tests, both found by a reviewer who did not write
the checker:

  * a command that *creates* `board.mood` was skipped for *using* `board.mood`,
    so the tutorial's own first step never ran — and neither did the 27 steps
    after it. "0 failed" meant "0 of the interesting commands attempted".
  * because those steps were skipped, an invalid flag dropped into one of them
    still printed `0 failed`, exit 0. A skip that hides a break is worse than no
    coverage claim at all.

So: a doc that creates a file may use it later (no skip), and a broken command
inside a fence fails the check even when its neighbours pass.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "check_docs.py"


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECK), "--root", str(root), "--no-links", *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


def load_checker():
    """The script as a module, so a rule that needs a real publisher can be pinned."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("check_docs_under_test", CHECK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DocChecker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "moodboard").symlink_to(ROOT / "moodboard")
        (self.root / "examples").symlink_to(ROOT / "examples")
        self.addCleanup(self._tmp.cleanup)

    def write(self, text: str) -> None:
        (self.root / "docs" / "tutorial.md").write_text(text, encoding="utf-8")

    def test_a_page_may_print_the_checker_without_replaying_itself_for_ever(self) -> None:
        # A page whose last check is `scripts/check_docs.py` re-enters the run.
        # Before the depth guard that spun until the timeout and printed
        # nothing at all, which reads like a hang rather than a skip.
        (self.root / "scripts").mkdir()
        shutil.copy2(CHECK, self.root / "scripts" / "check_docs.py")
        self.write(
            "```bash\n"
            # `--no-links` only because this synthetic tree has no docs/README
            # to resolve against; the point under test is the re-entry guard.
            "python3 scripts/check_docs.py --no-links\n"
            "```\n"
        )
        result = run(self.root, "--doc", "tutorial.md")
        self.assertEqual(
            result.returncode, 0,
            f"a self-replay should be skipped, not run; stdout={result.stdout!r}",
        )
        self.assertIn("0 failed", result.stdout, result.stdout)

    def test_file_created_by_the_doc_may_be_used_later(self) -> None:
        self.write(
            "```bash\n"
            "python3 moodboard/moodfmt.py new invitation --title T "
            '--scope "feature wall" --intent "warm" --out board.mood\n'
            "python3 moodboard/moodview.py board.mood -o board.html\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("2 replayed", result.stdout)
        self.assertIn("0 not run", result.stdout)

    def test_a_broken_command_in_a_fence_fails_the_check(self) -> None:
        self.write(
            "```bash\n"
            "python3 moodboard/moodfmt.py new invitation --title T "
            '--scope "feature wall" --intent "warm" --out board.mood\n'
            "python3 moodboard/moodview.py board.mood "
            "--render-html-that-does-not-exist board.html\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("1 failed", result.stdout)

    def test_a_documented_exit_code_is_compared_with_the_measured_one(self) -> None:
        self.write(
            "```bash\n"
            "python3 moodboard/moodfmt.py new invitation --title T "
            '--scope "feature wall" --intent "warm" --out board.mood\n'
            "python3 moodboard/moodview.py missing.mood -o board.html\n"
            "# exit 2\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_skipped_commands_are_named_not_counted(self) -> None:
        self.write("```bash\npython3 moodboard/moodfmt.py view ALPHA.mood\n```\n")
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("not run", result.stdout)
        self.assertIn("placeholder", result.stdout)

    def test_a_console_fence_is_executed_like_a_shell_fence(self) -> None:
        # The quality page's own re-score recipe is a ```console block. When only
        # bash/sh/shell/plain were executed, a bogus flag there was invisible.
        self.write(
            "```console\n"
            "$ python3 moodboard/moodfmt.py view --this-flag-does-not-exist\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("1 failed", result.stdout)

    def test_a_shell_form_the_checker_did_not_anticipate_still_runs(self) -> None:
        self.write(
            "```bash\n"
            "cd moodboard && python3 moodfmt.py new invitation --title T "
            '--scope "feature wall" --intent "warm" --out ../fresh-board.mood\n'
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 replayed", result.stdout)

    def test_a_command_in_a_fence_that_is_not_executed_must_be_labelled(self) -> None:
        self.write("```text\npython3 moodboard/moodfmt.py view board.mood\n```\n")
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("not labelled", result.stdout)

        self.write(
            "```text\n"
            "# not replayed: this transcript is what a model printed\n"
            "python3 moodboard/moodfmt.py view board.mood\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("this transcript is what a model printed", result.stdout)

    def test_a_command_cannot_write_outside_the_sandbox(self) -> None:
        """`cd` through a symlinked tree put the shell back in the real repo.

        A reviewer proved the "sandbox" was only a cwd by dropping a `mkdir -p`
        for their own scratch directory into a fence: it ran, and it survived.
        """
        self.write("```bash\ncd moodboard && touch ../escaped-by-a-doc.txt\n```\n")
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.root / "escaped-by-a-doc.txt").exists())

    def test_the_documented_status_is_compared_with_the_real_one(self) -> None:
        body = (
            "```bash\n"
            'python3 -c "import sys; sys.exit(2)"\n'
            "$ echo $?\n"
            "{status}\n"
            "```\n"
        )
        self.write(body.format(status="2"))
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        self.write(body.format(status="3"))
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("prints '2', doc says 3", result.stdout)

    # -- fences a scanner can miss ------------------------------------------
    #
    # Each of these is a shape GitHub renders and the first scanner did not
    # read: the command was never replayed, never listed, never counted. A
    # "0 failed" that skipped the fence is the failure mode these pin down.

    def test_a_command_in_an_indented_fence_is_replayed(self) -> None:
        self.write(
            "1. Do this step.\n"
            "\n"
            "   ```bash\n"
            "   python3 moodboard/moodfmt.py view --no-such-flag\n"
            "   ```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("1 failed", result.stdout)

    def test_a_command_in_a_tilde_fence_is_replayed(self) -> None:
        self.write(
            "~~~bash\n"
            "python3 moodboard/moodfmt.py view --no-such-flag\n"
            "~~~\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("1 failed", result.stdout)

    def test_a_command_inside_a_longer_fence_is_replayed(self) -> None:
        # A markdown example of markdown: the inner fence is what a reader copies.
        self.write(
            "````markdown\n"
            "```bash\n"
            "python3 moodboard/moodfmt.py view --no-such-flag\n"
            "```\n"
            "````\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("1 failed", result.stdout)

    def test_an_unterminated_fence_is_a_failure_not_a_silent_gap(self) -> None:
        # A fence that opens and never closes renders nothing on GitHub, and the
        # checker used to drop its commands without replaying or listing them.
        self.write(
            "# Tutorial\n\n"
            "```bash\n"
            "python3 -c 'import sys; sys.exit(7)'\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("never closed", result.stdout)
        self.assertIn("tutorial.md:3", result.stdout)

    def test_a_failure_names_the_line_the_reader_would_open(self) -> None:
        self.write(
            "# Tutorial\n"
            "\n"
            "Some prose.\n"
            "\n"
            "```bash\n"
            'python3 -c "import sys; sys.exit(2)"\n'
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("tutorial.md:6", result.stdout)

    # -- lines that are not commands ---------------------------------------

    def test_prose_with_a_slash_is_not_a_command(self) -> None:
        # Real text from the studio example: a path-looking word in a sentence,
        # and a spec grammar line. Neither may be read as shell.
        self.write(
            "```text\n"
            "feat/headline-depth, before the fix (expect exit 4)   → 3 findings\n"
            "mood/1 <board-id>                          # line 1, mandatory\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("not labelled", result.stdout)

    def test_transcript_output_is_not_replayed_as_shell(self) -> None:
        # `what` is a real program on macOS (/usr/bin/what), so a transcript line
        # reading "what it is doing." must not be run as a command.
        self.write(
            "```console\n"
            "$ echo ok\n"
            "ok\n"
            "what it is doing.\n"
            "$ echo $?\n"
            "0\n"
            "```\n"
        )
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 failed", result.stdout)

    # -- a skip must still prove the command parses ------------------------

    def test_a_server_command_with_a_bad_flag_still_fails(self) -> None:
        scripts = self.root / "scripts"
        scripts.mkdir()
        (scripts / "serve.py").write_text(
            "import argparse\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('board')\n"
            "p.parse_args()\n",
            encoding="utf-8",
        )
        self.write("```bash\npython3 scripts/serve.py board.mood --no-such-flag\n```\n")
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("its own parser rejects the documented arguments", result.stdout)

    # -- a selector that matches nothing is not a pass ---------------------

    def test_a_selector_that_matches_nothing_is_an_error(self) -> None:
        """`--doc quickstart.md` printed the same output as a correct page.

        Re-scoring one row runs `--doc`; against a tree where the file had been
        renamed — or one where it was never there — that printed `0 replayed …
        0 failed` and exited 0. The selector is now a claim about the tree: no
        match is a failure that names what the tree does have.
        """
        self.write("```bash\npython3 -c \"print(1)\"\n```\n")
        selected = run(self.root, "--doc", "tutorial.md")
        self.assertEqual(selected.returncode, 0, selected.stdout + selected.stderr)
        self.assertIn("1 replayed", selected.stdout)

        missing = run(self.root, "--doc", "quickstart.md")
        self.assertEqual(missing.returncode, 1, missing.stdout + missing.stderr)
        self.assertIn("no document matches --doc quickstart.md", missing.stdout)
        self.assertIn("docs/tutorial.md", missing.stdout)

    # -- a page that is never published has to say so ----------------------

    def test_a_page_in_docs_that_is_never_published_has_to_say_so(self) -> None:
        """The scan set is the publisher's plan, so a stray page was invisible.

        A new `docs/*.md` that nobody added to the manifest is neither checked
        nor published, and the gate printed `0 failed` for the same reason a
        correct tree does. It may stay private, but the page has to say why.
        """
        src = self.root / "src"
        (src / "docs").mkdir(parents=True)
        (src / "docs" / "planned.md").write_text("# planned\n", encoding="utf-8")
        (src / "docs" / "private.md").write_text("# internal notes\n", encoding="utf-8")
        (src / "docs" / "quiet.md").write_text(
            "# internal notes\n\n<!-- not published: machine-specific -->\n",
            encoding="utf-8",
        )
        publisher = self.root / "publish_moodboard.py"
        publisher.write_text(
            f'SRC = "{src}"\nMANIFEST = [("docs/planned.md", "planned.md")]\n',
            encoding="utf-8",
        )
        checker = load_checker()
        self.assertEqual(
            checker.unpublished_docs(src, [src / "docs" / "planned.md"], publisher=publisher),
            ["docs/private.md"],
            "only the page that does not say why should be reported",
        )

    def test_a_doc_path_that_does_not_exist_is_an_error_not_a_basename_match(self) -> None:
        # `--doc moodboard/AGENTS.md` used to pass against a tree with no such
        # file, because the match was on the basename and some AGENTS.md existed.
        # A documented path that resolves to nothing is a doc bug, not a pass.
        self.write("```bash\ntrue\n```\n")
        result = run(self.root, "--doc", "docs/AGENTS.md")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no such document", result.stdout)


class QualityRubric(unittest.TestCase):
    """The page that scores this repo is published, so a lost row is a lost score.

    Eight areas, each decided by a command, each held at 9.5. If a row is
    dropped, the page still reads as a full pass; if a row is scored on prose,
    the command it names is decoration. Both are failures here.
    """

    def test_eight_rows_and_every_row_names_a_command(self) -> None:
        # Probe both layouts: the source tree prefixes docs pages, the published
        # mirror does not. This test ships into that mirror, and tests are
        # published byte for byte — so it must open whichever name is there.
        for candidate in ("moodboard-quality.md", "quality.md"):
            if (ROOT / "docs" / candidate).is_file():
                page = ROOT / "docs" / candidate
                break
        else:  # pragma: no cover - a tree with no rubric page
            self.fail("no scoring page under docs/")
        text = page.read_text(encoding="utf-8")
        rows = [line for line in text.splitlines() if re.match(r"^\|\s*\d+\s*\|", line)]
        numbers = [line.strip("| ").split("|")[0].strip() for line in rows]
        self.assertEqual(numbers, [str(n) for n in range(1, 11)], "the rubric lost or reordered a row")
        for line in rows:
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            self.assertGreaterEqual(len(cells), 4, f"a row is missing a cell: {line[:60]}")
            if cells[0] in {str(n) for n in range(1, 9)}:
                # A bare module id (`tests.test_moodfmt`) is not a command: pasted
                # into a shell it is command-not-found. The cell has to open with
                # an invocation someone can run — python3 itself, or one shell loop
                # whose body runs python3 once per line (row 6's five exit codes),
                # which is still a single paste-and-run line rather than four
                # fragments joined by an ellipsis.
                self.assertRegex(
                    cells[2],
                    r"^`(python3 |for [^`]*; do [^`]*python3 )",
                    f"row {cells[0]} does not open with a runnable command",
                )
                self.assertEqual(cells[-1], "9.5", f"row {cells[0]} is not scored 9.5")
            else:
                self.assertEqual(
                    cells[-1], "**open**",
                    f"row {cells[0]} is not a command, so it may only be open, not scored",
                )



class UnpublishedPages(unittest.TestCase):
    """A page in `docs/` that no reader can see is a page nobody checks.

    In the published tree there is no publisher to ask, so the manifest it wrote
    is the plan; a `docs/*.md` missing from it must fail unless the page itself
    says why it stays private.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "spec.md").write_text("# spec\n", encoding="utf-8")
        (self.root / "docs" / "litter.md").write_text("# litter\n", encoding="utf-8")
        (self.root / "MANIFEST.sha256").write_text(
            "0" * 64 + "  docs/spec.md\n", encoding="utf-8"
        )
        self.addCleanup(self._tmp.cleanup)

    def missing(self) -> list[str]:
        return load_checker().unpublished_docs(
            self.root, [], publisher=Path("/nonexistent/publish_moodboard.py")
        )

    def test_a_page_the_manifest_never_claimed_is_a_failure(self) -> None:
        self.assertEqual([Path(p).name for p in self.missing()], ["litter.md"])

    def test_a_page_one_directory_down_is_still_a_page(self) -> None:
        # The scan was a flat `docs/*.md` glob, so a page the manifest never
        # claimed sat one directory below the scan and the gate certified it.
        (self.root / "docs" / "review").mkdir()
        (self.root / "docs" / "review" / "deep.md").write_text("# deep\n", encoding="utf-8")
        self.assertEqual(
            sorted(Path(p).name for p in self.missing()), ["deep.md", "litter.md"]
        )

    def test_a_planned_page_one_directory_down_is_not_litter(self) -> None:
        (self.root / "docs" / "review").mkdir()
        (self.root / "docs" / "review" / "deep.md").write_text("# deep\n", encoding="utf-8")
        (self.root / "MANIFEST.sha256").write_text(
            "0" * 64 + "  docs/spec.md\n" + "0" * 64 + "  docs/review/deep.md\n",
            encoding="utf-8",
        )
        self.assertEqual([Path(p).name for p in self.missing()], ["litter.md"])

    def test_the_page_may_say_why_it_stays_private(self) -> None:
        (self.root / "docs" / "litter.md").write_text(
            "<!-- not published: a private note -->\n# litter\n", encoding="utf-8"
        )
        self.assertEqual(self.missing(), [])

    def test_a_selected_page_outside_the_plan_still_fails(self) -> None:
        # `--doc docs/litter.md` used to certify exactly the page no reader can
        # see: the plan check ran only in the full scan.
        (self.root / "moodboard").mkdir()
        result = run(self.root, "--doc", "docs/litter.md")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("not published", result.stdout)

    def test_selecting_a_planned_page_is_not_dragged_down_by_litter(self) -> None:
        (self.root / "moodboard").mkdir()
        result = run(self.root, "--doc", "docs/spec.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ProsePaths(unittest.TestCase):
    """A path a page names in prose is a promise, and promises get checked.

    The gate printed `0 broken link(s)` on a page that sent a reader to
    `docs/board-review/hostile.md`, because only `[text](target)` was ever
    resolved. A repository path in backticks is the same promise in a sentence.
    The escape hatch exists so a citation of another project's file — or a path
    the reader will create — can still be mentioned.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        self.addCleanup(self._tmp.cleanup)

    def page(self, prose: str) -> Path:
        path = self.root / "docs" / "tutorial.md"
        path.write_text(f"# Tutorial\n\n{prose}\n", encoding="utf-8")
        return path

    def flags(self, prose: str) -> list[str]:
        return load_checker().check_links(self.root, [self.page(prose)])

    def test_a_named_repo_path_that_does_not_exist_is_a_failure(self) -> None:
        problems = self.flags("Then open `docs/never-written.md` and read it.")
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("missing named path target docs/never-written.md", problems[0])

    def test_a_broken_link_is_counted_in_the_summary_it_fails(self) -> None:
        """`0 failed` above an exit code of 1 was the summary contradicting itself.

        A link-only failure exited 1 while the count line still read `0 failed`,
        so the one number a reader greps for said the run was clean. The quality
        page claims a broken link is a failure; the total has to agree with the
        exit code, or the summary is the thing that lies.
        """
        (self.root / "moodboard").mkdir()
        self.page("Then read `docs/never-written.md`.")
        result = subprocess.run(
            [sys.executable, str(CHECK), "--root", str(self.root)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("missing named path target docs/never-written.md", result.stdout)
        self.assertIn("1 failed", result.stdout)
        self.assertNotIn("0 failed", result.stdout)

    def test_the_escape_hatch_names_why_it_is_not_here(self) -> None:
        # Cited, not shipped: the marker says so where a reader can see it.
        self.assertEqual(
            self.flags("See `docs/never-written.md` — not in this tree: another project's."),
            [],
        )

    def test_a_second_name_is_only_the_publisher_s_own_rename(self) -> None:
        source = self.root / "scripts"
        source.mkdir()
        (self.root / "docs" / "x.md").write_text("# x\n", encoding="utf-8")
        publisher = source / "publish_moodboard.py"
        publisher.write_text(
            'MANIFEST = [("docs/moodboard-x.md", "docs/x.md")]\n', encoding="utf-8"
        )
        # In the source tree the page's own name is the source-side one.
        self.assertEqual(self.flags("The page is `docs/moodboard-x.md`."), [])
        self.assertEqual(self.flags("The page is `docs/x.md`."), [])
        # With no publisher there is no second name: a clone must open what it has.
        publisher.unlink()
        checker = load_checker()
        self.assertEqual(checker.layout_aliases("docs/x.md", self.root), {"docs/x.md"})
        self.assertEqual(
            len(checker.check_links(self.root, [self.page("The page is `docs/moodboard-x.md`.")])),
            1,
        )

    def test_a_named_directory_that_does_not_exist_is_a_failure(self) -> None:
        # The path ending in `/` was read as "some directory somewhere" and
        # never resolved. `docs/board-review/` shipped that way into a tree
        # where only `docs/review/` exists, and the gate said nothing.
        problems = self.flags("The packets live in `docs/never-a-directory/` today.")
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("missing named directory docs/never-a-directory/", problems[0])

    def test_a_named_directory_that_exists_is_fine(self) -> None:
        (self.root / "docs" / "review").mkdir()
        self.assertEqual(self.flags("The packets live in `docs/review/`."), [])

    def test_a_directory_moves_with_the_files_the_publisher_moved(self) -> None:
        (self.root / "docs" / "review").mkdir()
        publisher = self.root / "scripts" / "publish_moodboard.py"
        publisher.parent.mkdir()
        publisher.write_text(
            'MANIFEST = [("docs/board-review/hostile.md", "docs/review/hostile.md")]\n',
            encoding="utf-8",
        )
        self.assertEqual(self.flags("The packet is in `docs/board-review/`."), [])
        publisher.unlink()
        problems = self.flags("The packet is in `docs/board-review/`.")
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("missing named directory docs/board-review/", problems[0])


if __name__ == "__main__":
    unittest.main()
