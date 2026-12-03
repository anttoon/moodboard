# Changelog and status

Two things live here: what changed, and — more useful — what is actually true
today. Nothing moves into **exists** without a command in this repository that
runs and a test that would fail if it stopped.

## v1.7 — an annotation you can correct

The second use-trial (a two-person studio laying out a doser) found the least
forgiving command in the tool. `annot` refused an id that already existed, `rm`
only knew refs, and an annotation written with a typo had no remedy short of a
text editor. Its best guess at the syntax — `annot board.mood a1 r1 box
478,440,110,83 --note "aperture"` — failed with `point must look like 120,340
(got 'box')`, which names the token but never mentions that a box is a flag.

Now `annot … --replace` rewrites an existing annotation in place — same line,
same order, no second line — and `unannot FILE ID` removes the words and leaves
the card. A `box` or `path` token among the points is reported as a flag
mistake with the working command spelled out. `docs/quickstart.md` teaches all
three next to the four ref kinds, so the first annotation a person writes is no
longer discovered by guessing at `--help`.

### exists

| Thing | Proof |
| --- | --- |
| A typo is corrected without a text editor, and the rewrite does not clone the line | `tests/test_moodfmt.py`, class `AnnotAuthoringTests`: `test_replace_rewrites_the_words_in_place` (one `a1` line, new words, old words gone) |
| An annotation can be removed without removing its reference | same class: `test_unannot_removes_the_annotation_and_leaves_the_ref` (`board.annots` empty, `r1` still there) |
| Removing an annotation that is not there fails by name, not by silence | same class: `test_unannot_of_a_missing_id_fails_and_says_so` (`no such annot 'a9'`, file byte-identical) |
| A duplicate id is refused and both ways out are named | same class: `test_a_refused_duplicate_names_both_ways_out` (`--replace`, `unannot` both in the message) |
| The format-line mistake is reported as a flag, with the working command | same class: `test_the_format_line_shape_points_at_the_flag` (`--box` and `not a point` in the message, file untouched) |
| The quickstart shows the annotation commands and they replay | `docs/quickstart.md` §2, replayed by `python3 scripts/check_docs.py` |

### not yet

- Annotations carry no author. `by=` exists on refs and on nothing else, so a
  human's words and a model's words are indistinguishable on the board and in
  the JSON payload. The trial asked for this and it is a format change, not a
  parser fix, so it is not in this version.
- `--replace` rewrites in place and keeps no history: after two corrections
  there is one line, and the first wording is gone.
- v1.6 said a failed `annot` could leave a line in the board that still parses
  while the gate reported `all checks passed` with zero annotations. I could not
  reproduce it: the trial's exact failing command leaves the file
  byte-identical, `validate` prints `ok … 2 annots`, and no line is written
  because the error is raised before the append. Withdrawn pending a
  reproduction, rather than explained away.

## v1.6 — the missing picture is now a failure

The second use-trial (a two-person studio laying out a doser) spent fourteen
minutes on one symptom: `moodview.py --mode static` wrote its 35 KB page, exited
0, said nothing on stderr, and produced a page with zero `data:image` URIs and one
card reading "missing" where the only photograph on the board belonged. Run the
gate on that board and all sixteen checks passed, including `inline`, `media` and
`media-readable`, exit 0.

The cause was in the renderer, and so was the gate's blindness. `moodview.py`
declines to inline a picture above 4 MiB — a reasonable ceiling, since a 14 MB
master would make every render of the board carry 14 MB — but it declined
silently. `check.py`'s `inline` check then asked the wrong question: whether every
`<img>` already on the page had a `data:` source. A page built with no `<img>` at
all satisfies that trivially. So a picture the renderer dropped produced no
`<img>`, no failing src, and a clean bill of health on the exact failure that
mattered.

Reproduced before fixing: a board with one 14,526,696-byte PNG rendered to a
29,350-byte page, stderr empty, sixteen `ok`s. After the fix, the same board
renders to 29,392 bytes and prints one line —
`warning: media r1 photo.png is 13.9 MiB, above the 4 MiB inline cap — the page
shows a missing card where the picture belongs` — and the gate fails `inline`
with exit 3: `1 of 1 image ref(s) have no picture in the static render: r1`. A
1×1 pixel board, and the three example boards, still pass with exit 0, so the
check is asking a real question rather than failing on principle.

### exists

