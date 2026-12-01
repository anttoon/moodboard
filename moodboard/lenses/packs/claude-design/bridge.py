#!/usr/bin/env python3
"""claude-design@2026.11 — a bridge, not a re-implementation.

This pack exists to prove one claim: a design skill written for Claude Code can
review a board without the moodboard standard knowing anything about it, and
without the skill being able to invent criticisms the board does not contain.

It does nothing clever. It hands the board text and whatever ``*.md`` skill files
you point it at to ``claude -p``, asks for the JSON shape the lens contract wants,
and prints it. The quote check still happens on our side, afterwards — a model
that hallucinates a criticism has to hallucinate the board text too.

    CLAUDE_SKILLS_DIR=~/skills/anthropic-design \\
      python3 moodboard/lenses/cli.py run board.mood --lens moodboard/lenses/packs/claude-design

Nothing is written anywhere, no tools are enabled (``--tools ""``), and the call
carries a budget cap. If ``claude`` is not installed the bridge exits non-zero and
the review says the lens was unavailable rather than pretending it passed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

LENS = "claude-design@2026.11"
MAX_SKILL_CHARS = 24000
MAX_FILES = 12

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["findings", "body"],
    "properties": {
        "body": {"type": "string", "description": "one sentence summarising the board"},
        "findings": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["rule", "subject", "message", "quote"],
                "properties": {
                    "rule": {"type": "string", "description": "short id, e.g. C03 or the skill's rule name"},
                    "subject": {"type": "string", "description": "ref id, brief key or section"},
                    "message": {"type": "string", "description": "what to change and why, in one or two sentences"},
                    "quote": {
                        "type": "string",
                        "description": "text copied CHARACTER FOR CHARACTER from the board, max 200 chars",
                    },
                    "severity": {"type": "string", "enum": ["note", "warning"]},
                },
            },
        },
    },
}

SYSTEM = """You are reviewing a moodboard for a design direction. You are a critic, not an editor.

Hard rules:
- Every finding must carry `quote`: text copied character for character from the board you were given.
  If you cannot copy the exact words, do not make the finding.
- Never quote the board's file name or bracketed section headers unless that is the thing you mean.
- `subject` is a ref id (r3), a brief key (palette), or a section (refs).
- Say what to change, not that something is "unclear". A finding a designer cannot act on is noise.
- At most 8 findings. Zero is a valid answer and better than invented ones.
- Do not restate the book's rules back at the reader; apply them.

The skills below are your opinion. They are not the standard and they do not override the board's brief.
"""


def skills_dir() -> Path:
    raw = os.environ.get("CLAUDE_SKILLS_DIR", "").strip()
    if not raw:
        sys.stderr.write("CLAUDE_SKILLS_DIR is not set — point it at a directory of skill .md files\n")
        raise SystemExit(2)
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path(os.environ.get("MOODLENS_CALLER_CWD", os.getcwd())) / path
    if not path.is_dir():
        sys.stderr.write(f"CLAUDE_SKILLS_DIR={path} is not a directory\n")
        raise SystemExit(2)
    return path


def read_skills(root: Path) -> str:
    files = [p for p in sorted(root.rglob("*.md")) if p.is_file()][:MAX_FILES]
    if not files:
        sys.stderr.write(f"no .md skill files under {root}\n")
        raise SystemExit(2)
    chunks: list[str] = []
    budget = MAX_SKILL_CHARS
    for path in files:
        text = path.read_text(errors="replace").strip()
        if not text:
            continue
        piece = f"### {path.relative_to(root)}\n\n{text}"
        if len(piece) > budget:
            piece = piece[:budget]
        chunks.append(piece)
        budget -= len(piece)
        if budget <= 0:
            break
    return "\n\n".join(chunks)


def main() -> int:
    board = sys.stdin.read()
    if not board.strip():
        sys.stderr.write("empty board\n")
        raise SystemExit(2)

    binary = shutil.which("claude")
    if not binary:
        sys.stderr.write("the claude CLI is not on PATH\n")
        raise SystemExit(3)

    root = skills_dir()
    system = SYSTEM + "\n\nThe design skills you are applying:\n\n" + read_skills(root)
    prompt = f"Review this moodboard.\n\n<board>\n{board}\n</board>"

    # ``--json-schema`` makes the CLI retry until the shape is satisfied, which on a
    # broken login means it hangs instead of saying the login is broken. The shape is
    # asked for in the prompt and enforced by the runner, where we can see it.
    ask = prompt + "\n\nAnswer with one JSON object and nothing else:\n" + json.dumps(SCHEMA)
    cmd = [
        binary,
        "-p",
        "--output-format",
        "json",
        "--tools",
        "",
        "--no-session-persistence",
        "--max-budget-usd",
        os.environ.get("CLAUDE_LENS_BUDGET", "1"),
        "--system-prompt",
        system,
        ask,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=int(os.environ.get("CLAUDE_LENS_TIMEOUT", "150")))
    except subprocess.TimeoutExpired:
        sys.stderr.write("claude timed out\n")
        raise SystemExit(4)

    # Parse before checking the exit code: a failed login comes back as exit 1 with
    # a JSON envelope whose ``result`` says why, and that sentence is the useful
    # thing to show. Raw JSON as an error message is noise pretending to be detail.
    envelope = None
    if proc.stdout.strip():
        try:
            envelope = json.loads(proc.stdout)
        except json.JSONDecodeError:
            envelope = None

    if isinstance(envelope, dict) and envelope.get("is_error"):
        why = str(envelope.get("result", "unknown error")).strip()
        sys.stderr.write(f"claude reported an error: {why[:300]}\n")
        raise SystemExit(6)

    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "no output").strip().splitlines()
        sys.stderr.write(f"claude exited {proc.returncode}: {message[-1][:300] if message else ''}\n")
        raise SystemExit(proc.returncode)

    if not isinstance(envelope, dict):
        sys.stderr.write("claude did not return JSON\n")
        raise SystemExit(5)

    payload = envelope.get("structured_output")
    if payload is None:
        text = envelope.get("result", "")
        if isinstance(text, str):
            text = text.strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            if text.startswith("{"):
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    payload = None
    if not isinstance(payload, dict):
        sys.stderr.write("claude answered without a structured result\n")
        raise SystemExit(5)

    findings = payload.get("findings", [])
    if not isinstance(findings, list):
        sys.stderr.write("claude answered findings that are not a list\n")
        raise SystemExit(5)

    out = {
        "lens": LENS,
        "body": str(payload.get("body", ""))[:400],
        "findings": [
            {
                "rule": str(f.get("rule", "skill")),
                "subject": str(f.get("subject", "")),
                "message": str(f.get("message", "")),
                "quote": str(f.get("quote", "")),
                "severity": f.get("severity", "warning"),
            }
            for f in findings
            if isinstance(f, dict)
        ],
    }
    json.dump(out, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
