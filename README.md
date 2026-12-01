# moodboard

**A `.mood` board is a small text file that a human and an agent both read.** It
holds the references you are steering by, the brief they serve, and your own
words on each one. It renders as a board, diffs as text, and gets reviewed the
way code does.

This repository is the format, the tooling around it, and the working answer to
one question: *how does a design decision get reviewed and accepted when the
maker is a model and the owner is not an engineer?*

```
$ wc -c examples/invitation.mood
605 examples/invitation.mood

$ python3 moodboard/moodreview.py check examples/invitation.mood --profile examples/brand.moodprofile
examples/invitation.mood: clean against examples/brand.moodprofile
```

605 bytes in, a board out, and a gate you can run in CI.

## Why text

A board that is a file can be branched, diffed, reviewed, reverted and built
against by tools that already exist. A board that is a canvas cannot. The format
is deliberately boring: a header, a `[brief]`, a `[refs]` list with one
reference per line, and optional annotations. Everything expensive lives
outside it — images, renderers, profiles, review, hosting.

Three rules hold the whole thing together:

1. **One ref, one line.** A change to a board is a change to a line, and a
   practical diff is the entire reason the review works.
2. **Words are part of the reference.** A ref without a note is a picture
   someone else has to interpret.
3. **The board is not the artifact.** It is the instruction set for one.

## What is here

| Path | What it is |
|---|---|
| `moodboard/moodfmt.py` | parse, print, validate, canonically format — `new`, `add`, `fmt`, `validate` |
| `moodboard/moodview.py` | render a board to a standalone HTML page (`static` or `interactive`) |
| `moodboard/moodreview.py` | gate a board against a profile, and render the review packet |
| `moodboard/tools/check.py` | the pipeline gate: determinism, inlining, payload, media |
| `moodboard/serve.py`, `editor.js` | edit a board in the browser, writing back to the file |
| `docs/standard.md` | the global standard: what a board is, what it promises |
| `docs/spec.md` | the format, section by section, with the test plan |
| `docs/profiles.md` | kernel / profile / adapter, and the three invariants between them |
| `docs/workflows.md` | the two rails: an engineer's git flow, a designer's chat flow |
| `docs/review/` | a real pull request, rendered: changes requested, then approved |
| `examples/` | one board, one profile, both small enough to read |

## Quick start

```sh
# make a board
python3 moodboard/moodfmt.py new invitation --title "Seventy-Five — a dinner invitation" \
  --scope "one invitation page, phone-first" --intent "an invitation she is proud to send"

python3 moodboard/moodfmt.py add invitation.mood r1 text @0,0 420x280 - \
  --note "one sheet, nothing to scroll" --by human --tags form

python3 moodboard/moodfmt.py add invitation.mood r2 color @440,0 420x280 "#F6F1E7" \
  --note "warm paper, not white" --by human --tags ground

# look at it
python3 moodboard/moodview.py invitation.mood -o board.html --mode static

# gate it
python3 moodboard/moodreview.py check invitation.mood --profile examples/brand.moodprofile
```

## Review and acceptance

A profile is a text file of hard local rules, each with the reason it exists:

```
.moodprofile invitation@1

[require]
note      all    "a ref without words is a picture"
refs      >= 6   "six cards is the floor for a decision"
colors    <= 3   "a palette is three colours"

[forbid]
tag       gradient   "the 2021 tell; we ship flat colour"
brief     elegant    "a word that means nothing to a builder"
```

`check` exits `0` clean, `2` unparseable, `1` findings — a compiler, not an
opinion. `packet` renders what a reviewer would post: the structural diff, the
before and after boards, and each finding anchored to the line that caused it.
Findings about the brief go in the review body; findings about a line become
inline comments on that line.

That means the review *is* the infrastructure. A branch is a proposed direction,
a pull request is the review, a required check is the profile, and a merge is
acceptance. With no repository, the same three verbs degrade to files and a
named person saying yes — see `docs/workflows.md`.

`docs/review/changes-requested.html` and `docs/review/approved.html` are one
change reviewed twice: three findings, then none. Open them in a browser.

## Status

- **Works today:** parse, validate, canonical format, render (static and
  interactive), profile gate, review packet, pipeline checks, 140 tests.
- **Not built:** a hosted service of any kind; a GitHub App; a model-backed
  adversarial reviewer (the contract is designed, the stub is next).
- **Deliberately absent:** accounts, databases, dashboards, and anything that
  would make a design decision depend on this repository being online.

## Licence

MIT.
