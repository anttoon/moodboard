#!/usr/bin/env python3
"""moodfmt — parse, validate, canonicalise and project ``.mood`` moodboard files.

The ``.mood`` format is a line-oriented, one-entity-per-line format designed so
that (a) a moodboard file stays a few kilobytes and can be committed next to the
feature it belongs to, (b) every entity is exactly one git diff line, and (c) a
capable model can read *and write* it without JSON punctuation errors.

Grammar (v1) — full reference in docs/spec.md:

    mood/1 <board-id>

    [meta]
    title    Raw text to end of line
    scope    feature <path>            # or: project <slug> | board
    owner    human
    date     2026-11-29

    [brief]
    intent   Raw text to end of line
    avoid    comma list
    palette  #RRGGBB #RRGGBB ...
    ...

    [refs]
    <id> <kind> @<x>,<y> <w>x<h> <target> [<iw>x<ih>] [key=value ...] ["note"]

    [annots]
    <id> <ref> box <x>,<y>,<w>,<h> ["note"]      # permille, image-relative
    <id> <ref> path <x>,<y> <x>,<y> ... ["note"]

    [groups]
    <id> <label> <member,member,...> ["note"]

    [links]
    <id> <from> -> <to> ["note"]

Exit codes: 0 ok, 1 validation/serialisation failure, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

FORMAT = "mood/1"
SUFFIX = ".mood"

REF_KINDS = ("img", "url", "text", "color")
WORK_KEYS = ("direction", "target", "bar", "rounds")

BRIEF_KEYS = (
    "intent",
    "avoid",
    "palette",
    "type",
    "scale",
    "density",
    "radius",
    "motion",
    "material",
    "process",
    "tolerance",
    "budget",
    "do",
    "dont",
    "notes",
)
# ``size`` pins the page (WxH) instead of letting the refs decide it, so a board
# that is still empty keeps the sheet the first plate will land on.
META_KEYS = ("title", "scope", "owner", "date", "parent", "size")
REF_ATTRS = ("tags", "src", "prio", "by", "hash", "focus")
MAX_LINE = 2000

_ID_RE = re.compile(r"[a-z][a-z0-9]{0,7}\Z")
_BOARD_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")
_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\Z")
_SIZE_RE = re.compile(r"(\d{1,5})x(\d{1,5})\Z")
_POINT_RE = re.compile(r"(-?\d{1,6}),(-?\d{1,6})\Z")
_BOX_RE = re.compile(r"(\d{1,4}),(\d{1,4}),(\d{1,4}),(\d{1,4})\Z")


class MoodError(Exception):
    """A validation or parse failure, always carrying a 1-based line number."""

    def __init__(self, line: int, message: str, source: str = "") -> None:
        self.line = line
        self.message = message
        self.source = source
        super().__init__(self._render())

    def _render(self) -> str:
        where = f"line {self.line}: " if self.line else ""
        prefix = f"{self.source}: " if self.source else ""
        return f"{prefix}{where}{self.message}"

    def __str__(self) -> str:
        return self._render()


@dataclass
class Ref:
    id: str
    kind: str
    x: int
    y: int
    w: int
    h: int
    target: str
    intrinsic: tuple[int, int] | None = None
    attrs: dict[str, str] = field(default_factory=dict)
    note: str = ""
    line: int = 0

    @property
    def by(self) -> str:
        """Who put this here — ``llm`` or ``human`` — or ``""`` if unstated."""
        return self.attrs.get("by", "")

    @property
    def prio(self) -> str:
        """Ordinal priority ``1..5`` as written, or ``""`` if unstated."""
        return self.attrs.get("prio", "")

    @property
    def tags(self) -> list[str]:
        """Comma-separated tags, split; empty list when unstated."""
        return [t for t in self.attrs.get("tags", "").split(",") if t]


@dataclass
class Annot:
    id: str
    ref: str
    box: tuple[int, int, int, int] | None = None
    path: list[tuple[int, int]] = field(default_factory=list)
    note: str = ""
    line: int = 0

    @property
    def shape(self) -> str:
        """``box`` or ``path`` — which selector this annotation carries."""
        return "box" if self.box is not None else "path"

    @property
    def selector(self) -> tuple[int, int, int, int] | None:
        """The box in permille, or None for a path annotation."""
        return self.box


@dataclass
class Group:
    id: str
    label: str
    members: list[str] = field(default_factory=list)
    note: str = ""
    line: int = 0


@dataclass
class Link:
    id: str
    src: str
    dst: str
    note: str = ""
    line: int = 0


@dataclass
class Board:
    id: str
    meta: dict[str, str] = field(default_factory=dict)
    meta_order: list[str] = field(default_factory=list)
    brief: dict[str, str] = field(default_factory=dict)
    brief_order: list[str] = field(default_factory=list)
    work: dict[str, str] = field(default_factory=dict)
    work_order: list[str] = field(default_factory=list)
    refs: list[Ref] = field(default_factory=list)
    annots: list[Annot] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)

    # ---- lookups ---------------------------------------------------------
    def ref(self, ref_id: str) -> Ref | None:
        for r in self.refs:
            if r.id == ref_id:
                return r
        return None

    def annotations_for(self, ref_id: str) -> list[Annot]:
        return [a for a in self.annots if a.ref == ref_id]


# ---------------------------------------------------------------------------
# tokenising
# ---------------------------------------------------------------------------

_ESCAPES = {'"': '"', "\\": "\\", "n": "\n", "t": "\t"}


def tokenize(raw: str, line_no: int) -> list[str]:
    """Split a line into tokens, honouring ``"quoted values"``.

    Quotes open only at a token boundary, so a URL never has to be escaped.
    A quoted token is returned with the quotes stripped and escapes resolved.
    Use :func:`scan` when the caller needs to know which tokens were quoted.
    """
    return [text for text, _ in scan(raw, line_no)]


def scan(raw: str, line_no: int) -> list[tuple[str, bool]]:
    """Split a line into ``(text, was_quoted)`` pairs.

    The quoted flag is what makes notes unambiguous: a note is the quoted
    token, never "the token that happens to contain a space".
    """
    tokens: list[tuple[str, bool]] = []
    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        if ch in " \t":
            i += 1
            continue
        if ch == '"':
            buf: list[str] = []
            i += 1
            while True:
                if i >= n:
                    raise MoodError(line_no, "unterminated quoted string")
                c = raw[i]
                if c == "\\":
                    if i + 1 >= n:
                        raise MoodError(line_no, "dangling escape in quoted string")
                    esc = raw[i + 1]
                    buf.append(_ESCAPES.get(esc, esc))
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            if i < n and raw[i] not in " \t":
                raise MoodError(line_no, "quoted string must be followed by whitespace")
            tokens.append(("".join(buf), True))
            continue
        start = i
        while i < n and raw[i] not in " \t":
            i += 1
        tokens.append((raw[start:i], False))
    return tokens


def quote(text: str) -> str:
    out = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
    return f'"{out}"'


def _needs_quotes(value: str) -> bool:
    """True when writing ``value`` bare would not read back as the same string.

    ``[meta]``/``[brief]`` take "everything after the first space", so a bare
    value is trimmed at both ends and a leading quote opens a token. Anything
    else (a backslash, an embedded quote, a newline) is quoted so the escape
    table round-trips it instead of hoping the reader is forgiving.
    """
    if not value or value != value.strip():
        return True
    return value.startswith('"') or any(ch in value for ch in '"\\\n\t\r')


def _meta_line(key: str, value: str) -> str:
    """One ``[meta]``/``[brief]`` line whose value is guaranteed to survive."""
    return f"{key} {quote(value) if _needs_quotes(value) else value}"


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------

_SECTION_RE = re.compile(r"\[([a-z]+)\]\Z")
_SECTIONS = ("meta", "brief", "work", "refs", "annots", "groups", "links")


def parse(text: str, source: str = "<string>") -> Board:
    """Parse a board, attaching ``source`` to any error it raises."""
    # Notepad, Excel and PowerShell write a UTF-8 BOM. It is invisible on
    # screen, so a board that looks right must not be refused with a message
    # about its first line: the byte order mark is not part of the board.
    if text.startswith("\ufeff"):
        text = text[1:]
    try:
        return _parse(text)
    except MoodError as err:
        if not err.source and source and source != "<string>":
            err.source = source
        raise


def _parse(text: str) -> Board:
    board: Board | None = None
    section: str | None = None
    seen: set[str] = set()
    ids: dict[str, int] = {}

    for line_no, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        if len(raw) > MAX_LINE:
            raise MoodError(line_no, f"line exceeds {MAX_LINE} characters")
        if stripped.startswith("#"):
            raise MoodError(
                line_no,
                "comments are not part of the format — put human notes on the entity they describe",
            )

        if board is None:
            parts = stripped.split()
            if len(parts) != 2 or parts[0] != FORMAT:
                raise MoodError(line_no, f"first line must be '{FORMAT} <board-id>'")
            if not _BOARD_ID_RE.match(parts[1]):
                raise MoodError(line_no, f"invalid board id {parts[1]!r}")
            board = Board(id=parts[1])
            continue

        m = _SECTION_RE.match(stripped)
        if m:
            section = m.group(1)
            if section not in _SECTIONS:
                raise MoodError(line_no, f"unknown section [{section}] (allowed: {', '.join(_SECTIONS)})")
            if section in seen:
                raise MoodError(line_no, f"duplicate section [{section}]")
            seen.add(section)
            continue

        if section in (None, "meta", "brief", "work"):
            if section is None:
                raise MoodError(line_no, "content before the first [section] header")
            key, sep, value = stripped.partition(" ")
            if not sep:
                raise MoodError(line_no, f"[{section}] line needs '<key> <value>'")
            key = key.lower()
            allowed = {"meta": META_KEYS, "brief": BRIEF_KEYS, "work": WORK_KEYS}[section]
            if key not in allowed:
                raise MoodError(
                    line_no,
                    f"unknown [{section}] key {key!r} (allowed: {', '.join(allowed)})",
                )
            bucket = {"meta": board.meta, "brief": board.brief, "work": board.work}[section]
            order = {"meta": board.meta_order, "brief": board.brief_order, "work": board.work_order}[section]
            if key in bucket:
                raise MoodError(line_no, f"duplicate [{section}] key {key!r}")
            if section == "meta" and key == "size" and not _SIZE_RE.match(value.strip()):
                raise MoodError(line_no, "meta size must be WIDTHxHEIGHT, e.g. 1404x1068")
            bucket[key] = _unquote_whole(value, line_no)
            order.append(key)
            continue

        tokens = scan(stripped, line_no)
        if section == "refs":
            _parse_ref(board, tokens, line_no, ids)
        elif section == "annots":
            _parse_annot(board, tokens, line_no, ids)
        elif section == "groups":
            _parse_group(board, tokens, line_no, ids)
        elif section == "links":
            _parse_link(board, tokens, line_no, ids)

    if board is None:
        raise MoodError(0, "empty board")
    _validate(board)
    return board


def _unquote_whole(value: str, line_no: int) -> str:
    value = value.strip()
    if value.startswith('"'):
        toks = tokenize(value, line_no)
        if len(toks) != 1:
            raise MoodError(line_no, "quoted value must be the whole value")
        return toks[0]
    return value


def _claim_id(ids: dict[str, int], ent_id: str, line_no: int, what: str) -> None:
    if not _ID_RE.match(ent_id):
        raise MoodError(line_no, f"invalid {what} id {ent_id!r} (1-8 chars, a-z0-9, starts with a letter)")
    if ent_id in ids:
        raise MoodError(line_no, f"duplicate id {ent_id!r} (already used on line {ids[ent_id]})")
    ids[ent_id] = line_no


def _split_note(tokens: Sequence[tuple[str, bool]], line_no: int) -> tuple[list[str], str]:
    """Pull the trailing quoted token off as the note.

    Only the last token may be quoted, and it *must* be quoted when a note is
    present — otherwise a one-word note would be indistinguishable from an
    attribute, and a round-trip would silently drop it.
    """
    body = list(tokens)
    note = ""
    if body and body[-1][1]:
        note = body.pop()[0]
    for text, quoted in body:
        if quoted:
            raise MoodError(
                line_no,
                f"only the trailing note may be quoted, but {text!r} is quoted",
            )
    return [text for text, _ in body], note


def _parse_ref(board: Board, tokens: list[tuple[str, bool]], line_no: int, ids: dict[str, int]) -> None:
    body, note = _split_note(tokens, line_no)
    if len(body) < 5:
        raise MoodError(
            line_no,
            "ref needs: <id> <kind> @<x>,<y> <w>x<h> <target> [<iw>x<ih>] [key=value ...] [\"note\"]",
        )
    ref_id, kind = body[0], body[1]
    _claim_id(ids, ref_id, line_no, "ref")
    if kind not in REF_KINDS:
        raise MoodError(line_no, f"unknown ref kind {kind!r} (allowed: {', '.join(REF_KINDS)})")
    if not body[2].startswith("@"):
        raise MoodError(line_no, f"expected the position as @<x>,<y>, got {body[2]!r}")
    pm = _POINT_RE.match(body[2][1:])
    if not pm:
        raise MoodError(line_no, f"invalid position {body[2]!r} (want @<x>,<y> integers)")
    sm = _SIZE_RE.match(body[3])
    if not sm:
        raise MoodError(line_no, f"invalid size {body[3]!r} (want <w>x<h> integers)")
    target = body[4]
    rest = body[5:]
    intrinsic = None
    if rest and _SIZE_RE.match(rest[0]):
        im = _SIZE_RE.match(rest.pop(0))
        assert im
        intrinsic = (int(im.group(1)), int(im.group(2)))
    attrs: dict[str, str] = {}
    for tok in rest:
        key, sep, value = tok.partition("=")
        if not sep:
            raise MoodError(line_no, f"unexpected token {tok!r} (attributes are key=value)")
        if key not in REF_ATTRS:
            raise MoodError(line_no, f"unknown ref attribute {key!r} (allowed: {', '.join(REF_ATTRS)})")
        if key in attrs:
            raise MoodError(line_no, f"duplicate ref attribute {key!r}")
        attrs[key] = value
    if kind == "color" and not _COLOR_RE.match(target):
        raise MoodError(line_no, f"color refs need a #RRGGBB target, got {target!r}")
    if kind == "text" and target != "-":
        raise MoodError(
            line_no,
            f"text refs take '-' as target and the sentence as their note, got {target!r}",
        )
    if kind in ("img", "url") and target == "-":
        raise MoodError(line_no, f"{kind} refs need a path or URL target")
    if "prio" in attrs:
        prio = attrs["prio"]
        if not prio.isdigit() or not 1 <= int(prio) <= 5:
            raise MoodError(line_no, "prio must be 1..5")
    board.refs.append(
        Ref(
            id=ref_id,
            kind=kind,
            x=int(pm.group(1)),
            y=int(pm.group(2)),
            w=int(sm.group(1)),
            h=int(sm.group(2)),
            target=target,
            intrinsic=intrinsic,
            attrs=attrs,
            note=note,
            line=line_no,
        )
    )


def _parse_annot(board: Board, tokens: list[tuple[str, bool]], line_no: int, ids: dict[str, int]) -> None:
    body, note = _split_note(tokens, line_no)
    if len(body) < 3:
        raise MoodError(line_no, "annot needs: <id> <ref> box <x,y,w,h> [\"note\"]  |  <id> <ref> path <x,y> ...")
    annot_id, ref_id, shape = body[0], body[1], body[2]
    _claim_id(ids, annot_id, line_no, "annot")
    annot = Annot(id=annot_id, ref=ref_id, note=note, line=line_no)
    if shape == "box":
        if len(body) != 4:
            raise MoodError(line_no, "box annot needs exactly one <x,y,w,h> group")
        bm = _BOX_RE.match(body[3])
        if not bm:
            raise MoodError(line_no, f"invalid box {body[3]!r} (permille integers x,y,w,h)")
        vals = tuple(int(g) for g in bm.groups())
        if any(v > 1000 for v in vals):
            raise MoodError(line_no, "box coordinates are permille (0-1000) of the reference image")
        if vals[2] == 0 or vals[3] == 0:
            raise MoodError(line_no, "box width and height must be > 0")
        annot.box = vals  # type: ignore[assignment]
    elif shape == "path":
        if len(body) < 5:
            raise MoodError(line_no, "path annot needs at least two <x,y> points")
        for tok in body[3:]:
            pm = _POINT_RE.match(tok)
            if not pm:
                raise MoodError(line_no, f"invalid path point {tok!r} (want <x>,<y> permille)")
            pt = (int(pm.group(1)), int(pm.group(2)))
            if not (0 <= pt[0] <= 1000 and 0 <= pt[1] <= 1000):
                raise MoodError(line_no, "path points are permille (0-1000) of the reference image")
            annot.path.append(pt)
    else:
        raise MoodError(line_no, f"unknown annot shape {shape!r} (allowed: box, path)")
    board.annots.append(annot)


def _parse_group(board: Board, tokens: list[tuple[str, bool]], line_no: int, ids: dict[str, int]) -> None:
    body, note = _split_note(tokens, line_no)
    if len(body) != 3:
        raise MoodError(line_no, "group needs: <id> <label> <member,member,...> [\"note\"]")
    group_id, label, members = body
    _claim_id(ids, group_id, line_no, "group")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,23}", label):
        raise MoodError(line_no, f"invalid group label {label!r} (lowercase, digits, hyphens)")
    board.groups.append(Group(id=group_id, label=label, members=members.split(","), note=note, line=line_no))


def _parse_link(board: Board, tokens: list[tuple[str, bool]], line_no: int, ids: dict[str, int]) -> None:
    body, note = _split_note(tokens, line_no)
    if len(body) != 4 or body[2] != "->":
        raise MoodError(line_no, "link needs: <id> <from> -> <to> [\"note\"]")
    link_id, src, _, dst = body
    _claim_id(ids, link_id, line_no, "link")
    board.links.append(Link(id=link_id, src=src, dst=dst, note=note, line=line_no))


def _validate(board: Board) -> None:
    known = {r.id for r in board.refs}
    if not board.brief.get("intent") and not board.brief.get("notes"):
        raise MoodError(
            0,
            "[brief] must say what the board is for: add 'intent <one sentence>' "
            "or 'notes <the thinking so far>'",
        )
    if board.work:
        for key in ("direction", "target", "bar"):
            if not board.work.get(key, "").strip():
                raise MoodError(0, f"[work] has no {key}: a board with a spine needs '{key} <text>'")
        words = board.work["bar"].split()
        if len(words) > 14:
            raise MoodError(0, f"[work] bar is {len(words)} words — a test you can fail in a sentence is 14 or fewer")
        rounds = board.work.get("rounds")
        if rounds is not None:
            if not rounds.strip().isdigit():
                raise MoodError(0, f"[work] rounds must be a whole number, got {rounds!r}")
    for annot in board.annots:
        if annot.ref not in known:
            raise MoodError(annot.line, f"annot {annot.id!r} points at unknown ref {annot.ref!r}")
        if not annot.note:
            raise MoodError(annot.line, f"annot {annot.id!r} has no note — an annotation without words is invisible to the model")
    for group in board.groups:
        if not group.members:
            raise MoodError(group.line, f"group {group.id!r} has no members")
        for member in group.members:
            if member not in known:
                raise MoodError(group.line, f"group {group.id!r} names unknown ref {member!r}")
    for link in board.links:
        for end in (link.src, link.dst):
            if end not in known:
                raise MoodError(link.line, f"link {link.id!r} names unknown ref {end!r}")


# ---------------------------------------------------------------------------
# serialising
# ---------------------------------------------------------------------------

def _ref_line(r: Ref) -> str:
    parts = [r.id, r.kind, f"@{r.x},{r.y}", f"{r.w}x{r.h}", r.target]
    if r.intrinsic:
        parts.append(f"{r.intrinsic[0]}x{r.intrinsic[1]}")
    parts.extend(f"{k}={v}" for k, v in r.attrs.items())
    if r.note:
        parts.append(quote(r.note))
    return " ".join(parts)


def _annot_line(a: Annot) -> str:
    parts = [a.id, a.ref]
    if a.box:
        parts += ["box", ",".join(str(v) for v in a.box)]
    else:
        parts.append("path")
        parts.extend(f"{x},{y}" for x, y in a.path)
    if a.note:
        parts.append(quote(a.note))
    return " ".join(parts)


def _group_line(g: Group) -> str:
    parts = [g.id, g.label, ",".join(g.members)]
    if g.note:
        parts.append(quote(g.note))
    return " ".join(parts)


def _link_line(link: Link) -> str:
    parts = [link.id, link.src, "->", link.dst]
    if link.note:
        parts.append(quote(link.note))
    return " ".join(parts)


def serialize(board: Board) -> str:
    out = [f"{FORMAT} {board.id}", ""]
    if board.meta:
        out.append("[meta]")
        out.extend(_meta_line(k, board.meta[k]) for k in board.meta_order)
        out.append("")
    if board.brief:
        out.append("[brief]")
        out.extend(_meta_line(k, board.brief[k]) for k in board.brief_order)
        out.append("")
    if board.work:
        out.append("[work]")
        out.extend(_meta_line(k, board.work[k]) for k in board.work_order)
        out.append("")
    if board.refs:
        out.append("[refs]")
        out.extend(_ref_line(r) for r in board.refs)
        out.append("")
    if board.annots:
        out.append("[annots]")
        out.extend(_annot_line(a) for a in board.annots)
        out.append("")
    if board.groups:
        out.append("[groups]")
        out.extend(_group_line(g) for g in board.groups)
        out.append("")
    if board.links:
        out.append("[links]")
        out.extend(_link_line(link) for link in board.links)
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


# ---------------------------------------------------------------------------
# ingesting JSON (the editor and any pipeline speak this shape)
# ---------------------------------------------------------------------------

_ATTR_ORDER = ("by", "prio", "tags", "hash", "focus")


def _int(value: object, what: str, line: int = 0) -> int:
    try:
        return int(round(float(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise MoodError(line, f"{what} must be a number, got {value!r}") from None


def _one_line(value: object) -> str:
    return " ".join(str(value).split())


def from_dict(payload: dict, source: str = "<payload>") -> Board:
    """Build a :class:`Board` from the JSON shape ``moodview`` emits.

    The in-browser editor posts a model, the server turns it back into ``.mood``
    text through this function, so the *format* keeps exactly one writer. It is
    also the seam an LLM or a pipeline uses to generate a board as JSON.
    """
    if not isinstance(payload, dict):
        raise MoodError(0, "payload must be a JSON object")
    board_id = _one_line(payload.get("id") or "")
    if not _BOARD_ID_RE.match(board_id):
        raise MoodError(0, f"payload needs an id matching [a-z0-9][a-z0-9._-]* (got {board_id!r})")
    board = Board(id=board_id)

    meta = payload.get("meta") or {}
    if not isinstance(meta, dict):
        raise MoodError(0, "'meta' must be an object")
    for key, value in meta.items():
        if value in (None, ""):
            continue
        board.meta[str(key)] = _one_line(value)
        board.meta_order.append(str(key))

    brief = payload.get("brief") or {}
    if not isinstance(brief, dict):
        raise MoodError(0, "'brief' must be an object")
    for key, value in brief.items():
        if value in (None, ""):
            continue
        board.brief[str(key)] = _one_line(value)
        board.brief_order.append(str(key))

    for item in payload.get("refs") or []:
        if not isinstance(item, dict):
            raise MoodError(0, "each ref must be an object")
        ref_id = _one_line(item.get("id") or "")
        kind = _one_line(item.get("kind") or "img")
        target = _one_line(item.get("target") or item.get("raw") or item.get("src") or "")
        attrs: dict[str, str] = {}
        attrs_in = item.get("attrs")
        merged: dict = dict(attrs_in) if isinstance(attrs_in, dict) else {}
        merged.update({k: item[k] for k in _ATTR_ORDER if item.get(k) not in (None, "")})
        for key in _ATTR_ORDER:
            if key in merged and merged[key] not in (None, "", []):
                value = merged[key]
                attrs[key] = ",".join(str(v) for v in value) if isinstance(value, list) else _one_line(value)
        for key, value in merged.items():  # keep plugin/pipeline attrs, ordered last
            if str(key) in attrs or value in (None, ""):
                continue
            text = ",".join(str(v) for v in value) if isinstance(value, list) else _one_line(value)
            if text:
                attrs[str(key)] = text
        intrinsic = None
        size = item.get("size") or item.get("intrinsic")
        if isinstance(size, str) and _SIZE_RE.match(size):
            iw, ih = size.lower().split("x")
            intrinsic = (int(iw), int(ih))
        elif isinstance(size, (list, tuple)) and len(size) == 2:
            intrinsic = (_int(size[0], "size.w"), _int(size[1], "size.h"))
        board.refs.append(
            Ref(
                id=ref_id,
                kind=kind,
                x=_int(item.get("x", 0), f"ref {ref_id} x"),
                y=_int(item.get("y", 0), f"ref {ref_id} y"),
                w=max(1, _int(item.get("w", 1), f"ref {ref_id} w")),
                h=max(1, _int(item.get("h", 1), f"ref {ref_id} h")),
                target=target,
                intrinsic=intrinsic,
                attrs=attrs,
                note=_one_line(item.get("note") or ""),
                line=0,
            )
        )

    for item in payload.get("annots") or []:
        if not isinstance(item, dict):
            raise MoodError(0, "each annot must be an object")
        box = item.get("box")
        path_points: list[tuple[int, int]] = []
        if box in (None, ""):
            for point in item.get("path") or []:
                if isinstance(point, (list, tuple)) and len(point) == 2:
                    path_points.append((_int(point[0], "path x"), _int(point[1], "path y")))
        board.annots.append(
            Annot(
                id=_one_line(item.get("id") or ""),
                ref=_one_line(item.get("ref") or ""),
                box=(
                    tuple(_int(v, "annot box") for v in box)  # type: ignore[assignment]
                    if isinstance(box, (list, tuple)) and len(box) == 4
                    else None
                ),
                path=[] if box else path_points,
                note=_one_line(item.get("note") or ""),
                line=0,
            )
        )

    for item in payload.get("groups") or []:
        if not isinstance(item, dict):
            raise MoodError(0, "each group must be an object")
        members = item.get("members") or []
        if isinstance(members, str):
            members = [m for m in members.split(",") if m]
        board.groups.append(
            Group(
                id=_one_line(item.get("id") or ""),
                label=_one_line(item.get("label") or ""),
                members=[_one_line(m) for m in members],
                note=_one_line(item.get("note") or ""),
            )
        )

    for item in payload.get("links") or []:
        if not isinstance(item, dict):
            raise MoodError(0, "each link must be an object")
        board.links.append(
            Link(
                id=_one_line(item.get("id") or ""),
                src=_one_line(item.get("src") or item.get("from") or ""),
                dst=_one_line(item.get("dst") or item.get("to") or ""),
                note=_one_line(item.get("note") or ""),
            )
        )

    for ref in board.refs:
        if not _ID_RE.match(ref.id):
            raise MoodError(0, f"invalid ref id {ref.id!r} (one to eight chars, lower-case, starting with a letter)")
        if ref.kind not in REF_KINDS:
            raise MoodError(0, f"ref {ref.id!r} has unknown kind {ref.kind!r} — one of {', '.join(REF_KINDS)}")
        if not ref.target:
            raise MoodError(0, f"ref {ref.id!r} has no target")
        if ref.x < 0 or ref.y < 0:
            raise MoodError(0, f"ref {ref.id!r} sits off the canvas at @{ref.x},{ref.y}")
    seen: set[str] = set()
    for entity_id in [r.id for r in board.refs] + [a.id for a in board.annots] + [g.id for g in board.groups]:
        if entity_id in seen:
            raise MoodError(0, f"duplicate id {entity_id!r}")
        seen.add(entity_id)
    _validate(board)
    return board


def from_json_text(text: str, source: str = "<payload>") -> Board:
    """Parse ``text`` as JSON and hand it to :func:`from_dict`."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MoodError(0, f"{source}: not valid JSON ({exc.msg} at line {exc.lineno})") from None
    return from_dict(payload, source)


