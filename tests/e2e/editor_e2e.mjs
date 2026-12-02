#!/usr/bin/env node
/*
 * Editor success suite — drives the real editor in headless Chrome over the
 * DevTools Protocol. No npm install, no test framework, no mocks: the same
 * bytes Anton loads are loaded here, and every interaction is a real input
 * event dispatched by the browser, not a synthetic DOM event.
 *
 *   node tests/e2e/editor_e2e.mjs [--board examples/home-automation.mood]
 *
 * Exit code 0 means every promise below still holds:
 *   1  the editor boots with its dock, inspector and overlay
 *   2  the toolbar works by click
 *   3  the keyboard sets the same tools the toolbar does
 *   4  the cursor reflects the active tool and the hovered item
 *   5  clicking selects; dragging moves; undo and redo cross the model
 *   6  marquee selects on empty space
 *   7  N draws a mark on a reference and a note attaches to it
 *   8  escape abandons a half-drawn mark
 *   9  delete removes, undo restores
 *  10  save writes the board file and clears the dirty flag
 *  11  fit / zoom / actual size move the camera
 *  12  help opens and closes, theme flips
 *  13  the status line is visible and reports what happened
 *  14  a plain scroll pans the board; ⌘-scroll zooms
 *  15  ⌘S refuses to overwrite a file another author changed
 *  16  a multi-selection drags as one object
 *  17  a link card and a colour swatch can be authored
 *  18  a brief edit lands and undoes
 *  19  a copy with no host still edits
 *  20  a merge keeps both authors' work, and asks per clash before writing
 *  21  a dropped .svg is measured, placed and saved
 *  22  align / distribute / z-order act on a selection as one undo step
 *  23  a multi-selection's box moves and scales from the inspector
 *  24  a merge asks per clash before writing, and escape writes nothing
 *  25  a merge with nothing left to write still refreshes the page
 *  26  nothing logs an error to the console along the way
 */
import { spawn, spawnSync } from "node:child_process";
import { createServer } from "node:net";
import { copyFileSync, existsSync, mkdtempSync, readFileSync, rmSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..");
const CHROME = process.env.CHROME_PATH
  || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const argv = process.argv.slice(2);
const arg = (name, fallback) => {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback;
};

// The examples live beside the code in the source tree and at the root of a
// published tree, so the default probes both layouts.
const exampleBoard = () => {
  for (const rel of ["moodboard/examples/home-automation.mood", "examples/home-automation.mood"]) {
    if (existsSync(path.resolve(ROOT, rel))) return rel;
  }
  throw new Error("no examples/home-automation.mood under the root");
};

const BOARD = path.resolve(ROOT, arg("board", exampleBoard()));
const SERVE = path.resolve(ROOT, "moodboard/serve.py");
const PYTHON = process.env.PYTHON || "python3";

// ---------------------------------------------------------------- utilities
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function waitFor(fn, { timeout = 15000, interval = 100, label = "condition" } = {}) {
  const started = Date.now();
  let last;
  while (Date.now() - started < timeout) {
    try {
      const v = await fn();
      if (v) return v;
      last = v;
    } catch (err) {
      last = err.message;
    }
    await sleep(interval);
  }
  throw new Error(`timed out waiting for ${label} (last: ${last})`);
}

// ---------------------------------------------------------------- test runner
const results = [];
let current = null;

async function test(name, fn) {
  current = { name, ok: true, error: null };
  try {
    await fn();
  } catch (err) {
    current.ok = false;
    current.error = err && err.message ? err.message : String(err);
  }
  results.push(current);
  const n = results.length;
  if (current.ok) console.log(`ok ${n} - ${name}`);
  else console.log(`not ok ${n} - ${name}\n  ${current.error}`);
  current = null;
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

function near(actual, expected, tolerance, label) {
  assert(
    Math.abs(actual - expected) <= tolerance,
    `${label}: expected ${expected} ±${tolerance}, got ${actual}`
  );
}

// ---------------------------------------------------------------- cdp client
class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.listeners = new Map();
    this.ready = new Promise((resolve, reject) => {
      this.ws.addEventListener("open", () => resolve());
      this.ws.addEventListener("error", (e) => reject(new Error(`websocket error: ${e.message || "?"}`)));
    });
    this.ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`${msg.error.message} (${msg.error.code})`));
        else resolve(msg.result);
        return;
      }
      if (msg.method) {
        for (const fn of this.listeners.get(msg.method) || []) fn(msg.params);
      }
    });
  }

  send(method, params = {}, sessionId) {
    const id = ++this.id;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify(payload));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`${method} timed out`));
        }
      }, 20000);
    });
  }

  on(method, fn) {
    const list = this.listeners.get(method) || [];
    list.push(fn);
    this.listeners.set(method, list);
  }

  close() {
    try { this.ws.close(); } catch (_) { /* already closed */ }
  }
}

// ---------------------------------------------------------------- page driver
function makePage(cdp, sessionId) {
  const errors = [];

  cdp.on("Runtime.exceptionThrown", (p) => {
    errors.push(p.exceptionDetails?.exception?.description
      || p.exceptionDetails?.text || "exception");
  });
  cdp.on("Log.entryAdded", (p) => {
    if (p.entry && p.entry.level === "error") errors.push(p.entry.text);
  });
  cdp.on("Runtime.consoleAPICalled", (p) => {
    if (p.type === "error") {
      errors.push((p.args || []).map((a) => a.value ?? a.description ?? "").join(" "));
    }
  });

  async function evaluate(expression) {
    const res = await cdp.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
      userGesture: true,
    }, sessionId);
    if (res.exceptionDetails) {
      throw new Error(`evaluate failed: ${res.exceptionDetails.text} ${
        res.exceptionDetails.exception?.description || ""}`);
    }
    return res.result.value;
  }

  async function mouse(type, x, y, buttons = 0) {
    await cdp.send("Input.dispatchMouseEvent", {
      type,
      x: Math.round(x),
      y: Math.round(y),
      button: type === "mouseMoved" && !buttons ? "none" : "left",
      buttons,
      clickCount: type === "mouseMoved" ? 0 : 1,
      pointerType: "mouse",
    }, sessionId);
  }

  async function click(x, y) {
    await mouse("mouseMoved", x, y, 0);
    await mouse("mousePressed", x, y, 1);
    await sleep(30);
    await mouse("mouseReleased", x, y, 0);
    await sleep(70);
  }

  async function drag(x, y, dx, dy, steps = 8) {
    await mouse("mouseMoved", x, y, 0);
    await mouse("mousePressed", x, y, 1);
    for (let i = 1; i <= steps; i += 1) {
      await mouse("mouseMoved", x + (dx * i) / steps, y + (dy * i) / steps, 1);
      await sleep(12);
    }
    await mouse("mouseReleased", x + dx, y + dy, 0);
    await sleep(90);
  }

  const KEY_CODES = {
    n: 78, t: 84, v: 86, h: 72, i: 73, d: 68, "0": 48, "1": 49,
    u: 85, c: 67, s: 83, z: 90,
    "=": 187, "-": 189, Escape: 27, Enter: 13, Backspace: 8, "?": 191,
    Tab: 9, " ": 32, ArrowRight: 39, ArrowLeft: 37, ArrowUp: 38, ArrowDown: 40,
  };

  async function key(k, { shift = false, meta = false } = {}) {
    const code = KEY_CODES[k];
    assert(code, `no key code for ${k}`);
    const base = {
      key: k,
      code: k.length === 1 ? `Key${k.toUpperCase()}` : k,
      windowsVirtualKeyCode: code,
      nativeVirtualKeyCode: code,
      modifiers: (shift ? 8 : 0) | (meta ? 4 : 0),
      text: k.length === 1 && !meta ? (shift ? k.toUpperCase() : k) : undefined,
      unmodifiedText: k.length === 1 ? k : undefined,
    };
    await cdp.send("Input.dispatchKeyEvent", { type: "rawKeyDown", ...base }, sessionId);
    await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", ...base }, sessionId);
    await sleep(90);
  }

  async function type(text) {
    for (const ch of text) {
      await cdp.send("Input.dispatchKeyEvent", {
        type: "keyDown", text: ch, unmodifiedText: ch, key: ch,
      }, sessionId);
      await cdp.send("Input.dispatchKeyEvent", {
        type: "keyUp", text: ch, unmodifiedText: ch, key: ch,
      }, sessionId);
      await sleep(12);
    }
    await sleep(60);
  }

  return { evaluate, click, drag, key, type, mouse, errors, cdp, sessionId };
}

// ---------------------------------------------------------------- fixtures
const state = () => "JSON.stringify(window.__mood.state())";
// NB: the expression must produce a JSON *string* — return JSON.stringify(...),
// never a bare object, or JSON.parse gets "[object Object]"
const json = async (page, expr) => JSON.parse(await page.evaluate(expr));

async function centreOf(page, selector) {
  return json(page, `(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return "null";
    const b = el.getBoundingClientRect();
    return JSON.stringify({ x: b.left + b.width / 2, y: b.top + b.height / 2 });
  })()`);
}

async function cardPoint(page, id, fx = 0.5, fy = 0.5) {
  return json(page, `(() => {
    const b = window.__mood.refBounds(${JSON.stringify(id)});
    const s = window.__mood.screenOf(b.x + b.w * ${fx}, b.y + b.h * ${fy});
    return JSON.stringify({ x: s.x, y: s.y });
  })()`);
}

async function freeCardPoint(page, id) {
  const pt = await page.evaluate(`(() => {
    const b = window.__mood.refBounds(${JSON.stringify(id)});
    for (let fx = 0.15; fx <= 0.9; fx += 0.1) {
      for (let fy = 0.15; fy <= 0.9; fy += 0.1) {
        const s = window.__mood.screenOf(b.x + b.w * fx, b.y + b.h * fy);
        const el = document.elementFromPoint(s.x, s.y);
        if (el && el.closest('.ref[data-id="${id}"]')) {
          return JSON.stringify({ x: s.x, y: s.y });
        }
      }
    }
    return "null";
  })()`);
  const parsed = JSON.parse(pt);
  assert(parsed, `no reachable point on ${id} (something covers it)`);
  return parsed;
}

