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
           an executed fence that is not something the reader creates. A prose
           code span that names a file under this tree's own folders counts too:
           `docs/*.md`, `tools/*.py`, `examples/*.mood` and the like. A repo path
           in backticks is a promise to the reader, and a promise that resolves
           nowhere is the bug this checker exists to catch. A mention that names
           something elsewhere — another project's file, a path the reader will
           create — says so with `not in this tree: why` and is left alone.

  python3 scripts/check_docs.py                     # source tree
  python3 scripts/check_docs.py --root ~/…/moodboard  # the published mirror

Exit 0 when every command the docs print is either replayed to its documented
outcome or named under *not run*, and every link and named file resolves. Exit 1
otherwise: a doc that lies is a bug with the same severity as code that fails.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

FENCE_OPEN_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})([A-Za-z0-9_+.-]*)[ \t]*$")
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
# A path named in a sentence, not linked: "the checker is `moodboard/tools/check.py`".
# Only backticks, because that is how this tree quotes a filename, and only a
# file-like tail, because `docs/review/` in prose means the directory.
PROSE_PATH_RE = re.compile(
    r"`((?:docs|examples|moodboard|scripts|tests|tools)/[A-Za-z0-9._/-]+"
    r"\.(?:moodprofile|mood|md|py|sh|html|json|svg|mjs|txt|ya?ml))`")
NOT_IN_TREE = "not in this tree"
# A directory named in prose: "the review packet is shown in `docs/review/`".
# Only a repo path, only with its trailing slash. It is checked the way a named
# file is: a reader who follows it opens something, or the sentence is a dead end.
PROSE_DIR_RE = re.compile(
    r"`((?:docs|examples|moodboard|scripts|tests|tools|\.github)"
    r"/[A-Za-z0-9._/-]+/)`")
# Pages the demo writes into the mirror that no copy in this tree publishes.
# Prose may name them: whoever cloned the mirror has them. `docs/review/*.html`
# belongs to the same class, but a `*` never reaches PROSE_PATH_RE.
DEMO_PAGES = {"docs/index.html"}

SKIP_TOKENS = {
    "open ": "needs a browser",
    "serve.py": "needs a running server",
    "--write": "writes into the reader's tree",
    "pip install": "installs",
    "npm ": "installs",
    "npx ": "installs",
    "git commit": "needs a repo",
}


def scan_fences(
    text: str,
) -> tuple[list[tuple[int, str, list[str]]], int | None]:
    """Fenced blocks, plus the line of a fence that is opened and never closed.

    GitHub's rules, because a reader copies what GitHub renders: a fence may be
    indented up to three spaces (which is how fences inside list items are
    written), may use `~~~`, and may use more than three backticks so that a
    shorter fence can sit inside it. A checker that only sees column-zero triple
    backticks does not see those blocks at all, and a command inside them is
    never replayed, never listed, and never counted.

    An unterminated fence is the same gap one step further: nothing after it is
    rendered, and every command inside it is invisible to this checker. It is
    returned rather than dropped, so the caller can fail on it.
    """
    out: list[tuple[int, str, list[str]]] = []
    char = ""
    width = 0
    lang = ""
    block: list[str] | None = None
    start = 0
    opened = 0
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE_OPEN_RE.match(line)
        if block is None:
            if match:
                char, width = match.group(2)[0], len(match.group(2))
                lang, block, start = match.group(3) or "", [], number + 1
                opened = number
            continue
        if (match and match.group(2)[0] == char and len(match.group(2)) >= width
                and not match.group(3)):
            out.append((start, lang.lower(), block))
            block = None
            continue
        block.append(line)
    return out, (opened if block is not None else None)


def fences(text: str) -> list[tuple[int, str, list[str]]]:
    """(start line, language, lines) for each closed fenced block."""
    return scan_fences(text)[0]


def is_transcript(lang: str, block: list[str]) -> bool:
    """A fence that shows what a command printed, not a shell script."""
    return lang == "console" or (lang in EXEC_LANGS and any(line.startswith("$ ") for line in block))


def is_comment(line: str) -> bool:
    return line.strip().startswith("#")