# ---------------------------------------------------------------------------
# projections
# ---------------------------------------------------------------------------

def brief(board: Board) -> str:
    """Token-cheap digest: what to build and what to avoid. No geometry."""
    head = board.meta.get("title") or board.id
    scope = board.meta.get("scope", "")
    out = [f"# {head}" + (f"  ({scope})" if scope else "")]
    for key in board.brief_order:
        out.append(f"{key}: {board.brief[key]}")
    if board.work:
        out.append("")
        out.append("the work (what done means here):")
        for key in board.work_order:
            out.append(f"{key}: {board.work[key]}")
    if board.refs:
        out.append("")
        out.append(f"references ({len(board.refs)}):")
        for r in board.refs:
            bits = [f"- {r.id} [{r.kind}]"]
            if r.note:
                bits.append(r.note)
            if r.kind in ("img", "url") and r.target != "-":
                bits.append(f"({r.target})")
            if r.attrs.get("tags"):
                bits.append(f"#{r.attrs['tags'].replace(',', ' #')}")
            out.append(" ".join(bits))
            for a in board.annotations_for(r.id):
                where = "box" if a.box else "path"
                out.append(f"    ! {a.note}  [{a.id} {where}]")
    if board.groups:
        out.append("")
        out.append("groups:")
        for g in board.groups:
            out.append(f"- {g.label}: {', '.join(g.members)}" + (f" — {g.note}" if g.note else ""))
    if board.links:
        out.append("")
        out.append("links:")
        for link in board.links:
            out.append(f"- {link.src} -> {link.dst}" + (f" — {link.note}" if link.note else ""))
    return "\n".join(out) + "\n"


