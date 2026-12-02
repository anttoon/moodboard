# Quality: what is measured, and what is still an opinion

A score is only as good as the check beside it. Every row below names the
command that decides it, so a disagreement is a command you can run, not a
number you have to trust. Re-score by running the checks, not by rereading this
page.

**Read this before the numbers.** Every score below is a command you run in a
clean `git clone https://github.com/anttoon/moodboard` — not in the author's
working tree, and not on trust. The page quotes what the commands printed the
last time it was measured; where a number can move (a test count), the page says
so, and the command is still the claim. Nothing here asks you to believe a figure
you cannot recompute.

The bar is **9.5 on every row**, and rows 1–8 are commands. Rows 9 and 10 are
not commands and no amount of engineering closes them: they need a stranger and a
project. They have now been measured once, by three use-trials — an agent
role-playing a person, working from a public clone with no help and no source
reading, whose transcripts and reports are the evidence. That is a stranger's
proxy, not a stranger; every trial scored below the bar, and the rows stay open
until someone who is not an agent says otherwise.

| # | Dimension | Decided by | Measured | Score |
|---|---|---|---|---|
| 1 | The format and its parser agree | `python3 -m unittest tests.test_moodfmt tests.test_cli_text_refs` (round-trip, canonical form, every rejection has a reason) | 47 tests across the two, OK; every shipped board is canonical, in both copies the tree ships; `add` writes text refs the parser accepts (`tests.test_cli_text_refs`) | 9.5 |
| 2 | The gate is arithmetic, and its codes are stable | `python3 -m unittest tests.test_check_profile tests.test_moodreview tests.test_moodfmt` | `moodreview` 0 clean · 2 a board or profile that will not parse · 4 a board that breaks a valid profile's rules; `moodboard/tools/check.py` adds 3 for a broken render promise — all four reached by a test, each with its own named assertion | 9.5 |
| 3 | The docs tell the truth | `python3 scripts/check_docs.py` | a clean run exits 0 with no failures: every command-shaped line in every fence is either replayed to its documented exit code or printed under *not run* with a reason — `console` fences, `cd x && …` forms and `echo $?` transcripts included — and a broken link or a named path that does not resolve counts as a failure too, in the same total. The replayed and *not run* totals change with every doc edit, so the command prints them and this page quotes none of them. It also refuses a page it would otherwise not read: every markdown page under `docs/`, at any depth, must be in the publisher's plan, or carry `<!-- not published: why -->` at the top of its markdown source — a full run and `--doc that-page.md` alike; a fence that opens and never closes fails, because nothing inside it renders and nothing inside it can be replayed. A repository path written in prose backticks is checked like a link — `docs/glossary.md` gets no exemption for sitting in a sentence instead of a `](…)`, and neither does a directory named with its trailing slash, so a page cannot ship a `docs/review/` the tree does not have; a mention of something that lives outside this tree, or that the reader will create, carries `not in this tree: why` | 9.5 |
| 4 | The first run works wherever it lands | `python3 -m unittest tests.test_demo` | exit 0; each run is `python3 /path/to/the/clone/moodboard/moodlens.py demo` from a temporary directory that is not the repo — twice, once with `CLAUDE_SKILLS_DIR` unset and once pointing at an empty dir — and both directories are still empty afterwards, which `tests/test_demo.py` asserts on the directories themselves instead of deleting the evidence first; every example the demo names exists in the tree | 9.5 |
| 5 | The tree is what the publisher wrote | `python3 scripts/check_repo.py` in the clone | every file the publisher wrote is claimed by `MANIFEST.sha256` and matches its hash, and every tracked file is either claimed or on the declared housekeeping/generated list (`.gitignore`, `LICENSE`, `MANIFEST.sha256`, `.github/`, and exactly the pages the demo writes: `docs/index.html` and `docs/review/*.html` — a markdown page left in `docs/review/` is not exempt): an edit the manifest was not re-signed for, or a file nobody wrote, is a named failure — and one finding does not silence the other: a tree that carries both a home path and an unsigned edit names both in a single run (a test in this tree, `python3 -m unittest tests.test_moodboard_tooling.TheGateNamesEverythingItSaw`, plants both and asserts each is named), because a gate that stops at the first thing it dislikes is a gate an attacker can steer — `MANIFEST.sha256` is the pin, so re-signing a line by hand is asserting a publish only the publisher's own run can show. Every tracked file is read whether or not its suffix looks textual, because a suffix list always has a hole. Litter, absolute home paths (macOS or Linux, with or without a trailing slash) and key-shaped strings (private keys, `sk-`, and the AWS, GitHub, Slack and Google key prefixes) fail the same command | 9.5 |
| 6 | A lens never approves, and *unavailable* never looks like *pass* | `for c in "--only claude-design" "--only stub" "--only claude-design --allow-unavailable" "--only tells --strict-lenses" "--only tells"; do CLAUDE_SKILLS_DIR= python3 moodboard/moodlens.py run examples/beige-saas.mood $c >/dev/null 2>&1; echo "$c -> $?"; done` (one command, five runs) | that command prints `5`, `5`, `0`, `4`, `0` in that order: the first `5` is *"asked for claude-design; it could not run"*, so unavailable is not a pass; `--only stub` → 5, because a stub result is not a review and is never counted as a lens that produced one; `--allow-unavailable` → 0; `--only tells --strict-lenses` → 4 while the same run without `--strict-lenses` is the final 0, so that 4 is the lens's findings and not a profile the board already fails; the 0 with `--allow-unavailable` is pinned by `test_saying_yes_to_a_review_that_did_not_happen_is_explicit`, the 5s by `test_an_unavailable_lens_is_not_an_approval` and `test_the_stub_is_wiring_and_never_counts_as_a_review`, and the 4 by `test_strict_lenses_turns_a_lens_finding_into_4` | 9.5 |
| 7 | The suite is green in both layouts | `python3 -m unittest discover -s tests -t .` in the clone | OK in the clone (~6–7 min; the editor e2e is most of it); `scripts/check_moodboard_tests.sh` runs the same modules from the source tree. The count moves with every test added, so the exit code is the claim and no count is quoted here | 9.5 |
| 8 | A pointed agent can evaluate it | `python3 scripts/check_docs.py --doc AGENTS.md && env PATH=/usr/bin:/bin "$(command -v python3)" scripts/check_docs.py --doc AGENTS.md` | both runs print `4 replayed, 1 not run, 0 failed` and exit 0, the fifth reported *not run* because a page cannot replay itself; the second run strips `PATH` to `/usr/bin:/bin`, so the fence's four replayable commands hit the same documented codes `0, 0, 4, 5` with no model CLI on the path — none of those codes depends on a login | 9.5 |
| 9 | A human reads it and wants to keep going | a use-trial, not a command: an agent as Inger, 75, laptop for email, phone for everything else, never opened a terminal, given a public clone and a time box | measured, 2 of 5 by the trial's own verdict (`would_use_on_a_real_job: false`). She found the making half missing: `docs/spec.md` says exports are "deliberately absent", so a sendable invitation is hand-written HTML, and the renderer's own output is a wall of cards; the first line of the instructions is a terminal command. The humane half worked: `checklist` printed seven reasoned boxes that taught her the rules off her own board, and exit 4 arrived with a line number and a reason she could read aloud. 44 of her 52 minutes went to walls, itemised in the report. Not re-scored after v1.2: the walls were structural, not the text defect | **open** |
| 10 | It survived a real project | two use-trials, not a command: an agent as a two-person physical-product studio with a reference photograph and a machinist waiting; and an agent as a design-system lead with 120 boards, six squads and a Monday release gate | measured, **3/5** for the studio and **4/5** for the production (`would_use_on_a_real_job`: false, then true). The studio shipped — gate green (exit 0, 15 of 15 checks), a tool-rendered packet with the verdict on top, a look argued from luminance arithmetic — but only after dropping annotations and groups (the renderer painted over tags and overlapped labels) and trimming colour notes to one ellipsised line: the defect v1.2 fixed, so 3/5 scores the commit it used, not this one. The production found all three failing boards in one 2.6-second pass without one hiding another, and the findings arrived as sentences naming board, rule and breaking value. What it could not do was name the owner — fixed in v1.4: the workflow now triggers on `boards/**` and `design/**`, runs `check.py` over every board it finds there, and `CODEOWNERS` owns both directories (`tests/test_moodboard_tooling.py`, class `TheWorkflowGatesTheTeamsOwnBoards`) | **open** |

