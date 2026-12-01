"""Review a moodboard the way you review code.

A `.mood` board is text, so the review infrastructure a team already has —
branches, pull requests, side-by-side diffs, required checks, inline comments,
approvals — already applies to it. This module is the thin piece that was
missing: a profile checker that fails like a compiler, and a packet generator
that renders what a bot would post on a pull request.

    moodreview.py check board.mood --profile design/brand.moodprofile
    moodreview.py packet old.mood new.mood --profile design/brand.moodprofile \\
        --file boards/invitation.mood -o packet.html

Exit codes: 0 = clean, 1 = findings, 2 = usage or parse error. That is what a
CI step needs and all it needs: no service, no account, no API key.
"""

from __future__ import annotations

import argparse
import difflib
import html
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import moodfmt  # noqa: E402

PROFILE_FORMAT = ".moodprofile"


# ---------------------------------------------------------------------------
# profiles: declarative rules, no code
# ---------------------------------------------------------------------------


@dataclass
class Rule:
    """One line of a profile: ``require refs >= 6 "because"``."""

    section: str  # require | forbid
    what: str  # refs | colors | tags.anti | note | by.human | tag | kind | target
    op: str  # >= <= = (only for `require`)
    value: str
    reason: str
    line: int
    source: str = PROFILE_FORMAT

    def describe(self) -> str:
        if self.section == "forbid":
            return f"forbid {self.what} {self.value}"
        return f"require {self.what} {self.op} {self.value}"


def parse_profile(text: str, source: str = PROFILE_FORMAT) -> list[Rule]:
    """Parse a ``.moodprofile``. Unknown shapes are errors, not warnings."""
    rules: list[Rule] = []
    section = "require"
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith(PROFILE_FORMAT):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            if section not in {"require", "forbid"}:
                raise moodfmt.MoodError(n, f"unknown section {section!r} — a profile has [require] and [forbid]", source)
            continue
        tokens, reason = _split_reason(line)
        if not tokens:
            continue
        here = section
        if tokens[0] in {"require", "forbid"}:
            here, tokens = tokens[0], tokens[1:]
        if here == "require":
            if len(tokens) == 2:
                what, op, value = tokens[0], "", tokens[1]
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
        if rule.section == "require":
            if rule.what == "note":
                targets = board.refs if rule.value in {"all", "refs", "every-ref"} else []
                if rule.value in {"all", "groups"}:
                    targets = list(targets) + list(board.groups)
                for r in targets:
                    if not r.note:
                        findings.append(Finding(r.line, rule.describe(), r.id, _why(rule, f"{r.id} has no note")))
                continue
            count, noun = _metric(board, rule.what)
            if not _compare(count, rule.op, rule.value):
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
            elif rule.what == "word":
                for r in board.refs:
                    if rule.value.lower() in r.note.lower():
                        findings.append(Finding(r.line, rule.describe(), r.id, _why(rule, f"{r.id}'s note says {rule.value!r}")))
            else:
                raise moodfmt.MoodError(rule.line, f"cannot forbid {rule.what!r}", rule.source)
    return findings


def _why(rule: Rule, fact: str) -> str:
    return f"{fact} — {rule.reason}" if rule.reason else fact


def format_finding(path: str, f: Finding) -> str:
    where = f"{path}:{f.line}" if f.line else path
    return f"{where}: {f.rule} [{f.subject}] {f.message}"


# ---------------------------------------------------------------------------
# structural diff: what changed, in design terms
# ---------------------------------------------------------------------------

_FIELDS = ("kind", "target", "note", "x", "y", "w", "h")


@dataclass
class Change:
    kind: str  # added | removed | edited | moved | regrouped | rewrote
    ref_id: str
    detail: str


@dataclass
class Diff:
    changes: list[Change] = field(default_factory=list)
    brief: list[Change] = field(default_factory=list)
    order: bool = False

    def summary(self) -> str:
        counts: dict[str, int] = {}
        for c in self.changes + self.brief:
            counts[c.kind] = counts.get(c.kind, 0) + 1
        return ", ".join(f"{n} {k}" for k, n in sorted(counts.items())) or "no structural change"