def command_lines(lang: str, block: list[str]) -> list[tuple[int, str]]:
    """(index, text) of the lines in an executed fence that run.

    A fence with `$ ` prompts is a transcript whatever language it declares: the
    prompts are the author saying "this is what I typed and what came back", and
    running the printed output as shell would report `command not found` for
    every line of a table.

    Without prompts the fence is shell, and every non-blank, non-comment line is
    a command — an unknown first word is a command that may fail, not output to
    be skipped.
    """
    prompted = any(line.startswith("$ ") for line in block)
    if lang == "console" or (prompted and lang in EXEC_LANGS):
        out: list[tuple[int, str]] = []
        for index, line in enumerate(block):
            if line.startswith("$ "):
                out.append((index, line[2:]))
            elif line.strip() and not is_comment(line) and looks_like_command(line):
                # An unprompted line that is unmistakably a command: a reader
                # pasting the block would type it, so it is checked, not skipped.
                out.append((index, line))
        return out
    return [(i, line) for i, line in enumerate(block) if line.strip() and not is_comment(line)]


def body_lines(lang: str, block: list[str]) -> list[str]:
    """The block as typed, with console prompts removed and output marked.

    Output lines become `# output: …` so that the shell never runs them.
    """
    prompted = any(line.startswith("$ ") for line in block)
    if lang != "console" and not (prompted and lang in EXEC_LANGS):
        return block
    if not prompted:
        return block
    out: list[str] = []
    for index, line in enumerate(block):
        if line.startswith("$ "):
            out.append(line[2:])
        elif index > 0 and block[index - 1].rstrip().endswith("\\"):
            # A continuation of the command above it, not output: marking it
            # would pass the marker to the program as an argument.
            out.append(line)
        else:
            out.append("# output: " + line)
    return out


def first_word(line: str) -> str:
    stripped = line.strip().lstrip("$ ").strip()
    if not stripped or stripped[0] in "#|>[]()→-+*•":
        return ""
    # `FOO=bar python3 …` is a command, not an assignment. Strip the environment
    # prefix and judge what actually runs.
    while re.match(r"^[A-Za-z_][A-Za-z0-9_]*=\S*\s+\S", stripped):
        stripped = stripped.split(None, 1)[1].strip()
    return stripped.split()[0]


def looks_like_command(line: str, strict: bool = True) -> bool:
    """Whether a line is a command rather than prose or printed output.

    `strict` is for a line that was not typed at a prompt: then a bare PATH word
    is not enough — macOS ships `/usr/bin/what`, and prose like "what it is doing."
    would be replayed as shell. A command there needs a flag, a script, a path, or
    a word from the list. Unstrict asks only "could this be a command?", which is
    how a line in a shell fence that nobody classified gets run rather than
    silently skipped.
    """
    word = first_word(line)
    if not word:
        return False
    if word in CMD_WORDS:
        return True
    # A script, or a path to one: `examples/studio/replay.sh --keep`,
    # `./moodfmt`, `python3 x.py` (the word). A slash elsewhere in the sentence
    # ("feat/headline-depth, before the fix") is prose, not a program.
    if word.endswith((".py", ".sh")) or word.startswith(("./", "../", "/", "~/")):
        return True
    flags = bool(re.search(r"(?:^|\s)--?[A-Za-z]", line))
    if flags and word.islower() and word.isascii():
        return True
    try:
        resolves = shutil.which(word) is not None
    except OSError:
        return False
    return resolves and not strict


def commands(lang: str, block: list[str]) -> list[tuple[int, str, int, str | None]]:
    """Commands in one fence: (line offset, text, end offset, label).

    Commands are joined across `\\\\` continuations and heredocs. A label is the
    author's own `not replayed: …`, inline on the command or on the line above.

    In an executed fence the lines to run come from `command_lines`, so a word
    nobody listed is still run; in a fence that is not executed they come from
    `looks_like_command`, which only decides what must be labelled.
    """
    lines = body_lines(lang, block)
    if lang in EXEC_LANGS:
        starts = [index for index, _ in command_lines(lang, block)]
    else:
        starts = [index for index, line in enumerate(block) if looks_like_command(line)]
    result: list[tuple[int, str, int, str | None]] = []
    consumed = -1
    for start in starts:
        if start <= consumed:
            continue  # part of the command above it
        parts = [block[start].strip().lstrip("$ ")]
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
        consumed = cursor
        if parts:
            result.append((start + 1, cmd, cursor + 1, label))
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


