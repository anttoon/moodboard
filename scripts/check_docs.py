#!/usr/bin/env python3
"""Replay the docs in a sandbox, and check every path they point at.

Documentation rots in one direction: a command that used to work, printed in a
code fence, next to an exit code nobody re-measured. It rots fastest in the
published mirror, because a relative path that works in the source tree does not
exist in the mirror's layout — which is how `demo` came to crash for every new
reader while every test stayed green.

Two checks, both mechanical:

  replay   each document gets a fresh temporary directory with `moodboard/`,
           `examples/` and `scripts/` symlinked in, and its fences are executed
           in document order — `mkdir`, `cp`, `cat > f <<'EOF'`, and
           `python3 moodboard/...` — so a tutorial is tested as the sequence a
           reader actually types. An `echo $?  # 4` / `# exit 4` on the lines
           after a command is the documented verdict for that command and is
           compared with the measured exit code.
  links    every relative markdown link must resolve, and so must every path in
           a bash fence that is not something the reader creates. Prose code
           spans are deliberately not checked: docs cite other projects' file
           names in prose, and a checker that cannot tell a citation from a
           promise should stay quiet about both.

Skipped, with `--verbose` saying why: argparse usage synopses, placeholders,
commands needing a browser, a server, or an install.

  python3 scripts/check_docs.py                     # source tree
  python3 scripts/check_docs.py --root ~/…/moodboard  # the published mirror

Exit 0 when every replayed command matched its documented outcome and every
link resolved. Exit 1 otherwise: a doc that lies is a bug with the same severity
as code that fails.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FENCE_RE = re.compile(r"^```([a-zA-Z0-9_-]*)\s*$")
SHELL_RE = re.compile(r"^\s*(?:\$\s+)?(?:python3\s+moodboard/|mkdir\s|cp\s|cat\s*>\s|examples/\S+\.sh)")
EXIT_RE = re.compile(r"`?#{0,1}\s*exit(?:s|ed)?\s*=?\s*(?:code\s+)?(\d+)\b|\$\?\s*#?\s*(\d+)", re.IGNORECASE)
USAGE_LINE_RE = re.compile(r"^\s*(?:\[|usage:|options:|positional arguments:)")
BRACE_RE = re.compile(r"\{[a-z,]+\}")
PLACEHOLDER_PATH_RE = re.compile(r"\b[A-Z][A-Z0-9_-]*\.mood(profile)?\b")
INPUT_RE = re.compile(r"[\w./-]+\.mood(?:profile)?\b")

# Files a reference doc assumes the reader already has. Seeded so its commands
# run; the paths are relative to the repository root.
SEEDS = {
    "board.mood": "examples/studio/boards/invitation.mood",
    "board-v3.mood": "examples/studio/boards/doser.mood",
    "brand.moodprofile": "examples/studio/design/brand.moodprofile",
}
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
BASH_PATH_RE = re.compile(r"(?<![\w/.-])((?:docs|scripts|examples|moodboard)/[A-Za-z0-9._/-]+\.(?:moodprofile|mood|md|py|sh|html|json|svg))")

SKIP_TOKENS = {
    "open ": "needs a browser",
    "serve.py": "needs a running server",
    "--write": "writes into the reader's tree",
    "pip install": "installs",
    "npm ": "installs",
    "npx ": "installs",
    "git commit": "needs a repo",
}


def fences(text: str) -> list[tuple[int, str, list[str]]]:
    """(start line, language, lines) for each fenced block."""
    out: list[tuple[int, str, list[str]]] = []
    lang = ""
    block: list[str] | None = None
    start = 0
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE_RE.match(line)
        if match:
            if block is None:
                lang, block, start = match.group(1) or "", [], number + 1
            else:
                out.append((start, lang, block))
                block = None
            continue
        if block is not None:
            block.append(line)
    return out


def commands(block: list[str]) -> list[tuple[int, str, int]]:
    """Commands in one fence, joined across `\\` continuations and heredocs."""
    result: list[tuple[int, str, int]] = []
    index = 0
    while index < len(block):
        line = block[index]
        if not SHELL_RE.match(line):
            index += 1
            continue
        start = index
        while start > 0 and block[start - 1].rstrip().endswith("\\"):
            start -= 1
        parts = [block[start].strip().lstrip("$ ")]
        cursor = start
        while parts[-1].endswith("\\") and cursor + 1 < len(block):
            parts[-1] = parts[-1][:-1].rstrip()
            cursor += 1
            if USAGE_LINE_RE.match(block[cursor]) or block[cursor].strip().startswith("|"):
                parts = []
                break
            parts.append(block[cursor].strip().lstrip("$ "))
        cmd = " ".join(p for p in parts if p)
        heredoc = re.search(r"<<-?'?([A-Z]+)'?", cmd)
        if heredoc and parts:
            tag = heredoc.group(1)
            body: list[str] = []
            cursor += 1
            while cursor < len(block) and block[cursor].strip() != tag:
                body.append(block[cursor])
                cursor += 1
            cmd = cmd + "\n" + "\n".join(body) + "\n" + tag
        index = cursor + 1
        if parts:
            result.append((start + 1, cmd, index))
    return result


def documented_exit(block: list[str], at: int) -> int | None:
    """The exit code documented on the lines between this command and the next."""
    for line in block[at:]:
        if SHELL_RE.match(line):
            return None
        match = EXIT_RE.search(line)
        if match:
            return int(match.group(1) or match.group(2))
    return None


def creates(cmd: str) -> set[str]:
    """Files this command writes: `--out X`, `-o X`, `> X`, `cp A B`, `mkdir X`.

    Without this, a command that creates `board.mood` was skipped for *using*
    `board.mood`, and every later command in the tutorial fell with it — 28
    commands "verified" by never running.
    """
    out: set[str] = set(re.findall(r"--out[= ]+([^\s\\]+)", cmd))
    out |= set(re.findall(r"(?:^|\s)-o\s+([^\s\\]+)", cmd))
    out |= set(re.findall(r">>?\s*([^\s\\|;&]+)", cmd))
    copy = re.match(r"\s*(?:s?cp|mv)\s+(.+)$", cmd.splitlines()[0])
    if copy:
        out.add(copy.group(1).split()[-1])
    make = re.match(r"\s*mkdir\s+(?:-p\s+)?(.+)$", cmd.splitlines()[0])
    if make:
        out |= set(make.group(1).split())
    return {o.strip("\"'") for o in out}


def missing_input(cmd: str, cwd: Path, created: set[str] | None = None) -> str | None:
    """A path the command needs, that this doc never creates and we do not ship.

    Prose examples assume a reader's own files (`board.mood`, `brand.moodprofile`).
    Demanding they run here would force every snippet to become a tutorial. But a
    file the doc *does* create earlier must exist, or the tutorial is broken —
    which is the case this check exists for.
    """
    created = created or set()
    # `--file` is the path a review *claims* the board has in the reader's repo.
    # It is never opened, so it is not an input.
    scan = re.sub(r"--file[= ]+\S+", "", cmd.splitlines()[0])
    for token in INPUT_RE.findall(scan):
        clean = token.rstrip(".,;:")
        if clean in created:
            continue
        if (cwd / clean).exists() or (cwd / "moodboard" / clean).exists():
            continue
        if "~" in clean:
            continue
        return clean
    return None


def skip_reason(cmd: str) -> str | None:
    # A heredoc's `<<'EOF'` is not the shell redirect we skip placeholders for.
    head = re.sub(r"<<-?'?[A-Z]+'?", "", cmd.splitlines()[0])
    if BRACE_RE.search(head):
        return "usage synopsis"
    if "<" in head or "..." in head or "*" in head:
        return "placeholder"
    if PLACEHOLDER_PATH_RE.search(head):
        return "placeholder path"
    for token, why in SKIP_TOKENS.items():
        if token in head:
            return why
    return None


def sandbox(root: Path) -> tempfile.TemporaryDirectory[str]:
    tmp = tempfile.TemporaryDirectory(prefix="mooddocs-")
    base = Path(tmp.name)
    for name in ("moodboard", "examples", "scripts", "tests"):
        if (root / name).exists():
            (base / name).symlink_to(root / name, target_is_directory=True)
    if (root / "docs").is_dir():
        (base / "docs").symlink_to(root / "docs", target_is_directory=True)
    return tmp


def check_links(root: Path, docs: list[Path]) -> list[str]:
    problems: list[str] = []
    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="replace")
        targets: list[tuple[str, str]] = []
        for target in LINK_RE.findall(text):
            if not target.startswith(("http", "#", "mailto:")):
                targets.append(("link", target))
        for _, lang, block in fences(text):
            if lang not in ("bash", "sh", "shell", ""):
                continue
            for line in block:
                if line.strip().startswith("#"):
                    continue
                for path in BASH_PATH_RE.findall(line):
                    targets.append(("command", path))
        for kind, raw in targets:
            clean = raw.split("#")[0].strip()
            if not clean or clean.startswith("$") or "*" in clean or "<" in clean:
                continue
            candidates = [root / clean, root / "moodboard" / clean]
            if not any(c.exists() for c in candidates):
                problems.append(f"{doc.relative_to(root)}: missing {kind} target {clean}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="replay the commands the docs promise")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--doc", action="append", help="limit to one doc name (repeatable)")
    parser.add_argument("--no-links", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if not (root / "moodboard").is_dir():
        print(f"no moodboard/ under {root} — wrong --root?")
        return 1

    docs = sorted(root.glob("docs/*.md"))
    if (root / "README.md").is_file():
        docs.append(root / "README.md")
    if args.doc:
        wanted = {Path(d).name for d in args.doc}
        docs = [d for d in docs if d.name in wanted]

    env = {k: v for k, v in os.environ.items() if k not in {"CLAUDE_SKILLS_DIR", "MOODLENS_SKILLS_DIR"}}
    env["NO_COLOR"] = "1"

    ran = skipped = failed = 0
    failures: list[str] = []
    skips: list[str] = []

    for doc in docs:
        blocks = fences(doc.read_text(encoding="utf-8", errors="replace"))
        created: set[str] = set()
        for _, lang, block in blocks:
            if lang in ("bash", "sh", "shell", ""):
                for _, cmd, _ in commands(block):
                    created |= creates(cmd)
        with sandbox(root) as tmp:
            # Reference docs show commands against "your board". Seed the example
            # board so those commands run instead of being skipped: a snippet that
            # is never executed is a snippet nobody has checked since it was typed.
            for name, source in SEEDS.items():
                if name in created:
                    continue
                if (root / source).is_file():
                    (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(root / source, Path(tmp) / name)
            for start, lang, block in blocks:
                if lang not in ("bash", "sh", "shell", ""):
                    continue
                for offset, cmd, end in commands(block):
                    where = f"{doc.relative_to(root)}:{start + offset}"
                    reason = skip_reason(cmd)
                    if reason is None:
                        absent = missing_input(cmd, Path(tmp), created)
                        if absent:
                            reason = f"uses {absent}, which this doc does not create"
                    if reason:
                        skipped += 1
                        skips.append(f"{where}  ({reason})")
                        if args.verbose:
                            print(f"  skip  {where}  ({reason})")
                        continue
                    expected = documented_exit(block, end)
                    try:
                        proc = subprocess.run(
                            ["bash", "-c", cmd],
                            cwd=tmp,
                            capture_output=True,
                            text=True,
                            timeout=240,
                            env=env,
                        )
                    except subprocess.TimeoutExpired:
                        failed += 1
                        failures.append(f"{where}  timed out\n    {cmd.splitlines()[0]}")
                        print(f"  FAIL  {where}  timed out")
                        continue
                    ran += 1
                    code = proc.returncode
                    if expected is not None and code != expected:
                        failed += 1
                        failures.append(f"{where}  exit {code}, doc says {expected}\n    {cmd.splitlines()[0]}")
                        print(f"  FAIL  {where}  exit {code}, doc says {expected}")
                        print(f"        {cmd.splitlines()[0]}")
                        for tail in (proc.stdout + proc.stderr).strip().splitlines()[-2:]:
                            print(f"        | {tail}")
                    elif expected is None and code != 0:
                        failed += 1
                        failures.append(f"{where}  exit {code}, doc implies success\n    {cmd.splitlines()[0]}")
                        print(f"  FAIL  {where}  exit {code}, doc implies success")
                        print(f"        {cmd.splitlines()[0]}")
                        for tail in (proc.stdout + proc.stderr).strip().splitlines()[-2:]:
                            print(f"        | {tail}")
                    elif args.verbose:
                        print(f"  ok    {where}  exit {code}")

    print()
    print(f"{ran} replayed, {skipped} skipped, {failed} failed, in {len(docs)} doc(s)")
    for item in skips:
        print(f"  not run  {item}")

    link_problems: list[str] = []
    if not args.no_links:
        link_problems = check_links(root, docs)
        for problem in link_problems:
            print(f"  LINK  {problem}")

    if failed or link_problems:
        print("\nA documented command that does not behave as documented is a doc bug.")
        for item in failures:
            print(f"  - {item}")
        print(f"{len(link_problems)} broken link(s).")
        return 1
    print("Every replayed command still does what the doc says, and every link resolves.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