def to_json_canvas(board: Board) -> dict:
    """Lossy bridge to JSON Canvas 1.0 so generic .canvas viewers can open a board."""
    nodes: list[dict] = []
    edges: list[dict] = []
    for r in board.refs:
        node = {
            "id": r.id,
            "x": r.x,
            "y": r.y,
            "width": r.w,
            "height": r.h,
        }
        if r.kind == "url":
            node["type"] = "link"
            node["url"] = r.target
        elif r.kind == "text":
            node["type"] = "text"
            node["text"] = r.note or r.target
        elif r.kind == "color":
            node["type"] = "text"
            node["text"] = f"{r.target} {r.note}".strip()
            node["color"] = "4"
        else:
            node["type"] = "file"
            node["file"] = r.target
        nodes.append(node)
    for g in board.groups:
        members = [r for r in board.refs if r.id in g.members]
        if not members:
            continue
        pad = 32
        x0 = min(m.x for m in members) - pad
        y0 = min(m.y for m in members) - pad
        x1 = max(m.x + m.w for m in members) + pad
        y1 = max(m.y + m.h for m in members) + pad
        nodes.insert(
            0,
            {
                "id": g.id,
                "type": "group",
                "label": g.label,
                "x": x0,
                "y": y0,
                "width": x1 - x0,
                "height": y1 - y0,
            },
        )
    for link in board.links:
        edges.append(
            {
                "id": link.id,
                "fromNode": link.src,
                "fromSide": "right",
                "toNode": link.dst,
                "toSide": "left",
                "toEnd": "arrow",
                "label": link.note or None,
            }
        )
    for a in board.annots:
        edges.append({"id": f"{a.id}-e", "fromNode": a.ref, "toNode": a.ref, "label": a.note})
    for edge in edges:
        edge.pop("label", None) if edge.get("label") is None else None
    return {"nodes": nodes, "edges": edges}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def load(path: str | Path) -> Board:
    p = Path(path)
    return parse(p.read_text(encoding="utf-8"), source=str(p))


