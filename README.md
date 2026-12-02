# moodboard

A `.mood` board is a small text file a human and an agent both read: references,
the brief they serve, and the human's annotations on them. This folder holds the
five artifacts that make it usable — deliberately separate, because they have
different owners.

| Artifact | Files | Use it for |
|---|---|---|
| **The board** | `examples/home-automation.mood`, `examples/media/` | what you commit, review and build against |
| **Format + gate** | `moodfmt.py`, `moodboard/tools/check.py` | pipelines, pre-commit, CI — no browser needed |
| **Profiles + review** | `moodprofile.py`, `moodreview.py` | the rules a board is judged by, and the review of a change |
| **Read-only renderer** | `moodview.py` (default `interactive`) | handing a board to a person: pinch, wheel, pan |
| **Scriptless renderer** | `moodview.py --mode static` | git previews, chat previews, print, VS Code (no gestures) |
| **Live + edit renderer** | `moodview.py --mode interactive\|edit`, `serve.py`, `editor.js` | sitting at the board yourself |

## The commands

```sh
# 1. make a board — a board is one text file, so this is the whole setup
python3 moodboard/moodfmt.py new my-board --title "My board" --scope "feature" --out board.mood

# 2. gate a shipped board — exit 0 clean, 2 unparseable,
#    3 a render promise broke, 4 it breaks its profile
python3 moodboard/tools/check.py examples/home-automation.mood
python3 moodboard/tools/check.py examples/home-automation.mood --json --strict

# 2b. the same verdict against rules you wrote down, with the finding quoted
#     the rule file is a second format: docs/profiles.md has its grammar
python3 moodboard/moodreview.py check examples/home-automation.mood --profile examples/studio.moodprofile

# 3a. the view you hand to someone: pinch and wheel zoom, two-finger pan
python3 moodboard/moodview.py examples/home-automation.mood -o board.html

# 3b. scriptless, networkless, images inlined — for git, chat and print previews
python3 moodboard/moodview.py examples/home-automation.mood -o board.html --mode static

# 3c. edit it in the browser, writing back to the file through the host
python3 moodboard/serve.py board.mood --open

# add layers
python3 moodboard/moodview.py examples/home-automation.mood -o board.html --plugin moodboard.plugins.palette_strip
```

Five minutes, verified end to end, with the writing of a profile and a review:
[`docs/quickstart.md`](docs/quickstart.md). If your agent was pointed at this
repository and asked to evaluate it, [`AGENTS.md`](AGENTS.md) is the list of
checks it should run and the verdicts to compare.

## What the tooling contains, and how it is validated

`moodboard/tools/check.py` renders all three modes and then checks the promises the hosts
rely on: determinism, no script or remote fetch in static mode, a stylesheet
free of `<`, inlined images, one well-formed `mood-data` payload whose refs match
the markup, a live mode that actually carries the gesture layer and
`touch-action: none`, **chrome that is grey-only** (every colour literal in the
delivered stylesheet — `#hex`, `rgb()`/`rgba()`, `hsl()`/`hsla()` and named
colours alike — has r == g == b, so nothing tinted competes with the board),
and every annotation carrying words.
`tests/test_moodboard_tooling.py` covers the gate, the plugin contract, and the
edit host end to end — including that an invalid model is rejected with the file
untouched.

Run the suite from the repository root with the discovery command
`python3 -m unittest discover -s tests -t .`. The editor test drives a real
browser and takes about six minutes; everything else is under a minute. No
setup, no network, no API key.

The editor never writes `.mood` text. It posts a model, and `serve.py` runs
`moodfmt.from_dict` → `moodfmt.serialize` → `moodfmt.parse` before it writes:
`from_dict` checks the payload's shape, but only the parser knows what the *file*
may contain (line length, allowed keys, target characters). An edit that
serialises to text the parser would reject is refused with a 422 naming the
offending line, and the file keeps its previous contents — a save can never
leave behind a board the server then refuses to open.

Two authors share one board, so a save is a handshake rather than a write:
`GET /stat` reports the file's content hash, the page posts that hash back as
`base`, and `POST /save` answers **409** if the file changed underneath it. A
board deleted since the page loaded it is a change like any other: the save is
refused rather than allowed to recreate the file behind the other author's
back. Only a page that never sent a `base` may create a missing board.
The page then asks a human to choose — reload the other author's version, or
overwrite it — and only an explicit "keep mine" sends `force: true`. A write
that arrives from another site's page is refused outright (403): a `text/plain`
form post needs no preflight, so origin is checked, not assumed. Uploads land in
`media/` beside the board and return both a portable `path` (what goes in the
file) and a data URI (only so the card can paint before the next render); the
base64 never enters the `.mood` or the undo history.

