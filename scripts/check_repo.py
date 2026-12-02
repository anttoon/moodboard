#!/usr/bin/env python3
"""Check the published tree for things a stranger should not receive.

The publisher decides what *arrives*; this decides what must not be here. It is
the half a reader can run, because it needs nothing but the clone:

    python3 scripts/check_repo.py            # 0 clean, 1 findings

What it refuses, and why each one is a real failure rather than tidiness:

  * a tracked file that is build litter (``__pycache__``, ``*.pyc``, ``.DS_Store``,
    ``node_modules/``) — it is not part of the artefact and it changes with the
    machine that ran the tools;
  * an absolute home path (a leading slash, then ``Users`` or ``home``, then a
    user name) inside a tracked text file — a reader cannot reproduce a path that
    only exists on the author's machine, and it tells them who the author is;
  * something that looks like a credential — a private key header, an
    ``sk-``-shaped key, or a long ``api_key=``/``token=`` assignment. The scan
    requires a key's *shape*; a bare ``sk-`` inside CSS (``-webkit-mask-image``)
    is not a finding, and the pattern is here so that mistake is not repeated;
  * an empty file that is not a deliberate placeholder (``__init__.py``,
    ``.gitkeep``) — usually a half-finished publish;
  * a tracked file that is not in ``MANIFEST.sha256``, or whose hash differs from
    it — the mirror is a projection of the source repository, and this is the one
    check that can prove it from the clone alone. A hand-edit after the publish,
    or a file the publisher never wrote, shows up here as a named line.

Exit code is the only claim: 0 means the tree passed, 1 means it did not, and
every finding prints its path and the rule it broke.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_FILE = "MANIFEST.sha256"

# Files the publisher does not write and the reader should still get: the repo's
# own housekeeping, and the pages the demo generates into the mirror. Everything
# else must be claimed by the manifest, or it is a file nobody can account for.
AMBIENT = {".gitignore", "LICENSE", MANIFEST_FILE}
GENERATED = {"docs/index.html"}
GENERATED_PREFIXES = (".github/",)


def is_generated(name: str) -> bool:
    """The pages the demo writes into the mirror — `publish_moodboard.is_generated`."""
    return name in GENERATED or (name.startswith("docs/review/") and name.endswith(".html"))


def is_accounted(name: str) -> bool:
    """Tracked, but not written by the publisher, and the reader still needs it."""
    return name in AMBIENT or name.startswith(GENERATED_PREFIXES) or is_generated(name)

LITTER_PARTS = {"__pycache__", "node_modules", ".DS_Store", ".ipynb_checkpoints"}
LITTER_SUFFIXES = {".pyc", ".pyo", ".orig", ".rej", ".swp"}
ALLOWED_EMPTY = {"__init__.py", ".gitkeep", ".nojekyll", "py.typed"}

HOME_PATH_RE = re.compile(
    r"(?<![\w.])/(?:Users|home)/[A-Za-z0-9._-]+(?![A-Za-z0-9._-])"
)
PRIVATE_KEY_RE = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")
SK_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")
# The shapes other vendors' keys take. `sk-` alone left an AWS access key id or
# a GitHub token in a page that this command called clean.
KEY_SHAPES_RE = re.compile(
    r"\b(?:AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|AIza[0-9A-Za-z_-]{30,})\b"
)
ASSIGNED_SECRET_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|secret|token|password)\s*[=:]\s*['\"]?[A-Za-z0-9/+_-]{24,}"
)
MAX_BYTES = 2_000_000


def tracked() -> list[str]:
    done = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    )
    return [name for name in done.stdout.decode().split("\0") if name]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in {"-h", "--help"}:
        print((__doc__ or "").strip())
        return 0
    files = tracked()
    if not files:
        print("error: no tracked files — is this a git checkout?", file=sys.stderr)
        return 2

    findings: list[str] = []
    for name in files:
        path = ROOT / name
        parts = set(Path(name).parts)
        if parts & LITTER_PARTS or Path(name).suffix in LITTER_SUFFIXES:
            findings.append(f"{name}: tracked build litter")
            continue
        if not path.is_file():
            findings.append(f"{name}: tracked but missing from the tree")
            continue
        size = path.stat().st_size
        if size > MAX_BYTES:
            findings.append(f"{name}: {size} bytes — too large to be part of the format")
            continue
        raw = path.read_bytes()
        if b"\x00" in raw[:8192]:
            # Binary, by the only test that does not need a suffix: text does not
            # carry NULs, and a suffix list always has a hole (`tests/e2e/*.mjs`
            # and the extensionless fixtures were in it, so home paths and keys in
            # them passed "nothing that must not be published").
            continue
        text = raw.decode("utf-8", errors="replace")
        if not text.strip() and path.name not in ALLOWED_EMPTY:
            findings.append(f"{name}: empty file")
        for match in HOME_PATH_RE.finditer(text):
            findings.append(f"{name}: absolute home path {match.group(0)!r}")
        if PRIVATE_KEY_RE.search(text):
            findings.append(f"{name}: looks like a private key")
        if SK_KEY_RE.search(text):
            findings.append(f"{name}: looks like an sk- API key")
        if KEY_SHAPES_RE.search(text):
            findings.append(f"{name}: looks like an API key")
        if ASSIGNED_SECRET_RE.search(text):
            findings.append(f"{name}: looks like an assigned secret")

    if findings:
        for line in findings:
            print(f"  FAIL  {line}")
        print(f"\n{len(findings)} finding(s) in {len(files)} tracked file(s).", file=sys.stderr)
        return 1

    manifest_path = ROOT / MANIFEST_FILE
    if manifest_path.is_file():
        claimed: dict[str, str] = {}
        for line in manifest_path.read_text().splitlines():
            if not line.strip():
                continue
            digest, _, name = line.partition("  ")
            claimed[name.strip()] = digest.strip()
        for name, digest in sorted(claimed.items()):
            path = ROOT / name
            if not path.is_file():
                findings.append(f"{name}: in {MANIFEST_FILE} but missing from the tree")
                continue
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual != digest:
                findings.append(f"{name}: hash differs from {MANIFEST_FILE} (edited after publish)")
        for name in files:
            if name in claimed or is_accounted(name):
                continue
            findings.append(f"{name}: tracked but not claimed by {MANIFEST_FILE}")
        if findings:
            for line in findings:
                print(f"  FAIL  {line}")
            print(f"\n{len(findings)} finding(s) against {MANIFEST_FILE}.", file=sys.stderr)
            return 1
        print(f"{len(files)} tracked files, nothing that must not be published.")
        print(f"{len(claimed)} of them match {MANIFEST_FILE}: this tree is what the publisher wrote.")
        return 0

    print(f"{len(files)} tracked files, nothing that must not be published.")
    print(f"(no {MANIFEST_FILE} in this tree — the projection cannot be checked here.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
