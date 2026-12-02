# Moodboard — specification v1

A shared visual reference board that a model and a human build together, and that
the model then builds *against*.

Status: **v1 format implemented and validated** (`moodboard/moodfmt.py`), renderer
and integrations specified but not built. Date: 2026-11-29.

---

## 1. The problem this solves

Ask a model for a screen, a layout, a poster, a chart and you get the mode of its
training distribution: SaaS gradient header, three feature cards, rounded 12px
corners, Inter, a soft purple accent. Nothing in the prompt said "generic" — the
model simply had no target other than "plausible".

The failure is not taste, it is **missing reference**. Humans don't design from
nothing either; they collect. The board is where the collecting happens, and its
output is a file small enough to sit next to the feature and specific enough that
"good" stops being negotiable.

Two things must be true for this to work:

1. **A human can add taste in five seconds** — paste an image, drop a file, drag
   it, circle part of it and write "this one, but blue".
2. **A model can read the whole board in under ~600 tokens** and write to it
   without breaking it.

Everything below is in service of those two sentences.

## 2. Scope

| In | Out |
|---|---|
| One visual board per **project** or per **feature** | Task tracking, kanban, notes apps |
| LLM-authored research phase (discovery → picks → notes) | Free-form chat history as context |
| Human paste / drop / drag / circle / annotate | Multiplayer websocket collaboration (v1 = git is the sync layer) |
| Strict small `.mood` file, committed with the feature | Embedding pixels in the file |
| Read-only web view usable in VS Code, harnesses, git previews | Being a general canvas app (that's Obsidian Canvas) |
| Build contract: board → target + bar → critique loop | Replacing the design process |

Attachment: `scope feature projects/home/floorplan` keeps the board next to the
code it governs (`features/<path>/mood.mood` or `docs/mood/<id>.mood`), so a
feature branch carries its own brief.

## 3. Prior art, and what we take from each

| Reference | Take | Reject |
|---|---|---|
| `Leonxlnx/cook` (Cook Loop) | References are the **floor**, not inspiration. Numeric bar per dimension, calibrated against the *user's* estimate because models self-rate too high. Intake asks once. | Its full scope (video, 3D, ship gates) — we only need the visual target |
| JSON Canvas 1.0 (Obsidian) | Node/edge vocabulary, open standard, free viewer ecosystem | Storage format: comma-brace heavy, no region-of-image annotations, no brief |
| PureRef `.pur` | The interaction model: pin, zoom, drag, annotate directly on a crop | Closed binary format, no git story |
| are.na | Curation as a first-class act; channels as taste bundles | Auth-gated API v3 |
| Moodboard MCP servers (various) | "Board as a tool the model calls" | They store boards in a service, not in your repo |

The design decision that follows: **JSON Canvas is an export target, not the
storage format.** See §5.5.

## 4. Division of labour

**Model, in discovery (fully empowered, budgeted):**

- Turn a sentence into a search plan: 3–6 orthogonal *lenses* (composition,
  light, material, type, motion, anti-reference).
- Query reference sources, open candidates, reject on licence or resolution.
- Place each pick, ordinal priority, write a one-clause reason ("keep the
  hatching density, not the flat fill").
- Add at least one **anti-reference** — what this must *not* become. This is the
  highest-leverage line on the board and models skip it unless told.
- Propose `[brief]` fields as constraints, not adjectives.
- Stop at a cap (default 12 refs) and say what it could not find.

**Human, at any moment:**

- Paste (clipboard image/URL), drop (files from Finder), drag to arrange.
- Circle a region and type the sentence only they could write.
- Demote/delete and mark `by=human` — human picks outrank model picks at build
  time (`prio` sorts, `by` breaks ties).
- Edit `[brief]` freehand; it is the part the model is judged against.

**Both:** the board is the meeting point. Chat is where it is discussed; the file
is where it is decided.

## 5. The `.mood` format, v1

### 5.1 Why line-oriented text

- **One entity per line** → every edit is a one-line diff. No merge conflicts from
  re-indenting a JSON tree; two people adding two refs never collide.
- **No punctuation to break.** A model writing JSON drops a brace eventually. A
  model writing `r7 img @80,64 480x320 media/x.svg 1200x800 by=llm "note"` either
  gets it right or fails validation loudly.
- **Grep-able and diff-reviewable** by a human in a PR.
- **Canonical form** so `fmt --check` can gate CI.

### 5.2 Grammar

```text
mood/1 <board-id>                          # line 1, mandatory, version-locked

[meta]                                     # sections in this fixed order
title    Raw text to end of line
scope    feature <path> | project <slug> | board
owner    <handle>
date     YYYY-MM-DD

[brief]                                    # the only section a board must have
<key>   Raw text to end of line            # intent | avoid | palette | type | scale | density
                                           # radius | motion | material | process | tolerance
                                           # budget | do | dont | notes   (closed list)

[work]                                     # optional: what this board is for
direction <text>                           # the chosen direction, one line
target    <text>                           # what it becomes: a surface, a card, a part
bar       <text, ≤ 14 words>               # the test you could fail
rounds    <whole number>                   # how many passes it has taken

[refs]
<id> <kind> @<x>,<y> <w>x<h> <target> [<iw>x<ih>] [key=value ...] ["note"]

[annots]
<id> <ref> box  <x>,<y>,<w>,<h> ["note"]
<id> <ref> path <x>,<y> <x>,<y> ... ["note"]

[groups]
<id> <label> <member,member,...> ["note"]

[links]
<id> <from> -> <to> ["note"]
```

`process`, `tolerance` and `budget` exist because a board is not always a screen:
when the output is a physical object, those three — not the palette — decide
whether it can be built (`docs/hardware.md`). Unknown keys are errors, so a typo
in `tolerance` fails the parse instead of quietly becoming prose.

`[work]` is the spine (the rest of the list in §10): what path was chosen, what
the board becomes, and the test you could fail. It is optional and `fmt` never
invents it, so every board written before this section existed is byte-identical
after a round trip. When it is present, `direction`, `target` and `bar` are
required, `bar` is at most 14 words, and `rounds` is a whole number — a claim of
"rounds 3" is a claim a reviewer can check (`verdict.self`).

Rules the validator enforces:

- First line exactly `mood/1 <id>`, id `[a-z0-9][a-z0-9-]*`.
- Sections appear once, in the order above. Unknown section → error.
- **`[brief]` is the only section a board must have, and it must say what the
  board is for.** `intent <sentence>` or `notes <sentence>` satisfies it;
  `mood/1 x`, a blank line, `[brief]` and `intent …` is a whole valid board at
  exit 0, with no `[meta]` and no refs. Everything else — `[meta]`, `[work]`,
  `[refs]`, `[annots]`, `[groups]`, `[links]` — may be absent. Without that
  sentence the file is refused with the fix in the message: `[brief] must say
  what the board is for: add 'intent <one sentence>' or 'notes <the thinking so
  far>'`.
- A `[meta]`/`[brief]` line is `<key> <raw text to end of line>`, and the keys
  are a closed list: `line 4: unknown [brief] key 'frobnicate' (allowed: intent,
  avoid, palette, …)`. A typo fails the parse instead of becoming prose nobody
  reads.
- **`[work]` is optional, but once it exists it needs `direction`, `target` and
  `bar`, and `bar` is one sentence of 14 words or fewer** — `[work] has no
  target: a board with a spine needs 'target <text>'`, `[work] bar is 15 words —
  a test you can fail in a sentence is 14 or fewer`. `rounds` is optional and
  must be a whole number.
- Ids unique across the whole board; `annots`/`links`/`groups` must reference
  ids that exist. Ids are 1–8 chars, `[a-z0-9]`, first char a letter.
- `refs` kinds: `img` (path), `url` (http), `text` (target `-`, sentence in the
  note), `color` (`#RRGGBB`).
- `img`/`url` may carry intrinsic size `<iw>x<ih>` so a view can reserve space
  before the asset loads and the model can reason about aspect without fetching.
- Coordinates are **board units** (1 unit ≈ 1 px at 100%), `@x,y` with `w x h`.
  `fmt` preserves the order lines have in the file: order is meaningful (it is the
  order a human browses) and stable order keeps `fmt --check` diff-clean.
- Annotation coordinates are **permille of the image**, not pixels:
  `box 180,240,120,180` = 18%/24% in, 12%/18% across. Survives re-export of the
  asset at any resolution, and is what makes "circle this chair, but blue"
  addressable without pixel math.
- **A note is the trailing quoted token, and only the trailing token may be
  quoted.** This is the whole disambiguation rule: `"warm"` is a note, `by=llm` is
  an attribute, and a quoted argument in the middle is an error rather than a
  guess. Notes are `\"`/`\\` escaped, newlines forbidden.
- Attributes are a **closed allowlist** (`tags`, `src`, `prio`, `by`, `hash`,
  `focus`), deliberately not free-form: `prio must be 1..5` and `unknown ref
  attribute 'prioo'` catch a model's typo at the moment it makes it, which a
  permissive format cannot. `by=llm|human`, `prio=1..5`, `tags=a,b` are the ones
  with meaning today; growing the set is a one-line change plus a version note.
- Lines are capped at 2 000 chars; `#` comments are rejected with an explanation
  (a board is data, and a comment is a note that lost its entity).
- **A file saved on another machine is still a board.** A UTF-8 BOM (Notepad,
  Excel, PowerShell) is dropped before the first line is read, CRLF parses the
  same as LF, and non-ASCII text — Swedish `å ä ö`, emoji — is data rather than
  a special case. All three are invisible on screen, so refusing them would be
  refusing something the author cannot see; a test file for each lives in
  `tests/test_real_world_files.py`.

### 5.3 Validation errors are the model's teacher

Errors are `<path>: line <n>: message` with the offending token quoted, e.g.

```text
examples/home-automation.mood: line 29: text refs take '-' as target and the sentence as their note, got 'by=human'
```

This matters more than it looks: the cheapest way to keep a model safe in a
strict format is a validator that says exactly what it expected. (This error was
produced by a real mistake in our own example board — the check earned its keep
on day one.)

### 5.4 Read paths

| Command | Output | Use |
|---|---|---|
| `moodfmt.py validate <file>` | exit 0 / `path:line: error` | CI, pre-commit, model self-check |
| `moodfmt.py fmt [--check]` | canonical file | normalise after edits |
| `moodfmt.py brief <file>` | prose digest, no coordinates | **the context a model builds from** |
| `moodfmt.py json <file>` | JSON Canvas 1.0 | Obsidian, web viewers, other tools |

The brief is the important one. It renders intent/avoid/palette/type/scale/
material plus every ref with its annotations inlined, and drops geometry — a
model writing CSS does not need to know a card sits at x=600.

### 5.5 Measured cost (real numbers, not estimates)

`moodboard/bench.py` on the example board (9 refs, 4 annotations, 3 groups, 3 links):

| Representation | Bytes | ~tokens (chars/4) |
|---|---|---|
| `.mood` on disk | 2 774 | 693 |
| `brief` projection (what the model reads) | 2 303 | 575 |
| full JSON, pretty (same information) | 6 248 | 1 562 |
| full JSON, minified | 4 016 | 1 004 |
| JSON Canvas export | 2 306 | 576 |

Honest reading: **2.3× smaller than information-equivalent JSON**, ~308 B per
reference. The JSON Canvas export is *smaller than the file itself* — because it
is lossy: it folds the brief away and turns annotations into node text. That is
the price of an open standard, and exactly why it is an export and not the store.
Token figures are chars/4 estimates; `tiktoken` is not installed on this machine.

### 5.6 What the file deliberately does not contain

- **No pixels.** `media/rim-light.svg` is a path. Assets live beside the board or
  are URLs; the file stays commit-sized (2.7 KB for a full board).
- **No viewport state.** Scroll position and zoom are UI, not truth.
- **No chat log.** Rationale lives in `[brief]` as decisions, not transcript.
- **No timestamps per entity** in v1. `by` + git history answer "who and when"
  without a mutable field that conflicts on every touch.

## 6. Discovery pipeline (the model's research phase)

Given `"Make a moodboard for an interactive floor plan for home automation"`:

1. **Decompose** into lenses. Example: `plan drawing / architectural engraving`,
   `warm interior light at night`, `material texture (oak, stone)`, `type for
   small labels`, `motion of a room waking up`, `anti: dashboard cards`.
2. **Query** anonymous, licence-clear sources first:
   - are.na v2 — `GET https://api.are.na/v2/search?q=<term>&per=<n>` (channels +
     blocks, no auth; v3 returns 401).
   - Openverse — `GET https://api.openverse.org/v1/images/?q=<term>&page_size=<n>`
     (CC licence, creator, `foreign_landing_url` in the response).
   - A URL the human pasted, fetched once and described.
3. **Filter** — reject: licence unverified for anything beyond private reference;
   below ~800px on the long edge; watermarked; generic stock SaaS art. Keep the
   reject reason in the run log, not the board.
4. **Place and caption.** One line per ref, `by=llm prio=N tags=… "reason"`.
   A reason is a clause about *what to take*, never "nice colours".
5. **Force an anti-reference** (`tags=anti`).
6. **Propose the brief.** Numbers, not moods: `scale 8px rhythm, 10px radius,
   1.5px hairlines`, `density sparse: 60% of the plan is empty floor`.
7. **Stop and report** coverage per lens, including the gap.

Budget: caps on queries and refs (`prio` default 3), and the run must be
resumable — the board is the state file, so a resumed run reads `[refs]` and
never re-adds a duplicate target.

Licensing: private reference is fine; anything **shipped** must carry licence
provenance, so `url` refs to Openverse keep the landing page (not the CDN file)
in the target and `tags=cc-by` where known.

## 7. Annotations: "this one, but blue"

Two selectors, both permille of the image:

- `box` — a rectangle. Covers "circle this card", "crop here", "this gutters".
- `path` — a polyline. Covers circling an irregular thing and drawing an arrow.

The note carries the instruction, the selector carries the address:

```text
a1 r1 box 180,240,120,180 "this one, but blue — keep the rim, cool the light"
```

That pair is the whole collaboration feature. A screenshot plus an arrow plus a
sentence is how humans already talk about design; the format just makes it
machine-addressable.

## 8. UX spec — minimalistic Miro, and nothing else

One page, no chrome. A board surface, a thin tool rail, and the file underneath.

- **Pan** — space-drag, two-finger scroll, middle-drag.
- **Zoom** — pinch / ⌘-scroll, `0` fit, `1` 100%, zoom to selection.
- **Move** — drag a ref; snapping to an 8px grid with a soft guide at alignment.
- **Add** — ⌘V paste (image from clipboard, URL from text), drag-drop files,
  drop from browser (URL), or type a URL into the "add" field.
- **Annotate** — `B` box, `P` path, then type. Rendered as a hand-drawn-ish stroke
  so it reads as a note, not a vector graphic.
- **Note** — `N` for a free text card (ref kind `text`).
- **Delete** — ⌫ on selection; the id becomes free, `fmt` keeps the rest stable.
- **Inspect** — click a ref: the model's reason, the annotations on it, the
  source URL, `prio` control. This is the teaching surface — the human can demote
  a bad model pick in one click.
- **Save** — explicit ⌘S writes the canonical file through the host bridge; the
  view never writes pixels or viewport state.

Deliberately absent: frames, templates, comments threads, presence cursors,
whiteboard pens of six widths, exports to PDF. The board has to feel like a wall,
not like a tool with a toolbar.

Accessibility: keyboard-only add/annotate path, and the brief text is the
accessible representation of the board (a screen reader gets the decisions,
which is honestly what matters).

## 9. Renderer and integrations

**Built:** `moodboard/moodview.py` generates one self-contained HTML file from a
board — `python3 moodboard/moodview.py board.mood -o board.html`. It imports
`moodfmt` (there is exactly one parser), serialises the parsed board into the
page, inlines local images as `data:` URIs so the file travels alone
(`--no-inline` keeps paths), and prints missing assets to stderr instead of
faking them. An image above 4 MiB is not inlined: the card renders as missing and
the renderer says so on stderr, naming the file, its size and the cap. Stdlib
only, no build step, no network. It renders in three modes —
`static`, `interactive`, `edit` — from one markup path, and editing is owned by a
host bridge (`serve.py`) rather than by the renderer; both are specified in
§15. Verified in a real browser against the example board (9 refs, 4 annotations,
3 groups, 3 links; every ref kind drawn, annotation chips and group labels inside
the frame after `fit`).

```sh
python3 moodboard/moodview.py examples/home-automation.mood -o /tmp/board.html
# wrote /tmp/board.html (35973 B): 9 refs, 4 annots, 3 groups, 3 links
```

From that one artifact:

| Host | Integration | Effort |
|---|---|---|
| CLI / chat | `moodfmt.py brief` for the model, `moodview.py` for the human, `::preview{file="board.html"}` to show it inline | **done** |
| Browser / git host | commit `board.html` next to `board.mood`; it opens with no server (media is inlined) | S |
| **VS Code** | Custom editor for `*.mood` (`CustomTextEditorProvider`) → webview hosting the same renderer. Also a *preview* command so a `.mood` opens read-only from the explorer | M |
| LLM harness | `moodfmt.py brief` piped into the system prompt; `validate` as the pre-commit hook; `json` when a harness wants a spatial graph | S |
| Git preview plugin | the committed `board.html`, deep-linked per commit | S |
| **Hermes desktop** | Plugin tab, see below | M |
| Obsidian | `.canvas` export is already produced; round-trip import later | S |

### 9.1 Hermes desktop plugin (researched, route chosen, not yet built)

Verified against a current install — the file paths quoted below live in that
install, not in this repo, so they do not resolve from a clone:

- A desktop plugin is **one ESM file** default-exporting `HermesPlugin`, importing
  `@hermes/plugin-sdk`, no build step; disk mode
  `$HERMES_HOME/desktop-plugins/<id>/plugin.js`, hot-reloaded, appears under
  Capabilities → Plugins. (`website/docs/developer-guide/desktop-plugin-sdk.md`,
  2 600 lines.)
- Capabilities available to us: `host.state.*` (session, turn-busy, cwd, gateway
  socket, model, profile, viewport), `ctx.preview.executeJavaScript` to drive a
  preview pane, `host.request` JSON-RPC, `ctx.rest`/`ctx.socket` against a backend
  mounted at `/api/plugins/<id>` (`plugin_api.py`), `ui.*`.
- `::preview{file="path.html"}` renders an HTML file inline in chat
  (`agent/prompt_builder.py:687–694`), with the app theme injected — so the same
  renderer gives an inline, live board inside a conversation, which is a stronger
  demo than a static screenshot.
- Directive bodies are capped (`ATTRS_MAX_CHARS =
  2048  # Desktop's DIRECTIVE_BODY_MAX`), which is one more reason the board is
  **referenced by path, never inlined in a directive**.

**Two open questions this research did not close**, and they decide the last mile:

1. `prompt_builder.py:694` claims plugins can register additional `::name{...}`
   directives, but no `register_directive` / registry API was found by grep in the
   agent tree. If it exists, `::mood{board="…"}` becomes a first-class chat
   primitive; otherwise we ship `::preview` + a plugin tab.
2. Whether the desktop SDK exposes a **file-viewer / extension / open-with**
   registration so `.mood` opens in its own tab the way `.md` does. Not confirmed.

Both are small, bounded investigations against the installed agent tree
(`plugins/plugin_loader.py` is the next file to read), and neither changes the
format or the renderer.

Three Hermes plugin systems must not be conflated: desktop SDK
(`@hermes/plugin-sdk`), web dashboard (`window.__HERMES_PLUGIN_SDK__` +
`manifest.json`, `hermes dashboard`), and Python CLI/gateway plugins. Only the
backend endpoint `/api/plugins/<id>` is shared across them.

## 10. The build contract (board → work)

Borrowed from Cook, reduced to what a visual board needs:

1. **Pin the brief.** Every build turn starts from `moodfmt.py brief`, not from
   the chat summary. The brief is the cached prefix; the board may grow between
   turns but the brief is re-read.
2. **References are the floor.** "Close to r2's hatching density" is a
   requirement, not a compliment. The model must be able to name which ref each
   decision came from.
3. **Bar per dimension**, stated once with the brief: composition, light, colour,
   materials, type, detail near/far, motion. Calibrated against the human's
   estimate — a model self-rates ~9/10 on work a human calls 6/10, so the human
   says the number and the model has to reach it.
4. **Then ship and screenshot, and compare against the board** — round 2 is where
   the board earns its keep, because that is when "generic" becomes visible.
5. **No silent divergence.** If the build must depart from the board, the model
   edits the board (with a note) instead of quietly building something else.

## 11. Example board

`examples/home-automation.mood` — "Interactive floor plan — home
automation", 2 774 B, 9 refs / 4 annotations / 3 groups / 3 links, canonical
(`fmt --check` passes). It carries one anti-reference (`r6`,
`media/anti-dashboard.svg`, "what it must not become: blue gradient header, five
rounded cards") and one annotation that is the whole feature in one line:
`a1 r1 box 180,240,120,180 "this one, but blue — keep the rim, cool the light"`.

Assets are hand-authored SVGs (`examples/make_media.py`) so the example is
offline and reproducible; `PIL` is not installed here and the format never needs
pixels anyway.

## 12. Test plan

- `tests/test_moodfmt.py` — **32 tests, green** (`python3 -m unittest
  tests.test_moodfmt`); the wider repo suite stays green (261 tests, 21 skipped).
  Covered: round-trip (parse → serialize → parse identical), canonical
  idempotence, one error assertion per validation rule, annotation permille
  bounds, JSON Canvas export shape, brief contains every ref note and no
  coordinates, one-word notes surviving a round trip, size ceiling.
- `tests/test_moodview.py` — **10 tests, green**. The view is a projection, so the
  tests pin what would break silently: every ref/annot/group/link reaches the
  payload with its meaning intact, local media becomes a `data:` URI, a missing
  file is flagged and reported on stderr (never silently blank), `--no-inline`
  keeps relative paths, no `__MOOD_` template marker survives, and a broken board
  exits 2 with `<path>: line <n>: …` and writes no HTML.
- Fixture boards: canonical, non-canonical-but-valid, and a corpus of ~15
  broken ones (one bad line each) to assert messages are actionable.
- Visual check: done by hand in a browser (fit + 44 % zoom) — all four ref kinds,
  annotation chips, group brackets and link wires draw; `fit` leaves chip labels
  clear of the header (it found a real clipping bug, since fixed).
- Still to automate: a headless DOM assertion (every annotation selector maps to
  a visible stroke) — the current checks are payload-level plus manual vision.
- Integration: `::preview` file renders the example board in chat; plugin tab
  opens it from a worktree path.

### Exit codes — one table, every tool

Three tools used to answer "did it pass?" three different ways. This is the
whole contract now; branch on these and nothing else.

| code | meaning | produced by |
|---|---|---|
| 0 | valid, and every gate passed | `check.py`, `moodreview check` |
| 1 | the file is fine but a *formatting* gate said no | `moodfmt fmt --check` (legacy, unchanged) |
| 2 | the file does not parse or does not validate | `check.py`, `moodreview check` |
| 3 | the file parses but a rendering or packaging promise broke | `check.py` |
| 4 | the file parses but the board breaks its profile | `check.py --profile`, `moodreview check` |

## 13. Roadmap

| Step | Deliverable | Why first |
|---|---|---|
| 0 | `moodfmt.py` + example + bench + tests | **done** — format is the risk, prove it early |
| 1 | `moodview.py` read-only renderer (one self-contained HTML) | **done** — the board is visible; `::preview` wiring still to do |
| 2 | Editing: paste/drop/drag/annotate with ⌘S | the collaboration loop |
| 3 | `moodfmt.py find "<brief>"` discovery driver over are.na/Openverse with caps and a run log | the "fully empowered" LLM phase |
| 4 | Hermes desktop plugin tab + `/api/plugins/moodboard` (list boards in cwd, open, save) | first-class in the app |
| 5 | VS Code custom editor | adoption outside Hermes |
| 6 | Close the two SDK unknowns in §9.1 → decide `::mood` directive vs `::preview` | polish |

## 14. Open questions

1. One board per feature, or one project board with `[groups]` per feature? (v1
   allows both via `scope`; default should probably be feature-level with a
   project-level "canon" board linked from each.)
2. Should `[brief]` ever be generated rather than authored? Risk: the model
   writes adjectives it likes and the human stops reading. Default: model
   *proposes*, `by=llm` marks it, human confirms.
3. Do annotations need a `by` field of their own? (Currently inherited from the
   ref; a human note on a model's pick is exactly the case that argues for it.)
4. Asset policy: commit `media/` next to the board, or reference URLs only? Large
   binaries in git are the thing "small as possible" was trying to avoid.
5. Is a markdown-plus-sidecar better for humans (readable brief in the PR) at the
   cost of two files? Untested; v1 bets on one file, `brief` covers the reading
   case.

## 15. The four artifacts, and how each one is held to its promise

The board work split into four things that have different owners and different
failure modes. Keeping them separate is what makes the format adoptable: a
pipeline never needs the editor, and the editor never gets to invent syntax.

| # | Artifact | Lives in | Owner | Contract |
|---|---|---|---|---|
| 1 | **The board** — one `.mood` file plus its `media/` | `examples/` (committed), or any project | the human, then agents | the format is the meaning; everything else is a view |
| 2 | **The format + gate** — parser, serializer, validator, `check.py` | `moodboard/moodfmt.py`, `moodboard/tools/check.py` | pipelines, pre-commit, CI | one writer, stable exit codes, deterministic output |
| 3 | **The read-only renderer** — `--mode static` | `moodboard/moodview.py` | git hosts, chat previews, print, VS Code | zero script, zero network, identical markup to the live board |
| 4 | **The live renderer + edit host** — `--mode interactive`, `--mode edit`, `serve.py`, `editor.js` | same folder | the human at the board | gestures write through JSON to `moodfmt`; the file is never edited by hand in the browser |

### 15.1 What artifact 2 contains, and what it refuses

`check.py` is the pipeline entry point:

```sh
python3 moodboard/tools/check.py board.mood              # human report
python3 moodboard/tools/check.py board.mood --json       # machine report
python3 moodboard/tools/check.py examples/*.mood --strict  # --strict is a no-op: missing media already fails
```

Exit codes, stable on purpose: **0** clean, **2** the file does not parse or
validate, **3** it parses but a promise about the render is broken, **4** it
parses but breaks its profile. Pipelines branch on these. Each check
exists because the failure is silent otherwise:

| Check | It fails when | Why that matters |
|---|---|---|
| `parse` | `moodfmt.load` rejects the file | nothing downstream can be trusted |
| `render` | the renderer raises | a board that cannot be drawn is not a board |
| `text` | a sentence cannot be shown whole in its card, even at the smallest type the renderer will use | the frame clips it: the reader loses the last words and the gate used to say the board was fine |
| `determinism` | two renders differ | a diff in a PR would stop meaning "the board changed" |
| `static` | script/iframe/link/object, or any `href`/`srcset` | the git preview and the app sanitiser strip these |
| `no-network` | `href="http`, `src="http`, `url(http`, `@import` | a board must open on a plane |
| `css` | the stylesheet contains `<` | a sanitiser drops the whole `<style>`, leaving a blank page |
| `inline` | a board's image ref has no picture in the static render — not a `data:` URI, or too large to inline (4 MiB) | the page shows a missing card where the picture was; for a whole release the gate called exactly that `ok` |
| `payload` | not exactly one well-formed `mood-data` block, or refs missing from markup | the editor and any agent read that block |
| `modes` | interactive lacks its camera, or edit lacks its toolbar | a mode that silently degrades is worse than a missing one |
| `a11y` | a toolbar button has no accessible name, or the edit build lacks `prefers-reduced-motion`, `:focus-visible`, the dialog's `inert` + focus trap, or its `aria-live` region | the editor is where people type; a control a screen reader cannot name, or a dialog that does not take focus, is a room with no door |
| `neutral` | the delivered `<style>` contains a colour literal that is not a neutral grey | chrome that carries colour competes with the work it frames |
| `neutral-editor` | the edit build has no `EDIT_CSS`, or the palette inside it is tinted | the editor's stylesheet is injected at runtime, so the static scan cannot see it — and it is the place where people spend their time |
| `annot-words` | an annotation has no words | an annotation without words is invisible to the model |
| `media` | a referenced image file is missing (fatal by default; `--lenient` downgrades it to a warning) | a broken board still opens, but must not ship |
| `media-readable` | a referenced `img` is not an image — an HTML error page, or bytes with no image signature (fatal by default; `--lenient` downgrades it to a warning) | a failed download saves the server's refusal under the name you asked for, and a board that cites a photo it does not carry misleads whoever reads it next |

`--lenient` covers those two checks and nothing else, and it is an opt-out from
failing, never from saying: the sentence still appears, marked `ok` instead of
`FAIL`. `--strict` is accepted for compatibility and changes nothing — a missing
file already fails.

Exit **4** is a profile's verdict, not the board's: a `.moodprofile` is a second
format with its own grammar, its metric vocabulary and its engine, specified in
`docs/profiles.md` — the gate only reports what that engine decides.

A pipeline adopts this by asserting exit 0 and nothing else. It needs no
browser, no node, no network.

### 15.2 What artifact 3 guarantees

`static` renders the complete board as attributes and CSS: every ref, caption,
annotation, group and wire, positioned in percentages of one `#world` box, with
font sizes in container-query units. There is **no** `<script>` element, no
`<link>`, no remote `src`, and local images are inlined as `data:` URIs. That is
what makes it survivable in a git host preview, in the Hermes desktop preview
(which removes `script`/`iframe`/`template` and applies `default-src 'none'`), in
print, and in any text tool that only understands regex.

### 15.3 What artifact 4 adds

`interactive` is static plus a camera: wheel zooms at the cursor, shift+wheel
scrolls sideways, dragging the background pans, space or middle-drag pans, `0`
fits, `1` is 1:1, double-clicking empty canvas fits. `edit` is interactive plus
tools and a write path:

| Gesture | Result |
|---|---|
| drag a card | moves the ref; `x`/`y` recomputed in board units |
| double-click a caption or note | reword it |
| `N`, drag on a reference | draw an annotation box, then type its words |
| `T`, click empty canvas | add a text ref at that point |
| `I`, or drop an image file | upload to `media/`, add an image ref |
| select, `⌫` | delete a ref (with its annotations) or one annotation |
| `⌘S` / save | POST the model to `serve.py`, which serialises and writes |
| export | download the serialised `.mood` without touching the file |

The editor never formats anything. It posts the same JSON shape that
`moodview.build_payload()` emits, `serve.py` runs `moodfmt.from_dict` →
`moodfmt.serialize`, validates first, keeps the previous file as
`<name>.mood.bak`, and writes atomically. Two consequences worth stating: the
browser and a pipeline produce byte-identical files from the same model, and an
invalid model can never overwrite a good board.

The host is loopback-only, single-board, stdlib:

```sh
python3 moodboard/serve.py examples/home-automation.mood --port 0 --open
```

### 15.4 Plugins: what a layer may and may not do

`--plugin SPEC` (repeatable) adds a layer. A plugin is one `render(ctx)` function
returning `Layer(name, css, html, js)`; `ctx` carries the parsed board, the
payload, the board geometry and the mode. Deliberately narrow:

- **css must not contain `<`** — enforced at load, because one such character
  makes a sanitiser drop the entire stylesheet.
- **html must be markup only** — no `script`, no remote `src`/`href`; static mode
  is a promise that the board renders with scripting off.
- **js is optional and never appears in `static`** — anything a plugin needs to
  show must already be in its markup; script may only add measurement or motion.

Two worked examples ship in `moodboard/plugins/`: `palette_strip` (markup and
CSS only, so it survives every host) and `gap_ruler` (measures the gaps between
comparable cards; markup carries the placeholders, script fills in numbers).