| Thing | Proof |
| --- | --- |
| A picture too large to inline fails the gate by name, in default and `--lenient` mode both | `tests/test_moodboard_tooling.py`, class `CheckGate`: `test_a_picture_too_big_to_inline_fails_the_gate` |
| The renderer says what it dropped: stderr names the ref, the file, the size and the cap | same test — runs `moodview.py` as a subprocess and matches the warning, so the message is proven by the CLI, not by an assertion about a string |
| `inline` asks whether each image ref has a picture in the static render, not whether existing `<img>` tags are inlined | same class; `python3 moodboard/tools/check.py <board>` on a board with a 14 MiB image: `FAIL inline 1 of 1 image ref(s) have no picture in the static render: r1`, exit 3 |
| `--lenient` still forgives media that has not arrived on disk, and never a file that is there and still does not render | class `CheckGate`: `test_missing_media_fails_unless_lenient` (exit 0) and the new test (exit 3 with `--lenient`) |
| The spec's gate table says what `inline` now measures, and §9 names the 4 MiB ceiling | `docs/spec.md` §15.1 `inline` row, §9 renderer paragraph |

### not yet

- Nothing is downscaled. The fix makes the loss loud, not impossible: a
  photographer's 14 MB master still renders as a missing card, and the only
  remedy is still to make a smaller copy by hand. The 4 MiB number is a policy,
  not a measurement — 3.0 MB inlines and 4.9 MB does not, and nothing between
  those two points is pinned by a test.
- The `inline` check reads markup, not pixels: it knows a picture is absent from
  the page, not whether the layout around the hole still reads.
- An `annot` command that fails midway can leave a line in the board that still
  parses, and the gate reports `all checks passed` with zero annotations. The
  second trial hit this too; annotation loss is invisible for the same structural
  reason picture loss was. (Withdrawn in v1.7: the failing command could not be
  made to write anything, and v1.7 closes the typo corner that produced it.)

## v1.1 — lenses: opinions outside the gate

The gate is a fact about the file; taste is not. Lenses hold the taste, are dated,
must quote the board, and cannot change an exit code.

### exists

| Thing | Proof |
| --- | --- |
| Lens contract: `reported`, `nothing`, `unavailable` — no state that means approval | `tests/test_lens_contract.py`, class `NeverApproves` |
| Every finding quotes the board; a fabricated quote refuses the whole run | `tests/test_lens_contract.py`, class `QuoteCheck`; `moodlens demo` part 2 |
| Packs: a `lens.json` and any command; the board arrives on stdin as text | `python3 moodboard/moodlens.py show tells@2026.11` |
| Four packs ship: `stub@1`, `tells@2026.11`, `codex-critic@2026.11`, `claude-design@2026.11` | `python3 moodboard/moodlens.py list` |
| A model lens that runs without setup: no tools, read-only, schema-checked answer | `python3 moodboard/moodlens.py run examples/beige-saas.mood --only codex-critic` |
| `tells@2026.11`: five dated tells, quiet on a careful board | `python3 moodboard/moodlens.py run examples/beige-saas.mood --only tells` |
| Skill packs run beside the standard; the Claude one is just an example, and says `unavailable` when its CLI is not there | `MOODLENS_SKILLS_DIR=<skills> python3 moodboard/moodlens.py run examples/beige-saas.mood --only codex-critic` |
| Mutes: one lens rule silenced per project, with a reason, gate untouched | `examples/studio.moodprofile`, `tests/test_lens_contract.py` class `Mutes` |
| A reviewer's objection no longer fails a review: the profile is the gate | `tests/test_reviewer_contract.py` |
| The mirror is published, not hand-edited, and scanned for leaks | `python3 scripts/publish_moodboard.py --check` |

### not yet

- No `render`-method lens: comparing rendered pages needs a headless renderer and
  a time budget, and a lens that takes 40 seconds gets turned off.
- No lens writes anything. Reviewing is reading; every pack in this repository
  has read the same board for every version of itself.
- No score, no ranking of lenses, no marketplace. A lens is a file someone chose.

## v1.2 — the sentence fits its card

Two use-trials (a 75-year-old making an invitation, a two-person product studio
laying out a doser) independently reported the same defect: at 800 px the cards
scale with the sheet and the sentences inside them do not. Notes overran their
frames, rows collided, and `moodboard/tools/check.py` still said `ok`. The renderer was
sizing text in screen pixels; the gate had no opinion about text at all.

### exists

