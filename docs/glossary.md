# Glossary

Every word this project uses, defined once, in the sense the tools mean it. If a
term is missing here, it is either obvious or the docs are wrong.

## The artifact

**Board** — one `.mood` file. A grid of references plus a brief. The thing people
review, diff, and build from. Not a "canvas", not a "project".

**Reference (ref)** — one card on the board: an image, a colour, a sentence, or a
URL, with a note. Ids are `r1`, `r2`, … and are stable across edits, so a comment
on `r2` still means `r2` after a rebase.

**Note** — the words attached to a ref. The part a builder can act on. "Warm" is
not a note; "warm paper, a shade deeper, flat — never a wash" is.

**Brief** — the board's `[brief]` section: `intent`, `avoid`, `material`,
`process`, `tolerance`, `budget`, `do`, `dont`, and friends. Fixed keys, one line
each, so a typo fails instead of drifting into prose.

**Kind** — what a ref is: `img`, `url`, `text`, `color`.

**Target** — what a ref points at: a media path, a URL, `#RRGGBB`, or `-` for a
text ref (the words live in the note).

**Digest** — `moodfmt brief`. The geometry-free summary a model reads before
designing: brief lines, the work block if there is one, then one line per ref.
This is the handoff.

**Work (the spine)** — the optional `[work]` section: `direction`, `target`,
`bar`, `rounds`. What the board is *for*, as opposed to what is on it. Absent by
default; `fmt` never invents it.

**Bar** — the test you could fail, at most fourteen words. "She sends it without
editing a word" is a bar; "it should feel premium" is a wish.

## The rules

**Profile** — a `.moodprofile` file: counted constraints, each with a reason. Lives
beside the design, versions with the branch, no service involved.

**Rule** — one line of a profile: `require refs >= 6 "because…"` or
`forbid tag gradient "because…"`. Every rule carries a reason; a rule without one
is a rule nobody will follow.

**Finding** — one rule firing on one board, naming the line that caused it. A
finding is not an opinion; it is a rule the author agreed to and then broke.

**Gate** — a rule that blocks a merge. Same thing as a finding, seen from CI.

**Check** — applying a profile to a board. Exit `0` clean, `2` unparseable,
`4` findings. (`3` is reserved for a broken render; `1` only exists in the old
`moodfmt fmt --check`.)

**Verdict** — `approved` or `changes-requested`. Derived from findings, never
typed by hand.

**Reviewer** — an adapter that *argues*: it returns a `Verdict` with objections a
rule cannot make. Advisory by design — the profile is the gate, the reviewer is
the opinion, and a human overrules it.

**stub@1** — the built-in reviewer: deterministic, no model, no network. Four
objections (an intent with no verb, a brief leaning on taste words, every ref
from the model, two refs saying the same thing), each quoting the text.

## The review

**Review** — one board change, computed once: verdict, findings, what changed,
the rules applied. Serialised as text, JSON, markdown, GitHub payload, or HTML.

**Packet** — the HTML page of a review: both boards side by side, findings
anchored to the diff. The artifact you attach to a pull request or send to
someone who does not have the tooling.

**Inline comment** — a finding posted on the line that caused it
(`review --format github`). The tool never posts it; it hands you the payload.

## Physical work

**CMF** — colour, material, finish. In hardware the palette is a material call:
`#6E6A63` is not "warm grey", it is "warm grey PETG, matte". Write both.

**DFM** — design for manufacture: draft angles, wall thickness, tolerance stack,
how it is actually made. A board with no DFM ref is a wish, not a design.

**Tolerance** — the allowed error, in millimetres, on the dimension that carries
the function. It belongs in the brief and in the note of the ref it governs.

**BOM** — bill of materials, with a cost per unit and a volume. A board without a
budget line cannot be told apart from one that costs ten times too much.

**Render** — a picture of a thing that does not exist yet. Allowed on a board;
never allowed to be the only evidence. Hence `forbid tag render` in a hardware
profile.

## Reading the board

**Card** — what a ref becomes on screen. "Card" is the renderer's word; the file
says ref.

**Board units** — the coordinate space. 1 unit ≈ 1 px at 100% zoom.

**Permille** — annotations are placed in thousandths of the image, so they survive
a re-export at another resolution.

**Static / interactive / edit** — the three render modes. `static` has no
JavaScript and is what git and print previews get.
