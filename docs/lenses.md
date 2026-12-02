# Lenses

*The gate says whether a board met its bar. A lens says whether it is any good.
They are different kinds of statement, so they live in different places.*

A `.moodprofile` rule is checkable: *at least six refs, at least three placed by a
person, no gradients*. It is a fact about the file, and it can fail a merge,
because two people who disagree can argue about the number and then change it.

The things that make a board bad are not like that. *The palette is the cream
everyone uses*, *nothing on this board is at the bottom of the ranking*, *these
notes describe a feeling but not a mechanism* — these are judgements about taste
and they belong to whoever is looking. They also go stale. A rule about gradients
is true forever; a list of cream hexes is true for about two years. If that list
lives inside the format, the format rots every time the models change.

So: the profile stays the gate, and opinions live in **lenses**.

```
$ python3 moodboard/moodlens.py run examples/beige-saas.mood \
    --profile examples/studio.moodprofile --only tells
board  examples/beige-saas.mood
gate   examples/studio.moodprofile
  ok   parse        6 refs, 2 annots
  FAIL profile      require by.human >= 3 [by.human] refs placed by 'human' is 0,
                    needs >= 3 — at least three refs placed by a person
  ok   render       33816 / 61772 / 267976 bytes
  ...
lens   tells@2026.11
  reported     read 6 refs and 2 annotations; 5 habit(s) worth a look
    T01  2 of 4 palette entries are the cream/bone default (#F7F3EC, #EFE7DA).
         A default palette says nothing about this product; name the colour by
         what it is doing.
      'palette #F7F3EC #EFE7DA #1C1C1C #C4703F'
    T03  6 refs, none of them negative. A direction is defined by what it
         refuses; add one ref of what this must not become and say why.
    T04  6 of 6 scored refs sit at prio 4-5 and the lowest is 4. Nobody was
         demoted, so nothing was decided; the board is a pile with numbers on it.
    T05  3 notes are taste words with no mechanism. Replace 'warm premium
         background' with the thing that makes it true — the weight, the falloff.
    muted by the profile: T02
$ echo $?
4
exit=4
```

The 4 came from the gate, because a person placed none of the refs. The lens had
four other things to say and could not have changed that number if it wanted to —
and the fifth thing it wanted to say was muted by the profile, which is printed
rather than hidden.

## What a lens may and may not do

The whole contract is five rules, and each one closes a hole that a review tool
usually has.

**A lens never approves.** A lens result is `reported`, `nothing` or
`unavailable`. There is no `ok` and no `approved`, because the interesting failure
is a reviewer that could not run and whose silence then reads as consent. A lens
that did not run says *unavailable*, is printed in the output, and the run exits
**5** when it is the lens you asked for with `--only` — or when nothing but the
shipped stub answered. The stub always says *nothing to object to*; it proves the
wiring and is never counted as a review, so `--only stub` exits 5 too.
`--allow-unavailable` is the explicit way to say "I know this machine has no
lenses; the gate is all I wanted". `--strict-lenses` goes further and treats *any*
unavailable lens as 5, and any finding as 4.

**A lens never gates.** Nothing in `moodlens.py` returns an exit code for a
finding. The gate is the profile. A lens that could block a merge would let
today's taste become tomorrow's policy, and nobody would be able to point at the
line that did it.

**A finding quotes the board.** Every finding carries `quote`, and the runner
checks that the quoted text appears in the board it was given, whitespace aside.
This is the clause that makes model lenses usable: a model that invents a
criticism has to invent the evidence too, and the check catches it before you
read it. A pack caught lying is refused *entirely* — one fabricated quote tells
you what the rest of that run was worth.

**A finding is at most a warning.** Severities are `note` and `warning`. There is
no `error`, so nobody can render a lens's opinion in the same red as a broken
build. It is the same statement as "a lens never gates", in the type system.

**A lens cannot flood the review.** At most 40 findings per lens, 400 characters
of quote, 600 characters of message. A reviewer with forty objections has not
decided what it thinks.

## A lens pack

A pack is a directory with a `lens.json` and, if it runs, whatever `run` points
at. That is the whole installation procedure: point `--lens` at the directory.

