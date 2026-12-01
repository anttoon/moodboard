"""Reviewers: an adversarial second opinion, behind a fixed output shape.

A profile counts. A reviewer argues. The two must be interchangeable — a
deterministic stub today, a local model tomorrow — so both hand back the same
`Verdict`: a state, findings in the engine's own shape, and a body in the
reviewer's own words.

The stub is deliberately narrow. It makes objections a rule *cannot* make, it
quotes the text it objects to, and every threshold is tuned against
`tests/fixtures/studio/green.mood` — a board considered good. If the stub starts
disliking good boards, that test fails and the threshold is wrong, not the board.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import moodfmt  # noqa: E402
import moodprofile  # noqa: E402

Finding = moodprofile.Finding
Rule = moodprofile.Rule


@dataclass
class Verdict:
    """What any reviewer returns. Findings use the profile engine's shape."""

    state: str  # "approved" | "changes_requested"
    findings: list[Finding] = field(default_factory=list)
    body: str = ""
    reviewer: str = ""

    @property
    def clean(self) -> bool:
        return not self.findings

    def to_dict(self) -> dict:
        return {
            "reviewer": self.reviewer,
            "state": self.state,
            "body": self.body,
            "findings": [
                {
                    "line": f.line,
                    "rule": f.rule,
                    "subject": f.subject,
                    "message": f.message,
                    "severity": f.severity,
                }
                for f in self.findings
            ],
        }


class Reviewer(Protocol):
    name: str

    def review(self, board: moodfmt.Board, rules: list[Rule], brief: str = "") -> Verdict: ...


# ---------------------------------------------------------------------------
# stub@1 — deterministic, no model, no network
# ---------------------------------------------------------------------------

TASTE_WORDS = ("premium", "modern", "clean", "timeless", "sleek", "elevated", "minimalist")

# A verb is what turns an intent into something that can happen. "Worth sending"
# is a test; "premium, warm, quiet" is a mood wearing an intent's clothes.
_VERB_HINTS = (
    "is", "are", "sends", "send", "fits", "fit", "prints", "holds", "opens", "closes",
    "sits", "runs", "keeps", "works", "passes", "survives", "reads", "looks", "feels",
    "gives", "takes", "carries", "reaches", "lasts",
)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower())


def _has_verb(text: str) -> bool:
    words = _words(text)
    if any(w.endswith("ing") and len(w) > 5 for w in words):
        return True
    return any(w in _VERB_HINTS for w in words)


class StubReviewer:
    """The objections a rule cannot express. Every one quotes the board."""

    name = "stub@1"

    def review(self, board: moodfmt.Board, rules: list[Rule], brief: str = "") -> Verdict:
        findings: list[Finding] = []
        findings += self._bar_unobservable(board)
        findings += self._brief_abstraction(board, rules)
        findings += self._refs_monoculture(board)
        findings += self._refs_redundant(board)
        findings += self._verdict_self(board)
        findings.sort(key=lambda f: (f.line, f.rule))
        state = "changes_requested" if findings else "approved"
        body = self._body(board, findings)
        return Verdict(state=state, findings=findings, body=body, reviewer=self.name)

    # 1 -------------------------------------------------------------------
    def _bar_unobservable(self, board: moodfmt.Board) -> list[Finding]:
        intent = board.brief.get("intent", "").strip()
        if not intent or _has_verb(intent):
            return []
        return [
            Finding(
                0,
                "bar.unobservable",
                "intent",
                f"the intent names no test anyone could fail: {intent!r} — say what happens, "
                "not how it should feel",
            )
        ]

    # 2 -------------------------------------------------------------------
    def _brief_abstraction(self, board: moodfmt.Board, rules: list[Rule]) -> list[Finding]:
        banned = {r.value.lower() for r in rules if r.section == "forbid" and r.what == "brief"}
        hits: list[Finding] = []
        for key, value in board.brief.items():
            for word in TASTE_WORDS:
                if word in banned:
                    continue
                match = re.search(rf"\b{word}\b", value, re.I)
                if not match:
                    continue
                # "anything that needs a manual to clean" is a verb, not a taste
                # word; the objection has to quote what is actually wrong.
                if re.search(r"\b(to|needs?|easy to|hard to)\s+$", value[: match.start()], re.I):
                    continue
                hits.append(
                    Finding(
                        0,
                        "brief.abstraction",
                        key,
                        f"the {key} leans on {word!r}, which every studio means differently: {value!r}",
                    )
                )
        return hits

    # 3 -------------------------------------------------------------------
    def _refs_monoculture(self, board: moodfmt.Board) -> list[Finding]:
        refs = board.refs
        if len(refs) < 3:
            return []
        human = [r for r in refs if r.by != "llm"]
        if len(human) > 0:
            return []
        return [
            Finding(
                refs[0].line,
                "refs.monoculture",
                refs[0].id,
                f"every one of the {len(refs)} refs is by=llm — a board the model made and then agreed with",
            )
        ]

    # 4 -------------------------------------------------------------------
    def _refs_redundant(self, board: moodfmt.Board, threshold: float = 0.8) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[str] = set()
        refs = [r for r in board.refs if len(_words(r.note)) >= 4]
        for i, a in enumerate(refs):
            for b in refs[i + 1 :]:
                wa, wb = set(_words(a.note)), set(_words(b.note))
                if not wa or not wb:
                    continue
                overlap = len(wa & wb) / len(wa | wb)
                if overlap >= threshold and b.id not in seen:
                    seen.add(b.id)
                    findings.append(
                        Finding(
                            b.line,
                            "refs.redundant",
                            b.id,
                            f"{b.id} says the same thing as {a.id} ({overlap:.0%} of the words are shared) "
                            "— a change that changes nothing",
                        )
                    )
        return findings

    # 5 -------------------------------------------------------------------
    def _verdict_self(self, board: moodfmt.Board) -> list[Finding]:
        """A round that claims progress but leaves no record of it.

        The board cannot show history, only what survived it. So the objection is
        narrow and answerable: if the spine says "rounds 3", something on the
        board has to say which refs arrived, or which test failed — otherwise the
        round count is a mood. Tag a ref `round` (or `failure`) and the objection
        goes away.
        """
        rounds = board.work.get("rounds", "")
        if not rounds or not rounds.strip().isdigit() or int(rounds) < 2:
            return []
        evidence = [r for r in board.refs if any(t.startswith(("round", "failure", "test")) for t in r.tags)]
        if evidence:
            return []
        return [
            Finding(
                0,
                "verdict.self",
                "rounds",
                f"the spine claims {rounds} rounds and no ref is tagged round/failure/test — "
                "a count of rounds with no record of what any of them changed",
            )
        ]

    # ---------------------------------------------------------------------
    def _body(self, board: moodfmt.Board, findings: list[Finding]) -> str:
        if not findings:
            return (
                f"Nothing to object to: the intent names something that can happen, "
                f"the brief does not lean on taste words, and the {len(board.refs)} refs are not one voice."
            )
        lines = [f"{len(findings)} objection(s) the profile cannot make:"]
        lines += [f"- {f.rule}: {f.message}" for f in findings]
        lines += ["", "These are advisory. The profile is the gate; this is the argument."]
        return "\n".join(lines)
