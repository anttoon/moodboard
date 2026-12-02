# Worked example: one designer's loop, in detail

Appendix to `docs/standard.md`. Nothing here is the thesis — it is one
publicly-documented instance of the same loop, recorded precisely because the
details (one image per section, extract-and-regenerate, verify in a browser) are
the parts nobody writes down.

Research note, 2026-12-01. Sources are primary: the `Leonxlnx/cook` skill
(`SKILL.md`, `references/target-and-bar.md`, `references/loop-and-critics.md`,
`references/rules.md`, `templates/brief.md`), Leon Lin's article *How To Actually
Design With AI* (thread 2076422557180608888), his image→code tips
(status/2066637072970940617), the brand-board prompt (status/2046952493213429886)
and the TasteSkill v2 announcement (status/2110122106537050584).

---

## 1. The method, in his words

**The article, three approaches** — *Design Skills* (fast, decent), *Component by
Component* (slow, highest quality), *Inspiration Board* (balanced):

> "There is a faster middle ground. Instead of building everything piece by piece,
> you can give AI a curated set of references. […] 'Combine the style and
> direction of these references into a design for my product. Do not copy
> directly.' Still give full context first. Let the AI ask questions. Then
> generate."

And the whole article ends on the load-bearing claim: "The best results will not
come from better prompts. They will come from better taste."

**Component-by-component**, in order: define the idea → clarify purpose and
audience → set branding direction → collect references → organise them (folders:
navigation, heroes, pricing, cards, mobile screens, dashboards, animations,
typography) → map the structure (per section: headline, description, CTA, visual)
→ build one section at a time → generate custom assets → add interactions →
refine. "Do not copy entire designs. Combine ideas into something that fits your
product."

**Image→code tips** (the part nobody does):

> "- Generate multiple images. Each image should represent ONE website section/app
> screen
> - Use thinking in ChatGPT for this
> - Extract assets and little elements from these screens using ImageGen again
>   (just say, extract xyz and regenerate)
> - remove their backgrounds if necessary
> - head to cc/codex/cursor/devin
> - Be patient, don't think 'yeah generating one image, telling codex to copy
>   this to code and done.' The more effort you put into your work, the more it
>   looks like the thing from the original image."

**The board prompt** is itself an image: "Create a square high-end brand identity
showcase board […] a polished modular grid of multiple tiles, each showing a
different application of one cohesive visual identity system […] logo
explorations, wordmarks, app icon variations, editorial posters, product cards,
landing page fragments, packaging concepts, typography specimens, interface
snippets, color palette presentations, sticker systems, patterns, branded
mockups […] Every tile should feel different in format and purpose, but all
should clearly belong to the same brand world."

**TasteSkill v2** adds the missing half — a verifier:

> "- It reads a brief and writes down the things only this client has
> - Then a script gives it three directions out of the twenty it researched, and
>   it picks one of them
> - your agent will find real photos, maps and other assets and use them (with
>   the credits)
> - with v2 your agent will open the page in a browser and will verify its work
>   and fix whatever still looks like slop"

**cook** is the same loop generalised to any visual build: *target + bar + time*.
The references are the **floor**, not inspiration; the bar is **numeric per
dimension**, set by the human because "models self-rate too high"; the loop is
run in **rounds** with a separate critic that returns a verdict, and hard rules
are invariants that no round may break.

## 2. So where does a workflow live?

Not in a wizard, and not in a toolbar. In his material the workflow is a
**contract over artifacts**: at each stage one named artifact exists, one party
owns it, and there is a gate that can fail. Everything else is UI.

| Stage | Artifact | Human does | Model does | Gate |
|---|---|---|---|---|
| Intent | brief / `[brief]` | answers, refuses | asks, converts adjectives into constraints | "things only this client has" can be listed |
| Collect | board `[refs]` | pastes the ones that hit | 3–6 lenses, finds, rejects on licence, writes the reason | ≥1 anti-reference exists |
| Direction | 3 candidates, 1 chosen | picks one of three | researches 20, script narrows to 3 | the choice is recorded, not discussed |
| Target | one image per section | approves or regenerates | writes the plate prompt, generates | every section has a target image |
| Build | code | reviews | builds against the target, not the brief | the model can name the ref behind each decision |
| Critique | round report (scores per axis) | sets the number | measures, lists defects with pixels | bar met, no axis below floor |
| Ship | published artefact | signs off | publishes, logs | side-by-side exists |

Our v1 covers Intent (brief), Collect (board, discovery pipeline) and half of
Critique (the 9.5 bar, run in chat, not stored). Direction, Target and Rounds
have no home in the file.

