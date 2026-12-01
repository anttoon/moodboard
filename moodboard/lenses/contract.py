"""The lens contract: an opinion about a board, carrying its own evidence.

A profile rule is a fact: *this board has 12 refs and the rule says 8*. A lens is
an opinion: *these refs read as one stock photograph* or *this palette is 2021's*.
Opinions go stale when models and taste move, and they are wrong for some brands,
so they cannot live in the gate. They live here instead, in packs that the person
owning the board chooses, dates, and can drop.

What the contract guarantees, and why each clause exists:

``a lens never approves``   States are ``reported``, ``nothing`` or
                            ``unavailable``. There is no ``approved``, so a lens
                            that is broken, missing or silent can never be read as
                            consent. Silence looks like silence.
``a lens never gates``      Nothing here returns an exit code. The gate is the
                            profile; a lens that could block a merge would let
                            taste drift into policy.
``a finding quotes``        Every finding carries ``quote``, and the runner checks
                            that the quoted text appears in the board it was given.
                            A model that invents a criticism has to invent a quote,
                            and the check catches it before the finding is shown.
``a lens is dated``         ``id@version``, version as ``YYYY.MM`` or a number. New
                            slop is a new version of one lens, never a change to
                            the format, so boards from two years ago still read.
``unknown keys fail``       In the pack file and in the lens output, for the same
                            reason typos in a ``.mood`` file fail: silence is how
                            a typo becomes a rule nobody applies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

FORMAT = "moodlens/1"

ID_RE = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
VERSION_RE = re.compile(r"(?:[0-9]{4}\.[0-9]{2}|[0-9]{1,3})\Z")

# What the lens reads. Stated by the lens itself and printed by `list`, because
# "a model looked at it" and "a regex looked at it" deserve different trust.
METHODS = ("source", "render", "model", "human")

# Deliberately not "error". A lens cannot be an error; see "a lens never gates".
SEVERITIES = ("note", "warning")

STATES = ("reported", "nothing", "unavailable")

MAX_FINDINGS = 40
MAX_QUOTE = 400
MAX_MESSAGE = 600
MAX_BODY = 4000

PACK_KEYS = ("format", "id", "version", "method", "about", "claims", "run", "builtin", "timeout", "needs")
RESULT_KEYS = ("lens", "findings", "body")
FINDING_KEYS = ("rule", "subject", "message", "quote", "severity")


class LensError(Exception):
    """A pack or a lens output broke the contract. Always loud, never caught."""

    def __init__(self, where: str, message: str) -> None:
        super().__init__(f"{where}: {message}")
        self.where = where
        self.message = message


@dataclass(frozen=True)
class Spec:
    """One lens pack, validated. ``address`` is what a user types."""

    id: str
    version: str
    method: str
    about: str
    claims: tuple[str, ...] = ()
    run: tuple[str, ...] = ()
    builtin: str = ""
    timeout: float = 120.0
    needs: tuple[str, ...] = ()
    pack_dir: Path | None = None

    @property
    def address(self) -> str:
        return f"{self.id}@{self.version}"

    @property
    def runnable(self) -> bool:
        return bool(self.run) or bool(self.builtin)

    def card(self) -> dict:
        return {
            "lens": self.address,
            "method": self.method,
            "about": self.about,
            "claims": list(self.claims),
            "runnable": self.runnable,
            "needs": list(self.needs),
            "pack": str(self.pack_dir) if self.pack_dir else "",
        }


@dataclass(frozen=True)
class Finding:
    """One criticism, tied to the words it is about."""

    rule: str
    subject: str
    message: str
    quote: str
    severity: str = "warning"

    def to_dict(self) -> dict:
        return {
            "rule": self.rule,
            "subject": self.subject,
            "message": self.message,
            "quote": self.quote,
            "severity": self.severity,
        }


@dataclass
class Result:
    """What one lens said about one board. Never a verdict."""

    lens: str
    state: str
    findings: list[Finding] = field(default_factory=list)
    body: str = ""
    detail: str = ""
    muted: list[str] = field(default_factory=list)  # rule ids silenced by the profile

    @property
    def loud(self) -> bool:
        """True when the lens could not speak. Callers must surface this."""
        return self.state == "unavailable"

    def to_dict(self) -> dict:
        return {
            "lens": self.lens,
            "state": self.state,
            "detail": self.detail,
            "body": self.body,
            "muted": list(self.muted),
            "findings": [f.to_dict() for f in self.findings],
        }


def split_address(address: str) -> tuple[str, str]:
    """``tells@2026.11`` -> ``("tells", "2026.11")``, or raise."""
    text = (address or "").strip()
    if "@" not in text:
        raise LensError("address", f"{text!r} has no version — write it as id@version, e.g. tells@2026.11")
    ident, version = text.split("@", 1)
    if not ID_RE.match(ident):
        raise LensError("address", f"{ident!r} is not a lens id (lowercase, digits, hyphens, max 32)")
    if not VERSION_RE.match(version):
        raise LensError("address", f"{version!r} is not a version — write YYYY.MM or a number")
    return ident, version
