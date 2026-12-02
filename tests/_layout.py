"""Where the files a test needs live, in either supported layout.

Two layouts ship: the source tree (`moodboard/examples/`, docs prefixed
`moodboard-`) and the published mirror (examples at the root, docs unprefixed).
A test that hardcodes one of them passes in the repo it was written in and fails
in the copy a stranger clones — which is exactly how a green suite hid a broken
mirror. Probe instead of assuming.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOOD = ROOT / "moodboard"


def examples() -> Path:
    """The directory holding `beige-saas.mood`: `moodboard/examples` or `examples`."""
    for candidate in (MOOD / "examples", ROOT / "examples"):
        if (candidate / "beige-saas.mood").is_file():
            return candidate
    return MOOD / "examples"


def studio() -> Path:
    """The scripted example tree (`design/`, `boards/`, `replay.sh`)."""
    for candidate in (ROOT / "examples" / "studio", MOOD / "examples" / "studio"):
        if candidate.is_dir():
            return candidate
    return ROOT / "examples" / "studio"


def doc(name: str) -> Path:
    """A doc by its source name, falling back to the published one."""
    for candidate in (ROOT / "docs" / name, ROOT / "docs" / name.removeprefix("moodboard-")):
        if candidate.is_file():
            return candidate
    return ROOT / "docs" / name
