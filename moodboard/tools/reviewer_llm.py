"""A model reviewer, behind the same contract, failing closed.

Nothing in this file knows which model it is talking to. It runs a command, hands
it the board, and expects JSON in the shape `Verdict.to_dict()` describes. Any
deviation — a crash, a timeout, prose instead of JSON, a finding without a
message — is treated as "the model could not review this", and the deterministic
stub answers instead.

That is the whole safety property: a model that misbehaves produces *no*
objections, never a crash and never an invented verdict.

    MOOD_REVIEWER_CMD='python3 review_board.py' \\
      python3 moodboard/moodreview.py review --new board.mood --profile p \\
      --reviewer llm --format markdown

The command gets the board text on stdin and the profile text on argv[1]; it
prints one JSON object:

    {"state": "changes_requested",
     "body": "why, in your own words",
     "findings": [{"line": 12, "rule": "refs.vague", "subject": "r2",
                   "message": "…"}]}
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import reviewer as reviewer_module  # noqa: E402

Verdict = reviewer_module.Verdict
Finding = reviewer_module.Finding


class CommandReviewer:
    """Run an external reviewer; validate what it says; fall back if it cannot."""

    def __init__(self, command: str, name: str = "llm", timeout: int = 120, fallback=None) -> None:
        self.command = command
        self.name = name
        self.timeout = timeout
        self.fallback = fallback or reviewer_module.StubReviewer()
        self.last_error = ""

    def review(self, board, rules, brief: str = "") -> Verdict:
        payload = {
            "board": getattr(board, "path", ""),
            "brief": getattr(board, "brief", {}),
            "refs": [
                {"id": r.id, "kind": r.kind, "note": r.note, "tags": r.tags, "by": r.by, "line": r.line}
                for r in getattr(board, "refs", [])
            ],
            "rules": [{"rule": r.describe(), "reason": r.reason} for r in rules],
        }
        try:
            proc = subprocess.run(
                self.command,
                shell=True,
                input=json.dumps(payload, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return self._fallback(board, rules, f"the reviewer did not run: {exc}")
        if proc.returncode != 0:
            return self._fallback(board, rules, f"the reviewer exited {proc.returncode}")
        try:
            verdict = self._parse(proc.stdout)
        except ValueError as exc:
            return self._fallback(board, rules, f"the reviewer's answer was unusable: {exc}")
        return verdict

    def _parse(self, text: str) -> Verdict:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"not JSON ({exc.msg})") from exc
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        state = data.get("state")
        if state not in {"approved", "changes_requested"}:
            raise ValueError(f"state {state!r} is not approved or changes_requested")
        raw = data.get("findings", [])
        if not isinstance(raw, list):
            raise ValueError("findings is not a list")
        findings: list[Finding] = []
        for item in raw:
            if not isinstance(item, dict) or not item.get("message"):
                raise ValueError("a finding has no message")
            findings.append(
                Finding(
                    int(item.get("line") or 0),
                    str(item.get("rule") or "reviewer"),
                    str(item.get("subject") or ""),
                    str(item["message"]),
                    str(item.get("severity") or "advisory"),
                )
            )
        if state == "approved" and findings:
            raise ValueError("approved with findings is a contradiction")
        if state == "changes_requested" and not findings:
            raise ValueError("changes_requested with no findings cannot be acted on")
        return Verdict(state=state, findings=findings, body=str(data.get("body") or ""), reviewer=self.name)

    def _fallback(self, board, rules, why: str) -> Verdict:
        self.last_error = why
        verdict = self.fallback.review(board, rules)
        verdict.body = f"{verdict.body}\n\n(model reviewer unavailable: {why})"
        return verdict


def from_env() -> "CommandReviewer | None":
    command = os.environ.get("MOOD_REVIEWER_CMD", "").strip()
    return CommandReviewer(command) if command else None
