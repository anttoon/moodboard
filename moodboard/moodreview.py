"""Review a moodboard the way you review code.

A `.mood` board is text, so the review infrastructure a team already has —
branches, pull requests, side-by-side diffs, required checks, inline comments,
approvals — already applies to it. This file is the command line; the work lives
in importable modules beside it:

    moodprofile.py     the rule grammar and its evaluator
    review_formats.py  one review, computed once and serialised several ways
    review_html.py     the page a human reviewer reads

    moodreview.py check board.mood --profile design/brand.moodprofile
    moodreview.py review --new board.mood --profile design/brand.moodprofile --format markdown
    moodreview.py packet old.mood new.mood --profile design/brand.moodprofile \\
        --file boards/invitation.mood -o packet.html

Exit codes: 0 = clean, 4 = findings (the board parses but breaks its profile),
2 = usage or parse error — the same table `tools/check.py --profile` uses. That
is what a CI step needs and all it needs: no service, no account, no API key.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import moodfmt  # noqa: E402
import review_formats  # noqa: E402
from moodprofile import (  # noqa: E402  (the engine; re-exported for old importers)
    PROFILE_FORMAT,
    Finding,
    Rule,
    check,
    evaluate,
    format_finding,
    parse_profile,
)
from review_formats import (  # noqa: E402
    Change,
    Diff,
    Review,
    build_review,
    render_boards,
    serialise,
    structural_diff,
    unified,
)

__all__ = [
    "Change",
    "Diff",
    "Finding",
    "PROFILE_FORMAT",
    "Review",
    "Rule",
    "build_review",
    "check",
    "evaluate",
    "format_finding",
    "main",
    "parse_profile",
    "render_boards",
    "serialise",
    "structural_diff",
    "unified",
]


# ---------------------------------------------------------------------------
# cli
# ---------------------------------------------------------------------------


def _read(path: str, what: str) -> str:
    """Read a path the user named, or say which one is missing."""
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise moodfmt.MoodError(0, f"no such {what}: {path}") from exc


def _load(path: str):
    if not Path(path).is_file():
        raise moodfmt.MoodError(0, f"no such board: {path}")
    return moodfmt.load(path)


def _cmd_check(args: argparse.Namespace) -> int:
    board = _load(args.board)
    rules = parse_profile(_read(args.profile, "profile"), args.profile)
    findings = check(board, rules)
    for f in findings:
        print(format_finding(args.board, f))
    if findings:
        print(f"{len(findings)} finding(s) against {args.profile}", file=sys.stderr)
        return 4
    print(f"{args.board}: clean against {args.profile}")
    return 0


def _reviewer(name: str):
    """Named reviewers, resolved here so the library stays free of the CLI."""
    if not name:
        return None
    from tools.reviewer import StubReviewer

    if name == "stub":
        return StubReviewer()
    raise SystemExit(f"unknown reviewer {name!r} — the built-in one is 'stub'")


def _cmd_review(args: argparse.Namespace) -> int:
    review = build_review(
        Path(args.old) if args.old else Path(args.new),
        Path(args.new),
        Path(args.profile),
        args.file or args.new,
        args.title,
        args.branch,
        render=args.format == "html",
        reviewer=_reviewer(getattr(args, "reviewer", "")),
    )
    print(serialise(review, args.format))
    return 0 if review.clean else 4


def _cmd_packet(args: argparse.Namespace) -> int:
    review = build_review(
        Path(args.old),
        Path(args.new),
        Path(args.profile),
        args.file or args.new,
        args.title,
        args.branch,
        reviewer=_reviewer(getattr(args, "reviewer", "")),
    )
    if getattr(args, "format", "html") != "html":
        print(serialise(review, args.format))
        return 0 if review.clean else 4
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(review.to_html())
    print(
        json.dumps(
            {
                "packet": str(out),
                "findings": len(review.findings),
                "clean": review.clean,
                "verdict": review.verdict,
            },
            indent=2,
        )
    )
    return 0 if review.clean else 4


def _question(rule: Rule) -> str:
    """The same rule, in the words you would say out loud."""
    if rule.section == "forbid":
        return {
            "tag": f"no card is tagged `{rule.value}`",
            "kind": f"no card is a `{rule.value}`",
            "target": f"nothing points at `{rule.value}`",
            "brief": f"the brief never says `{rule.value}`",
            "word": f"no note says `{rule.value}`",
        }.get(rule.what, f"nothing is `{rule.what} {rule.value}`")
    if rule.what == "note":
        return "every card and group has words" if rule.value == "all" else f"every card has words ({rule.value})"
    noun = {
        "refs": ("card", "cards"),
        "colors": ("colour", "colours"),
        "images": ("image", "images"),
        "groups": ("group", "groups"),
    }.get(rule.what)
    if rule.what.startswith("by."):
        noun = ("card", "cards")
    if rule.what.startswith("tags."):
        noun = ("card", "cards")
    one, many = noun if noun else (rule.what, rule.what)
    try:
        n = int(float(rule.value))
    except ValueError:
        n = 0
    phrase = f"one {one}" if n == 1 else f"{n} {many}"
    prefix = {
        ">=": f"at least {phrase}",
        "<=": f"at most {phrase}",
        "=": f"exactly {phrase}",
    }.get(rule.op, f"{phrase} {rule.op} {rule.value}")
    if rule.what.startswith("by."):
        return f"{prefix} placed by {rule.what.split('.', 1)[1]}"
    if rule.what.startswith("tags."):
        return f"{prefix} tagged `{rule.what.split('.', 1)[1]}`"
    return prefix


def _cmd_checklist(args: argparse.Namespace) -> int:
    """The same rules, as questions a person can answer without a terminal."""
    board = _load(args.board)
    rules = parse_profile(_read(args.profile, "profile"), args.profile)
    findings = check(board, rules)
    print(f"Checklist — {args.board}")
    print(f"Rules — {args.profile} ({len(rules)} in all)\n")
    for n, rule in enumerate(rules, 1):
        failed = [f for f in findings if f.rule == rule.describe()]
        mark = "x" if not failed else " "
        print(f"[{mark}] {n}. {_question(rule)}")
        if rule.reason:
            print(f"       ({rule.reason})")
        for f in failed:
            print(f"       → {f.subject}: {f.message}")
    print()
    if findings:
        print(f"{len(findings)} point(s) to fix before this can be sent.")
        return 4
    print("Nothing to fix. The board says what it means.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="moodreview", description="Review a moodboard the way you review code")
    sub = ap.add_subparsers(dest="cmd", required=True)

    cl = sub.add_parser("checklist", help="the profile as questions, for when there is no CI")
    cl.add_argument("board")
    cl.add_argument("--profile", required=True)
    cl.set_defaults(func=_cmd_checklist)

    c = sub.add_parser("check", help="apply a profile; exit 4 on findings")
    c.add_argument("board")
    c.add_argument("--profile", required=True)
    c.set_defaults(func=_cmd_check)

    r = sub.add_parser("review", help="one review, as text, json, markdown, github or html")
    r.add_argument("--new", required=True, help="the board as it is now")
    r.add_argument("--old", default="", help="the board as it was (default: --new, a first review)")
    r.add_argument("--profile", required=True)
    r.add_argument("--file", default="", help="path as it appears in the diff")
    r.add_argument("--title", default="Review a board")
    r.add_argument("--branch", default="feature")
    r.add_argument("--format", default="text", choices=review_formats.FORMATS)
    r.add_argument("--reviewer", default="", help="add an adversarial reviewer: stub")
    r.set_defaults(func=_cmd_review)

    p = sub.add_parser("packet", help="render the pull-request payload for a board change")
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--profile", required=True)
    p.add_argument("--file", default="", help="path as it appears in the diff")
    p.add_argument("--title", default="Review a board")
    p.add_argument("--branch", default="feature")
    p.add_argument("--reviewer", default="", help="add an adversarial reviewer: stub")
    p.add_argument("--format", default="html", choices=review_formats.FORMATS, help="html writes -o; the rest print")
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