```json
{
  "format": "moodlens/1",
  "id": "tells",
  "version": "2026.11",
  "method": "source",
  "about": "The habits a board picks up when a model made most of it.",
  "claims": [
    "reads [brief], [refs] and [annots] as text",
    "every finding quotes a line from the board"
  ],
  "run": ["python3", "lens.py"],
  "timeout": 20
}
```

`method` is `source`, `render`, `model` or `human`, and it is printed by
`moodlens list`, because *a regex looked at it* and *a model looked at it* deserve
different amounts of trust. `needs` lists environment variables the lens cannot
work without; missing ones make it unavailable rather than empty. `run` and
`builtin` are mutually exclusive. Unknown keys are a hard error, for the same
reason an unknown key in a `.mood` file is: a typo that is silently ignored is a
rule nobody applies.

A pack with no `run` is a **card**: it lists, shows its claims, and cannot run. It
is how you publish what a lens would do before anyone trusts it with a board.

### The wire format

The lens gets the board's text on stdin and writes one JSON object on stdout.
That is all. No imports, no Python API to keep compatible, no version negotiation:

```json
{
  "lens": "tells@2026.11",
  "body": "read 6 refs; 5 habits worth a look",
  "findings": [
    {
      "rule": "T01",
      "subject": "brief palette",
      "message": "Two of the four colours are the cream default. Name the colour by what it does.",
      "quote": "palette #F7F3EC #EFE7DA #1C1C1C #C4703F",
      "severity": "warning"
    }
  ]
}
```

A lens can therefore be a shell script, a compiled binary, a folder of prose meant
for some agent to read, or forty lines of Python in another language. The standard does not learn anything
about the lenses installed beside it, and that is the property that survives the
next model.

Exiting non-zero is a first-class answer: stderr becomes the reason in
`unavailable`. Crashing on a strange board is a bug in the lens, but the review
still says what happened instead of quietly dropping it.

## Writing one

The shipped `tells@2026.11` pack is the worked example, and it is deliberately one
file with no imports:

```python
# cream and bone, the 2023-2025 default when nobody chose a colour
CREAM = {"#f5f1e8", "#efe7da", "#faf7f2", ...}

def palette_tell(board):
    value, source_line = board["brief"]["palette"][0]
    hexes = re.findall(r"#[0-9a-fA-F]{6}", value)
    cream = [h for h in hexes if h.lower() in CREAM]
    if len(cream) < 2 or len(cream) * 2 < len(hexes):
        return None
    return finding("T01", "brief palette", "...", source_line)
```

Five rules ship in it, chosen because each one is answerable from the file:

| Rule | What it notices |
|---|---|
| `T01` | A palette that is the cream/bone default, dated 2023–2025 |
| `T02` | Most refs placed by the model rather than by a person |
| `T03` | No negative ref anywhere: a board that has only ever said yes |
| `T04` | Almost everything at prio 4–5: a ranking with no decisions in it |
| `T05` | Notes made of taste words with no mechanism behind them |

Note what these are not: they are not a style guide and they do not say what the
direction should be. They point at the *absence of decisions* — which a careful
designer stops seeing in their own board, and which a model will happily produce
because the absence is what the average looks like.

## Muting one

A lens that is right in general can be wrong for one project. Say so in the
profile, with a reason:

```text
[lenses]
mute tells@2026.11 T02  "this board may seed from the model; the gate counts the humans"
```

A mute is scoped to one lens rule and needs a reason, so it shows up in review as
a decision rather than as silence. It cannot reach a `require` or `forbid` rule:
those have no lens prefix, and the parser refuses a mute written outside
`[lenses]`. When a mute hides the only thing a lens had to say, the output says
*everything it had to say is muted by the profile* — not *clean*.

## Model lenses

`codex-critic@2026.11` runs the board past a coding agent that has been given no
tools, a read-only sandbox and a JSON schema for its answer. It is the cheapest
useful kind of lens: no skills to install, no API key, and it finishes in about
ten seconds.