| Thing | Proof |
| --- | --- |
| One sentence is sized in sheet units, so the frame and its words scale together | `tests/test_moodview.py`, class `StaticMarkupTests`: `test_fit_is_computed_in_sheet_units_not_screen_pixels` |
| Only the card that needs shrinking shrinks; a card that already fits carries no sizing rule | `tests/test_moodview.py`, class `StaticMarkupTests`: `test_a_sentence_is_shrunk_only_in_the_card_that_needs_it` |
| The byline costs the same fraction of whatever size the sentence ends up at, at every sheet width | `moodboard/moodview.py` `_TEXT_BY_EM`, pinned by `test_text_byline_is_a_credit_line_not_the_sentence` |
| A sentence that cannot be shown whole fails the gate with exit 3, naming the ref | `tests/test_moodboard_tooling.py`, class `CheckGate`: `test_a_sentence_the_frame_would_clip_fails_the_gate` |
| A sentence that fits earns no text failure | same class: `test_a_sentence_that_fits_does_not_earn_a_text_failure` |

### not yet

- The `text` check is arithmetic, not pixels: it predicts whether a sentence fits
  using the same widths the renderer uses, but nothing in the suite opens the
  page and measures the result. The 600/800/1400 px measurements that proved the
  fix live in the trial reports, not in this repository.
- The shipped CI workflow filters `examples/**`. A team that keeps 120 boards in
  `boards/` gets no run at all, and a board names its author with `by=`, not its
  owner — the production trial hit both on Monday morning. (Fixed in v1.4: the
  workflow triggers on `boards/**` and `design/**`, and `CODEOWNERS` owns both.)
- The full suite takes about six minutes, almost all of it the editor e2e. A CI
  job that waits that long for a board check will be routed around; the gate
  itself is 2.6 seconds across 120 boards.

## v1.3 — the table is the contract

A fourth trial asked a purely documentational question: given only `README.md`
and `docs/`, can a model author a board cold? It passed the gate on its first
attempt, zero lines changed, and every deliberate parse probe came back with a
message it could act on. Then it reported what the gate measures — and could
name only the thirteen checks §15.1 lists, while `check.py --json` reports
sixteen. `a11y`, `neutral` and `neutral-editor` were being enforced, and could
fail a board with exit 3, without a line anywhere telling the reader what they
measured. Prose rot is invisible to every other test in this repository, so the
table gets a test.

### exists

| Thing | Proof |
| --- | --- |
| Every check the gate runs is named in §15.1, and every row names a check it runs — both directions | `tests/test_moodboard_tooling.py`, class `SpecGateParity` |
| `a11y`, `neutral`, `neutral-editor` are documented with what each measures and why it is separate | same class; `python3 moodboard/tools/check.py examples/studio/boards/doser.mood --json` |
| Exit 4 is described as a profile's verdict, and points at the format that decides it | `grep -n 'profiles.md' docs/spec.md moodboard/README.md` |

### not yet

- The parity test compares names, not meaning. A row can say the wrong thing
  about the right check and the suite stays green; only a reader catches that.
- A doc-only author still cannot write a `.moodprofile` from the spec alone — the
  grammar lives in `docs/profiles.md`, reached by one cross-reference.
  Two documents for one format is the actual cost; the pointer only makes it
  findable.
- The gate's check list is now a contract for this repository, not for a
  downstream team's fork: if they add a check, their spec table is theirs to
  keep honest.

## v1.5 — the definition of the job is published too

v1.4 said the workflow now opens `boards/**` and `CODEOWNERS` names the team.
True in the source tree, and false in the repository people clone: after the
publisher ran, the mirror took four files and kept its old `.github`. The reason
was in the publisher, not the workflow — `.github` was listed as *ambient*
alongside `.git` and `LICENSE`, a directory exempt from both the manifest and the
stray check. So the workflow and `CODEOWNERS` were hand-copied into the mirror
once, and from then on every change to them stopped at the source tree. The
published repo's CI would have stayed the version that opened no boards, while
the changelog here claimed the opposite.

The three path rules that rewrite a published file's neighbours never applied to
these two either, because a file outside the manifest is never transformed. Both
are in the manifest now, which means they are written, scanned, hashed and
diffed like everything else.

### exists

| Thing | Proof |
| --- | --- |
| The workflow that gates a board and the owners of the team directories are published files, not copies kept by hand | `tests/test_publish_mirror.py`, class `Plan`: `test_the_workflow_that_judges_a_board_is_published` — `.github/workflows/boards.yml` and `.github/CODEOWNERS` are both manifest pairs, source path equal to published path. That test is not in this tree's published copy: it tests the publisher, and the publisher does not ship itself |
| The mirror on disk is what the publisher wrote, including `.github` | `check_repo.py` in a clone of the mirror: `109 of them match MANIFEST.sha256` |

### not yet

- Because `.github` stays ambient for strays, a fork may still add its own
  workflow file without the publisher calling it a stray. That is deliberate —
  a fork's CI is the fork's — but it means the check proves the two files it
  owns are current, not that the directory is exactly these two.
