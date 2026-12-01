# Quality: what is measured, and what is still an opinion

A score is only as good as the check beside it. Every row below names the
command that decides it, so a disagreement is a command you can run, not a
number you have to trust. Re-score by running the checks, not by rereading this
page.

The bar is **9.5 on every row**. Two rows are below it and cannot be closed by
the person who wrote the code, which is why they are still open.

**Read this before the numbers.** Everything below was measured on the working
tree. As of 2026-12-01 the published commit is six commits behind it, so a
stranger who clones the mirror gets an older tree — no `AGENTS.md`, no
`scripts/`, no `docs/quality.md`, and a quickstart whose `add … 1600x1200` form
the CLI rejects. Rows 3, 4, 5 and 8 therefore fail *from a clone* until the
mirror is committed and pushed. A score that is true only in an unpublished
directory is not a score for the artefact.

| # | Dimension | Decided by | Measured | Score |
|---|---|---|---|---|
| 1 | The format and its parser agree | `tests.test_moodfmt` (round-trip, canonical form, every rejection has a reason) | 41 tests, OK; `add` writes text refs the parser accepts (`tests.test_cli_text_refs`) | 9.5 |
| 2 | The gate is arithmetic, and its codes are stable | `tests.test_check_profile`, `tests.test_moodreview` | 0 clean · 2 unparseable · 3 render promise broken · 4 profile broken, each with a test | 9.5 |
| 3 | The docs tell the truth | `python3 scripts/check_docs.py` | 22 commands replayed, 28 skipped, 0 failed, 14 docs, every link resolves (source tree: 16 replayed, 0 failed). The 28 skips are the gap: a command the checker cannot seed is not verified | 9.5 on the tree, **unverified from a clone** |
| 4 | The first run works wherever it lands | `tests.test_demo`, then `moodlens.py demo` from a foreign directory | exit 0 from a foreign directory on the working tree; from a clone it raises `FileNotFoundError` on `examples/beige-saas.mood`, which is untracked | 9.5 on the tree, **fails from a clone** |
| 5 | The mirror is generated, not remembered | `python3 scripts/publish_moodboard.py --check` | "mirror is up to date" for manifested files; a hand-edit shows up as drift. It walks the manifest only, so a stray added file is invisible — and `tests/test_tools.py` (a private Mia plugin suite) was sitting untracked in the mirror | 9.5 for drift, **2.5 for containment** — see below |
| 6 | A lens never approves, and *unavailable* never looks like *pass* | `moodlens.py run … --only claude-design` with no skills dir (and again with `--allow-unavailable`, and with `--strict-lenses`) | exit **5**, last line: *"1 lens(es) could not run — that is not an approval."*; `--allow-unavailable` → 0; `--strict-lenses` → 5; a lens with five findings under `--strict-lenses` → 4; pinned by `tests/test_lens_contract.py` | 9.5 — asking for a review that did not happen is a non-zero exit, and saying "carry on anyway" has to be typed |
| 7 | The suite is green in both layouts | `bash scripts/check_moodboard_tests.sh` here and in the mirror | 278 tests, OK, 0 skipped, ≈7 min (most of it the demo's model call), 15 modules, identical in both layouts | 9.5 |
| 8 | A pointed agent can evaluate it | `AGENTS.md`, run verbatim from the repo root | 5 of 5 checks returned the documented exit code (`0, 0, 4, 0, 0`) | 9.5 on the tree, **unrunnable from a clone** until `AGENTS.md` is published |
| 9 | A human reads it and wants to keep going | — | not measured; needs a person who did not write it | **open** |
| 10 | It survived a real project | — | not measured; needs a board someone actually ships against | **open** |

Rows 9 and 10 are the ones worth your time: everything else is a command, and a
command can be wrong in a way a person never would be.

## A hostile reviewer scored this 4.0 on 2026-12-01

An independent critic, given only the published mirror and the rubric above,
worked from a fresh clone and scored 4.0 overall. Its three blockers were all
consequences of one fact — the artefact is not the tree the scores describe —
plus two defects that are real regardless:

- **Nothing was committed.** `git rev-list --count origin/main..HEAD` on the
  mirror returned 6; `git cat-file -e HEAD:AGENTS.md` failed, and so did
  `HEAD:scripts/check_docs.py`, `HEAD:docs/quality.md` and the editor. A clone
  therefore cannot run rows 3, 7 or 8 at all.
- **`check_docs.py` replays 22 of 50 commands.** The 28 skips include every
  command that creates the board the tutorial then uses, so "0 failed" is a
  statement about the commands it could seed. The critic injected a deliberately
  invalid `moodview.py --render-html-that-does-not-exist` into a skipped step and
  the checker still printed `0 failed`, exit 0.
- **A private test suite was in the mirror.** `tests/test_tools.py` (sha1
  `8ba876a5…`) was byte-identical to the private Hermes plugin suite and
  untracked in the published directory. Removed.
- **Two numbers on this page were wrong.** The suite reports `OK` with **0**
  skips (the `4 skipped` came from `tests.test_tools`, a module the runner does
  not include), and `tests.test_moodfmt` holds 41 tests, not "100+".

## What this session changed, and why each change was a defect

- `moodfmt add … text "a sentence"` wrote the sentence into the target column
  unquoted, so the tool refused the board it had just written. The reader's
  second minute died there. The sentence is now stored where the format keeps it
  (the note) and the target stays `-`; passing both is refused with words.
- `docs/quickstart.md` passed `--scope feature kitchen/wall` as two arguments,
  so step 1 exited 2 and every later step failed for the wrong reason. Quoted.
- `docs/quickstart.md` and the README referred to boards and profiles under a
  path split (`examples/studio/design/`, `examples/studio/boards/`) that exists,
  and to `tools/check.py` as if it did not — both were checked against the tree.
- `moodview.py` on a missing board raised a traceback; it now says
  `error: no such board: …` and exits 2. `moodreview.py` does the same for a
  missing profile or board.
- `moodfmt` had no way to take a ref back out, so the tutorial could not show
  the gate refusing *and* accepting. `moodfmt rm board.mood r5` removes the ref
  and everything that pointed at it, in one validated write.
- The mirror had no `docs/`, no `README.md`, no `tools/check.py`, no `serve.py`
  and no editor in its manifest: the documented front door led to files the
  published repo did not contain. All are published now, and the docs are
  generated from source instead of hand-copied (which is how the mirror's
  changelog came to hold a fence the source did not).
- The publisher refused `moodview.py` because the file contains
  `-webkit-mask-image`, which matched a bare `sk-` secret scan. The scan now
  requires a key's shape, not two letters and a dash.
- Two test modules ran the README's commands from inside `moodboard/`, so
  `moodboard/moodfmt.py` resolved to `moodboard/moodboard/moodfmt.py`. They run
  from the repo root now, as the README is written for, and read heredocs.

## How to re-score it

```bash
python3 scripts/check_docs.py               # docs truth: commands + links
python3 moodboard/moodlens.py demo          # the first run
bash scripts/check_moodboard_tests.sh       # the suite (15 modules, ≈6 min)
```

Row 5 is the one check a reader cannot run from a published copy, because the
publisher is not published: in the source repository,
`scripts/publish_moodboard.py --check` prints `mirror is up to date`, or names
every file that drifted.

If a row's command fails, the row's score is not a matter of opinion.

## What would move the 4.0

In order, because each one unblocks the next:

1. Commit and push the mirror, so the artefact equals the tree that was scored.
2. Make `check_docs.py` report every skipped command by name, and fail when a
   skipped command would have errored. A skip that hides a break is worse than
   no coverage claim.
3. Teach the publisher to prune files that are in the mirror but not in the
   manifest, so a private test cannot sit in a published directory.
4. Decide the lens exit code: either findings fail a build (exit 4) or the docs
   stop saying the exit code is the answer. Today both are half true.
