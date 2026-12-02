# Profiles and adapters: one standard, two ends of the spectrum

Companion to `moodboard-standard.md`. That file argues *what* the standard is.
This one fixes *where its boundary is*, so the same board can serve a 75-year-old
with a chat window and a studio that can be fired for the wrong hex.

The worked comparison is a static page, `moodboard-profiles/index.html`, kept
beside this file in the repository that publishes the tree — it is not itself
published. It renders the two profiles below; the profiles are the part that has
to travel.

## 1. Three layers

| Layer | What it is | Who owns it | May it change the file? |
|---|---|---|---|
| **Kernel** | `.mood` syntax, the three rules, one validator, one renderer, one digest | the format | it *is* the file |
| **Profiles** | optional text packs of hard local rules: what the gate can count (refs, colours, tags, who placed them), named bans, locale | a brand, a project, a person | no — it can only fail a board |
| **Adapters** | chat skill, CLI, editor, Figma plugin, CI gate, preview host, RSVP endpoint | whoever is using the board | no — all write through one serializer |

Three invariants hold the split together:

1. **An adapter may not add syntax.** A surface that needs a new block is proposing
   a format change, not shipping a feature.
2. **A profile may not be required.** The novice path runs with no profile at all;
   a board with no profile is valid, just unconstrained.
3. **The kernel may not assume a terminal, an account, or an image pipeline.** If
   using the standard requires a repo, it is tooling, not a standard.

The test for any new idea: *which layer is this?* If the honest answer is "kernel"
and it only helps one kind of user, it belongs in a profile or an adapter.

## 2. The kernel is small on purpose

Five things, nothing else:

- **`.mood`** — one line-oriented text file; refs, notes, decisions, verdicts.
- **rules** — a decision (a chosen direction + a named anti-reference), a target
  (what done looks like), a verdict (scores and named defects, per round).
- **check** — one validator, one vocabulary of errors, written for a model to fix.
- **view** — one renderer that draws the whole board in markup, offline.
- **digest** — one machine-readable summary a builder reads instead of the board.

Everything the standard promises is a property of these five. The editor, the
browser, the drag, the merge UI, the preview host: none of them are the standard.

## 3. Two profiles, same file

### 3.1 Novice — no profile, no tools

The case that disciplines the design: a person with a chat subscription and no
technical vocabulary who wants an invitation page.

- **Authoring** is a chat adapter: six questions, then the model writes the file.
- **Validation** is the checklist twin — the same rules, stated in prose, applied
  by the model to its own output. `moodfmt validate` stays optional.
- **References** may be sentences and colour swatches. No licence search, no
  photo pipeline, no image model. `gran75.mood` is six cards, four text refs and
  two colours: 703 bytes of text, a 31 KB board, zero network requests.
