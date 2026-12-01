#!/usr/bin/env python3
"""tells@2026.11 — the habits a board picks up when a model made most of it.

Deliberately a single file with no imports from the moodboard code: a lens is a
function of the board text, and proving that by standing alone is the point. If
the format changes and this still reads, the seam is real.

Every rule is a dated observation, not a principle. When the tells change, the
version becomes 2027.03 and old boards keep whatever they were reviewed with.
"""

from __future__ import annotations

import json
import re
import sys

LENS = "tells@2026.11"

# Cream and bone, the 2023-2025 default when nobody chose a colour. Dated on
# purpose: this list is a fact about a period, and it will be wrong later.
CREAM = {
    "#f5f1e8", "#f7f3ec", "#efe7da", "#f2ece1", "#faf7f2", "#f6efe4",
    "#f8f4ec", "#e8dfd1", "#fdfaf5", "#f1e9dc", "#efe9df", "#fbf8f1",
}

# Words that describe how a thing feels. On their own they cannot be built from.
TASTE = (
    "clean", "modern", "sleek", "premium", "elegant", "minimal", "minimalist",
    "beautiful", "bold", "fresh", "warm", "airy", "calm", "timeless", "crisp",
    "sophisticated", "playful", "vibrant", "authentic", "seamless", "polished",
    "refined", "stunning", "delightful", "effortless", "bespoke",
)

# Words that name the mechanism instead. One of these and the note is buildable.
MECHANISM = (
    "line", "weight", "hairline", "shadow", "offset", "grain", "falloff", "radius",
    "rhythm", "gutter", "spacing", "grid", "hue", "saturation", "contrast", "angle",
    "crop", "mask", "gradient", "typeface", "grotesk", "serif", "cap-height",
    "fade", "timing", "ms", "border", "texture", "weave", "gloss", "matte",
    "temperature", "kelvin", "px", "em", "tracking", "leading", "opacity",
)

HIDDEN = re.compile(r'"([^"]*)"')


def tokens(line: str) -> list[str]:
    """Split on whitespace, keeping "quoted phrases" together."""
    out: list[str] = []
    for match in re.finditer(r'"([^"]*)"|(\S+)', line):
        out.append(match.group(1) if match.group(1) is not None else match.group(2))
    return out


def parse(text: str) -> dict:
    board = {"sections": {}, "brief": {}, "refs": [], "annots": []}
    section = ""
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip()
            board["sections"].setdefault(section, 0)
            continue
        board["sections"][section] = board["sections"].get(section, 0) + 1
        if section == "brief":
            parts = stripped.split(None, 1)
            if len(parts) == 2:
                board["brief"].setdefault(parts[0], []).append((parts[1], line))
        elif section == "refs":
            board["refs"].append(ref(stripped, line))
        elif section == "annots":
            board["annots"].append(annot(stripped, line))
    return board


def attrs(words: list[str], prefix: str) -> str:
    for word in words:
        if word.startswith(prefix):
            return word[len(prefix):]
    return ""


def note_of(line: str) -> str:
    found = HIDDEN.findall(line)
    return found[-1] if found else ""


def ref(stripped: str, line: str) -> dict:
    words = tokens(stripped)
    tags = [t for t in attrs(words, "tags=").split(",") if t]
    prio = attrs(words, "prio=")
    return {
        "id": words[0] if words else "",
        "kind": words[1] if len(words) > 1 else "",
        "by": attrs(words, "by="),
        "prio": int(prio) if prio.isdigit() else None,
        "tags": tags,
        "note": note_of(stripped),
        "line": line,
    }


def annot(stripped: str, line: str) -> dict:
    words = tokens(stripped)
    return {"id": words[0] if words else "", "note": note_of(stripped), "line": line}


def cut(text: str) -> str:
    return text.strip()[:240]


def head(line: str) -> str:
    """The ref line without its note — short enough to read as evidence."""
    index = line.find('"')
    text = (line if index < 0 else line[:index]).rstrip()
    return cut(text)


def finding(rule: str, subject: str, message: str, quote: str) -> dict:
    return {"rule": rule, "subject": subject, "message": message, "quote": cut(quote)}