def expectation(block: list[str], cmds: list[tuple[int, str, int, str | None]], index: int) -> int | None:
    """What the doc says this command should exit with.

    Two spellings are in use: `# exit 4` / `exit=4` on the lines that follow, and
    the terminal idiom where the next command is `echo $?` and the number it
    printed sits on the line after it. Both are the author's promise, so both are
    read here.

    Reads the raw fence, never the shell script built from it: that script marks
    output lines `# output: …`, and `echo $?` then `2` is a promise about the raw
    `2`, not about the marker.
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
        after = cmds[index + 2][0] - 1 if index + 2 < len(cmds) else len(block)
        for line in block[nxt[2] : after]:
            match = NUMBER_LINE_RE.match(line) or EXIT_RE.search(line)
            if match:
                return int(match.group(1) or match.group(2))
        return prose_exit(block, end, nxt[0] - 1)
    return prose_exit(block, end, (nxt[0] - 1) if nxt else len(block))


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


def server_probe(cmd: str, cwd: Path, env: dict[str, str]) -> str | None:
    """Why a command that needs a server does not even parse, or None.

    "Needs a running server" was a substring match, so `serve.py board.mood
    --typo` was excused without ever being run — an argument error that exits in
    milliseconds, hidden by the skip that exists for a process that blocks.

    Asking the parser with `-h` looked like the answer and was not: `argparse`
    acts on the help flag before it reports the arguments it did not recognise,
    so `serve.py board.mood --typo -h` prints help and exits 0. The documented
    command is run instead, for a few seconds, in its own process group: a
    server that starts is killed and excused, a parser that rejects its
    arguments is not.
    """
    proc = subprocess.Popen(
        ["bash", "-c", cmd], cwd=cwd, env=env, text=True, start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        out, _ = proc.communicate(timeout=6)
    except subprocess.TimeoutExpired:
        out = ""
    finally:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            pass
        proc.communicate()
    out = out or ""
    for needle in ("unrecognized arguments", "invalid choice", "error: argument"):
        if needle in out:
            last = out.strip().splitlines()[-1] if out.strip() else ""
            return f"its own parser rejects the documented arguments: {last.strip()[:160]}"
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


_PUBLISHERS: dict[str, object] = {}


def _publisher(root: Path):
    """The publisher that lives beside the docs, if this tree has one.

    The mirror has none — it has `MANIFEST.sha256` (hashes, not source names) —
    so in the mirror there are no second names at all, which is right: a clone's
    prose must open what the clone has.
    """
    key = str(root)
    if key not in _PUBLISHERS:
        path = root / "scripts" / "publish_moodboard.py"
        module = None
        if path.exists():
            spec = importlib.util.spec_from_file_location("check_docs_publisher", path)
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
        _PUBLISHERS[key] = module
    return _PUBLISHERS[key]


def layout_aliases(clean: str, root: Path) -> set[str]:
    """Every name the publisher gives this path, read from its own manifest.

    Derived, never restated: the pairs are the publisher's `MANIFEST` entries
    whose source and target differ, so this table cannot drift from the thing it
    describes. A path with no such entry has exactly one name.
    """
    out = {clean}
    publisher = _publisher(root)
    if publisher is None:
        return out
    for source, target in getattr(publisher, "MANIFEST", ()):
        if source == target:
            continue
        if clean == target:
            out.add(source)
        elif clean == source:
            out.add(target)
    return out


def dir_aliases(clean: str, root: Path) -> set[str]:
    """Every name the publisher gives this directory, read from its own manifest.

    Derived the way `layout_aliases` is: a pair whose two sides sit in different
    directories is a directory the publisher moved, so prose may name either.
    """
    out = {clean}
    publisher = _publisher(root)
    if publisher is None:
        return out
    for source, target in getattr(publisher, "MANIFEST", ()):
        if source == target or "/" not in source or "/" not in target:
            continue
        old = source.rsplit("/", 1)[0] + "/"
        new = target.rsplit("/", 1)[0] + "/"
        if old == new:
            continue
        if clean == new:
            out.add(old)
        elif clean == old:
            out.add(new)
    return out


def prose_lines(text: str) -> list[tuple[int, str]]:
    """Lines outside every fence: the prose a reader sees rendered."""
    fenced: set[int] = set()
    for start, _lang, block in fences(text):
        fenced.update(range(start - 1, start + len(block) + 1))
    return [(number, line) for number, line in enumerate(text.splitlines(), 1)
            if number not in fenced]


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
        # A page can name a file without linking it. This run certified "every
        # link resolves" while `docs/quality.md` sent a reader to a directory
        # that does not exist, because only `[text](target)` was ever looked at.
        for _number, line in prose_lines(text):
            if NOT_IN_TREE in line:
                continue
            for path in PROSE_PATH_RE.findall(line):
                targets.append(("named path", path))
            for path in PROSE_DIR_RE.findall(line):
                targets.append(("named directory", path))
        for kind, raw in targets:
            clean = raw.split("#")[0].strip()
            if not clean or clean.startswith("$") or "*" in clean or "<" in clean:
                continue
            if clean in DEMO_PAGES:
                continue
            # The path must exist here, or under a name the publisher itself
            # gives it. Both trees get this check, but only the source has a
            # publisher to read the pairs from; a clone of the published tree
            # must therefore open every path its own prose names.
            if kind == "named directory":
                if not any((root / c).is_dir() for c in dir_aliases(clean, root)):
                    problems.append(
                        f"{doc.relative_to(root)}: missing {kind} {clean} — "
                        f"nothing at that path here; name one that exists, or mark "
                        f"the mention 'not in this tree: why'")
                continue
            if not any((root / c).exists() for c in layout_aliases(clean, root)):
                problems.append(
                    f"{doc.relative_to(root)}: missing {kind} target {clean} — "
                    f"nothing at that path here; name one that exists, or mark "
                    f"the mention 'not in this tree: why'")
    return problems


def unmarked_commands(doc: str, lang: str, block: list[str],
                      start: int) -> tuple[list[str], list[str]]:
    """Command-looking lines in a fence that is not executed at all.

    A fence nobody runs is where a broken command hides, so a command in one must
    carry the author's own reason: `# not replayed: …`. Labelled lines are printed
    under *not run*; an unlabelled one is a failure. `start` is the document line
    of the fence's first content line, so a finding points at the line a reader
    would open.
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
            labelled.append(f"{doc}:{start + index}  ({inline.group(1).strip()})")
            continue
        match = LABEL_RE.search(above)
        if match and above.strip().startswith("#"):
            labelled.append(f"{doc}:{start + index}  ({match.group(1).strip()})")
            continue
        problems.append(f"{doc}:{start + index}  command in a ```{lang or 'plain'} fence, not labelled")
    return problems, labelled


