# The standalone path: no git, same gate

Not everyone who makes a board lives in a repository. A brand owner, a
photographer, a studio that works over email — they still need the answer to
*is this ready to send?* The rules are the same file; only the furniture changes.

Three verbs: **check**, **compare**, **accept**.

## Check

One command, no repository around it:

```bash
python3 moodboard/moodreview.py checklist board.mood --profile brand.moodprofile
```

What comes back is the profile, said out loud:

```text
Checklist — board.mood
Rules — brand.moodprofile (7 in all)

[ ] 1. every card and group has words
       (a ref without words is a picture)
       → r2: r2 has no note — a ref without words is a picture
[x] 2. at least 6 cards
       (six cards is the floor for a decision)
[x] 3. at most 3 colours
       (a palette is three colours)
...
3 point(s) to fix before this can be sent.
```

Same exit code as the machine path: `0` clean, `4` findings, `2` the file is
broken. A person reads the boxes; a script reads the number. A printer, an
email, or a chat window can carry the text — it is prose with a verdict.

## Compare

When a board comes back changed, do not re-read the whole thing. Compare:

```bash
python3 moodboard/moodreview.py review --new board.mood --old board-v3.mood \
  --profile brand.moodprofile --format markdown
```

You get the change list in design words — `r2 edited: colour '#EFE6D8' → '#E7DFF2'`,
`r7 added`, `brief intent rewritten` — plus the findings, anchored to line
numbers. That list is what you paste into the email, with one sentence of your
own. It is also what makes a second round cheap: the reviewer reads the delta,
not the board.

## Accept

Acceptance is not a click on a hosted board. It is two sentences in the thread:

> **This is the direction.** — the board you mean, by name and version.
> **Build it.** — permission to spend time and material on exactly that.

Without a merge button those two sentences are the record. Write them in the
same thread that carries the board, quote the board's `mood/1` id, and keep the
file attached. Anything vaguer ("looks good, go ahead") becomes a finding of its
own three weeks later, when nobody can tell which of the three boards was meant.

## What is lost without git

The gate, no. The record, yes.

- **Lost:** every version, its author, the exact diff, and the fact that someone
  with authority approved *this* text. Git buys that for free.
- **Lost:** the required check that stops a bad board from reaching a builder
  without a human in between.
- **Kept:** the rules, the findings, the verdict, the vocabulary. A board checked
  by hand against a profile is the same board, judged by the same rules.

The honest advice: start without git, and move the moment two people touch the
same board or a second round arrives. The file does not change shape when it
graduates — `docs/profiles.md` §"In CI" wires the same command to a pull
request, and the checklist you were already using becomes the thing the bot
posts.

## When someone asks "what does *done* mean here?"

Point at the profile, not at yourself. It is the same answer on both rails, and
it is the reason the two rails can coexist: the checklist is the profile read
aloud, the gate is the profile read by a machine, and neither is a matter of
opinion.