def _cmd_validate(args: argparse.Namespace) -> int:
    board = load(args.file)
    print(
        f"ok {args.file}: {len(board.refs)} refs, {len(board.annots)} annots, "
        f"{len(board.groups)} groups, {len(board.links)} links, {Path(args.file).stat().st_size} bytes"
    )
    return 0


def _cmd_brief(args: argparse.Namespace) -> int:
    sys.stdout.write(brief(load(args.file)))
    return 0


def _cmd_json(args: argparse.Namespace) -> int:
    print(json.dumps(to_json_canvas(load(args.file)), indent=2))
    return 0


def _write_board(path: str | Path, board: Board) -> None:
    """Replace a board atomically, so a crash can never leave half a file.

    ``write_text`` truncates first and fills afterwards: kill it between the two
    and the board is gone. Writing a sibling and renaming is atomic on POSIX,
    which means the worst case is a stale board rather than no board.
    """
    target = Path(path)
    text = serialize(board)
    # the round trip is the guard: a board this module would refuse to load must
    # never leave the writer, whichever command produced it
    try:
        parse(text)
    except MoodError as err:
        raise MoodError(err.line, f"refusing to write a board that would not load: {err.message}") from err
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)


def _cmd_rm(args: argparse.Namespace) -> int:
    """Remove a ref, and everything that pointed at it by name."""
    if not Path(args.file).is_file():
        raise MoodError(0, f"no such board: {args.file}")
    board = load(args.file)
    if not board.ref(args.id):
        raise MoodError(0, f"no such ref {args.id!r}")
    board.refs = [r for r in board.refs if r.id != args.id]
    annots = [a for a in board.annots if a.ref == args.id]
    board.annots = [a for a in board.annots if a.ref != args.id]
    links = [l for l in board.links if args.id in (l.src, l.dst)]
    board.links = [l for l in board.links if args.id not in (l.src, l.dst)]
    _validate(board)
    _write_board(args.file, board)
    tail = []
    if annots:
        tail.append(f"{len(annots)} annot(s)")
    if links:
        tail.append(f"{len(links)} link(s)")
    went = f" and {', '.join(tail)}" if tail else ""
    print(f"{args.file}: removed ref {args.id}{went}")
    return 0


