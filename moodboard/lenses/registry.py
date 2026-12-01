"""Finding lens packs on disk, and refusing the ones that are malformed.

A pack is a directory holding ``lens.json`` and, if it can run, whatever the
``run`` command points at. Nothing is installed globally and nothing is fetched:
the person reviewing chooses the packs by naming the directories, so "which
opinions shaped this review" is answerable from the command line.

Resolution order, later wins only for the same address across *different* files,
which is an error rather than a surprise:

    1. the built-in ``stub@1``
    2. every pack directory under ``$MOODLENS_PATH``
    3. directories named on the command line

A malformed pack is a hard error even if the user did not ask for it by name. A
lens that silently fails to load is a review that silently got narrower.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .contract import (
    FORMAT,
    ID_RE,
    METHODS,
    PACK_KEYS,
    VERSION_RE,
    LensError,
    Spec,
)

PACK_FILE = "lens.json"

ENV_PATH = "MOODLENS_PATH"

BUILTIN_STUB = Spec(
    id="stub",
    version="1",
    method="source",
    about="The reviewer shipped with the standard: a handful of heuristics about boards that say less than they look.",
    claims=(
        "reads the board text only",
        "objects with a quote from the board, or not at all",
    ),
    builtin="stub",
    pack_dir=None,
)


def _where(path: Path) -> str:
    return str(path)


def load_pack(pack_dir: Path) -> Spec:
    """Read one ``lens.json`` and validate it. Unknown keys raise."""
    pack_dir = Path(pack_dir)
    if pack_dir.is_file() and pack_dir.name == PACK_FILE:
        pack_dir = pack_dir.parent
    spec_path = pack_dir / PACK_FILE
    where = _where(spec_path)
    if not spec_path.is_file():
        raise LensError(where, f"no {PACK_FILE} in {pack_dir}")
    try:
        raw = json.loads(spec_path.read_text())
    except json.JSONDecodeError as exc:
        raise LensError(where, f"not JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise LensError(where, "expected a JSON object")

    unknown = sorted(set(raw) - set(PACK_KEYS))
    if unknown:
        raise LensError(where, f"unknown key(s) {', '.join(unknown)} — allowed: {', '.join(PACK_KEYS)}")

    fmt = raw.get("format")
    if fmt != FORMAT:
        raise LensError(where, f"format must be {FORMAT!r}, got {fmt!r}")

    ident = raw.get("id")
    if not isinstance(ident, str) or not ID_RE.match(ident):
        raise LensError(where, f"id {ident!r} must be lowercase letters, digits and hyphens, max 32")

    version = raw.get("version")
    version = str(version) if version is not None else ""
    if not VERSION_RE.match(version):
        raise LensError(where, f"version {version!r} must be YYYY.MM or a number")

    method = raw.get("method")
    if method not in METHODS:
        raise LensError(where, f"method {method!r} must be one of {', '.join(METHODS)}")

    about = raw.get("about")
    if not isinstance(about, str) or not about.strip():
        raise LensError(where, "about must say in one line what this lens looks at")

    claims = raw.get("claims", [])
    if not isinstance(claims, list) or not all(isinstance(c, str) and c.strip() for c in claims):
        raise LensError(where, "claims must be a list of non-empty strings")

    run = raw.get("run", [])
    if not isinstance(run, list) or not all(isinstance(a, str) for a in run):
        raise LensError(where, "run must be a list of strings, e.g. [\"python3\", \"lens.py\"]")
    if run and not run[0]:
        raise LensError(where, "run[0] is empty — name the program to execute")

    builtin = raw.get("builtin", "")
    if not isinstance(builtin, str):
        raise LensError(where, "builtin must be a string")
    if run and builtin:
        raise LensError(where, "a pack has either run or builtin, not both")

    timeout = raw.get("timeout", 120.0)
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 1 <= timeout <= 3600:
        raise LensError(where, "timeout must be a number of seconds between 1 and 3600")

    needs = raw.get("needs", [])
    if not isinstance(needs, list) or not all(isinstance(n, str) and n.strip() for n in needs):
        raise LensError(where, "needs must be a list of environment variable names the lens requires")

    return Spec(
        id=ident,
        version=version,
        method=method,
        about=about.strip(),
        claims=tuple(c.strip() for c in claims),
        run=tuple(run),
        builtin=builtin,
        timeout=float(timeout),
        needs=tuple(needs),
        pack_dir=pack_dir.resolve(),
    )


def _pack_dirs(root: Path) -> list[Path]:
    """A directory of packs, or one pack."""
    root = Path(root)
    if (root / PACK_FILE).is_file():
        return [root]
    if not root.is_dir():
        raise LensError(str(root), "not a directory and not a lens.json")
    found = sorted(p for p in root.iterdir() if (p / PACK_FILE).is_file())
    if not found:
        raise LensError(str(root), f"no */{PACK_FILE} underneath — a lens directory holds one pack per subdirectory")
    return found


def search_paths(explicit: list[str] | None = None) -> list[Path]:
    """``$MOODLENS_PATH`` then the command line, in that order."""
    roots: list[Path] = []
    env = os.environ.get(ENV_PATH, "")
    for part in env.split(os.pathsep):
        if part.strip():
            roots.append(Path(part).expanduser())
    for part in explicit or []:
        roots.append(Path(part).expanduser())
    return roots


def discover(explicit: list[str] | None = None) -> dict[str, Spec]:
    """Every pack the current invocation can see, keyed by ``id@version``."""
    found: dict[str, Spec] = {BUILTIN_STUB.address: BUILTIN_STUB}
    origin: dict[str, Path] = {BUILTIN_STUB.address: Path("<built-in>")}
    for root in search_paths(explicit):
        for pack_dir in _pack_dirs(root):
            spec = load_pack(pack_dir)
            other = origin.get(spec.address)
            if other is not None and other != spec.pack_dir:
                raise LensError(
                    spec.address,
                    f"declared twice: {other} and {spec.pack_dir} — two packs cannot share a version",
                )
            found[spec.address] = spec
            origin[spec.address] = spec.pack_dir or Path("")
    return found


def resolve(address: str, explicit: list[str] | None = None) -> Spec:
    """Look one lens up by address, failing with the list of what is there."""
    text = (address or "").strip()
    if "@" not in text:
        # Convenience without ambiguity: "stub" means the only stub there is, and
        # an unversioned name resolves only when exactly one version exists.
        matches = [s for a, s in discover(explicit).items() if a.split("@", 1)[0] == text]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise LensError("address", f"no lens called {text!r} — try one of: {', '.join(sorted(discover(explicit)))}")
        raise LensError("address", f"{text!r} is installed at {', '.join(sorted(s.address for s in matches))} — say which")
    from .contract import split_address

    ident, version = split_address(text)
    key = f"{ident}@{version}"
    found = discover(explicit)
    if key not in found:
        raise LensError("address", f"{key} is not installed — try one of: {', '.join(sorted(found))}")
    return found[key]
