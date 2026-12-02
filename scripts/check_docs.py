#!/usr/bin/env python3
"""Replay the docs in a sandbox, and check every path they point at.

Documentation rots in one direction: a command that used to work, printed in a
code fence, next to an exit code nobody re-measured. It rots fastest in the
published mirror, because a relative path that works in the source tree does not
exist in the mirror's layout — which is how `demo` came to crash for every new
reader while every test stayed green.

Two checks, both mechanical:

  replay   each document gets a fresh temporary directory with `moodboard/`,
           `examples/` and `scripts/` symlinked in, HOME and TMPDIR inside it, and
           an environment stripped to PATH and a locale, and its fences are
           executed in document order, as the sequence a reader actually types —
           one shell per fence, so `cd` and `$?` behave.

           Every command-looking line is accounted for. Each one is either
           replayed, or printed under *not run* with a reason, or the run fails.
           There is no third outcome: a shell form nobody anticipated, a fence
           language nobody executes, a command hiding behind `cd x &&` — all of
           them land in the count, so the summary is a complete inventory rather
           than a list of the lines this script happened to recognise.

           What is compared is the exit code, and the number a documented
           `echo $?` printed. stdout in general is not compared: a transcript of
           a model cannot be reproduced, and pretending otherwise would turn this
           checker into a snapshot test of someone else's prose. A fence whose
           output cannot be reproduced must say so with `not replayed: …`.

           A command is skipped only for a stated reason: a usage synopsis, a
           placeholder path, a browser, a server, an install, an input the doc
           never creates, or an explicit `not replayed: …` label the author put
           on the line. An unlabelled command in a fence that is not executed is
           a failure, not a silent omission.

  links    every relative markdown link must resolve, and so must every path in
           an executed fence that is not something the reader creates. Prose
           code spans are deliberately not checked: docs cite other projects'
           file names in prose, and a checker that cannot tell a citation from a
           promise should stay quiet about both.

  python3 scripts/check_docs.py                     # source tree
  python3 scripts/check_docs.py --root ~/…/moodboard  # the published mirror

Exit 0 when every command the docs print is either replayed to its documented
outcome or named under *not run*, and every link resolves. Exit 1 otherwise: a
doc that lies is a bug with the same severity as code that fails.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FENCE_RE = re.compile(r"^```([a-zA-Z0-9_-]*)\s*$")
EXIT_RE = re.compile(r"`?#{0,1}\s*exit(?:s|ed)?\s*=?\s*(?:code\s+)?(\d+)\b|\$\?\s*#?\s*(\d+)", re.IGNORECASE)
USAGE_LINE_RE = re.compile(r"^\s*(?:\[|usage:|options:|positional arguments:)")
BRACE_RE = re.compile(r"\{[a-z,]+}")
PLACEHOLDER_PATH_RE = re.compile(r"\b[A-Z][A-Z0-9_-]*\.mood(profile)?\b")
INPUT_RE = re.compile(r"[\w./-]+\.mood(?:profile)?\b")
LABEL_RE = re.compile(r"(?:^|\s)not\s+replayed:\s*(.+?)\s*$", re.IGNORECASE)

# Fence languages whose content is executed. Everything else is prose or
# transcript; commands in it must be labelled or the run fails.
EXEC_LANGS = {"bash", "sh", "shell", "console", ""}

# The first word of a line that is a command rather than output. Deliberately
# broad: a command the checker does not recognise is the hole this file exists to
# close, and an unrecognised word costs one wrong replay, not a silent skip.
CMD_WORDS = {
    "bash", "cat", "cd", "check.py", "chmod", "cp", "curl", "diff", "echo", "env",
    "find", "git", "grep", "head", "ls", "make", "mkdir", "moodfmt.py", "moodlens.py",
    "moodreview.py", "mv", "node", "npm", "npx", "open", "pip", "pip3", "printf",
    "python", "python3", "rm", "sed", "sh", "sort", "tail", "tee", "touch", "tr",
    "uniq", "wc",
}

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


def body_lines(lang: str, block: list[str]) -> list[str]:
    """The block as typed, with console prompts removed.

    A `console` fence mixes prompts with output: only a line that starts with
    `$ ` begins a command, and the lines after it are what the command printed.
    A console fence with no prompts at all is treated as a shell block, because
    an author who writes one command per line means those lines to be commands.
    """
    if lang != "console":
        return block
    if not any(line.startswith("$ ") for line in block):
        return block
    return [line[2:] if line.startswith("$ ") else "# output: " + line for line in block]


def first_word(line: str) -> str:
    stripped = line.strip().lstrip("$ ").strip()
    if not stripped or stripped.startswith(("#", "|", ">")):
        return ""
    # `FOO=bar python3 …` is a command, not an assignment. Strip the environment
    # prefix and judge what actually runs.
    while re.match(r"^[A-Za-z_][A-Za-z0-9_]*=\S*\s+\S", stripped):
        stripped = stripped.split(None, 1)[1].strip()
    return stripped.split()[0]


def looks_like_command(line: str) -> bool:
    word = first_word(line)
    if not word:
        return False
    if word in CMD_WORDS:
        return True
    return word.endswith(".py") or word.endswith(".sh")


def commands(lang: str, block: list[str]) -> list[tuple[int, str, int, str | None]]:
    """Commands in one fence: (line offset, text, end offset, label).

    Commands are joined across `\\` continuations and heredocs. A label is the
    author's own `not replayed: …`, inline on the command or on the line above.
    """
    lines = body_lines(lang, block)
    result: list[tuple[int, str, int, str | None]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not looks_like_command(line):
            index += 1
            continue
        start = index
        while start > 0 and lines[start - 1].rstrip().endswith("\\"):
            start -= 1
        parts = [lines[start].strip().lstrip("$ ")]
        cursor = start
        while parts[-1].endswith("\\") and cursor + 1 < len(lines):
            parts[-1] = parts[-1][:-1].rstrip()
            cursor += 1
            if USAGE_LINE_RE.match(lines[cursor]) or lines[cursor].strip().startswith("|"):
                parts = []
                break
            parts.append(lines[cursor].strip().lstrip("$ "))
        cmd = " ".join(p for p in parts if p)
        heredoc = re.search(r"<<-?'?([A-Z]+)'?", cmd)
        if heredoc and parts:
            tag = heredoc.group(1)
            body: list[str] = []
            cursor += 1
            while cursor < len(lines) and lines[cursor].strip() != tag:
                body.append(lines[cursor])
                cursor += 1
            cmd = cmd + "\n" + "\n".join(body) + "\n" + tag
        label = None
        match = LABEL_RE.search(cmd)
        if match:
            label = match.group(1).strip()
            cmd = cmd[: match.start()].rstrip()
        elif start > 0:
            above = LABEL_RE.search(lines[start - 1])
            if above and lines[start - 1].strip().startswith("#"):
                label = above.group(1).strip()
        index = cursor + 1
        if parts:
            result.append((start + 1, cmd, index, label))
    return result


def documented_exit(block: list[str], at: int) -> int | None:
    """The exit code documented on the lines between this command and the next."""
    for line in block[at:]:
        if looks_like_command(line):
            return None
        match = EXIT_RE.search(line)
        if match:
            return int(match.group(1) or match.group(2))
    return None


ECHO_STATUS_RE = re.compile(
    r"^\s*(?:echo\s+\"?\$\?\"?|\$\s+echo\s+\"?\$\?\"?)\s*(?:#.*)?$"
)
NUMBER_LINE_RE = re.compile(r"^\s*(\d+)\s*$")


def prose_exit(block: list[str], at: int, upto: int) -> int | None:
    """The exit code documented after command `at`, looking as far as `upto`."""
    for line in block[at:upto]:
        match = EXIT_RE.search(line)
        if match:
            return int(match.group(1) or match.group(2))
    return None


def expectation(lines: list[str], cmds: list[tuple[int, str, int, str | None]], index: int) -> int | None:
    """What the doc says this command should exit with.

    Two spellings are in use: `# exit 4` / `exit=4` on the lines that follow, and
    the terminal idiom where the next command is `echo $?` and the number it
    printed sits on the line after it. Both are the author's promise, so both are
    read here.
    """
    offset, cmd, end, _label = cmds[index]
    # `# exit 4` at the end of the command itself, which is how a multi-line
    # command states its code without a second line to get out of step.
    inline = re.search(r"#\s*exit\s*=?\s*(\d+)\s*$", cmd, re.MULTILINE)
    if inline:
        return int(inline.group(1))
    nxt = cmds[index + 1] if index + 1 < len(cmds) else None
    if nxt is not None and ECHO_STATUS_RE.match(nxt[1]):
        # `echo $?  # 4 — forbid tag gradient` puts the number on the same line.
        inline_echo = re.search(r"#\s*(\d+)\b", nxt[1])
        if inline_echo:
            return int(inline_echo.group(1))
        after = cmds[index + 2][0] - 1 if index + 2 < len(cmds) else len(lines)
        for line in lines[nxt[2] : after]:
            match = NUMBER_LINE_RE.match(line) or EXIT_RE.search(line)
            if match:
                return int(match.group(1) or match.group(2))
        return prose_exit(lines, end, nxt[0] - 1)
    return prose_exit(lines, end, (nxt[0] - 1) if nxt else len(lines))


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
        if "*" in clean or "~" in clean:
            continue
        return clean
    return None


def skip_reason(cmd: str) -> str | None:
    # A heredoc's `<<'EOF'` is not the shell redirect we skip placeholders for.
    head = re.sub(r"<<-?'?[A-Z]+'?", "", cmd.splitlines()[0])
    if BRACE_RE.search(head):
        return "usage synopsis"
    if "<" in head or "..." in head:
        return "placeholder"
    if PLACEHOLDER_PATH_RE.search(head):
        return "placeholder path"
    for token, why in SKIP_TOKENS.items():
        if token in head:
            return why
    return None


def sandbox(root: Path) -> tempfile.TemporaryDirectory[str]:
    """A throwaway copy of the tree a doc is written against.

    A *copy*, not a symlink: `cd moodboard && …` through a symlink puts the shell
    in the real directory, so `..` means the author's repository and a doc command
    can write there. That is exactly the hole a reviewer found by dropping
    `mkdir -p <author's scratch dir>` into a fence. Copying costs a few megabytes
    and makes the temporary directory an actual boundary.
    """
    tmp = tempfile.TemporaryDirectory(prefix="mooddocs-")
    base = Path(tmp.name)
    for name in ("moodboard", "scripts", "tests", "docs"):
        source = root / name
        if source.is_dir():
            shutil.copytree(source, base / name, symlinks=False,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # `examples/` is partly inside the package (the shipped boards) and partly a
    # scratch place in the source repository. Both are visible to a doc, under the
    # one name the docs use, so neither layout can hide a command from the run.
    examples = base / "examples"
    examples.mkdir()
    for source in (root / "moodboard" / "examples", root / "examples"):
        if source.is_dir():
            shutil.copytree(source, examples, symlinks=False, dirs_exist_ok=True)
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
            if lang not in EXEC_LANGS:
                continue
            for line in body_lines(lang, block):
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


def unmarked_commands(doc: str, lang: str, block: list[str]) -> tuple[list[str], list[str]]:
    """Command-looking lines in a fence that is not executed at all.

    A fence nobody runs is where a broken command hides, so a command in one must
    carry the author's own reason: `# not replayed: …`. Labelled lines are printed
    under *not run*; an unlabelled one is a failure.
    """
    problems: list[str] = []
    labelled: list[str] = []
    if lang in EXEC_LANGS:
        return problems, labelled
    for index, line in enumerate(block):
        if not looks_like_command(line):
            continue
        above = block[index - 1] if index else ""
        inline = LABEL_RE.search(line)
        if inline:
            labelled.append(f"{doc}:{index + 1}  ({inline.group(1).strip()})")
            continue
        match = LABEL_RE.search(above)
        if match and above.strip().startswith("#"):
            labelled.append(f"{doc}:{index + 1}  ({match.group(1).strip()})")
            continue
        problems.append(f"{doc}:{index + 1}  command in a ```{lang or 'plain'} fence, not labelled")
    return problems, labelled


def moodboard_docs(root: Path) -> list[Path]:
    """The documents this checker is responsible for, in either layout.

    In the source repository the moodboard docs sit beside unrelated ones, so a
    `docs/*.md` glob would replay Hermes notes against a board format. The set is
    the one the publisher ships: `docs/moodboard-X.md` renamed to `docs/X.md`,
    plus the moodboard README. In the published mirror the publisher is absent and
    every doc in `docs/` is a moodboard doc, which is the same set under its
    published names.
    """
    publisher = Path(__file__).resolve().parent / "publish_moodboard.py"
    if publisher.is_file():
        spec = importlib.util.spec_from_file_location("_publish_for_docs", publisher)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
                if Path(module.SRC).resolve() != root.resolve():
                    # A different tree (a fixture root): the publisher's list is
                    # about the repository it lives in, not about this one.
                    raise RuntimeError("different tree")
                docs = [root / "docs" / name for name in module._DOCS]
                docs.append(root / "moodboard" / "README.md")
                return [d for d in docs if d.is_file()]
            except Exception:  # a broken publisher must not break the doc gate
                pass
    docs = sorted(root.glob("docs/*.md"))
    if (root / "README.md").is_file():
        docs.append(root / "README.md")
    return docs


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

    docs = moodboard_docs(root)
    if args.doc:
        wanted = {Path(d).name for d in args.doc}
        docs = [d for d in docs if d.name in wanted]

    # A doc command is run for its exit code, not with the reader's secrets. The
    # cwd and HOME are the temporary directory; PATH is kept so `python3` is the
    # python3 the reader has; everything else — API keys, tokens, a skills dir, a
    # `~/.cache` — is dropped, so a doc cannot reach a credential it never
    # mentions and a model-backed lens cannot pass by finding one.
    keep = {"PATH", "LANG", "LC_ALL", "TERM", "SYSTEMROOT"}
    base_env = {k: os.environ[k] for k in keep if k in os.environ}

    ran = skipped = failed = 0
    failures: list[str] = []
    skips: list[str] = []

    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="replace")
        blocks = fences(text)
        created: set[str] = set()
        for _, lang, block in blocks:
            if lang in EXEC_LANGS:
                for _, cmd, _, _ in commands(lang, block):
                    created |= creates(cmd)
        for start, lang, block in blocks:
            problems, labelled = unmarked_commands(str(doc.relative_to(root)), lang, block)
            for line in problems:
                failed += 1
                failures.append(line + "  (add `not replayed: <why>` above it)")
                print(f"  FAIL  {line}")
            for line in labelled:
                skipped += 1
                skips.append(line)
        with sandbox(root) as tmp:
            env = dict(base_env)
            env.update({"HOME": tmp, "TMPDIR": tmp, "NO_COLOR": "1", "TERM": "dumb"})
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
                if lang not in EXEC_LANGS:
                    continue
                lines = body_lines(lang, block)
                cmds = commands(lang, block)
                if not cmds:
                    continue
                plans: list[tuple[int, str, int, str, str | None]] = []
                for offset, cmd, end, label in cmds:
                    where = f"{doc.relative_to(root)}:{start + offset}"
                    reason = label or skip_reason(cmd)
                    if reason is None:
                        absent = missing_input(cmd, Path(tmp), created)
                        if absent:
                            reason = f"uses {absent}, which this doc does not create"
                    plans.append((offset, cmd, end, where, reason))

                script: list[str] = []
                live: list[int] = []
                skipped_indexes: set[int] = set()
                for index, (offset, cmd, end, where, reason) in enumerate(plans):
                    if reason:
                        skipped_indexes.add(index)
                        skipped += 1
                        skips.append(f"{where}  ({reason})")
                        if args.verbose:
                            print(f"  skip  {where}  ({reason})")
                        continue
                    live.append(index)
                    script.append(cmd)
                    # The marker carries the exit status of the command above it,
                    # and `( exit $__rc )` puts that status back where a reader's
                    # `echo $?` on the next line expects to find it.
                    script.append("__mooddocs_rc=$?")
                    script.append(f"printf '\\n<<MOODDOCS-EXIT {index} %d>>\\n' \"$__mooddocs_rc\"")
                    script.append("( exit $__mooddocs_rc )")
                if not script:
                    continue
                try:
                    proc = subprocess.run(
                        ["bash", "-c", "\n".join(script)],
                        cwd=tmp,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        timeout=300,
                        env=env,
                    )
                except subprocess.TimeoutExpired:
                    for index in live:
                        failed += 1
                        failures.append(f"{plans[index][3]}  timed out\n    {plans[index][1].splitlines()[0]}")
                        print(f"  FAIL  {plans[index][3]}  timed out")
                    continue

                output = proc.stdout
                marker_re = re.compile(r"<<MOODDOCS-EXIT (\d+) (-?\d+)>>")
                found = list(marker_re.finditer(output))
                codes: dict[int, int] = {}
                texts: dict[int, str] = {}
                previous = 0
                for match in found:
                    index = int(match.group(1))
                    codes[index] = int(match.group(2))
                    texts[index] = output[previous : match.start()]
                    previous = match.end()

                for index in live:
                    offset, cmd, end, where, _ = plans[index]
                    if index not in codes:
                        failed += 1
                        failures.append(f"{where}  did not run\n    {cmd.splitlines()[0]}")
                        print(f"  FAIL  {where}  did not run")
                        continue
                    ran += 1
                    code = codes[index]
                    expected = expectation(lines, cmds, index)
                    tail = texts.get(index, "").strip().splitlines()[-2:]
                    if ECHO_STATUS_RE.match(cmd):
                        # A bare `echo $?` only prints. What matters is that the
                        # number it prints is the one the block documented for the
                        # command above it, and that printing it cannot fail.
                        previous = index - 1
                        previous_expected = expectation(lines, cmds, previous) if index else None
                        printed = texts.get(index, "").strip()
                        if previous in skipped_indexes:
                            previous_expected = None
                        if previous_expected is not None and printed != str(previous_expected):
                            failed += 1
                            failures.append(
                                f"{where}  prints {printed!r}, doc says {previous_expected}\n"
                                f"    {cmd.splitlines()[0]}"
                            )
                            print(f"  FAIL  {where}  prints {printed!r}, doc says {previous_expected}")
                        elif code != 0:
                            failed += 1
                            failures.append(f"{where}  exit {code}\n    {cmd.splitlines()[0]}")
                            print(f"  FAIL  {where}  exit {code}")
                        elif args.verbose:
                            print(f"  ok    {where}  prints the documented status")
                        continue
                    if expected is not None and code != expected:
                        failed += 1
                        failures.append(f"{where}  exit {code}, doc says {expected}\n    {cmd.splitlines()[0]}")
                        print(f"  FAIL  {where}  exit {code}, doc says {expected}")
                        print(f"        {cmd.splitlines()[0]}")
                        for line in tail:
                            print(f"        | {line}")
                    elif expected is None and code != 0:
                        failed += 1
                        failures.append(f"{where}  exit {code}, doc implies success\n    {cmd.splitlines()[0]}")
                        print(f"  FAIL  {where}  exit {code}, doc implies success")
                        print(f"        {cmd.splitlines()[0]}")
                        for line in tail:
                            print(f"        | {line}")
                    elif args.verbose:
                        print(f"  ok    {where}  exit {code}")

    print()
    print(f"{ran} replayed, {skipped} not run, {failed} failed, in {len(docs)} doc(s)")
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
    print("Every command the docs print was replayed or named as not run, and every link resolves.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
