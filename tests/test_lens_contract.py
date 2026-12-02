"""The lens contract, tested as a promise rather than a feature.

Each test names the clause it protects. If one of these goes red, a lens has been
given power it must not have: approving, gating, or inventing evidence.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOOD = ROOT / "moodboard"
for _sub in (MOOD, MOOD / "tools"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

import moodfmt  # noqa: E402
import lenses  # noqa: E402
from lenses import contract, registry, runner  # noqa: E402

PACKS = MOOD / "lenses" / "packs"
FIXTURES = MOOD / "lenses" / "fixtures"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _layout import examples as _examples_dir  # noqa: E402

EXAMPLES = _examples_dir()
GOOD = EXAMPLES / "home-automation.mood"
SLOP = EXAMPLES / "beige-saas.mood"
CLI = MOOD / "moodlens.py"
SKILLS = PACKS / "claude-design" / "skills"


def write_pack(directory: Path, **overrides) -> Path:
    """A minimal valid pack, with one key changed per test."""
    pack = directory / "pack"
    pack.mkdir(parents=True, exist_ok=True)
    spec = {
        "format": "moodlens/1",
        "id": "demo",
        "version": "2026.11",
        "method": "source",
        "about": "a pack built by a test",
        "run": [sys.executable, "lens.py"],
    }
    spec.update(overrides)
    (pack / "lens.json").write_text(json.dumps(spec))
    (pack / "lens.py").write_text(
        "import json,sys\n"
        "sys.stdin.read()\n"
        "json.dump({'lens': 'demo@2026.11', 'findings': [], 'body': 'quiet'}, sys.stdout)\n"
    )
    return pack


class PackValidation(unittest.TestCase):
    """A malformed pack is loud even when nobody asked for it by name."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def assert_refused(self, match: str, **overrides):
        pack = write_pack(self.dir, **overrides)
        with self.assertRaises(contract.LensError) as caught:
            registry.load_pack(pack)
        self.assertIn(match, str(caught.exception))

    def test_accepts_a_minimal_pack(self):
        spec = registry.load_pack(write_pack(self.dir))
        self.assertEqual(spec.address, "demo@2026.11")
        self.assertTrue(spec.runnable)

    def test_unknown_key_fails_hard(self):
        # Same reasoning as .mood itself: a typo must not become a rule nobody reads.
        self.assert_refused("unknown key(s) severity", severity="error")

    def test_format_must_match(self):
        self.assert_refused("format must be", format="moodlens/2")

    def test_id_must_be_a_slug(self):
        self.assert_refused("id", id="Demo Lens")

    def test_version_must_be_dated_or_numbered(self):
        self.assert_refused("version", version="latest")

    def test_method_must_be_known(self):
        self.assert_refused("method", method="vibes")

    def test_about_is_required(self):
        self.assert_refused("about", about="  ")

    def test_run_and_builtin_are_exclusive(self):
        self.assert_refused("not both", builtin="stub")

    def test_timeout_is_bounded(self):
        self.assert_refused("timeout", timeout=99999)

    def test_spec_only_pack_is_listed_but_cannot_run(self):
        spec = registry.load_pack(write_pack(self.dir, run=[]))
        self.assertFalse(spec.runnable)
        result = runner.run(spec, "mood/1 demo\n")
        self.assertEqual(result.state, "unavailable")
        self.assertIn("spec-only", result.detail)


