# Quality: what is measured, and what is still an opinion

A score is only as good as the check beside it. Every row below names the
command that decides it, so a disagreement is a command you can run, not a
number you have to trust. Re-score by running the checks, not by rereading this
page.

**Read this before the numbers.** Everything below was measured in a clean
`git clone` of the published repository (`anttoon/moodboard`, commit
`b75e666`), not on the author's working tree — a score that is only true in an
unpublished directory is not a score for the artefact. The clone is
`~/.hermes/cache/scratch/mb-fresh` on this machine; anywhere else it is
`git clone https://github.com/anttoon/moodboard`.

The bar is **9.5 on every row**, and rows 1–8 are commands. Rows 9 and 10 are
not, and no amount of engineering closes them: they need a stranger, and a
project. They are left open below rather than scored by assertion.

| # | Dimension | Decided by | Measured | Score |
|---|---|---|---|---|
| 1 | The format and its parser agree | `tests.test_moodfmt` (round-trip, canonical form, every rejection has a reason) | 41 tests, OK; `add` writes text refs the parser accepts (`tests.test_cli_text_refs`) | 9.5 |
| 2 | The gate is arithmetic, and its codes are stable | `tests.test_check_profile`, `tests.test_moodreview` | 0 clean · 2 unparseable · 3 render promise broken · 4 profile broken, each with a test | 9.5 |
| 3 | The docs tell the truth | `python3 scripts/check_docs.py` | 44 commands replayed, 0 failed, 14 docs, every link resolves; the 6 skips are printed by name with their reason (four placeholder paths, two commands that need a running server) | 9.5 |
| 4 | The first run works wherever it lands | `tests.test_demo`, then `moodboard/moodlens.py demo` from a foreign directory | exit 0 from a foreign directory in the clone | 9.5 |
| 5 | The tree holds nothing a stranger should not receive | `python3 scripts/check_repo.py` in the clone; `scripts/publish_moodboard.py --check` in the source repo | clone: `113 tracked files, nothing that must not be published` — litter, absolute home paths, key-shaped strings and stray files each fail it; source: "mirror is up to date", with unclaimed files reported as strays and deletion only under `--prune` | 9.5 |
| 6 | A lens never approves, and *unavailable* never looks like *pass* | `moodlens.py run … --only claude-design` with no skills dir; `--allow-unavailable`; `--strict-lenses` | exit **5** and *"asked for claude-design; it could not run"*; `--allow-unavailable` → 0; findings under `--strict-lenses` → 4; pinned by `tests/test_lens_contract.py` | 9.5 |
| 7 | The suite is green in both layouts | `python3 -m unittest discover -s tests -t .` in the clone | 310 tests, OK, 392 s (the editor e2e is most of it); the same modules pass in the source tree | 9.5 |
| 8 | A pointed agent can evaluate it | `AGENTS.md`, run verbatim from the clone's root | 5 of 5 checks returned the documented exit code (`0, 0, 4, 5, 0`) | 9.5 |
| 9 | A human reads it and wants to keep going | — | not measured; needs a person who did not write it | **open** |
| 10 | It survived a real project | — | not measured; needs a board someone actually ships against | **open** |

Rows 9 and 10 are the ones worth your time: everything else is a command, and a
command can be wrong in a way a person never would be.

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
- **A private test suite was in the mirror.** `tests/test_tools.py` was
  byte-identical to a private Hermes plugin suite and sat in the published
  directory while `--check` said the mirror was up to date, because the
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
- The mirror had no `docs/`, no `README.md`, no `tools/check.py`, no `serve.py`
  and no editor in its manifest: the documented front door led to files the
  published repo did not contain.
- The publisher refused `moodview.py` because the file contains
  `-webkit-mask-image`, which matched a bare `sk-` secret scan. The scan now
  requires a key's shape, not two letters and a dash.
- Two test modules ran the README's commands from inside `moodboard/`, so
  `moodboard/moodfmt.py` resolved to `moodboard/moodboard/moodfmt.py`. They run
  from the repo root now, as the README is written for.
- Pruning the mirror's `moodboard/README.md` turned its own suite red
  (`test_standalone_path` reads it), which is the useful kind of failure: the
  publisher is now a projection that both adds and subtracts, and the check that
  decides what may be subtracted is the suite.

## How to re-score it

From a fresh clone, in this order:

```console
python3 scripts/check_docs.py               # docs truth: commands + links
python3 scripts/check_repo.py               # nothing in the tree a stranger should not get
python3 moodboard/moodlens.py demo          # the first run
python3 -m unittest discover -s tests -t .  # the suite (≈7 min, editor e2e included)
```

Then `AGENTS.md`, verbatim: five commands, exit codes `0, 0, 4, 5, 0`.

The one check a reader cannot run is the publisher itself, because it lives
outside the published tree: in the source repository,
`scripts/publish_moodboard.py --check` prints `mirror is up to date`, or names
every file that drifted — and every file the manifest does not claim.
`scripts/check_repo.py` is the published half of that: it applies to the tree you
received, and it fails on litter, absolute home paths and key-shaped strings.

If a row's command fails, the row's score is not a matter of opinion.
