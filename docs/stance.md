# The moodboard stance

Moodboard is a **file format and an exit code**, not a tool. The agreement is the
artifact: a board records what a human chose and what a model filled in, and the
gate says whether anything was actually chosen. Everything else — critics, skills,
detectors, plugins — sits outside it, is disposable, and is welcome to change next
month.

This page is the position. It exists so that a new model, tool or ecosystem makes
us write an adapter instead of an argument.

Surveyed 2026-12-01. Numbers below are what those projects said about themselves
on that date, not what we tested.

## Two questions that must never merge

| Question | Askable when | Answerable by | Binding? |
|---|---|---|---|
| Did a human decide anything here? | before any artifact exists | this standard, arithmetic over the text | **yes** — exit code |
| Does the result look like the average? | after something renders | Impeccable, dscheck, stylelint, Figma checks | no — findings |
| What argument does this board lose? | any time | any model, any skill, any colleague | **never** |

Almost every "design slop" tool in the world answers the second question. They are
good at it and getting better every month:

- **Impeccable** (Apache-2.0, v4.8, Paul Bakaus) ships 24 agent commands and a
  deterministic detector: 62 rules, 31 for AI tells and 31 for quality, **no model
  and no API key**, `npx impeccable detect`, `--github` annotations, exit code 2 on
  findings. It runs in Codex, Claude Code, Cursor, Copilot and Gemini CLI.
- **CI token lint** is settled: dscheck fails raw colours and raw lengths, Saer
  fails new raw values against an explicit base, Atlassian's stylelint plugin
  flags deprecated or missing tokens.
- **In-canvas** review exists too: Figma's Check Design compares hard-coded values
  to the design system, DesignLint and FigmaLint audit selections, and the Dev Mode
  MCP server hands the canvas to an agent.

Note what all of them need: **an artifact**. Source, a rendered page, a component,
a selection. They are all downstream of something that already exists.

That is the gap and the whole reason this standard exists. The interesting failures
happen *before* the artifact: a palette of two near-whites, six references with no
demotions, a note that says "make it feel premium", an intent that names no
rejected convention. By the time a detector can see it, it is already built, and
the cheapest place to fix it has passed.

## The stance

**1. The agreement is text, the verdict is arithmetic.** A board is plain markdown.
The gate is comparison and counting. No model participates in the exit code, so no
model release can change a verdict. A board that failed in 2026 fails in 2031.

**2. We do not build a detector.** Detection of rendered slop is a solved, funded,
rapidly improving category with better data than we will ever have. Our job is to
make the board state the thing a detector cannot infer: what the human decided, what
they refused, and what they demoted. When the detector fires later, a good board is
what turns "this looks generated" into "this contradicts line 12".

**3. Vendor names live in `adapters/`.** The format, the gate and the specification
may not contain the name of a company or a product. A model's name belongs in a
lens pack, an adapter, or a changelog row — nowhere a reader of `.mood` can see.
Today's Claude is next year's footnote; the file outlives it.

**4. One boundary, one shape.** Adapters get board text plus taste files in, and
return JSON findings out. That shape is deliberately the least common denominator:

- a **process** works in every agent harness and in every CI system that can run a
  command;
- a **SKILL.md** directory is now a published, vendor-neutral format
  (agentskills.io: `name` + `description` frontmatter, optional `scripts/`,
  `references/`, `assets/`), read by Claude, Codex, Cursor and others — so our skill
  adapter is one file, not a format of our own;
- an **MCP server** reaches Figma, IDEs and desktop agents;
- a **GitHub Action** is twelve lines around the CLI.

If a new ecosystem appears, it needs an adapter. It does not need a new standard.

**5. Nothing model-backed may move an exit code, and unreachable is not approval.**
A lens that did not run reports `unavailable` with the first thing it lacked. That
never reads as a pass, and `--strict-lenses` fails the run rather than letting a
missing critic look like a clean review.

## What this forbids

- A detector, rule engine or aesthetic scoring inside the standard.
- A skill format of our own, or a required skill directory.
- A Figma plugin, a web service, or an account.
- Any gate rule that depends on a model's judgement, a token budget, or a network.
- Teaching the format about any particular vendor, model or tool.

## What this adopts

- Agent Skills as *the* skill format, because it is published, portable and not ours.
- Other people of taste as taste files: an agency's house rules, a critic's
  anti-patterns, Impeccable's tell list, your own two bullets. All optional, all
  dated, all swapped by changing a path.
- The research framing that this standard is built on: homogenisation is a real,
  measured effect, and the mitigation is **productive friction** — a deliberate
  refusal to let the default through (arXiv 2603.13036, "Interrogating Design
  Homogenization in Web Vibe Coding"). A gate that says "nobody decided" is that
  friction, at the earliest possible point.

## What would tell us the stance is wrong

We are not defending a position, we are keeping one honest. Any of these would be a
signal to revisit, and would be recorded here with a date rather than absorbed
quietly:

- A vendor ships a standard for **intent artifacts** — a checkable record of human
  decisions before code. Then this format should adopt theirs or justify not doing so.
- Agent Skills grows typed, checkable output (not just prose), making a skill able to
  move an exit code safely. That would shrink rule 5, not violate it.
- A detector learns to infer human authorship from a rendered page reliably. Even
  then the board's job is unchanged: the human's own words about what they refused.

The test for every future addition: **would this still be true if the model that
reads it were replaced tomorrow?** If yes, it belongs. If no, it is an adapter.

## Next, in order

1. `adapters/skill/` — one SKILL.md that teaches any agent to read a board, run the
   gate, and stop. No CLI flags to memorise, no vendor named.
2. `adapters/github/` — an action that runs the gate on changed boards and comments
   the failing line. Deterministic, no network, no secrets.
3. `adapters/mcp/` — board and gate as two tools, so a Figma-side or desktop agent can
   ask "did a human decide this?" without shelling out.
4. Wire one downstream detector to one board: board passes the gate, page renders,
   Impeccable's detector fires, and the board's refusals are what explain the hit.

Four items, all outside the standard. The standard does not change again because of
any of them — which is the point of writing this down.