Rows 9 and 10 are the ones worth your time: everything else is a command, and a
command can be wrong in a way a person never would be. Both are **open**, not
unmeasured: three use-trials ran, their verdicts are in the cells above, and the
column stays open because 2/5 and 3/5 and 4/5 are all below the bar and because
an agent in a role is a proxy for the person the row is named after. The row
closes when someone who did not write this page tries it for real.

## What the last hostile review found, and what each finding changed

A critic given only the published mirror scored it 4.0 on 2026-12-01. Every
blocker it named is now a check, and each one was a real defect rather than a
scoring argument:

- **The artefact was not the tree the scores described** — six commits
  unpublished, so a clone had no `AGENTS.md`, no `scripts/`, no quality page.
  Published; every row above is now measured from a clone of the pushed commit.
- **`check_docs.py` replayed 22 of 50 commands and called the rest "0 failed".**
  The skip rule was "this command uses a file it did not create", so the
  tutorial's own first step — the one that creates `board.mood` — was skipped,
  and so were the 27 steps after it. A deliberately invalid flag injected into
  one of them still printed `0 failed`, exit 0. Example boards are now seeded
  into the sandbox, `--file` is not treated as an input, and a two-line command
  can carry its documented exit code. Four tests in `tests/test_doc_checker.py`
  pin every one of those.