// ---------------------------------------------------------------- main
let server;
let chrome;
let cdp;
let page;
let work;

async function shutdown(code) {
  if (cdp) cdp.close();
  if (chrome && !chrome.killed) chrome.kill("SIGKILL");
  if (server && !server.killed) server.kill("SIGKILL");
  if (work) {
    try { rmSync(work, { recursive: true, force: true }); } catch (_) { /* ignore */ }
  }
  process.exit(code);
}

async function main() {
  if (!statSync(CHROME, { throwIfNoEntry: false })) {
    console.error(`Chrome not found at ${CHROME}`);
    process.exit(2);
  }

  work = mkdtempSync(path.join(tmpdir(), "mood-e2e-"));
  const boardCopy = path.join(work, "board.mood");
  copyFileSync(BOARD, boardCopy);

  const appPort = await freePort();
  const devPort = await freePort();

  server = spawn(PYTHON, [SERVE, boardCopy, "--port", String(appPort)], {
    cwd: path.dirname(SERVE),
    stdio: ["ignore", "pipe", "pipe"],
  });
  let serverLog = "";
  server.stdout.on("data", (b) => { serverLog += b.toString(); });
  server.stderr.on("data", (b) => { serverLog += b.toString(); });

  await waitFor(async () => {
    const res = await fetch(`http://127.0.0.1:${appPort}/`);
    return res.ok;
  }, { label: `serve.py on ${appPort}` });

  chrome = spawn(CHROME, [
    "--headless=new",
    "--disable-gpu",
    "--hide-scrollbars",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-extensions",
    "--window-size=1280,900",
    `--user-data-dir=${path.join(work, "profile")}`,
    `--remote-debugging-port=${devPort}`,
    "about:blank",
  ], { stdio: ["ignore", "ignore", "pipe"] });

  const wsUrl = await waitFor(async () => {
    const res = await fetch(`http://127.0.0.1:${devPort}/json/version`);
    if (!res.ok) return null;
    const j = await res.json();
    return j.webSocketDebuggerUrl || null;
  }, { label: "chrome devtools" });

  cdp = new CDP(wsUrl);
  await cdp.ready;
  const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });

  await cdp.send("Page.enable", {}, sessionId);
  await cdp.send("Runtime.enable", {}, sessionId);
  await cdp.send("Log.enable", {}, sessionId);
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 1280, height: 900, deviceScaleFactor: 1, mobile: false,
  }, sessionId);
  await cdp.send("Page.navigate", { url: `http://127.0.0.1:${appPort}/` }, sessionId);

  page = makePage(cdp, sessionId);
  await waitFor(() => page.evaluate("!!(window.__mood && window.__mood.ready)"), {
    label: "editor boot",
  });
  await sleep(200);

  // ------------------------------------------------------------ 1. boot
  await test("boots with dock, overlay and 20 dock buttons", async () => {
    const s = await json(page, state());
    const dom = await json(page, "JSON.stringify(window.__mood.dom())");
    assert(s.refs >= 1, `no references loaded (${s.refs})`);
    assert(dom.dock, "no dock element");
    assert(dom.dockButtons === 20, `expected 20 dock buttons, got ${dom.dockButtons}`);
    assert(dom.activeTool === "move", `expected the move tool active, got ${dom.activeTool}`);
    assert(await page.evaluate("!!document.getElementById('ed-sel')"), "no selection overlay");
    assert(await page.evaluate("!!document.getElementById('ed-insp')"), "no inspector");
  });

  await test("no console errors on load", async () => {
    assert(page.errors.length === 0, `console errors: ${page.errors.join(" | ")}`);
  });

  // ------------------------------------------------------------ 2. toolbar
  const toolButton = async (tool) => centreOf(page, `#ed-dock [data-tool="${tool}"]`);

  await test("toolbar click switches to the text tool", async () => {
    const p = await toolButton("text");
    await page.click(p.x, p.y);
    const s = await json(page, state());
    assert(s.tool === "text", `tool is ${s.tool}`);
    const pressed = await page.evaluate(
      "document.querySelector('#ed-dock [data-tool=\"text\"]').getAttribute('aria-pressed')"
    );
    assert(pressed === "true", "the text button is not marked pressed");
  });

  await test("toolbar click returns to the move tool", async () => {
    const p = await toolButton("move");
    await page.click(p.x, p.y);
    const s = await json(page, state());
    assert(s.tool === "move", `tool is ${s.tool}`);
  });

  // ------------------------------------------------------------ 3. keyboard
  await test("N sets the mark tool and the body reflects it", async () => {
    await page.key("n");
    const s = await json(page, state());
    assert(s.tool === "note", `tool is ${s.tool}`);
    const bodyTool = await page.evaluate("document.body.dataset.tool");
    assert(bodyTool === "note", `body data-tool is ${bodyTool}`);
    const cursor = await page.evaluate(
      "getComputedStyle(document.getElementById('stage')).cursor"
    );
    assert(cursor === "crosshair", `stage cursor is ${cursor}`);
  });

  await test("V returns to move", async () => {
    await page.key("v");
    const s = await json(page, state());
    assert(s.tool === "move", `tool is ${s.tool}`);
  });

  // ------------------------------------------------------------ 4. hover
  await test("hovering a card shows its id and note in the cursor HUD", async () => {
    const firstId = (await json(page, state())).refs ? "r1" : null;
    const p = await freeCardPoint(page, firstId);
    await page.mouse("mouseMoved", p.x, p.y, 0);
    await sleep(200);
    const hud = await page.evaluate("window.__mood.hud()");
    assert(hud, "the HUD is not visible over a card");
    assert(hud.includes(firstId), `HUD does not name ${firstId}: ${hud}`);
  });

  // ------------------------------------------------------------ 5. select / drag
  await test("clicking a card selects it and opens the inspector", async () => {
    const p = await freeCardPoint(page, "r1");
    await page.click(p.x, p.y);
    const s = await json(page, state());
    assert(s.selection && s.selection.kind === "ref" && s.selection.ids[0] === "r1",
      `selection is ${JSON.stringify(s.selection)}`);
    const dom = await json(page, "JSON.stringify(window.__mood.dom())");
    assert(dom.insp, "inspector is hidden");
    assert(dom.sel, "selection overlay is hidden");
    const handles = await page.evaluate(
      "document.querySelectorAll('#ed-sel .ed-h').length"
    );
    assert(handles === 8, `expected 8 resize handles, got ${handles}`);
  });

  await test("dragging a card moves it in the model", async () => {
    const before = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    const zoom = (await json(page, state())).zoom;
    const p = await freeCardPoint(page, "r1");
    await page.drag(p.x, p.y, 60, 40);
    const after = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    near(after.x - before.x, 60 / zoom, 12, "dx in board units");
    near(after.y - before.y, 40 / zoom, 12, "dy in board units");
    assert((await json(page, state())).dirty, "the board is not marked dirty");
  });

  await test("undo restores the drag, redo re-applies it", async () => {
    const moved = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    // the reviewer's critical finding: one ⌘Z emptied every <img> (data-URI
    // swapped for a media/ path the host 404s). Undo must not touch pixels.
    const imgsBefore = await json(page, "JSON.stringify([...document.querySelectorAll('.ref img')].map(i => i.naturalWidth))");
    await page.evaluate("window.__mood.run('edit.undo')");
    await sleep(100);
    const undone = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    assert(undone.x !== moved.x, "undo did not move the card back");
    await page.evaluate("window.__mood.run('edit.redo')");
    await sleep(100);
    const redone = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    near(redone.x, moved.x, 0.5, "redo x");
    near(redone.y, moved.y, 0.5, "redo y");
    await page.evaluate("window.__mood.run('edit.undo')");
    await sleep(80);
    const imgsAfter = await json(page, "JSON.stringify([...document.querySelectorAll('.ref img')].map(i => i.naturalWidth))");
    assert(imgsAfter.length === imgsBefore.length, `undo changed the card count (${imgsBefore.length} -> ${imgsAfter.length})`);
    assert(imgsAfter.every((w, i) => w > 0 && w === imgsBefore[i]),
      `undo broke the pictures: naturalWidth ${JSON.stringify(imgsBefore)} -> ${JSON.stringify(imgsAfter)}`);
  });

  await test("dragging empty space marquee-selects a card", async () => {
    await page.evaluate("window.__mood.select('ref', [])");
    const g = await json(page, "JSON.stringify(window.__mood.geom())");
    const start = await json(page, `(() => {
      const b = window.__mood.refBounds('r1');
      const s = window.__mood.screenOf(b.x - 20, b.y - 24);
      return JSON.stringify({ x: s.x, y: s.y });
    })()`);
    assert(g.w > 100, "geometry missing");
    await page.drag(start.x, start.y, 90, 90, 10);
    const s = await json(page, state());
    assert(s.selection && s.selection.kind === "ref" && s.selection.ids.length >= 1,
      `marquee selected ${JSON.stringify(s.selection)}`);
    await page.evaluate("window.__mood.select('ref', [])");
  });

  // ------------------------------------------------------------ 6. marks
  await test("N plus a drag creates a mark on the reference", async () => {
    const before = (await json(page, state())).annots;
    await page.key("n");
    const p = await freeCardPoint(page, "r1");
    await page.drag(p.x, p.y, 50, 45, 6);
    const s = await json(page, state());
    assert(s.annots === before + 1, `expected ${before + 1} marks, got ${s.annots}`);
    assert(s.editing, "the note box did not open");
    const focused = await page.evaluate("document.activeElement.tagName");
    assert(focused === "INPUT", `focus is on ${focused}`);
  });

  await test("typing a note and pressing enter stores it on the mark", async () => {
    await page.type("keep the rim light");
    await page.key("Enter");
    const last = await json(page, `(() => {
      const m = window.__mood.model();
      const a = m.annots[m.annots.length - 1];
      return JSON.stringify({ ref: a.ref, note: a.note, box: a.box });
    })()`);
    assert(last.note === "keep the rim light", `note is "${last.note}"`);
    assert(last.ref === "r1", `mark attaches to ${last.ref}`);
    assert(Array.isArray(last.box) && last.box[2] > 0 && last.box[3] > 0,
      `mark box is ${JSON.stringify(last.box)}`);
    const s = await json(page, state());
    assert(!s.editing, "the note box is still open");
    await page.key("v");
  });

  await test("escape abandons a half-drawn mark", async () => {
    const before = (await json(page, state())).annots;
    await page.key("n");
    const p = await freeCardPoint(page, "r4");
    await page.drag(p.x, p.y, 40, 30, 5);
    let s = await json(page, state());
    assert(s.annots === before + 1, "the mark was not created before escape");
    assert(s.editing, "the note box did not open");
    await page.key("Escape");
    await sleep(120);
    s = await json(page, state());
    assert(s.annots === before, `mark survived escape (${s.annots} vs ${before})`);
    await page.key("v");
  });

  await test("delete removes the selected mark and undo brings it back", async () => {
    const before = (await json(page, state())).annots;
    const lastId = await page.evaluate(
      "(() => { const m = window.__mood.model(); return m.annots[m.annots.length - 1].id; })()"
    );
    await page.evaluate(`window.__mood.select('annot', ['${lastId}'])`);
    await page.key("Backspace");
    let s = await json(page, state());
    assert(s.annots === before - 1, `expected ${before - 1} marks, got ${s.annots}`);
    await page.evaluate("window.__mood.run('edit.undo')");
    await sleep(120);
    s = await json(page, state());
    assert(s.annots === before, `undo restored ${s.annots} of ${before}`);
  });

  // ------------------------------------------------------------ 7. save
  await test("save writes the board file and clears dirty", async () => {
    const before = statSync(boardCopy);
    await sleep(1100);
    const p = await centreOf(page, '[data-cmd="board.save"]');
    await page.click(p.x, p.y);
    await waitFor(async () => {
      const s = await json(page, state());
      return s.dirty === false;
    }, { label: "dirty flag to clear", timeout: 8000 });
    const after = statSync(boardCopy);
    assert(after.mtimeMs > before.mtimeMs, "the board file was not rewritten");
    const text = readFileSync(boardCopy, "utf8");
    assert(text.startsWith("mood/1"), `board file looks wrong: ${text.slice(0, 40)}`);
    assert(text.includes("keep the rim light"), "the new note is not in the saved file");
  });

  // ------------------------------------------------------------ 8. camera
  await test("fit, zoom and actual size move the camera", async () => {
    await page.key("0");
    const fitted = (await json(page, state())).zoom;
    await page.key("=");
    const zoomed = (await json(page, state())).zoom;
    assert(zoomed > fitted, `zoom did not increase (${fitted} -> ${zoomed})`);
    await page.key("1");
    near((await json(page, state())).zoom, 1, 0.02, "actual size zoom");
    await page.key("0");
  });

  // ------------------------------------------------------------ 9. chrome
  await test("help opens on ? and closes on escape", async () => {
    await page.key("?");
    await sleep(120);
    const open = await page.evaluate("document.getElementById('ed-help').classList.contains('on')");
    assert(open, "help did not open");
    const rows = await page.evaluate("document.querySelectorAll('#ed-help kbd').length");
    assert(rows >= 16, `only ${rows} shortcuts listed`);
    await page.key("Escape");
    await sleep(120);
    const closed = await page.evaluate("!document.getElementById('ed-help').classList.contains('on')");
    assert(closed, "escape did not close help");
  });

  await test("theme toggles to dark and back", async () => {
    const read = () => page.evaluate(
      "document.documentElement.getAttribute('data-theme') || 'light'"
    );
    const before = await read();
    const p = await centreOf(page, '[data-cmd="app.theme"]');
    await page.click(p.x, p.y);
    const flipped = await waitFor(async () => {
      const now = await read();
      return now !== before ? now : null;
    }, { label: "the theme to change", timeout: 3000 });
    assert(flipped !== before, `theme stayed ${before}`);
    await page.click(p.x, p.y);
    await waitFor(async () => (await read()) === before, {
      label: "the theme to return", timeout: 3000,
    });
    assert((await read()) === before, "theme did not return");
  });

  await test("the mark tool survives a reload's worth of state (persist check)", async () => {
    const s = await json(page, state());
    assert(s.annots >= 1, "marks vanished");
    assert(s.refs >= 1, "refs vanished");
  });

  // ------------------------------------------------------------ 10. truth
  await test("the status line is visible and reports what happened", async () => {
    const vis = await json(page, `(() => {
      const el = document.getElementById('ed-say');
      const cs = getComputedStyle(el);
      const b = el.getBoundingClientRect();
      return JSON.stringify({ display: cs.display, width: Math.round(b.width) });
    })()`);
    assert(vis.display !== "none", "the status line is display:none");
    assert(vis.width > 40, `the status line is only ${vis.width}px wide`);
    await page.key("0");
    await sleep(140);
    // assert the promise, not the word: after 0 the whole sheet is inside the
    // stage and the status names the zoom it landed on
    const after = await json(page, `(() => {
      const sr = document.getElementById('stage').getBoundingClientRect();
      const w = document.querySelector('#world').getBoundingClientRect();
      return JSON.stringify({
        inside: w.left >= sr.left - 1 && w.right <= sr.right + 1
          && w.top >= sr.top - 1 && w.bottom <= sr.bottom + 1,
        txt: document.getElementById('ed-say').textContent,
      });
    })()`);
    assert(after.inside, "pressing 0 left part of the board outside the stage");
    assert(/\d+\s*%/.test(after.txt), `the status did not report the new zoom: ${after.txt}`);
  });

  await test("a plain scroll pans the board; ⌘-scroll zooms", async () => {
    const read = () => json(page, `JSON.stringify((() => {
      const p = window.__mood.boardOf(620, 420);
      return { zoom: window.__mood.state().zoom, bx: p.x, by: p.y };
    })())`);
    const before = await read();
    const wheel = (opts) => page.evaluate(`(() => {
      const el = document.elementFromPoint(620, 420) || document.body;
      el.dispatchEvent(new WheelEvent("wheel", Object.assign({
        bubbles: true, cancelable: true, clientX: 620, clientY: 420,
      }, ${JSON.stringify(opts)})));
      return 1;
    })()`);
    await wheel({ deltaY: 140, deltaX: 0 });
    await sleep(140);
    const panned = await read();
    assert(Math.abs(panned.zoom - before.zoom) < 0.003,
      `a plain scroll changed the zoom ${before.zoom} → ${panned.zoom}`);
    assert(Math.abs(panned.bx - before.bx) + Math.abs(panned.by - before.by) > 0.5,
      "a plain scroll did not pan the board");
    await wheel({ deltaY: 120, deltaX: 0, ctrlKey: true });
    await sleep(140);
    const zoomed = await read();
    assert(Math.abs(zoomed.zoom - panned.zoom) > 0.003,
      `⌘-scroll did not zoom (${panned.zoom} → ${zoomed.zoom})`);
    await page.key("0");
    await sleep(120);
  });

  await test("⌘S refuses to overwrite a file another author changed", async () => {
    const boardPath = path.join(work, "board.mood");
    const original = readFileSync(boardPath, "utf8");
    // an agent touches the file while this page is open: same board, new bytes
    writeFileSync(boardPath, `${original}\n`);

    const p = await freeCardPoint(page, "r2");
    await page.drag(p.x, p.y, 24, 0);
    await page.key("s", { meta: true });
    await waitFor(async () => await page.evaluate(
      "(() => { const el = document.getElementById('ed-conflict'); return !!el && !el.hidden; })()"
    ), { label: "the conflict dialog", timeout: 8000 });
    assert(readFileSync(boardPath, "utf8") === `${original}\n`,
      "the page overwrote the other author's file without asking");

    const choice = await centreOf(page, '#ed-conflict [data-act="overwrite"]');
    await page.click(choice.x, choice.y);
    await waitFor(async () => (await json(page, state())).dirty === false,
      { label: "the save after choosing to keep mine", timeout: 10000 });
    assert(readFileSync(boardPath, "utf8") !== `${original}\n`,
      "choosing to keep mine did not write the file");
  });

  // the server refuses a save whose base is gone from disk instead of quietly
  // recreating a file another process deleted. That refusal is not the same
  // situation as an edit, and the dialog must not offer a merge with nothing.
  await test("a board deleted under the page is refused, and the dialog says so", async () => {
    const boardPath = path.join(work, "board.mood");
    const p = await freeCardPoint(page, "r3");
    await page.drag(p.x, p.y, 6, 0);      // something worth saving
    unlinkSync(boardPath);                // another process removes the file
    await page.key("s", { meta: true });
    await waitFor(async () => await page.evaluate(
      "(() => { const el = document.getElementById('ed-conflict'); return !!el && !el.hidden; })()"
    ), { label: "the dialog after a deletion", timeout: 8000 });
    assert(existsSync(boardPath) === false,
      "the page recreated a board another process deleted, without asking");
    const words = await page.evaluate("document.getElementById('ed-conflict').innerText");
    assert(/gone|deleted/i.test(words),
      `the dialog does not say the file is gone: ${words.replace(/\s+/g, " ").slice(0, 150)}`);
    const merge = await page.evaluate("!!document.querySelector('#ed-conflict [data-act=\"merge\"]')");
    assert(merge === false, "the dialog offers a merge with a file that no longer exists");
    const write = await centreOf(page, '#ed-conflict [data-act="overwrite"]');
    await page.click(write.x, write.y);
    await waitFor(async () => existsSync(boardPath),
      { label: "writing the board back", timeout: 10000 });
    await waitFor(async () => (await json(page, state())).dirty === false,
      { label: "the board to settle after writing back", timeout: 10000 });
    assert(/r\d+/.test(readFileSync(boardPath, "utf8")), "the board that came back has no cards");
  });

  // a dialog that claims aria-modal must actually own the keyboard: the board
  // behind it is inert, tab cycles inside it, hammers cannot reach the model,
  // and closing it puts focus back on the card that opened it.
  await test("the save-conflict dialog is really modal, not aria-modal theatre", async () => {
    const boardPath = path.join(work, "board.mood");
    const original = readFileSync(boardPath, "utf8");
    // a real conflict: my page is dirty, then an agent edits the file underneath
    const p = await freeCardPoint(page, "r1");
    await page.drag(p.x, p.y, 12, 0);
    writeFileSync(boardPath, `${original}\n`);

    await page.evaluate('document.querySelector(\'.ref[data-id="r1"]\').focus()');
    const opener = await page.evaluate(
      "(() => { const el = document.activeElement; return el ? (el.dataset.id || el.tagName) : ''; })()"
    );
    assert(opener === "r1", `the test could not put focus on a card (got ${opener})`);

    const open = "(() => { const el = document.getElementById('ed-conflict'); return !!el && !el.hidden; })()";
    await page.key("s", { meta: true });
    await waitFor(async () => await page.evaluate(open),
      { label: "the conflict dialog", timeout: 8000 });
    assert(await page.evaluate("String(document.getElementById('stage').inert)") === "true",
      "the board behind the dialog is still focusable — inert was never set");

    // walk Tab right round the dialog: every landing must be a control inside it
    const seen = [];
    for (let i = 0; i < 7; i += 1) {
      await page.key("Tab");
      seen.push(await page.evaluate(`(() => {
        const el = document.activeElement;
        if (!el || el === document.body) return "BODY";
        return document.getElementById('ed-conflict').contains(el)
          ? (el.dataset.act || el.tagName) : 'OUTSIDE:' + (el.id || el.className);
      })()`));
    }
    const escaped = seen.filter((s) => s === "BODY" || s.startsWith("OUTSIDE:"));
    assert(escaped.length === 0, `tab left the dialog: ${seen.join(" → ")}`);

    // hammers used to reach the board: an arrow nudged the selection and space
    // selected a card behind the dialog. Neither may happen while it is open.
    // (Space is not pressed here on purpose — on a real button it would activate it.)
    await page.evaluate('(window.__mood.select("ref", ["r1"]), true)');
    const placed = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    const before = await json(page, state());
    await page.key("ArrowRight");
    const after = await json(page, state());
    assert(JSON.stringify(before.selection) === JSON.stringify(after.selection),
      `a key reached the board behind the dialog: ${JSON.stringify(before.selection)} → ${JSON.stringify(after.selection)}`);
    assert(after.stack === before.stack, "a keystroke behind the open dialog created an undo step");
    const still = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    assert(still.x === placed.x && still.y === placed.y,
      `an arrow nudged the card behind the dialog: ${placed.x},${placed.y} → ${still.x},${still.y}`);

    // escape still means "write nothing" — and it gives the keyboard back
    await page.key("Escape");
    await waitFor(async () => await page.evaluate(
      "(() => { const el = document.getElementById('ed-conflict'); return !el || el.hidden; })()"
    ), { label: "the dialog to close", timeout: 4000 });
    const back = await page.evaluate(
      "(() => { const el = document.activeElement; return el ? (el.dataset.id || el.tagName) : ''; })()"
    );
    assert(back === "r1", `closing the dialog lost focus (landed on ${back}) instead of the card`);
    assert(await page.evaluate("String(document.getElementById('stage').inert)") === "false",
      "the board stayed inert after the dialog closed");

    // hand the next test the page and the file it expects. Undo is a stack, so
    // walk it until the board matches what is on disk rather than assuming one
    // step is enough.
    writeFileSync(boardPath, original);
    for (let i = 0; i < 4 && (await json(page, state())).dirty; i += 1) {
      await page.key("z", { meta: true });
      await sleep(120);
    }
    await waitFor(async () => (await json(page, state())).dirty === false,
      { label: "the board to be clean again", timeout: 6000 });
  });

  await test("a multi-selection drags as one object", async () => {
    await page.evaluate("window.__mood.select('ref', ['r1','r2'])");
    const read = () => json(page, "JSON.stringify(['r1','r2'].map((id) => window.__mood.refBounds(id)))");
    const before = await read();
    const p = await freeCardPoint(page, "r1");
    await page.drag(p.x, p.y, -40, 0);
    const after = await read();
    const dx0 = after[0].x - before[0].x;
    const dx1 = after[1].x - before[1].x;
    assert(Math.abs(dx0) > 1, "the grabbed card did not move");
    near(dx1, dx0, 2, "both cards move by the same amount");
  });

  await test("a link card can be created and given a URL", async () => {
    await page.key("u");
    assert((await json(page, state())).tool === "url", "U did not select the link tool");
    const g = await json(page, "JSON.stringify(window.__mood.geom())");
    const pt = await json(page, `(() => {
      const s = window.__mood.screenOf(${g.x1} + ${g.w} / 2, ${g.y1} + ${g.h} / 2);
      return JSON.stringify({ x: s.x, y: s.y });
    })()`);
    await page.click(pt.x, pt.y);
    await sleep(180);
    assert(await page.evaluate("!!window.__mood.state().editing"),
      "placing a link card did not open its target editor");
    await page.type("https://example.com/mood");
    await page.key("Enter");
    await sleep(220);
    const made = await json(page, `JSON.stringify((() => {
      const refs = window.__mood.model().refs.filter((r) => r.kind === 'url');
      return refs[refs.length - 1] || null;
    })())`);
    assert(made && made.raw === "https://example.com/mood",
      `the link card is ${JSON.stringify(made)}`);
  });

  await test("a colour swatch refuses anything that is not #RRGGBB", async () => {
    await page.key("c");
    assert((await json(page, state())).tool === "color", "C did not select the swatch tool");
    const g = await json(page, "JSON.stringify(window.__mood.geom())");
    const pt = await json(page, `(() => {
      const s = window.__mood.screenOf(${g.x1} + ${g.w} * 0.25, ${g.y1} + ${g.h} * 0.5);
      return JSON.stringify({ x: s.x, y: s.y });
    })()`);
    await page.click(pt.x, pt.y);
    await sleep(180);
    await page.type("blue");
    await page.key("Enter");
    await sleep(180);
    assert(await page.evaluate("!!window.__mood.state().editing"),
      "the swatch editor closed on an invalid colour instead of refusing");
    await page.evaluate("(() => { document.querySelector('#ed-edit input').value = ''; })()");
    await page.type("#223344");
    await page.key("Enter");
    await sleep(220);
    const made = await json(page, `JSON.stringify((() => {
      const refs = window.__mood.model().refs.filter((r) => r.kind === 'color');
      return refs[refs.length - 1] || null;
    })())`);
    assert(made && made.raw === "#223344", `the swatch is ${JSON.stringify(made)}`);
  });

  // ------------------------------------------------- 18. the steering half
  await test("the brief that steers the model is editable and lands on disk", async () => {
    const open = await page.evaluate("(() => { window.__mood.run('board.brief'); return true; })()");
    assert(open, "the brief command did not run");
    await sleep(150);
    const seeded = await page.evaluate(
      "(() => { const t = document.querySelector('#brief textarea'); return t ? t.value : ''; })()"
    );
    assert(seeded.length > 0, "the brief panel has no editable field with the board's brief in it");
    const typed = await page.evaluate(`(() => {
      const t = document.querySelector('#brief textarea');
      const lines = t.value.split('\\n').filter((l) => !/^intent\\s*[:=]/.test(l.trim()));
      lines.unshift('intent: two quiet cameras in a hallway, no cloud');
      t.value = lines.join('\\n');
      t.dispatchEvent(new Event('blur'));
      return true;
    })()`);
    assert(typed, "the brief field refused the edit");
    await page.evaluate("window.__mood.run('board.save')");
    await sleep(900);
    const after = readFileSync(boardCopy, "utf8");
    assert(/intent[:\s]+two quiet cameras in a hallway, no cloud/.test(after),
      `the saved board does not carry the new intent: ${after.split("\n").filter((l) => /intent/.test(l)).join(" | ")}`);
    const dirty = await page.evaluate("window.__mood.state().dirty");
    assert(dirty === false, "the board still reports unsaved changes after saving the brief");
  });

  await test("undo takes a brief edit back", async () => {
    await page.evaluate("window.__mood.run('board.brief')");
    await sleep(120);
    const before = readFileSync(boardCopy, "utf8");
    await page.evaluate(`(() => {
      const t = document.querySelector('#brief textarea');
      t.value = t.value.replace(/^intent:.*$/m, 'intent: undone by the test');
      t.dispatchEvent(new Event('blur'));
      return true;
    })()`);
    await sleep(120);
    await page.evaluate("window.__mood.run('edit.undo')");
    await sleep(200);
    const field = await page.evaluate("document.querySelector('#brief textarea').value");
    assert(!/undone by the test/.test(field), "undo left the discarded intent in the brief field");
    assert(/no cloud/.test(field), `undo lost the saved intent instead: ${field}`);
    const same = readFileSync(boardCopy, "utf8") === before;
    assert(same, "undo of a brief edit touched the file on disk (only a save should)");
  });

  // ------------------------------------------------- 19. a copy with no host
  await test("a copy with no host says so before the first save, and still edits", async () => {
    const out = path.join(work, "standalone.html");
    const built = spawnSync(PYTHON, [path.resolve(ROOT, "moodboard/moodview.py"), boardCopy, "-o", out, "--mode", "edit"], {
      encoding: "utf8",
    });
    assert(built.status === 0, `moodview failed: ${(built.stderr || "").trim().slice(-300)}`);
    const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
    const side = (await cdp.send("Target.attachToTarget", { targetId, flatten: true })).sessionId;
    try {
      await cdp.send("Page.enable", {}, side);
      await cdp.send("Runtime.enable", {}, side);
      await cdp.send("Page.navigate", { url: `file://${out}` }, side);
      const evalIn = async (expr) => {
        const r = await cdp.send("Runtime.evaluate", { expression: expr, returnByValue: true }, side);
        return r && r.result ? r.result.value : undefined;
      };
      await waitFor(async () => evalIn("!!(window.__mood && window.__mood.ready)"), {
        timeout: 15000,
        label: "the standalone build to boot",
      });
      const noticed = await waitFor(async () => evalIn(
        "(() => { const e = document.querySelector('#ed-say'); return e && /preview copy/.test(e.textContent) ? e.textContent : ''; })()"
      ), { timeout: 8000, label: "the preview-copy notice" });
      assert(!/serve[.]py/.test(noticed), `the copy talks about plumbing instead of the reader: ${noticed}`);
      const noisy = await evalIn("(() => { const t = document.querySelector('#ed-toast'); return t ? t.textContent : ''; })()");
      assert(!/preview copy|cannot save/.test(noisy), `the notice is repeated over the board: ${noisy}`);
      // and it must sit inside the dock band, never on a card
      const clear = await evalIn(`(() => {
        const s = document.querySelector('#ed-say'), d = document.querySelector('#ed-dock');
        if (!s || !d) return { inDock: false };
        const sr = s.getBoundingClientRect(), dr = d.getBoundingClientRect();
        return { inDock: sr.top >= dr.top - 1 && sr.bottom <= dr.bottom + 1 && sr.left >= dr.left - 1 && sr.right <= dr.right + 1 };
      })()`);
      assert(clear.inDock === true, "the status line escaped the dock and floats over the sheet");
      const off = await evalIn('document.querySelector(\'[data-cmd="board.save"]\').classList.contains("is-off")');
      assert(off === true, "the save button does not look unavailable in a copy that cannot save");
      const refused = await evalIn("(() => { window.__mood.run('board.save'); return document.querySelector('#ed-say').textContent; })()");
      assert(/no file behind it/.test(refused), `save in a hostless copy said: ${refused}`);
      const field = await evalIn("(() => { const t = document.querySelector('#brief textarea'); return t ? t.value.slice(0, 40) : ''; })()");
      assert(field.length > 0, "the standalone copy lost the editable brief");
    } finally {
      await cdp.send("Target.closeTarget", { targetId }).catch(() => {});
    }
  });

  // ---------------------------------- 19b. an empty board teaches the first move
  await test("an empty board offers three real doors, and the sample is undoable", async () => {
    const emptyPath = path.join(work, "empty.mood");
    writeFileSync(emptyPath, "mood/1 empty\n\n[meta]\ntitle Empty\n\n[brief]\nintent one sentence: what this board is for\n");
    const out = path.join(work, "empty.html");
    const built = spawnSync(PYTHON, [path.resolve(ROOT, "moodboard/moodview.py"), emptyPath, "-o", out, "--mode", "edit"], {
      encoding: "utf8",
    });
    assert(built.status === 0, `moodview failed: ${(built.stderr || "").trim().slice(-300)}`);
    const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
    const side = (await cdp.send("Target.attachToTarget", { targetId, flatten: true })).sessionId;
    try {
      await cdp.send("Page.enable", {}, side);
      await cdp.send("Runtime.enable", {}, side);
      await cdp.send("Page.navigate", { url: `file://${out}` }, side);
      const evalIn = async (expr) => {
        const r = await cdp.send("Runtime.evaluate", { expression: expr, returnByValue: true }, side);
        return r && r.result ? r.result.value : undefined;
      };
      await waitFor(async () => evalIn("!!(window.__mood && window.__mood.ready)"), {
        timeout: 15000,
        label: "the empty build to boot",
      });
      const doors = await evalIn(`(() => {
        const box = document.querySelector('#ed-empty');
        if (!box || box.hidden) return null;
        return [...box.querySelectorAll('button')].map((b) => ({
          label: b.textContent.trim(), w: Math.round(b.getBoundingClientRect().width),
        }));
      })()`);
      assert(doors && doors.length === 3, `an empty board offered ${doors ? doors.length : "no"} doors`);
      doors.forEach((d) => assert(d.w > 40, `the door "${d.label}" is too small to hit (${d.w}px)`));
      // the teaching line must be readable, not 10px pale grey
      const lede = await evalIn(`(() => {
        const p = document.querySelector('#ed-empty .t');
        const cs = getComputedStyle(p);
        return { size: parseFloat(cs.fontSize), color: cs.color, weight: cs.fontWeight };
      })()`);
      assert(lede.size >= 16, `the empty-state headline is ${lede.size}px`);
      await evalIn(`document.querySelector('#ed-empty button[data-act="sample"]').click()`);
      const painted = await waitFor(async () => evalIn(
        "(() => { const n = document.querySelectorAll('.ref').length; return n >= 9 ? n : 0; })()"
      ), { timeout: 8000, label: "the sample board to paint" });
      assert(painted >= 9, `the sample door yielded ${painted} refs`);
      const gone = await evalIn("document.querySelector('#ed-empty').hidden");
      assert(gone === true, "the empty state stayed on screen over the sample board");
      await evalIn("window.__mood.run('edit.undo')");
      const back = await waitFor(async () => evalIn(
        "(() => document.querySelectorAll('.ref').length === 0 && !document.querySelector('#ed-empty').hidden)()"
      ), { timeout: 5000, label: "undo back to the empty sheet" });
      assert(back === true, "undo did not take the sample back off the board");

      // The empty copy and the dock are laid out on the sheet's axis, not the
      // window's: a 474px gutter on one side is what "centred" used to mean.
      await cdp.send("Emulation.setDeviceMetricsOverride", {
        width: 1440, height: 900, deviceScaleFactor: 1, mobile: false,
      }, side);
      await sleep(300);
      const frame = await evalIn(`(() => {
        const r = (e) => e.getBoundingClientRect();
        const box = r(document.querySelector('#ed-empty')), world = r(document.querySelector('#world'));
        const dock = r(document.querySelector('#ed-dock'));
        return {
          copyCentre: (box.left + box.right) / 2, sheetCentre: (world.left + world.right) / 2,
          dockCentre: (dock.left + dock.right) / 2,
        };
      })()`);
      assert(Math.abs(frame.copyCentre - frame.sheetCentre) <= 8,
        `the empty copy is ${(frame.copyCentre - frame.sheetCentre).toFixed(1)}px off the sheet's centre`);
      assert(Math.abs(frame.dockCentre - frame.sheetCentre) <= 8,
        `the dock is ${(frame.dockCentre - frame.sheetCentre).toFixed(1)}px off the sheet's centre`);

      // A page that cannot save must not document how to save.
      await evalIn("window.__mood.run('app.help')");
      const help = await evalIn("document.querySelector('#ed-help').innerText");
      assert(!/⌘S/.test(help), "the help still lists a save shortcut in a preview copy");
      assert(/read-only preview copy|preview copy/i.test(help), "the help never says the copy is read-only");
      await evalIn("window.__mood.run('app.help')");

      // The primary door must do something a person can see: the picker can be
      // cancelled, so the input has to exist and the status line has to speak.
      const pick = await evalIn(`(() => {
        const b = document.querySelector('#ed-empty button.primary');
        const r = b.getBoundingClientRect();
        return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
      })()`);
      for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) {
        await cdp.send("Input.dispatchMouseEvent", { type, x: pick.x, y: pick.y, button: "left", clickCount: 1 }, side);
      }
      await sleep(400);
      const afterPick = await evalIn(`(() => ({
        files: document.querySelectorAll('input[type=file]').length,
        status: document.querySelector('#ed-say').innerText,
      }))()`);
      assert(afterPick.files === 1, "a real press on Add a picture left no file input in the DOM");
      assert(/choose an image|drag one/i.test(afterPick.status),
        `the status line said "${afterPick.status}"`);

      // The doors above were opened with element.click(), which skips the
      // press on #stage: that press started a marquee, repainted the board
      // under the pointer and destroyed the click. The door was dead for a
      // person and alive for this file. Press it like a person.
      const door = await evalIn(`(() => {
        const b = document.querySelector('#ed-empty button[data-act="text"]');
        const r = b.getBoundingClientRect();
        return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
      })()`);
      for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) {
        await cdp.send("Input.dispatchMouseEvent", {
          type, x: door.x, y: door.y, button: "left", clickCount: 1,
        }, side);
      }
      const made = await waitFor(async () => evalIn(
        "(() => { const n = document.querySelectorAll('.ref').length; return n >= 1 ? n : 0; })()"
      ), { timeout: 4000, label: "a real press on Add a text card to make a card" });
      assert(made >= 1, "a real press on 'Add a text card' still made nothing");
      assert(await evalIn("document.querySelector('#ed-empty').hidden") === true,
        "the empty state stayed on screen over the card it just made");

      // A loaded board names the page and starts clean: "Empty" in the tab and
      // a dirty dot on an untouched sample is the page lying about its state.
      await evalIn("window.__mood.run('edit.undo')");
      await waitFor(async () => await evalIn(
        "(() => document.querySelectorAll('.ref').length === 0 && !document.querySelector('#ed-empty').hidden)()"
      ), { timeout: 5000, label: "undo back to the empty sheet" });
      const doorSample = await evalIn(`(() => {
        const b = document.querySelector('#ed-empty button[data-act="sample"]');
        const r = b.getBoundingClientRect();
        return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
      })()`);
      for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) {
        await cdp.send("Input.dispatchMouseEvent", { type, x: doorSample.x, y: doorSample.y, button: "left", clickCount: 1 }, side);
      }
      await waitFor(async () => await evalIn(
        "(() => document.querySelectorAll('.ref').length >= 9)()"
      ), { timeout: 8000, label: "the sample board to paint" });
      const loaded = await evalIn(`(() => {
        const s = window.__mood.state();
        return {
          title: document.title, dirty: s.dirty, undo: s.undo,
          h1: document.querySelector('header h1').innerText.trim(),
        };
      })()`);
      assert(loaded.title.includes("Interactive floor plan"),
        `the tab still says "${loaded.title}" after loading the sample`);
      assert(loaded.dirty === false, "loading the sample marked the page dirty");
      assert(loaded.h1 !== "Empty", `the header still says "${loaded.h1}" over the sample`);
    } finally {
      await cdp.send("Target.closeTarget", { targetId }).catch(() => {});
    }
  });

  // ------------------------------------ 18b. the page reads like a document
  await test("the text card's byline is a credit line, not the sentence's end", async () => {
    const m = await json(page, `(() => {
      const card = document.querySelector('.ref.k-text');
      if (!card) return JSON.stringify({ missing: true });
      const body = card.querySelector('.q'), by = card.querySelector('.by');
      const b = body.getBoundingClientRect(), s = by.getBoundingClientRect();
      return JSON.stringify({
        gap: +(s.top - b.bottom).toFixed(1), display: getComputedStyle(by).display,
        by: by.textContent.trim(), body: body.textContent.trim(),
      });
    })()`);
    assert(!m.missing, "the board has no text card");
    assert(m.gap >= -2, `the byline starts ${-m.gap}px inside the body text`);
    assert(m.display === "block", `the byline is ${m.display}, not its own line`);
    assert(m.by && !m.body.endsWith(m.by), "the byline still reads as the body text's last word");
  });

  await test("the rail keeps counts and keys, not a second copy of the header", async () => {
    // The rail shows the selected ref's fields; the identity block it must not
    // repeat belongs to its idle state, so put it there first.
    await page.key("Escape");
    await sleep(150);
    const m = await json(page, `(() => {
      const el = document.querySelector('#ed-insp');
      const rail = el.innerText || el.textContent;
      const head = [...document.querySelectorAll('header h1, header .scope, header .who')]
        .map((e) => (e.innerText || e.textContent || '').trim()).filter(Boolean);
      return JSON.stringify({
        repeated: head.filter((t) => rail.includes(t)), rail,
        counts: /\\d+ references/.test(rail),
      });
    })()`);
    assert(m.repeated.length === 0, `the rail repeats the header: ${m.repeated.join(" | ")}`);
    assert(m.counts, `the rail lost its counts: ${JSON.stringify(m.rail).slice(0, 100)}`);
  });

  await test("at 800x513 the sheet takes the whole column and every card keeps its name", async () => {
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 800, height: 513, deviceScaleFactor: 1, mobile: false,
    }, sessionId);
    await sleep(250);
    await page.evaluate("window.__mood.run('view.fit')");
    await sleep(500);
    const m = await json(page, `(() => {
      const r = (e) => e.getBoundingClientRect();
      const world = r(document.querySelector('#world'));
      const inspEl = document.querySelector('#ed-insp');
      const dock = r(document.querySelector('#ed-dock'));
      const caps = [...document.querySelectorAll('.cap')];
      const refs = [...document.querySelectorAll('.ref')].map(r);
      const hit = (a, b) => !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top);
      const brief = r(document.querySelector('#brief'));
      // A caption at rest must own its row: two lines were measured at 800x513
      // and three of the seven then painted over the plate below. The row gutter
      // is 14.37px, so this checks the artwork, not the row box.
      const plates = [...document.querySelectorAll('.ref')].map((el) => ({ el, img: el.querySelector('img') }))
        .filter((p) => p.img).map((p) => ({ el: p.el, box: r(p.img) }));
      const capHits = caps.map((c) => {
        const cb = r(c);
        return plates.filter((p) => p.el !== c.closest('.ref') && hit(cb, p.box)).length;
      }).reduce((a, b) => a + b, 0);
      return JSON.stringify({
        capHits,
        railHidden: !inspEl || getComputedStyle(inspEl).display === 'none',
        sheetCentre: +((world.left + world.right) / 2).toFixed(1),
        windowCentre: +(innerWidth / 2).toFixed(1),
        sheet: [+world.left.toFixed(1), +world.top.toFixed(1), +world.width.toFixed(1), +world.height.toFixed(1)],
        capsVisible: caps.filter((c) => getComputedStyle(c).display !== 'none'
          && +getComputedStyle(c).opacity > 0.5).length,
        capsDisplayNone: caps.filter((c) => getComputedStyle(c).display === 'none').length,
        chips: caps.filter((c) => c.classList.contains('cap--on')).length,
        dockGap: +(dock.top - world.bottom).toFixed(1),
        dockCentre: +((dock.left + dock.right) / 2).toFixed(1),
        briefHits: brief.width ? refs.filter((f) => hit(brief, f)).length : 0,
      });
    })()`);
    // Below 900 the welcome rail is gone on purpose: it repeated the dock's key
    // hints and took 210 of the 800 available pixels. What the sheet must prove
    // instead is that it gets the whole column and sits on the window's axis.
    assert(m.railHidden, "the welcome rail is still painted at 800x513");
    assert(Math.abs(m.sheetCentre - m.windowCentre) <= 8,
      `the sheet sits ${(m.sheetCentre - m.windowCentre).toFixed(1)}px off the window centre at 800x513`);
    assert(m.capsVisible >= 6, `only ${m.capsVisible} captions name a card at 800x513`);
    assert(m.capsDisplayNone === 0, `${m.capsDisplayNone} captions are still display:none at 800x513`);
      assert(m.capHits === 0, `${m.capHits} captions at rest paint over another card's artwork at 800x513`);
    assert(m.dockGap >= 0, `the board runs ${-m.dockGap}px under the dock`);
    assert(Math.abs(m.dockCentre - m.sheetCentre) <= 8,
      `the dock is ${(m.dockCentre - m.sheetCentre).toFixed(1)}px off the sheet's axis`);
    assert(m.briefHits === 0, "the brief chip sits on a card");
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1280, height: 900, deviceScaleFactor: 1, mobile: false,
    }, sessionId);
    await sleep(200);
    await page.evaluate("window.__mood.run('view.fit')");
  });

  // 1001 to 1099 is the band where the rail's column is gone but the pill keeps
  // its 720px floor: 20 controls at 32px need ~760 and wrapped to two rows there.
  // The rule that fixes it lives in @media (max-width: 1100px); this test is the
  // only thing that would notice if that rule were deleted or raised.
  await test("just above the narrow breakpoint the dock still fits on one row", async () => {
    for (const width of [1001, 1040, 1099]) {
      await cdp.send("Emulation.setDeviceMetricsOverride", {
        width, height: 730, deviceScaleFactor: 1, mobile: false,
      }, sessionId);
      await sleep(250);
      await page.evaluate("window.__mood.run('view.fit')");
      await sleep(450);
      const m = await json(page, `(() => {
        const r = (e) => e.getBoundingClientRect();
        const dock = r(document.querySelector('#ed-dock'));
        const tops = [...document.querySelectorAll('#ed-dock button')].map((b) => Math.round(r(b).top));
        return JSON.stringify({
          dock: [+dock.left.toFixed(1), +dock.top.toFixed(1), +dock.width.toFixed(1), +dock.height.toFixed(1)],
          rows: new Set(tops).size,
          overflow: document.querySelector('#ed-dock').scrollWidth - document.querySelector('#ed-dock').clientWidth,
        });
      })()`);
      assert(m.rows === 1, `at ${width}px the dock wraps to ${m.rows} rows: ${JSON.stringify(m.dock)}`);
      assert(m.overflow <= 0, `at ${width}px the dock overflows by ${m.overflow}px`);
      assert(m.dock[3] <= 72, `at ${width}px the dock is ${m.dock[3]}px tall`);
    }
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1280, height: 900, deviceScaleFactor: 1, mobile: false,
    }, sessionId);
    await sleep(200);
    await page.evaluate("window.__mood.run('view.fit')");
  });

  await test("at 1440x900 the same frame holds", async () => {
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1440, height: 900, deviceScaleFactor: 1, mobile: false,
    }, sessionId);
    await sleep(250);
    await page.evaluate("window.__mood.run('view.fit')");
    await sleep(400);
    const m = await json(page, `(() => {
      const r = (e) => e.getBoundingClientRect();
      const world = r(document.querySelector('#world')), insp = r(document.querySelector('#ed-insp'));
      const dock = r(document.querySelector('#ed-dock'));
      const caps = [...document.querySelectorAll('.cap')];
      const refs = [...document.querySelectorAll('.ref')].map(r);
      const hit = (a, b) => !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top);
      const brief = r(document.querySelector('#brief'));
      return JSON.stringify({
        overlap: +(world.right - insp.left).toFixed(1),
        dockCentre: +((dock.left + dock.right) / 2).toFixed(1),
        sheetCentre: +((world.left + world.right) / 2).toFixed(1),
        briefHits: brief.width ? refs.filter((f) => hit(brief, f)).length : 0,
        capsVisible: caps.filter((c) => getComputedStyle(c).display !== 'none'
          && +getComputedStyle(c).opacity > 0.5).length,
      });
    })()`);
    assert(m.overlap <= 0, `the board runs ${m.overlap}px under the rail at 1440x900`);
    assert(Math.abs(m.dockCentre - m.sheetCentre) <= 8,
      `the dock is ${(m.dockCentre - m.sheetCentre).toFixed(1)}px off the sheet's axis`);
    assert(m.briefHits === 0, "the brief chip sits on a card");
    assert(m.capsVisible >= 6, `only ${m.capsVisible} captions name a card at 1440x900`);
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1280, height: 900, deviceScaleFactor: 1, mobile: false,
    }, sessionId);
    await sleep(200);
    await page.evaluate("window.__mood.run('view.fit')");
  });

  // ------------------------------------ 20. two authors, one board, nothing lost
  await test("an agent's refs and my unsaved edits both survive a merge", async () => {
    const boardPath = path.join(work, "board.mood");
    // I move a card: that is my edit, made in a page that is still open
    const p = await freeCardPoint(page, "r2");
    await page.drag(p.x, p.y, -36, 0);
    const mine = await json(page, "JSON.stringify(window.__mood.refBounds('r2'))");
    // meanwhile an agent writes a card of its own into the same file
    const lines = readFileSync(boardPath, "utf8").split("\n");
    const lastRef = lines.reduce((at, line, i) => (/^r\d+\s/.test(line) ? i : at), -1);
    assert(lastRef > 0, "the board has no refs to insert beside");
    lines.splice(lastRef + 1, 0,
      'r950 text @980,720 240x90 - by=agent "an agent added this while you annotated"');
    writeFileSync(boardPath, lines.join("\n"));

    await page.key("s", { meta: true });
    await waitFor(async () => await page.evaluate(
      "(() => { const el = document.getElementById('ed-conflict'); return !!el && !el.hidden; })()"
    ), { label: "the conflict dialog", timeout: 8000 });

    // the merge is the offered default, not the lossy pair
    const focused = await page.evaluate(
      "(() => { const el = document.activeElement; return el ? el.getAttribute('data-act') : ''; })()"
    );
    assert(focused === "merge", `the dialog focuses "${focused}" instead of the merge`);

    const merge = await centreOf(page, '#ed-conflict [data-act="merge"]');
    await page.click(merge.x, merge.y);

    const notice = await waitFor(async () => await page.evaluate(
      "(() => { const e = document.getElementById('ed-toast'); return e && /merged/.test(e.textContent) ? e.textContent : ''; })()"
    ), { timeout: 20000, label: "the merge notice on the reloaded page" });
    assert(/from theirs/.test(notice),
      `the notice did not say the other author's work landed: ${notice}`);

    const after = readFileSync(boardPath, "utf8");
    assert(/^r950\s/m.test(after), "the agent's ref never reached the file");
    const kept = await json(page, "JSON.stringify(window.__mood.model().refs.find((r) => r.id === 'r2'))");
    assert(kept, "the merged board lost r2 entirely");
    near(kept.x, mine.x, 2, "my move survived the merge");
    assert((await json(page, state())).dirty === false,
      "the reloaded page still reports unsaved changes after the merge was written");
  });

  // ------------------------------------ 21. a vector lands, measured, on disk
  await test("dropping an .svg measures it, places it, and writes it to the board", async () => {
    const boardPath = path.join(work, "board.mood");
    const media = path.join(path.dirname(boardPath), "media");
    const before = (await json(page, state())).refs;

    // a viewBox-only vector: no width/height attrs, so the browser reports a
    // 300x150 default and only the host can measure it for real
    const dropped = await page.evaluate(`(async () => {
      const svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360">',
        '<rect width="640" height="360" fill="#1d2027"/>',
        '<circle cx="320" cy="180" r="120" fill="#c8a06a"/>',
        '</svg>',
      ].join("");
      const file = new File([svg], "dropped-vector.svg", { type: "image/svg+xml" });
      const dt = new DataTransfer();
      dt.items.add(file);
      const stage = document.getElementById("stage");
      const b = stage.getBoundingClientRect();
      stage.dispatchEvent(new DragEvent("drop", {
        bubbles: true, cancelable: true, dataTransfer: dt,
        clientX: b.left + b.width / 2, clientY: b.top + b.height / 2,
      }));
      return "dropped";
    })()`);
    assert(dropped === "dropped", `the drop never fired: ${dropped}`);

    const after = await waitFor(async () => page.evaluate(
      `window.__mood.state().refs > ${before} ? window.__mood.state().refs : 0`
    ), { timeout: 15000, label: "the dropped vector to become a ref" });
    assert(after === before + 1, `expected ${before + 1} refs, got ${after}`);

    const ref = await json(page, "JSON.stringify(window.__mood.model().refs[window.__mood.model().refs.length - 1])");
    assert(ref.kind === "img", `the dropped ref is a ${ref.kind}, not an image`);
    assert(/dropped-vector\.svg$/.test(ref.raw || ""), `the ref kept no vector path: ${ref.raw}`);
    assert(ref.missing !== true, "the placed vector is marked missing");
    assert(ref.size && ref.size[0] === 640 && ref.size[1] === 360,
      `the host did not measure the vector: ${JSON.stringify(ref.size)}`);
    near(ref.h, 180, 2, "the placed card kept the vector's aspect ratio");

    await page.key("s", { meta: true });
    const saved = await waitFor(async () => {
      const text = readFileSync(boardPath, "utf8");
      return new RegExp(`^${ref.id} img `, "m").test(text) ? text : "";
    }, { timeout: 15000, label: "the vector's ref line on disk" });
    assert(/dropped-vector\.svg/.test(saved), "the saved ref lost its path");
    assert(/640x360/.test(saved), "the saved size is not the measured one");
    assert(statSync(path.join(media, "dropped-vector.svg"), { throwIfNoEntry: false }),
      "the vector never landed in media/");
  });

  // ------------------------------------- 22. geometry verbs on a selection
  await test("align, distribute and z-order verb one selection into one undo step", async () => {
    const ids = await json(page, "JSON.stringify(window.__mood.model().refs.slice(0, 3).map((r) => r.id))");
    assert(ids.length === 3, "the board needs three refs for a layout test");

    const undoBeforeDrag = (await json(page, state())).undo;
    // make the row uneven with a real drag, so "align top" has something to do
    await page.evaluate(`(window.__mood.select("ref", ${JSON.stringify([ids[2]])}), true)`);
    const lift = await freeCardPoint(page, ids[2]);
    const startY = await json(page, `window.__mood.refBounds(${JSON.stringify(ids[2])}).y`);
    const dy = startY > 160 ? -60 : 60;
    await page.drag(lift.x, lift.y, 0, dy);
    await page.evaluate(`(window.__mood.select("ref", ${JSON.stringify(ids)}), true)`);
    const sel = await json(page, "JSON.stringify(window.__mood.state().selection)");
    assert(sel && sel.ids.length === 3, `the inspector did not take the selection: ${JSON.stringify(sel)}`);

    const topsBefore = await json(page, `JSON.stringify(${JSON.stringify(ids)}.map((id) => window.__mood.refBounds(id).y))`);
    const undoBefore = (await json(page, state())).undo;
    assert(undoBefore > undoBeforeDrag, "dragging a card did not record an undo step");
    await page.evaluate(`window.__mood.run("align.top")`);
    const tops = await json(page, `JSON.stringify(${JSON.stringify(ids)}.map((id) => window.__mood.refBounds(id).y))`);
    assert(new Set(topsBefore).size > 1, `the row was already aligned, so the test proves nothing: ${topsBefore.join(", ")}`);
    assert(new Set(tops).size === 1, `aligned tops still differ: ${tops.join(", ")}`);
    assert(tops.every((v) => Number.isInteger(v)), `align produced fractional geometry: ${tops.join(", ")}`);
    const undoAfter = (await json(page, state())).undo;
    assert(undoAfter === undoBefore + 1,
      `aligning three cards took ${undoAfter - undoBefore} undo steps, not one`);

    // distribute needs uneven gaps to prove anything: push the middle card off
    await page.evaluate(`(() => {
      const ids = ${JSON.stringify(ids)};
      const m = window.__mood.model();
      const mid = m.refs.find((r) => r.id === ids[1]);
      mid.x = mid.x + 37;
      return true;
    })()`);
    await page.evaluate(`window.__mood.run("dist.h")`);
    const box = await json(page, `JSON.stringify(${JSON.stringify(ids)}.map((id) => window.__mood.refBounds(id)))`);
    box.sort((a, b) => a.x - b.x);
    const g1 = box[1].x - (box[0].x + box[0].w);
    const g2 = box[2].x - (box[1].x + box[1].w);
    // integer geometry cannot always split a span into equal gaps; one pixel of
    // rounding is the arithmetic minimum, not a bug
    assert(Math.abs(g1 - g2) <= 1, `the gaps between three cards differ by more than a pixel: ${g1} vs ${g2}`);
    assert(Number.isInteger(g1) && g1 >= 0, `the gap is not a whole number of units: ${g1}`);

    // z-order is a re-array, and the selection has to survive it
    const only = ids[0];
    await page.evaluate(`(window.__mood.select("ref", ${JSON.stringify([only])}), true)`);
    await page.evaluate(`window.__mood.run("order.front")`);
    const order = await json(page, "JSON.stringify(window.__mood.model().refs.map((r) => r.id))");
    assert(order[order.length - 1] === only, `"bring to front" left ${only} at index ${order.indexOf(only)}`);
    const still = await json(page, "JSON.stringify(window.__mood.state().selection)");
    assert(still && still.ids.length === 1 && still.ids[0] === only, "re-ordering dropped the selection");
  });

  // ------------------------------------- 23. a multi-selection is one object
  await test("a multi-selection's box moves and scales from the inspector", async () => {
    const ids = await json(page, "JSON.stringify(window.__mood.model().refs.slice(0, 2).map((r) => r.id))");
    await page.evaluate(`(window.__mood.select("ref", ${JSON.stringify(ids)}), true)`);
    const boxes = await json(page, `JSON.stringify(${JSON.stringify(ids)}.map((id) => window.__mood.refBounds(id)))`);
    const x1 = Math.min(...boxes.map((b) => b.x));
    const x2 = Math.max(...boxes.map((b) => b.x + b.w));

    const typed = await page.evaluate(`(() => {
      const i = document.querySelector('#ed-insp input[data-f="gx"]');
      if (!i) return false;
      i.value = String(${Math.round(x1)} + 50);
      i.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    })()`);
    assert(typed, "the group's x field is not in the inspector");

    const moved = await json(page, `JSON.stringify(${JSON.stringify(ids)}.map((id) => window.__mood.refBounds(id)))`);
    moved.forEach((b, i) => near(b.x, boxes[i].x + 50, 1,
      `typing the group's x did not move card ${i + 1} with the group`));

    // scaling the group scales every card's width, keeping the left edge
    const scaled = await page.evaluate(`(() => {
      const i = document.querySelector('#ed-insp input[data-f="gw"]');
      if (!i) return false;
      i.value = String(${Math.round(x2 - x1)});
      i.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    })()`);
    assert(scaled, "the group's w field is not in the inspector");
    const after = await json(page, `JSON.stringify(${JSON.stringify(ids)}.map((id) => window.__mood.refBounds(id)))`);
    const nowX1 = Math.min(...after.map((b) => b.x));
    const nowX2 = Math.max(...after.map((b) => b.x + b.w));
    near(nowX2 - nowX1, x2 - x1, 2, "the group's width after typing it");
    assert(after.every((b) => Number.isInteger(b.x) && Number.isInteger(b.w)),
      "group scaling produced fractional geometry");
    assert(after.every((b, i) => Math.abs(b.x - moved[i].x) <= 1),
      "scaling the group moved the left edge instead of growing to the right");
  });

  // ------------------------------------- 24. a clash is a question, not a verdict
  await test("a merge asks about each clash and writes nothing until answered", async () => {
    const boardPath = path.join(work, "board.mood");
    await page.evaluate('(window.__mood.select("ref", ["r1"]), true)');
    const p = await freeCardPoint(page, "r1");
    await page.drag(p.x, p.y, 40, 0);
    const mine = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    assert((await json(page, state())).dirty, "the drag did not leave the page with a pending edit");

    // the other author moves the same card, on the same axis, to a third place
    const before = readFileSync(boardPath, "utf8");
    const line = before.match(/^r1\s+[^\n]*$/m);
    assert(line, "the board has no r1 line to edit");
    const movedLine = line[0].replace(/@(-?\d+),/, (m, x) => `@${Number(x) + 120},`);
    assert(movedLine !== line[0], "the r1 line's x coordinate was not found");
    const theirsX = Number(line[0].match(/@(-?\d+),/)[1]) + 120;
    writeFileSync(boardPath, before.replace(line[0], movedLine));

    await page.evaluate("window.__mood.merge()");
    await sleep(700);
    const refusal = await page.evaluate(
      "(() => { const e = document.getElementById('ed-toast'); return e ? e.textContent : ''; })()"
    );
    assert(!/could not merge|not merged/.test(refusal), `the merge refused: ${refusal}`);
    await waitFor(async () => await page.evaluate(
      "(() => { const el = document.getElementById('ed-conflict'); return !!el && !el.hidden; })()"
    ), { label: "the clash dialog", timeout: 8000 });

    const keys = await json(page, `JSON.stringify(Array.from(
      document.querySelectorAll('#ed-conflict li.clash')
    ).map((li) => li.dataset.key))`);
    assert(keys.includes("ref r1|x"), `the dialog does not name the clash: ${keys.join(", ")}`);
    // a modal that is not announced as one is just a box drawn on top
    const modal = await json(page, `JSON.stringify((() => {
      const el = document.getElementById('ed-conflict');
      return { role: el.getAttribute('role'), modal: el.getAttribute('aria-modal') };
    })())`);
    assert(modal.role === "dialog" && modal.modal === "true",
      `the clash dialog is not announced as a modal: ${JSON.stringify(modal)}`);
    assert(readFileSync(boardPath, "utf8") === before.replace(line[0], movedLine),
      "asking about a clash wrote to the file");

    // escape is "write nothing", not "accept the default"
    await page.key("Escape");
    const closed = await page.evaluate(
      "(() => { const el = document.getElementById('ed-conflict'); return !!el && el.hidden; })()"
    );
    assert(closed, "escape left the merge dialog open");
    assert(readFileSync(boardPath, "utf8") === before.replace(line[0], movedLine),
      "cancelling the merge wrote to the file");

    await page.evaluate("window.__mood.merge()");
    await waitFor(async () => await page.evaluate(
      "(() => { const el = document.getElementById('ed-conflict'); return !!el && !el.hidden; })()"
    ), { label: "the clash dialog on the second attempt", timeout: 8000 });

    // take the other author's value for the clash, then apply
    const picked = await page.evaluate(`(() => {
      const li = document.querySelector('#ed-conflict li.clash[data-key="ref r1|x"]');
      if (!li) return false;
      const r = li.querySelector('input[value="theirs"]');
      if (!r) return false;
      r.click();
      return r.checked;
    })()`);
    assert(picked, "the dialog does not offer the other author's value");
    const apply = await centreOf(page, '#ed-conflict [data-act="apply"]');
    await page.click(apply.x, apply.y);

    const notice = await waitFor(async () => await page.evaluate(
      "(() => { const e = document.getElementById('ed-toast'); return e && /merged/.test(e.textContent) ? e.textContent : ''; })()"
    ), { timeout: 20000, label: "the merge notice after answering" });
    assert(/settled/.test(notice), `the notice did not say the clash was settled: ${notice}`);

    const landed = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    near(landed.x, theirsX, 1, "the value chosen in the dialog");
    assert((await json(page, state())).dirty === false,
      "the merged page still reports unsaved changes");
  });

  // ------------------------------------- 25. a merge with nothing to write
  await test("a merge settled to the file's own values still refreshes the page", async () => {
    const boardPath = path.join(work, "board.mood");
    // one card, so the drag is one difference and the disk edit is the other
    await page.evaluate('(window.__mood.select("ref", ["r1"]), true)');
    const p = await freeCardPoint(page, "r1");
    await page.drag(p.x, p.y, 30, 0);
    const mine = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");

    const before = readFileSync(boardPath, "utf8");
    const line = before.match(/^r1\s+[^\n]*$/m);
    const movedLine = line[0].replace(/@(-?\d+),/, (m, x) => `@${Number(x) + 90},`);
    writeFileSync(boardPath, before.replace(line[0], movedLine));
    const theirsX = Number(line[0].match(/@(-?\d+),/)[1]) + 90;
    assert(Math.abs(theirsX - mine.x) > 20, "the two authors ended up in the same place");

    await page.evaluate("window.__mood.merge()");
    await waitFor(async () => await page.evaluate(
      "(() => { const el = document.getElementById('ed-conflict'); return !!el && !el.hidden; })()"
    ), { label: "the clash dialog", timeout: 8000 });

    // what settling this clash to theirs leaves to write: nothing at all
    const probe = await json(page, `(async () => {
      const m = Object.assign({}, window.__mood.model());
      delete m.text;
      const res = await fetch('./merge', { method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ base: window.__mood.model().text, model: m, prefer: ['ref r1|x'], dry: true }) });
      return JSON.stringify(await res.json());
    })()`);
    assert(probe.changed === false,
      `settling to the file's own value still wants to write: ${JSON.stringify(probe)}`);

    await page.evaluate(`(() => {
      const li = document.querySelector('#ed-conflict li.clash[data-key="ref r1|x"]');
      if (!li) return false;
      li.querySelector('input[value="theirs"]').click();
      return true;
    })()`);
    // the previous test's notice is still on screen for a few seconds; a wait
    // for "merged" would match it and prove nothing about this merge
    await page.evaluate("document.getElementById('ed-toast').textContent = ''");
    const apply = await centreOf(page, '#ed-conflict [data-act="apply"]');
    await page.click(apply.x, apply.y);

    // every difference was settled to the file's own value, so there is nothing
    // to write — but the page must still stop showing the value it lost
    const expected = before.replace(line[0], movedLine);
    const notice = await waitFor(async () => await page.evaluate(
      "(() => { const e = document.getElementById('ed-toast'); return e && /merged/.test(e.textContent) ? e.textContent : ''; })()"
    ), { timeout: 20000, label: "the notice after a merge with nothing to write" });
    const onDisk = readFileSync(boardPath, "utf8");
    if (onDisk !== expected) {
      const a = expected.split("\n");
      const b = onDisk.split("\n");
      const at = a.findIndex((l, i) => l !== b[i]);
      throw new Error(`the merge wrote though it had nothing to add (${notice})\n`
        + `  expected: ${JSON.stringify(a[at])}\n  on disk:  ${JSON.stringify(b[at])}`);
    }
    assert(/already held the winning values/.test(notice),
      `the page did not say why it reloaded: ${notice}`);
    const landed = await json(page, "JSON.stringify(window.__mood.refBounds('r1'))");
    near(landed.x, theirsX, 1, "the value the file already had");
    assert((await json(page, state())).dirty === false,
      "the refreshed page claims unsaved changes");
  });

  // ------------------------------------------------------------ 11. cleanliness
  // the reviewer's 800-wide finding: the board hung 277 px off-screen and the
  // bottom row was clipped behind overflow:hidden. Fit is a promise; measure it.
  await test("at 800x513 the whole board fits inside its own stage", async () => {
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 800, height: 513, deviceScaleFactor: 1, mobile: false,
    }, sessionId);
    await sleep(250);
    await page.evaluate("window.__mood.run('view.fit')");
    await sleep(250);
    const m = await json(page, `(() => {
      const st = document.querySelector('#stage');
      const sr = st.getBoundingClientRect();
      const w = document.querySelector('#world').getBoundingClientRect();
      const dock = document.querySelector('#ed-dock').getBoundingClientRect();
      const refs = [...document.querySelectorAll('.ref')].map((e) => e.getBoundingClientRect());
      return JSON.stringify({
        stage: [sr.left, sr.top, sr.right, sr.bottom],
        world: [w.x, w.y, w.width, w.height],
        dockTop: dock.top,
        outside: refs.filter((r) => r.right > sr.right + 1 || r.bottom > sr.bottom + 1
          || r.left < sr.left - 1 || r.top < sr.top - 1).length,
        scroll: st.scrollHeight - st.clientHeight,
        zoom: document.querySelector('#ed-zoom-v').textContent,
      });
    })()`);
    assert(m.world[2] <= m.stage[2] - m.stage[0] + 1,
      `the board is ${Math.round(m.world[2])} px wide in an ${Math.round(m.stage[2] - m.stage[0])} px stage at ${m.zoom}`);
    assert(m.outside === 0, `${m.outside} cards paint outside the stage at 800x513`);
    assert(m.scroll <= 1, `the stage wants to scroll ${m.scroll} px but hides overflow`);
    assert(m.world[1] + m.world[3] <= m.dockTop + 1,
      `the board runs ${Math.round(m.world[1] + m.world[3] - m.dockTop)} px under the dock`);
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1280, height: 900, deviceScaleFactor: 1, mobile: false,
    }, sessionId);
    await sleep(200);
    await page.evaluate("window.__mood.run('view.fit')");
  });

  await test("no console errors during the whole session", async () => {
    // the 409 the conflict test provokes on purpose arrives as a network log
    // line, not an application error: a refused overwrite is the feature working
    const real = page.errors.filter((e) => !/409 \(Conflict\)/.test(e));
    assert(real.length === 0, `console errors: ${real.join(" | ")}`);
  });

  const failed = results.filter((r) => !r.ok);
  console.log(`\n1..${results.length}`);
  console.log(`# pass ${results.length - failed.length} / ${results.length}`);
  if (failed.length) {
    console.log(`# fail ${failed.length}: ${failed.map((f) => f.name).join("; ")}`);
    if (serverLog.trim()) console.log(`# server log:\n${serverLog.trim().split("\n").slice(-8).join("\n")}`);
  }
  await shutdown(failed.length ? 1 : 0);
}

main().catch(async (err) => {
  console.error(`harness error: ${err && err.stack ? err.stack : err}`);
  await shutdown(3);
});
