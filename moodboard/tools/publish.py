#!/usr/bin/env python3
"""Render the published previews into artifacts/ and carry their media along.

The previews are the same board in three modes. Images are inlined as ``data:``
URIs, so each page stands on its own; the board's own ``media/`` files are copied
beside it as well, because a re-render or a saved copy reaches for those paths and
a missing file is a broken image on the one screen a stranger sees first.

    python3 moodboard/tools/publish.py            # build all three
    python3 moodboard/tools/publish.py --check    # build nothing, report drift
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import moodboard.moodfmt as moodfmt  # noqa: E402
import moodboard.moodview as moodview  # noqa: E402

EXAMPLE = ROOT / "moodboard" / "examples" / "home-automation.mood"
EMPTY = ROOT / "moodboard" / "examples" / "empty.mood"
OUT = ROOT / "artifacts"

# slug -> (board, mode, one line of what the reader gets)
PAGES = {
    "mood-editor": (EXAMPLE, "edit", "the editor, with this board loaded"),
    "mood-view": (EXAMPLE, "interactive", "the same board, read only"),
    "empty": (EMPTY, "edit", "the first run, with nothing on the board"),
}


def _media_for(board_path: Path) -> list[Path]:
    folder = board_path.parent / "media"
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith("."))


def build(slug: str, board_path: Path, mode: str, check: bool) -> str:
    board = moodfmt.load(board_path)
    html = moodview.render(board, board_path, mode=mode, inline=True)
    page = OUT / slug / "index.html"
    media = _media_for(board_path)
    missing = [p.name for p in media if not (OUT / slug / "media" / p.name).is_file()]
    if check:
        if not page.is_file():
            return f"{slug}: missing {page.relative_to(ROOT)}"
        if page.read_text(encoding="utf-8") != html:
            return f"{slug}: {page.relative_to(ROOT)} is stale — rebuild"
        if missing:
            return f"{slug}: media not copied ({', '.join(missing)})"
        return f"{slug}: up to date ({len(html):,} B, {len(media)} media)"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(html, encoding="utf-8")
    if media:
        target = page.parent / "media"
        target.mkdir(parents=True, exist_ok=True)
        for src in media:
            shutil.copyfile(src, target / src.name)
    return f"{slug}: {len(html):,} B, {len(media)} media -> {page.relative_to(ROOT)}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="report drift, build nothing")
    args = ap.parse_args(argv)
    rc = 0
    for slug, (board_path, mode, _label) in PAGES.items():
        line = build(slug, board_path, mode, args.check)
        print(line)
        if args.check and "up to date" not in line:
            rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())