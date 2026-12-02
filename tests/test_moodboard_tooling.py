"""Tests for the board tooling: the gate, the plugin seam, and the edit host.

These cover what a pipeline depends on — stable exit codes and a board that
renders identically every time — plus the edit round-trip: a model posted to
``serve.py`` must land on disk as valid ``.mood`` text, and a bad model must
never overwrite a good file.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import re
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOODBOARD = ROOT / "moodboard"
EXAMPLE = MOODBOARD / "examples" / "home-automation.mood"


def _load(module_name: str, path: Path, *, register: str | None = None):
    spec = importlib.util.spec_from_file_location(register or module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


if str(MOODBOARD) not in sys.path:
    sys.path.insert(0, str(MOODBOARD))

# Registered under test-only names: a module called "moodfmt" here would shadow
# the one every other test imports, and a second copy of a module means a second
# MoodError class — assertRaises silently stops catching anything.
moodfmt = _load("_tooling_moodfmt", MOODBOARD / "moodfmt.py")
moodview = _load("_tooling_moodview", MOODBOARD / "moodview.py")
checkmod = _load("moodboard_check", MOODBOARD / "tools" / "check.py", register="moodboard_check")
servemod = _load("moodboard_serve", MOODBOARD / "serve.py", register="moodboard_serve")
plugins = __import__("plugins")


class Fixture(unittest.TestCase):
    """A throwaway copy of the example board, media included."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="moodtest-"))
        shutil.copytree(MOODBOARD / "examples" / "media", self.tmp / "media")
        self.board = self.tmp / "board.mood"
        shutil.copyfile(EXAMPLE, self.board)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


