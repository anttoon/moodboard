"""A review of one board, computed once and serialised four ways.

The review is the unit every surface shares: the HTML packet a human reads, the
markdown a PR comment carries, the inline comments GitHub anchors, the JSON a
bot branches on. Nothing here reaches the network.

    python3 moodreview.py review --new board.mood --profile design/brand.moodprofile --format json
"""

from __future__ import annotations

import difflib
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import moodfmt  # noqa: E402
import moodprofile  # noqa: E402

Finding = moodprofile.Finding
Rule = moodprofile.Rule


# ---------------------------------------------------------------------------
# structural diff: what changed, in design terms
# ---------------------------------------------------------------------------

_FIELDS = ("kind", "target", "note", "x", "y", "w", "h")


@dataclass
class Change:
    kind: str  # added | removed | edited | moved | regrouped | rewrote
    ref_id: str
    detail: str

    def to_dict(self) -> dict:
        return {"kind": self.kind, "ref": self.ref_id, "detail": self.detail}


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


# ---------------------------------------------------------------------------
# the review itself
# ---------------------------------------------------------------------------


@dataclass
class Review:
    """Everything one review says, independent of how it is displayed."""

    file: str
    title: str
    branch: str
    profile: str
    rules: list[Rule]
    findings: list[Finding]
    diff: Diff
    brief: dict[str, str] = field(default_factory=dict)
    reviewer: str = ""
    reviewer_state: str = ""
    reviewer_body: str = ""
    reviewer_findings: list[Finding] = field(default_factory=list)
    old_text: str = ""
    new_text: str = ""
    old_html: str = ""
    new_html: str = ""
    tool: str = "moodreview"

    @property
    def clean(self) -> bool:
        """Clean means the profile holds. The reviewer is an argument, not a gate.

        A reviewer is the ancestor of a lens: an opinion about taste, produced by
        something that can be missing, unfinished or wrong. Letting it change the
        verdict made "the tool could not run" indistinguishable from "the board is
        bad". Its objections are reported, and they are not consent either.
        """
        return not self.findings

    @property
    def contested(self) -> bool:
        """The profile holds, but a reviewer still objects. Worth reading, not blocking."""
        return self.clean and bool(self.reviewer_findings)

    @property
    def verdict(self) -> str:
        return "approved" if self.clean else "changes-requested"

    @property
    def check_state(self) -> str:
        return "passed" if self.clean else "failed"

    @property
    def summary(self) -> str:
        return self.diff.summary()

    @property
    def review_text(self) -> str:
        if self.findings:
            return (
                f"The profile {Path(self.profile).name} fails on {len(self.findings)} point(s). "
                "This is a check, not an opinion: fix the board, or change the profile in its own commit "
                "so the rule change is reviewable too. Nothing here argues about taste."
            )
        if self.reviewer_findings:
            return (
                f"The profile holds. The reviewer ({self.reviewer}) makes "
                f"{len(self.reviewer_findings)} objection(s) no rule can: read them as an argument, "
                "not a gate — the profile is what blocks a merge."
            )
        tail = f" The reviewer ({self.reviewer}) has nothing to add." if self.reviewer else ""
        return f"The profile holds and the change is legible in the diff: {self.summary}. Approved.{tail}"

    def to_json(self) -> dict:
        return {
            "tool": self.tool,
            "file": self.file,
            "title": self.title,
            "branch": self.branch,
            "profile": self.profile,
            "verdict": self.verdict,
            "clean": self.clean,
            "summary": self.summary,
            "findings": [
                {
                    "line": f.line,
                    "rule": f.rule,
                    "subject": f.subject,
                    "message": f.message,
                    "severity": f.severity,
                }
                for f in self.findings
            ],
            "reviewer": (
                {
                    "name": self.reviewer,
                    "state": self.reviewer_state,
                    "body": self.reviewer_body,
                    "findings": [
                        {
                            "line": f.line,
                            "rule": f.rule,
                            "subject": f.subject,
                            "message": f.message,
                            "severity": f.severity,
                        }
                        for f in self.reviewer_findings
                    ],
                }
                if self.reviewer
                else None
            ),
            "changes": [c.to_dict() for c in self.diff.changes],
            "brief": dict(self.brief),
            "brief_changes": [c.to_dict() for c in self.diff.brief],
            "rules": [{"rule": r.describe(), "reason": r.reason} for r in self.rules],
        }

    def to_markdown(self) -> str:
        head = "**Approved**" if self.clean else "**Changes requested**"
        lines = [
            f"### Review · {self.title}",
            "",
            f"`{self.file}` · branch `{self.branch}` · profile `{Path(self.profile).name}` · {head}",
            "",
            self.review_text,
        ]
        if self.findings:
            lines += ["", "| line | rule | finding |", "| --- | --- | --- |"]
            for f in self.findings:
                where = f"`{self.file}:{f.line}`" if f.line else "brief"
                lines.append(f"| {where} | `{f.rule}` | {_cell(f.message)} |")
        lines += ["", f"**What changed:** {self.summary}.", ""]
        if self.diff.changes or self.diff.brief:
            for c in self.diff.changes + self.diff.brief:
                lines.append(f"- `{c.kind}` {c.ref_id} — {c.detail}")
            lines.append("")
        if self.brief:
            lines += ["<details><summary>Brief</summary>", ""]
            for key, value in self.brief.items():
                lines.append(f"- **{key}** — {value}")
            lines += ["", "</details>", ""]
        if self.reviewer:
            lines += ["", f"**{self.reviewer}** — {self.reviewer_state.replace('_', ' ')}", "", self.reviewer_body]
        if self.rules:
            lines.append("<details><summary>Profile rules applied</summary>")
            lines.append("")
            for r in self.rules:
                lines.append(f"- `{r.describe()}`" + (f" — {r.reason}" if r.reason else ""))
            lines += ["", "</details>", ""]
        lines.append(f"<sub>Posted by `{self.tool}` — a profile check, not an opinion.</sub>")
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))

    def to_github(self) -> dict:
        """The GitHub review payload: a verdict plus one inline comment per finding."""
        comments = [
            {
                "path": self.file,
                "line": f.line,
                "side": "RIGHT",
                "body": f"**`{f.rule}`** — {f.message}",
            }
            for f in list(self.findings) + list(self.reviewer_findings)
            if f.line
        ]
        return {
            "verdict": self.verdict,
            "event": "APPROVE" if self.clean else "REQUEST_CHANGES",
            "body": self.to_markdown(),
            "comments": comments,
        }

    def to_html(self) -> str:
        if not self.old_html and not self.new_html:
            raise ValueError("this Review was built with render=False; there is no page to show")
        from review_html import render

        return render(self)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def build_review(
    old_path: Path,
    new_path: Path,
    profile_path: Path,
    display_path: str = "",
    title: str = "Review a board",
    branch: str = "feature",
    render: bool = True,
    reviewer=None,
) -> Review:
    """Load the two boards, apply the profile, and describe the difference."""
    old_text = old_path.read_text()
    new_text = new_path.read_text()
    old = moodfmt.load(old_path)
    new = moodfmt.load(new_path)
    rules = moodprofile.parse_profile(profile_path.read_text(), str(profile_path))
    findings = moodprofile.evaluate(new, rules)
    diff = structural_diff(old, new)
    old_html, new_html = render_boards(old_path, new_path) if render else ("", "")
    verdict = reviewer.review(new, rules) if reviewer is not None else None
    return Review(
        file=display_path or str(new_path),
        title=title,
        branch=branch,
        profile=str(profile_path),
        rules=rules,
        findings=findings,
        diff=diff,
        brief=dict(new.brief),
        reviewer=verdict.reviewer if verdict else "",
        reviewer_state=verdict.state if verdict else "",
        reviewer_body=verdict.body if verdict else "",
        reviewer_findings=list(verdict.findings) if verdict else [],
        old_text=moodfmt.serialize(old),
        new_text=moodfmt.serialize(new),
        old_html=old_html,
        new_html=new_html,
    )


FORMATS = ("text", "json", "markdown", "github", "html")


def serialise(review: Review, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(review.to_json(), indent=2)
    if fmt == "markdown":
        return review.to_markdown()
    if fmt == "github":
        return json.dumps(review.to_github(), indent=2)
    if fmt == "html":
        return review.to_html()
    return review.to_markdown()
