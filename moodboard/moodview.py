#!/usr/bin/env python3
"""Emit a single self-contained HTML view of a ``.mood`` board.

The board is parsed by :mod:`moodfmt` — this module never re-implements the
format. Every element is laid out **here, in Python**, into static markup, so
the page reads correctly with JavaScript switched off. That is not a nicety: the
Hermes desktop app reaching an agent over a gateway previews HTML through a
sanitiser, and in that "remote" mode it removes ``script``, ``iframe`` and
``template``, strips ``href``/``target``/``action`` attributes, and applies a
``default-src 'none'`` policy that allows only ``data:`` images, media and fonts
plus inline styles. A viewer that draws itself with JS therefore shows an empty
board. Three consequences are load-bearing:

* all geometry is emitted as static markup with inline ``style`` attributes;
* the stylesheet must contain no ``<`` character — a sanitiser drops the whole
  ``style`` element if it finds one (a CSS comment mentioning a tag name did
  exactly that), so :func:`render` refuses to emit such a sheet;
* images are inlined as ``data:`` URIs and never lazy-loaded, because a preview
  frame with no height would never trigger a lazy fetch.

The optional script only adds zoom, pan and keys — the app never runs it.
``moodboard/tools/sanitize_like_app.js`` replays that sanitiser so the shipped
markup can be tested against it.

    python3 moodboard/moodview.py examples/home-automation.mood
    python3 moodboard/moodview.py board.mood -o /tmp/board.html --no-inline

Layout: one ``#world`` box of the board's aspect ratio, children positioned in
percentages of it, so it fits any container with no JS. Font sizes use container
query units, so type scales with the board instead of pinning to pixels.

Stdlib only. Read-only: the view never writes a board. Editing belongs to a host
bridge that owns the file (see docs/spec.md §8–9).
"""

from __future__ import annotations

import argparse
import base64
import importlib
import json
import mimetypes
import re
import sys
from pathlib import Path
from typing import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

import moodfmt  # noqa: E402

DATA_MARKER = "__MOOD_DATA__"
EXTRA_MARKER = "__MOOD_EXTRA__"
_EDITOR_PATH = Path(__file__).resolve().with_name("editor.js")