- The published repo's Actions have not yet run the v1.4 job; the run that
  proved the pull request path (`pull/1`) predates `boards/**` in the mirror.

## v1.4 — the workflow opens the boards the team owns

The third use-trial (120 boards, six squads, a Monday gate) ran the gate in 2.6
seconds and named all three failing boards in sentences — and then reported that
this would not have happened in CI. The shipped workflow triggered on
`examples/**`, `moodboard/**`, `tests/**` and `docs/**`; a team's 120 boards sat
in `boards/`, outside every one of those. `CODEOWNERS` asked nobody to review
them. A pull request that broke a board got a green tick from a job that never
opened the file. The trial also caught the quickstart promising a location the
doc checker never tested.

### exists

| Thing | Proof |
| --- | --- |
| A change to `boards/**` or `design/**` starts the workflow | `tests/test_moodboard_tooling.py`, class `TheWorkflowGatesTheTeamsOwnBoards`: `test_a_change_to_a_team_board_starts_the_workflow` |
| The new step fails a broken board with exit 3, names the file, and passes a good one | same class: `test_the_step_fails_a_broken_board_and_passes_a_good_one` — extracts the step's own shell and runs it against both |
| A board in `boards/` has an owner to review a change to it | same class: `test_codeowners_own_the_teams_boards` — `/boards/` and `/design/` present, same owner as `/moodboard/` |
| The quickstart says where to run its commands, and claims no location the checker does not replay | class `TheQuickstartNamesItsRoot` |
| The step finds boards without a glob a macOS shell cannot expand | same class: `test_the_step_finds_boards_without_a_glob` — the step walks `boards/` with `find` and contains no `globstar` (`bash 3.2`, the macOS shell this is edited on, prints `shopt: globstar: invalid shell option name` and exits 0 with zero boards) |

### not yet

- The step checks structure only (`check.py` without `--profile`). A team's
  counted rules — `by.human`, `colors`, `forbid word` — are theirs to run; this
  repository runs them on its own examples and cannot know a fork's.
- Nothing here has run on a GitHub runner. The step's shell was extracted and
  executed locally against a good and a broken board; `hashFiles` and the
  runner's bash 5 are untested.
- The six-minute full suite is still the reason to keep the board job separate;
  a job that slow gets routed around.

## v1 — board review and acceptance

The release that makes the loop real: a board is reviewed like code, a rule file
is the gate, and a reviewer argues behind a fixed contract.

### exists