Since this was written, `[work]` gave three of those a home: `direction` (the
one chosen line), `target` (what it becomes) and `rounds` (how many passes),
with `bar` as the test you could fail. What is still missing is the *set* of
three candidates: a board can say which direction won, not what it beat.

## 3. What our product is missing

1. **No direction object.** Three theses, one chosen, one anti-reference — the
   single highest-leverage artefact in his process, and we keep it in chat.
2. **No target image.** The board is a collage of *fragments*; a build needs one
   image of the *whole* at the target viewport. Nothing in `.mood` can say "this
   is what done looks like".
3. **No bar or rounds in the file.** We quote "9.5 with no axis below 9" every
   round; it lives in the conversation, so it dies with the conversation.
4. **No provenance on generated media.** If a plate is generated, the prompt and
   the refs it derived from must travel with the card, or it cannot be
   regenerated, audited or licensed.
5. **No side-by-side.** A sibling project ships a side-by-side comparison
   script; here we have publish plus a chat transcript.
6. **No build handoff.** `moodfmt.py brief` exists, but it cannot yet emit
   direction + targets + bar + rules as one contract.

## 4. Features, ranked

### P0 — pure format, no new deps, makes the loop reproducible

**F1. `[direction]` block.** Three candidates, each `name`, two-line `thesis`,
one `ref`, one `anti`. One is `chosen`. Editor gets a Direction panel: three
cards, click to choose, the choice writes the block. Human picks; model proposes.
Gate: a board with refs but no chosen direction warns on export.

**F2. `[bar]` + `[rounds]`.** `bar overall 9.5 min_axis 9 axes layout,caption,…`
and one `[rounds]` entry per pass: `round 13 overall 8.6 verdict FAIL worst
caption:7.9 fixes 6`. `check.py` gains a bar check: declare a bar and you must
record rounds; record a PASS and every axis must clear the floor. Costs ~40 lines
of parser and makes the 9.5 physical.

### P1 — the image-generation layer (the untapped half)

**F3. `gen` with parentage.** Select 2–5 refs → "generate a plate". The model
writes the showcase-board prompt from the brief + selected refs, calls the image
model (local ComfyUI or a hosted model), and the result lands as
`ref … kind=gen parents=r3,r7 prompt=<sha>`. Generated material is never
orphaned: it always cites what it was derived from, and can be regenerated. This
is the whole of his *inspiration board* method, mechanised.

**F4. Target renders.** One generated image per section, at the target viewport
ratio, written into `[target]`. From then on the critic compares our real render
against the target image, not against a mood. This is the step that turns a mood
board into a build contract, and it is exactly "each image should represent ONE
section".

**F5. Triage strip.** One prompt → N variants, shown as a temporary horizontal
strip outside the board. Keep → becomes a card; demote → discarded. Human is the
referee, the model is the generator, the board is the sieve. (Never auto-place:
the board must stay curated or it becomes a stock library.)

### P2 — the loop made visible

**F6. Side-by-side artefact.** Publish `/rounds/<n>/` with target image | our
render at identical viewport, plus the critic scores under each pair. One URL per
round; the history becomes the design record.

**F7. Build handoff.** `moodfmt.py brief --for=build` emits the contract an agent
reads: brief, chosen direction + anti, targets with prompts, bar, rules, and the
ref each decision may cite. One file, no chat.

**F8. Rules as invariants.** A `[rules]` block ("no pill radius > 8px", "no
caption under 13px") that the critic must check first and report as
`violated`/`held`. cook's rules are the cheapest quality lever we do not have.

## 5. Where image generation belongs — five slots, three guardrails

Slots: **expand** (one ref → a family in the same language), **plate** (the whole
board → one showcase image), **target** (brief + direction → the section as it
should look), **extract** (pull a single element out of a target for the build —
his "extract xyz and regenerate"), **close** (render our build, diff against the
target, feed the diff back as the next round's defect list).

Guardrails, because generated references collapse toward the model's average:

- every lens keeps **at least one non-generated** reference;
- the **anti-reference is always human-picked**;
- `parents=` and `prompt=<sha>` are mandatory, and the licence line of every
  parent propagates to the child.

## 6. What I would build first

F1 + F2 (the file gets a spine), then F3 (generation with parentage). That is
three slices and it makes the editor a place where a workflow *exists*: brief →
refs → direction → generated target → rounds → ship, all readable by both a human
and a model, all in one text file.

Deferred: F6/F7 until there is a second real project using the board, so the
handoff format is derived from two builds instead of guessed from one.
