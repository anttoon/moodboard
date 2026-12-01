"""Plugin seam: extra layers a host can paint into a board render.

A plugin is one function that receives the parsed board and returns a
:class:`Layer` of stylesheet, markup and script. That is deliberately all it
gets — no board mutation, no file access — so a plugin can never change what the
format means, only what a particular render shows.

Contract, and the reasons behind each rule:

* ``css`` must contain no ``<`` character. A sanitiser drops an entire ``style``
  element on one, which would leave the whole board unstyled, so
  :func:`load` refuses such a layer at load time rather than shipping a page
  that looks broken somewhere and fine elsewhere.
* ``html`` must be markup only: no ``script``, no remote ``src``/``href``. Static
  mode is the promise that a board renders with scripting off, and a plugin that
  breaks that promise turns a diff-reviewable image into a blank page.
* ``js`` is *optional* and never appears in ``static`` mode. Anything a plugin
  needs to show must already be in ``html``; the script may only add motion,
  measurement or interaction on top.
* Positions are percentages of the board box (:data:`Layer.css`'s ``--bp``
  helpers), so a layer composes with zoom and any container size.

Usage::

    python3 moodboard/moodview.py board.mood --plugin moodboard.plugins.palette_strip
    python3 moodboard/moodview.py board.mood --plugin plugins/example.py
"""

from __future__ import annotations

import importlib
import importlib.util
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FORBIDDEN_HTML = ("<script", "<iframe", "<link", "<object", " src=\"http", " href=\"http")


@dataclass
class Layer:
    """One plugin's contribution to a render."""

    name: str
    css: str = ""
    html: str = ""
    js: str = ""
    attrs: dict[str, str] = field(default_factory=dict)


class PluginError(ValueError):
    """A plugin broke the layer contract."""


def pct(value: float, total: float) -> str:
    """A board coordinate as a CSS percentage of the board box."""
    return f"{value / total * 100:.3f}%"


def _module(spec: str):
    """Import ``spec`` — a module path, or a path to a ``.py`` file."""
    path = Path(spec).expanduser()
    if path.suffix == ".py" and path.is_file():
        # A file inside this package still gets a package identity, so its
        # ``from . import Layer`` works like any other plugin in the pack.
        try:
            relative = path.resolve().relative_to(Path(__file__).resolve().parent)
        except ValueError:
            relative = None
        if relative is not None:
            return importlib.import_module(f"{__name__}.{relative.stem}")
        module_spec = importlib.util.spec_from_file_location(f"_mood_plugin_{path.stem}", path)
        if not module_spec or not module_spec.loader:
            raise PluginError(f"cannot import plugin file {path}")
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        return module
    try:
        return importlib.import_module(spec)
    except ImportError as exc:
        raise PluginError(f"cannot import plugin {spec!r}: {exc}") from None


def run(spec: str, ctx: dict[str, Any] | None = None) -> Layer:
    """Import ``spec``, call its ``render(ctx)``, and validate the layer."""
    module = _module(spec)
    render_fn = getattr(module, "render", None)
    if not callable(render_fn):
        raise PluginError(f"plugin {spec!r} has no render(ctx) function")
    layer = _coerce(render_fn(ctx or {}), spec)
    return validate(layer, spec)


def _coerce(layer: object, spec: str) -> Layer:
    """Accept a Layer from *any* import path of :mod:`plugins`.

    A plugin loaded from a file can end up holding a second copy of this module,
    and therefore a second ``Layer`` class. Requiring one class object would
    reject perfectly good plugins, so the contract is structural.
    """
    if isinstance(layer, Layer):
        return layer
    parts = ("name", "css", "html", "js")
    if not all(hasattr(layer, part) for part in parts):
        raise PluginError(f"plugin {spec!r} must return a Layer, got {type(layer).__name__}")
    return Layer(
        name=str(getattr(layer, "name") or spec),
        css=str(getattr(layer, "css") or ""),
        html=str(getattr(layer, "html") or ""),
        js=str(getattr(layer, "js") or ""),
        attrs=dict(getattr(layer, "attrs", {}) or {}),
    )


# ``load`` is the no-context spelling, handy from a shell or a test.
load = run


def validate(layer: Layer, spec: str = "") -> Layer:
    """Refuse a layer that would make the render lie about its guarantees."""
    label = spec or layer.name
    if "<" in layer.css:
        raise PluginError(f"{label}: css must not contain '<' (a sanitiser drops the whole style element)")
    lowered = (layer.html + layer.css).lower()
    for needle in FORBIDDEN_HTML:
        if needle in lowered:
            raise PluginError(f"{label}: {needle!r} is not allowed — static mode must not load anything remote")
    if "<script" in layer.html.lower():
        raise PluginError(f"{label}: put script in Layer.js, never in Layer.html")
    return layer