def _cmd_add(args: argparse.Namespace) -> int:
    if not Path(args.file).is_file():
        raise MoodError(0, f"no such board: {args.file}")
    board = load(args.file)
    if board.ref(args.id):
        raise MoodError(0, f"ref {args.id!r} already exists")
    x, y = _parse_point(args.at, "at")
    w, h = _parse_size(args.box)
    attrs: dict[str, str] = {}
    if args.by:
        attrs["by"] = args.by
    if args.prio:
        attrs["prio"] = str(args.prio)
    if args.tags:
        attrs["tags"] = args.tags
    intrinsic = _parse_size(args.size) if args.size else None
    # A `text` ref has no file: its sentence *is* the note, and the target
    # column stays `-`. The CLI takes the sentence as the positional `target`
    # (see `add --help`), so move it where the format keeps it. Writing it to
    # the target column unquoted produced a board that would not load, and the
    # clone of the reader's first five minutes died on exactly that.
    target = args.target
    note = " ".join((args.note or "").split())
    if args.kind == "text" and target != "-":
        if note:
            raise MoodError(
                0,
                "a text ref's sentence is its note; pass it once, either as the "
                "positional sentence or as --note, not both",
            )
        target, note = "-", " ".join(target.split())
    board.refs.append(
        Ref(
            id=args.id,
            kind=args.kind,
            x=x,
            y=y,
            w=w,
            h=h,
            target=target,
            intrinsic=intrinsic,
            attrs=attrs,
            note=note,
        )
    )
    _validate(board)
    _write_board(args.file, board)
    print(f"{args.file}: added ref {args.id} ({args.kind}) @{x},{y} {w}x{h}")
    return 0