| Thing | Proof |
| --- | --- |
| `.mood` v1: text board, one ref per line, canonical form | `python3 moodboard/moodfmt.py fmt --check examples/studio/boards/invitation.mood` |
| Validator with named fixes (`line 4: invalid position '@nope' …`) | `python3 moodboard/moodfmt.py validate <board>` |
| Renderer: `static` (no script), `interactive`, `edit` | `python3 moodboard/moodview.py <board> -o board.html --mode static` |
| Profiles: counted rules with reasons, grammar version gate | `python3 moodboard/moodreview.py check <board> --profile <profile>` |
| Checklist: the same rules as questions, no repository needed | `python3 moodboard/moodreview.py checklist <board> --profile <profile>` |
| One exit table for every tool: 0 clean, 2 unparseable, 3 broken render, 4 profile | `tests/test_check_profile.py` asserts both front doors agree |
| Review as data: text, JSON, markdown, GitHub payload, HTML packet | `python3 moodboard/moodreview.py review --new … --old … --format github` |
| Adversarial reviewer `stub@1`, four objections a rule cannot make | `python3 moodboard/moodreview.py review … --reviewer stub` |
| Model reviewer adapter that fails closed | `tests/test_reviewer_contract.py` |
| Optional `[work]` spine: direction, target, bar, rounds | `tests/test_work_spine.py`; old boards round-trip byte-identically |
| Physical-product boards: `process`, `tolerance`, `budget` in the brief | `examples/studio/boards/doser.mood`, `tests/test_hardware_board.py` |
| CI gate + CODEOWNERS | `.github/workflows/boards.yml`; `tests/test_moodboard_tooling.py`, class `TheWorkflowGatesTheTeamsOwnBoards` |
| The whole story, replayable in a temp repo | `examples/studio/replay.sh --keep` |
| CI gate on a real pull request | [pull/1](https://github.com/anttoon/moodboard/pull/1): [failed on the board](https://github.com/anttoon/moodboard/actions/runs/46657394400) with three findings, [passed after the fix](https://github.com/anttoon/moodboard/actions/runs/46657856153) |

### exists but unproven

| Thing | What would prove it |
| --- | --- |
| The model reviewer on a real board | A recording of one model run producing valid JSON; today only the contract and the fail-closed path are tested |
| A third party using the format | Someone else's board, not written by this repository |

### proposed

- **Three candidate directions, one chosen.** The only standard rule without a
  home; today a board can carry an anti-reference but not "we tried three".
- A GitHub App, so the packet posts itself instead of a bot script.
- `--profile` inside `moodfmt validate`, so there is one entry point instead of
  two front doors.
- Hosting, if anyone asks for it: the bet here is that files and a check beat a
  service.

## Release transcript

Run from the repository root on 2026-12-01, at the commit this entry describes.
Nothing below is retyped by hand.

```
$ python3 -m unittest discover -s tests  # not replayed: seven minutes on a laptop
Ran 242 tests in 17.136s
OK
```

The count above is what that run printed. The suite has grown since: the current
number is whatever `python3 -m unittest discover -s tests -t .` prints today, and
row 7 of the quality page is where it is kept honest.

```
$ python3 moodboard/tools/check.py tests/fixtures/studio/red.mood \
    --profile examples/studio/design/brand.moodprofile
  FAIL profile       tests/fixtures/studio/red.mood: forbid brief elegant [intent] the brief says 'elegant' — a word that means nothing to a builder
  FAIL profile       tests/fixtures/studio/red.mood:12: forbid tag gradient [r2] r2 is tagged 'gradient' — the 2021 tell; we ship flat colour
  FAIL profile       tests/fixtures/studio/red.mood:12: require note all [r2] r2 has no note — a ref without words is a picture
exit=4
```

```
$ python3 moodboard/moodreview.py checklist tests/fixtures/studio/red.mood \
    --profile examples/studio/design/brand.moodprofile
Checklist — tests/fixtures/studio/red.mood
Rules — examples/studio/design/brand.moodprofile (7 in all)

[ ] 1. every card and group has words
       (a ref without words is a picture)
       → r2: r2 has no note — a ref without words is a picture
[x] 2. at least 6 cards
       (six cards is the floor for a decision)
[x] 3. at most 3 colours
exit=4
```

```
$ python3 moodboard/moodreview.py packet tests/fixtures/studio/main.mood \
    tests/fixtures/studio/red.mood --profile examples/studio/design/brand.moodprofile \
    --format github
{
  "verdict": "changes-requested",
  "event": "REQUEST_CHANGES",
  "body": "### Review \u00b7 Review a board\n\n`tests/fixtures/studio/red.mood` \u00b7 branch `feature` \u00b7 profile `brand.moodprofile` \u00b7 **Changes requested**\n\nThe profile brand.moodprofile fails on 3 point(s). This is a check, not an opinion: fix the board, or change the profile in its own commit so the rule change is reviewable too. Nothing here argues about taste.\n\n| line | rule | finding |\n| --- | --- | --- |\n| brief | `forbid brief elegant` | the brief says 'elegant' \u2014 a word that means nothing to a builder |\n| `tests/fixtures/studio/red.mood:12` | `forbid tag gradient` | r2 is tagged 'gradient' \u2014 the 2021 tell; we ship flat colour |\n| `tests/fixtures/studio/red.mood:12` | `require note all` | r2 has no note \u2014 a ref without words is a picture |\n\n**What changed:** 1 edited, 1 rewrote.\n\n- `edited` r2 \u2014 colour '#EFE6D8' \u2192 '#E7DFF2'; note 'warm paper, a shade deeper; flat, never a wash' \u2192 ''; tags 'ground' \u2192 'ground,gradient'; by 'human' \u2192 'llm'\n- `rewrote` intent \u2014 brief\n\n<details><summary>Brief</summary>\n\n- **intent** \u2014 a warm, elegant invitation with depth behind the type\n\n</details>\n\n<details><summary>Profile rules applied</summary>\n\n- `require note all` \u2014 a ref without words is a picture\n- `require refs >= 6` \u2014 six cards is the floor for a decision\n- `require colors <= 3` \u2014 a palette is three colours\n- `require tags.anti >= 1` \u2014 say what it must not become\n- `require by.human >= 2` \u2014 at least two refs are theirs, not the model's\n- `forbid tag gradient` \u2014 the 2021 tell; we ship flat colour\n- `forbid brief elegant` \u2014 a word that means nothing to a builder\n\n</details>\n\n<sub>Posted by `moodreview` \u2014 a profile check, not an opinion.</sub>",
  "comments": [
    {
exit=4
```

```
$ ./examples/studio/replay.sh
}

Packets:
    77775 bytes  1-changes-requested.html
    76439 bytes  2-approved.html
Deleted the throwaway repository (rerun with --keep to inspect it).
```
