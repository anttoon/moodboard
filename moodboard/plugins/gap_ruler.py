"""Example plugin: measure the gaps between the two left-most cards in a row.

The interesting half of the contract — a layer that carries markup *and* a
script. The measurements are already in the markup (``1 2 3`` placeholders), so
the board still reads with scripting off; the script only fills in the real
numbers and hides a row when the two cards do not actually share a band.

Try it::

    python3 moodboard/moodview.py board.mood --plugin moodboard.plugins.gap_ruler --mode interactive
"""

from __future__ import annotations

try:  # inside the pack
    from . import Layer, pct
except ImportError:  # loaded straight from a file path
    from moodboard.plugins import Layer, pct

NAME = "gap-ruler"

_JS = """
(() => {
  const M = JSON.parse(document.getElementById('mood-data').textContent);
  const world = document.getElementById('world');
  if (!world) return;
  for (const el of world.querySelectorAll('[data-plugin="gap-ruler"]')) {
    const ids = el.dataset.refs.split(',');
    const a = M.refs.find(r => r.id === ids[0]);
    const b = M.refs.find(r => r.id === ids[1]);
    if (!a || !b) { el.remove(); continue; }
    const gap = a.x < b.x ? b.x - (a.x + a.w) : a.x - (b.x + b.w);
    const overlapY = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
    if (overlapY < 40 || gap <= 0) { el.remove(); continue; }
    el.querySelector('.mp-gap-n').textContent = String(Math.round(gap));
  }
})();
"""


def render(ctx: dict) -> Layer:
    refs = list((ctx.get("payload") or {}).get("refs") or [])
    w, h = ctx.get("w") or 1200, ctx.get("h") or 800
    rows: list[tuple[dict, dict]] = []
    for a in refs:
        for b in refs:
            if a is b or a["x"] > b["x"]:
                continue
            overlap = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            gap = b["x"] - (a["x"] + a["w"])
            if overlap >= 40 and gap > 0:
                rows.append((a, b))
    if not rows:
        return Layer(name=NAME)

    css = """
.mp-gap {
  position: absolute; z-index: 5; pointer-events: none;
  display: flex; align-items: center; gap: 5px;
  color: var(--dim); font: 600 9.5px var(--mono);
}
.mp-gap .mp-gap-l { flex: 1; height: 1px; background: #ffffff22; }
.mp-gap .mp-gap-n { color: var(--accent); }
"""
    parts = []
    for a, b in rows[:12]:
        x = a["x"]
        width = (b["x"] + b["w"]) - a["x"]
        y = max(a["y"], b["y"]) + min(a["h"], b["h"]) / 2
        parts.append(
            f'<div class="mp-gap" data-plugin="{NAME}" data-refs="{a["id"]},{b["id"]}" '
            f'style="left:{pct(x, w)};top:{pct(y, h)};width:{pct(width, w)}">'
            f'<span class="mp-gap-l"></span><span class="mp-gap-n">gap</span><span class="mp-gap-l"></span></div>'
        )
    return Layer(name=NAME, css=css, html="".join(parts), js=_JS)