_IMAGE_SUFFIXES = {".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}

# Padding around the artboard, in board units, so chips and group labels are
# never clipped at the edge of the box.
_PAD_X = 26
_PAD_TOP = 30
_PAD_BOTTOM = 46


# A ceiling on what one page may carry, so a 40 MB post-production master does
# not turn every render into a slow copy. It is deliberately smaller than most
# photographs: when a file crosses it the picture is absent from the page, and
# a page whose only photograph is a grey card is not a page — so the cap is
# named in the payload, on stderr, and in the `inline` gate check rather than
# applied in silence (a conspiracy of silence is how a 7.7 MB photo rendered as
# "missing" while every check reported ok).
_INLINE_CAP = 4 * 1024 * 1024


def _data_uri(path: Path) -> str | None:
    """The file as a ``data:`` URI, or None — callers must say why (see `_why_no_picture`)."""
    if not path.is_file():
        return None
    if path.stat().st_size > _INLINE_CAP:
        return None
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if mime == "image/svg+xml":
        # SVG is text: percent-encoding keeps it readable in devtools.
        from urllib.parse import quote

        text = path.read_text(encoding="utf-8", errors="replace")
        return "data:image/svg+xml;charset=utf-8," + quote(text, safe="")
    blob = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{blob}"


def _why_no_picture(path: Path) -> str:
    """Why a file produced no ``data:`` URI — said out loud, never assumed."""
    if not path.is_file():
        return "the file is not on disk"
    size = path.stat().st_size
    if size > _INLINE_CAP:
        return (
            f"{size / (1024 * 1024):.1f} MiB is above the "
            f"{_INLINE_CAP // (1024 * 1024)} MiB inline cap"
        )
    return "the bytes could not be read as an image"


def build_payload(board: moodfmt.Board, board_path: Path | str, inline: bool) -> dict:
    """The board as data: what the markup carries, and what a host may re-use."""
    palette = [c for c in board.brief.get("palette", "").split() if c.startswith("#")]
    # Callers reach for a str as often as a Path; normalise once, here, rather
    # than letting `.parent` raise AttributeError three frames down.
    board_path = Path(board_path)
    base = board_path.parent
    refs = []
    for ref in board.refs:
        src = ref.target
        resolved = src
        missing = False
        why = None
        if ref.kind == "img" and not src.startswith(("http://", "https://", "data:")):
            disk = (base / src).resolve()
            if inline:
                uri = _data_uri(disk)
                if uri:
                    resolved = uri
                else:
                    missing = True
                    why = _why_no_picture(disk)
            else:
                # Relative path from the board file, so the HTML can sit beside it.
                resolved = str(Path("media") / disk.name) if disk.exists() else src
        refs.append(
            {
                "id": ref.id,
                "kind": ref.kind,
                "x": ref.x,
                "y": ref.y,
                "w": ref.w,
                "h": ref.h,
                "src": resolved,
                "raw": src,
                "missing": missing,
                "why": why,
                "note": ref.note,
                "by": ref.by,
                "prio": ref.prio,
                "tags": ref.tags,
                "size": list(ref.intrinsic) if ref.intrinsic else None,
            }
        )
    return {
        "id": board.id,
        "meta": dict(board.meta),
        "brief": dict(board.brief),
        "refs": refs,
        "annots": [
            {
                "id": a.id,
                "ref": a.ref,
                "box": list(a.box) if a.box else None,
                "path": [list(p) for p in a.path],
                "note": a.note,
            }
            for a in board.annots
        ],
        "groups": [
            {"id": g.id, "label": g.label, "members": g.members, "note": g.note}
            for g in board.groups
        ],
        "links": [
            {"id": l.id, "from": l.src, "to": l.dst, "note": l.note} for l in board.links
        ],
        "palette": palette,
        "briefText": moodfmt.brief(board),
        # the ancestor for a field-level merge: see _board_text
        "text": _board_text(board_path),
    }


def _board_text(board_path: Path) -> str:
    """The exact text this page was rendered from.

    The editor merges field by field, which needs the common ancestor: the text
    as it was when the page loaded, not whatever is on disk by the time someone
    saves. Reading `./raw` at merge time silently makes the merge's base keep up
    with the other author, so their edits would look like they were always
    there. Carrying the text in the page is the only way to know what I saw.
    """
    try:
        return board_path.read_text(encoding="utf-8")
    except OSError:
        return ""

# --- geometry -------------------------------------------------------------


def page(payload: dict) -> tuple[float, float, float, float] | None:
    """An explicit page from ``[meta] size WxH``, or None.

    A board with no refs used to fall back to a 1200x800 sheet, so the paper
    changed size and position under the cursor the moment the first plate
    landed, by a different amount at every window width. Pinning the page in
    the board itself keeps the sheet still across that transition.
    """
    raw = str((payload.get("meta") or {}).get("size") or "").strip()
    m = re.match(r"(\d{1,5})x(\d{1,5})\Z", raw)
    if not m:
        return None
    w, h = float(m.group(1)), float(m.group(2))
    if w < 120 or h < 120:
        return None
    return (0.0, 0.0, w, h)


def bounds(payload: dict) -> tuple[float, float, float, float]:
    """Artboard in board coordinates, padded for captions, chips and labels."""
    sheet = page(payload)
    refs = payload["refs"]
    if not refs:
        return sheet or (0, 0, 1200, 800)
    x1 = min(r["x"] for r in refs) - _PAD_X
    y1 = min(r["y"] for r in refs) - _PAD_TOP
    x2 = max(r["x"] + r["w"] for r in refs) + _PAD_X
    y2 = max(r["y"] + r["h"] for r in refs) + _PAD_BOTTOM
    if sheet:  # a pinned page never clips what was drawn on it
        x1, y1 = min(x1, sheet[0]), min(y1, sheet[1])
        x2, y2 = max(x2, sheet[2]), max(y2, sheet[3])
    return (x1, y1, x2, y2)


class _Geom:
    """Board units → percentages of the artboard."""

    def __init__(self, box: tuple[float, float, float, float]) -> None:
        self.x1, self.y1, self.x2, self.y2 = box
        self.w = max(1.0, self.x2 - self.x1)
        self.h = max(1.0, self.y2 - self.y1)

    def box(self, x: float, y: float, w: float, h: float) -> str:
        return (
            f"left:{self.p(x)}%;top:{self.q(y)}%;"
            f"width:{w / self.w * 100:.4f}%;height:{h / self.h * 100:.4f}%"
        )

    def p(self, x: float) -> str:
        return f"{(x - self.x1) / self.w * 100:.4f}"

    def q(self, y: float) -> str:
        return f"{(y - self.y1) / self.h * 100:.4f}"


# --- the size of a sentence ------------------------------------------------

# A text card's sentence is set in artboard units, not card units: 2.4% of the
# artboard width. That is the right size for the board — every quote reads at
# the same weight no matter how big its box is — but it is the wrong size for a
# small box, and a sentence that does not fit the box it is drawn in is clipped
# by the frame, losing its last words while the gate says the board is fine.
# Rather than change the look of every card, the renderer keeps the sentence
# whole by shrinking only the ones that would not fit, and tells the gate when
# even the floor cannot hold the words.
_TEXT_SCALE = 0.024      # fraction of the artboard width — the 2.4cqw above
_TEXT_FLOOR_RATIO = 0.5  # a card may halve its type, not quarter it
_TEXT_CHAR_EM = 0.57     # measured mean advance of the sans at 620, -0.02em
_TEXT_LEADING = 1.22
# The signature sits under the sentence at .55em with a .62em margin (see the
# .by rule), both relative to the sentence it belongs to — so it costs 1.17em of
# whatever size the sentence ends up at, at every sheet width.
_TEXT_BY_EM = 1.17


def _wrap_lines(text: str, width_units: float, size_units: float) -> int:
    """Lines the sentence takes in a box this wide, at this type size.

    Word wrapping, not character counts: a line breaks at a space, so the
    measure is how many words fit, which is what a browser will do.
    """
    per_line = max(1, int(width_units / (size_units * _TEXT_CHAR_EM)))
    lines, used = 1, 0
    for word in text.split():
        need = len(word) + (1 if used else 0)
        if used + need <= per_line:
            used += need
        else:
            lines += 1
            used = len(word)
    return lines


def text_fit(
    text: str, w_units: float, h_units: float, art_w: float, has_by: bool = False
) -> tuple[float | None, bool]:
    """The type size, as a percentage of the artboard width, that keeps the
    whole sentence inside its box. ``None`` means the default size already fits
    and the markup is left exactly as it was.

    Returns ``(percent, hopeless)``: ``hopeless`` is true when even the floor
    cannot hold the sentence, so the author has to shorten the words or draw a
    bigger card — the renderer will not silently eat a clause.
    """
    text = text.strip()
    if not text:
        return None, False
    # 2.4cqw resolves against #world (container-type: inline-size), so in board
    # units the default is simply 2.4% of the artboard width at every sheet
    # size. The 11px/34px ends of the clamp only bite on a sheet narrower than
    # ~460 or wider than ~1400 screen px, which is not the case we are fitting.
    base = _TEXT_SCALE * art_w
    floor = base * _TEXT_FLOOR_RATIO

    def height(size: float) -> float:
        by = _TEXT_BY_EM * size if has_by else 0.0
        return _wrap_lines(text, w_units, size) * size * _TEXT_LEADING + by

    if height(base) <= h_units:
        return None, False
    size = base - 0.5
    while size > floor:
        if height(size) <= h_units:
            return size / art_w * 100.0, False
        size -= 0.5
    return None, True


# --- markup ---------------------------------------------------------------

_CSS = """
  /* Chrome is deliberately colourless: every value here has zero chroma, so a
     board is judged against the work and never against the interface. Saturation
     belongs in the artefacts. Light is the default because reference imagery is
     usually judged on paper, not on black. */
  :root {
    --bg: #e9e9e9; --paper: #f4f4f4; --ink: #171717; --dim: #5f5f5f;
    --line: #d6d6d6; --card: #fbfbfb;
    --hi: #171717; --accent: var(--hi);
    --grid-dot: #00000014; --chip: #ffffffdd; --chip-solid: #ffffff;
    --bg-fade: #e9e9e9f2; --shade: #00000012;
    /* The modal scrim belongs to the theme: a fixed white veil turned the
       dark board into a white screen (1,440/1,440 sampled pixels above 200
       luminance over a #101010 page). Equal channels keep it achromatic. */
    --veil: #fffffff9;
    --sans: "Inter Tight", Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --mono: ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  html[data-theme="dark"] {
    --bg: #101010; --paper: #1b1b1b; --ink: #ededed; --dim: #8a8a8a;
    --line: #2b2b2b; --card: #232323;
    --hi: #ededed; --accent: var(--hi);
    --grid-dot: #ffffff12; --chip: #1c1c1cee; --chip-solid: #1c1c1c;
    --bg-fade: #101010f2; --shade: #00000055;
    --veil: #0d0d0df9;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; overflow: hidden; background: var(--bg); color: var(--ink); font-family: var(--sans); }

  /* The artboard fits the container by CSS alone: fixed aspect ratio, width
     capped by both axes. No script is needed to see the whole board. */
  #stage {
    position: absolute; inset: 0; display: grid; place-items: center;
    touch-action: none; overscroll-behavior: none;
    padding: 62px clamp(10px, 3vmin, 40px) clamp(10px, 3vmin, 34px);
    overflow: hidden;
  }
  #world {
    position: relative; width: min(100%, calc((100vh - 130px) * var(--aspect)));
    background: var(--paper);
    /* Paper on desk is a 1.06:1 step (rgb 244 on 233) with no border, so at 800
       the sheet's left edge could not be seen at all. One hairline, scaled by
       --k so it stays 1 *screen* px at every zoom, defines the edge without
       turning the sheet into a card. */
    outline: calc(1px * var(--k, 1)) solid rgb(0 0 0 / 14%);
    container-type: inline-size;
    transform-origin: 0 0;
  }
  /* Caption strip: captions hang below the last row's frame, so the sheet itself
     extends far enough to hold them. Without it the last row's second line sat
     20.8px below the paper, on the grey surround, cut by the sheet's edge.
     The strip lives inside #world, which the fit scales by 1/--k, so its
     height has to be multiplied by --k to stay 46 screen px (dividing was the
     wrong direction: at 800 it rendered 14.2px and the last row's note hung
     23.6px past the paper onto the desk). Same rule as the annotation strokes. */
  #world::after {
    /* The strip is part of the sheet, so the sheet's edge has to travel with
       it: the outline is drawn on #world's box, which ends where the art does,
       and a hairline 46px above the strip's own bottom edge read as the sheet
       ending and the last caption hanging off it in the margin. The strip now
       starts 1px above the box's bottom edge (painting over that hairline —
       descendants paint after their parent's outline) and carries the three
       missing sides itself, so one rectangle encloses art and captions. */
    /* The strip's edge is an outline on the same box edges as #world's, so
       Chrome snaps both to the same device column and the silhouette is one
       rectangle: art hairline and apron hairline render at 210/209 rather than
       the 210/224 step a border produced (a border is antialiased across two
       columns, an outline is snapped to one). */
    content: ""; position: absolute; left: 0; right: 0;
    top: calc(100% - 1px * var(--k, 1));
    /* 47 covered the plates' last row but not the taller text card that shares
       it: its note ran 3px past the strip. One number owns this: CAPTION_BAND
       in the script, which reserves the same height in the fit and lets a
       second line through only while it still lands here. */
    height: calc(56px * var(--k, 1));
    box-sizing: border-box;
    background: var(--paper);
    /* Outline, not border: Chrome snaps outlines to the device grid and
       antialiases borders, so a border here rendered at 224 right next to the
       sheet's own 210 hairline — a 6% step exactly where the art ends (pixel
       column x=183, 800x513: 210 at y=386, 224 at y=415). Same mechanism, same
       snapped column, one continuous edge. The outline's top side is clipped
       away because it would draw a line across the sheet one pixel above the
       seam; the box's own background starts at that clip, so the two papers
       meet without a gap. */
    outline: calc(1px * var(--k, 1)) solid rgb(0 0 0 / 14%);
    clip-path: polygon(-6px 0, calc(100% + 6px) 0, calc(100% + 6px) calc(100% + 6px), -6px calc(100% + 6px));
    border-radius: 0 0 2px 2px;
  }
  /* With no cards there is nothing for the apron to hold: it is blank paper
     under a welcome block, and it pushed that block 34.8px above the sheet's
     optical centre (paper 64..440, block centre 217.2 against 252). */
  body:not(:has(.ref)) #world::after { display: none; }
  .grid {
    position: absolute; inset: 0; pointer-events: none;
    background-image: radial-gradient(circle, var(--grid-dot) 1px, transparent 1px);
    background-size: 32px 32px;
  }

  .ref { position: absolute; z-index: 1; }
  /* A card is a tab stop in the read-only board: the note is the content, and
     a hover-only reveal left every keyboard user with the clipped line. The
     ring is suppressed for pointer focus and shown for keyboard focus. */
  .ref:focus { outline: none; }
  .ref:focus-visible {
    outline: calc(2px * var(--k, 1)) solid var(--ink);
    outline-offset: calc(3px * var(--k, 1));
    border-radius: 12px;
  }
  .ref .frame {
    position: relative; width: 100%; height: 100%; overflow: hidden;
    border-radius: 10px; background: var(--card); border: 1px solid var(--line);
  }
  .ref img { width: 100%; height: 100%; object-fit: contain; display: block;
    background: var(--card); -webkit-user-drag: none; user-select: none; }
  /* A card that was just pasted or dropped gets a short grey outline so the
     person can see where it landed without the board flashing a colour. */
  .ref.fresh .frame {
    box-shadow: 0 0 0 2px var(--ink), 0 18px 40px -18px #00000066;
    transition: box-shadow .25s ease;
  }
  .ref.missing .frame {
    display: grid; place-items: center; color: var(--dim); padding: 10px; text-align: center;
    font: 500 clamp(8px, 0.9cqw, 12px)/1.4 var(--mono); word-break: break-all;
  }
  .ref.k-text .frame {
    background: transparent; border: 0; display: flex; align-items: center;
    font-size: clamp(11px, 2.4cqw, 34px); line-height: 1.22;
    letter-spacing: -.02em; font-weight: 620;
  }
  /* The signature is a credit line, not the last words of the sentence: an
     inline span made "not a widget you dismiss" run straight into "human". */
  .ref.k-text .q { display: block; }
  .ref.k-text .by {
    display: block; margin-top: .62em; text-align: left;
    font: 500 .55em/1 var(--mono);
    text-transform: uppercase; letter-spacing: .14em; opacity: .45;
  }
  .ref.k-color .frame {
    /* the colour rides on .ref's inline style; the frame paints the card, so it
       has to inherit it or a swatch renders as a blank white card */
    background: inherit; border-color: transparent;
  }
  .ref.k-color { container-type: inline-size; }
  .ref.k-color .hex {
    position: absolute; left: 7%; bottom: 6%;
    font: 500 clamp(9px, 3.4cqw, 16px)/1 var(--mono);
    letter-spacing: .06em; text-transform: uppercase;
    color: #fff;
  }
  /* whichever ink wins on contrast, decided at build time — difference blending
     through a mid-tone eats half the glyphs. Plain black and white, because the
     chrome contract is "no tinted literals": the swatch supplies the colour. */
  .ref.k-color .hex.on-ink { color: #000; }
  /* A URL reference is a page, not a picture. Painted as an empty frame it
     reads as an image that failed to load; given its own type it reads as a
     card someone chose. Type scales with the card, not the board. */
  .ref.k-url { container-type: inline-size; }
  .ref.k-url .frame { padding: 8% 7%; display: grid; grid-template-rows: auto 1fr auto; }
  .ref.k-url .lk {
    font: 500 clamp(7px, 1.9cqw, 11px)/1 var(--mono); letter-spacing: .16em;
    text-transform: uppercase; color: var(--dim);
  }
  .ref.k-url .host {
    font: 600 clamp(12px, 5.4cqw, 34px)/1.02 var(--sans); letter-spacing: -.02em;
    align-self: center; word-break: break-word; text-wrap: balance;
  }
  .ref.k-url .host em {
    display: block; font: 400 clamp(8px, 2.2cqw, 12px)/1.45 var(--mono);
    font-style: normal; color: var(--dim); letter-spacing: .02em; margin-top: .55em;
  }
  .ref.k-url .note {
    font: 400 clamp(9px, 2.45cqw, 13px)/1.5 var(--sans); color: var(--ink);
    border-top: 1px solid var(--line); padding-top: .7em; max-width: 46ch;
  }
  .ref.k-url .go {
    position: absolute; right: 6%; bottom: 6%;
    font: 500 clamp(7px, 1.9cqw, 11px)/1 var(--mono); color: var(--dim);
  }

  /* Captions are read at any zoom, so they are sized in *screen* pixels:
     --k is 1/camera-scale (set by both cameras), which cancels the world
     transform. At 36% the board used to go mute (display:none); now the words
     stay 11.5 px. */
  .cap {
    position: absolute; left: 0; right: 0;
    /* 1.30, not 1.38: at 800 the resting line was 15.50px tall in a 23.67px
       gutter anchored 6px below its plate, so its box ended 0.07px above the
       next row's artwork and the name read as a label glued to the picture
       below. 5px + 1.30 leaves 3.7px of air under every resting caption. */
    font: 500 calc(12.5px * var(--k, 1))/1.3 var(--sans); color: var(--dim);
    /* one line, always: a caption that grows to two lines changes the height of
       the card it belongs to and knocks the grid out of rhythm. The sentence
       ends in an ellipsis and comes back whole on hover or focus. The paper
       background keeps a group frame from being drawn through the words. */
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    background: var(--paper);
  }
  .ref:hover .cap, .ref:focus-within .cap {
    /* The whole note, at whatever height this note actually needs. A fixed
       three-line clamp dropped the end of every long sentence at 800, where a
       420x320 card is 129 px wide and its note runs to four lines; the row
       gutter there is 19 px, so a downward reveal always lands on the row
       below. fitCaptions() writes --capopen from the node's own wrap count, so
       the clamp matches the sentence instead of a guess. */
    display: -webkit-box; -webkit-box-orient: vertical;
    -webkit-line-clamp: var(--capopen, 4); line-clamp: var(--capopen, 4);
    white-space: normal; overflow: hidden;
    /* Upward by exactly the lines it adds, so the ticket's bottom edge stays
       where the resting line was: the reveal opens inside its own card and
       never covers a neighbour. An auto top plus a bottom offset collapsed
       the clamp in Chrome, so the static position remains the anchor. */
    margin-top: calc(-1lh * var(--caplift, calc(var(--capopen, 4) - 1)));
    background: var(--paper); z-index: 6;
    /* The 4px paper ring separates the ticket from whatever it lands on; the
       drop shadow underneath says which surface is on top. Without it, an
       opaque caption sitting over the artwork below read as one merged block
       rather than a sheet laid on the picture. */
    box-shadow: 0 0 0 4px var(--paper), 0 8px 22px rgba(0, 0, 0, .16);
    border-radius: 3px;
  }
  /* The caption lives inside the plate's own stacking context, so raising the
     caption alone leaves it under the next row: at 800 a hovered sentence was
     63.5px tall with 48.8px of it painted behind the card below. The plate has
     to come forward with it. */
  .ref:hover, .ref:focus-within { z-index: 8; }
  /* The viewer's plates are tab stops (tabindex=0) but drew no ring at all, so
     a keyboard user's only cue was a note expanding somewhere above the card
     they had actually reached. 2px in screen px (--k is the reciprocal of the
     camera scale), so the ring holds at every fit. */
  .ref:focus-visible {
    outline: calc(2px * var(--k, 1)) solid var(--ink);
    outline-offset: calc(2px * var(--k, 1));
    border-radius: calc(2px * var(--k, 1));
  }
  /* The id and the attribution are machine tokens; set flush against the note
     they read as one run-on word ("r1LLM near-black walls…"). A middot after
     each keeps the sentence starting as a sentence. */
  .cap .id, .cap .by { display: inline; }
  .cap .id::after, .cap .by::after { content: "\\00b7"; margin: 0 .5ch; font-weight: 400; }
  /* Below ~900px the plate used to show its attribution alone, so a finished
     board read as pictures plus "r1 LLM" tags. One ellipsised line of the real
     sentence beats no sentence; fitCaptions demotes it if it will not clear. */
  .cap .id { font: 600 calc(10.5px * var(--k, 1)) var(--mono); color: var(--ink); letter-spacing: .06em; }
  /* The ref id is an editing handle, not a fact about the picture: on the
     read-only board "r4 . matte oak grain" reads as a run-on word with a
     machine key glued to the front. The attribution stays, the key goes. */
  body:not(.editing) .cap .id { display: none; }
  /* Same argument for the credit: on a 129px line at 800 "LLM . " spent a
     third of the words on a stamp the reader cannot act on, so the note gets
     the line and the attribution waits for the hover (and the title carries
     it either way). */
  body:not(.editing) .cap .by { display: none; }
  body:not(.editing) .ref:hover .cap .id, body:not(.editing) .ref:hover .cap .by,
  body:not(.editing) .ref:focus-within .cap .id, body:not(.editing) .ref:focus-within .cap .by { display: inline; }
  .cap .by {
    font: 500 calc(9.5px * var(--k, 1)) var(--mono); text-transform: uppercase;
    letter-spacing: .08em; color: var(--dim);
  }
  .cap .txt { display: inline; white-space: nowrap; }
  .ref:hover .cap .txt, .ref:focus-within .cap .txt { white-space: normal; }
  /* A note may take a second line, but only where the script measured that the
     taller caption still clears every card and every edge of the sheet: the
     editor clipped six of eight notes mid-word at 1100 without it. The hover
     rule above still opens the whole sentence, and the title carries it
     regardless. The clamp sits on the caption, not on the sentence span:
     clamping the span made it a block, so the id/by row and the two clamped
     rows stacked into three lines (47.6px) and no caption ever fitted.
     The quiet layer's own rules outrank this one, so a one-line card at 800
     stays one line. */
  .cap--2 {
    display: -webkit-box; -webkit-box-orient: vertical;
    -webkit-line-clamp: 2; line-clamp: 2;
    white-space: normal; overflow: hidden;
  }
  .cap--2 .txt { white-space: normal; }
  /* Measurement state: fitCaptions() needs the sentence's wrapped height, and
     only a wrapping box reports it (a nowrap line always measures one line).
     Identical to the hover ticket, so what is measured is what is shown. */
  .cap--measure {
    display: -webkit-box; -webkit-box-orient: vertical;
    -webkit-line-clamp: 999; line-clamp: 999;
    white-space: normal; overflow: hidden; margin-top: 0;
  }
  .cap--measure .txt { white-space: normal; }
  /* Measured in the state the reveal will actually be in. At 800 the note
     measured four lines while the hover ticket showed five: the byline is
     display:none at rest and reappears on hover, so a measurement taken
     without it undercounts by exactly the tokens that push the last line over.
     "r1 · LLM · " costs 34px of a 118px column — a quarter of a line. */
  .cap--measure .id, .cap--measure .by,
  body:not(.editing) .cap--measure .id,
  body:not(.editing) .cap--measure .by { display: inline; }

  .annot { position: absolute; overflow: visible; pointer-events: none; }
  .annot svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
  /* stroke widths are screen pixels: at 70% a 2-unit line was 1.4 px of grey on
     a photograph and read as nothing at all (--k cancels the camera) */
  .annot .shape {
    fill: none; stroke: var(--ink); stroke-width: calc(2.4px * var(--k, 1));
    stroke-linejoin: round; stroke-linecap: round;
    stroke-dasharray: calc(9px * var(--k, 1)) calc(6px * var(--k, 1));
  }
  /* two-tone, so a mark reads on any image: a light halo carries the contrast
     when the picture is dark, the dark line carries it when the picture is light */
  .annot .halo {
    fill: none; stroke: var(--paper); stroke-width: calc(7px * var(--k, 1));
    stroke-linejoin: round; stroke-linecap: round; opacity: .9;
  }
  .annot .tag {
    position: absolute; transform: translate(0, -100%);
    font: 500 clamp(8px, 0.92cqw, 12px)/1.35 var(--sans); color: var(--bg); background: var(--hi);
    padding: 2px 6px; border-radius: 5px; white-space: normal; max-width: 62%;
    display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3;
    overflow: hidden;
  }

  /* At 31% the group's 24 board px of headroom is 7 screen px and the label is
     11px of type: it cannot sit above its first card without printing half the
     word behind the artwork (measured at 800x513 — label 67.9..78.9, card top
     73.0, 6px of the name under the image). The dashed frame still says where a
     group begins, so the name stands down until the padding can hold it. */
  body.lod-far .group > .label { display: none; }
  /* What stands in for it: the first card of each group names the group in its
     own caption, where the type is screen-sized and the line already exists.
     Nine ungrouped captions was the cost of dropping the label; one name per
     column is the cheapest way to give the grid its three headings back. */
  .cap .gn { display: none; }
  body.lod-far .cap .gn {
    display: inline; margin-right: .9ch;
    font: 600 calc(9.5px * var(--k, 1)) var(--mono);
    letter-spacing: .14em; text-transform: uppercase; color: var(--ink); opacity: .7;
  }
  body.lod-far .cap .gn::after { content: "\\00b7"; margin-left: .5ch; opacity: .55; }
  .group { position: absolute; border: 1px dashed var(--line); border-radius: 16px; pointer-events: none; }
  .group > .label {
    /* Inside the frame, not on its edge. At top:-0.78em the label straddled the
       group's border and the sheet's top edge: measured top 61.1 against #world
       64.0 (editor, 1440) and 76.6 vs 80.0 (viewer, 1180), so the upper third of
       every column name was printed on the grey desk and read as sliced off.
       The group's top is already 24 board px above its first card, so 6px in
       leaves the label 7px clear of the artwork with no desk under it. */
    position: absolute; top: 6px; left: 14px; padding: 0; background: none;
    /* screen-space like the captions: at 72% a cqw-sized label rendered at
       7.6px, which is a smudge, not a group name */
    font: 600 calc(9.5px * var(--k, 1)) var(--mono); letter-spacing: .14em;
    text-transform: uppercase; color: var(--ink); opacity: .7;
  }

  #wires { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; pointer-events: none; }
  .wire { fill: none; stroke: var(--ink); stroke-width: 1.4; opacity: .34; }
  .wire-head { fill: var(--ink); opacity: .5; }

  header {
    position: absolute; top: 0; left: 0; right: 0; z-index: 9;
    display: flex; flex-wrap: wrap; gap: 3px 14px; align-items: baseline;
    padding: 14px 18px 24px;
    /* Opaque behind the text row, fading only below it: a 95%-alpha top let a
       caption scrolled under the header print through the h1. The 44px stop is
       past the 33px baseline of the 16px title, so no glyph ever sits on the
       fade; the blur takes the edge off whatever slides under the fade. */
    /* The colour, not just the gradient: an element whose background-color is
       transparent lets anything painted beneath it be read as "on top of the
       title" — the gradient's opaque stops already hide a scrolled caption,
       and now the box itself is opaque over its whole 56px so no measurement
       (or eye) can find a card sharing the title's rows. */
    background-color: var(--bg);
    background-image: linear-gradient(var(--bg) 0 44px, var(--bg-fade) 44px, transparent 100%);
    -webkit-backdrop-filter: blur(3px); backdrop-filter: blur(3px);
    /* auto, not none: the bar is fully opaque over its whole 56px, so a card
       hidden behind it was still hoverable and draggable through it — the
       pointer revealed a caption for a card nobody could see, and a drag
       started in the title bar moved the board. An opaque surface has to be
       solid to the pointer as well as to the eye. #nav is a sibling of the
       header, so its own controls keep their hits. */
    pointer-events: auto;
  }
  /* The bar is opaque over its own 56px, so its internal gradient stops dead at
     the box's bottom edge and the art under it was cut on a straight line
     (measured: 233 at y=55, art at y=57). The fade has to live *outside* the
     box: 10px of the desk colour thinning over whatever scrolls under it,
     pointer-transparent so it masks nothing but the cut. */
  header::after {
    content: ""; position: absolute; left: 0; right: 0; top: 100%; height: 10px;
    background: linear-gradient(var(--bg-fade), transparent); pointer-events: none;
  }
  /* The document title, not a label: at 13px it was 1.13× its own 11.5px
     captions, so the page had no first rank. 16/620 puts it at 1.39× and the
     mono kicker beside it ('board') stays a quiet second voice. */
  header h1 { margin: 0; font-size: 16px; font-weight: 620; letter-spacing: -.012em; }
  /* Title and scope shared one ink, so a 6px size step carried the whole
     hierarchy. Three inks now: title #171717, scope mid, author --dim. */
  header .scope { font: 500 10px var(--mono); color: #3f3f3f; letter-spacing: .06em; }
  header .who { margin-left: auto; font: 500 10px var(--mono); color: var(--dim); display: flex; gap: 12px; }
  /* The board's palette is content, so it lives in the brief, not in the chrome. */
  #brief .swatches { display: flex; gap: 4px; align-items: center; margin: 9px 0 0; }
  #brief .swatches i { width: 14px; height: 14px; border-radius: 3px; display: block; border: 1px solid var(--line); }

  @media (max-width: 620px) {
    header { gap: 2px 10px; padding: 10px 12px 20px; }
    header h1 { font-size: 13px; }
    header .scope, header .who { font-size: 9px; }
    header .who { gap: 9px; }
  }

  /* No script: the brief is a details element, so it still opens. */
  #brief {
    position: absolute; left: 18px; bottom: 16px; z-index: 6; max-width: min(360px, 60%);
    font: 500 10px var(--mono);
    /* anchored to the bottom, so the panel must be bounded too, or a long brief
       grows upward past y=0 on a short window and its own text becomes
       unreachable: 66px of dock + a margin is the floor */
    max-height: calc(100vh - 96px);
    max-height: calc(100dvh - 96px);
  }
  /* one scroll container, not two: the whole panel scrolls and the summary stays
     pinned, so the panel can never grow past the window it is anchored to */
  #brief[open] { overflow: auto; overscroll-behavior: contain; }
  /* the cut edge has to look cut: fade the last 26px while more text is below */
  #brief[open].scrolls {
    -webkit-mask-image: linear-gradient(to bottom, #000 calc(100% - 26px), transparent 100%);
    mask-image: linear-gradient(to bottom, #000 calc(100% - 26px), transparent 100%);
  }
  #brief[open] > summary { position: sticky; top: 0; z-index: 1; background: var(--bg); }
  #brief[open] > pre { max-height: none; overflow: visible; }
  #brief[open] .brief-edit textarea { max-height: 26vh; }
  #brief > summary {
    list-style: none; cursor: pointer; display: inline-block;
    background: var(--chip); border: 1px solid var(--line); border-radius: 7px;
    padding: 6px 10px; color: var(--ink); letter-spacing: .04em;
  }
  #brief > summary::-webkit-details-marker { display: none; }
  /* with script the nav's brief button is the closed-state door; a floating
     summary pill would be a second control competing for the same edge */
  body.js #brief:not([open]) > summary { display: none; }
  #brief[open] > summary { border-color: var(--ink); }
  #brief pre {
    margin: 8px 0 0; padding: 14px; overflow: auto;
    /* the panel is bottom-anchored: bound it to the viewport or its top lands
       above y=0 on a short window and the summary becomes unreachable */
    max-height: min(46vh, calc(100vh - 130px));
    max-height: min(46vh, calc(100dvh - 130px));
    background: var(--chip-solid); border: 1px solid var(--line); border-radius: 9px;
    font: 400 10.5px/1.6 var(--mono); white-space: pre-wrap; color: var(--ink);
  }

  body.js #stage { display: block; padding: 0; cursor: grab; }
  body.js #stage.dragging { cursor: grabbing; }
  body.js #world { position: absolute; left: 0; top: 0; width: var(--wd); height: var(--wh); }
  #nav { display: none; position: absolute; right: 18px; bottom: 16px; z-index: 6; gap: 6px; font: 500 11px var(--mono); align-items: center; }
  body.js #nav { display: flex; }
  #nav .navgrp { display: flex; gap: 6px; align-items: center; }
  /* The two zoom-mode buttons are a state, not two commands: without a
     pressed face the bar read "fit 100% 100%" at actual size and neither
     button said which mode you were in. */
  #nav button[aria-pressed="true"] {
    background: var(--ink); color: var(--bg); border-color: var(--ink);
  }
  /* [actions | state]: the separator and the flat, dimmed readout are what tell
     a reader "72%" is not a third button beside fit and 100% */
  #nav .navsep { width: 1px; height: 18px; background: var(--line); }
  #nav button {
    background: var(--chip); color: var(--ink); border: 1px solid var(--line);
    padding: 6px 10px; border-radius: 7px; cursor: pointer; font: inherit;
  }
  #nav button:hover { border-color: var(--ink); }
  /* "fit 1:1 100%": the readout sat between two buttons looking like a third,
     and at actual size it read "1:1 100%" — two percentages side by side with
     nothing saying which was pressable. The micro-label names it. */
  #nav .zoom {
    display: inline-flex; align-items: baseline; gap: 5px;
    padding: 6px 4px; color: var(--dim); min-width: 62px; justify-content: center;
    border: 0; background: transparent; cursor: default;
    font-variant-numeric: tabular-nums;
  }
  #nav .zoom .zl {
    font-style: normal; font-size: 8.5px; letter-spacing: .1em;
    text-transform: uppercase; opacity: .78;
  }
  #nav .zoom .zv { font-weight: 600; opacity: .92; }
"""


_GESTURES = r"""
// Two-finger pinch + pan and double-tap zoom, shared by the viewer and the
// editor so a touchscreen behaves identically in both. Written on pointer
// events: a trackpad, a touchscreen and a pen then travel the same path, and
// `touch-action: none` on #stage stops the browser zooming the page instead.
//
// Contract with the host camera:
//   scale()            current zoom
//   zoomAt(ns, px, py) zoom to ns keeping the stage point (px, py) fixed
//   panBy(dx, dy)      move the board by screen pixels
//   cancel()           drop any drag/pan the host started with one finger
window.MoodGestures = (function () {
  'use strict';

  function attach(stage, cam) {
    const pts = new Map();
    let pinch = null;
    let lastTap = 0;
    let lastPt = null;
    let dbl = null;

    const gap = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
    const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
    const local = (x, y) => {
      const r = stage.getBoundingClientRect();
      return { x: x - r.left, y: y - r.top };
    };

    stage.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 2) {
        const [a, b] = [...pts.values()];
        const m = mid(a, b);
        pinch = { d: gap(a, b) || 1, m: m };
        // The host is mid-drag with the first finger; drop it so the board does
        // not pan twice while the fingers are also scaling it.
        cam.cancel();
        try { stage.setPointerCapture(e.pointerId); } catch (_) {}
      }
    }, true);

    stage.addEventListener('pointermove', (e) => {
      if (!pts.has(e.pointerId)) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size < 2 || !pinch) return;
      e.preventDefault();
      e.stopPropagation();
      const [a, b] = [...pts.values()];
      const m = mid(a, b);
      const d = gap(a, b);
      // Incremental: each frame re-anchors, so a long pinch cannot drift.
      if (pinch.d > 0) { const p = local(m.x, m.y); cam.zoomAt(cam.scale() * (d / pinch.d), p.x, p.y); }
      cam.panBy(m.x - pinch.m.x, m.y - pinch.m.y);
      pinch = { d: d, m: m };
    }, { passive: false, capture: true });

    function release(e) {
      const had = pts.delete(e.pointerId);
      if (!had) return;
      if (pts.size < 2) pinch = null;
      if (e.pointerType === 'mouse') return;
      // Double tap zooms in where the finger landed; a third tap goes back out.
      const now = Date.now();
      if (lastPt && now - lastTap < 320 && Math.hypot(e.clientX - lastPt.x, e.clientY - lastPt.y) < 26) {
        const p = local(e.clientX, e.clientY);
        const now2 = cam.scale();
        // Toggle against the zoom this gesture started from, not an absolute
        // threshold: tap-tap in, tap-tap out, wherever you happen to be.
        if (dbl && Math.abs(now2 - dbl.to) < Math.max(0.01, dbl.to * 0.02)) {
          cam.zoomAt(dbl.from, p.x, p.y);
          dbl = null;
        } else {
          dbl = { from: now2, to: now2 * 1.9 };
          cam.zoomAt(dbl.to, p.x, p.y);
        }
        lastTap = 0;
        lastPt = null;
        return;
      }
      lastTap = now;
      lastPt = { x: e.clientX, y: e.clientY };
    }
    stage.addEventListener('pointerup', release);
    stage.addEventListener('pointercancel', (e) => { pts.delete(e.pointerId); if (pts.size < 2) pinch = null; });
  }

  return { attach: attach };
})();
"""

_JS = """
const MOOD = __MOOD_DATA__;
const EXTRA = __MOOD_EXTRA__;
const stage = document.getElementById('stage');
const world = document.getElementById('world');
const zoomLabel = document.querySelector('#nav .zoom .zv');
const zoomWrap = document.querySelector('#nav .zoom');
document.body.classList.add('js');

// Chrome is achromatic on purpose (see the stylesheet): the interface must never
// wear the board's colours. Only the light/dark *value* of the grey is a choice.
const THEME_KEY = 'mood-theme';
function setTheme(name) {
  document.documentElement.dataset.theme = name === 'dark' ? 'dark' : 'light';
  try { localStorage.setItem(THEME_KEY, document.documentElement.dataset.theme); } catch (_) {}
  const btn = document.querySelector('#nav [data-act="theme"]');
  if (btn) btn.textContent = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}
function initTheme() {
  let saved = null;
  try { saved = localStorage.getItem(THEME_KEY); } catch (_) {}
  // Light by default: a board is judged as a wall of images, and the lighter
  // grey ramp is the least opinionated surround for them. Dark is one key away
  // and is remembered once chosen — the OS preference is deliberately ignored,
  // because a viewer should not look different depending on whose laptop it is.
  setTheme(saved || 'light');
}
initTheme();

let scale = 1, tx = 0, ty = 0, wd = 0, wh = 0;
let atFit = false;

// A truncated note earns a second line only if, at this camera scale, the
// taller caption still clears every card frame: the same test the editor runs
// per caption, done once for the read-only viewer.
let capFitTimer = 0;
function fitCaptions() {
  const caps = document.querySelectorAll('.cap');
  if (!caps.length) return;
  const refs = Array.from(document.querySelectorAll('.ref'));
  const hit = (a, b) => !(a.right <= b.left || b.right <= a.left ||
    a.bottom <= b.top || b.bottom <= a.top);
  // The sheet is the box plus the caption strip painted below it (#world::after,
  // CAPTION_BAND screen px), so a note may use that strip and nothing past it.
  const paper = document.querySelector('#world').getBoundingClientRect();
  const paperBottom = paper.bottom + CAPTION_BAND;
  caps.forEach((c) => {
    c.classList.remove('cap--2');
    // How many lines this particular sentence needs at its current width. The
    // reveal's clamp and its upward offset both come from this number, so a
    // four-line note opens as four lines and its bottom edge never moves; a
    // fixed clamp cut the end off every long note at 800.
    const lh = parseFloat(getComputedStyle(c).lineHeight) || 16;
    c.classList.add('cap--measure');
    const lines = Math.max(1, Math.min(9, Math.round(c.offsetHeight / lh)));
    c.classList.remove('cap--measure');
    c.style.setProperty('--capopen', String(lines));
    // Rest is one line until .cap--2 survives the overlap test below; the
    // reveal then lifts by the lines it adds, so a note that already rests on
    // two lines opens without rising off its own baseline.
    c.style.setProperty('--caplift', String(Math.max(0, lines - 1)));
    // the clipped line is what the caption element scrolls; measuring .txt
    // (an inline span) cannot see the overflow
    if (c.scrollWidth <= c.clientWidth + 1) return;
    c.classList.add('cap--2');
    const own = c.closest('.ref');
    const r = c.getBoundingClientRect();
    // A second resting line only where the column can use one. At 800 the
    // columns are 129px and only the last row has paper beneath it, so exactly
    // one caption wrapped while six were clipped — a ragged outlier that read as
    // a different component. The full note is still one focus or hover away.
    if (r.width < 200) { c.classList.remove('cap--2'); return; }
    // a caption may run to the very edge of the sheet — flush with the last
    // column or the last row is exactly where a plate's captions belong — so
    // only an actual overhang disqualifies the second line
    if (r.bottom > paperBottom + 1 || r.right > paper.right + 1 ||
        refs.some((f) => f !== own && hit(r, f.getBoundingClientRect()))) {
      c.classList.remove('cap--2');
    }
    if (c.classList.contains('cap--2')) {
      c.style.setProperty('--caplift', String(Math.max(0, lines - 2)));
    }
  });
}
function scheduleFitCaptions() {
  clearTimeout(capFitTimer);
  // Two passes: the first settles the two-line set, the second re-measures the
  // result, so a caption that grew into a neighbour is demoted before the
  // reader sees it.
  capFitTimer = setTimeout(() => { fitCaptions(); setTimeout(fitCaptions, 120); }, 60);
}

function apply() {
  // In edit mode the editor owns the camera (#world's transform, --k and the
  // zoom label). Two cameras writing the same transform fought: after a resize
  // the board was drawn at the viewer's fit while the editor still believed its
  // own scale, so every click landed somewhere else.
  if (document.body.classList.contains('editing')) return;
  // #world sits at left/top 0 inside #stage, i.e. at the stage's padding edge,
  // so the padding has to come out here. Every zoom anchor and pointer-to-board
  // conversion is written in stage coordinates; without this a pinch slides the
  // board away from the fingers.
  const cs = getComputedStyle(stage);
  const bx = parseFloat(cs.paddingLeft) || 0;
  const by = parseFloat(cs.paddingTop) || 0;
  world.style.transform = 'translate(' + (tx - bx) + 'px,' + (ty - by) + 'px) scale(' + scale + ')';
  // captions and chips are sized in screen px (see .cap in the CSS): --k is the
  // reciprocal of the camera scale, so text cancels the world transform
  document.documentElement.style.setProperty('--k', String(1 / scale));
  // same floor as the editor: below half size a group name has no room above
  // its first card and would print under it
  document.body.classList.toggle('lod-far', scale < 0.5);
  if (zoomLabel) zoomLabel.textContent = Math.round(scale * 100) + '%';
  if (zoomWrap) zoomWrap.setAttribute('aria-label', 'Zoom, ' + Math.round(scale * 100) + ' percent');
  // which of the two modes is the one you are looking at: fit, actual size, or
  // neither (a pinch/scroll zoom in between) — the buttons say so instead of
  // looking identical at every camera
  const mode = atFit ? 'fit' : (Math.abs(scale - 1) < 0.002 ? 'one' : '');
  document.querySelectorAll('#nav [data-act="fit"], #nav [data-act="one"]').forEach((b) => {
    const on = b.dataset.act === mode;
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  scheduleFitCaptions();
}

function metrics() {
  wd = world.offsetWidth || 1200;
  wh = world.offsetHeight || 800;
  // An embed can hand us a real box later; guard against a zero-height frame so
  // `fit` never collapses the board to nothing.
  const vw = stage.clientWidth || window.innerWidth || 1200;
  const vh = stage.clientHeight || window.innerHeight || 800;
  return { vw, vh };
}

// Resizing must not lose the board. Until the viewer moves the camera, a
// resize re-fits it (phone rotation, a browser bar collapsing); after that the
// camera is the viewer's, so a resize only nudges it back into reach.
let userMoved = false;

// Keep at least a strip of the sheet on screen, so a fling cannot leave a blank
// grey field with no way back.
function clampView() {
  const { vw, vh } = metrics();
  const bw = wd * scale, bh = wh * scale;
  const m = Math.min(120, Math.max(40, Math.min(vw, vh) * 0.18));
  if (tx > vw - m) tx = vw - m;
  if (tx + bw < m) tx = m - bw;
  if (ty > vh - m) ty = vh - m;
  if (ty + bh < m) ty = m - bh;
  apply();
}

function zoomCentre(s) {
  const { vw, vh } = metrics();
  const { top, bottom } = chromeInsets();
  const cx = vw / 2, cy = top + (vh - top - bottom) / 2;
  const k = s / scale;
  tx = cx - (cx - tx) * k;
  ty = cy - (cy - ty) * k;
  scale = s;
  userMoved = true;
  atFit = false;  // 1:1 is a camera of its own, not a fit that happens to be 100%
  apply();
}

function chromeInsets() {
  // Chrome floats over the canvas, so fit() has to fit inside what is left:
  // a phone otherwise parks the board's top row under the header text.
  const hdr = document.querySelector('header');
  const nav = document.getElementById('nav');
  const top = hdr ? hdr.offsetHeight || 0 : 0;
  // the nav is a fixed bar: measure it rather than guess, a one-row nav at 800
  // is taller than a three-button one, and the board must clear whichever it is
  const navOn = nav && getComputedStyle(nav).display !== 'none';
  const bottom = navOn ? (nav.offsetHeight || 27) + 24 : 20;
  return { top, bottom };
}

// captions hang below the last row's frame, outside the board's own box. The
// band is two caption lines plus their gap (2 × 15.9 + 6 at 11.5px), because a
// two-line note that the layout promoted still has to land on the paper: a
// 22px band left the last row's second line 20.8px below the sheet at 800.
// 38 was still a note short — measured 7px of the last cap on the grey desk.
// 46 fixed the plates' last row but not the taller text card that shares it:
// its caption ended 4.1px past the sheet at 800x513, so the band is one more
// line's worth of margin (11.5px type, 15.9px line, plus the 6px gap its
// neighbours use).
const CAPTION_BAND = 56;

function fit() {
  const { vw, vh } = metrics();
  const { top, bottom } = chromeInsets();
  const pad = Math.max(12, Math.min(48, Math.min(vw, vh) * 0.06));
  const availW = Math.max(80, vw - pad * 2);
  const availH = Math.max(80, vh - top - bottom - pad - CAPTION_BAND);
  scale = Math.min(availW / wd, availH / wh, 1.6);
  if (!isFinite(scale) || scale <= 0) scale = Math.min(1, (vw || 1200) / wd);
  atFit = true;
  tx = (vw - wd * scale) / 2;
  ty = top + (availH - wh * scale) / 2 + pad / 2;
  apply();
}

// Zoom keeps the board point under (px, py) fixed, which is what makes a pinch
// feel attached to the fingers rather than to the window.
function zoomAt(ns, px, py) {
  userMoved = true;
  atFit = false;
  ns = Math.min(8, Math.max(0.05, ns));
  if (!isFinite(ns) || ns <= 0) return;
  tx = px - (px - tx) * (ns / scale);
  ty = py - (py - ty) * (ns / scale);
  scale = ns;
  apply();
}

window.addEventListener('resize', () => {
  if (document.body.classList.contains('editing')) return; // the editor's camera
  if (userMoved) clampView(); else fit();
});
window.addEventListener('orientationchange', () => {
  if (document.body.classList.contains('editing')) return;
  setTimeout(() => (userMoved ? clampView() : fit()), 220);
});

const cam = {
  scale: () => scale,
  zoomAt: zoomAt,
  panBy: (dx, dy) => { userMoved = true; tx += dx; ty += dy; apply(); },
  cancel: () => { drag = null; stage.classList.remove('dragging'); },
  fit: fit,
};

stage.addEventListener('wheel', (e) => {
  e.preventDefault();
  const r = stage.getBoundingClientRect();
  const px = e.clientX - r.left, py = e.clientY - r.top;
  if (e.shiftKey) { tx -= (e.deltaY || e.deltaX); apply(); return; }
  const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;
  const d = e.deltaY * unit;
  // Three devices, three meanings, and browsers only tell us this much:
  //   trackpad pinch  -> wheel with ctrlKey (or metaKey) set, so it must zoom
  //   trackpad scroll -> small fractional deltas in both axes, so it must pan
  //   mouse wheel     -> ~100px notches on one axis, so it must zoom
  // Without the middle rule a two-finger scroll zooms the board instead of
  // moving it, which is the single most jarring thing a canvas can do.
  if (e.ctrlKey || e.metaKey) { zoomAt(scale * Math.exp(-d * 0.005), px, py); return; }
  const trackpad = Math.abs(e.deltaX) * unit > 0.5 || (!Number.isInteger(d) && Math.abs(d) < 60);
  if (trackpad) { tx -= e.deltaX * unit; ty -= d; apply(); return; }
  zoomAt(scale * Math.exp(-d * 0.0016), px, py);
}, { passive: false });

let drag = null;
stage.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || !e.isPrimary) return;
  drag = { x: e.clientX, y: e.clientY, tx, ty };
  stage.classList.add('dragging');
  try { stage.setPointerCapture(e.pointerId); } catch (_) {}
});
stage.addEventListener('pointermove', (e) => {
  if (!drag) return;
  tx = drag.tx + (e.clientX - drag.x);
  ty = drag.ty + (e.clientY - drag.y);
  apply();
});
stage.addEventListener('pointerup', () => { drag = null; stage.classList.remove('dragging'); });
stage.addEventListener('pointercancel', () => { drag = null; stage.classList.remove('dragging'); });
stage.addEventListener('dblclick', fit);

MoodGestures.attach(stage, cam);

document.getElementById('nav').addEventListener('click', (e) => {
  const act = e.target.dataset ? e.target.dataset.act : null;
  if (act === 'fit') fit();
  if (act === 'one') zoomCentre(1);
  if (act === 'theme') setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  if (act === 'brief') {
    const b = document.getElementById('brief');
    b.open = !b.open;
    if (b.open) b.scrollIntoView({ block: 'nearest' });
  }
});

// A brief longer than its panel simply stops at the panel's edge, and macOS
// hides overlay scrollbars until you scroll — so a cut sentence reads as broken
// text, not as text to scroll. Fade the cut edge and say so in the summary.
const _brief = document.getElementById('brief');
function briefCue() {
  if (!_brief || !_brief.open) return;
  const more = _brief.scrollHeight - _brief.clientHeight - _brief.scrollTop > 6;
  _brief.classList.toggle('scrolls', more);
  const s = _brief.querySelector('summary');
  if (!s) return;
  if (!s.dataset.base) s.dataset.base = s.textContent.trim();
  const next = more ? s.dataset.base + '  ⌄ more' : s.dataset.base;
  if (s.textContent !== next) s.textContent = next;
}
if (_brief) {
  _brief.addEventListener('scroll', briefCue, { passive: true });
  _brief.addEventListener('toggle', () => requestAnimationFrame(briefCue));
}
document.addEventListener('keydown', (e) => {
  const typing = e.target && /^(INPUT|TEXTAREA)$/.test(e.target.tagName);
  if (typing) return;
  if (e.key === '0') fit();
  if (e.key === '1') zoomCentre(1);
  if (e.key === 'b') { const b = document.getElementById('brief'); b.open = !b.open; }
  if (e.key === 'd' || e.key === 'D') setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
});

// Re-fit on resize/rotate until the human takes the camera, then leave it alone.
if (typeof ResizeObserver === 'function') {
  new ResizeObserver(() => { if (!userMoved) fit(); }).observe(stage);
}
window.addEventListener('orientationchange', () => { if (!userMoved) setTimeout(fit, 60); });

fit();
"""


def _swatch_ink(raw: str) -> str:
    """Return the class that puts a swatch label in whichever ink it can be read in.

    A hex printed in white over a mid-tone terracotta sits at 3.7:1, and the old
    `mix-blend-mode: difference` turned half the glyphs into background. Choose
    by WCAG contrast instead of by guess.
    """
    hex_digits = raw.strip().lstrip("#")
    if len(hex_digits) == 3:
        hex_digits = "".join(c * 2 for c in hex_digits)
    if len(hex_digits) != 6:
        return "on-paper"
    try:
        r, g, b = (int(hex_digits[i : i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return "on-paper"

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    ink_lum, paper_lum = 0.0106, 0.8526  # #14171A and #F3EDE4
    against_ink = (lum + 0.05) / (ink_lum + 0.05)
    against_paper = (paper_lum + 0.05) / (lum + 0.05)
    return "on-ink" if against_ink >= against_paper else "on-paper"


def _caption_above_ids(refs: list[dict]) -> set[str]:
    """Refs whose caption must sit above: another card starts right below them."""
    above: set[str] = set()
    for ref in refs:
        bottom = ref["y"] + ref["h"]
        left, right = ref["x"], ref["x"] + ref["w"]
        for other in refs:
            if other is ref:
                continue
            if other["y"] < bottom + 20 and other["y"] >= bottom - 2:
                overlap = min(right, other["x"] + other["w"]) - max(left, other["x"])
                if overlap > 40:
                    above.add(ref["id"])
                    break
    return above


def _ref_markup(ref: dict, geom: _Geom, above: bool = False, tab: bool = False, leader: str = "") -> str:
    kind = ref["kind"]
    tags = ", ".join(ref["tags"]) if ref["tags"] else ""
    cls = f"ref k-{kind}"
    if kind == "img" and (ref["missing"] or not ref["src"]):
        cls += " missing"
    style = geom.box(ref["x"], ref["y"], ref["w"], ref["h"])
    if kind == "color":
        style = f"background:{_esc(ref['raw'])};" + style

    tip = " · ".join(
        [
            p
            for p in (
                ref["id"],
                ref["by"],
                tags,
                f"prio {ref['prio']}" if ref["prio"] else "",
                ref.get("why") or "",
            )
            if p
        ]
    )
    tip_attr = f' title="{_esc(tip)}"' if tip else ""

    if kind == "img":
        if ref["missing"] or not ref["src"]:
            inner = _esc(ref["raw"])
        else:
            inner = (
                f'<img src="{_esc(ref["src"])}" alt="{_esc(ref["note"] or ref["raw"])}">'
            )
    elif kind == "color":
        inner = f'<div class="hex {_swatch_ink(ref["raw"])}">{_esc(ref["raw"])}</div>'
    elif kind == "text":
        body = _esc(ref["note"] or ref["raw"])
        by = f'<span class="by">{_esc(ref["by"])}</span>' if ref["by"] else ""
        pct, hopeless = text_fit(
            ref["note"] or ref["raw"], ref["w"], ref["h"], geom.w, bool(ref["by"])
        )
        if pct is None and not hopeless:
            fit = ""
        elif hopeless:
            # The sentence cannot be shown whole even at the floor: shrink to
            # the floor anyway so as much as possible survives, and let the gate
            # name it. data-fit is how tools/check.py finds it.
            fit = (
                f' style="width:100%;font-size:{_TEXT_SCALE * _TEXT_FLOOR_RATIO * 100:.3f}cqw"'
                ' data-fit="hard"'
            )
        else:
            fit = f' style="width:100%;font-size:{pct:.3f}cqw" data-fit="shrink"'
        inner = f'<div class="tx"{fit}><span class="q">{body}</span>{by}</div>'
    else:  # url
        host, rest = ref["raw"], ""
        try:
            from urllib.parse import urlsplit

            u = urlsplit(ref["raw"])
            host = (u.netloc or ref["raw"]).replace("www.", "")
            rest = u.path
        except ValueError:
            pass
        if rest in ("", "/"):
            rest = ""
        inner = (
            '<span class="lk">link</span>'
            f'<span class="host">{_esc(host)}'
            + (f"<em>{_esc(rest)}</em>" if rest else "")
            + "</span>"
            + f'<span class="note">{_esc(ref["note"] or "no note yet")}</span>'
            + '<span class="go">open ↗</span>'
        )

    tab_attr = ' tabindex="0" role="group"' if tab else ""
    return (
        f'<div class="{cls}" style="{style}" data-id="{_esc(ref["id"])}"{tab_attr}{tip_attr}>'
        f'<div class="frame">{inner}</div>{_caption(ref, geom, above, leader)}</div>'
    )


def _caption(ref: dict, geom: _Geom, above: bool = False, leader: str = "") -> str:
    if not ref["note"] or ref["kind"] in ("text", "url"):
        return ""
    bits = [f'<span class="id">{_esc(ref["id"])}</span>']
    if leader:
        bits.insert(0, f'<span class="gn">{_esc(leader)}</span>')
    if ref["by"]:
        bits.append(f'<span class="by">{_esc(ref["by"])}</span>')
    bits.append(f'<span class="txt">{_esc(ref["note"])}</span>')
    # the visible line is clipped; the title carries the whole sentence even
    # when the card is too dense for it to be shown in place
    tip = " · ".join(p for p in (ref["id"], ref["by"], ref["note"]) if p)
    where = "bottom:calc(100% + calc(3px * var(--k, 1)))" if above else "top:calc(100% + calc(3px * var(--k, 1)))"
    return f'<div class="cap" style="{where}" title="{_esc(tip)}">{"".join(bits)}</div>'


def _annot_markup(annot: dict, refs: dict[str, dict], geom: _Geom) -> str:
    ref = refs.get(annot["ref"])
    if not ref:
        return ""
    pos = geom.box(ref["x"], ref["y"], ref["w"], ref["h"])
    shapes: list[str] = []
    cx = cy = 0.0
    if annot["box"]:
        x, y, w, h = annot["box"]
        # A mark over the whole reference would draw along the card's own
        # hairline and read as a border; step it in so the mark is visibly a
        # mark on the picture.
        if x <= 2 and y <= 2 and w >= 996 and h >= 996:
            x, y, w, h = 12, 12, 976, 976
        for cls in ("halo", "shape"):
            shapes.append(
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" class="{cls}"/>'
            )
        cx, cy = x, y
    elif len(annot["path"]) > 1:
        pts = " ".join(f"{p[0]},{p[1]}" for p in annot["path"])
        for cls in ("halo", "shape"):
            shapes.append(f'<polyline points="{pts}" class="{cls}"/>')
        cx, cy = annot["path"][0][0], annot["path"][0][1]

    inner = ""
    if shapes:
        inner = (
            '<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">'
            + "".join(shapes)
            + "</svg>"
        )
    tag = ""
    if annot["note"]:
        # an anchor near an edge must not push its label outside the card: flip
        # the label to the other side of the anchor instead of letting the frame
        # clip it (that read as broken artwork, not as a mark)
        xp, yp = cx / 10, cy / 10
        xstyle = f"left:{xp:.2f}%" if xp <= 62 else f"right:{100 - xp:.2f}%"
        if yp >= 16:
            ystyle = f"top:{yp:.2f}%;transform:translate(0,-100%)"
        else:
            ystyle = f"top:{max(yp, 1.5):.2f}%;transform:translate(0,6px)"
        tag = (
            f'<div class="tag" style="{xstyle};{ystyle}" '
            f'title="{_esc(annot["note"])}">{_esc(annot["note"])}</div>'
        )
    return f'<div class="annot" style="{pos}" data-id="{_esc(annot["id"])}" data-ref="{_esc(annot["ref"])}">{inner}{tag}</div>'


def _group_markup(group: dict, refs: dict[str, dict], geom: _Geom) -> str:
    members = [refs[m] for m in group["members"] if m in refs]
    if not members:
        return ""
    x1 = min(m["x"] for m in members) - 18
    y1 = min(m["y"] for m in members) - 24
    x2 = max(m["x"] + m["w"] for m in members) + 18
    y2 = max(m["y"] + m["h"] for m in members) + 32
    tip = f' title="{_esc(group["note"])}"' if group["note"] else ""
    return (
        f'<div class="group" style="{geom.box(x1, y1, x2 - x1, y2 - y1)}"{tip}>'
        f'<div class="label">{_esc(group["label"])}</div></div>'
    )


def _wires_markup(payload: dict, geom: _Geom) -> str:
    refs = {r["id"]: r for r in payload["refs"]}
    wires: list[str] = []
    for link in payload["links"]:
        a, b = refs.get(link["from"]), refs.get(link["to"])
        if not a or not b:
            continue
        ax, ay = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
        bx, by = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        mx = (ax + bx) / 2
        my = (ay + by) / 2 - min(140, abs(bx - ax) * 0.22 + 40)
        tip = f"<title>{_esc(link['note'])}</title>" if link["note"] else ""
        wires.append(
            f'<path class="wire" d="M {ax:.1f} {ay:.1f} Q {mx:.1f} {my:.1f} {bx:.1f} {by:.1f}">{tip}</path>'
            f'<circle class="wire-head" cx="{bx:.1f}" cy="{by:.1f}" r="3"/>'
        )
    if not wires:
        return ""
    return (
        f'<svg id="wires" viewBox="{geom.x1:.1f} {geom.y1:.1f} {geom.w:.1f} {geom.h:.1f}" '
        f'preserveAspectRatio="none" aria-hidden="true">{"".join(wires)}</svg>'
    )


MODES = ("static", "interactive", "edit")


def _plugin_layers(specs: Sequence[str], ctx: dict) -> list:
    """Resolve plugin specs to layers, whichever way this file was imported."""
    if not specs:
        return []
    # Both spellings a user reaches for must work: ``moodboard.plugins.x`` from
    # the repo root and ``plugins/x.py`` from inside this folder.
    root = str(Path(__file__).resolve().parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        plugin_mod = importlib.import_module("moodboard.plugins")
    except ImportError:
        plugin_mod = importlib.import_module("plugins")
    layers = []
    for spec in specs:
        try:
            layers.append(plugin_mod.run(spec, ctx))
        except plugin_mod.PluginError as exc:
            raise ValueError(str(exc)) from None
    return layers


def render(
    board: moodfmt.Board,
    board_path: Path | str,
    inline: bool = True,
    mode: str = "static",
    plugins: Sequence[str] = (),
) -> str:
    """Render a board to one HTML file.

    ``mode`` decides what travels with the markup, never what the markup is:

    ``static``
        No script at all. Cards, captions, groups, wires and annotations are
        painted from attributes and inline positions, so git previews, sanitised
        chat previews, print and regex-based tools all see the same board.
    ``interactive``
        Static plus a camera: pinch or wheel zooms at the cursor, two-finger
        scroll and drag pan, keys navigate. This is what the command builds by
        default; the library default stays ``static`` so an embedder that does
        not name a mode gets the artifact that runs everywhere. If the script is
        stripped the board is still complete.
    ``edit``
        Interactive plus tools that write back — move cards, drop images, add
        text and annotations, save through a local server or download the
        ``.mood`` file.
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {', '.join(MODES)}")
    payload = build_payload(board, board_path, inline)
    meta = board.meta
    geom = _Geom(bounds(payload))
    # Refs are stored in board units while the DOM lays them out as percentages
    # of the artboard. The editor needs the artboard origin to invert that.
    payload["artboard"] = {"x": geom.x1, "y": geom.y1, "w": geom.w, "h": geom.h}
    refs = {r["id"]: r for r in payload["refs"]}
    palette = payload["palette"]
    above_ids = _caption_above_ids(payload["refs"])

    # Below half size the group's name has no room above its first card, so the
    # first card of each group carries it in its own caption instead.
    leaders = {
        g["members"][0]: g["label"]
        for g in payload["groups"]
        if g.get("members") and g.get("label")
    }
    ref_html = "".join(
        _ref_markup(
            r, geom, r["id"] in above_ids, tab=(mode != "edit"),
            leader=leaders.get(r["id"], ""),
        )
        for r in payload["refs"]
    )
    annot_html = "".join(_annot_markup(a, refs, geom) for a in payload["annots"])
    group_html = "".join(_group_markup(g, refs, geom) for g in payload["groups"])
    wires = _wires_markup(payload, geom)

    # Plugins paint on top of the core layers. They are resolved here, once, so
    # `check.py` sees exactly the page a host would get.
    layers = _plugin_layers(
        plugins,
        {"board": board, "payload": payload, "w": geom.w, "h": geom.h, "mode": mode, "board_path": board_path},
    )
    plugin_css = "".join(layer.css for layer in layers)
    plugin_html = "".join(layer.html for layer in layers)
    plugin_js = "\n".join(layer.js for layer in layers if layer.js)

    swatches = "".join(
        f'<i style="background:{_esc(c)}" title="{_esc(c)}"></i>' for c in palette
    )
    root_vars = f"--aspect:{geom.w / geom.h:.4f};--wd:{geom.w:.0f}px;--wh:{geom.h:.0f}px;"
    # The board's palette is content, never chrome: injecting it into --accent
    # (and --dim) is what made the interface compete with the images. The
    # swatches strip already shows the colours where they belong.

    data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    extra = json.dumps({})
    # An empty board has nothing to teach from, so the page carries the shipped
    # example with it: the empty state can offer "start from a sample" as a real
    # action instead of a dead sentence. Only built for empty edit pages, where
    # it is the difference between a blank sheet and a board someone can read.
    sample_tag = ""
    if mode == "edit" and not payload["refs"]:
        example = Path(__file__).resolve().parent / "examples" / "home-automation.mood"
        try:
            sample_board = moodfmt.parse(example.read_text(encoding="utf-8"), str(example))
            sample = build_payload(sample_board, example, inline=True)
            sample.pop("artboard", None)
            sample.pop("text", None)
            sample_tag = (
                '<script type="application/json" id="mood-sample">'
                + json.dumps(sample, ensure_ascii=False).replace("<", "\\u003c")
                + "</script>\n"
            )
        except (OSError, ValueError):
            sample_tag = ""
    title = _esc(meta.get("title", board.id))
    # the kicker is a second voice, not an echo: on a board called "Untitled
    # board" the fallback scope printed "Untitled board board"
    _scope = (meta.get("scope") or "").strip()
    scope_html = (
        f'\n  <span class="scope">{_esc(_scope)}</span>'
        if _scope and _scope.lower() not in meta.get("title", "").lower()
        else ""
    )
    # the byline is content: with no owner and no date it would be an empty
    # flex row stealing the header's right margin for nothing
    _who = [(meta.get(k) or "").strip() for k in ("owner", "date")]
    who_html = (
        '<div class="who">' + "".join(f"<span>{_esc(v)}</span>" for v in _who if v) + "</div>"
        if any(_who)
        else ""
    )
    mode_hint = "Editable copy." if mode == "edit" else "Read-only view."
    # Static keeps its no-script guarantee (the whole board is already painted,
    # the brief is a details element) but adds read-only navigation: zoom, pan,
    # pinch. A preview that strips scripts still renders the complete board.
    nav_js = _JS.replace(DATA_MARKER, data).replace(EXTRA_MARKER, extra)
    if mode == "static":
        # Static stays scriptless on purpose: it is the artifact git previews,
        # chat previews and print pipelines get, and those strip or block
        # script. Pinch-zoom lives in `interactive`, which is the default the
        # CLI hands a human.
        scripts = ""
    elif mode == "interactive":
        scripts = (
            f'<script type="application/json" id="mood-data">{data}</script>\n'
            f"<script>{_GESTURES}\n{nav_js}</script>"
        )
    else:
        scripts = (
            f'<script type="application/json" id="mood-data">{data}</script>\n'
            f"{sample_tag}"
            f"<script>{_GESTURES}</script>\n"
            f"<script>{editor_js()}</script>"
        )

    if plugin_js:
        if mode != "static":
            scripts += f"\n<script>{plugin_js}</script>"

    # A "<" anywhere in the stylesheet makes a sanitiser treating the preview as
    # remote drop the whole style element, which leaves an unstyled, empty-looking
    # board. Keep the CSS free of markup characters.
    if "<" in _CSS or "<" in plugin_css:
        raise AssertionError("viewer CSS must not contain '<' (see render())")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · moodboard</title>
<meta name="description" content="A moodboard: pictures and the words that hold them together. {mode_hint}">
<style>
  :root {{ {root_vars} }}
{_CSS}
{plugin_css}
</style>
</head>
<body data-board="{_esc(board.id)}" data-mode="{mode}">
<div id="stage">
  <div id="world" style="aspect-ratio:{geom.w:.4f} / {geom.h:.4f}">
    <div class="grid"></div>
    {wires}
    {group_html}
    {ref_html}
    {annot_html}
    {plugin_html}
  </div>
</div>

<header>
  <h1>{title}</h1>{scope_html}
  {who_html}
</header>

<nav id="nav">
  <div class="navgrp">
    <button data-act="fit" aria-pressed="false">fit</button>
    <button data-act="one" aria-pressed="false">1:1</button>
  </div>
  <span class="navsep" aria-hidden="true"></span>
  <div class="navgrp">
    <span class="zoom" role="status" aria-live="polite" aria-label="Zoom"><i class="zl" aria-hidden="true">zoom</i><b class="zv">100%</b></span>
  </div>
  <span class="navsep" aria-hidden="true"></span>
  <div class="navgrp">
    <button data-act="theme" title="light / dark greys (d)">light</button>
    <button data-act="brief">brief</button>
  </div>
</nav>

<details id="brief">
  <summary>brief &mdash; what to build</summary>
  <pre>{_esc(payload["briefText"])}</pre>
  <div class="swatches" title="board palette">{swatches}</div>
</details>

{scripts}
</body>
</html>
"""

def _esc(text: object) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def editor_js() -> str:
    """The editor payload, read at render time so it can be edited live."""
    return _EDITOR_PATH.read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render a .mood board to one HTML file.")
    ap.add_argument("board", help="path to a .mood file")
    ap.add_argument("-o", "--out", help="output HTML (default: beside the board)")
    ap.add_argument(
        "--no-inline",
        action="store_true",
        help="keep media as paths instead of data: URIs (writes into <out>/media/)",
    )
    ap.add_argument(
        "--mode",
        choices=MODES,
        default="interactive",
        help="interactive (default: pinch/wheel zoom, pan) | static (scriptless; git and print previews) | interactive (zoom/pan) | edit (tools that write back)",
    )
    ap.add_argument(
        "--plugin",
        action="append",
        default=[],
        metavar="SPEC",
        help="extra layer: a module path (moodboard.plugins.gap_ruler) or a .py file; repeatable",
    )
    args = ap.parse_args(argv)

    path = Path(args.board)
    try:
        board = moodfmt.parse(path.read_text(encoding="utf-8"), str(path))
    except OSError:
        print(f"error: no such board: {path}", file=sys.stderr)
        return 2
    except moodfmt.MoodError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2

    out = Path(args.out) if args.out else path.with_suffix(".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        render(board, path, inline=not args.no_inline, mode=args.mode, plugins=args.plugin),
        encoding="utf-8",
    )

    missing = [
        r.target
        for r in board.refs
        if r.kind == "img"
        and not r.target.startswith(("http://", "https://", "data:"))
        and not (path.parent / r.target).is_file()
    ]
    too_big = (
        [
            r
            for r in board.refs
            if r.kind == "img"
            and not r.target.startswith(("http://", "https://", "data:"))
            and (path.parent / r.target).is_file()
            and (path.parent / r.target).stat().st_size > _INLINE_CAP
        ]
        if not args.no_inline  # with --no-inline the page points at the file, and it shows
        else []
    )
    print(
        f"wrote {out} ({out.stat().st_size} B): {len(board.refs)} refs, "
        f"{len(board.annots)} annots, {len(board.groups)} groups, {len(board.links)} links"
    )
    for m in missing:
        print(f"warning: missing media {m}", file=sys.stderr)
    for r in too_big:
        size = (path.parent / r.target).stat().st_size / (1024 * 1024)
        print(
            f"warning: media {r.id} {r.target} is {size:.1f} MiB, above the "
            f"{_INLINE_CAP // (1024 * 1024)} MiB inline cap — "
            "the page shows a missing card where the picture belongs",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())