def _parse_point(value: str, what: str) -> tuple[int, int]:
    m = _POINT_RE.match(value.replace(" ", "").lstrip("@"))
    if not m:
        raise MoodError(0, f"{what} must look like 120,340 (got {value!r})")
    return int(m.group(1)), int(m.group(2))


def _parse_size(value: str) -> tuple[int, int]:
    m = _SIZE_RE.match(value.replace(" ", "").lower())
    if not m:
        raise MoodError(0, f"size must look like 420x280 (got {value!r})")
    return int(m.group(1)), int(m.group(2))


def _cmd_annot(args: argparse.Namespace) -> int:
    board = load(args.file)
    if not board.ref(args.ref):
        raise MoodError(0, f"no such ref {args.ref!r} — annotate something that is on the board")
    existing = next((a for a in board.annots if a.id == args.id), None)
    if existing is not None and not args.replace:
        # A typo used to be permanent: annot refused the id and `rm` only
        # knows refs, so the only fix was hand-editing the file. Name both
        # ways out instead of leaving the author to find them.
        raise MoodError(
            0,
            f"annot {args.id!r} already exists — pass --replace to rewrite it, "
            f"or `unannot {args.file} {args.id}` to remove it",
        )
    if not args.note.strip():
        raise MoodError(0, "an annotation without words is invisible to the model — pass --note")
    box = None
    path_points: list[tuple[int, int]] = []
    if args.box:
        m = _BOX_RE.match(args.box.replace(" ", ""))
        if not m:
            raise MoodError(0, "box must be x,y,w,h in permille (0-1000), e.g. 30,150,290,180")
        box = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
        if any(v > 1000 for v in box) or box[2] == 0 or box[3] == 0:
            raise MoodError(0, "box permille values must be 0-1000 and the width/height non-zero")
    else:
        for point in args.points:
            if point in ("box", "path"):
                # `annot board a1 r1 box 30,150,290,180` reads like the format
                # line, and the old error called "box" a bad coordinate.
                raise MoodError(
                    0,
                    f"{point!r} is a shape, not a point — a box is a flag: "
                    f"annot {args.file} {args.id} {args.ref} --box 30,150,290,180 "
                    f'--note "…"',
                )
            path_points.append(_parse_point(point, "point"))
        if len(path_points) < 2:
            raise MoodError(0, "a path annotation needs at least two points: path 40,60 120,140 …")
    annot = Annot(
        id=args.id,
        ref=args.ref,
        box=box,
        path=[] if box else path_points,
        note=" ".join(args.note.split()),
    )
    if existing is not None:
        annot.line = existing.line
        board.annots[board.annots.index(existing)] = annot
    else:
        board.annots.append(annot)
    _validate(board)
    _write_board(args.file, board)
    verb = "rewrote" if existing is not None else "added annot"
    print(f"{args.file}: {verb} {args.id} on {args.ref} ({'box' if box else f'{len(path_points)} points'})")
    return 0