- **A private test suite was in the mirror.** A module byte-identical to a
  private Hermes plugin suite sat in the published test directory while
  `--check` said the mirror was up to date, because the
  publisher could only add files. It now reports unclaimed files, fails
  `--check` on them, and deletes only with `--prune`.
- **A lens that could not run exited 0.** With `--only X` naming a lens that is
  not installed, the run reported `unavailable` in prose and returned success to
  the shell. Asking for a review and not getting one is now exit 5;
  `--allow-unavailable` is the explicit override, and `--strict-lenses` turns
  any unavailable lens into 5 and any finding into 4.
- **Two numbers on this page were wrong** — `OK` with 4 skips (they came from a
  module the runner did not include), and "100+ tests" where the file holds 41.
  The page now quotes what the commands printed.

## What the second hostile review found, and what each finding changed

Two independent critics were given the published clone and told to break its
claims. Both found real ones, and every fix below is a check rather than a
promise:

- **A fence language the checker did not execute was not even a skip.** The
  quality page's own re-score recipe is a `console` block; only
  `bash`/`sh`/`shell`/plain were replayed, so an invalid flag in this page's
  first command left `0 failed, exit 0`. `console` fences now execute (prompts
  stripped), and every command-shaped line in a fence that is not executed must
  carry `# not replayed: <why>` — otherwise the run fails.
- **Only four shell forms were recognised.** `cd moodboard && python3 …` was
  invisible in exactly the same way. Detection is now "does the line start with a
  command word or a `.py`/`.sh`", so a form nobody anticipated is either replayed
  or named.
- **`*` was treated as a placeholder.** `check.py examples/*.mood
  --strict` — a real command that passes — was skipped because a glob was
  mistaken for a synopsis. Globs are replayed; a glob that matches nothing is a
  finding, not a skip.
- **"Replay" meant "same exit code".** A model transcript in `lenses.md` had
  drifted from six findings to three and `check_docs` still said the doc does what
  it says. Transcripts that cannot be reproduced are now labelled as such, and a
  documented `echo $?` is compared with the status the command actually returned,
  inside one shell, so the sequence is replayed the way a reader types it.
- **Check 5 needed a model login.** The bare `--only codex-critic` transcript in
  `lenses.md` made `check_docs` exit 1 on any machine without that account, so
  "5 of 5" was really 4 of 5 for a stranger. The transcript is labelled
  (non-replayed), and the run is now machine-independent.
- **The stub counted as a review.** `--only stub` exits 5 now: the shipped stub
  always answers *nothing to object to*, and that is wiring, not a verdict. The
  plain run still exits 0 when a source lens actually read the board.
- **Row 5 rested on a command that does not exist in the published tree.** The
  publisher lives outside the mirror, so "generated, not remembered" was
  unfalsifiable there. The publisher now writes `MANIFEST.sha256`, and
  `scripts/check_repo.py` — shipped in the clone — recomputes every hash and
  fails on any tracked file the manifest does not claim.