```
$ python3 moodboard/moodlens.py run examples/beige-saas.mood --only codex-critic  # not replayed: model output, needs a logged-in codex
board  examples/beige-saas.mood
lens   codex-critic@2026.11
  reported     6 findings
    named-tension  Add a named tension between calm restraint and persuasive
                   product energy; use the group caption to state which side
                   should dominate and where the counterforce should appear.
      'the promise'
    refusal        Add at least one rejected reference and label the specific
                   convention it represents—such as generic luxury language or
                   interchangeable SaaS minimalism—so the direction has a
                   visible boundary.
      'Clean, modern, premium analytics for teams'
    mechanism      Replace this annotation with concrete mechanisms for premium
                   character, such as tighter type hierarchy, restrained accent
                   use, fine borders, or controlled spacing.
      'make it feel premium'
```

Run the same pack on a careful board and it changes its mind: it stops talking
about the absence of decisions and starts arguing about the ones that were made —
sage and terracotta both claiming the accent, a blue light that is not in the
palette, a cross-fade with no stated endpoints. That is a lens doing its job, not
a rubric being applied.

`--output-schema` is what makes this safe to automate: the answer is validated
against the shape before the runner ever sees it, and `-s read-only` means the
agent can read the board it was handed and nothing else.

## Skill packs, next to the standard

A skill is a folder of prose that says what some particular designer thinks slop
looks like. It is the natural answer to "the model changed and there is a new kind
of slop" — and also to "I disagree with the model". So skills live outside the
standard, and the standard stays ignorant of what they say.

Point a model-backed pack at one and it applies it:

```sh
MOODLENS_SKILLS_DIR=~/skills/antislop \
  python3 moodboard/moodlens.py run board.mood --only codex-critic
# exit 5 on a machine without that directory: the lens you asked for did not run
```

Nothing about that directory is known to the format. Run the same board through the
same pack twice — once bare, once with a skill directory — and the vocabulary
changes: `duplicate-near-whites` and `rank-and-demote` appear, `generic-do-list`
disappears. Same lens, same board, different opinion. That is the whole point:
**the standard is stable, the taste is a parameter.** A skill's opinions can be as dated,
opinionated or wrong as its author likes, because the only thing that crosses the
boundary is the contract's JSON — and the quotes in it get checked on our side.

**Claude is one example, not a requirement.** `claude-design@2026.11` bridges the
`claude` CLI the same way, for people who keep their design skills in that format;
it runs with `--tools ""` and a budget cap so a skill reads the board and cannot
touch anything else. If that CLI is not installed, or is logged out, the pack says
so and the rest of the review is unaffected:

```text
lens   claude-design@2026.11
  unavailable  needs $CLAUDE_SKILLS_DIR in the environment before it can run
```

Point the variable at a directory and it names the next thing it is missing, which
on this machine is a login:

```text
lens   claude-design@2026.11
  unavailable  exited 6: claude reported an error: Failed to authenticate.
               API Error: 401 OAuth access token has expired.
```

That is the sentence you would want from a colleague who could not open the file,
and it is the opposite of a review that passes because nothing ran. It is also why
a missing pack is not a reason to skip the review: run the packs you have.

## Commands

```sh
python3 moodboard/moodlens.py list                         # what is installed
python3 moodboard/moodlens.py show tells@2026.11           # one pack's claims
python3 moodboard/moodlens.py run examples/beige-saas.mood --only tells  # one lens
python3 moodboard/moodlens.py run examples/home-automation.mood \
    --profile examples/studio.moodprofile       # gate + every lens
python3 moodboard/moodlens.py run examples/beige-saas.mood --json        # for a pipeline
python3 moodboard/moodlens.py demo                         # the guided tour
```

`$MOODLENS_PATH` adds pack directories for everyone on the machine; `--lens` adds
them for one command. `run` without `--profile` exits 0 whatever the lenses say —
the review happened or it did not, and neither is a verdict on the board.

## What is deliberately not here

- **No scores.** A number invites optimising for the number, and nobody has
  calibrated what 7/10 means for a moodboard.
- **No lens marketplace, no auto-update.** Lenses are dated and pinned by the
  person running them, so a review from last month still means what it meant.
- **No lens that edits the board.** A review is a reading. Every pack here reads
  the board and writes nothing but its own report.
- **No gate of its own.** If a lens is important enough to block a merge, that is
  a statement about the project, and it belongs in the profile where everyone can
  see it and argue with it.
