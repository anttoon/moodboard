# The checklist, generated

This page is not hand-written: it is the output of

```bash
python3 moodboard/moodreview.py checklist examples/studio/boards/invitation.mood \
  --profile examples/studio/design/brand.moodprofile
```

on the board that ships in `examples/studio/boards/invitation.mood`. Seven rules
in the profile, seven numbered lines here. If the two counts ever disagree, one
of them is wrong and the test suite says which.

```text
Checklist — examples/studio/boards/invitation.mood
Rules — examples/studio/design/brand.moodprofile (7 in all)

[x] 1. every card and group has words
       (a ref without words is a picture)
[x] 2. at least 6 cards
       (six cards is the floor for a decision)
[x] 3. at most 3 colours
       (a palette is three colours)
[x] 4. at least one card tagged `anti`
       (say what it must not become)
[x] 5. at least 2 cards placed by human
       (at least two refs are theirs, not the model's)
[x] 6. no card is tagged `gradient`
       (the 2021 tell; we ship flat colour)
[x] 7. the brief never says `elegant`
       (a word that means nothing to a builder)

Nothing to fix. The board says what it means.
```

## The same rules on a board that fails

```text
[ ] 1. every card and group has words
       (a ref without words is a picture)
       → r2: r2 has no note — a ref without words is a picture
...
[ ] 6. no card is tagged `gradient`
       (the 2021 tell; we ship flat colour)
       → r2: r2 is tagged 'gradient' — the 2021 tell; we ship flat colour
[ ] 7. the brief never says `elegant`
       (a word that means nothing to a builder)
       → intent: the brief says 'elegant' — a word that means nothing to a builder

3 point(s) to fix before this can be sent.
```

`→` lines name the card and say why. That is the whole teaching mechanism: a
novice learns what the rule means from the sentence the rule carries, not from a
manual. Rules are written once, by whoever owns the profile, with the reason
attached; the checklist repeats that reason back at the moment it matters.

## Read next

- `docs/standalone.md` — the procedure around this output.
- `docs/profiles.md` — how to write the rules.
- `docs/glossary.md` — what a finding, a verdict, and a gate mean here.