def moodboard_docs(root: Path) -> list[Path]:
    """Every document a reader of this tree can open, in either layout.

    The set is the markdown the publisher ships — including a review packet under
    `docs/review/` and an example's README, which are outside `docs/*.md` and were
    previously invisible to this checker. In the source repository that set is
    read from the publisher's own plan; anywhere else (the published mirror, a
    fixture tree) it is every `.md` in the tree, because that is what a reader can
    open and copy from.
    """
    publisher = Path(__file__).resolve().parent / "publish_moodboard.py"
    if publisher.is_file():
        spec = importlib.util.spec_from_file_location("_publish_for_docs", publisher)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
                if Path(module.SRC).resolve() != root.resolve():
                    # A different tree (the published mirror or a fixture): the
                    # publisher's list is about the repository it lives in.
                    raise RuntimeError("different tree")
                writes, _problems = module.plan(root.parent / "moodboard")
                docs = [source for source, _target, _text in writes if source.suffix == ".md"]
                if docs:
                    return sorted(set(docs))
            except Exception:  # a broken publisher must not break the doc gate
                pass
    skip = {".git", "__pycache__", "node_modules", ".venv", "venv"}
    return sorted(
        path for path in root.rglob("*.md")
        if path.is_file() and not skip.intersection(path.parts)
    )


