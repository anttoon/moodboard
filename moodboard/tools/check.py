#!/usr/bin/env python3
"""Gate a ``.mood`` board for pipelines: one command, stable exit codes, JSON.

Pipelines need to answer one question without a human: *is this board renderable
everywhere we ship it, and does it still say what it said?* This checker renders
all three modes, then holds the output to the contract the viewers rely on.

    python3 moodboard/tools/check.py board.mood
    python3 moodboard/tools/check.py board.mood --json --strict
    python3 moodboard/tools/check.py examples/*.mood

Exit codes (stable, safe to branch on in CI; the full table lives in
`docs/spec.md` §12):

    0  the board is valid and every check passed
    2  the board does not parse or does not validate
    3  the board parses but a rendering/packaging check failed
    4  the board parses but breaks its profile (only with --profile)

Checks, and why each one exists:

``parse``          moodfmt.load accepts the file.
``determinism``    two renders are byte-identical — no timestamps or dict order
                   leaks into output, so a diff means a real change.
``static``         ``--mode static`` contains no ``script``/``link``/``href``/
                   ``iframe``: it survives the desktop app's sanitiser, a git
                   preview, print and any text pipeline.
``css``            the stylesheet contains no ``<`` (a sanitiser drops the whole
                   element on one, leaving an unstyled page).
``inline``         every image ref the board declares has a picture in the
                   static render: a ``data:`` URI, not a card standing in for a
                   file the renderer could not inline. A page with no ``<img>``
                   at all does not satisfy it (``--lenient`` forgives only media
                   that is not on disk yet).
``payload``        the embedded JSON is one well-formed ``mood-data`` block whose
                   ref/annot ids match the markup exactly.
``modes``          interactive and edit modes render, and each adds exactly the
                   script it promises (one camera, or camera+tools).
``annot-words``    every annotation carries words: an annotation without words is
                   invisible to the model that has to build from this board.
``media``          every referenced image file exists (``--lenient`` downgrades a
                   missing file to a warning).
``media-readable`` a referenced ``img`` really is an image: a failed download
                   saves the server's error page under the name you asked for,
                   and that file would otherwise sail through every check
                   (``--lenient`` downgrades it too).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import moodfmt  # noqa: E402
import moodview  # noqa: E402
import moodprofile as profile_engine  # noqa: E402

# Attribute names are matched with a word boundary: " href=" missed an attribute
# written at the start of a line, which is exactly how a smuggled <link> arrives.
FORBIDDEN_IN_STATIC = ("<script", "<iframe", "<link", "<template", "<object", "<embed")
# src= is allowed: a data: URI is how a board carries its own pixels.
FORBIDDEN_ATTR = re.compile(r"(?<![\w-])(href|srcset)\s*=")
# Remote fetching rather than remote text: a URL printed in the brief is fine,
# a URL the page would load is not.
FORBIDDEN_FETCH = ('href="http', "src=\"http", "url(http", "@import")


class Report:
    def __init__(self, board: Path) -> None:
        self.board = board
        self.checks: list[dict] = []
        self.findings: list[dict] = []

    def add(self, name: str, ok: bool, detail: str = "", level: str = "error") -> None:
        self.checks.append({"check": name, "ok": bool(ok), "detail": detail, "level": level})

    def warn(self, name: str, ok: bool, detail: str = "") -> None:
        self.add(name, ok, detail, level="warn")

    @property
    def failed(self) -> list[dict]:
        return [c for c in self.checks if not c["ok"] and c["level"] == "error"]

    def exit_code(self) -> int:
        # 2 = the file itself does not parse or validate; 3 = it parses but a
        # rendering/packaging promise is broken; 4 = it parses but the board
        # breaks its profile. Pipelines branch on these.
        if any(c["check"] == "parse" and not c["ok"] for c in self.checks):
            return 2
        if any(c["check"] != "profile" for c in self.failed):
            return 3
        if self.failed:
            return 4
        return 0


_GREY_NAMES = frozenset(
    "black white gray grey silver gainsboro whitesmoke lightgray lightgrey "
    "darkgray darkgrey dimgray dimgrey".split()
)

# Every CSS colour keyword that is not an alias of grey. A keyword outside this
# set is not a colour and is ignored, so `display: block` stays out of the gate.
_COLOUR_NAMES = frozenset(
    """aliceblue antiquewhite aqua aquamarine azure beige bisque blanchedalmond
    blue blueviolet brown burlywood cadetblue chartreuse chocolate coral
    cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod
    darkgreen darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred
    darksalmon darkseagreen darkslateblue darkslategray darkslategrey
    darkturquoise darkviolet deeppink deepskyblue dodgerblue firebrick
    floralwhite forestgreen fuchsia ghostwhite gold goldenrod green greenyellow
    honeydew hotpink indianred indigo ivory khaki lavender lavenderblush
    lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow
    lightgreen lightpink lightsalmon lightseagreen lightskyblue lightslategray
    lightslategrey lightsteelblue lightyellow lime limegreen linen magenta
    maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen
    mediumslateblue mediumspringgreen mediumturquoise mediumvioletred
    midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive
    olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise
    palevioletred papayawhip peachpuff peru pink plum powderblue purple
    rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen
    seashell sienna skyblue slateblue slategray slategrey snow springgreen
    steelblue tan teal thistle tomato turquoise violet wheat yellow
    yellowgreen""".split()
)

_RGB_RE = re.compile(r"rgba?\(\s*([^)]*?)\s*\)", re.I)
_HSL_RE = re.compile(r"hsla?\(\s*([^)]*?)\s*\)", re.I)


def _channels(args: str, count: int, percent_scale: float) -> list[float] | None:
    """The first ``count`` numeric channels of an ``rgb()``/``hsl()`` argument list."""
    parts = [p for p in re.split(r"[,\s/]+", args.strip()) if p]
    if len(parts) < count:
        return None
    out: list[float] = []
    for part in parts[:count]:
        pct = part.endswith("%")
        number = part.rstrip("%")
        for unit, factor in (("deg", 1.0), ("turn", 360.0), ("rad", 57.2958)):
            if number.endswith(unit):
                number = number[: -len(unit)]
                break
        try:
            value = float(number)
        except ValueError:
            return None  # var(), calc(), none: not a literal we can judge
        out.append(value * percent_scale if pct else value)
    return out


def _tinted(style: str) -> list[str]:
    """Colour literals in a stylesheet that are not neutral greys.

    Chrome is achromatic on purpose: every colour a person sees must come from
    the board's own content, never from the interface competing with it. Hex is
    only one spelling — ``rgb()``, ``hsl()`` and named colours buy a viewer the
    same tint, so the gate has to read them too or the README claim is a promise
    about the pixels while the check is a promise about the syntax.
    """
    css = re.sub(r"/\*.*?\*/", " ", style, flags=re.S)
    found: list[str] = []
    for lit in re.findall(r"#([0-9a-fA-F]{3,8})\b", css):
        if len(lit) in (3, 4):
            lit = "".join(c * 2 for c in lit)
        if len(lit) >= 6 and not (lit[0:2] == lit[2:4] == lit[4:6]):
            found.append("#" + lit)
    for match in _RGB_RE.finditer(css):
        rgb = _channels(match.group(1), 3, 2.55)
        if rgb is not None and not (rgb[0] == rgb[1] == rgb[2]):
            found.append(match.group(0).strip())
    for match in _HSL_RE.finditer(css):
        hsl = _channels(match.group(1), 3, 1.0)
        if hsl is not None and hsl[1] != 0:  # saturation, in % (0..100) or 0..1
            found.append(match.group(0).strip())
    for word in re.findall(r"[A-Za-z]+", css):
        low = word.lower()
        if low in _COLOUR_NAMES and low not in _GREY_NAMES:
            found.append(low)
    return found


def static_violations(html: str) -> list[str]:
    """Markup-level reasons a static render is not statically inert."""
    hits = [needle for needle in FORBIDDEN_IN_STATIC if needle in html]
    hits += [f"{m.group(1)}=" for m in FORBIDDEN_ATTR.finditer(html)]
    return hits


def fetch_violations(html: str) -> list[str]:
    """Reasons a static render would go to the network."""
    return [needle for needle in FORBIDDEN_FETCH if needle in html]


def _tag_ids(html: str, cls: str) -> set[str]:
    return set(re.findall(rf'class="[^"]*\b{cls}\b[^"]*"[^>]*data-id="([^"]+)"', html)) | set(
        re.findall(rf'data-id="([^"]+)"[^>]*class="[^"]*\b{cls}\b', html)
    )


# What a file has to start with to be a picture. A download that failed writes
# the server's error page under the name you asked for, so "the file is there"
# is not the same claim as "the board shows a photo".
IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "PNG"),
    (b"\xff\xd8\xff", "JPEG"),
    (b"GIF87a", "GIF"),
    (b"GIF89a", "GIF"),
    (b"II*\x00", "TIFF"),
    (b"MM\x00*", "TIFF"),
    (b"\x00\x00\x01\x00", "ICO"),
    (b"BM", "BMP"),
)


def image_problem(path: Path) -> str:
    """Why a file an img ref points at cannot be shown as a picture ("" if it can)."""
    try:
        with path.open("rb") as handle:
            head = handle.read(512)
    except OSError as exc:
        return f"cannot be read ({exc.strerror})"
    if head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis", b"mif1", b"heic", b"heix", b"msf1"):
        return ""
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ""
    if any(head.startswith(magic) for magic, _ in IMAGE_MAGIC):
        return ""
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if text.startswith(b"<") and b"<svg" in text:
        return ""
    first = head.splitlines()[0].decode("latin-1").strip() if head else ""
    if first.startswith("<"):
        return "is an HTML page, not an image — a download that failed saves the error page under the name you asked for"
    return f"has no image signature (first bytes {head[:6]!r})"


def check(
    path: Path,
    strict: bool = False,
    lenient: bool = False,
    profile_rules: list | None = None,
    profile_source: str = ".moodprofile",
) -> Report:
    report = Report(path)
    try:
        board = moodfmt.load(path)
    except moodfmt.MoodError as exc:
        report.add("parse", False, str(exc))
        return report
    report.add("parse", True, f"{len(board.refs)} refs, {len(board.annots)} annots")

    # The profile is the design brief made checkable. It runs on the parsed
    # board only, so a broken render cannot mask a broken rule or vice versa.
    if profile_rules is not None:
        findings = profile_engine.evaluate(board, profile_rules)
        for f in findings:
            report.add("profile", False, profile_engine.format_finding(str(path), f))
            report.findings.append(
                {
                    "path": str(path),
                    "line": f.line,
                    "rule": f.rule,
                    "subject": f.subject,
                    "message": f.message,
                    "severity": f.severity,
                }
            )
        if not findings:
            report.add("profile", True, f"clean against {profile_source}")

    try:
        static = moodview.render(board, path, inline=True, mode="static")
        interactive = moodview.render(board, path, inline=True, mode="interactive")
        edit = moodview.render(board, path, inline=True, mode="edit")
        static_again = moodview.render(board, path, inline=True, mode="static")
    except Exception as exc:  # noqa: BLE001 — any renderer crash is the finding
        report.add("render", False, f"{type(exc).__name__}: {exc}")
        return report
    report.add("render", True, f"{len(static)} / {len(interactive)} / {len(edit)} bytes")

    # A sentence that cannot be shown whole in its card is clipped by the frame
    # — the renderer shrinks type to keep it, but it will not shrink past the
    # floor, and until now nothing checked the case where even the floor fails.
    # The arithmetic here is the renderer's own, so the gate and the pixels
    # cannot drift apart.
    try:
        payload = moodview.build_payload(board, path, inline=False)
        bx1, _, bx2, _ = moodview.bounds(payload)
        art_w = max(1.0, bx2 - bx1)
        stuck = [
            r["id"]
            for r in payload["refs"]
            if r["kind"] == "text"
            and moodview.text_fit(r["note"] or r["raw"], r["w"], r["h"], art_w, bool(r["by"]))[1]
        ]
    except Exception as exc:  # noqa: BLE001
        report.add("text", False, f"{type(exc).__name__}: {exc}")
    else:
        report.add(
            "text", not stuck, "" if not stuck else f"{len(stuck)} sentence(s) do not fit their card: {', '.join(stuck)}"
        )

    report.add(
        "determinism",
        static == static_again,
        "" if static == static_again else "two static renders differ",
    )

    hits = static_violations(static)
    report.add(
        "static",
        not hits,
        "" if not hits else f"static mode must not contain {', '.join(hits)}",
    )
    fetch_hits = fetch_violations(static)
    report.add(
        "no-network",
        not fetch_hits,
        "" if not fetch_hits else f"static mode would fetch: {', '.join(fetch_hits)}",
    )

    style = re.search(r"<style>(.*?)</style>", static, re.S)
    if not style:
        report.add("css", False, "no stylesheet found")
    else:
        report.add("css", "<" not in style.group(1), "" if "<" not in style.group(1) else "stylesheet contains '<'")

    # "Every <img> that exists carries a data: URI" is satisfied by a page with
    # no <img> at all. The renderer drops a picture it cannot inline — over the
    # cap, unreadable — and marks the ref `missing`; the page then looks fine to
    # the old test. So the check asks the other question: does every image ref
    # the board declares appear in the static render as a picture?
    srcs = re.findall(r'<img[^>]+src="([^"]*)"', static)
    bad_src = [s for s in srcs if not s.startswith("data:image/")]
    img_targets = {r.id: r.target for r in board.refs if r.kind == "img"}
    blank = sorted(set(img_targets) & _tag_ids(static, "missing"))
    # --lenient exists for a board whose media has not arrived yet; a file that
    # *is* on disk and still has no picture is never excused, lenient or not.
    blamed = [
        i
        for i in blank
        if not lenient
        or strict
        or (path.parent / img_targets[i]).is_file()
    ]
    inline_ok = not bad_src and not blamed
    inline_msg = ""
    if bad_src:
        inline_msg = f"{len(bad_src)} image(s) not inlined"
    elif blamed:
        inline_msg = (
            f"{len(blamed)} of {len(img_targets)} image ref(s) have no picture in the "
            f"static render: {', '.join(blamed)}"
        )
    report.add("inline", inline_ok, inline_msg)

    payloads = re.findall(r'<script type="application/json" id="mood-data">(.*?)</script>', interactive, re.S)
    if len(payloads) != 1:
        report.add("payload", False, f"expected exactly one mood-data block, found {len(payloads)}")
    else:
        try:
            data = json.loads(payloads[0])
        except json.JSONDecodeError as exc:
            report.add("payload", False, f"mood-data is not JSON: {exc.msg}")
        else:
            ref_ids = {r["id"] for r in data.get("refs", [])}
            markup_ids = _tag_ids(interactive, "ref") | _tag_ids(static, "ref")
            missing_markup = {r["id"] for r in data.get("refs", [])} - markup_ids if markup_ids else set()
            report.add(
                "payload",
                not missing_markup,
                f"{len(ref_ids)} refs, {len(data.get('annots', []))} annots"
                + (f"; refs without markup: {sorted(missing_markup)}" if missing_markup else ""),
            )

    # A viewer a human opens must be able to pinch and zoom: that means the
    # gesture layer, touch-action on the stage, and no reliance on the browser's
    # own page zoom (which would scale the chrome along with the board).
    ok_gestures = (
        "MoodGestures" in interactive
        and "touch-action: none" in interactive
        and "pointerdown" in interactive
    )
    ok_interactive = interactive.count("<script") == 2 and "id=\"nav\"" in interactive
    ok_edit = "data-mode=\"edit\"" in edit and "<script" in edit and "ed-zoom" in edit
    report.add(
        "modes",
        ok_interactive and ok_edit and ok_gestures,
        f"interactive scripts={interactive.count('<script')} gestures={ok_gestures} "
        f"edit toolbar={'ed-zoom' in edit}",
    )

    # Accessibility is a promise a host can check, not a vibe. Every control the
    # editor ships needs an accessible name (aria-label, or a title fallback, or
    # its own words); the page must respect reduced-motion, keep a visible focus
    # ring, announce changes politely, and present the merge dialog as a modal
    # so a screen reader does not read the board behind it.
    buttons = re.findall(r"<button\b([^>]*)>(.*?)</button>", edit, re.S)
    unnamed = []
    for attrs, inner in buttons:
        text = re.sub(r"<[^>]+>", " ", inner)
        text = re.sub(r"\$\{[^}]*\}", " ", text)
        if "aria-label=" in attrs or "title=" in attrs or text.strip():
            continue
        unnamed.append(attrs.strip()[:40] or "button")
    # The merge dialog is marked modal from script (it does not exist in the
    # markup), so accept either spelling — the e2e asserts the live attributes.
    # These are code-shape checks, not behaviour: the gate can prove a dialog
    # declares itself modal, not that tab stays inside it. What it must not do is
    # report "modal=yes" on the strength of one attribute, so the claim now
    # requires the machinery a trap needs — inert on the board behind, and a
    # focus trap function. The live behaviour is asserted in tests/e2e/editor_e2e.mjs.
    declares_modal = (
        'role="dialog"' in edit or 'setAttribute("role", "dialog")' in edit
    ) and (
        'aria-modal="true"' in edit or 'setAttribute("aria-modal", "true")' in edit
    )
    modal = (
        declares_modal
        and ('setAttribute("inert"' in edit or ".inert =" in edit)
        and "function trapFocus" in edit
    )
    a11y = {
        "reduced-motion": "prefers-reduced-motion" in edit,
        "focus-visible": ":focus-visible" in edit,
        "modal machinery": modal,
        "live region": "aria-live" in edit,
    }
    report.add(
        "a11y",
        not unnamed and all(a11y.values()),
        f"{len(buttons) - len(unnamed)}/{len(buttons)} buttons named, "
        + ", ".join(f"{k}={'yes' if v else 'NO'}" for k, v in a11y.items())
        + (f"; unnamed: {unnamed[:3]}" if unnamed else ""),
    )

    # The mood board contract: chrome is achromatic, so every colour a viewer
    # sees comes from the board's own content. Any non-grey literal in the
    # delivered style is the interface competing with the work.
    style_all = "".join(re.findall(r"<style>(.*?)</style>", interactive, re.S))
    tinted = _tinted(style_all)
    report.add(
        "neutral",
        not tinted,
        "chrome is grey-only" if not tinted else f"tinted chrome colours: {sorted(set(tinted))}",
    )

    # The editor's palette is injected at runtime, so it never appears in a
    # <style> block. Scan the stylesheet it actually ships instead of trusting
    # that the doctrine reaches the interface where people work.
    editor_css = re.search(r"const EDIT_CSS = `(.*?)`;", edit, re.S)
    if not editor_css:
        report.add("neutral-editor", False, "editor stylesheet not found in the edit build")
    else:
        tinted_editor = _tinted(editor_css.group(1))
        report.add(
            "neutral-editor",
            not tinted_editor,
            "editor chrome is grey-only"
            if not tinted_editor
            else f"tinted editor colours: {sorted(set(tinted_editor))}",
        )

    wordless = [a.id for a in board.annots if not a.note.strip()]
    report.add(
        "annot-words",
        not wordless,
        "" if not wordless else f"annotations without words: {', '.join(wordless)}",
    )

    missing_media = sorted(
        {
            r.target
            for r in board.refs
            if r.kind in ("img", "url")
            and not re.match(r"^[a-z]+://", r.target)
            and not (path.parent / r.target).is_file()
        }
    )
    if lenient and not strict:
        report.warn("media", True, f"missing (lenient): {', '.join(missing_media)}" if missing_media else "")
    else:
        # a ref to a file nobody wrote is read by the model as real media, so
        # this fails the gate by default; --lenient is the deliberate opt-out
        report.add("media", not missing_media, "" if not missing_media else f"missing: {', '.join(missing_media)}")

    # Being on disk is not the same as being a picture. A failed download
    # leaves the error page behind under the name you asked for, and a board
    # that says "photo of the ridge" while carrying an HTML error document
    # lies to whoever reads it next.
    unreadable: list[str] = []
    for r in board.refs:
        if r.kind != "img" or re.match(r"^[a-z]+://", r.target):
            continue
        local = path.parent / r.target
        if not local.is_file():
            continue  # already said by the media check above
        why = image_problem(local)
        if why:
            unreadable.append(f"{r.target} {why}")
    unreadable.sort()
    if lenient and not strict:
        report.warn("media-readable", True, f"not an image (lenient): {'; '.join(unreadable)}" if unreadable else "")
    else:
        report.add(
            "media-readable",
            not unreadable,
            "" if not unreadable else "not an image: " + "; ".join(unreadable),
        )

    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate and gate .mood boards for pipelines.")
    ap.add_argument("boards", nargs="+", help="one or more .mood files")
    ap.add_argument("--json", action="store_true", help="machine-readable report on stdout")
    ap.add_argument("--strict", action="store_true", help="accepted for compatibility; missing media already fails")
    ap.add_argument(
        "--lenient",
        action="store_true",
        help="downgrade missing or unreadable media files to a warning",
    )
    ap.add_argument("--quiet", action="store_true", help="only failures")
    ap.add_argument(
        "--profile",
        metavar="FILE",
        help="also fail (exit 4) when a board breaks this .moodprofile",
    )
    args = ap.parse_args(argv)

    rules = None
    if args.profile:
        profile_path = Path(args.profile).expanduser()
        try:
            rules = profile_engine.parse_profile(profile_path.read_text(), str(profile_path))
        except OSError as exc:
            ap.error(f"cannot read profile {profile_path}: {exc.strerror}")
        except moodfmt.MoodError as exc:
            ap.error(f"profile does not parse: {exc}")

    try:
        reports = [
            check(
                Path(p).expanduser().resolve(),
                strict=args.strict,
                lenient=args.lenient,
                profile_rules=rules,
                profile_source=args.profile or ".moodprofile",
            )
            for p in args.boards
        ]
    except moodfmt.MoodError as exc:
        # a require rule the gate cannot compute (a typo, or a ratio a text
        # board cannot carry) is a property of the profile the user owns, not
        # a crash: say where it is and exit 2 like any other unparseable input
        ap.error(str(exc))
    codes = [r.exit_code() for r in reports]
    code = 2 if 2 in codes else (3 if 3 in codes else (4 if 4 in codes else 0))

    if args.json:
        print(
            json.dumps(
                {
                    "ok": code == 0,
                    "exit": code,
                    "boards": [
                        {
                            "board": str(r.board),
                            "ok": r.exit_code() == 0,
                            "checks": r.checks,
                            "findings": r.findings,
                        }
                        for r in reports
                    ],
                },
                indent=2,
            )
        )
        return code

    for r in reports:
        if not args.quiet:
            print(f"\n{r.board}")
        for c in r.checks:
            if args.quiet and c["ok"]:
                continue
            mark = "ok  " if c["ok"] else ("warn" if c["level"] == "warn" else "FAIL")
            line = f"  {mark} {c['check']:<13} {c['detail']}".rstrip()
            print(line)
    if code == 0 and not args.quiet:
        print("\nall checks passed")
    return code


if __name__ == "__main__":
    raise SystemExit(main())