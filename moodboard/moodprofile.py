"""Profiles: declarative constraints on a board, applied by anyone.

A profile is a text file beside the design, not a service. This module holds the
only implementation of the rule grammar; `moodreview` and `tools/check.py` are
two front doors onto it.

    .moodprofile invitation@1
    [require]
    note   all   "a ref without words is a picture"
    [forbid]
    tag    gradient   "the 2021 tell; we ship flat colour"
    [lenses]
    mute   tells@2026.11 T02   "half this board is deliberately seeded by the model"

``[lenses]`` holds mutes and nothing else. A mute silences one finding from one
lens pack and never touches a require or forbid rule: the gate is the profile, and
a mute cannot reach it however it is written.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import moodfmt  # noqa: E402

PROFILE_FORMAT = ".moodprofile"
PROFILE_VERSION = 1  # what this engine implements; a profile may not claim more


# ---------------------------------------------------------------------------
# profiles: declarative rules, no code
# ---------------------------------------------------------------------------


@dataclass
class Rule:
    """One line of a profile: ``require refs >= 6 "because"``."""

    section: str  # require | forbid
    what: str  # refs | colors | tags.anti | note | by.human | tag | kind | target | word | phrase
    op: str  # >= <= = (only for `require`)
    value: str
    reason: str
    line: int
    source: str = PROFILE_FORMAT

    def describe(self) -> str:
        if self.section == "forbid":
            return f"forbid {self.what} {self.value}"
        if self.section == "mute":
            return f"mute {self.what} {self.value}"
        return " ".join(p for p in ("require", self.what, self.op, self.value) if p)


def parse_profile(text: str, source: str = PROFILE_FORMAT) -> list[Rule]:
    """Parse a ``.moodprofile``. Unknown shapes are errors, not warnings."""
    rules: list[Rule] = []
    section = "require"
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith(PROFILE_FORMAT):
            _check_version(line, n, source)
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            if section not in {"require", "forbid", "lenses"}:
                raise moodfmt.MoodError(
                    n,
                    f"unknown section {section!r} — a profile has [require], [forbid] and [lenses]",
                    source,
                )
            continue
        tokens, reason = _split_reason(line)
        if not tokens:
            continue
        here = section
        if tokens[0] in {"require", "forbid", "mute"}:
            here, tokens = tokens[0], tokens[1:]
        if here == "mute":
            if section != "lenses":
                raise moodfmt.MoodError(n, 'a mute belongs under [lenses], not under [' + section + ']', source)
            if len(tokens) != 2:
                raise moodfmt.MoodError(n, 'a mute line is: <lens@version> <rule> "reason"', source)
            lens, rule = tokens
            if "@" not in lens:
                raise moodfmt.MoodError(n, f"mute {lens!r} needs a version — write lens@version", source)
            if not reason:
                raise moodfmt.MoodError(n, "a mute needs a reason: two words now save an argument later", source)
            rules.append(Rule("mute", lens, "", rule, reason, n, source))
            continue
        if here == "require":
            if len(tokens) == 2:
                what, op, value = tokens[0], "", tokens[1]
                if tokens[0] != "note":
                    raise moodfmt.MoodError(
                        n,
                        f"a comparison needs a value — write `{tokens[0]} >= 3`; `{tokens[0]} {tokens[1]}` is not a rule",
                        source,
                    )
            elif len(tokens) == 3:
                what, op, value = tokens
            else:
                raise moodfmt.MoodError(n, 'a require line is: <what> [<op>] <value> "reason"', source)
            if op and op not in {">=", "<=", "="}:
                raise moodfmt.MoodError(n, f"unknown comparison {op!r} — use >=, <= or =", source)
            rules.append(Rule("require", what, op, value, reason, n, source))
        else:
            if len(tokens) != 2:
                raise moodfmt.MoodError(n, 'a forbid line is: <what> <value> "reason"', source)
            what, value = tokens
            rules.append(Rule("forbid", what, "", value, reason, n, source))
    if not rules:
        raise moodfmt.MoodError(0, "profile has no rules; an empty profile constrains nothing", source)
    return rules


def _check_version(header: str, line_no: int, source: str) -> None:
    """Refuse a grammar we do not implement, instead of half-applying it."""
    _, _, name = header.partition(" ")
    name = name.strip()
    if "@" not in name:
        return  # `.moodprofile` alone: unversioned, assumed v1
    _, _, version = name.rpartition("@")
    if not version.isdigit():
        raise moodfmt.MoodError(line_no, f"profile version {version!r} must be a whole number, e.g. brand@1", source)
    if int(version) > PROFILE_VERSION:
        raise moodfmt.MoodError(
            line_no,
            f"profile {name} is newer than this engine ({PROFILE_VERSION}) — upgrade the tools instead of guessing",
            source,
        )


def _split_reason(line: str) -> tuple[list[str], str]:
    """Split ``a b c "reason here"`` into tokens and the reason string."""
    stripped = line.rstrip()
    first = stripped.find('"')
    if first != -1 and stripped.endswith('"') and stripped.rfind('"') > first:
        return stripped[:first].split(), stripped[first + 1 : -1]
    return stripped.split(), ""


# ---------------------------------------------------------------------------
# checking
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    line: int
    rule: str
    subject: str
    message: str
    severity: str = "error"


def _metric(board: moodfmt.Board, what: str) -> tuple[int, str]:
    refs = board.refs
    if what == "refs":
        return len(refs), "refs"
    if what == "colors":
        return sum(1 for r in refs if r.kind == "color"), "colour refs"
    if what == "images":
        return sum(1 for r in refs if r.kind == "image"), "image refs"
    if what == "groups":
        return len(board.groups), "groups"
    if what.startswith("tags."):
        tag = what.split(".", 1)[1]
        return sum(1 for r in refs if tag in r.tags), f"refs tagged {tag!r}"
    if what.startswith("by."):
        who = what.split(".", 1)[1]
        return sum(1 for r in refs if r.by == who), f"refs placed by {who!r}"
    raise moodfmt.MoodError(0, f"unknown metric {what!r} in profile rule")


def _compare(count: int, op: str, value: str) -> bool:
    try:
        target = float(value)
    except ValueError as exc:
        raise moodfmt.MoodError(0, f"profile value {value!r} is not a number") from exc
    return {">=": count >= target, "<=": count <= target, "=": count == target}[op]


def check(board: moodfmt.Board, rules: list[Rule]) -> list[Finding]:
    """Apply a profile to a parsed board. Deterministic, no I/O, no network."""
    findings: list[Finding] = []
    for rule in rules:
        if rule.section == "mute":
            continue  # mutes belong to the lens layer; the gate never reads them
        if rule.section == "require":
            if rule.what == "note":
                targets = board.refs if rule.value in {"all", "refs", "every-ref"} else []
                if rule.value in {"all", "groups"}:
                    targets = list(targets) + list(board.groups)
                for r in targets:
                    if not r.note:
                        findings.append(Finding(r.line, rule.describe(), r.id, _why(rule, f"{r.id} has no note")))
                continue
            try:
                count, noun = _metric(board, rule.what)
                passes = _compare(count, rule.op, rule.value)
            except moodfmt.MoodError:
                raise moodfmt.MoodError(
                    rule.line,
                    f"unknown metric {rule.what!r} in a require rule — this gate counts refs, colors, "
                    f"images, groups, tags.<tag> and by.<who>; it cannot measure {rule.what!r} (a ratio, "
                    f"a size, a weight), because a board is text and these tools never render it",
                    rule.source,
                ) from None
            if not passes:
                findings.append(
                    Finding(0, rule.describe(), rule.what, _why(rule, f"{noun} is {count}, needs {rule.op} {rule.value}"))
                )
        else:  # forbid
            if rule.what == "tag":
                for r in board.refs:
                    if rule.value in r.tags:
                        findings.append(Finding(r.line, rule.describe(), r.id, _why(rule, f"{r.id} is tagged {rule.value!r}")))
            elif rule.what == "kind":
                for r in board.refs:
                    if r.kind == rule.value:
                        findings.append(Finding(r.line, rule.describe(), r.id, _why(rule, f"{r.id} is a {rule.value}")))
            elif rule.what == "target":
                for r in board.refs:
                    if rule.value.lower() in r.target.lower():
                        findings.append(Finding(r.line, rule.describe(), r.id, _why(rule, f"{r.id} points at {r.target}")))
            elif rule.what == "brief":
                as_text = " ".join(board.brief.values())
                if rule.value.lower() in as_text.lower():
                    key = next(k for k, v in board.brief.items() if rule.value.lower() in v.lower())
                    findings.append(Finding(0, rule.describe(), key, _why(rule, f"the brief says {rule.value!r}")))
            elif rule.what == "phrase":
                for key, value in list(board.brief.items()) + list(board.work.items()):
                    if rule.value.lower() in value.lower():
                        findings.append(
                            Finding(0, rule.describe(), key, _why(rule, f"the {key} says {rule.value!r}: {value!r}"))
                        )
            elif rule.what == "word":
                for r in board.refs:
                    if rule.value.lower() in r.note.lower():
                        findings.append(Finding(r.line, rule.describe(), r.id, _why(rule, f"{r.id}'s note says {rule.value!r}")))
            else:
                raise moodfmt.MoodError(rule.line, f"cannot forbid {rule.what!r}", rule.source)
    # Ordered by position then rule: two runs over the same board must produce
    # the same lines in the same order, or diffs and comments stop being stable.
    findings.sort(key=lambda f: (f.line, f.rule))
    return findings


def mutes(rules: list[Rule]) -> dict[tuple[str, str], str]:
    """``(lens address, rule) -> reason`` for the mutes a profile declares.

    Returned rather than applied here, because this module knows how to read a
    profile, not which lens packs the reviewer happened to install.
    """
    return {(r.what, r.value): r.reason for r in rules if r.section == "mute"}


def evaluate(board: moodfmt.Board, rules: list[Rule]) -> list[Finding]:
    """Return the findings for one board. Pure: no I/O, no printing, no exit codes."""
    return check(board, rules)


def _why(rule: Rule, fact: str) -> str:
    return f"{fact} — {rule.reason}" if rule.reason else fact


def format_finding(path: str, f: Finding) -> str:
    where = f"{path}:{f.line}" if f.line else path
    return f"{where}: {f.rule} [{f.subject}] {f.message}"