def structural_diff(old: moodfmt.Board, new: moodfmt.Board) -> Diff:
    d = Diff()
    old_refs = {r.id: r for r in old.refs}
    new_refs = {r.id: r for r in new.refs}
    for rid, r in new_refs.items():
        if rid not in old_refs:
            d.changes.append(Change("added", rid, f"{r.kind} {r.target}" if r.target != "-" else f"{r.kind} card"))
    for rid, r in old_refs.items():
        if rid not in new_refs:
            d.changes.append(Change("removed", rid, f"{r.kind} {r.target}"))
    for rid, r in new_refs.items():
        o = old_refs.get(rid)
        if o is None:
            continue
        label = {"kind": "kind", "target": "colour" if r.kind == "color" else "target", "note": "note", "tags": "tags", "by": "by"}
        words = []
        for f in ("kind", "target", "note", "tags", "by"):
            a, b = getattr(o, f), getattr(r, f)
            if a == b:
                continue
            if f == "tags":
                a, b = ",".join(a), ",".join(b)
            words.append(f"{label[f]} {a!r} → {b!r}")
        if (o.x, o.y) != (r.x, r.y):
            words.append(f"moved to {r.x},{r.y}")
        if (o.w, o.h) != (r.w, r.h):
            words.append(f"resized to {r.w}x{r.h}")
        if words:
            kind = "moved" if all(w.startswith(("moved", "resized")) for w in words) else "edited"
            d.changes.append(Change(kind, rid, "; ".join(words)))
    kept_old = [r.id for r in old.refs if r.id in new_refs]
    kept_new = [r.id for r in new.refs if r.id in old_refs]
    d.order = kept_old != kept_new
    for key in sorted(set(old.brief) | set(new.brief)):
        before, after = old.brief.get(key, ""), new.brief.get(key, "")
        if before != after:
            d.brief.append(Change("rewrote" if before else "added", key, "brief"))
    for g_old, g_new in zip(old.groups, new.groups):
        if (g_old.label, g_old.members) != (g_new.label, g_new.members):
            d.changes.append(Change("regrouped", g_new.id, f"{g_old.label} → {g_new.label}"))
    return d


# ---------------------------------------------------------------------------
# the packet a bot would post
# ---------------------------------------------------------------------------


def render_boards(old_path: Path, new_path: Path) -> tuple[str, str]:
    """Render both versions to self-contained HTML via moodview."""
    outs = []
    for p in (old_path, new_path):
        tmp = Path(tempfile.mkdtemp()) / "board.html"
        subprocess.run(
            [sys.executable, str(HERE / "moodview.py"), str(p), "-o", str(tmp), "--mode", "static"],
            check=True,
            capture_output=True,
        )
        outs.append(tmp.read_text())
    return outs[0], outs[1]


def unified(old_text: str, new_text: str, path: str, context: int = 3) -> list[tuple[str, int, int, str]]:
    """(kind, old_no, new_no, text) rows for a side-by-side diff."""
    rows: list[tuple[str, int, int, str]] = []
    matcher = difflib.SequenceMatcher(None, old_text.splitlines(), new_text.splitlines())
    a, b = old_text.splitlines(), new_text.splitlines()
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i1, i2):
                rows.append((" ", k + 1, j1 + (k - i1) + 1, a[k]))
        elif tag == "replace":
            for k in range(i1, i2):
                rows.append(("-", k + 1, 0, a[k]))
            for k in range(j1, j2):
                rows.append(("+", 0, k + 1, b[k]))
        elif tag == "delete":
            for k in range(i1, i2):
                rows.append(("-", k + 1, 0, a[k]))
        elif tag == "insert":
            for k in range(j1, j2):
                rows.append(("+", 0, k + 1, b[k]))
    return rows


