# A moodboard standard for humans and LLMs

Working note, 2026-12-01. This is the standard-level view. The appendix
`moodboard-workflows.md` is one worked example (a designer's loop) studied in
detail; it is evidence, not the thesis.

---

## 0. The problem, in plain words

You cannot hand someone your taste. You can only point at things and say
"like this, not like that".

A general model has the same problem from the other side. It has read
everything, so it knows what "premium", "editorial" and "warm" mean *in
general* — and general is the enemy of good. A moodboard fixes that by
replacing the adjective with pictures.

So a moodboard is not decoration. It is **a dictionary two very different
readers can share**: a human who knows what they want but cannot say it, and a
model that can say anything but does not know which thing is meant.

Every serious example of this working does the same three things with that
dictionary:

1. **Fill it with reasons, not vibes.** "Nice" is not data. "This 8px gap",
   "this serif on a 4-column grid", "this dirty ochre" is data. A picture with
   a note beats ten pictures without.
2. **Cut it down to a decision.** Three directions, one chosen, and one named
   anti-reference — *what it must not become*. That one sentence usually saves
   more rounds than any prompt rewrite.
3. **Show a picture of "done", then check the real thing against it.** Words
   cannot be graded. Pictures can: "ours is 40% too crowded next to this" is a
   fixable sentence, "make it more premium" is not.

Most tools stop after 1, or after 1 and 3. The board that carries the
*decision* and the *verdict* is rare, and that is the gap worth standardising.

## 1. Four exemplars, and what each one proves

| Example | What it actually does | What it proves |
|---|---|---|
| **Midjourney — Moodboards** (`docs.midjourney.com`) | You curate a set of images; the model uses them as a style control for everything it generates afterwards. | A board can be a **knob on the model**, not just a collage on a wall. The board outlives the conversation. |
| **Cosmos + `cosmos-mcp`** (open MCP server) | An agent searches a curated image library, assembles a board, and answers "tell me what these have in common". | The model can **author and explain** a board. The write-up of the pattern is often worth more than the images. |
| **Figma Weave** (Figma acquired Weavy, 2025–26) | A node canvas where references, generations and edits are connected; a creative director builds the workflow once, the team adds a brief; every step stays traceable. | The market already pays for **repeatable and traceable**. The board is a pipeline, and provenance is a feature, not metadata. |
| **Creativity-support research** — ImageSense (CHI'20), GANCollage (DIS'23), DesignPrompt (DIS'24) | Decades of work on boards as a design object; tools that search, collage and combine references into coherent wholes. | Boards are a **studied** object, and the known failure is **fixation**: machine suggestions collapse everyone onto the same look. |

One more data point, not a theory: a designer whose public loop (references →
one section image → build → verify in a browser → repeat, against a numeric
bar) is a clean instance of all three rules at once. See the appendix.

## 2. The three failure modes

1. **Fixation.** A board that only makes it *easier* to find good images makes
   design worse — the model and the human converge on the same average. Any
   generation in the loop must add distance: an anti-reference, a constraint
   that fights the references, or a lens the model would not pick by itself.
2. **Prettiness.** A board can be beautiful and useless: no decision, no
   target, no numbers. If a board cannot be *checked against*, it is art
   direction for a conversation, not for a build.
3. **Undecidability.** A board rendered as a screenshot or a Figma canvas is a
   dead end for a model and for version control. The board must stay text.

## 3. The standard, in three rules

1. **A board is text.** One file, human-readable, machine-readable, diffable,
   portable, no vendor account required. Images stay images; the *board* is the
   document.
2. **A board carries a decision.** At least one chosen direction, at least one
   anti-reference, each with a one-line reason.
3. **A board carries a target and a verdict.** What done looks like (a
   reference or a generated image per surface), the bar (numbers), and the last
   check against it (scores, defects, date).

Anything else — pan, zoom, drag, comment, share — is UI. Useful, but not the
standard.

## 4. What our `.mood` v1 already satisfies, and what it lacks

| Rule | Status |
|---|---|
| 1. Text, portable, diffable | **Done.** Line-oriented `.mood`, no accounts, renders offline. |
| 2. A decision | **Partly.** An anti-reference has a home (`tags=nogo`, `forbid tag`), but three directions with one chosen still has no syntax. |
| 3. Target + verdict | **Done.** `[work]` names the direction, the target, the bar and the round count; a profile is the bar, a review is the verdict, and both are files a CI step can read. |

The remaining gap is not a missing field but a missing shape: nothing yet holds
*three* candidate directions side by side with one marked chosen. Everything else
in the spine now has a home, and boards written before it existed parse and
serialize byte-identically.

## 4a. Not only screens

The three rules say nothing about pixels, and neither does the format. A board for
a bench doser — printed shell, turned dial, a bore that decides the dose — carries
the same refs, notes, profile and review; what changes is that `process`,
`tolerance` and `budget` do the work a palette does on a page. Worked through in
`docs/hardware.md`, with the board at `examples/studio/boards/doser.mood`.

## 5. What "global standard" has to mean

- **Portable**: a `.mood` file opens anywhere, forever, with no service.
- **Two readers**: a human opens it and sees a board; a model opens it and gets
  a contract. Same file, no export step.
- **Vendor-neutral**: works with any image source, any model, any preview host;
  it stores prompts and parents, not subscriptions.
- **Honest about absence**: what is *not* in the board (the anti-reference,
  unstated constraints) is as load-bearing as what is.
- **Layered**: the kernel is the file and the three rules; strictness lives in
  optional profiles; every surface that touches a board is a replaceable adapter.
  The boundary and the two end-case profiles are in `moodboard-profiles.md`;
  review and acceptance ride on git and CI, shown in `docs/board-review/`.

## 6. Open questions

- Is a "direction" a property of the board or of the project? (One board can
  serve three directions early, one late.)
- Does a target image belong to the board or to the build? (It is generated
  from the board, but graded against the build.)
- How do we store a licence and a prompt without turning a moodboard into a
  database?
