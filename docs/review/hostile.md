# The reviewer, arguing

A real run, not a sketch: the stub reviewer on the change the profile already rejects.

```bash
python3 moodboard/moodreview.py review --new tests/fixtures/studio/red.mood \
  --old tests/fixtures/studio/main.mood \
  --profile examples/studio/design/brand.moodprofile --reviewer stub --format markdown  # exit 4
```

`exit 4` is the answer, not an accident: the profile fails, so the review is
"changes requested" and exits non-zero like the check it wraps. The body below is
this run's output, line for line.

### Review · Review a board

`tests/fixtures/studio/red.mood` · branch `feature` · profile `brand.moodprofile` · **Changes requested**

The profile brand.moodprofile fails on 3 point(s). This is a check, not an opinion: fix the board, or change the profile in its own commit so the rule change is reviewable too. Nothing here argues about taste.

| line | rule | finding |
| --- | --- | --- |
| brief | `forbid brief elegant` | the brief says 'elegant' — a word that means nothing to a builder |
| `tests/fixtures/studio/red.mood:12` | `forbid tag gradient` | r2 is tagged 'gradient' — the 2021 tell; we ship flat colour |
| `tests/fixtures/studio/red.mood:12` | `require note all` | r2 has no note — a ref without words is a picture |

**What changed:** 1 edited, 1 rewrote.

- `edited` r2 — colour '#EFE6D8' → '#E7DFF2'; note 'warm paper, a shade deeper; flat, never a wash' → ''; tags 'ground' → 'ground,gradient'; by 'human' → 'llm'
- `rewrote` intent — brief

<details><summary>Brief</summary>

- **intent** — a warm, elegant invitation with depth behind the type

</details>

**stub@1** — changes requested

1 objection(s) the profile cannot make:
- bar.unobservable: the intent names no test anyone could fail: 'a warm, elegant invitation with depth behind the type' — say what happens, not how it should feel

These are advisory. The profile is the gate; this is the argument.
<details><summary>Profile rules applied</summary>

- `require note all` — a ref without words is a picture
- `require refs >= 6` — six cards is the floor for a decision
- `require colors <= 3` — a palette is three colours
- `require tags.anti >= 1` — say what it must not become
- `require by.human >= 2` — at least two refs are theirs, not the model's
- `forbid tag gradient` — the 2021 tell; we ship flat colour
- `forbid brief elegant` — a word that means nothing to a builder

</details>

<sub>Posted by `moodreview` — a profile check, not an opinion.</sub>
