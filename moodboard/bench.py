#!/usr/bin/env python3
"""Measure what a board costs to carry in a repo and to carry in a model's context.

Usage: python3 moodboard/bench.py [board.mood ...]

Token counts are estimates (chars / 4, the usual English+code rule of thumb) —
they are labelled as such on purpose. Byte counts are exact.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import moodfmt  # noqa: E402


def _full_json(board: moodfmt.Board, indent: int | None = 2) -> str:
    doc = {
        "format": moodfmt.FORMAT,
        "id": board.id,
        "meta": board.meta,
        "brief": board.brief,
        "refs": [dataclasses.asdict(r) for r in board.refs],
        "annots": [dataclasses.asdict(a) for a in board.annots],
        "groups": [dataclasses.asdict(g) for g in board.groups],
        "links": [dataclasses.asdict(link) for link in board.links],
    }
    for bucket in ("refs", "annots", "groups", "links"):
        for item in doc[bucket]:
            item.pop("line", None)
    return json.dumps(doc, indent=indent, ensure_ascii=False, separators=None if indent else (",", ":"))


def main(paths: list[str]) -> int:
    rows = []
    for path in paths:
        p = Path(path)
        board = moodfmt.load(p)
        n = len(board.refs)
        sizes = {
            ".mood (raw file)": p.stat().st_size,
            "brief projection": len(moodfmt.brief(board).encode()),
            "full JSON, pretty": len(_full_json(board).encode()),
            "full JSON, minified": len(_full_json(board, indent=None).encode()),
            "JSON Canvas export": len(json.dumps(moodfmt.to_json_canvas(board)).encode()),
        }
        rows.append((p.name, n, sizes))

    print(f"{'board':34} {'refs':>4}  " + "  ".join(f"{k:>20}" for k in rows[0][2]))
    for name, n, sizes in rows:
        cells = "  ".join(f"{v:>14} B ~{v // 4:>4}t" for v in sizes.values())
        print(f"{name:34} {n:>4}  {cells}")

    if rows:
        name, n, sizes = rows[0]
        raw = sizes[".mood (raw file)"]
        pretty = sizes["full JSON, pretty"]
        print()
        print(f"{name}: {raw} B on disk vs {pretty} B as equivalent pretty JSON "
              f"({pretty / raw:.1f}x smaller), ~{raw / max(n, 1):.0f} B per reference.")
        print(f"per-reference cost on disk is {raw / max(n, 1):.0f} B; "
              f"the brief an agent builds from is {sizes['brief projection']} B "
              f"(~{sizes['brief projection'] // 4} tokens estimated).")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:] or [str(Path(__file__).parent / "examples" / "home-automation.mood")]
    raise SystemExit(main(args))