- **Row 2's fourth code belonged to another tool.** `moodreview` emits 0/2/4;
  code 3 is `moodboard/tools/check.py` failing the render promise, and nothing
  asserted it.
  There is a test now, and the row names the tool each code belongs to.
- **The starter board failed its own formatter.** `examples/empty.mood` shipped
  without a final newline, so `fmt --check` failed on the first file a reader
  opens and `fmt` rewrote it in place. Fixed, and pinned: every shipped board must
  be canonical.
- **This page carried the author's scratch path** and a commit hash two edits out
  of date. Both are gone; the page now names the clone URL and the commands, and
  the commands print their own numbers.
- **The "sandbox" was only a working directory.** Symlinked trees meant
  `cd moodboard && …` put the shell back in the author's repository, so a command
  in a fence could write anywhere; HOME and every API key were inherited too. The
  sandbox is now a copy of the tree with HOME and TMPDIR inside it and an
  environment stripped to PATH and a locale.

## What the third hostile review found, and what each finding changed

A third pass looked for ways a green score could be true of the author's machine
and false of the clone. Five held:

- **A page that left the manifest never left the mirror.** `docs/review/hostile.md`
  was published once, then dropped from the plan; the mirror kept it, no scan
  read it, and its documented command exits 4 while the page's prose implied
  success. It is in the plan again — under the gate — and states `exit 4` as the
  answer. The publisher's exemption for "generated" files now names the pages the
  demo writes (`docs/index.html`, `docs/review/*.html`) instead of the directory,
  so a markdown page dropped there is a stray again. Pinned by
  `tests/test_publish_mirror.py` — not in this tree: it drives the publisher, and
  a clone has no publisher to drive.
- **`check_repo.py` restated that exemption, and the restatement drifted wider.**
  The clone's copy excused the whole `docs/review/` directory too. Both sides now
  expose `is_generated()`; `tests/test_publish_mirror.py` — not in this tree,
  same reason — holds them to the same answer on the same paths, because a rule
  stated twice is only safe if something compares the two.
- **A `--doc` selector that matched nothing printed a perfect run.** Renaming one
  file made the checker report `0 replayed, 0 not run, 0 failed, exit 0` for a
  document it never opened. A selector that names no document is now a failure.
- **A page outside the plan was invisible to the gate.** The checker's scan set is
  the publisher's plan, so a `docs/*.md` missing from it scored as `0 failed` — the
  reader is told the docs are true while that page is never read. `check_docs`
  now fails an unplanned page unless the page itself says why it is not published.
- **An unlabelled fence was parsed as shell.** A sketch of a profile's sections
  in a bare fence produced three "not run" lines, which is noise in the one list
  that is supposed to mean "deliberately did not execute". The fence is `text`
  now; the skip list shrank and no skip lost its reason.

## Defects fixed in the same pass

- `moodfmt add … text "a sentence"` wrote the sentence into the target column
  unquoted, so the tool refused the board it had just written. The sentence is
  now stored where the format keeps it (the note) and the target stays `-`;
  passing both is refused with words.
- `docs/quickstart.md` passed `--scope feature kitchen/wall` as two arguments,
  so step 1 exited 2 and every later step failed for the wrong reason. Quoted.
- `moodview.py` on a missing board raised a traceback; it now says
  `error: no such board: …` and exits 2. `moodreview.py` does the same for a
  missing profile or board.
- `moodfmt` had no way to take a ref back out, so the tutorial could not show
  the gate refusing *and* accepting. `moodfmt rm board.mood r5` removes the ref
  and everything that pointed at it, in one validated write.
- The mirror had no `docs/`, no `README.md`, no `moodboard/tools/check.py`, no
  `serve.py` and no editor in its manifest: the documented front door led to
  files the published repo did not contain.
- The publisher refused `moodview.py` because the file contains
  `-webkit-mask-image`, which matched a bare `sk-` secret scan. The scan now
  requires a key's shape, not two letters and a dash.
- Two test modules ran the README's commands from inside `moodboard/`, so
  `moodboard/moodfmt.py` resolved under a doubled `moodboard/` prefix. They run
  from the repo root now, as the README is written for.
- Pruning the mirror's `moodboard/README.md` turned its own suite red
  (`test_standalone_path` reads it), which is the useful kind of failure: the
  publisher is now a projection that both adds and subtracts, and the check that
  decides what may be subtracted is the suite.

## What the fourth hostile review found, and what each finding changed

