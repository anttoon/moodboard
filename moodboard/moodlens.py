#!/usr/bin/env python3
"""moodlens — run dated opinions about a board, next to the gate and never inside it.

    python3 moodboard/moodlens.py list
    python3 moodboard/moodlens.py show tells@2026.11
    python3 moodboard/moodlens.py run examples/home-automation.mood \\
        --profile examples/studio/design/brand.moodprofile \\
        --lens moodboard/lenses/packs
    python3 moodboard/moodlens.py demo

Exit codes come from the gate only:

    0  the board is fine (whatever the lenses said)
    2  the file does not parse          (check.py's codes, unchanged)
    3  it parses but a promise is broken
    4  it breaks its own profile        (with --strict-lenses: a lens said something)
    5  a review you asked for did not happen

The last one is the point: a lens that could not run is printed as
``unavailable``, and it is never an approval. If you asked for that lens with
``--only``, or if no lens produced a result at all, the exit code is 5 even
though the gate passed — otherwise a script would read "nothing ran" as "fine".
``--allow-unavailable`` is the explicit way to say "I know, this machine has no
lenses; the gate is all I wanted".
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for _sub in (ROOT, ROOT / "tools"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

import lenses  # noqa: E402
from lenses import registry, runner  # noqa: E402

PACKS = ROOT / "lenses" / "packs"


def _examples_dir() -> Path:
    """The examples, wherever this tree keeps them.

    Source layout: moodboard/moodlens.py + moodboard/examples/ next to it.
    Published layout: moodboard/moodlens.py + examples/ one level up.
    A demo that only works in one of them is a demo that breaks on the person
    who just cloned it, which is the only person it exists for.
    """
    for candidate in (ROOT / "examples", ROOT.parent / "examples"):
        if (candidate / "beige-saas.mood").is_file():
            return candidate
    return ROOT / "examples"


EXAMPLES = _examples_dir()

BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
OFF = "\033[0m"


def _tty(stream) -> bool:
    return hasattr(stream, "isatty") and stream.isatty()


def paint(text: str, colour: str, stream=sys.stdout) -> str:
    return f"{colour}{text}{OFF}" if _tty(stream) else text


def parse_lens_dirs(values: list[str] | None) -> list[str]:
    """Always include the packs shipped with the standard; the user's come after."""
    dirs = [str(PACKS)]
    for value in values or []:
        dirs.append(value)
    return dirs


def load_profile(path: str | None) -> tuple[list, str]:
    if not path:
        return [], ""
    import moodprofile  # noqa: PLC0415

    text = Path(path).read_text()
    return moodprofile.parse_profile(text, source=str(path)), str(path)