def _cmd_unannot(args: argparse.Namespace) -> int:
    board = load(args.file)
    match = [a for a in board.annots if a.id == args.id]
    if not match:
        raise MoodError(0, f"no such annot {args.id!r} on {args.file}")
    board.annots.remove(match[0])
    _validate(board)
    _write_board(args.file, board)
    print(f"{args.file}: removed annot {args.id}")
    return 0


def _meaning(board: Board) -> tuple:
    """A board's content, with source line numbers dropped so two parses compare.

    ``fmt`` needs to know that a rewritten file still *says* the same thing; the
    line a ref happened to sit on is the one field that is allowed to move.
    """
    return (
        board.id,
        tuple(board.meta.items()),
        tuple(board.brief.items()),
        tuple(
            (r.id, r.kind, r.x, r.y, r.w, r.h, r.target, r.intrinsic,
             tuple(sorted(r.attrs.items())), r.note)
            for r in board.refs
        ),
        tuple((a.id, a.ref, a.box, tuple(a.path), a.note) for a in board.annots),
        tuple((g.id, g.label, tuple(g.members), g.note) for g in board.groups),
        tuple((link.id, link.src, link.dst, link.note) for link in board.links),
    )


def _cmd_fmt(args: argparse.Namespace) -> int:
    path = Path(args.file)
    current = path.read_text(encoding="utf-8")
    board = parse(current, source=str(path))
    canonical = serialize(board)
    if args.check:
        if canonical != current:
            print(f"not canonical: {path}", file=sys.stderr)
            return 1
        print(f"canonical: {path}")
        return 0
    if canonical == current:
        print(f"unchanged {path}")
        return 0
    # A rewrite is only safe when text and model agree in both directions: the
    # new text must mean what the board meant, and the board rebuilt from it must
    # mean what the text says. Without this gate `fmt` printed "rewrote", exited
    # 0 and quietly dropped padded or quoted meta values.
    try:
        reread = parse(canonical, source=str(path))
    except MoodError as err:
        print(
            f"refusing to rewrite {path}: the formatted board would not load "
            f"({err.message}) — nothing was changed",
            file=sys.stderr,
        )
        return 1
    if _meaning(reread) != _meaning(board) or serialize(reread) != canonical:
        print(
            f"refusing to rewrite {path}: formatting would change what the board "
            f"says — nothing was changed",
            file=sys.stderr,
        )
        return 1
    backup = path.with_suffix(path.suffix + ".bak")
    backup.write_text(current, encoding="utf-8")
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(canonical, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()  # os.replace consumed it on success; never leave a .tmp
        except OSError:
            pass  # a leftover .tmp is noise; masking the write error would be a lie
    print(f"rewrote {path} (previous version kept as {backup.name})")
    return 0


def _cmd_new(args: argparse.Namespace) -> int:
    if not _BOARD_ID_RE.match(args.id):
        # "moodfmt new \"My board\"" used to write mood/1 My board, which the very
        # next command refused to open: a file the tool cannot read is not a board
        print(
            f"moodfmt: {args.id!r} is not a board id — ids are lowercase letters, digits, "
            "'.', '_' or '-'.\n"
            f"  try: moodfmt new my-board --title {args.id!r}",
            file=sys.stderr,
        )
        return 2
    board = Board(id=args.id)
    if args.title:
        board.meta["title"] = args.title
        board.meta_order.append("title")
    if args.scope:
        board.meta["scope"] = args.scope
        board.meta_order.append("scope")
    board.brief["intent"] = args.intent or "TODO one sentence: what this board is for"
    board.brief_order.append("intent")
    path = Path(args.out or f"{args.id}{SUFFIX}")
    if path.exists() and not args.force:
        # an unguarded write here once replaced a real board with an empty one,
        # and the only copy was whatever git happened to hold
        print(
            f"{path}: already exists — refusing to replace a board with an empty one "
            f"(pass --force if that is really what you want)",
            file=sys.stderr,
        )
        return 1
    _write_board(path, board)
    print(path)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="moodfmt", description="Validate, format and project .mood moodboards.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("validate", help="parse and validate a board")
    p.add_argument("file")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("brief", help="print the geometry-free digest an agent builds from")
    p.add_argument("file")
    p.set_defaults(func=_cmd_brief)

    p = sub.add_parser("json", help="export a lossy JSON Canvas 1.0 document")
    p.add_argument("file")
    p.set_defaults(func=_cmd_json)

    p = sub.add_parser("fmt", help="rewrite a board in canonical form")
    p.add_argument("file")
    p.add_argument("--check", action="store_true", help="exit 1 instead of writing when not canonical")
    p.set_defaults(func=_cmd_fmt)

    p = sub.add_parser("new", help="create an empty board")
    p.add_argument("id")
    p.add_argument("--title")
    p.add_argument("--scope")
    p.add_argument("--intent")
    p.add_argument("--out")
    p.add_argument("--force", action="store_true", help="replace an existing file")
    p.set_defaults(func=_cmd_new)

    p = sub.add_parser("add", help="append a reference (typed, no editor needed)")
    p.add_argument("file")
    p.add_argument("id")
    p.add_argument("kind", choices=REF_KINDS)
    p.add_argument("at", help="x,y in canvas units")
    p.add_argument("box", help="w x h in canvas units, e.g. 420x280")
    p.add_argument("target", help="image path/URL, note text, or colour")
    p.add_argument("--note", help="what this reference is for")
    p.add_argument("--by", default="human", help="human | llm | <agent>")
    p.add_argument("--prio", type=int, choices=(1, 2, 3, 4))
    p.add_argument("--tags", help="comma list, e.g. light,type")
    p.add_argument("--size", help="intrinsic pixel size iwxih, e.g. 1200x800")
    p.set_defaults(func=_cmd_add)

    p = sub.add_parser("rm", help="remove a reference and whatever pointed at it")
    p.add_argument("file")
    p.add_argument("id")
    p.set_defaults(func=_cmd_rm)

    p = sub.add_parser("annot", help="annotate a reference with words (box or path)")
    p.add_argument("file")
    p.add_argument("id")
    p.add_argument("ref")
    p.add_argument("points", nargs="*", help="x,y points in permille, for a path annotation")
    p.add_argument("--box", help="x,y,w,h in permille — a rectangle on the image")
    p.add_argument("--note", required=True, help="the words the model reads")
    p.add_argument("--replace", action="store_true", help="rewrite an existing annotation instead of refusing")
    p.set_defaults(func=_cmd_annot)

    p = sub.add_parser("unannot", help="remove one annotation, leaving its reference alone")
    p.add_argument("file")
    p.add_argument("id")
    p.set_defaults(func=_cmd_unannot)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except MoodError as exc:
        print(f"{args.file if hasattr(args, 'file') else args.id}: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