def palette_tell(board: dict) -> dict | None:
    """A palette of cream and bone is a palette nobody chose."""
    hexes: list[str] = []
    source = ""
    for value, raw in board["brief"].get("palette", []):
        hexes = re.findall(r"#[0-9a-fA-F]{6}", value)
        source = raw
    if len(hexes) < 2:
        return None
    cream = [h for h in hexes if h.lower() in CREAM]
    if len(cream) < 2 or len(cream) * 2 < len(hexes):
        return None
    return finding(
        "T01",
        "brief palette",
        f"{len(cream)} of {len(hexes)} palette entries are the cream/bone default "
        f"({', '.join(cream)}). A default palette says nothing about this product; "
        "name the colour by what it is doing.",
        source,
    )


def llm_majority(board: dict) -> dict | None:
    """When most refs came from the model, the board is the average of the internet."""
    refs = [r for r in board["refs"] if r["by"]]
    if len(refs) < 3:
        return None
    counts: dict[str, int] = {}
    for item in refs:
        counts[item["by"]] = counts.get(item["by"], 0) + 1
    model = counts.get("llm", 0)
    human = max((n for who, n in counts.items() if who != "llm"), default=0)
    if model <= human:
        return None
    first = next(r for r in refs if r["by"] == "llm")
    return finding(
        "T02",
        "refs by=llm",
        f"{model} of {len(refs)} refs are by=llm against {human} by a person. "
        "The board is describing the model's taste, not the client's; place at least "
        "as many yourself and let the model fill gaps.",
        head(first["line"]),
    )


def no_negative(board: dict) -> dict | None:
    """A board with no anti-ref has only ever said yes, so it has not chosen."""
    refs = board["refs"]
    if len(refs) < 3:
        return None
    for item in refs:
        if "anti" in item["tags"]:
            return None
        note = item["note"].lower()
        if note.startswith(("anti", "avoid", "never", "not this", "what it must not")):
            return None
    if board["brief"].get("avoid") or board["brief"].get("dont"):
        return None
    return finding(
        "T03",
        "refs",
        f"{len(refs)} refs, none of them negative. A direction is defined by what it "
        "refuses; add one ref of what this must not become and say why.",
        head(refs[0]["line"]),
    )


def no_demotion(board: dict) -> dict | None:
    """If nothing is ranked low, the ranking is decoration."""
    scored = [r for r in board["refs"] if r["prio"] is not None]
    if len(scored) < 4:
        return None
    high = [r for r in scored if r["prio"] >= 4]
    if len(high) * 5 < len(scored) * 4:
        return None
    worst = min(scored, key=lambda r: r["prio"])
    if worst["prio"] <= 2:
        return None
    return finding(
        "T04",
        "prio",
        f"{len(high)} of {len(scored)} scored refs sit at prio 4-5 and the lowest is "
        f"{worst['prio']}. Nobody was demoted, so nothing was decided; the board is a "
        "pile with numbers on it.",
        head(high[0]["line"]),
    )


def taste_only(board: dict) -> dict | None:
    """A note that says 'premium' tells the next person nothing they can build."""
    weak: list[dict] = []
    for item in board["refs"] + board["annots"]:
        note = item["note"].lower()
        if not note:
            continue
        hits = sum(1 for word in TASTE if re.search(rf"\b{word}\b", note))
        if hits < 2:
            continue
        if any(re.search(rf"\b{re.escape(word)}\b", note) for word in MECHANISM):
            continue
        weak.append(item)
    if not weak:
        return None
    return finding(
        "T05",
        weak[0]["id"],
        f"{len(weak)} notes are taste words with no mechanism. "
        f"Replace '{weak[0]['note'][:60]}' with the thing that makes it true — the "
        "weight, the falloff, the spacing.",
        f'"{weak[0]["note"]}"',
    )


def main() -> int:
    text = sys.stdin.read()
    board = parse(text)
    rules = (palette_tell, llm_majority, no_negative, no_demotion, taste_only)
    findings = [f for f in (rule(board) for rule in rules) if f]
    refs = len(board["refs"])
    body = (
        f"read {refs} refs and {len(board['annots'])} annotations; "
        f"{len(findings)} habit(s) worth a look"
        if refs or board["brief"]
        else "nothing to read"
    )
    json.dump({"lens": LENS, "findings": findings, "body": body}, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