def cmd_list(args) -> int:
    found = registry.discover(parse_lens_dirs(args.lens))
    rows = []
    for address in sorted(found):
        spec = found[address]
        rows.append(
            {
                "lens": address,
                "method": spec.method,
                "about": spec.about,
                "runnable": spec.runnable,
                "pack": str(spec.pack_dir or ""),
            }
        )
    if args.json:
        json.dump({"lenses": rows}, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    if not rows:
        print("no lenses installed")
        return 0
    width = max(len(r["lens"]) for r in rows)
    for row in rows:
        state = "" if row["runnable"] else paint("  (spec only)", DIM)
        print(f"{paint(row['lens'].ljust(width), BOLD)}  {row['method']:<7}{row['about']}{state}")
    return 0


def cmd_show(args) -> int:
    spec = registry.resolve(args.address, parse_lens_dirs(args.lens))
    card = spec.card()
    if args.json:
        json.dump(card, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    print(paint(card["lens"], BOLD))
    print(f"  method   {card['method']}")
    print(f"  about    {card['about']}")
    if card["needs"]:
        print(f"  needs    {', '.join('$' + n for n in card['needs'])}")
    if not card["runnable"]:
        print("  runs     nothing — this pack is a card only")
    print(f"  pack     {card['pack']}")
    if card["claims"]:
        print("  claims")
        for claim in card["claims"]:
            print(f"    - {claim}")
    print()
    print(paint("It never approves, never gates, and every finding quotes the board.", DIM))
    return 0


def gate(board_path: Path, profile_path: str | None) -> tuple[int, list[str]]:
    """Run check.py exactly as CI would. Returns (exit code, printable lines)."""
    import check  # noqa: PLC0415

    rules, source = load_profile(profile_path)
    report = check.check(board_path, profile_rules=rules if profile_path else None, profile_source=source or ".moodprofile")
    lines = []
    for item in report.checks:
        mark = "ok  " if item["ok"] else "FAIL"
        lines.append(f"  {mark} {item['check']:<12} {item['detail']}")
    return report.exit_code(), lines


def render_result(result: lenses.Result, out) -> list[str]:
    lines = []
    if result.state == "unavailable":
        lines.append(f"  {paint('unavailable', YELLOW)}  {result.detail}")
        return lines
    if result.state == "nothing":
        lines.append(f"  {paint('nothing', GREEN)}  {result.body or 'no findings'}")
        return lines
    count = len(result.findings)
    label = "finding" if count == 1 else "findings"
    lines.append(f"  {paint('reported', BOLD)}     {result.body or f'{count} {label}'}")
    for f in result.findings:
        tag = f"  {f.severity}" if f.severity == "note" else ""
        lines.append(f"    {paint(f.rule, BOLD)}{tag}  {f.message}")
        quote = " ".join(f.quote.split())
        if len(quote) > 160:
            quote = quote[:157] + "..."
        lines.append(f"      {paint('‘' + quote + '’', DIM)}")
    if result.muted:
        lines.append(f"    {paint('muted by the profile: ' + ', '.join(result.muted), DIM)}")
    return lines


def cmd_run(args) -> int:
    board_path = Path(args.board)
    if not board_path.is_file():
        print(f"no such board: {board_path}", file=sys.stderr)
        return 2
    board_text = board_path.read_text()
    board = None
    rules: list = []
    muted: dict[tuple[str, str], str] = {}
    if args.profile:
        rules, _ = load_profile(args.profile)
        import moodprofile  # noqa: PLC0415

        muted = moodprofile.mutes(rules)
    parse_error = ""
    try:
        import moodfmt  # noqa: PLC0415

        board = moodfmt.load(board_path)
    except Exception as exc:  # noqa: BLE001 — text lenses still work; parsed ones cannot
        board = None
        parse_error = str(exc)

    code, gate_lines = (0, [])
    if args.profile:
        code, gate_lines = gate(board_path, args.profile)

    dirs = parse_lens_dirs(args.lens)
    if args.only:
        specs = [registry.resolve(address, dirs) for address in args.only]
    else:
        specs = [registry.resolve(address, dirs) for address in sorted(registry.discover(dirs))]

    results = [runner.run(spec, board_text, board=board, rules=rules) for spec in specs]

    for result in results:
        if not muted:
            continue
        kept = []
        for finding in result.findings:
            if (result.lens, finding.rule) in muted:
                result.muted.append(finding.rule)
            else:
                kept.append(finding)
        result.findings = kept
        if not kept and result.state == "reported":
            result.state = "nothing"
            result.body = "everything it had to say is muted by the profile"

    if args.json:
        payload = {
            "board": str(board_path),
            "parse_error": parse_error,
            "gate": {"exit": code, "checks": gate_lines},
            "lenses": [r.to_dict() for r in results],
        }
        json.dump(payload, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        print(f"{paint('board', DIM)}  {board_path}")
        if parse_error:
            print(f"{paint('warn ', YELLOW)}  {parse_error}")
        if args.profile:
            print(f"{paint('gate ', DIM)}  {args.profile}")
            for line in gate_lines:
                if args.quiet and " ok  " in line:
                    continue
                print(line)
        for result in results:
            if args.quiet and result.state == "nothing":
                continue
            print(f"{paint('lens ', DIM)}  {result.lens}")
            for line in render_result(result, sys.stdout):
                print(line)

    unavailable = [r for r in results if r.state == "unavailable"]
    asked = set(args.only or [])
    seen = {r.lens for r in results}
    # Lens ids carry their version (`codex-critic@2026.11`), so match on the name.
    def _results_for(name: str) -> list:
        return [r for r in results if r.lens == name or r.lens.startswith(name + "@")]

    missing_asked = sorted(name for name in asked if not _results_for(name))
    unavailable_asked = sorted(
        name for name in asked if any(r.state == "unavailable" for r in _results_for(name))
    )
    if missing_asked or unavailable_asked:
        print()
        print(paint(f"asked for {', '.join(missing_asked or unavailable_asked)}; it could not run.", DIM))
    if unavailable or missing_asked:
        print(paint(f"{len(unavailable) + len(missing_asked)} lens(es) could not run — that is not an approval.", DIM))

    # Asking for a review and getting none back is an error, not a pass — that is
    # what `--allow-unavailable` exists to override. The same holds for a plain
    # run: the shipped stub@1 always produces output, and counting it as "a lens
    # produced a result" is how a machine with no working model lens used to exit
    # 0 under a line that said "2 lens(es) could not run — that is not an
    # approval."
    produced = [
        r for r in results if r.state in ("reported", "nothing") and not r.lens.startswith("stub@")
    ]
    if (missing_asked or unavailable_asked) and not args.allow_unavailable:
        return 5
    if not produced:
        # `--only stub` never reviews anything: the stub exists to prove the
        # wiring, and what it reports is not a review of the board. A script
        # reading the exit code must not take that for a pass.
        print(paint("no lens produced a result.", DIM))
        if not args.allow_unavailable:
            return 5
    if args.strict_lenses and unavailable:
        return 5
    if args.strict_lenses and any(r.findings for r in results):
        return 4
    return code


def cmd_demo(args) -> int:
    """Two boards, two lenses, and a liar, on the examples that ship here."""
    good = EXAMPLES / "home-automation.mood"
    slop = EXAMPLES / "beige-saas.mood"
    liar = ROOT / "lenses" / "fixtures" / "liar"
    missing = [str(x) for x in (good, slop, liar / "lens.json") if not x.exists()]
    if missing:
        print("This checkout is missing what the demo uses:")
        for m in missing:
            print(f"  {m}")
        print()
        print("Everything else still works — `list`, `run <board>`, `show <pack>`.")
        print("The demo needs the example boards and the lying-pack fixture, which")
        print("live in the source repo; the published mirror carries them too.")
        return 1

    print(paint("1. The same lens, two boards. It is not a rubber stamp.", BOLD))
    tells = registry.resolve("tells", [str(PACKS)])
    for path in (good, slop):
        text = path.read_text()
        board = None
        try:
            import moodfmt  # noqa: PLC0415

            board = moodfmt.load(path)
        except Exception:  # noqa: BLE001
            pass
        result = runner.run(tells, text, board=board)
        print(f"\n  {path.name}")
        for line in render_result(result, sys.stdout):
            print(line)

    print()
    print(paint("2. A pack that would rather be interesting than accurate.", BOLD))
    spec = registry.load_pack(liar)
    print(f"  {spec.address}: quotes a line that is not in the board")
    result = runner.run(spec, good.read_text())
    current = (EXAMPLES / "home-automation.mood").read_text()
    for line in render_result(result, sys.stdout):
        print(line)
    print(paint("  → the whole run is refused, so a fabricated review cannot be read as a real one.", DIM))

    print()
    print(paint("3. A model lens. It reads, it cannot touch anything, and its quotes are checked.", BOLD))
    spec = registry.resolve("codex-critic", [str(PACKS)])
    result = runner.run(spec, current)
    for line in render_result(result, sys.stdout):
        print(line)

    print()
    print(paint("4. A pack that needs something this machine may not have.", BOLD))
    print()
    print("  Point it at nothing and it names the first thing it is missing:")
    saved = os.environ.pop("CLAUDE_SKILLS_DIR", None)
    saved_mood = os.environ.pop("MOODLENS_SKILLS_DIR", None)
    try:
        spec = registry.resolve("claude-design", [str(PACKS)])
        result = runner.run(spec, current)
    finally:
        if saved is not None:
            os.environ["CLAUDE_SKILLS_DIR"] = saved
        if saved_mood is not None:
            os.environ["MOODLENS_SKILLS_DIR"] = saved_mood
    for line in render_result(result, sys.stdout):
        print("  " + line)
    print()
    print("  Give it a folder and it names the next thing — on most machines, a login.")
    print("  Either way the exit code is not 4, and a lens that did not run was never")
    print("  counted as a pass.")
    print(paint("  → one example of a skill pack. Nothing needs it; run the packs you have.", DIM))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="moodlens", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="what is installed")
    p.add_argument("--lens", action="append", help="a pack directory or a directory of packs (repeatable)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", help="one pack's contract card")
    p.add_argument("address")
    p.add_argument("--lens", action="append")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("run", help="run lenses against a board")
    p.add_argument("board")
    p.add_argument("--lens", action="append", help="a pack directory or a directory of packs (repeatable)")
    p.add_argument("--only", action="append", help="run just this lens address (repeatable)")
    p.add_argument("--profile", help="also run the gate; the exit code comes from here")
    p.add_argument("--json", action="store_true")
    p.add_argument("--quiet", action="store_true", help="hide the lenses that had nothing to say")
    p.add_argument("--strict-lenses", action="store_true",
                   help="exit 5 if any lens could not run, 4 if any reported something")
    p.add_argument("--allow-unavailable", action="store_true",
                   help="say yes to a review that did not happen (exit 0 instead of 5)")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("demo", help="the guided tour")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_demo)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except lenses.LensError as exc:
        # A pack directory that is not a pack, or two packs claiming one version,
        # is the user's mistake to fix — not a traceback to read on a review.
        print(f"moodlens: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
