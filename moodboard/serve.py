#!/usr/bin/env python3
"""Serve one ``.mood`` board with the editor attached, and write edits back.

This is the *host bridge*: the only process that owns the board file. The page
rendered by :mod:`moodview` in ``edit`` mode posts a JSON model here, and this
module turns it into ``.mood`` text through :func:`moodfmt.from_dict` +
:func:`moodfmt.serialize`. That keeps the format with exactly one writer, so a
board edited in the browser and one edited by an agent or a pipeline converge on
identical bytes.

Loopback only, no dependencies:

    python3 moodboard/serve.py moodboard/examples/home-automation.mood
    python3 moodboard/serve.py board.mood --port 0 --open

Endpoints (JSON in, JSON out):

    GET  /            the board, edit mode, rendered fresh from disk
    GET  /board.mood  the current file as text
    GET  /stat        {"hash": …, "mtime": …, "size": …}  (change detection)
    POST /save        {"model": …, "base": <hash at load>} -> validates, backs up, writes
    POST /serialize   {"model": …} -> {"text": …}  (export/download, no write)
    POST /upload      {"name": …, "b64": …} -> {"path": "media/…", "src": …}

Every write is validated before it lands: an invalid model never overwrites a
good file, and the previous file is kept as ``<name>.mood.bak``.

Two writers share a board — a human in this editor and an agent editing the
file — so a save is conditional. The page sends the hash it loaded; if the file
on disk has moved on, the write is refused with ``409`` and the page asks before
overwriting. Losing the other author's note to a stale ⌘S is the one failure a
shared board cannot afford.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import errno
import hashlib
import json
import mimetypes
import os
import re
import struct
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import moodfmt  # noqa: E402
import moodmerge  # noqa: E402
import moodview  # noqa: E402

MAX_BODY = 24 * 1024 * 1024  # a screenshot-heavy board still fits
MAX_UPLOAD = 12 * 1024 * 1024
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def digest(data: bytes) -> str:
    """Content hash used for optimistic concurrency between the two authors."""
    return hashlib.sha256(data).hexdigest()[:16]


_WRITE_REASONS = {
    errno.EACCES: "permission denied",
    errno.EPERM: "permission denied",
    errno.EROFS: "the folder is read-only",
    errno.ENOSPC: "the disk is full",
    errno.EDQUOT: "the disk quota is full",
    errno.ENOENT: "the folder it lives in no longer exists",
    errno.ENOTDIR: "the folder it lives in is not a folder",
}


def _write_failure(exc: OSError) -> str:
    """One honest sentence for a write that did not commit.

    ``str(exc)`` names the absolute temp path, which tells a person nothing they
    can act on and leaks where the board lives; the errno does.
    """
    reason = _WRITE_REASONS.get(exc.errno, "the write failed") if exc.errno else "the write failed"
    return f"the board could not be written: {reason} — nothing was changed"


def _canonical_text(board: moodfmt.Board) -> str:
    """Serialise a board, then prove the text parses back to the same board.

    Every safety claim this server makes rests on this one check. ``from_dict``
    validates the *payload* shape; the parser enforces what the *file* may
    contain — line length, allowed meta keys, which characters a target may
    hold. A model can satisfy the first and produce text the second rejects, and
    that is how a save once answered ``200`` and left behind a board the same
    server then refused to serve with ``422``.

    Refusing here costs the edit but keeps the file: the browser still holds the
    text, and the reader gets the parser's own sentence about which line is at
    fault.
    """
    text = moodfmt.serialize(board)
    try:
        parsed = moodfmt.parse(text, source="<this edit>")
    except moodfmt.MoodError as exc:
        raise moodfmt.MoodError(
            0, f"this edit cannot be written as a valid board — nothing was changed ({exc})"
        ) from None
    if moodfmt.serialize(parsed) != text:
        raise moodfmt.MoodError(
            0, "this edit does not round-trip through the format — nothing was changed"
        )
    return text


def _svg_size(raw: bytes) -> tuple[int, int] | None:
    """Declared size of an SVG in its own user units, or None.

    Vector mockups are the native asset of design work — every ref in the
    shipped examples is one — so the upload path has to measure them instead of
    refusing them. ``width``/``height`` win; a bare ``viewBox`` supplies the
    extent the file lays out in when the author left the size implicit.
    """
    head = raw[:8192].decode("utf-8", "replace")
    at = head.find("<svg")
    if at < 0:
        return None
    tag = head[at:]
    end = tag.find(">")
    if end < 0:
        return None
    tag = tag[:end + 1]

    def attr(name: str) -> float | None:
        found = re.search(
            rf'\b{name}\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', tag, re.I
        )
        if not found:
            return None
        value = (found.group(1) or found.group(2) or found.group(3) or "").strip().lower()
        number = re.fullmatch(r"(-?\d+(?:\.\d+)?)(?:px)?", value)
        return float(number.group(1)) if number else None

    width, height = attr("width"), attr("height")
    view = re.search(r'viewBox\s*=\s*["\']([^"\']*)["\']', tag, re.I)
    if view:
        parts = [p for p in re.split(r"[\s,]+", view.group(1).strip()) if p]
        if len(parts) == 4:
            try:
                box_w, box_h = float(parts[2]), float(parts[3])
            except ValueError:
                box_w = box_h = 0.0
            width = width or box_w
            height = height or box_h
    if width and height and width > 0 and height > 0:
        return max(1, int(round(width))), max(1, int(round(height)))
    return None


def _avif_size(raw: bytes) -> tuple[int, int] | None:
    """Pixel size from an AVIF ``ispe`` (image spatial extents) box."""
    if raw[4:8] != b"ftyp" or not any(b in raw[8:32] for b in (b"avif", b"avis")):
        return None
    at = raw.find(b"ispe")
    while at != -1:
        if at + 16 <= len(raw):
            width = int.from_bytes(raw[at + 8:at + 12], "big")
            height = int.from_bytes(raw[at + 12:at + 16], "big")
            if 0 < width < 65536 and 0 < height < 65536:
                return width, height
        at = raw.find(b"ispe", at + 4)
    return None


def image_size(raw: bytes) -> tuple[int, int] | None:
    """Intrinsic pixel size for the formats a board can inline, or None.

    The ``.mood`` line carries ``[<iw>x<ih>]`` so the renderer can place an
    image before it decodes. Reading the header here keeps that promise honest
    instead of guessing from the file name.
    """
    try:
        if b"<svg" in raw[:1024]:
            return _svg_size(raw)
        if raw[4:8] == b"ftyp":
            return _avif_size(raw)
        if raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
            w, h = struct.unpack(">II", raw[16:24])
            return int(w), int(h)
        if raw[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", raw[6:10])
            return int(w), int(h)
        if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            chunk = raw[12:16]
            if chunk == b"VP8X":
                w = 1 + int.from_bytes(raw[24:27], "little")
                h = 1 + int.from_bytes(raw[27:30], "little")
                return w, h
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", raw[26:30])
                return int(w) & 0x3FFF, int(h) & 0x3FFF
            if chunk == b"VP8L":
                bits = int.from_bytes(raw[21:25], "little")
                return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if raw[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(raw):
                if raw[i] != 0xFF:
                    i += 1
                    continue
                marker = raw[i + 1]
                if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                seg = struct.unpack(">H", raw[i + 2:i + 4])[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                              0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", raw[i + 5:i + 9])
                    return int(w), int(h)
                i += 2 + seg
    except (struct.error, IndexError):
        return None
    return None


class BoardServer(ThreadingHTTPServer):
    """A server that knows which board it owns."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], board_path: Path) -> None:
        self.board_path = board_path.resolve()
        self.lock = threading.Lock()
        super().__init__(address, BoardHandler)