class CheckGate(Fixture):
    def test_example_passes_every_check(self) -> None:
        report = checkmod.check(self.board)
        failed = [c for c in report.checks if not c["ok"]]
        self.assertEqual(failed, [])
        self.assertEqual(report.exit_code(), 0)

    def test_broken_board_exits_2(self) -> None:
        self.board.write_text("mood/1 broken\n\n[refs]\nr1 img @nope 10x10 x\n", encoding="utf-8")
        report = checkmod.check(self.board)
        self.assertFalse(report.checks[0]["ok"])
        self.assertEqual(report.exit_code(), 2)
        self.assertEqual(checkmod.main([str(self.board)]), 2)

    def test_wordless_annotation_fails(self) -> None:
        text = self.board.read_text(encoding="utf-8").replace(
            '"this bench is the only horizontal in the room"', '"   "'
        )
        self.board.write_text(text, encoding="utf-8")
        report = checkmod.check(self.board)
        self.assertIn("annot-words", [c["check"] for c in report.failed])

    def test_missing_media_fails_unless_lenient(self) -> None:
        (self.tmp / "media" / "rim-light.svg").unlink()
        # a ref to a file nobody wrote is read by the model as real media, so the
        # default is a failure and opting out is explicit
        default = checkmod.check(self.board)
        self.assertNotEqual(default.exit_code(), 0)
        self.assertIn("media", [c["check"] for c in default.failed])
        strict = checkmod.check(self.board, strict=True)
        self.assertIn("media", [c["check"] for c in strict.failed])
        lenient = checkmod.check(self.board, lenient=True)
        self.assertEqual(lenient.exit_code(), 0)
        self.assertNotIn("media", [c["check"] for c in lenient.failed])

    def test_a_picture_too_big_to_inline_fails_the_gate(self) -> None:
        # The trial's sharpest finding: a 7.7 MB photo rendered as a grey
        # `missing` card while `inline`, `media` and `media-readable` all said
        # ok. Keeping a page small is a legitimate choice; reporting perfect
        # health on it is not. A file that is on disk and still absent from the
        # render fails `inline`, and --lenient (for media that has not arrived)
        # does not excuse it.
        big = self.tmp / "media" / "rim-light.svg"
        big.write_bytes(big.read_bytes() + b" " * (4 * 1024 * 1024))
        self.assertGreater(big.stat().st_size, 4 * 1024 * 1024)

        default = checkmod.check(self.board)
        self.assertIn("inline", [c["check"] for c in default.failed])
        self.assertEqual(default.exit_code(), 3)

        lenient = checkmod.check(self.board, lenient=True)
        self.assertIn("inline", [c["check"] for c in lenient.failed])
        self.assertEqual(lenient.exit_code(), 3)

        # The same fact has to be visible before the gate runs: the payload says
        # why the picture is absent, and the render says it on stderr.
        payload = moodview.build_payload(moodfmt.load(self.board), self.board, True)
        ref = next(r for r in payload["refs"] if r["id"] == "r1")
        self.assertTrue(ref["missing"])
        self.assertIn("4 MiB inline cap", ref["why"] or "")

        out = self.tmp / "out.html"
        run = subprocess.run(
            [
                sys.executable,
                str(MOODBOARD / "moodview.py"),
                str(self.board),
                "--mode",
                "static",
                "-o",
                str(out),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("above the 4 MiB inline cap", run.stderr)

    def test_a_sentence_the_frame_would_clip_fails_the_gate(self) -> None:
        # The use-trial's sharpest complaint: notes overran their cards and the
        # gate still said ok. A card on a wide sheet with a sentence that cannot
        # be set whole at any size the renderer will use is a rendering failure,
        # not a matter of taste, so it exits 3 with `render` and `static`.
        long_note = (
            "the auger bore sets the dose, not the shell, and the bearing is "
            "pressed at the top of a printed boss so the seam can stay straight"
        )
        self.board.write_text(
            "mood/1 clipped\n\n[meta]\ntitle Clipped\n\n[brief]\nintent one long sentence in a small card on a wide sheet\n\n[refs]\n"
            f'r1 text @0,0 300x120 - by=human "{long_note}"\n'
            "r2 color @1300,0 100x100 #2A2825 by=human\n",
            encoding="utf-8",
        )
        report = checkmod.check(self.board)
        self.assertIn("text", [c["check"] for c in report.failed])
        detail = next(c["detail"] for c in report.checks if c["check"] == "text")
        self.assertIn("r1", detail)
        self.assertEqual(report.exit_code(), 3)
        self.assertEqual(checkmod.main([str(self.board)]), 3)

    def test_a_sentence_that_fits_does_not_earn_a_text_failure(self) -> None:
        report = checkmod.check(self.board)
        self.assertIn("text", [c["check"] for c in report.checks])
        self.assertNotIn("text", [c["check"] for c in report.failed])

    def test_json_report_shape(self) -> None:
        report = checkmod.check(self.board)
        payload = {
            "ok": report.exit_code() == 0,
            "checks": [c["check"] for c in report.checks],
        }
        self.assertTrue(payload["ok"])
        for expected in ("parse", "static", "css", "inline", "payload", "modes", "annot-words"):
            self.assertIn(expected, payload["checks"])


class Modes(unittest.TestCase):
    def setUp(self) -> None:
        self.board = moodfmt.load(EXAMPLE)

    def test_static_has_no_script_and_no_remote_fetch(self) -> None:
        # Mirror the gate, not a hand-copied shadow of it: these are the exact
        # rules check.py runs, applied to the artifact a pipeline ships.
        html = moodview.render(self.board, EXAMPLE, mode="static")
        self.assertEqual(checkmod.static_violations(html), [])
        self.assertEqual(checkmod.fetch_violations(html), [])
        self.assertIn('data-mode="static"', html)

    def test_the_static_gate_catches_every_shape_it_forbids(self) -> None:
        probes = {
            "a preload link": '<link rel="preload" href="https://x.example/a.css">',
            "a remote src": '<img src="http://x.example/a.png">',
            "an iframe": '<iframe src="about:blank"></iframe>',
            "an object": '<object data="x"></object>',
            "a template": "<template><b></b></template>",
            "an embed": '<embed src="x">',
            "a stylesheet url()": "body{background:url(http://x.example/a.png)}",
            "an @import": "@import 'x.css';",
        }
        for label, probe in probes.items():
            hits = checkmod.static_violations(probe) + checkmod.fetch_violations(probe)
            self.assertTrue(hits, f"the gate let a static render carry {label}")

    def test_interactive_carries_camera_only(self) -> None:
        html = moodview.render(self.board, EXAMPLE, mode="interactive")
        self.assertEqual(html.count("<script"), 2)  # payload + camera
        # Chrome floats over the canvas, so the fit has to subtract it or a
        # phone parks the top row of cards under the title.
        self.assertIn("chromeInsets", html)
        self.assertIn("zoomCentre", html)
        self.assertNotIn("ed-zoom", html)

    def test_edit_carries_the_toolbar_script(self) -> None:
        html = moodview.render(self.board, EXAMPLE, mode="edit")
        self.assertIn('data-mode="edit"', html)
        self.assertIn("ed-zoom", html)
        # The tools people reach for first are the ones the toolbar promises:
        # paste and annotate, with moving a card deliberately last.
        self.assertIn('data-tool="note"', html)
        self.assertIn("paste an image", html)

    def test_edit_and_interactive_carry_the_gesture_layer(self) -> None:
        for mode in ("interactive", "edit"):
            html = moodview.render(self.board, EXAMPLE, mode=mode)
            self.assertIn("MoodGestures", html, mode)
            self.assertIn("touch-action: none", html, mode)
            # The layer must be *wired*, not just defined: the editor attaches it
            # to its own camera, the viewer to its camera script.
            self.assertIn("MoodGestures.attach", html, mode)

    def test_default_view_is_the_one_you_hand_to_a_person(self) -> None:
        # The command's default render carries the gesture layer, because a
        # viewer without pinch is the thing that felt broken. The library's own
        # default stays scriptless: anything embedding render() without saying
        # which mode it wants gets the artifact that runs everywhere.
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "view.html"
            subprocess.run(
                [sys.executable, str(MOODBOARD / "moodview.py"), str(EXAMPLE), "-o", str(out)],
                check=True,
                capture_output=True,
            )
            html = out.read_text(encoding="utf-8")
        self.assertIn("MoodGestures", html)
        self.assertIn("touch-action: none", html)
        self.assertNotIn("<script", moodview.render(self.board, EXAMPLE, mode="static"))

    def test_chrome_is_grey_only(self) -> None:
        # `#hex` is one spelling of a tint. If the README promises an achromatic
        # chrome, the gate has to read rgb(), hsl() and named colours too, and
        # this test must use the gate's own scanner or it proves nothing.
        html = moodview.render(self.board, EXAMPLE, mode="static")
        style = "".join(re.findall(r"<style>(.*?)</style>", html, re.S))
        self.assertEqual(checkmod._tinted(style), [], "delivered chrome is tinted")
        for probe in (
            "color: rgb(196,112,63)",
            "color: rgba(196, 112, 63, .5)",
            "background: rgb(196 112 63 / 40%)",
            "color: hsl(18 66% 51%)",
            "color: tomato",
            "color: #aa8866",
        ):
            self.assertTrue(checkmod._tinted(probe), f"the gate let {probe!r} through")
        for neutral in (
            "color: #888",
            "color: rgb(128, 128, 128)",
            "color: hsl(0 0% 50%)",
            "color: hsl(210 0% 20%)",
            "color: grey",
            "color: whitesmoke",
        ):
            self.assertEqual(checkmod._tinted(neutral), [], f"{neutral!r} is a neutral grey")

    def test_unknown_mode_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            moodview.render(self.board, EXAMPLE, mode="fancy")

    def test_renders_are_deterministic(self) -> None:
        first = moodview.render(self.board, EXAMPLE, mode="static")
        second = moodview.render(self.board, EXAMPLE, mode="static")
        self.assertEqual(first, second)


class Plugins(unittest.TestCase):
    def setUp(self) -> None:
        self.board = moodfmt.load(EXAMPLE)
        self.ctx = {
            "board": self.board,
            "payload": moodview.build_payload(self.board, EXAMPLE, True),
            "w": 1200,
            "h": 800,
            "mode": "static",
        }

    def test_example_layers_are_valid_and_static_safe(self) -> None:
        for spec in ("moodboard.plugins.palette_strip", "moodboard.plugins.gap_ruler"):
            layer = plugins.run(spec, self.ctx)
            self.assertIn("mp-", layer.html)
            self.assertNotIn("<", layer.css)

    def test_plugin_html_reaches_static_render_but_js_does_not(self) -> None:
        specs = ["moodboard.plugins.palette_strip", "moodboard.plugins.gap_ruler"]
        static = moodview.render(self.board, EXAMPLE, mode="static", plugins=specs)
        self.assertIn("mp-strip", static)
        self.assertIn("mp-gap", static)  # the ruler markup, with placeholder numbers
        self.assertNotIn("<script", static)
        self.assertNotIn("M.refs.find", static)  # the measuring script is gone
        live = moodview.render(self.board, EXAMPLE, mode="interactive", plugins=specs)
        self.assertIn("M.refs.find", live)

    def test_css_with_markup_character_is_refused(self) -> None:
        layer = plugins.Layer(name="bad", css=".x{content:'<'}") 
        with self.assertRaises(plugins.PluginError):
            plugins.validate(layer, "bad")

    def test_remote_reference_is_refused(self) -> None:
        layer = plugins.Layer(name="bad", html='<img src="http://example.com/x.png">')
        with self.assertRaises(plugins.PluginError):
            plugins.validate(layer, "bad")

    def test_script_in_html_is_refused(self) -> None:
        layer = plugins.Layer(name="bad", html="<script>1</script>")
        with self.assertRaises(plugins.PluginError):
            plugins.validate(layer, "bad")

    def test_missing_plugin_is_a_clear_error(self) -> None:
        with self.assertRaises(plugins.PluginError):
            plugins.run("moodboard.plugins.nope", self.ctx)


class EditHost(Fixture):
    """Serve a board and post a model at it, the way the browser editor does."""

    def setUp(self) -> None:
        super().setUp()
        self.httpd = servemod.BoardServer(("127.0.0.1", 0), self.board)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.httpd.server_address[:2]
        self.base = f"http://{host}:{port}"

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        super().tearDown()

    def _post(self, path: str, payload: dict) -> tuple[int, dict]:
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def _model(self) -> dict:
        board = moodfmt.load(self.board)
        return moodview.build_payload(board, self.board, True)

    def _get(self, path: str) -> tuple[int, dict]:
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_page_is_served_in_edit_mode(self) -> None:
        with urllib.request.urlopen(self.base + "/", timeout=10) as response:
            html = response.read().decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertIn('data-mode="edit"', html)
        self.assertIn("ed-zoom", html)

    def _base(self) -> str:
        """The hash the page got from /stat, i.e. what it believes is on disk."""
        return servemod.digest(self.board.read_bytes())

    def test_save_writes_valid_mood_and_keeps_a_backup(self) -> None:
        model = self._model()
        base = self._base()
        model["annots"].append(
            {"id": "a9", "ref": "r1", "box": [10, 10, 200, 200], "note": "posted from the editor"}
        )
        status, body = self._post("/save", {"model": model, "base": base})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["changed"])
        text = self.board.read_text(encoding="utf-8")
        self.assertIn('a9 r1 box 10,10,200,200 "posted from the editor"', text)
        self.assertTrue((self.tmp / "board.mood.bak").exists())
        self.assertEqual(moodfmt.load(self.board).annots[-1].id, "a9")

    def test_saving_an_unchanged_model_does_not_rewrite(self) -> None:
        before = self.board.read_bytes()
        status, body = self._post("/save", {"model": self._model(), "base": self._base()})
        self.assertEqual((status, body["changed"]), (200, False))
        self.assertEqual(self.board.read_bytes(), before)

    def test_invalid_model_is_rejected_and_file_is_untouched(self) -> None:
        before = self.board.read_bytes()
        model = self._model()
        model["refs"][1]["id"] = model["refs"][0]["id"]  # duplicate ids
        status, body = self._post("/save", {"model": model, "base": self._base()})
        self.assertEqual(status, 422, body)
        self.assertIn("duplicate id", body["error"])
        self.assertEqual(self.board.read_bytes(), before)

    def test_serialize_returns_text_without_writing(self) -> None:
        before = self.board.read_bytes()
        status, body = self._post("/serialize", {"model": self._model()})
        self.assertEqual(status, 200)
        self.assertTrue(body["text"].startswith("mood/1"))
        self.assertEqual(self.board.read_bytes(), before)

    def test_upload_lands_in_media(self) -> None:
        png = (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        status, body = self._post("/upload", {"name": "Ochre Swatch.png", "b64": png})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["path"], "media/ochre-swatch.png")
        self.assertTrue((self.tmp / body["path"]).is_file())

    def test_upload_accepts_svg_and_measures_it(self) -> None:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="480" height="320" '
            'viewBox="0 0 960 640"><rect width="960" height="640"/></svg>'
        )
        b64 = base64.b64encode(svg.encode()).decode("ascii")
        status, body = self._post("/upload", {"name": "Dusk Panel.svg", "b64": b64})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["path"], "media/dusk-panel.svg")
        self.assertEqual(body["size"], [480, 320])
        self.assertTrue((self.tmp / body["path"]).is_file())

    def test_upload_measures_svg_from_viewbox_when_width_is_relative(self) -> None:
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="100%" viewBox="0 0 120 90"><g/></svg>'
        b64 = base64.b64encode(svg.encode()).decode("ascii")
        status, body = self._post("/upload", {"name": "icon.svg", "b64": b64})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["size"], [120, 90])

    def test_upload_refusal_names_the_accepted_types(self) -> None:
        b64 = base64.b64encode(b"definitely not an image").decode("ascii")
        status, body = self._post("/upload", {"name": "broken.svg", "b64": b64})
        self.assertEqual(status, 400)
        self.assertIn("no size the board could read", body["error"])
        self.assertIn("svg", body["error"])

    def test_upload_rejects_non_images(self) -> None:
        status, body = self._post("/upload", {"name": "x.html", "b64": "AAAA"})
        self.assertEqual(status, 400)
        self.assertIn("not an image", body["error"])

    def test_stat_reports_the_file_this_server_serves(self) -> None:
        status, body = self._get("/stat")
        self.assertEqual(status, 200, body)
        raw = self.board.read_bytes()
        self.assertEqual(body["size"], len(raw))
        self.assertEqual(body["hash"], servemod.digest(raw))

    def test_a_stale_base_is_refused_until_it_is_forced(self) -> None:
        before = self.board.read_bytes()
        model = self._model()
        model["annots"][0]["note"] = "written while another author was editing"
        status, body = self._post("/save", {"model": model, "base": "0" * 16})
        self.assertEqual(status, 409, body)
        self.assertIn("changed on disk", body["error"])
        self.assertEqual(self.board.read_bytes(), before, "a refused save still wrote")
        status, body = self._post("/save", {"model": model, "base": "0" * 16, "force": True})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["changed"])

    def test_a_write_from_another_page_is_refused(self) -> None:
        request = urllib.request.Request(
            self.base + "/save",
            data=json.dumps({"model": self._model()}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": "https://evil.example",
            },
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 403)
        self.assertIn("own page", caught.exception.read().decode("utf-8"))

    def test_a_forged_host_cannot_impersonate_this_page(self) -> None:
        """DNS rebinding: the attacker owns both the Host and the Origin.

        The old check built its allow-list out of the request's own ``Host``, so
        a page at ``evil.example`` that re-resolved to 127.0.0.1 sent a pair that
        agreed with itself and was let through. The allow-list must come from the
        socket this server is bound to, never from the request.
        """
        before = self.board.read_bytes()
        port = self.httpd.server_address[1]
        model = self._model()
        model["title"] = "OWNED BY A WEBPAGE"
        request = urllib.request.Request(
            self.base + "/save",
            data=json.dumps({"model": model}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Host": f"evil.example:{port}",
                "Origin": f"http://evil.example:{port}",
            },
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 403)
        self.assertEqual(self.board.read_bytes(), before, "a forged Host did write the board")

    def test_a_model_the_parser_rejects_is_refused_before_it_lands(self) -> None:
        """``from_dict`` validates the payload; only ``parse`` validates the file.

        A 2100-character note used to save with 200 and leave a board the same
        server then answered 422 for — the one failure that cannot be undone
        from the browser. The write path must round-trip.
        """
        for wrecked, why in (
            (lambda m: m["annots"][0].__setitem__("note", "z" * 2100), "a note past the line limit"),
            (lambda m: m["refs"][0].__setitem__("target", "my photo.png"), "a target with a space"),
            (lambda m: m["meta"].__setitem__("tool", "x"), "an unknown meta key"),
        ):
            with self.subTest(why=why):
                before = self.board.read_bytes()
                model = self._model()
                wrecked(model)
                status, body = self._post("/save", {"model": model, "base": servemod.digest(before)})
                self.assertEqual(status, 422, body)
                self.assertEqual(self.board.read_bytes(), before, f"{why} was written anyway")
                status, _ = self._get("/stat")
                self.assertEqual(status, 200, "the board no longer serves after a refused save")

    def test_merge_refuses_an_edit_the_parser_would_reject(self) -> None:
        """/merge writes through the same serialiser, so it needs the same gate."""
        before = self.board.read_bytes()
        model = self._model()
        model["annots"][0]["note"] = "z" * 2100
        status, body = self._post(
            "/merge", {"model": model, "base": before.decode("utf-8")}
        )
        self.assertEqual(status, 422, body)
        self.assertEqual(self.board.read_bytes(), before, "a refused merge still wrote")

    def test_a_save_without_a_base_cannot_guess_what_it_overwrites(self) -> None:
        """No ``base`` means the page never read the file — that is not a licence to write."""
        before = self.board.read_bytes()
        model = self._model()
        model["title"] = "written blind"
        status, body = self._post("/save", {"model": model})
        self.assertEqual(status, 409, body)
        self.assertIn("never loaded the board", body["error"])
        self.assertEqual(self.board.read_bytes(), before, "a base-less save wrote over the board")

    def test_a_page_holding_a_base_is_refused_when_the_board_was_deleted(self) -> None:
        """A deleted board is a divergence, not an invitation to recreate it."""
        base = self._base()
        model = self._model()
        model["annots"].append(
            {"id": "a9", "ref": "r1", "box": [10, 10, 200, 200], "note": "from a stale page"}
        )
        self.board.unlink()
        status, body = self._post("/save", {"model": model, "base": base})
        self.assertEqual(status, 409, body)
        self.assertTrue(body.get("conflict"))
        self.assertIn("deleted", body["error"])
        self.assertEqual(body["hash"], servemod.digest(b""), "a deleted file hashes as absent")
        self.assertFalse(self.board.exists(), "a stale page resurrected a deleted board")

    def test_a_first_save_to_a_missing_board_still_works(self) -> None:
        """Nothing to defend: a page that never held the file may create it."""
        model = self._model()
        self.board.unlink()
        status, body = self._post("/save", {"model": model})
        self.assertEqual(status, 200, body)
        self.assertTrue(self.board.exists())
        self.assertEqual(moodfmt.load(self.board).id, "home-automation-floorplan")

    @unittest.skipIf(os.geteuid() == 0, "root ignores a read-only directory")
    def test_a_failed_write_is_honest_and_leaves_nothing_behind(self) -> None:
        """A 500 must name the obstacle, not the temp path, and leave no .bak."""
        before = self.board.read_bytes()
        model = self._model()
        model["annots"].append(
            {"id": "a9", "ref": "r1", "box": [10, 10, 200, 200], "note": "will not land"}
        )
        base = self._base()
        os.chmod(self.tmp, 0o555)
        try:
            status, body = self._post("/save", {"model": model, "base": base})
        finally:
            os.chmod(self.tmp, 0o755)
        self.assertEqual(status, 500, body)
        error = body["error"]
        self.assertNotIn("internal error", error)
        self.assertNotIn(str(self.tmp), error, "the error leaked an absolute path")
        self.assertIn("permission denied", error)
        self.assertIn("nothing was changed", error)
        self.assertFalse((self.tmp / "board.mood.bak").exists(), "a failed save left a backup")
        self.assertEqual(list(self.tmp.glob("*.tmp")), [], "a failed save left a temp file")
        self.assertEqual(self.board.read_bytes(), before, "a failed save changed the board")