def unpublished_docs(root: Path, planned: list[Path], publisher: Path | None = None) -> list[str]:
    """A markdown page under `docs/`, at any depth, that a reader will never see.

    The scan set is the publisher's plan — or, in the published tree, the
    `MANIFEST.sha256` that plan produced — so a doc that is *added* anywhere
    under `docs/` (a page one directory down, in `docs/review/`, included) but
    never published is invisible to this gate and to the reader, with
    `0 failed` either way. A page may be private, but it has to say so on the
    page: `<!-- not published: why -->`.
    """
    publisher = publisher or Path(__file__).resolve().parent / "publish_moodboard.py"
    marker = re.compile(r"<!--\s*not published:", re.IGNORECASE)
    planned_paths: set[Path] = set()
    if publisher.is_file():
        spec = importlib.util.spec_from_file_location("_publish_for_cover", publisher)
        if not (spec and spec.loader):
            return []
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception:  # a broken publisher must not break the doc gate
            return []
        if Path(module.SRC).resolve() == root.resolve():
            planned_paths = {doc.resolve() for doc in planned}
    if not planned_paths:
        # A publisher beside the checker speaks only for the tree it publishes;
        # anywhere else the plan that ran is the manifest it wrote.
        manifest = root / "MANIFEST.sha256"
        if not manifest.is_file():
            return []
        for line in manifest.read_text(encoding="utf-8", errors="replace").splitlines():
            fields = line.split(None, 1)
            if len(fields) == 2:
                planned_paths.add((root / fields[1].strip()).resolve())
    missing: list[str] = []
    # A flat `docs/*.md` glob left every page one directory down unscanned: a
    # stray `docs/review/anything.md` was replayed as if planned and certified
    # by both the full run and `--doc`. The promise is every page under `docs/`.
    skip = {".git", "__pycache__", "node_modules", ".venv", "venv"}
    for path in sorted((root / "docs").rglob("*.md")):
        if not path.is_file() or skip.intersection(path.relative_to(root).parts):
            continue
        if path.resolve() in planned_paths:
            continue
        head = path.read_text(encoding="utf-8", errors="replace")[:600]
        if not marker.search(head):
            missing.append(str(path.relative_to(root)))
    return missing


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
        # A path is a path. Matching by basename alone let a page document
        # `--doc moodboard/AGENTS.md` against a tree where that file does not
        # exist, and pass because some other AGENTS.md did.
        for selector in args.doc:
            if "/" in selector and not (root / selector).is_file():
                print(f"no such document: {selector} (nothing at that path under {root})")
                return 2
        wanted = {Path(d).name for d in args.doc}
        docs = [d for d in docs if d.name in wanted]
        # A selector that matches nothing used to print `0 replayed … 0 failed`
        # and exit 0, which is the same output as a page that is entirely
        # correct. `--doc quickstart.md` — the re-score recipe — would have
        # passed against a tree with no quickstart, and against a renamed file.
        if not docs:
            names = ", ".join(sorted(str(d.relative_to(root)) for d in moodboard_docs(root))) or "none"
            print(f"no document matches --doc {', '.join(args.doc)}; this tree has: {names}")
            return 1

    # A doc command is run for its exit code, not with the reader's secrets. The
    # cwd and HOME are the temporary directory; PATH is kept so `python3` is the
    # python3 the reader has; everything else — API keys, tokens, a skills dir, a
    # `~/.cache` — is dropped, so a doc cannot reach a credential it never
    # mentions and a model-backed lens cannot pass by finding one.
    keep = {"PATH", "LANG", "LC_ALL", "TERM", "SYSTEMROOT"}
    base_env = {k: os.environ[k] for k in keep if k in os.environ}
    # A page may print `python3 scripts/check_docs.py` as its last check, and
    # that command replays the same page: the whole run then re-enters itself
    # until the timeout kills it silently. The depth says "this is a child of a
    # replay", and a child does not start another one.
    depth = int(os.environ.get("MOODBOARD_DOC_CHECK_DEPTH", "0"))
    base_env["MOODBOARD_DOC_CHECK_DEPTH"] = str(depth + 1)

    ran = skipped = failed = 0
    failures: list[str] = []
    skips: list[str] = []

    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="replace")
        blocks, unclosed = scan_fences(text)
        if unclosed is not None:
            line = (f"{doc.relative_to(root)}:{unclosed}  fence opened here is never "
                    "closed — nothing after it renders, and its commands were never replayed")
            failed += 1
            failures.append(line)
            print(f"  FAIL  {line}")
        created: set[str] = set()
        for _, lang, block in blocks:
            if lang in EXEC_LANGS:
                for _, cmd, _, _ in commands(lang, block):
                    created |= creates(cmd)
        for start, lang, block in blocks:
            problems, labelled = unmarked_commands(str(doc.relative_to(root)), lang, block, start)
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
                transcript = is_transcript(lang, block)
                for offset, cmd, end, label in cmds:
                    where = f"{doc.relative_to(root)}:{start + offset - 1}"
                    reason = label or skip_reason(cmd)
                    # A page whose last check is `scripts/check_docs.py` would
                    # replay every page from inside that replay: the run never
                    # ends and prints nothing, which reads as a hang. A page
                    # cannot replay itself; `--doc other.md` is bounded and runs.
                    if reason is None and "check_docs.py" in cmd.splitlines()[0]:
                        if "--doc" not in cmd.splitlines()[0] or depth >= 2:
                            reason = "the checker cannot replay itself"
                    if (reason is None and not transcript
                            and not looks_like_command(cmd.splitlines()[0], strict=False)):
                        word = first_word(cmd.splitlines()[0])
                        reason = (f"output in a shell fence ({word!r} is not a command on this"
                                  f" machine)")
                    if reason == "needs a running server" and label is None:
                        trouble = server_probe(cmd, Path(tmp), env)
                        if trouble:
                            failed += 1
                            failures.append(f"{where}  {trouble}\n    {cmd.splitlines()[0]}")
                            print(f"  FAIL  {where}  {trouble}")
                            continue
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
                    expected = expectation(block, cmds, index)
                    tail = texts.get(index, "").strip().splitlines()[-2:]
                    if ECHO_STATUS_RE.match(cmd):
                        # A bare `echo $?` only prints. What matters is that the
                        # number it prints is the one the block documented for the
                        # command above it, and that printing it cannot fail.
                        previous = index - 1
                        previous_expected = expectation(block, cmds, previous) if index else None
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

    # A page outside the publisher's plan is a page the reader never gets, and
    # `--doc docs/newpage.md` used to certify exactly that page: the rule ran
    # only in the full scan. It follows the selection now.
    selected = {path.resolve() for path in docs} if args.doc else None
    for name in unpublished_docs(root, moodboard_docs(root)):
        if selected is not None and (root / name).resolve() not in selected:
            continue
        failed += 1
        failures.append(
            f"{name}  is in docs/ but not in the publisher's plan, and the page does not say so\n"
            f"    add it to the publisher's plan, or mark it `<!-- not published: why -->`"
        )
        print(f"  FAIL  {name}  not published; the page does not say why")

    link_problems: list[str] = []
    if not args.no_links:
        link_problems = check_links(root, docs)
        for problem in link_problems:
            print(f"  LINK  {problem}")

    # A broken link is a failure in the same total. Printing `0 failed` above a
    # run that exits 1 for its links made the summary disagree with its own exit
    # code, and a summary that undercounts is the thing this page exists to stop.
    failed += len(link_problems)

    print()
    print(f"{ran} replayed, {skipped} not run, {failed} failed, in {len(docs)} doc(s)")
    for item in skips:
        print(f"  not run  {item}")

    if failed:
        print("\nA documented command that does not behave as documented, or a link that does not resolve, is a doc bug.")
        for item in failures:
            print(f"  - {item}")
        print(f"{len(link_problems)} broken link(s).")
        return 1
    print("Every command the docs print was replayed or named as not run, and every link and named file resolves.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