class Addresses(unittest.TestCase):
    def test_unversioned_name_resolves_when_unambiguous(self):
        spec = registry.resolve("tells", [str(PACKS)])
        self.assertEqual(spec.address, "tells@2026.11")

    def test_unknown_lens_lists_what_is_there(self):
        with self.assertRaises(contract.LensError) as caught:
            registry.resolve("nope@1", [str(PACKS)])
        self.assertIn("stub@1", str(caught.exception))

    def test_two_packs_cannot_share_a_version(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            write_pack(Path(one))
            write_pack(Path(two))
            with self.assertRaises(contract.LensError) as caught:
                registry.discover([one, two])
            self.assertIn("declared twice", str(caught.exception))


class QuoteCheck(unittest.TestCase):
    """A finding that cannot point at the board is not a finding."""

    SPEC = contract.Spec(id="t", version="1", method="source", about="x", run=("true",))
    BOARD = "mood/1 demo\n\n[brief]\npalette #112233 by hand,  a slow fade\n"

    def payload(self, **finding):
        body = {"rule": "X01", "subject": "palette", "message": "m", "quote": "palette #112233"}
        body.update(finding)
        return json.dumps({"lens": "t@1", "findings": [body]})

    def test_a_real_quote_is_accepted(self):
        result = runner.accept(self.SPEC, self.payload(), self.BOARD)
        self.assertEqual(result.state, "reported")
        self.assertEqual(result.findings[0].rule, "X01")

    def test_whitespace_differences_are_forgiven(self):
        result = runner.accept(self.SPEC, self.payload(quote="a slow   fade"), self.BOARD)
        self.assertEqual(result.state, "reported")

    def test_an_invented_quote_refuses_the_whole_lens(self):
        result = runner.accept(self.SPEC, self.payload(quote="a palette of five creams"), self.BOARD)
        self.assertEqual(result.state, "unavailable")
        self.assertIn("not in this board", result.detail)
        self.assertFalse(result.findings)

    def test_a_missing_quote_is_refused(self):
        spayload = json.dumps({"lens": "t@1", "findings": [{"rule": "X01", "message": "m"}]})
        self.assertIn("quote", runner.accept(self.SPEC, spayload, self.BOARD).detail)

    def test_a_lens_cannot_call_a_finding_an_error(self):
        result = runner.accept(self.SPEC, self.payload(severity="error"), self.BOARD)
        self.assertEqual(result.state, "unavailable")
        self.assertIn("severity", result.detail)

    def test_unknown_finding_keys_are_refused(self):
        result = runner.accept(self.SPEC, self.payload(confidence=0.9), self.BOARD)
        self.assertIn("unknown key", result.detail)

    def test_a_lens_cannot_claim_to_be_another_lens(self):
        payload = json.dumps({"lens": "someone-else@9", "findings": []})
        self.assertIn("but the pack is", runner.accept(self.SPEC, payload, self.BOARD).detail)

    def test_a_lens_cannot_monologue_at_the_reviewer(self):
        result = runner.accept(self.SPEC, self.payload(message="m" * (contract.MAX_MESSAGE + 1)), self.BOARD)
        self.assertEqual(result.state, "unavailable")
        self.assertIn("cap is", result.detail)

    def test_a_lens_cannot_flood_the_review(self):
        finding = {"rule": "X01", "message": "m", "quote": "palette #112233"}
        payload = json.dumps({"lens": "t@1", "findings": [finding] * (contract.MAX_FINDINGS + 1)})
        self.assertIn("caps a lens", runner.accept(self.SPEC, payload, self.BOARD).detail)

    def test_chatty_output_is_unavailable_not_empty(self):
        result = runner.accept(self.SPEC, "Sure! The board looks quite nice overall.", self.BOARD)
        self.assertEqual(result.state, "unavailable")
        self.assertIn("not JSON", result.detail)


class NeverApproves(unittest.TestCase):
    """No state in the contract can be read as consent."""

    def test_states_are_closed(self):
        self.assertEqual(set(contract.STATES), {"reported", "nothing", "unavailable"})
        self.assertNotIn("approved", contract.STATES)
        self.assertNotIn("clean", contract.STATES)

    def test_a_broken_lens_does_not_produce_findings_or_consent(self):
        spec = registry.load_pack(FIXTURES / "liar")
        result = runner.run(spec, SLOP.read_text())
        self.assertEqual(result.state, "unavailable")
        self.assertEqual(result.findings, [])
        self.assertTrue(result.loud)

    def test_a_lens_that_cannot_read_the_board_says_so(self):
        spec = registry.resolve("stub@1", [str(PACKS)])
        result = runner.run(spec, "mood/1 broken\n\n[refs]\nr1 color @nope 10x10 #fff\n", board=None)
        self.assertEqual(result.state, "unavailable")
        self.assertIn("did not parse", result.detail)

    def test_a_lens_that_is_told_nothing_still_says_nothing(self):
        spec = registry.resolve("tells", [str(PACKS)])
        result = runner.run(spec, "mood/1 empty\n")
        self.assertEqual(result.state, "nothing")


class TellsLens(unittest.TestCase):
    """The shipped lens has to be useful on a real board and quiet on a careful one."""

    def run_on(self, path: Path):
        spec = registry.resolve("tells@2026.11", [str(PACKS)])
        return runner.run(spec, path.read_text(), board=moodfmt.load(path))

    def test_the_by_the_numbers_board_sets_off_every_rule(self):
        result = self.run_on(SLOP)
        self.assertEqual(result.state, "reported")
        self.assertEqual({f.rule for f in result.findings}, {"T01", "T02", "T03", "T04", "T05"})

    def test_the_careful_board_is_mostly_quiet(self):
        result = self.run_on(GOOD)
        self.assertLessEqual(len(result.findings), 1)
        self.assertNotIn("T01", {f.rule for f in result.findings})

    def test_every_finding_in_the_demo_quotes_its_board(self):
        for path in (GOOD, SLOP):
            text = path.read_text()
            for finding in self.run_on(path).findings:
                self.assertTrue(runner.quoted(finding, text), f"{path.name} {finding.rule}")

    def test_reviewing_does_not_touch_the_board(self):
        # A review is a reading. Old boards must keep reading identically under new lenses.
        before = GOOD.read_bytes()
        moodfmt.serialize(moodfmt.load(GOOD))
        self.run_on(GOOD)
        self.assertEqual(GOOD.read_bytes(), before)


class ClaudeBridge(unittest.TestCase):
    """A design skill pack runs next to the standard, through the CLI, unprivileged."""

    def setUp(self):
        self.spec = registry.resolve("claude-design", [str(PACKS)])
        self.env = {**os.environ, "CLAUDE_SKILLS_DIR": str(SKILLS)}
        self.env["PATH"] = str(FIXTURES / "fake-claude") + os.pathsep + self.env["PATH"]

    def speak(self, mode: str):
        self.env["FAKE_CLAUDE_MODE"] = mode
        # The bridge reads its env; the runner passes ours through.
        previous = dict(os.environ)
        os.environ.update(self.env)
        try:
            return runner.run(self.spec, SLOP.read_text())
        finally:
            os.environ.clear()
            os.environ.update(previous)

    def test_a_skill_pack_produces_a_finding_that_quotes_the_board(self):
        result = self.speak("ok")
        self.assertEqual(result.state, "reported", result.detail)
        self.assertTrue(runner.quoted(result.findings[0], SLOP.read_text()))

    def test_a_model_that_invents_a_quote_is_refused(self):
        result = self.speak("lie")
        self.assertEqual(result.state, "unavailable")
        self.assertIn("not in this board", result.detail)

    def test_an_expired_login_is_reported_as_itself(self):
        result = self.speak("error")
        self.assertEqual(result.state, "unavailable")
        self.assertIn("Failed to authenticate", result.detail)

    def test_prose_instead_of_json_is_unavailable(self):
        result = self.speak("prose")
        self.assertEqual(result.state, "unavailable")
        self.assertIn("structured result", result.detail)

    def test_without_the_skill_directory_it_declines(self):
        spec = self.spec
        previous = os.environ.pop("CLAUDE_SKILLS_DIR", None)
        try:
            result = runner.run(spec, SLOP.read_text())
        finally:
            if previous is not None:
                os.environ["CLAUDE_SKILLS_DIR"] = previous
        self.assertEqual(result.state, "unavailable")
        self.assertIn("CLAUDE_SKILLS_DIR", result.detail)


class CodexLens(unittest.TestCase):
    """The model pack declines in words when the CLI is not there."""

    def test_it_declares_itself_as_a_model_lens(self):
        spec = registry.resolve("codex-critic", [str(PACKS)])
        self.assertEqual(spec.method, "model")
        self.assertTrue(spec.runnable)

    def test_without_the_cli_it_says_so(self):
        spec = registry.resolve("codex-critic", [str(PACKS)])
        previous = os.environ.get("PATH", "")
        # A PATH with python3 on it and no codex: the pack runs, the CLI it wants
        # is missing, and the review has to say which of the two it was.
        with tempfile.TemporaryDirectory() as only_python:
            os.symlink(sys.executable, Path(only_python) / "python3")
            os.environ["PATH"] = only_python
            try:
                result = runner.run(spec, SLOP.read_text())
            finally:
                os.environ["PATH"] = previous
        self.assertEqual(result.state, "unavailable")
        self.assertIn("codex CLI is not on PATH", result.detail)


class StubLens(unittest.TestCase):
    def test_the_builtin_stub_speaks_through_the_contract(self):
        spec = registry.resolve("stub@1", [str(PACKS)])
        result = runner.run(spec, GOOD.read_text(), board=moodfmt.load(GOOD))
        self.assertIn(result.state, ("nothing", "reported"))
        for finding in result.findings:
            self.assertTrue(runner.quoted(finding, GOOD.read_text()))


class Cli(unittest.TestCase):
    """The exit code is the gate's, and only the gate's."""

    def cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True,
            text=True,
            env={**os.environ, **(env or {})},
        )

    def test_listing_shows_method_and_runnability(self):
        out = self.cli("list").stdout
        self.assertIn("tells@2026.11", out)
        self.assertIn("stub@1", out)

    def test_show_prints_the_card(self):
        out = self.cli("show", "tells@2026.11").stdout
        self.assertIn("every finding quotes a line from the board", out)
        self.assertIn("never approves", out)

    def test_json_run_is_machine_readable(self):
        proc = self.cli("run", str(SLOP), "--only", "tells", "--json")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["lenses"][0]["state"], "reported")
        self.assertEqual(len(payload["lenses"][0]["findings"]), 5)

    def test_lenses_cannot_fail_a_board_that_passes_the_gate(self):
        proc = self.cli("run", str(SLOP), "--only", "tells")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("reported", proc.stdout)

    def test_an_unavailable_lens_is_not_an_approval(self):
        # You asked for this lens. It did not run. That is not "fine" — a script
        # reading the exit code would take 0 for a review that never happened.
        proc = self.cli("run", str(SLOP), "--only", "claude-design", env={"CLAUDE_SKILLS_DIR": ""})
        self.assertEqual(proc.returncode, 5)
        self.assertIn("not an approval", proc.stdout)

    def test_saying_yes_to_a_review_that_did_not_happen_is_explicit(self) -> None:
        proc = self.cli(
            "run", str(SLOP), "--only", "claude-design", "--allow-unavailable",
            env={"CLAUDE_SKILLS_DIR": ""},
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("not an approval", proc.stdout)

    def test_the_stub_is_wiring_and_never_counts_as_a_review(self) -> None:
        """`--only stub` used to exit 0 while printing "no lens produced a result".

        The stub always answers "nothing to object to", so counting it as a lens
        that produced something made the documented failure branch dead code — a
        machine with no working lens reported success to the shell.
        """
        proc = self.cli("run", str(SLOP), "--only", "stub")
        self.assertEqual(proc.returncode, 5, proc.stdout)
        self.assertIn("no lens produced a result", proc.stdout)
        allowed = self.cli("run", str(SLOP), "--only", "stub", "--allow-unavailable")
        self.assertEqual(allowed.returncode, 0, allowed.stdout)

    def test_strict_lenses_is_opt_in_and_says_5(self):
        proc = self.cli("run", str(SLOP), "--only", "claude-design", "--strict-lenses", env={"CLAUDE_SKILLS_DIR": ""})
        self.assertEqual(proc.returncode, 5)

    def test_strict_lenses_turns_a_lens_finding_into_4(self):
        """The 4 must come from the lens, not from a profile the board already fails.

        The documented exercise used `beige-saas` with the studio profile, which
        exits 4 for its own reasons, so the row proved nothing about findings.
        With no profile the gate is 0 and the only difference is --strict-lenses.
        """
        soft = self.cli("run", str(SLOP), "--only", "tells")
        self.assertEqual(soft.returncode, 0, soft.stdout)
        strict = self.cli("run", str(SLOP), "--only", "tells", "--strict-lenses")
        self.assertEqual(strict.returncode, 4, strict.stdout)
        self.assertIn("reported", strict.stdout)

    def test_the_gate_and_the_lens_do_not_agree_and_that_is_the_point(self):
        gate = subprocess.run(
            [sys.executable, str(MOOD / "tools" / "check.py"), str(SLOP)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(gate.returncode, 0)
        lens = self.cli("run", str(SLOP), "--only", "tells")
        self.assertIn("5 habit(s)", lens.stdout)


class Mutes(unittest.TestCase):
    """A profile may silence one lens finding. It cannot silence the gate."""

    def profile(self, body: str) -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".moodprofile", delete=False) as handle:
            handle.write(body)
            self.addCleanup(Path(handle.name).unlink)
            return handle.name

    def test_a_mute_needs_a_reason(self):
        import moodprofile

        with self.assertRaises(moodfmt.MoodError) as caught:
            moodprofile.parse_profile(".moodprofile\n[lenses]\nmute tells@2026.11 T02\n")
        self.assertIn("reason", str(caught.exception))

    def test_a_mute_must_live_under_lenses(self):
        import moodprofile

        with self.assertRaises(moodfmt.MoodError) as caught:
            moodprofile.parse_profile(".moodprofile\n[forbid]\nmute tells@2026.11 T02 \"why\"\n")
        self.assertIn("[lenses]", str(caught.exception))

    def test_a_mute_needs_a_versioned_lens(self):
        import moodprofile

        with self.assertRaises(moodfmt.MoodError) as caught:
            moodprofile.parse_profile(".moodprofile\n[lenses]\nmute tells T02 \"why\"\n")
        self.assertIn("version", str(caught.exception))

    def test_a_mute_cannot_touch_a_gate_rule(self):
        import moodprofile

        rules = moodprofile.parse_profile(
            ".moodprofile\n[require]\nrefs >= 99 \"impossible\"\n[lenses]\nmute tells@2026.11 T02 \"noise\"\n"
        )
        findings = moodprofile.check(moodfmt.load(SLOP), rules)
        self.assertEqual([f.rule for f in findings], ["require refs >= 99"])

    def test_the_cli_drops_the_muted_finding_and_says_so(self):
        path = self.profile(".moodprofile\n[lenses]\nmute tells@2026.11 T02 \"seeded on purpose\"\n")
        proc = subprocess.run(
            [sys.executable, str(CLI), "run", str(SLOP), "--profile", path, "--only", "tells", "--json"],
            capture_output=True,
            text=True,
        )
        payload = json.loads(proc.stdout)
        lens = payload["lenses"][0]
        self.assertEqual(lens["muted"], ["T02"])
        self.assertNotIn("T02", [f["rule"] for f in lens["findings"]])
        self.assertIn("T01", [f["rule"] for f in lens["findings"]])

    def test_muting_a_lens_that_is_not_running_changes_nothing(self):
        path = self.profile(".moodprofile\n[lenses]\nmute other@9 Z99 \"irrelevant\"\n")
        proc = subprocess.run(
            [sys.executable, str(CLI), "run", str(SLOP), "--profile", path, "--only", "tells", "--json"],
            capture_output=True,
            text=True,
        )
        lens = json.loads(proc.stdout)["lenses"][0]
        self.assertEqual(lens["muted"], [])
        self.assertEqual(len(lens["findings"]), 5)


if __name__ == "__main__":
    unittest.main()