The fourth pass ran every row from a fresh clone again and found two defects,
both of them cases where a green line was true of a narrower thing than the
page claimed:

- **Row 2 named the checker at a path the clone does not have.** The cell
  dropped the package prefix from the checker's path; pasted from the clone root
  that path exits 2 — the code the row assigns to a board that will not parse.
  The cell now names `moodboard/tools/check.py`, which the published tree has.
- **The gate certified a clean link count on a page that sent the reader
  nowhere.** Only markdown links and command tokens were resolved, so row 10's
  cell could name the review folder by its source-tree spelling — a name the
  publisher renames on the way out — and the one command whose job is to say the
  docs are true said nothing. That folder joins the publisher's renames, and a
  prose path under this tree's own folders is now checked like a link, and a
  mention of something outside the tree, or a path the reader will create, has to
  say `not in this tree: why`.
  `ProsePaths` pins all three behaviours: a missing path fails, the marker
  silences it, and a second name exists only where the publisher's own manifest
  renames one.

Fixing the second one exposed six wrong names in shipped prose
(`docs/checklist.md`, `docs/spec.md`,
`docs/standard.md`, `docs/quickstart.md` twice, `moodboard/README.md`
twice) and one file that was named but never published — `examples/make_media.py`,
the script that draws the demo plates, now travels beside the boards it draws.

## What the fifth hostile review found: nothing

An independent critic cloned the published mirror at
`e86b46a3a36ca77158ae10220414ec9dcfa12b54` and ran each row's command verbatim,
then attacked every row whose claim an attack could falsify: a blank line
appended to `examples/studio/boards/invitation.mood` (row 1); `return 3` flipped
to `return 0` in `moodboard/tools/check.py` (row 2); an unclosed fence, a planted
unplanned page, a renamed file that only a prose backtick names, and a `console`
fence claiming exit 7 (row 3); a home path appended to a tracked `.mjs` and the
same tree carrying an unsigned edit to `docs/glossary.md` at the same time (row
5); `--strict-lenses` on a board the lens finds nothing in (row 6); a planted
failing test module (row 7); `exit 4` rewritten to `exit 0` in `AGENTS.md`, run
twice, the second time with `PATH` stripped to `/usr/bin:/bin` (row 8). Every
attack was caught, the summary number agreed with the exit code each time, the
suite ran `Ran 348 tests in 366.445s / OK`, and `git status --porcelain` was
empty afterwards. All eight rows scored 9.5.

A pass that finds nothing is only evidence if it names the commit and the date,
so it does: `e86b46a3a36ca77158ae10220414ec9dcfa12b54`, 2026-12-02. What it does
not settle is rows 9 and 10 — no critic can stand in for a person who did not
write this, and no rubric can stand in for a board somebody shipped.

## How to re-score it

From a fresh clone, in this order:

```bash
python3 scripts/check_docs.py --doc quickstart.md --no-links  # the checker, run on one doc
python3 scripts/check_repo.py                                 # not replayed: needs the clone's git metadata
python3 moodboard/moodlens.py demo                            # the first run
env PATH=/usr/bin:/bin python3 moodboard/moodlens.py demo     # the same, with no lens on PATH
python3 -m unittest discover -s tests -t .                    # not replayed: ~6 minutes
```

The first line is deliberately narrow: `check_docs.py` replays the *other* docs
inside a temporary directory, and a page that asked for its own full run would
be reported *not run* — a page cannot replay itself, and pretending otherwise
was a run that re-entered itself until the timeout killed it silently. One
document keeps the command real — a flag this checker does not take fails
here — without that. The full run is `python3 scripts/check_docs.py`, and that
is what row 3 scores.

Then `AGENTS.md`, verbatim: its fenced block is those five commands with their
codes on the right, and `python3 scripts/check_docs.py --doc AGENTS.md` replays
four of them (`0, 0, 4, 5`) and reports the fifth *not run*, because the fifth
is that checker.

The one check a reader cannot run is the publisher itself, because it lives
outside the published tree. It no longer needs to be taken on faith: the publisher
writes `MANIFEST.sha256` with the hash of every file it produced, and
`scripts/check_repo.py` — which ships in the tree — recomputes them. A hand-edit
to the published repository after the publish is a named failure, not a rumour.

If a row's command fails, the row's score is not a matter of opinion.