def build_packet(
    old_path: Path,
    new_path: Path,
    profile_path: Path,
    display_path: str,
    title: str,
    branch: str,
    out: Path,
) -> tuple[str, list[Finding]]:
    old = moodfmt.load(old_path)
    new = moodfmt.load(new_path)
    rules = parse_profile(profile_path.read_text(), str(profile_path))
    findings = check(new, rules)
    diff = structural_diff(old, new)
    old_html, new_html = render_boards(old_path, new_path)
    rows = unified(moodfmt.serialize(old), moodfmt.serialize(new), display_path)

    findings_by_line: dict[int, list[Finding]] = {}
    for f in findings:
        findings_by_line.setdefault(f.line, []).append(f)

    body = [f for f in findings if f.line == 0]
    body_html = ""
    if body:
        body_html = (
            "<div class='inline'><div class='who'><span class='av'></span> moodreview <span class='bot'>bot</span>"
            "<span class='ln'>review</span></div>"
            + "".join(f"<div class='fmsg'><code>{html.escape(f.rule)}</code> {html.escape(f.message)}</div>" for f in body)
            + "</div>"
        )
    anchored: dict[int, str] = {}
    for line_no, items in sorted(findings_by_line.items()):
        if line_no == 0:
            continue
        text = "".join(
            f"<div class='fmsg'><code>{html.escape(i.rule)}</code> · {html.escape(i.message)}</div>" for i in items
        )
        anchored[line_no] = (
            "<div class='inline'><div class='who'><span class='av'></span> moodreview <span class='bot'>bot</span>"
            f"<span class='ln'>{display_path}:{line_no}</span></div>{text}</div>"
        )

    check_state = "failed" if findings else "passed"
    check_rows = "".join(
        f"<li><code>{html.escape(f.rule)}</code><span class='l'>{display_path}:{f.line}</span>"
        f"<span class='m'>{html.escape(f.message)}</span></li>"
        for f in findings
    ) or "<li class='ok'>No findings. Every rule in the profile holds.</li>"

    change_rows = "".join(
        f"<li><span class='ck {c.kind}'>{c.kind}</span><code>{html.escape(c.ref_id)}</code>"
        f"<span class='m'>{html.escape(c.detail)}</span></li>"
        for c in diff.changes + diff.brief
    ) or "<li class='ok'>No structural change.</li>"

    if findings:
        review_state = "Changes requested"
        review_text = (
            f"The profile {html.escape(profile_path.name)} fails on {len(findings)} point(s). "
            "This is a check, not an opinion: fix the board, or change the profile in its own commit "
            "so the rule change is reviewable too. Nothing here argues about taste."
        )
    else:
        review_state = "Approved"
        review_text = (
            "The profile holds and the change is legible in the diff: "
            f"{html.escape(diff.summary())}. Approved."
        )

    doc = _TEMPLATE.format(
        review_state=html.escape(review_state),
        review_text=review_text,
        title=html.escape(title),
        branch=html.escape(branch),
        file=html.escape(display_path),
        profile=html.escape(str(profile_path.name)),
        state=check_state,
        state_cls="bad" if findings else "ok",
        n_findings=len(findings),
        findings=check_rows,
        changes=change_rows,
        summary=html.escape(diff.summary()),
        diff="".join(_diff_row(k, o, n, t, anchored) for k, o, n, t in rows),
        body_section=f"<div class='cwrap'>{body_html}</div>" if body_html else "",
        old_board=html.escape(old_html, quote=True),
        new_board=html.escape(new_html, quote=True),
        rules_html="".join(f"<li><code>{html.escape(r.describe())}</code><span class='m'>{html.escape(r.reason)}</span></li>" for r in rules),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc)
    return str(out), findings


