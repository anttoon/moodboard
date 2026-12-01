"""Three-way merge for ``.mood`` boards.

The board is the meeting point of two authors: a human annotating in the
editor, and a model adding refs to the file. When both write, the editor used
to offer only "drop mine" or "overwrite theirs" — one side's work always died.
This module makes both land.

It merges at field granularity, keyed by entity id, because the format is one
line per entity and ids are stable:

* a field only one side changed takes that side's value;
* a field both sides set to the same value is simply that value;
* a field both sides changed differently is a **clash**: mine (the human in
  front of the screen) wins by default, the clash is reported, never hidden,
  and a caller may name any clash ``"<where>|<field>"`` in ``prefer`` to hand
  that one field to the other author instead — or prefix the same key with
  ``"!"`` to hold onto mine where the default would yield (a delete against
  their edit). A merge becomes negotiable without ever becoming lossy by
  accident;
* an entity deleted by one side and untouched by the other is deleted; deleted
  by one and edited by the other survives as an edit, reported as a conflict;
* entities added by either side are kept, in a deterministic order.

``merge_texts`` returns the merged board *and* the notes behind it, so a caller
can tell the user exactly what happened rather than "merged".
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import moodfmt

# section name -> the dataclass behind one line of that section
SECTIONS: tuple[tuple[str, type], ...] = (
    ("refs", moodfmt.Ref),
    ("annots", moodfmt.Annot),
    ("groups", moodfmt.Group),
    ("links", moodfmt.Link),
)


@dataclass
class Clash:
    """One field both authors changed, and which way this merge settled it.

    ``key`` (``"ref r2|y"``) is what a caller sends back in ``prefer`` to flip
    the decision, so the dialog can offer "take theirs" per clash instead of
    an all-or-nothing choice. ``"!" + key`` is the opposite answer: keep mine
    even where this merge would have yielded.
    """

    where: str
    field: str
    mine: str
    theirs: str
    took: str = "mine"
    note: str = ""

    @property
    def key(self) -> str:
        return f"{self.where}|{self.field}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "where": self.where,
            "field": self.field,
            "mine": self.mine,
            "theirs": self.theirs,
            "took": self.took,
            "note": self.note,
        }


@dataclass
class _Ctx:
    """The running story of one merge: clashes, notes, and what the caller wanted."""

    prefer: frozenset[str] = frozenset()
    conflicts: list[str] = field(default_factory=list)
    settled: list[str] = field(default_factory=list)
    clashes: list[Clash] = field(default_factory=list)

    def clash(
        self,
        where: str,
        name: str,
        what: str,
        mine: Any,
        theirs: Any,
        *,
        theirs_default: bool = False,
    ) -> bool:
        """Record a clash. Returns True when the other author's value wins.

        ``None`` means "that side has no value here" (a delete against an edit),
        which gets a sentence that does not pretend a comparison happened.
        """
        key = f"{where}|{name}"
        chosen = key in self.prefer
        forced_mine = f"!{key}" in self.prefer
        theirs_wins = (theirs_default or chosen) and not forced_mine
        self.clashes.append(
            Clash(where=where, field=name,
                  mine="—" if mine is None else _show(mine),
                  theirs="—" if theirs is None else _show(theirs),
                  took="theirs" if theirs_wins else "mine", note=what)
        )
        if mine is None:
            sentence = f"{where}: {what} — took theirs ({_show(theirs)})"
        elif theirs is None:
            sentence = f"{where}: {what} — kept mine ({_show(mine)})"
        elif theirs_wins:
            sentence = f"{where}: {what} — took theirs ({_show(theirs)}) over mine ({_show(mine)})"
        else:
            sentence = f"{where}: {what} — kept mine ({_show(mine)}) over theirs ({_show(theirs)})"
        # a clash the caller explicitly decided is recorded, but it is no longer open
        (self.settled if (chosen or forced_mine) else self.conflicts).append(sentence)
        return theirs_wins


@dataclass
class MergeResult:
    """A merged board plus the honest story of how it got there."""

    board: moodfmt.Board
    conflicts: list[str] = field(default_factory=list)
    """Every place both sides changed the same field, sentence per clash."""

    settled: list[str] = field(default_factory=list)
    """Clashes the caller decided explicitly — resolved, so not open conflicts."""

    clashes: list[Clash] = field(default_factory=list)
    """The same clashes, structured, so a dialog can offer a choice per field."""

    landed: dict[str, int] = field(default_factory=dict)
    """Entity counts in the merged board, e.g. ``{"refs": 12, "annots": 5}``."""

    taken_from_disk: int = 0
    """How many fields came from the other author's version."""

    added_from_disk: int = 0
    """Entities that exist only in theirs and survived into the merged board."""

    added_by_me: int = 0
    """Entities that exist only in mine and survived into the merged board."""

    @property
    def clean(self) -> bool:
        return not self.conflicts