class BoardHandler(BaseHTTPRequestHandler):
    server_version = "moodboard/1"
    server: BoardServer  # type: ignore[assignment]

    # ---------------------------------------------------------------- plumbing
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 — stdlib spelling
        sys.stderr.write("%s %s\n" % (self.address_string(), format % args))

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            raise ValueError("empty body")
        if length > MAX_BODY:
            raise ValueError("body too large")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON: {exc.msg}") from None
        if not isinstance(payload, dict):
            raise ValueError("body must be a JSON object")
        return payload

    def _loopback_origins(self) -> set[str]:
        """The exact origins this server can legitimately be reached at.

        Derived from the *bound socket*, never from the request. An earlier
        version built the allow-list out of the ``Host`` header, which is
        attacker-controlled: a page at ``evil.example`` that DNS-rebinds to
        127.0.0.1 sends ``Host: evil.example:<port>`` and a matching
        ``Origin``, so every check agreed with itself and any website could
        write the board. The socket does not lie.
        """
        port = self.server.server_address[1]
        return {
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
        }

    def _same_origin(self) -> bool:
        """Refuse writes posted by some other page in the same browser.

        A ``text/plain`` form post needs no preflight, so a random website could
        otherwise replace the board behind the user's back. Three independent
        gates, because the cheap one has been wrong before:

        * ``Host`` must be one of this server's own loopback names — a rebound
          domain name fails here even though the request physically arrives;
        * ``Origin``, when present, must match that same bound address;
        * ``Sec-Fetch-Site``, when the browser sends it, must be same-origin.
        """
        port = self.server.server_address[1]
        names = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        host = (self.headers.get("Host") or "").strip()
        if host and host not in names:
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in self._loopback_origins():
            return False
        site = self.headers.get("Sec-Fetch-Site")
        if site and site not in ("same-origin", "none"):
            return False
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        return ctype in ("application/json", "")

    def _stat(self) -> dict:
        path = self.server.board_path
        try:
            raw = path.read_bytes()
        except OSError as exc:
            return {"hash": "", "mtime": 0, "size": 0, "error": str(exc)}
        return {"hash": digest(raw), "mtime": int(path.stat().st_mtime), "size": len(raw)}

    def _board(self) -> moodfmt.Board:
        return moodfmt.load(self.server.board_path)

    # ---------------------------------------------------------------- routing
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._page()
        elif path == "/board.mood" or path == "/raw":
            self._raw()
        elif path == "/stat":
            self._json(200, self._stat())
        elif path == "/health":
            self._json(200, {"ok": True, "board": str(self.server.board_path)})
        elif path == "/favicon.ico":
            # an empty icon: the tab keeps its glyph and the console stays clean
            self._send(204, b"", "image/x-icon")
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    do_HEAD = do_GET  # noqa: N815

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if not self._same_origin():
            self._json(403, {"error": "writes must come from this board's own page"})
            return
        try:
            if path == "/save":
                self._save(write=True)
            elif path == "/serialize":
                self._save(write=False)
            elif path == "/upload":
                self._upload()
            elif path == "/merge":
                self._merge()
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except moodfmt.MoodError as exc:
            self._json(422, {"error": str(exc)})
        except OSError as exc:
            # An OSError's str() carries absolute paths; a save that did not
            # commit needs a sentence, not a stack trace with the temp file in it.
            sys.stderr.write(f"error: {exc!r}\n")
            self._json(500, {"error": _write_failure(exc)})
        except Exception as exc:  # noqa: BLE001 — a host must not die on one bad request
            sys.stderr.write(f"error: {exc!r}\n")
            self._json(500, {"error": f"the request failed ({type(exc).__name__}) — nothing was changed"})

    # ---------------------------------------------------------------- handlers
    def _page(self) -> None:
        try:
            board = self._board()
            html = moodview.render(board, self.server.board_path, inline=True, mode="edit")
        except moodfmt.MoodError as exc:
            html = (
                "<!doctype html><meta charset='utf-8'><title>moodboard: invalid</title>"
                "<body style='font:14px/1.5 ui-monospace,monospace;background:#14171a;color:#e8e4dd;padding:32px'>"
                "<h1 style='color:#e2837a'>this board does not validate</h1><pre>"
                + moodview._esc(str(exc))
                + "</pre></body>"
            )
            self._send(422, html.encode("utf-8"), "text/html; charset=utf-8")
            return
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

    def _raw(self) -> None:
        try:
            text = self.server.board_path.read_text(encoding="utf-8")
        except OSError as exc:
            self._send(500, str(exc).encode(), "text/plain; charset=utf-8")
            return
        self._send(200, text.encode("utf-8"), "text/plain; charset=utf-8")

    def _save(self, write: bool) -> None:
        payload = self._read_json()
        model = payload.get("model")
        if not isinstance(model, dict):
            raise ValueError('expected {"model": {...}}')
        base = payload.get("base")
        base = base if isinstance(base, str) else ""
        force = bool(payload.get("force"))
        board = moodfmt.from_dict(model)
        text = _canonical_text(board)
        if not write:
            self._json(200, {"text": text, "bytes": len(text.encode("utf-8"))})
            return
        path = self.server.board_path
        with self.server.lock:
            exists = path.exists()
            current = path.read_text(encoding="utf-8") if exists else ""
            disk_hash = digest(current.encode("utf-8"))
            # A file that vanished since the page loaded it *is* a divergence:
            # writing would resurrect a board someone else deleted. Only a caller
            # that never sent a base (a fresh board) may create it.
            # Absence only diverges when the page believed there was a file:
            # creating a board nobody has yet is the fresh-board path.
            diverged = disk_hash != base if exists else bool(base)
            if not force and diverged:
                # either the other author wrote (or deleted) while this page was
                # open, or the page never read the file and cannot know what it
                # would replace — the disk wins until a human says otherwise
                if not exists:
                    error = (
                        "this board was deleted on disk since you opened it — save "
                        "again if you meant to write your version back"
                    )
                elif base:
                    error = (
                        "this board changed on disk since you opened it — reload to get "
                        "the other author's version, or save again to overwrite it"
                    )
                else:
                    error = (
                        "this page never loaded the board from disk, so it cannot know "
                        "what it would overwrite — reload it in the editor"
                    )
                self._json(409, {
                    "error": error,
                    "conflict": True,
                    "hash": disk_hash,
                    "mtime": int(path.stat().st_mtime) if exists else 0,
                    "bytes": len(current.encode("utf-8")),
                })
                return
            if current == text:
                self._json(200, {"ok": True, "bytes": len(text.encode("utf-8")),
                                 "changed": False, "hash": disk_hash})
                return
            tmp = path.with_name(path.name + ".tmp")
            try:
                tmp.write_text(text, encoding="utf-8")
                os.replace(tmp, path)
            finally:
                try:
                    tmp.unlink()  # os.replace consumed it on success
                except OSError:
                    pass  # a stray .tmp is noise; hiding the write error would be a lie
            if current:
                # The backup describes a save that *committed*, so it is written
                # after the board lands: a failed write must not leave a .bak for
                # a version that never existed.
                try:
                    path.with_suffix(path.suffix + ".bak").write_text(current, encoding="utf-8")
                except OSError as exc:
                    sys.stderr.write(f"warning: board saved, backup not written: {exc!r}\n")
        self._json(200, {"ok": True, "bytes": len(text.encode("utf-8")), "changed": True,
                         "hash": digest(text.encode("utf-8"))})

    def _merge(self) -> None:
        """Combine this page's edits with the file on disk instead of picking a loser.

        The page sends the text it loaded (``base``) and its own model; the disk
        holds the other author's work. Field-level three-way merge, then write —
        this stays the only writer, so the browser never learns the format.

        ``prefer`` names clashes to settle the other way (``["ref r2|y"]``), and
        ``dry`` asks what *would* happen without touching the file, so a dialog
        can show a real choice per clash before anything is overwritten.
        """
        payload = self._read_json()
        model = payload.get("model")
        base_text = payload.get("base")
        prefer = payload.get("prefer") or []
        dry = bool(payload.get("dry"))
        if not isinstance(model, dict):
            raise ValueError('expected {"base": "<board text>", "model": {...}}')
        if not isinstance(prefer, (list, tuple)) or not all(isinstance(p, str) for p in prefer):
            raise ValueError('"prefer" must be a list of clash keys such as "ref r2|y"')
        if not isinstance(base_text, str) or not base_text.strip():
            raise ValueError(
                "merge needs the board text this page loaded — pass it as \"base\" "
                "(GET /raw serves it)"
            )
        mine = moodfmt.from_dict(model)
        mine_text = _canonical_text(mine)
        path = self.server.board_path
        with self.server.lock:
            theirs_text = path.read_text(encoding="utf-8") if path.exists() else ""
            if not theirs_text:
                raise ValueError("there is no board on disk to merge with")
            try:
                result = moodmerge.merge_texts(base_text, mine_text, theirs_text, prefer)
            except moodfmt.MoodError as exc:
                raise ValueError(f"the file on disk does not parse, so nothing was merged: {exc}") from exc
            text = _canonical_text(result.board)
            changed = text != theirs_text
            if changed and not dry:
                tmp = path.with_name(path.name + ".tmp")
                try:
                    tmp.write_text(text, encoding="utf-8")
                    os.replace(tmp, path)
                finally:
                    try:
                        tmp.unlink()  # os.replace consumed it on success
                    except OSError:
                        pass  # a stray .tmp is noise; hiding the write error would be a lie
                if theirs_text:
                    # written after the merge lands, so a failed write leaves no .bak
                    try:
                        path.with_suffix(path.suffix + ".bak").write_text(theirs_text, encoding="utf-8")
                    except OSError as exc:
                        sys.stderr.write(f"warning: board saved, backup not written: {exc!r}\n")
        self._json(200, {
            "ok": True,
            "dry": dry,
            "changed": changed,
            "hash": digest(text.encode("utf-8")),
            "bytes": len(text.encode("utf-8")),
            "landed": result.landed,
            "conflicts": result.conflicts,
            "settled": result.settled,
            "clashes": [c.as_dict() for c in result.clashes],
            "from_disk": result.taken_from_disk,
            "added_from_disk": result.added_from_disk,
            "added_by_me": result.added_by_me,
        })

    def _upload(self) -> None:
        payload = self._read_json()
        name = str(payload.get("name") or "drop")
        data = payload.get("b64")
        if not isinstance(data, str) or not data:
            raise ValueError("expected {\"name\": …, \"b64\": …}")
        stem = Path(name).stem or "drop"
        suffix = Path(name).suffix.lower() or ".png"
        if suffix not in moodview._IMAGE_SUFFIXES:
            raise ValueError(f"{suffix} is not an image this board can inline")
        safe = _SAFE_NAME.sub("-", stem).strip("-").lower()[:48] or "drop"
        media = self.server.board_path.parent / "media"
        media.mkdir(exist_ok=True)
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("b64 is not valid base64") from None
        if len(raw) > MAX_UPLOAD:
            raise ValueError("upload too large")
        size = image_size(raw)
        if not size:
            accepted = ", ".join(sorted(s.lstrip(".") for s in moodview._IMAGE_SUFFIXES))
            raise ValueError(
                f"{name}: the bytes carry no size the board could read — "
                f"it places {accepted}; re-export the file as one of those"
            )
        candidate = media / f"{safe}{suffix}"
        n = 2
        while candidate.exists() and candidate.read_bytes() != raw:
            candidate = media / f"{safe}-{n}{suffix}"
            n += 1
        candidate.write_bytes(raw)
        rel = f"media/{candidate.name}"
        mime = mimetypes.guess_type(candidate.name)[0] or "image/png"
        # ``path`` is what belongs in the .mood (portable, diffable); ``src`` is
        # only so the card can paint before the next render reads the file.
        self._json(200, {"path": rel, "src": f"data:{mime};base64,{data}",
                         "name": candidate.name, "size": [size[0], size[1]]})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Serve one .mood board with the editor.")
    ap.add_argument("board", help="path to the .mood file to own")
    ap.add_argument("--port", type=int, default=8777, help="0 picks a free port (default 8777)")
    ap.add_argument("--open", action="store_true", help="open the browser at the served URL")
    args = ap.parse_args(argv)

    path = Path(args.board).expanduser().resolve()
    if not path.is_file():
        sys.stderr.write(f"no such board: {path}\n")
        return 2
    try:
        moodfmt.load(path)
    except moodfmt.MoodError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2

    httpd = BoardServer(("127.0.0.1", args.port), path)
    host, port = httpd.server_address[:2]
    url = f"http://{host}:{port}/"
    print(f"moodboard: {path}")
    print(f"editing at {url}  (ctrl-c to stop)")
    if args.open:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())