- **The spine still exists.** Direction ("that one, and nothing with confetti"),
  target (one picture of the finished card at phone size), verdict ("the top is
  too fussy" → two rounds). A novice gets the same three rules with fewer words.

What the novice never sees: the file syntax, the CLI, the repo, a score, a
reviewer. What the novice still gets: an artifact that can be re-opened, handed
to a printer, or given to a professional later.

### 3.2 Studio — a profile and a gate

The other end is not "more creative freedom", it is **more constraints and more
witnesses**. A profile encodes what is not negotiable; a gate makes ignoring it
impossible.

```text
# sketch of the shape, not anyone's real system
[require]  note all, refs >= 6, images >= 2, tags.licensed >= 4, by.human >= 3
[forbid]   tag gradient, kind video    # named looks, each with its reason
[lenses]   mute tells@2026.11 T02      # opinions muted here, never loosened
```

- **`validate --profile`** reads board + profile and fails the way a compiler
  does: a file, a line, a rule, a reason.
- **The gate is CI**, not a convention: a branch whose board fails the profile
  does not merge.
- **Collaboration is a merge.** Two people editing one board is a text problem,
  already solved by `moodmerge`; an approval is a line in the file, not a thread.
- **The verdict is the audit trail.** Six months later the board explains the
  look to someone who was not in the room.

## 4. What must not vary

| Thing | Layer | Rule |
|---|---|---|
| file syntax | kernel | frozen; a local hack is how a standard dies |
| decision · target · verdict | kernel | required at every skill level |
| validator semantics | kernel | the script and the checklist must agree, or one of them is lying |
| images | adapter | optional; a board of sentences and colour is valid |
| editor, CLI, Figma | adapter | interchangeable, one serializer |
| brand counts, named bans | profile | local and strict, never global |
| a contrast ratio | lens or reviewer | no rule can see it; §5.1 says why |
| who approves | profile | the board records that a verdict exists, not who may give it |
| storage | adapter | repo, chat, phone; portability is the point |

## 5. Consequences for the build

1. **The spine goes into the format** — `[direction]`, `[target]`, `[bar]`,
   `[rounds]`, with defaults that work when a novice fills one line and a studio
   fills ten.
2. **A profile format, not a feature flag** — one `.moodprofile`, one
   `validate --profile`; strict rules stay out of the kernel so a novice never
   meets a rule about a hex.
3. **A novice card** — the skill distilled to one paste-able block: six
   questions, the file, the checklist, one page. Test it on someone who has never
   opened a terminal; that person is the acceptance test, not a usability review.

### 5.1 What a rule can count, and what no rule can see

A `require` rule counts one of six things — `refs`, `colors`, `images`, `groups`,
`tags.<tag>`, `by.<who>` — and compares it with `>=`, `<=` or `=`. There is no
seventh. Ask for anything else and the gate stops with exit 2 and one sentence,
on both front doors:

```text
line 4: unknown metric 'contrast' in a require rule — this gate counts refs,
colors, images, groups, tags.<tag> and by.<who>; it cannot measure 'contrast'
(a ratio, a size, a weight), because a board is text and these tools never
render it
```

That refusal is the design, not a missing feature. `#FFFFFF` on `#FFDD00` is
1.35:1 — a real failure on a real page (the GOV.UK focus colour on white) — and
no amount of parsing the board can find it, because the ratio lives in the
pixels. **The gate counts; the lens and the reviewer look.** A profile that
claimed to check contrast and silently passed it would be worse than one that
refuses to answer, so it refuses.

### 5.2 The profile file, exactly

A profile is an optional version line, `[require]`, `[forbid]` and `[lenses]` —
and nothing else. There is no `[tokens]` section, no `settings`, no free-form
block; a file that invents one is refused by name (`unknown section 'tokens' — a
profile has [require], [forbid] and [lenses]`). Section names are lowercase and
exact: `[WORK]` is refused as `unknown section 'WORK'`, not silently accepted.
This is the whole grammar:

```text
.moodprofile brand@1                    # optional; a version newer than the engine is refused

[require]
note      all               "a ref without words is a picture someone will misread"
refs      >= 6              "four refs is a mood, six is a direction"
colors    >= 2
tags.anti >= 1
by.human  >= 3

[forbid]
tag       gradient          "the 2021 tell; we ship flat colour"
kind      video             "we decide in still pictures and storyboard after"

[lenses]
mute      tells@2026.11 T02 "this board may be seeded by the model"
```

Five rules govern it:

- **A `require` line is `<what> <op> <value> "reason"`.** `<what>` is one of the
  six metrics in §5.1, `<op>` is `>=`, `<=` or `=`, and the reason is optional —
  it is printed after the fact, after an em dash. `note` is the exception: it
  takes `all` (every ref has words), `refs`, `every-ref` or `groups`.
- **A `forbid` line is `<what> <value>`**, exactly two words. `<what>` is one of
  `tag`, `kind`, `target`, `brief`, `phrase`, `word` — a tag, a ref kind, a
  substring of a target, a substring of the `[brief]`, a substring of the brief
  or `[work]`, a substring of a note. Anything else is refused: `cannot forbid
  'smell'`. A forbid has no operator; it is a ban, not a threshold.
- **A `mute` is `<lens@version> <rule> "reason"` and lives only under
  `[lenses]`.** It needs a reason (`a mute needs a reason: two words now save an
  argument later`) and it can never silence a require or forbid rule.
- **An empty profile is an error**: `profile has no rules; an empty profile
  constrains nothing`.
- **A profile may not claim a grammar this engine does not implement**:
  `profile x@9 is newer than this engine (1) — upgrade the tools instead of
  guessing`.

Both front doors read the same file and answer the same way — `check.py` exits 2
on a profile that does not parse, `moodreview` does too:

```bash
python3 moodboard/tools/check.py examples/home-automation.mood \
    --profile examples/studio.moodprofile                    # exit 0
python3 moodboard/moodreview.py check examples/home-automation.mood \
    --profile examples/studio.moodprofile                    # exit 0
```

A reason is optional in the grammar and not optional in practice: a rule with no
reason is the rule the next person deletes.

## 6. Review rides on the tooling that already exists

Nothing in the section above needs a design-review product. A `.mood` board is
text in a repository, so the review is a pull request and the verdict is a
merge. What the format has to guarantee is that this reads *well*, not that it
is *possible*:

| On a moodboard | In the infrastructure | Standalone |
|---|---|---|
| a proposed direction | a branch and a PR | a second copy of the file |
| what changed | the diff — one ref is one line | two boards side by side |
| "this breaks our rules" | a required check that exits non-zero | the same rules, as prose, applied by the model |
| the objection | an inline comment on the line | a question quoting the ref |
| who may approve | CODEOWNERS, branch protection | a named person saying yes |
| the record | the merge commit | the file's own rounds |

Three consequences, all of them format obligations rather than tooling:

1. **Canonical form.** Same content, byte-identical file, or every save rewrites
   the board and the diff shows noise. One ref per line, fixed attribute order.
2. **Stable identity.** Ids let a comment survive a reorder or a resize; lines
   are what a review tool anchors to. Keep both.
3. **Small diffs.** Adding a ref is one line, changing a colour is one line.
   A board whose diff is unreadable cannot be reviewed by any tool.

`moodboard/moodprofile.py` is the engine: one parser, one evaluator, one
formatter. `moodboard/tools/check.py` owns everything *about the file* — does it
parse, does it render, does it package — and consults the engine at the end;
`moodreview check` is the engine plus a diff. Both answer with the one exit
table in `docs/spec.md` §12: 0 clean, 2 unparseable, 3 broken render,
4 breaks the profile. A pipeline can branch on either door and get the same
answer. `packet` renders what a bot posts — structural diff, findings anchored
to the lines that caused them, before/after boards, review state. No service, no
account, no key. Findings are sorted by (line, rule), so two runs over the same
board print identical output and a posted review never churns.

A profile changes in its own commit, so the rules are reviewed as strictly as
the board: that is the answer to *who reviews the reviewer*.

Four commands, one review:

```bash
python3 moodboard/moodreview.py check examples/home-automation.mood \
    --profile examples/studio.moodprofile                    # exit 0
python3 moodboard/moodreview.py review --new examples/home-automation.mood \
    --profile examples/studio.moodprofile --format markdown  # exit 0
python3 moodboard/moodreview.py review --new examples/beige-saas.mood \
    --old examples/home-automation.mood \
    --profile examples/studio.moodprofile --format github    # exit 4
python3 moodboard/moodreview.py packet examples/empty.mood \
    examples/beige-saas.mood \
    --profile examples/studio.moodprofile -o packet.html     # exit 4
```

`--format github` prints `{event, verdict, body, comments}` — the JSON a bot
hands to the review API, one inline comment per finding on the line that caused
it. Nothing in it is posted by the tool; posting is a separate, human-approved
step, which is why the payload is JSON and not a network call.

Reserved, not built: a **hostile reviewer** agent that argues against a board —
no named anti-reference, a target that is not a real surface, refs that merely
confirm the brief, a verdict that names no defect. It posts a review with
`request changes` and inline comments, so it lands exactly where a senior
designer's objection lands and can be overruled the same way. The packet already
has the slots it needs: author, state, line anchors.

## 7. Open

- Does a profile version independently of the board, or travel inside it?
- When a profile fails a board, is that an error (bad file) or a finding (bad
  design)? Answered by the exit table: it is its own code, 4 — the board parses,
  the render works, and the design is the thing being argued about. A CI step
  can fail on 2 and 3 while a human reads 4.
- How does a novice's board get *upgraded* when a professional picks it up —
  keep the six cards, add the profile, or start again?
