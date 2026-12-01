"""Running a lens, and trusting nothing it says until its quotes check out.

The lens process gets the board's ``.mood`` text on stdin and writes one JSON
object on stdout. That is the whole wire format: no imports, no callbacks, no
Python API to keep compatible. A lens can be a shell script, a Claude Code skill,
a Rust binary, or the stub below, and the standard does not learn anything about
it.

Every output is re-checked here, because the one thing a lens must not be able to
do is put words in the board's mouth:

  * a finding without a ``quote`` is refused
  * a quote that does not appear in the board is refused
  * a severity other than note/warning is refused
  * any unknown key is refused

A refusal makes the *whole lens* unavailable, not just the finding. A lens that
invented one quote has told you what it is worth on that run.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from .contract import (
    FINDING_KEYS,
    MAX_BODY,
    MAX_FINDINGS,
    MAX_MESSAGE,
    MAX_QUOTE,
    RESULT_KEYS,
    SEVERITIES,
    Finding,
    LensError,
    Result,
    Spec,
)

_ROOT = Path(__file__).resolve().parent.parent


def _on_path() -> None:
    for sub in (_ROOT, _ROOT / "tools"):
        if str(sub) not in sys.path:
            sys.path.insert(0, str(sub))


def _squash(text: str) -> str:
    return " ".join(text.split())


def quoted(finding: Finding, board_text: str) -> bool:
    """Is the quote actually in this board? Whitespace differences are forgiven."""
    quote = finding.quote.strip()
    if not quote:
        return False
    if quote in board_text:
        return True
    return _squash(quote) in _squash(board_text)


def _fail(spec: Spec, detail: str) -> Result:
    return Result(lens=spec.address, state="unavailable", detail=detail)


def accept(spec: Spec, payload: bytes | str, board_text: str) -> Result:
    """Validate one lens output object. Raises nothing; a bad output is unavailable."""
    if isinstance(payload, bytes):
        try:
            payload = payload.decode()
        except UnicodeDecodeError:
            return _fail(spec, "output was not UTF-8 text")
    text = payload.strip()
    if not text:
        return _fail(spec, "wrote nothing to stdout")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        head = text.splitlines()[0][:160]
        return _fail(spec, f"output is not JSON ({exc.msg} at char {exc.colno}) — first line was {head!r}")
    if not isinstance(raw, dict):
        return _fail(spec, "output must be one JSON object")

    unknown = sorted(set(raw) - set(RESULT_KEYS))
    if unknown:
        return _fail(spec, f"unknown key(s) in output: {', '.join(unknown)}")

    lens = raw.get("lens", spec.address)
    if lens != spec.address:
        return _fail(spec, f"output says it is {lens!r} but the pack is {spec.address!r}")

    body = raw.get("body", "")
    if not isinstance(body, str):
        return _fail(spec, "body must be a string")
    body = body.strip()[:MAX_BODY]

    findings_raw = raw.get("findings", [])
    if not isinstance(findings_raw, list):
        return _fail(spec, "findings must be a list")
    if len(findings_raw) > MAX_FINDINGS:
        return _fail(spec, f"reported {len(findings_raw)} findings; the contract caps a lens at {MAX_FINDINGS}")

    findings: list[Finding] = []
    for index, item in enumerate(findings_raw, 1):
        if not isinstance(item, dict):
            return _fail(spec, f"finding #{index} is not an object")
        extra = sorted(set(item) - set(FINDING_KEYS))
        if extra:
            return _fail(spec, f"finding #{index} has unknown key(s): {', '.join(extra)}")
        missing = [k for k in ("rule", "message", "quote") if not str(item.get(k) or "").strip()]
        if missing:
            return _fail(spec, f"finding #{index} is missing {', '.join(missing)}")
        quote = str(item.get("quote")).strip()
        if len(quote) > MAX_QUOTE:
            return _fail(spec, f"finding #{index} quotes {len(quote)} characters; the cap is {MAX_QUOTE}")
        if len(str(item.get("message"))) > MAX_MESSAGE:
            return _fail(spec, f"finding #{index} says {len(str(item.get('message')))} characters; the cap is {MAX_MESSAGE}")
        severity = item.get("severity", "warning")
        if severity not in SEVERITIES:
            return _fail(spec, f"finding #{index} severity {severity!r} is not one of {', '.join(SEVERITIES)}")
        finding = Finding(
            rule=str(item.get("rule")).strip(),
            subject=str(item.get("subject") or "").strip(),
            message=str(item.get("message")).strip(),
            quote=quote,
            severity=severity,
        )
        if not quoted(finding, board_text):
            return _fail(
                spec,
                f"finding {finding.rule} quotes text that is not in this board: {quote[:120]!r}",
            )
        findings.append(finding)

    return Result(
        lens=spec.address,
        state="reported" if findings else "nothing",
        findings=findings,
        body=body,
    )


def _run_builtin(spec: Spec, board, board_text: str, rules) -> Result:
    if spec.builtin != "stub":
        return _fail(spec, f"unknown built-in {spec.builtin!r}")
    if board is None:
        # It reads the parsed board rather than the text, so an unparseable file is
        # something it cannot answer — which is "unavailable", never "nothing".
        return _fail(spec, "the board did not parse, so this lens has nothing to read")
    _on_path()
    import reviewer  # noqa: PLC0415 — optional, keeps the format importable without tools/

    verdict = reviewer.StubReviewer().review(board, list(rules or []), "")
    lines = board_text.splitlines()
    findings: list[Finding] = []
    for f in verdict.findings:
        quote = ""
        if isinstance(f.line, int) and 1 <= f.line <= len(lines):
            quote = lines[f.line - 1].strip()
        if not quote:
            quote = (f.subject or "").strip()
        if not quote:
            continue
        findings.append(
            Finding(
                rule=f.rule,
                subject=f.subject,
                message=f.message,
                quote=quote[:MAX_QUOTE],
                severity="note" if f.severity == "note" else "warning",
            )
        )
    return Result(
        lens=spec.address,
        state="reported" if findings else "nothing",
        findings=findings[:MAX_FINDINGS],
        body=verdict.body,
    )


def run(spec: Spec, board_text: str, board=None, rules=()) -> Result:
    """Run one lens against one board. Never raises for a lens's own failure."""
    if spec.builtin:
        return _run_builtin(spec, board, board_text, rules)

    if not spec.run:
        return _fail(spec, "spec-only pack: it has no run command, so it can only be listed")

    missing = [name for name in spec.needs if not os.environ.get(name)]
    if missing:
        return _fail(spec, f"needs {', '.join('$' + m for m in missing)} in the environment before it can run")

    cwd = spec.pack_dir or _ROOT
    env = dict(os.environ)
    env["MOODLENS_FORMAT"] = "moodlens/1"
    # The lens runs with its pack as cwd, so a relative path the user typed on the
    # command line means nothing to it. Hand it over explicitly.
    env["MOODLENS_CALLER_CWD"] = os.getcwd()
    try:
        proc = subprocess.run(
            list(spec.run),
            input=board_text,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=spec.timeout,
        )
    except FileNotFoundError:
        return _fail(spec, f"cannot execute {spec.run[0]!r} — not on PATH")
    except subprocess.TimeoutExpired:
        return _fail(spec, f"timed out after {spec.timeout:g}s")
    except OSError as exc:
        return _fail(spec, f"could not start {spec.run[0]!r}: {exc}")

    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = tail[-1][:300] if tail else "no message"
        return _fail(spec, f"exited {proc.returncode}: {detail}")
    return accept(spec, proc.stdout, board_text)


def run_all(specs, board_text: str, board=None, rules=()) -> list[Result]:
    return [run(spec, board_text, board=board, rules=rules) for spec in specs]


__all__ = ["accept", "quoted", "run", "run_all", "LensError"]
