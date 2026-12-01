#!/usr/bin/env python3
"""codex-critic@2026.11 — a model lens with no hands.

Same contract as every other pack: the board arrives on stdin, one JSON object
leaves on stdout, and every finding must quote the board. The difference is who
does the reading.

Two things make a coding agent safe here. ``--output-schema`` means the answer is
checked against the shape before we ever see it, and ``-s read-only`` means the
agent can read the file it was handed and nothing else. It cannot edit the board,
run a build, or wander out of the repository, so "review" really is a reading.

Set ``MOODLENS_SKILLS_DIR`` to a directory of ``.md`` skill files to give it an
opinion to apply; without one it applies the rules below and nothing else.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LENS = "codex-critic@2026.11"
MAX_SKILL_CHARS = 24000
MAX_SKILL_FILES = 12

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["findings", "body"],
    "properties": {
        "body": {"type": "string"},
        "findings": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["rule", "subject", "message", "quote", "severity"],
                "properties": {
                    "rule": {"type": "string"},
                    "subject": {"type": "string"},
                    "message": {"type": "string"},
                    "quote": {"type": "string"},
                    "severity": {"type": "string", "enum": ["note", "warning"]},
                },
            },
        },
    },
}

RULES = """You are reviewing a moodboard for a design direction. You are a critic, not an editor.

Hard rules:
- Every finding must carry `quote`: text copied character for character from the board below.
  If you cannot copy the exact words, do not make the finding.
- `rule` is a short kebab id, e.g. "named-tension" or "no-refusal".
- `subject` is a ref id (r3), a brief key (palette), or a section (refs).
- Say what to change, not that something is "unclear". A finding a designer cannot act on is noise.
- At most 8 findings. Zero is a valid answer and better than invented ones.
- Do not praise, do not restate these rules, and do not review the brief's prose style.

What makes a board arguable: a named tension, a refusal (something on the board exists to be
rejected), notes that name a mechanism rather than a feeling, and a ranking that demotes something.
If one of those is missing, say which and quote where it should have been.

Answer with the JSON object described by the schema, and nothing else.
"""


def skills() -> str:
    raw = os.environ.get("MOODLENS_SKILLS_DIR", "").strip()
    if not raw:
        return ""
    root = Path(raw).expanduser()
    if not root.is_absolute():
        root = Path(os.environ.get("MOODLENS_CALLER_CWD", os.getcwd())) / root
    if not root.is_dir():
        sys.stderr.write(f"MOODLENS_SKILLS_DIR={root} is not a directory\n")
        raise SystemExit(2)
    files = [p for p in sorted(root.rglob("*.md")) if p.is_file()][:MAX_SKILL_FILES]
    if not files:
        sys.stderr.write(f"no .md skill files under {root}\n")
        raise SystemExit(2)
    chunks: list[str] = []
    budget = MAX_SKILL_CHARS
    for path in files:
        text = path.read_text(errors="replace").strip()
        if not text:
            continue
        piece = f"### {path.relative_to(root)}\n\n{text}"[:budget]
        chunks.append(piece)
        budget -= len(piece)
        if budget <= 0:
            break
    return "\n\nThe opinions to apply (these are not the standard and do not override the brief):\n\n" + "\n\n".join(chunks)


def main() -> int:
    board = sys.stdin.read()
    if not board.strip():
        sys.stderr.write("empty board\n")
        raise SystemExit(2)

    binary = shutil.which("codex")
    if not binary:
        sys.stderr.write("the codex CLI is not on PATH\n")
        raise SystemExit(3)

    prompt = RULES + skills()

    with tempfile.TemporaryDirectory() as tmp:
        schema_path = Path(tmp) / "schema.json"
        answer_path = Path(tmp) / "answer.json"
        schema_path.write_text(json.dumps(SCHEMA))
        cmd = [
            binary,
            "exec",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--output-schema",
            str(schema_path),
            "--output-last-message",
            str(answer_path),
            "--color",
            "never",
            prompt,
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=board,
                capture_output=True,
                text=True,
                timeout=int(os.environ.get("MOODLENS_CODEX_TIMEOUT", "200")),
                cwd=os.environ.get("MOODLENS_CALLER_CWD", os.getcwd()),
            )
        except subprocess.TimeoutExpired:
            sys.stderr.write("codex timed out\n")
            raise SystemExit(4)

        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "no output").strip().splitlines()
            sys.stderr.write(f"codex exited {proc.returncode}: {tail[-1][:300] if tail else ''}\n")
            raise SystemExit(proc.returncode)

        if not answer_path.is_file():
            sys.stderr.write("codex wrote no final message\n")
            raise SystemExit(5)
        text = answer_path.read_text().strip()

    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"codex answered with something that is not JSON: {exc.msg}\n")
        raise SystemExit(5)
    if not isinstance(payload, dict) or not isinstance(payload.get("findings"), list):
        sys.stderr.write("codex answered without a findings list\n")
        raise SystemExit(5)

    out = {
        "lens": LENS,
        "body": str(payload.get("body", ""))[:400],
        "findings": [
            {
                "rule": str(f.get("rule", "model")),
                "subject": str(f.get("subject", "")),
                "message": str(f.get("message", "")),
                "quote": str(f.get("quote", "")),
                "severity": f.get("severity", "warning"),
            }
            for f in payload["findings"]
            if isinstance(f, dict)
        ],
    }
    json.dump(out, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
