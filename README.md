# moodboard

**A `.mood` board is a small text file that a human and an agent both read.** It
holds the references you are steering by, the brief they serve, and your own
words on each one. It renders as a board, diffs as text, and gets reviewed the
way code does.

This repository is the format, the tooling around it, and the working answer to
one question: *how does a design decision get reviewed and accepted when the
maker is a model and the owner is not an engineer?*

```
$ python3 moodboard/moodreview.py check examples/studio/boards/invitation.mood \
    --profile examples/studio/design/brand.moodprofile
examples/studio/boards/invitation.mood: clean against examples/studio/design/brand.moodprofile
```

720 bytes in, a board out, and a gate you can run in CI.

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
| `moodboard/moodfmt.py` | parse, print, validate, canonically format — `new`, `add`, `fmt`, `validate`, `brief` |
| `moodboard/moodview.py` | render a board to a standalone HTML page (`static`, `interactive`, `edit`) |
| `moodboard/moodprofile.py` | the profile grammar and its evaluator — one engine, two front doors |
| `moodboard/moodreview.py` | `check`, `checklist`, `review`, `packet` — the reviewer's commands |
| `moodboard/review_formats.py` | one `Review`, serialised as text, JSON, markdown, GitHub payload |
| `moodboard/tools/check.py` | the pipeline gate: parse, render, payload, media, profile |
| `moodboard/moodlens.py` | `list`, `show`, `run`, `demo` — dated opinions that cannot gate |
| `moodboard/lenses/` | the lens contract, the runner, and the packs that ship with it |
| `moodboard/tools/reviewer.py` | `stub@1` — adversarial objections a rule cannot make |
| `moodboard/tools/reviewer_llm.py` | a model reviewer behind the same contract, failing closed |
| `.github/workflows/boards.yml` | the gate, on every pull request |
| `docs/` | standard, spec, profiles, lenses, stance, workflows, quickstart, glossary, hardware, standalone, changelog |
| `docs/review/` | a real pull request, rendered: changes requested, then approved, plus the reviewer arguing |
| `examples/studio/` | two boards, two profiles, and a replay script that builds the whole story |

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

# gate it, or ask it as questions
python3 moodboard/moodreview.py check invitation.mood --profile examples/studio/design/brand.moodprofile
python3 moodboard/moodreview.py checklist invitation.mood --profile examples/studio/design/brand.moodprofile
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

One exit table, every tool: `0` clean, `2` unparseable (or a profile this engine
does not implement), `3` a broken render, `4` the board breaks its profile. A
compiler, not an opinion.

```sh
# the review as data, for whatever posts it
python3 moodboard/moodreview.py review --new board.mood --old main.mood \
  --profile design/brand.moodprofile --file boards/invitation.mood --format github

# the page a human reads
python3 moodboard/moodreview.py packet main.mood board.mood \
  --profile design/brand.moodprofile -o packet.html

# a second opinion behind the same contract
python3 moodboard/moodreview.py review --new board.mood --profile design/brand.moodprofile --reviewer stub
```

Findings about a line become inline comments on that line; findings about the
brief go in the review body. The reviewer's objections are advisory — the
profile is the gate, the reviewer is the argument.

That means the review *is* the infrastructure. A branch is a proposed direction,
a pull request is the review, a required check is the profile, and a merge is
acceptance. With no repository, the same rules degrade to a checklist and two
sentences — see `docs/standalone.md`.

## Two boards, not one shape

`examples/studio/boards/invitation.mood` is a page. `examples/studio/boards/doser.mood`
is a bench dose grinder: a printed shell, a turned dial, a bore that decides the
dose, a BOM under 38 EUR. Same format, same gate. What changes is that `process`,
`tolerance` and `budget` do the work a palette does on a page — see
`docs/hardware.md`.

## Status

- **Works today:** parse, validate, canonical format, render (static and
  interactive), profiles with a version gate, checklist, pipeline gate with JSON
  findings, review in five formats, HTML packet, adversarial reviewer plus a
  fail-closed model adapter, optional `[work]` spine, CI workflow, 242 tests.
- **Not built:** a hosted service of any kind; a GitHub App; three candidate
  directions held side by side with one chosen; a model reviewer proven on real
  boards rather than on the contract.
- **Deliberately absent:** accounts, databases, dashboards, and anything that
  would make a design decision depend on this repository being online.

`docs/changelog.md` has the receipts: every row of "works today" names the
command that proves it.

## Licence

MIT.