def _diff_row(kind: str, old_no: int, new_no: int, text: str, anchored: dict[int, str]) -> str:
    cls = {"+": "add", "-": "del", " ": "ctx"}[kind]
    row = (
        f"<tr class='{cls}'><td class='no'>{old_no or ''}</td><td class='no'>{new_no or ''}</td>"
        f"<td class='sign'>{kind if kind != ' ' else ''}</td><td class='code'>{html.escape(text) or '&nbsp;'}</td></tr>"
    )
    note = anchored.pop(new_no, "") if new_no else ""
    return row + (f"<tr class='cmt'><td colspan='4'>{note}</td></tr>" if note else "")


_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
 :root{{--ink:#14140f;--paper:#f6f5f1;--dim:#6c6c63;--line:#d9d7cf;--add:#e6f4ea;--del:#fbe9e7;--warm:#b4552b;--ok:#1a7f37;--bad:#c0392b}}
 *{{box-sizing:border-box;margin:0;padding:0}}
 body{{background:var(--paper);color:var(--ink);font:14px/1.5 -apple-system,Inter,sans-serif}}
 .wrap{{max-width:1120px;margin:0 auto;padding:28px 24px 80px}}
 .head{{display:flex;justify-content:space-between;align-items:baseline;gap:16px;border-bottom:1px solid var(--line);padding-bottom:14px}}
 .head h1{{font-size:19px;font-weight:500;letter-spacing:-.01em}}
 .head .b{{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:12px;color:var(--dim)}}
 .pill{{display:inline-block;padding:2px 9px;border-radius:100px;font-size:11px;letter-spacing:.06em;text-transform:uppercase}}
 .pill.bad{{background:#fdecea;color:var(--bad);border:1px solid #f5c6c0}}
 .pill.ok{{background:#e7f4ea;color:var(--ok);border:1px solid #bfe2c9}}
 .panel{{border:1px solid var(--line);background:#fff;margin-top:18px}}
 .panel h2{{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);padding:11px 14px;border-bottom:1px solid var(--line);font-weight:500;display:flex;justify-content:space-between}}
 .panel ul{{list-style:none}}
 .panel li{{padding:9px 14px;border-bottom:1px solid #efeee8;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}}
 .panel li:last-child{{border-bottom:0}}
 .panel li.ok{{color:var(--ok)}}
 code{{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:11.5px;color:#4a4a42}}
 .panel li .l{{color:var(--dim);font-size:11.5px}}
 .panel li .m{{color:#3a3a33}}
 .ck{{font-size:10px;letter-spacing:.08em;text-transform:uppercase;padding:1px 6px;border:1px solid var(--line);color:#55554c}}
 .ck.added{{border-color:#bfe2c9;color:var(--ok)}}
 .ck.removed{{border-color:#f5c6c0;color:var(--bad)}}
 .diff{{border:1px solid var(--line);background:#fff;margin-top:18px;overflow:auto}}
 table.d{{border-collapse:collapse;width:100%;font-family:"JetBrains Mono",monospace;font-size:12px}}
 table.d td{{padding:1px 8px;vertical-align:top;white-space:pre}}
 td.no{{color:#a5a49a;text-align:right;width:36px;user-select:none;border-right:1px solid #efeee8}}
 td.sign{{width:14px;color:#8a8a80}}
 tr.add td{{background:var(--add)}}
 tr.del td{{background:var(--del)}}
 td.code{{white-space:pre-wrap}}
 tr.cmt td{{background:#fbfbf9;border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:0}}
 tr.cmt .inline{{padding:11px 14px}}
 .cwrap{{border:1px solid var(--line);background:#fbfbf9;margin-top:18px;padding:0}}
 .inline{{padding:12px 14px;border-bottom:1px solid var(--line)}}
 .inline:last-child{{border-bottom:0}}
 .who{{display:flex;gap:8px;align-items:center;font-size:12px;color:var(--dim);margin-bottom:6px}}
 .av{{width:16px;height:16px;background:var(--ink);border-radius:3px;display:inline-block}}
 .bot{{border:1px solid var(--line);border-radius:3px;padding:0 5px;font-size:10px;text-transform:uppercase;letter-spacing:.08em}}
 .ln{{margin-left:auto;font-family:"JetBrains Mono",monospace;font-size:11px}}
 .fmsg{{font-size:13px;color:#3a3a33;padding:3px 0}}
 .boards{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:18px}}
 .boards figure{{border:1px solid var(--line);background:#fff}}
 .boards figcaption{{font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);padding:8px 10px;border-bottom:1px solid var(--line)}}
 .boards .frame{{position:relative;overflow:hidden;height:520px;background:#f4f3ee}}
 .boards iframe{{width:100%;height:520px;border:0;display:block}}
 .review{{border:1px solid var(--line);background:#fff;margin-top:18px}}
 .review .who{{padding:11px 14px;border-bottom:1px solid var(--line);margin:0}}
 .review p{{padding:12px 14px;font-size:13px;color:#3a3a33;max-width:74ch}}
 .foot{{margin-top:18px;font-size:11.5px;color:var(--dim)}}
 .rules{{list-style:none;margin-top:8px}}
 .rules li{{display:flex;gap:10px;padding:3px 0}}
 .rules code{{flex:0 0 auto;color:var(--ink)}}
 @media(max-width:860px){{.boards{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
 <div class="head">
  <h1>{title} <span class="pill {state_cls}">{state}</span></h1>
  <span class="b">{branch} · {file} · {profile}</span>
 </div>

 <div class="panel">
  <h2><span>Checks · moodreview check --profile</span><span>{n_findings} findings</span></h2>
  <ul>{findings}</ul>
 </div>

 <div class="panel">
  <h2><span>What changed, in design terms</span><span>{summary}</span></h2>
  <ul>{changes}</ul>
 </div>

 <div class="diff"><table class="d">{diff}</table></div>

 {body_section}

 <div class="boards">
  <figure><figcaption>Before · main</figcaption><div class="frame"><iframe srcdoc="{old_board}"></iframe></div></figure>
  <figure><figcaption>After · {branch}</figcaption><div class="frame"><iframe srcdoc="{new_board}"></iframe></div></figure>
 </div>

 <div class="review">
 <div class="who"><span class="av"></span> moodreview <span class="bot">bot</span>
  <span class="ln"><span class="pill {state_cls}">{review_state}</span></span></div>
 <p>{review_text}</p>
 </div>

 <div class="foot">Profile rules applied:<ul class="rules">{rules_html}</ul></div>
</div></body></html>
"""


# ---------------------------------------------------------------------------
# cli
# ---------------------------------------------------------------------------


def _cmd_check(args: argparse.Namespace) -> int:
    board = moodfmt.load(args.board)
    rules = parse_profile(Path(args.profile).read_text(), args.profile)
    findings = check(board, rules)
    for f in findings:
        print(format_finding(args.board, f))
    if findings:
        print(f"{len(findings)} finding(s) against {args.profile}", file=sys.stderr)
        return 1
    print(f"{args.board}: clean against {args.profile}")
    return 0


def _cmd_packet(args: argparse.Namespace) -> int:
    path, findings = build_packet(
        Path(args.old),
        Path(args.new),
        Path(args.profile),
        args.file or args.new,
        args.title,
        args.branch,
        Path(args.out),
    )
    print(json.dumps({"packet": path, "findings": len(findings), "clean": not findings}, indent=2))
    return 0 if not findings else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="moodreview", description="Review a moodboard the way you review code")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="apply a profile; exit 1 on findings")
    c.add_argument("board")
    c.add_argument("--profile", required=True)
    c.set_defaults(func=_cmd_check)

    p = sub.add_parser("packet", help="render the pull-request payload for a board change")
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--profile", required=True)
    p.add_argument("--file", default="", help="path as it appears in the diff")
    p.add_argument("--title", default="Review a board")
    p.add_argument("--branch", default="feature")
    p.add_argument("-o", "--out", default="packet.html")
    p.set_defaults(func=_cmd_packet)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except moodfmt.MoodError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