class NewCommand(Fixture):
    """``moodfmt.py new`` once replaced a real board with an empty one, silently."""

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(MOODBOARD / "moodfmt.py"), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_new_refuses_to_replace_an_existing_board(self) -> None:
        before = self.board.read_bytes()
        done = self._run("new", "scratch", "--title", "Scratch", "--out", str(self.board))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("already exists", done.stderr)
        self.assertIn("--force", done.stderr)
        self.assertEqual(self.board.read_bytes(), before, "new replaced a board without --force")

    def test_new_replaces_only_when_forced_and_leaves_no_temp_file(self) -> None:
        done = self._run(
            "new", "scratch", "--title", "Scratch", "--out", str(self.board), "--force"
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        text = self.board.read_text(encoding="utf-8")
        self.assertIn("mood/1 scratch", text)
        self.assertEqual(sorted(p.name for p in self.tmp.glob("*.tmp")), [], "a .tmp file was left")

    def test_a_title_passed_as_the_id_is_refused_and_writes_nothing(self) -> None:
        # "moodfmt new 'My board'" used to write mood/1 My board, which the next
        # command then refused to open — a board the tool cannot read
        out = self.tmp / "never.mood"
        done = self._run("new", "My board", "--out", str(out))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("not a board id", done.stderr)
        self.assertIn("--title", done.stderr)
        self.assertFalse(out.exists(), "an invalid board was written anyway")

    def test_the_writer_refuses_text_the_parser_would_reject(self) -> None:
        # the one invalidity from_dict cannot see: a line past the format's limit
        board = moodfmt.Board(id="x")
        board.refs.append(
            moodfmt.Ref(id="r1", kind="note", x=1, y=1, w=10, h=10, target="t", note="z" * 2100)
        )
        out = self.tmp / "too-long.mood"
        with self.assertRaises(moodfmt.MoodError) as caught:
            moodfmt._write_board(out, board)
        self.assertIn("would not load", str(caught.exception))
        self.assertFalse(out.exists())

    def test_every_command_the_readme_prints_parses(self) -> None:
        """The first command a stranger copies is the cheapest thing to keep honest."""
        readme = (MOODBOARD / "README.md").read_text(encoding="utf-8")
        commands = [
            line.strip()
            for line in readme.splitlines()
            if line.strip().startswith("python3 ")
        ]
        self.assertGreaterEqual(len(commands), 5, "the README lost its command block")
        # the README is a sequence — step 1 creates the board step 2 parses — so
        # run it in one scratch dir, with the real scripts and a tools/ link
        work = Path(tempfile.mkdtemp(prefix="moodreadme-"))
        self.addCleanup(shutil.rmtree, work, True)
        # The README is written for the repo root: `moodboard/…` paths, and
        # example boards under `examples/`.
        (work / "examples").symlink_to(MOODBOARD / "examples")
        for command in commands:
            with self.subTest(command=command):
                argv = shlex.split(command)
                script = ROOT / argv[1] if argv[1].startswith("moodboard/") else MOODBOARD / argv[1]
                if script.name == "serve.py":
                    argv.append("--help")  # never open a browser from a test
                done = subprocess.run(
                    [sys.executable, str(script), *argv[2:]],
                    capture_output=True,
                    text=True,
                    cwd=str(work),
                    timeout=120,
                )
                self.assertNotIn(
                    "unrecognized arguments", done.stderr, f"{command}\n{done.stderr}"
                )
                self.assertEqual(done.returncode, 0, f"{command}\n{done.stderr}")


class FormatBridge(unittest.TestCase):
    """The viewer payload must be a lossless way to write a board."""

    def test_payload_roundtrip_is_byte_identical(self) -> None:
        board = moodfmt.load(EXAMPLE)
        payload = moodview.build_payload(board, EXAMPLE, True)
        rebuilt = moodfmt.from_dict(payload, source=str(EXAMPLE))
        self.assertEqual(moodfmt.serialize(rebuilt), EXAMPLE.read_text(encoding="utf-8"))

    def test_inline_data_uris_never_reach_the_file(self) -> None:
        board = moodfmt.load(EXAMPLE)
        payload = moodview.build_payload(board, EXAMPLE, True)
        text = moodfmt.serialize(moodfmt.from_dict(payload))
        self.assertNotIn("data:image", text)
        self.assertIn("media/rim-light.svg", text)


class StaticGate(unittest.TestCase):
    """The static-mode gate must catch a reference however it is spelled."""

    @staticmethod
    def _gate():
        import importlib.util

        path = ROOT / "moodboard" / "tools" / "check.py"
        spec = importlib.util.spec_from_file_location("moodboard_check", path)
        if spec is None or spec.loader is None:  # pragma: no cover - not a file
            raise AssertionError(f"cannot import {path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_attribute_at_the_start_of_a_line_is_caught(self) -> None:
        gate = self._gate()
        # the old tuple held " href=" with a leading space, so this passed
        doctored = '<html><body><div class="ref">\nhref="https://evil.example/x.css"\n</div></body></html>'
        self.assertEqual([m.group(1) for m in gate.FORBIDDEN_ATTR.finditer(doctored)], ["href"])

    def test_a_data_uri_is_not_a_reference(self) -> None:
        gate = self._gate()
        self.assertEqual(list(gate.FORBIDDEN_ATTR.finditer('<img src="data:image/svg+xml,<svg/>">')), [])

    def test_the_modal_claim_needs_the_machinery_not_the_word(self) -> None:
        # the gate reads the editor source; these are the three shapes it needs
        src = (ROOT / "moodboard" / "editor.js").read_text(encoding="utf-8")
        self.assertIn('aria-modal', src)
        self.assertIn("function trapFocus", src)
        self.assertTrue('setAttribute("inert"' in src or ".inert =" in src)


class TheGateNamesEverythingItSaw(unittest.TestCase):
    """`scripts/check_repo.py` reports every phase, not just the first to complain.

    `MANIFEST.sha256` is what makes a published tree provable: every claimed file
    is a hash the publisher wrote, so an edit after the publish is a named
    failure. A gate that returns the moment the scan finds something lets an
    attacker plant a harmless line — a home path — and hide the unsigned edit
    behind it, which is a gate the attacker steers. The check reads `git ls-files`
    and its own directory, so the scenario is a scratch repo holding a copy of
    the shipped script, in either layout.
    """

    # Assembled from parts: the published copy of this test must not itself
    # carry the string the gate refuses.
    HOME_PROBE = "/" + "Users" + "/hostile"

    def _script(self) -> Path:
        for candidate in (
            ROOT / "moodboard" / "scripts" / "check_repo.py",
            ROOT / "scripts" / "check_repo.py",
        ):
            if candidate.is_file():
                return candidate
        raise AssertionError("check_repo.py is in neither layout")

    def _scratch(self, files: dict[str, str], claimed: dict[str, str]) -> Path:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "scripts").mkdir()
        shutil.copy2(self._script(), root / "scripts" / "check_repo.py")
        for name, text in files.items():
            (root / name).write_text(text, encoding="utf-8")
        manifest = "".join(
            f"{hashlib.sha256(text.encode()).hexdigest()}  {name}\n"
            for name, text in claimed.items()
        )
        (root / "MANIFEST.sha256").write_text(manifest, encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=root, check=True, capture_output=True)
        subprocess.run(
            ["git", "add", *files, "MANIFEST.sha256"],
            cwd=root,
            check=True,
            capture_output=True,
        )
        return root

    def _run(self, root: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "scripts/check_repo.py"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def test_a_scan_finding_does_not_hide_an_unsigned_edit(self) -> None:
        home = f"{self.HOME_PROBE}/probe\n"
        root = self._scratch(
            files={"signed.md": "shipped\n", "edited.md": "signed\n", "home.md": home},
            claimed={"signed.md": "shipped\n", "edited.md": "signed\n", "home.md": home},
        )
        # Edited after the publish: the manifest still holds the old hash.
        (root / "edited.md").write_text("edited after publish\n", encoding="utf-8")
        run = self._run(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn(f"home.md: absolute home path {self.HOME_PROBE!r}", run.stdout)
        self.assertIn("edited.md: hash differs from MANIFEST.sha256", run.stdout)
        self.assertIn("2 finding(s) in 4 tracked file(s).", run.stderr)
        self.assertNotIn("signed.md", run.stdout.split("FAIL")[-1])

    def test_a_clean_tree_says_what_it_checked(self) -> None:
        root = self._scratch(files={"signed.md": "shipped\n"}, claimed={"signed.md": "shipped\n"})
        run = self._run(root)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("2 tracked files, nothing that must not be published.", run.stdout)
        self.assertIn("1 of them match MANIFEST.sha256", run.stdout)


class SpecGateParity(Fixture):
    """The spec's check table has to name every check the gate runs.

    A use-trial given only the docs found the table listing thirteen of the
    sixteen checks: `a11y`, `neutral` and `neutral-editor` were enforced, and
    could fail a board with exit 3, while nothing told the reader what they
    measured — so a red pipeline pointed at a check with no documented meaning.
    A table presented as the contract is only trustworthy if a command compares
    it with the gate; prose rot is invisible to every other test here.
    """

    def _documented(self) -> set[str]:
        docs = ROOT / "docs"
        for name in ("moodboard-spec.md", "spec.md"):
            spec = docs / name
            if spec.exists():
                break
        else:  # pragma: no cover - the spec is the artefact under test
            self.fail("no spec under docs/")
        text = spec.read_text(encoding="utf-8")
        start = text.index("### 15.1")
        end = text.index("### 15.2", start)
        return set(re.findall(r"^\|\s*`([a-z0-9-]+)`\s*\|", text[start:end], re.M))

    def test_every_gate_check_is_in_the_spec_table(self) -> None:
        report = checkmod.check(self.board)
        ran = {str(c["check"]) for c in report.checks}
        documented = self._documented()
        self.assertEqual(documented - ran, set(), "the spec documents a check the gate never runs")
        self.assertEqual(ran - documented, set(), "the gate runs a check the spec never names")


class TheWorkflowGatesTheTeamsOwnBoards(unittest.TestCase):
    """The shipped CI watched `examples/**` and never `boards/**`.

    A production trial kept 120 boards in `boards/`, all of them outside the
    workflow's path filter: a pull request that broke one of them got a green
    tick from a job that never opened the file. The two halves of that are
    tested here — the trigger, and the step that does the work — by running the
    step's own shell against a good board and a broken one.
    """

    workflow = ROOT / ".github" / "workflows" / "boards.yml"

    def _paths_block(self) -> str:
        text = self.workflow.read_text(encoding="utf-8")
        start = text.index("paths:")
        end = text.index("workflow_dispatch:", start)
        return text[start:end]

    def _step_body(self, name: str) -> str:
        text = self.workflow.read_text(encoding="utf-8")
        head = text.index(f"- name: {name}")
        run = text.index("run: |", head)
        body = []
        for line in text[run:].splitlines()[1:]:
            if line.strip() and not line.startswith(" " * 10):
                break
            body.append(line[10:] if line.startswith(" " * 10) else line)
        return "\n".join(body).strip() + "\n"

    def test_a_change_to_a_team_board_starts_the_workflow(self) -> None:
        block = self._paths_block()
        self.assertIn('"boards/**"', block, "a board change would not trigger the workflow")
        self.assertIn('"design/**"', block, "a profile change would not trigger the workflow")

    def test_codeowners_own_the_teams_boards(self) -> None:
        text = (ROOT / ".github" / "CODEOWNERS").read_text(encoding="utf-8")
        owned = {}
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0].startswith("/"):
                owned[parts[0]] = parts[1]
        self.assertIn("/boards/", owned, "no one is asked to review a team board change")
        self.assertIn("/design/", owned, "no one is asked to review a profile change")
        self.assertEqual(owned["/boards/"], owned["/moodboard/"], "boards and tools need the same owner")

    def test_the_step_fails_a_broken_board_and_passes_a_good_one(self) -> None:
        body = self._step_body("the boards in boards/")
        good = ROOT / "examples" / "studio" / "boards" / "invitation.mood"
        with tempfile.TemporaryDirectory(prefix="ci-boards-") as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "moodboard").symlink_to(ROOT / "moodboard")
            boards = tmp_path / "boards" / "nested"
            boards.mkdir(parents=True)
            shutil.copy2(good, boards / "good.mood")
            (tmp_path / "boards" / "broken.mood").write_text(
                "mood/9 not-a-board\n", encoding="utf-8")

            broken = subprocess.run(["bash", "-c", body], cwd=tmp_path, text=True,
                                    capture_output=True, timeout=120)
            self.assertEqual(broken.returncode, 3,
                             f"the step passed a broken board:\n{broken.stdout}{broken.stderr}")
            self.assertIn("boards/broken.mood", broken.stdout)
            self.assertIn("ok   boards/nested/good.mood", broken.stdout)

            (tmp_path / "boards" / "broken.mood").unlink()
            clean = subprocess.run(["bash", "-c", body], cwd=tmp_path, text=True,
                                   capture_output=True, timeout=120)
            self.assertEqual(clean.returncode, 0,
                             f"the step failed a good board:\n{clean.stdout}{clean.stderr}")
            self.assertIn("1 board(s) checked", clean.stdout)

    def test_the_step_finds_boards_without_a_glob(self) -> None:
        # `shopt -s globstar` is bash 4. On the macOS shell this repository is
        # edited on, bash 3.2 prints "invalid shell option name", expands
        # nothing, and exits 0 — a step that checks zero boards and reports
        # success. The test above would catch that on a Mac, but only while
        # someone runs it there; CI's bash 5 would expand the glob happily.
        # This one pins the mechanism instead of the symptom.
        body = self._step_body("the boards in boards/")
        self.assertNotIn("globstar", body, "the step depends on a bash 4 glob")
        self.assertIn("find boards -type f -name '*.mood'", body,
                      "the step no longer walks boards/ with find")


class TheQuickstartNamesItsRoot(unittest.TestCase):
    """Trial 1 ran the first command in an empty directory and got exit 2.

    The page used to promise it worked "in an empty directory"; `check_docs.py`
    never tested that — it replays the page inside a copy of the whole tree. The
    claim now matches what is actually proven.
    """

    def test_it_asks_for_a_clone_and_not_an_empty_directory(self) -> None:
        text = (ROOT / "docs" / "quickstart.md").read_text(encoding="utf-8")
        self.assertNotIn("in an empty directory", text,
                         "the quickstart claims a location nothing tests")
        self.assertIn("from the root of a clone of this repo", text,
                      "the quickstart no longer says where to run the commands")


if __name__ == "__main__":
    unittest.main()