def _norm(value: Any) -> Any:
    """A comparable form: dicts and lists become hashable-ish copies."""
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, (list, tuple)):
        return tuple(_norm(v) for v in value)
    return value


def _values(obj: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f in dataclasses.fields(obj):
        if f.name == "line":
            continue  # a line number is a fact about the file, not the board
        out[f.name] = _norm(getattr(obj, f.name))
    return out


def _show(value: Any) -> str:
    if isinstance(value, tuple):
        return ",".join(str(v) for v in value)
    if isinstance(value, dict):
        return " ".join(f"{k}={v}" for k, v in value.items())
    return str(value)


def _merge_dict(
    base: dict[str, str],
    mine: dict[str, str],
    theirs: dict[str, str],
    label: str,
    ctx: _Ctx,
) -> tuple[dict[str, str], int]:
    """Key-level merge of a small string map (``attrs``, ``meta``, ``brief``)."""
    out: dict[str, str] = {}
    taken = 0
    for key in list(base) + [k for k in mine if k not in base] + [k for k in theirs if k not in base]:
        b, m, t = base.get(key), mine.get(key), theirs.get(key)
        if m == t:
            if m is not None:
                out[key] = m
        elif m == b:
            if t is not None:
                out[key] = t
                taken += 1
            # both removed it only when t is None too, handled by m == t above
        elif t == b:
            if m is not None:
                out[key] = m
        elif m is None:
            # I removed it, they changed it: the change is newer than my delete
            if ctx.clash(label, key, f"dropped `{key}` here but it was changed there", None, t,
                         theirs_default=True):
                out[key] = t  # type: ignore[assignment]
                taken += 1
        elif t is None:
            if ctx.clash(label, key, f"dropped `{key}` there but it was changed here", m, None):
                taken += 1
            else:
                out[key] = m
        elif ctx.clash(label, key, f"`{key}` differs", m, t):
            taken += 1
            out[key] = t
        else:
            out[key] = m
    return out, taken


def _merge_one(
    base: Any,
    mine: Any,
    theirs: Any,
    label: str,
    ctx: _Ctx,
) -> tuple[Any | None, int]:
    """Merge one entity. Returns (entity or None if it should not exist, taken)."""
    if mine is None and theirs is None:
        return None, 0
    b = _values(base) if base is not None else None
    if mine is None or theirs is None:
        survivor = theirs if mine is None else mine
        survivor_is_theirs = mine is None
        sv = _values(survivor)
        if b is not None and sv == b:
            # the other side deleted an entity nobody changed: the delete stands
            return None, 0
        if b is None:
            # added by one side only
            return survivor, 0
        if survivor_is_theirs:
            if ctx.clash(label, "*", "deleted here but changed there",
                         None, _show(target_of(sv)), theirs_default=True):
                return survivor, 1
            return None, 1
        if ctx.clash(label, "*", "deleted there but changed here",
                     _show(target_of(sv)), None):
            return None, 1
        return survivor, 0

    mv, tv = _values(mine), _values(theirs)
    merged: dict[str, Any] = {}
    taken = 0
    for name, bv in (b or mv).items():
        if name not in mv or name not in tv:
            continue
        m, t = mv[name], tv[name]
        if name == "attrs":
            merged[name], n = _merge_dict(
                (bv if isinstance(bv, dict) else {}), m, t, f"{label} attrs", ctx
            )
            taken += n
        elif m == t:
            merged[name] = m
        elif b is not None and m == bv:
            merged[name] = t
            taken += 1
        elif b is not None and t == bv:
            merged[name] = m
        elif ctx.clash(label, name, f"{name} differs", m, t):
            taken += 1
            merged[name] = t
        else:
            merged[name] = m
    merged["line"] = getattr(mine, "line", 0)
    try:
        return type(mine)(**merged), taken
    except TypeError:  # pragma: no cover — only if the dataclass gains a positional field
        return mine, taken


def target_of(values: dict[str, Any]) -> str:
    for key in ("target", "note", "label", "ref"):
        if values.get(key):
            return str(values[key])
    return values.get("id", "")


def _section(
    name: str,
    base: Sequence[Any],
    mine: Sequence[Any],
    theirs: Sequence[Any],
    out: list[Any],
    ctx: _Ctx,
) -> int:
    """Merge one section in place, keeping base order then additions."""
    bmap = {e.id: e for e in base}
    mmap = {e.id: e for e in mine}
    tmap = {e.id: e for e in theirs}
    order: list[str] = []
    for e in base:
        order.append(e.id)
    for e in list(mine) + list(theirs):
        if e.id not in order:
            order.append(e.id)
    taken = 0
    for eid in order:
        merged, n = _merge_one(bmap.get(eid), mmap.get(eid), tmap.get(eid), f"{name[:-1]} {eid}", ctx)
        taken += n
        if merged is not None:
            out.append(merged)
    return taken


def _order(base: Iterable[str], mine: Iterable[str], theirs: Iterable[str], kept: dict[str, str]) -> list[str]:
    order: list[str] = []
    for key in list(base) + list(mine) + list(theirs):
        if key in kept and key not in order:
            order.append(key)
    return order


def merge(
    base: moodfmt.Board,
    mine: moodfmt.Board,
    theirs: moodfmt.Board,
    prefer: Iterable[str] = (),
) -> MergeResult:
    """Merge three parsed boards. ``mine`` is the author in front of the screen.

    ``prefer`` names clashes (``"ref r2|y"``) to settle the other way, so a
    dialog can hand one field to the other author without re-running the merge
    by hand or losing that author's other work.
    """
    ctx = _Ctx(prefer=frozenset(prefer))
    if mine.id != theirs.id:
        # merging two different boards field by field would produce a third
        # board that exists on neither side; refuse instead of inventing one
        raise moodfmt.MoodError(
            0,
            f"the page is board {mine.id!r} but the file on disk is {theirs.id!r} "
            "— these are different boards, so nothing was merged",
        )
    board = moodfmt.Board(id=mine.id)
    taken = 0

    for attr in ("meta", "brief"):
        merged, n = _merge_dict(
            getattr(base, attr), getattr(mine, attr), getattr(theirs, attr), f"[{attr}]", ctx
        )
        taken += n
        setattr(board, attr, merged)
        order_attr = f"{attr}_order"
        setattr(
            board,
            order_attr,
            _order(getattr(base, order_attr), getattr(mine, order_attr), getattr(theirs, order_attr), merged),
        )

    for name, _cls in SECTIONS:
        out: list[Any] = []
        taken += _section(
            name,
            getattr(base, name),
            getattr(mine, name),
            getattr(theirs, name),
            out,
            ctx,
        )
        setattr(board, name, out)

    _prune_dangling(board, ctx)
    moodfmt._validate(board)

    landed = {name: len(getattr(board, name)) for name, _ in SECTIONS}

    # an entity only one author has is an *addition*, not a merge — count it so
    # the notice can say whose work landed instead of listing only field counts
    added_from_disk = added_by_me = 0
    for name, _cls in SECTIONS:
        merged_ids = {e.id for e in getattr(board, name)}
        mine_ids = {e.id for e in getattr(mine, name)}
        theirs_ids = {e.id for e in getattr(theirs, name)}
        added_from_disk += len(merged_ids & (theirs_ids - mine_ids))
        added_by_me += len(merged_ids & (mine_ids - theirs_ids))
    for attr in ("meta", "brief"):
        merged_keys = set(getattr(board, attr))
        mine_keys = set(getattr(mine, attr))
        theirs_keys = set(getattr(theirs, attr))
        added_from_disk += len(merged_keys & (theirs_keys - mine_keys))
        added_by_me += len(merged_keys & (mine_keys - theirs_keys))

    return MergeResult(
        board=board,
        conflicts=ctx.conflicts,
        settled=ctx.settled,
        clashes=ctx.clashes,
        landed=landed,
        taken_from_disk=taken,
        added_from_disk=added_from_disk,
        added_by_me=added_by_me,
    )


def _prune_dangling(board: moodfmt.Board, ctx: _Ctx) -> None:
    """A merge can orphan an annot or link whose ref was deleted on the other side."""
    ref_ids = {r.id for r in board.refs}
    kept_annots = []
    for a in board.annots:
        if a.ref in ref_ids:
            kept_annots.append(a)
        else:
            ctx.conflicts.append(f"annot {a.id}: its ref {a.ref} was deleted — annotation dropped")
    board.annots = kept_annots
    kept_links = []
    for l in board.links:
        if l.src in ref_ids and l.dst in ref_ids:
            kept_links.append(l)
        else:
            gone = l.src if l.src not in ref_ids else l.dst
            ctx.conflicts.append(f"link {l.src}→{l.dst}: its ref {gone} was deleted — link dropped")
    board.links = kept_links
    for g in board.groups:
        g.members = [m for m in g.members if m in ref_ids]


def merge_texts(
    base_text: str,
    mine_text: str,
    theirs_text: str,
    prefer: Iterable[str] = (),
) -> MergeResult:
    """Merge three ``.mood`` documents as text."""
    base = moodfmt.parse(base_text, "base")
    mine = moodfmt.parse(mine_text, "mine")
    theirs = moodfmt.parse(theirs_text, "theirs")
    return merge(base, mine, theirs, prefer)


__all__ = ["Clash", "MergeResult", "merge", "merge_texts", "SECTIONS"]