A write that fails says what stopped it (permission denied, disk full, the
folder is gone) and answers 500 without echoing an absolute path; the board is
untouched and no `.bak` is left, because the backup is written only after the
new bytes have landed. `python3 moodfmt.py fmt board.mood` holds itself to the
same standard: it rewrites only when `parse(serialize(board))` still says the
same thing the file said and re-serialising the text is byte-identical, it
prints a one-line refusal and exits non-zero instead of writing when that is
not true, and it keeps the previous version as `board.mood.bak`.

## When both authors wrote

Neither side has to lose. `POST /merge` takes the board text the page loaded
(`base`, carried in the page so the ancestor is what the human actually saw),
the page's model, and answers with a merged board plus a story: what came from
disk, what came from the page, and every **clash** — one field both authors
changed — named by `"<where>|<field>"` such as `ref r2|y`.

Mine wins by default, but nothing is decided behind the human's back:

- `dry: true` answers what *would* happen and writes nothing, so the editor can
  ask first. The page shows one row per clash with both values and the default
  preselected; **Apply merge** sends the answers, **Cancel** (or escape) leaves
  the file untouched. When the answers leave nothing to write, the page still
  reloads: it may be displaying a value the merge just overruled, and the file
  is the truth.
- `prefer` settles individual clashes: `"ref r2|y"` takes the other author's
  value, `"!ref r2|y"` keeps mine where the default would have yielded (a
  delete against their edit). A settled clash is still reported — under
  `settled`, not `conflicts` — so `conflicts` empty means "nothing left for a
  human to decide", never "nothing happened".
- A ref deleted on one side cannot leave orphan annotations, links or group
  members: the merge prunes them and says which annotation it dropped.

The browser still never learns the format: it posts a model and receives a
board, and `moodmerge` decides. Every clash is recoverable from the `.bak` the
write leaves behind — written after the merge lands, so a failed write leaves
none.

## Plugins

A plugin is `render(ctx) -> Layer(name, css, html, js)`. CSS may not contain
`<`, HTML may not contain a script or a remote URL, and `js` never reaches
`static` mode. See `plugins/palette_strip.py` (markup only) and
`plugins/gap_ruler.py` (markup plus measurement).

## The whole thing in one file

`bench.py` measures the format's cost against the alternative (a JSON board) on
the real example — bytes, tokens, and what an agent actually has to read.

## Interaction contract

Chrome is grey, always: a board is a wall of images, and a tinted surround shifts
what those images look like next to each other. Colour comes only from the
content — the references, the palette strip, the type specimens.

Navigation follows what people already do in Figma and on a tablet: two fingers
or a wheel scroll pan, pinch (or ctrl+wheel, or ⌘+wheel) zooms, a mouse wheel
notch zooms, double-tap zooms and double-tap again returns. A resize re-frames a
camera you have not touched and only nudges one you have, so the board can never
end up out of reach.

Everything the editor does is reported: the status line sits above the dock and
says what happened ("saved · 2774 bytes", "file changed on disk — ⌘S will ask
before overwriting", "a colour is #RRGGBB"), never behind an invisible element.
A failed save shows the server's own sentence, not a status code. The dock, the
keyboard and `window.__mood.run()` are the same twenty-plus commands, so a
shortcut cannot exist without a button and an API call cannot drift from either.

Arranging a board is not a drag one card at a time. Select two or more
references and the inspector becomes the selection's own box — x, y, w and h
move and scale the group as one object — with align (six edges and centres),
distribute (equal gaps, three cards or more) and z-order (front, forward,
backward, back) under it. Each verb takes exactly one snapshot, so "align nine
cards" is one undo. Geometry stays integral: the format stores whole board
units, and a model holding 41.6 against a file reading 42 would leave the page
permanently dirty, so every value that reaches the model is rounded once on the
way in.


Adding is a paste: ⌘V / ctrl+V with an image, or a raster file dropped on the
stage. Annotations are drawn where the meaning is — drag a box across any part of
a reference, including from the gutter beside it, and type the words. Moving
cards is deliberately the last tool, not the first.
