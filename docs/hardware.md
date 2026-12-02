# When the product is not a screen

Most moodboard tools assume the output is a page. That assumption is where they
stop being useful. The interesting case is the one this document exists for: a
physical object, where the board has to settle questions that pixels cannot
answer.

## The case we started from

A mechanical engineer hands an assistant the whole job — 3D design, firmware,
wiring — for a battery-powered, 3D-printed coffee-bean doser. First prints come
back. First dose fails. The geometry that looked convincing on screen does not
measure up in the hand, and the fix is in the bore, not in the lighting.

That loop is normal. What is missing is a place to write down **which** answers
are already settled, so that the model is not re-deciding them on every pass —
and a check that says whether it did.

## Three numbers, and where they live

A screen board argues about colour. A physical board argues about what can be
made, for how much, at what tolerance. Those three go in `[brief]`:

```text
process   shell printed in two halves with a screw channel; dial turned, then bead-blasted
tolerance hopper seat +0.2/-0.0 mm so it seals without a gasket; auger bore H7
budget    38 EUR BOM at 250 units, tooling under 2000 EUR
```

They are ordinary brief lines — same format as `intent`, same canonical order,
same digest output. Nothing about the file changed to accommodate hardware; the
format was already medium-agnostic, and these three keys make it legible.

Formatting aside, the reason they must be first-class is `moodfmt brief`: the
digest is what a model reads before it designs. If the tolerance is only in a
chat message, it does not exist an hour later.

## What the evidence looks like

| Screen work | Physical work |
| --- | --- |
| screenshots of other products | photographs of real objects, in the hand |
| type specimens | material swatches, worn parts, teardowns |
| motion references | mechanisms: a hinge, a screw, a seal |
| — | a render, and the note saying the render is a guess |

The last row is the one that gets people into trouble, and it is the one a
profile can police. In `examples/studio/design/hardware.moodprofile`:

```text
[forbid]
tag    render   "a hero render before the geometry is real is a promise nobody can keep"
```

A render is allowed on a physical board — it is not allowed to be the *only*
evidence. The profile cannot tell a good render from a bad one; it can insist
that at least one ref speaks about how the thing is made (`tags.dfm >= 1`) and
that the "must not" list exists in the builder's own words (`tags.nogo >= 1`).

## What the profile can and cannot do

It counts structure: refs, colours, notes, tags, groups, who placed what. It
matches forbidden words and tags. It does **not** read the prose.

So `tolerance hopper seat +0.2/-0.0 mm` is checked by a human, not by the tool.
That is a deliberate limit, not an oversight: a rule like "some ref must mention
a tolerance" is a content search dressed up as a constraint, and it fails on the
first well-written board that says `+0.2/-0.0 mm` in a note under a different
tag. Until the grammar can express it honestly, the human review carries it —
which is exactly what the review is for.

## A failed print is a finding

When the first doser under-doses, the board gains a ref, not a footnote:

```text
r8 img @440,600 420x280 media/print-03.jpg 1600x1200 by=human tags=failure,dfm "third print: 16.8 g on a 18 g target, auger bore oval by 0.3 mm — the boss is too thin to hold the bearing"
```

That is the whole discipline in one line: the photograph is the evidence, the
note is the measurement, the tag makes it findable, and the profile keeps the
rest of the board honest while it is there. The next design pass starts from the
board, not from a memory of what happened.

## It is the same pipeline

Nothing in `docs/profiles.md` changes for hardware. `check` exits 4 on findings,
`review --format github` anchors comments to the line that caused them,
`packet` shows the two boards side by side. The only difference is that the
lines being argued about are the ones a machinist will read.

See it run:

```bash
python3 moodboard/moodfmt.py brief examples/studio/boards/doser.mood
python3 moodboard/moodreview.py check examples/studio/boards/doser.mood \
  --profile examples/studio/design/hardware.moodprofile
```