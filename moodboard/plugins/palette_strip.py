"""Example plugin: a palette strip painted from the board's own brief.

Shows the smallest useful layer — markup and stylesheet only, so it survives a
script-stripping sanitiser and prints correctly. Nothing here reads the files,
mutates the board, or fetches anything.
"""

from __future__ import annotations

try:  # inside the pack
    from . import Layer, pct
except ImportError:  # loaded straight from a file path
    from moodboard.plugins import Layer, pct

NAME = "palette-strip"


def render(ctx: dict) -> Layer:
    payload = ctx.get("payload") or {}
    palette = [c for c in payload.get("palette") or [] if c.startswith("#")]
    w, h = ctx.get("w") or 1200, ctx.get("h") or 800
    if not palette:
        return Layer(name=NAME)

    swatches = "".join(
        f'<span class="mp-sw" style="background:{c}" title="{c}"></span>' for c in palette
    )
    css = f"""
.mp-strip {{
  position: absolute; right: {pct(24, w)}; top: {pct(18, h)}; z-index: 5;
  display: flex; gap: 4px; padding: 5px 7px; border-radius: 999px;
  background: #0f1215cc; border: 1px solid #2b3238; align-items: center;
}}
.mp-strip .mp-sw {{
  width: 15px; height: 15px; border-radius: 50%; display: block;
  box-shadow: inset 0 0 0 1px #ffffff1a;
}}
.mp-strip .mp-lb {{
  font: 600 9px var(--mono); letter-spacing: .08em; text-transform: uppercase;
  color: var(--dim); margin-left: 4px;
}}
"""
    html = f'<div class="mp-strip" data-plugin="{NAME}">{swatches}<span class="mp-lb">palette</span></div>'
    return Layer(name=NAME, css=css, html=html)