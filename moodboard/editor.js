/* Mood board editor — v2
   ------------------------------------------------------------------------
   One command layer drives the toolbar, the keyboard and the test harness, so
   a button can never drift from its shortcut. Every gesture is owned by one
   pointer router: chrome is never a pan surface, and pointer capture is taken
   only after a gesture has been recognised.

   Coordinates: refs live in board units. Annotations live at 0..1000 across the
   reference they belong to. The world element is the artboard, scaled by the
   camera transform. Everything the editor draws is a mirror of the model, so
   paint() can always rebuild the DOM from the data.
   ------------------------------------------------------------------------ */
(() => {
  "use strict";

  // ---------------------------------------------------------------- baseline
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  // The board is integer geometry: `.mood` stores whole units, so every value
  // that reaches the model is rounded once, here. Two decimals looked harmless
  // but made the page dirty forever — the file re-read as 42 while the model
  // held 41.6, so `snap()` never matched and the unload guard fired on a board
  // nobody had touched.
  const round = (v) => Math.round(v);
  const short = (s, n) => {
    const t = String(s == null ? "" : s);
    return t.length > n ? `${t.slice(0, n - 1).trimEnd()}…` : t;
  };
  const esc = (s) =>
    String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[c]);

  const stage = $("#stage");
  const world = $("#world");
  const dataEl = $("#mood-data");
  if (!stage || !world || !dataEl) return;

  const MOOD = JSON.parse(dataEl.textContent);
  const PAD_X = 26, PAD_TOP = 30, PAD_BOTTOM = 46;
  const CHROME = "#ed-dock, #ed-insp, #ed-help, #ed-edit, #ed-toast, header, #brief, #nav";

  const state = {
    tool: "move",
    sel: null,          // {kind: "ref"|"annot", ids: string[]}
    editing: null,      // {kind, id, el, original, isNew}
    space: false,
    ready: false,
    diskHash: "",       // content hash of the file this page loaded / last wrote
    diskChanged: "",    // a hash seen on disk that is not ours
    busy: false,
  };
  const cam = { scale: 1, tx: 0, ty: 0, auto: true };
  // Start from the artboard Python already fitted: a first paint that grew
  // from a 1200x800 placeholder made the editor's sheet 1458x1102 on a board
  // whose real page is 1404x1068, so the editor and the read-only viewer drew
  // the same board at different sizes and the paper moved on load.
  let geom = MOOD.artboard
    ? { x1: MOOD.artboard.x, y1: MOOD.artboard.y, w: MOOD.artboard.w, h: MOOD.artboard.h }
    : { x1: 0, y1: 0, w: 1200, h: 800 };
  let gesture = null;
  let hovered = null;   // {kind, id}
  let clip = null;      // internal clipboard: array of ref dicts
  let savedSnap = "";
  // ref id -> the inline preview the page was opened with. History snapshots
  // carry no image bytes, so this is what keeps a picture on the board across
  // undo/redo without reaching for a file the host may not serve.
  const MEDIA = new Map();
  let toastTimer = 0;
  let capTimer = 0;
  let capRan = 0;
  let diskSeed = null;  // promise for the load-time file hash: a save waits on it
  let baseSeed = null;  // promise for the board text this page is a descendant of
  let baseText = "";    // ...resolved here: the server merges my model against it
  // the text this page was rendered from, carried in the page so a merge has a
  // true common ancestor instead of whatever is on disk when the user asks
  if (typeof MOOD.text === "string") baseText = MOOD.text;

  // ---------------------------------------------------------------- helpers
  const byId = (id) => MOOD.refs.find((r) => r.id === id) || null;
  const annotById = (id) => MOOD.annots.find((a) => a.id === id) || null;
  const L = (v) => `${((v - geom.x1) / geom.w * 100).toFixed(4)}%`;
  const T = (v) => `${((v - geom.y1) / geom.h * 100).toFixed(4)}%`;
  const Wp = (w) => `${(w / geom.w * 100).toFixed(4)}%`;
  const Hp = (h) => `${(h / geom.h * 100).toFixed(4)}%`;

  // ids are the durable record of this board, not a display counter: a recycled
  // id makes a diff read as "r3 changed" when it is a different object, so new
  // ids always step past every id the document has ever carried
  function newId(prefix, list) {
    let n = 1;
    const all = MOOD.refs.concat(MOOD.annots, list || []);
    for (const x of all) {
      if (!x || typeof x.id !== "string" || x.id.indexOf(prefix) !== 0) continue;
      const m = Number(x.id.slice(prefix.length));
      if (Number.isFinite(m) && m >= n) n = Math.floor(m) + 1;
    }
    return prefix + n;
  }

  function ensure(sel, tag = "div", parent = document.body) {
    let el = $(sel);
    if (!el) {
      el = document.createElement(tag);
      el.id = sel.replace("#", "");
      parent.appendChild(el);
    }
    return el;
  }

  function toast(msg, ms) {
    const el = ensure("#ed-toast", "div");
    // The toast is the visual flash; the status line is the one announcement
    // channel. Two polite live regions repeating the same sentence made a
    // screen reader say everything twice.
    el.setAttribute("aria-hidden", "true");
    el.textContent = msg;
    el.classList.add("on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("on"), ms || 1900);
    say(msg);
  }

  // ---------------------------------------------------------------- camera
  // The sheet, not the window, is what the empty copy and the dock belong to:
  // a fixed 50% centre put 474px of gutter on one side of the copy and 208 on
  // the other whenever the rail reserved a column.
  // At or below this width the dock stops being a floating pill and becomes a
  // bar on the window's bottom edge (CSS + fit() + placeChrome all key off it).
  // The controls need ~700px on one row. Between 901 and 1000 the rail cut left
  // the pill 637px wide, so it wrapped to two rows 102.5px tall instead of the
  // 68.5px bar it replaces. Same breakpoint as the CSS: one width, one
  // behaviour, no gap where the dock changes shape.
  const NARROW_W = 1000;
  function placeChrome() {
    const r = world.getBoundingClientRect();
    const empty = $("#ed-empty");
    if (empty) {
      empty.style.left = `${r.left + r.width / 2}px`;
      empty.style.top = `${r.top + r.height / 2}px`;
    }
    const dock = $("#ed-dock");
    if (!dock) return;
    if (window.innerWidth <= NARROW_W) {
      // A small window gets a bar, not a pill. The pill's 720px floor made it
      // 1.84× the 390px sheet it sat under at 800×513, and because fit()
      // reserves the dock's height the board could only reach 48.8% of the
      // window's width. A bar belongs to the window's own edge, so it measures
      // nothing against the paper and costs the sheet no floor of its own.
      dock.style.left = "0";
      dock.style.right = "0";
      dock.style.width = "auto";
      dock.style.maxWidth = "none";
      dock.style.margin = "0";
      document.documentElement.style.setProperty("--help-dx", "0px");
      requestAnimationFrame(tidySeps);
      return;
    }
    // width is the sheet's width, so the toolbar's axis is the board's axis on
    // both the empty and the loaded page; it wraps rather than overhanging.
    // Never narrower than the toolbar's own working width, though: at 800 the
    // sheet is 472px, the icon rows wrapped to three, and the dock grew to 95px
    // (18.6% of the glass) on top of the board's last row.
    // The floor is the *canvas* (window minus the rail column), not the window:
    // a 760px floor beside a 210px rail pushed the dock's centre 97px off the
    // sheet's axis at 800, so the toolbar wrapped and drifted at the same time.
    const cw = Math.max(320, window.innerWidth - railCut(window.innerWidth));
    const w = Math.min(cw - 24, Math.max(r.width, 720));
    // Clamped: at 800 the floor is wider than the sheet, so a sheet-centred
    // box would start at −100 and lose its first two tools off the glass.
    const left = Math.max(12, Math.min(r.left + (r.width - w) / 2, cw - 12 - w));
    dock.style.left = `${Math.round(left)}px`;
    dock.style.right = "auto";
    dock.style.width = `${w}px`;
    dock.style.maxWidth = "none";
    dock.style.margin = "0";
    // The help card is a modal over a full-window scrim, so it centres on the
    // window. Tracking the board's axis put its centre 116px left of the
    // window's at 800 — 24px from the left edge with 236px of dead scrim on the
    // right — which reads as a misplaced dialog however defensible the
    // geometry. The board axis is a canvas idea; a modal's home is its scrim.
    document.documentElement.style.setProperty("--help-dx", "0px");
    requestAnimationFrame(tidySeps);
  }

  // A divider belongs to the gap between two groups. When the toolbar wraps, the
  // tick that followed the line's last group is left hanging at the right edge
  // with nothing after it (measured at x≈470 with 45px of white to its right),
  // so hide any separator whose neighbours are not on the same visual line.
  function tidySeps() {
    const dock = $("#ed-dock");
    if (!dock) return;
    dock.querySelectorAll(".sep").forEach((s) => {
      const a = s.previousElementSibling, b = s.nextElementSibling;
      if (!a || !b) { s.hidden = true; return; }
      const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
      s.hidden = Math.abs(ra.top - rb.top) > 2;
    });
  }

  function applyCam() {
    world.style.transform = `translate(${cam.tx}px, ${cam.ty}px) scale(${cam.scale})`;
    document.documentElement.style.setProperty("--k", String(1 / cam.scale));
    // The sheet's own width, so overlays on the paper (the empty-state copy) can
    // be clamped to the sheet instead of the window: at 800×513 the first-run
    // block measured 402.5px inside a 390.4px sheet, i.e. 6.0px of it hung off
    // the paper on each side.
    document.documentElement.style.setProperty("--sheetw", `${geom.w * cam.scale}px`);
    const z = $("#ed-zoom-v");
    if (z) z.textContent = `${Math.round(cam.scale * 100)}%`;
    document.body.classList.toggle("lod-far", cam.scale < 0.5);
    placeChrome();
    // captions are screen-sized, so a zoom gesture changes which of them fit
    // between the cards: re-place them once the gesture settles, not per frame.
    // A cancel-and-rearm debounce starves under a fit/resize storm (dock
    // ResizeObserver → refit → transform → observer …), and the caption layer
    // stayed in its 800px "names on hover" state at 1440 until something else
    // nudged it: leading edge plus one guaranteed trailing run inside 90ms.
    scheduleCaptions();
  }

  function scheduleCaptions() {
    const now = performance.now();
    if (now - capRan >= 90) { capRan = now; declutterCaptions(); return; }
    if (capTimer) return;
    capTimer = setTimeout(() => {
      capTimer = 0; capRan = performance.now(); declutterCaptions();
    }, 90 - (now - capRan));
  }

  function railCut(width) {
    // A panel that is not mounted earns no strip. Reserving 268px for a hidden
    // inspector is what left the empty page occupying the left 61% at 800 and
    // made the loaded page read as a two-column layout whose right column had
    // failed to load: 356px of dead grey beside a 226px card.
    const insp = $("#ed-insp");
    if (!insp || insp.hidden || insp.getClientRects().length === 0) return 0;
    // The card's own left edge is the only honest boundary: a guessed share
    // (29% of the glass) cut 268px at 1100 while the 226px card began at 856,
    // so the board sat 34px from the glass and 58px from the card — a 24px
    // lean the eye reads as a board that failed to centre. Measuring the card
    // makes the two gutters equal at every width (34/34 at 1100, 100/100 at
    // 800) and keeps the rule true when the card's width changes.
    // Whichever column is really there owns the right edge: the rail at 1440
    // (x 1172, 268 wide) or, when the rail is hidden below 1100, the inspector
    // card itself (x 856 at 1100). Using the card at 1440 measured 24px inside
    // the rail and re-introduced the lean in the other direction (143 left,
    // 119 to the rail).
    const stageBox = stage.getBoundingClientRect();
    const railCol = $("#ed-rail");
    const railBox = railCol ? railCol.getBoundingClientRect() : null;
    const box = railBox && railBox.width > 0 ? railBox : insp.getBoundingClientRect();
    if (box.width > 0) return Math.max(0, Math.round(width - (box.left - stageBox.left)));
  }

  function briefCut() {
    // The brief is a drawer, not an overlay: while it is open it owns the left
    // edge of the stage. Left floating, it printed its fields straight onto the
    // first column's artwork (262 of that column's 284px at 1440) with no scrim.
    const b = $("#brief");
    if (!b || !b.open) return 0;
    const box = b.getBoundingClientRect();
    if (!box.width) return 0;
    const r = stage.getBoundingClientRect();
    return Math.max(0, Math.round(box.right + 12 - r.left));
  }

  function stageRect() {
    const r = stage.getBoundingClientRect();
    // The width is always net of the rail and of an open brief, so the visible
    // area never changes under the board. `left` stays the stage's own edge:
    // pointer maths and the pan origin are in stage coordinates, and moving the
    // origin would offset every click; a left drawer is applied by `inset`, which
    // only fit() consumes.
    const cut = railCut(r.width);
    const inset = briefCut();
    return { left: r.left, top: r.top, width: Math.max(240, r.width - cut - inset), height: r.height, inset };
  }

  function toBoard(e) {
    const r = stageRect();
    return {
      x: (e.clientX - r.left - cam.tx) / cam.scale + geom.x1,
      y: (e.clientY - r.top - cam.ty) / cam.scale + geom.y1,
    };
  }

  function toScreen(x, y) {
    const r = stageRect();
    return {
      x: r.left + cam.tx + (x - geom.x1) * cam.scale,
      y: r.top + cam.ty + (y - geom.y1) * cam.scale,
    };
  }

  // the sheet keeps a caption strip under its last row (#world::after); the fit
  // reserves exactly that much, so words that hang under a card land on paper
  // instead of on the toolbar or the grey surround. It must match the CSS strip
  // in moodview.py — 38 was a note short and left 7px of the last cap on the desk.
  // Screen px of paper painted below the sheet's box (#world::after). The apron
  // is 56 in the stylesheet; this number is what fit() reserves for it, so the
  // two have to agree or the sheet's bottom edge slides under the dock at the
  // sizes where the frame is height-limited (at 800 it overhung by 1.5px).
  const CAPTION_BAND = 56;
  // The dock bar's settled height plus the air and caption band under the
  // sheet, as one constant: see bottomReserve().
  const NARROW_RESERVE = 130;

  // The sheet's whole bottom margin. Pulled out of fit() because the number has
  // to be readable after the frame as well as during it: the dock's height is
  // not final on the first paint (at 800x513 it measured 42px before its row
  // settled at 65.5), so a cold load reserved 96px instead of 120 and the sheet
  // came out 353px tall at k 0.33052 — then the first card selection re-fitted
  // against the real 65.5 and the board jumped 24px smaller under the pointer.
  function bottomReserve() {
    const d = $("#ed-dock");
    // Below the sheet: air, the caption strip the sheet carries, then air
    // under the paper, then the dock and its own 18px inset. The strip is
    // part of the paper, so it has to be inside the reserve — at 1440 a
    // 116.5px reserve let the last row's caption strip paint 4.5px under
    // the toolbar.
    // The status line is pinned to one row in CSS, so the dock is the same
    // height whatever message wins the load race. Reserve controls + that one
    // row anyway rather than trusting offsetHeight, and add the caption band
    // separately — this number is the sheet's whole bottom margin.
    const sayEl = $("#ed-say");
    const sayH = sayEl ? sayEl.offsetHeight : 0;
    const controlH = d ? d.offsetHeight - sayH : 72;
    // Snap the reserve to a 4px step. The same CSS row measured 43 at 720 and
    // 44 at 800 (getBoundingClientRect: dock 64.5 vs 65.5), and because the
    // reserve feeds k, the sheet came out 1.3px SMALLER in a window 80px
    // wider — k 0.33146 at 720, 0.33052 at 800. A one-pixel measurement
    // wobble must not be able to reverse the fit's direction.
    const dockH = Math.ceil(Math.max(72, controlH + 38) / 4) * 4;
    // Below NARROW_W the dock is a bar pinned to the window's bottom edge:
    // no 18px inset under it and no 38px of pill padding, so the sheet gets
    // back the height the pill was hoarding (at 800×513 the reserve was 154px
    // of a 457px stage, which is why the board could only be 295px tall).
    if (window.innerWidth <= NARROW_W) {
      // A constant, not a measurement: the bar's offsetHeight read 42 on the
      // first paint and 65.5 once its row settled, so the same 800x513 window
      // framed the sheet at k 0.33052 on a cold load and 0.30805 after the
      // first resize — the board grew 24px taller under the user. 120 is what
      // the settled bar measures (66 + 8 + 46, snapped to 4), and a constant
      // also keeps k monotonic between 720 and 800.
      return NARROW_RESERVE;
    }
    // The inspector is a column at every width now, so it takes width out of
    // the frame (railCut) and never height.
    return dockH + 18 + 8 + CAPTION_BAND;
  }

  function fit(opts = {}) {
    const r = stageRect();
    const padX = 34;
    // The stage is the box between the header and the toolbar, and the sheet is
    // centred in it. A fixed 62px top pad made the paper touch the header at
    // 1440 and 800 but float 42.6px below it at 1100 — the same board changing
    // its relationship to the chrome as the window grew.
    const head = document.querySelector("header");
    const padTop = (head ? head.offsetHeight : 56) + 8;
    // The dock wraps to two rows on a narrow window, and placeChrome sets the
    // width that decides the wrap: reserve its height, then re-frame once the
    // width has settled, or the last row lands under the toolbar.
    const reserve = bottomReserve;
    const frame = (padBottom) => {
      const k = clamp(
        Math.min((r.width - padX * 2) / geom.w, (r.height - padTop - padBottom) / geom.h),
        0.04, 4
      );
      // Always the whole board. Captions are drawn at screen scale (--k), so a
      // small window shows small pictures with readable words rather than a
      // cropped board you have to pan to find.
      cam.scale = k;
      cam.auto = true;   // a window resize keeps this framing until the user zooms
      // `inset` is the drawer's own width: the sheet is centred in what is left
      // of the stage beside it, not in the stage the drawer covers.
      cam.tx = (r.inset || 0) + (r.width - geom.w * k) / 2;
      cam.ty = padTop + Math.max(0, (r.height - padTop - padBottom - geom.h * k) / 2);
      cam.pad = padBottom;   // what this frame was built against; see watchChrome
      applyCam();
    };
    const first = reserve();
    frame(first);
    const settled = reserve();
    if (settled > first + 0.5) frame(settled);
  }

  // Chrome that measures itself after the first paint. The dock's height is not
  // final when the first fit() runs (800x513: 42px, then 65.5 once the row
  // settles), and a ResizeObserver is the only thing that fires when the layout
  // finally lands — requestAnimationFrame is already spent by then. Re-frame
  // only when the reserve actually differs from the one the current frame used,
  // so a fit that nudges the dock's width cannot feed itself.
  function watchChrome() {
    if (typeof ResizeObserver === "undefined") return;
    const targets = [document.querySelector("header"), $("#ed-dock")].filter(Boolean);
    if (!targets.length) return;
    const ro = new ResizeObserver(() => {
      if (!cam.auto) return;
      if (Math.abs(bottomReserve() - (cam.pad || 0)) <= 0.5) return;
      fit();
    });
    targets.forEach((t) => ro.observe(t));
  }

  function zoomFloor() {
    // Minus stops where the whole board still fits; above that it stops at 50%,
    // because a card smaller than that reads as a thumbnail.
    const r = stageRect();
    const kFit = Math.min((r.width - 68) / geom.w, (r.height - 178) / geom.h);
    return clamp(Math.min(0.5, kFit), 0.04, 4);
  }

  function zoomAt(cx, cy, k) {
    const r = stageRect();
    const next = clamp(k, zoomFloor(), 6);
    const fx = cx - r.left, fy = cy - r.top;
    const bx = (fx - cam.tx) / cam.scale;
    const by = (fy - cam.ty) / cam.scale;
    cam.scale = next;
    cam.tx = fx - bx * next;
    cam.ty = fy - by * next;
    cam.user = true;   // the camera is the user's: a window resize must not refit it
    cam.auto = false;
    applyCam();
  }

  function zoomTo(k) {
    const r = stageRect();
    zoomAt(r.left + r.width / 2, r.top + r.height / 2, k);
  }

  function zoomBy(f) {
    const r = stageRect();
    zoomAt(r.left + r.width / 2, r.top + r.height / 2, cam.scale * f);
  }

  function panBy(dx, dy) {
    cam.tx += dx;
    cam.ty += dy;
    cam.user = true;
    cam.auto = false;
    applyCam();
  }

  // ---------------------------------------------------------------- geometry
  // A page pinned in the board ([meta] size WxH) outlives the refs: without
  // it an empty board fell back to 1200x800 and the sheet changed size under
  // the cursor the moment the first plate landed.
  function pageSize() {
    const m = /^(\d{1,5})x(\d{1,5})$/.exec(String((MOOD.meta || {}).size || "").trim());
    if (!m) return null;
    const w = +m[1], h = +m[2];
    return w >= 120 && h >= 120 ? { x1: 0, y1: 0, w, h } : null;
  }

  function computeGeom(grow) {
    const refs = MOOD.refs;
    if (!refs.length) {
      geom = pageSize() || { x1: 0, y1: 0, w: 1200, h: 800 };
      return;
    }
    let x1 = Math.min(...refs.map((r) => r.x)) - PAD_X;
    let y1 = Math.min(...refs.map((r) => r.y)) - PAD_TOP;
    let x2 = Math.max(...refs.map((r) => r.x + r.w)) + PAD_X;
    let y2 = Math.max(...refs.map((r) => r.y + r.h)) + PAD_BOTTOM;
    const sheet = pageSize();
    if (sheet) {  // a pinned page never clips what was drawn on it
      x1 = Math.min(x1, sheet.x1);
      y1 = Math.min(y1, sheet.y1);
      x2 = Math.max(x2, sheet.x1 + sheet.w);
      y2 = Math.max(y2, sheet.y1 + sheet.h);
    }
    if (grow && geom.w > 1) {
      x1 = Math.min(x1, geom.x1);
      y1 = Math.min(y1, geom.y1);
      x2 = Math.max(x2, geom.x1 + geom.w);
      y2 = Math.max(y2, geom.y1 + geom.h);
    }
    geom = { x1, y1, w: Math.max(1, x2 - x1), h: Math.max(1, y2 - y1) };
  }

  // ---------------------------------------------------------------- markup
  function captionHTML(r) {
    if (!r.note || r.kind === "text" || r.kind === "url") return "";
    const bits = [`<span class="id">${esc(r.id)}</span>`];
    // first card of a group names the group once the label above it has no room
    const g = (MOOD.groups || []).find((x) => x.members && x.members[0] === r.id);
    if (g && g.label) bits.unshift(`<span class="gn">${esc(g.label)}</span>`);
    if (r.by) bits.push(`<span class="by">${esc(r.by)}</span>`);
    bits.push(`<span class="txt">${esc(r.note)}</span>`);
    // captions stay legible at any zoom (sized in screen px by --k); only the
    // small supplementary note inside a link card is dropped when far away
    // A clamped caption is the only copy of that sentence on an editor page:
    // the viewer has always carried the full text in title=, and without it a
    // reader who cannot hover precisely gets half a phrase and no way to ask.
    return `<div class="cap" title="${esc(r.note)}" style="top:calc(100% + calc(3px * var(--k, 1)))">${bits.join("")}</div>`;
  }

  /* Same choice as the viewer makes at build time (moodview._swatch_ink): put the
     hex in whichever ink actually wins on contrast, not white by default. */
  function swatchInk(raw) {
    let h = String(raw || "").trim().replace(/^#/, "");
    if (h.length === 3) h = h.split("").map((c) => c + c).join("");
    if (!/^[0-9a-f]{6}$/i.test(h)) return "on-paper";
    const ch = (i) => {
      const c = parseInt(h.slice(i, i + 2), 16) / 255;
      return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    };
    const lum = 0.2126 * ch(0) + 0.7152 * ch(2) + 0.0722 * ch(4);
    return (lum + 0.05) / (0.0106 + 0.05) >= (0.8526 + 0.05) / (lum + 0.05) ? "on-ink" : "on-paper";
  }

  function refInner(r) {
    if (r.kind === "img") {
      // History snapshots drop the inline preview to stay small. Remember each
      // preview once, keyed by ref id, so an undo puts the picture back instead
      // of pointing at a file the page may not be able to reach.
      if (r.src && r.src.slice(0, 5) === "data:" && !MEDIA.has(r.id)) MEDIA.set(r.id, r.src);
      const src = r.src || MEDIA.get(r.id) || (/^media\//.test(r.raw || "") ? r.raw : "");
      if (r.missing || !src) return esc(r.raw);
      return `<img src="${esc(src)}" alt="${esc(r.note || r.raw)}" draggable="false">`;
    }
    if (r.kind === "color") return `<div class="hex ${swatchInk(r.raw)}">${esc(r.raw)}</div>`;
    if (r.kind === "text") {
      const by = r.by ? `<span class="by">${esc(r.by)}</span>` : "";
      return `<div style="width:100%"><span class="q">${esc(r.note || r.raw)}</span>${by}</div>`;
    }
    let host = r.raw, rest = "";
    try {
      const u = new URL(r.raw);
      host = (u.hostname || r.raw).replace("www.", "");
      rest = u.pathname === "/" ? "" : u.pathname;
    } catch (_) { /* keep raw */ }
    return `<span class="lk">link</span><span class="host">${esc(host)}`
      + (rest ? `<em>${esc(rest)}</em>` : "")
      + `</span><span class="note">${esc(r.note || "no note yet")}</span>`
      + `<span class="go">open ↗</span>`;
  }

  function refHTML(r) {
    let cls = `ref k-${r.kind}`;
    if (r.kind === "img" && (r.missing || !r.src)) cls += " missing";
    let style = `left:${L(r.x)};top:${T(r.y)};width:${Wp(r.w)};height:${Hp(r.h)}`;
    if (r.kind === "color") style = `background:${esc(r.raw)};` + style;
    const tip = [r.id, r.by, (r.tags || []).join(", "), r.prio ? `prio ${r.prio}` : ""]
      .filter(Boolean).join(" · ");
    return `<div class="${cls}" style="${style}" data-id="${esc(r.id)}" data-prio="${esc(r.prio || "")}" tabindex="0" role="button"${tip ? ` title="${esc(tip)}" aria-label="${esc(tip)}"` : ""}>`
      + `<div class="frame">${refInner(r)}</div>${captionHTML(r)}</div>`;
  }

  /* A moodboard is judged at whatever zoom it opens at, and a caption that is
     legible at 36% is physically bigger than the gap between rows: attached to
     its card it lands on the card below and the sheet turns to porridge. The
     map-label rule is the honest fix — keep a caption where it can sit clear of
     every other card, drop the rest under hover, focus or selection. Priority
     comes from the board's own prio field so the author decides what survives. */
  function declutterCaptions() {
    if (!layers) return;
    const caps = $$(".cap", layers.refs);
    if (!caps.length) return;
    const els = $$(".ref", layers.refs);
    const rects = els.map((el) => el.getBoundingClientRect());
    // Captions are screen-space (--k), so they stay readable far below the
    // width at which a card stops carrying a picture. 140 px is where the card
    // stops being able to hold a caption outside its own frame — below that the
    // words either go over the artwork or collide with the next row, so the
    // layer goes quiet in one class and comes back on hover, focus or
    // selection: the camera decides, not the author.
    let narrow = 0;
    for (const r of rects) if (r.width < 140) narrow++;
    const quiet = narrow > rects.length * 0.6;
    if (layers.refs.classList.contains("caps-quiet") !== quiet) {
      layers.refs.classList.toggle("caps-quiet", quiet);
      // Say it once, where the missing words are explained, not on every zoom.
      if (quiet) say("notes start here · hover for all of it");
    }
    if (quiet) return;

    // Only cards near a caption can collide with it, so keep a coarse grid of
    // the screen instead of walking 800 rects for each of 800 captions.
    const CELL = 260;
    const grid = new Map();
    const cellKey = (gx, gy) => gx + ":" + gy;
    rects.forEach((r, i) => {
      for (let gx = Math.floor(r.left / CELL); gx <= Math.floor(r.right / CELL); gx++) {
        for (let gy = Math.floor(r.top / CELL); gy <= Math.floor(r.bottom / CELL); gy++) {
          const k = cellKey(gx, gy);
          if (!grid.has(k)) grid.set(k, []);
          grid.get(k).push({ el: els[i], r });
        }
      }
    });
    const near = (r) => {
      const out = [];
      for (let gx = Math.floor(r.left / CELL); gx <= Math.floor(r.right / CELL); gx++) {
        for (let gy = Math.floor(r.top / CELL); gy <= Math.floor(r.bottom / CELL); gy++) {
          const cell = grid.get(cellKey(gx, gy));
          if (cell) for (const b of cell) out.push(b);
        }
      }
      return out;
    };
    const prio = (c) => {
      const ref = byId(c.parentElement.dataset.id);
      return ref && ref.prio ? Number(ref.prio) : 9;
    };
    const hit = (a, b, pad) => !(
      a.right + pad <= b.left || b.right + pad <= a.left ||
      a.bottom + pad <= b.top || b.bottom + pad <= a.top
    );
    // The sheet, not the viewport, is the boundary: a caption that runs off the
    // bottom of the paper lands on the grey surround and reads as a dropped
    // element. Anything that cannot sit on the sheet degrades to one line and
    // then to the in-card chip, both of which stay on paper.
    const _w = document.getElementById("world");
    const paper = (_w || layers.refs).getBoundingClientRect();
    // the sheet carries a caption strip below its last row (the ::after skirt),
    // so the words that hang under a card still land on paper
    const paperBottom = paper.bottom + CAPTION_BAND;
    const onPaper = (r) => r.bottom <= paperBottom - 2 && r.right <= paper.right - 2;
    const order = caps.slice().sort((a, b) => prio(a) - prio(b));
    const placed = [];
    // A caption that is still clipped after the ladder says so on hover: the
    // native title costs nothing, needs no layout, and is the only way to read
    // a sentence that had to be cut mid-phrase.
    const stamp = (c) => {
      const clipped = c.scrollWidth > c.clientWidth + 1 || c.scrollHeight > c.clientHeight + 1;
      if (clipped) {
        if (!c.title) c.title = c.textContent.replace(/\s+/g, " ").trim();
      } else if (c.title) c.removeAttribute("title");
    };
    for (const c of order) {
      c.classList.remove("cap--off", "cap--1", "cap--2", "cap--on");
      const own = c.parentElement;
      // the card you are working on keeps its words whatever the zoom
      const picked = state.sel && state.sel.kind === "ref" &&
        state.sel.ids.includes(own.dataset.id);
      const fits = (r) =>
        onPaper(r) &&
        !near(r).some((b) => b.el !== own && hit(r, b.r, 2)) &&
        !placed.some((p) => hit(r, p, 3));
      let r = c.getBoundingClientRect();
      if (picked) { stamp(c); placed.push(r); continue; }
      // A caption that cannot fit whole degrades to one line rather than
      // vanishing: "r3 tight grotesk…" beats an empty gutter. Hover, focus or
      // selecting the card brings the whole sentence back.
      else {
        // One line is the default state, so an over-long sentence is already cut
        // by the time we measure: ask the box itself, not the layout, whether
        // the words fit.
        const cut = () => c.scrollWidth > c.clientWidth + 1 ||
          c.scrollHeight > c.clientHeight + 1;
        let settled = false;
        for (const step of ["cap--2", "cap--1"]) {
          if (!cut() && !c.classList.contains("cap--2") && !c.classList.contains("cap--1")) {
            // whole sentence in the default one line
            r = c.getBoundingClientRect();
            if (fits(r)) { settled = true; break; }
          }
          c.classList.add(step);
          r = c.getBoundingClientRect();
          // a clamped box still overflows when it needs more lines than the clamp
          if (c.scrollHeight <= c.clientHeight + 1 && fits(r)) { settled = true; break; }
          c.classList.remove(step);
          if (step === "cap--2") continue; // ...then one ellipsised line
        }
        if (settled) { stamp(c); placed.push(r); continue; }
        c.classList.add("cap--on");
        stamp(c);
        continue;
      }
    }
  }

  function annotHTML(a) {
    const r = byId(a.ref);
    if (!r) return "";
    const pos = `left:${L(r.x)};top:${T(r.y)};width:${Wp(r.w)};height:${Hp(r.h)}`;
    let shapes = "", cx = 0, cy = 0, hit = "";
    if (a.box && a.box.length === 4) {
      const [x, y, w, h] = a.box;
      shapes = ["halo", "shape"].map((c) =>
        `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="14" class="${c}"/>`).join("");
      hit = `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="14" class="hit"/>`;
      cx = x; cy = y;
    } else if (a.path && a.path.length > 1) {
      const pts = a.path.map((p) => `${p[0]},${p[1]}`).join(" ");
      shapes = ["halo", "shape"].map((c) => `<polyline points="${pts}" class="${c}"/>`).join("");
      cx = a.path[0][0]; cy = a.path[0][1];
    }
    const svg = shapes
      ? `<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">${shapes}${hit}</svg>`
      : "";
    // flip the label to the other side of the anchor when it sits near an edge,
    // so the frame never clips the words (same rule as moodview.py)
    let tag = "";
    if (a.note) {
      const xp = cx / 10, yp = cy / 10;
      const xstyle = xp <= 62 ? `left:${xp.toFixed(2)}%` : `right:${(100 - xp).toFixed(2)}%`;
      const ystyle = yp >= 16
        ? `top:${yp.toFixed(2)}%;transform:translate(0,-100%)`
        : `top:${Math.max(yp, 1.5).toFixed(2)}%;transform:translate(0,6px)`;
      tag = `<div class="tag" style="${xstyle};${ystyle}" title="${esc(a.note)}">${esc(a.note)}</div>`;
    }
    return `<div class="annot" style="${pos}" data-id="${esc(a.id)}" data-ref="${esc(a.ref)}">${svg}${tag}</div>`;
  }

  function groupHTML(g) {
    const members = g.members.map(byId).filter(Boolean);
    if (!members.length) return "";
    const x1 = Math.min(...members.map((m) => m.x)) - 18;
    const y1 = Math.min(...members.map((m) => m.y)) - 24;
    const x2 = Math.max(...members.map((m) => m.x + m.w)) + 18;
    const y2 = Math.max(...members.map((m) => m.y + m.h)) + 32;
    return `<div class="group" style="left:${L(x1)};top:${T(y1)};width:${Wp(x2 - x1)};height:${Hp(y2 - y1)}"`
      + `${g.note ? ` title="${esc(g.note)}"` : ""}><div class="label">${esc(g.label)}</div></div>`;
  }

  function wiresHTML() {
    const out = [];
    for (const l of MOOD.links || []) {
      const a = byId(l.from), b = byId(l.to);
      if (!a || !b) continue;
      const ax = a.x + a.w / 2, ay = a.y + a.h / 2;
      const bx = b.x + b.w / 2, by = b.y + b.h / 2;
      const mx = (ax + bx) / 2;
      out.push(`<path d="M${ax},${ay} C${mx},${ay} ${mx},${by} ${bx},${by}"/>`);
    }
    if (!out.length) return "";
    const pad = 60;
    return `<svg class="wires" viewBox="${geom.x1 - pad} ${geom.y1 - pad} ${geom.w + pad * 2} ${geom.h + pad * 2}"`
      + ` preserveAspectRatio="none" aria-hidden="true">${out.join("")}</svg>`;
  }

  // ---------------------------------------------------------------- paint
  let layers = null;

  function buildLayers() {
    $$(":scope > .ref, :scope > .annot, :scope > .group, :scope > svg", world).forEach((n) => n.remove());
    layers = {
      wires: document.createElement("div"),
      groups: document.createElement("div"),
      refs: document.createElement("div"),
      annots: document.createElement("div"),
      overlay: document.createElement("div"),
    };
    layers.wires.className = "ed-layer ed-layer-wires";
    layers.groups.className = "ed-layer ed-layer-groups";
    layers.refs.className = "ed-layer ed-layer-refs";
    layers.annots.className = "ed-layer ed-layer-annots";
    layers.overlay.className = "ed-layer ed-layer-overlay";
    Object.values(layers).forEach((n) => world.appendChild(n));
  }

  function paint(opts) {
    opts = opts || {};
    if (!layers) buildLayers();
    computeGeom(opts.shrink !== true);
    world.style.width = `${geom.w}px`;
    world.style.height = `${geom.h}px`;
    world.style.setProperty("--wd", `${geom.w}px`);
    world.style.setProperty("--wh", `${geom.h}px`);

    // a full repaint is how this editor stays simple, so it must not take the
    // keyboard with it: an arrow-nudge keeps the card you were on focused
    const active = document.activeElement;
    const keep = active && active.dataset ? active.dataset.id : null;

    layers.wires.innerHTML = wiresHTML();
    layers.groups.innerHTML = MOOD.groups.map(groupHTML).join("");
    layers.refs.innerHTML = MOOD.refs.map(refHTML).join("");
    layers.annots.innerHTML = MOOD.annots.map(annotHTML).join("");
    // focus lives on the card, so it has to survive the rebuild too
    wireCardKeys();
    const empty = $("#ed-empty");
    if (empty) empty.hidden = MOOD.refs.length > 0;
    if (keep) {
      const back = layers.refs.querySelector(`.ref[data-id="${keep}"]`);
      if (back) back.focus({ preventScroll: true });
    }
    if (opts.fit) fit();
    declutterCaptions();
    updateOverlay();
    syncInspector();
    placeChrome();
  }

  // Geometry-only changes (a nudge, a drag that ends where it started) touch the
  // same nodes: a full repaint rebuilt all 800 cards to move one, which is how
  // an arrow key took a second. Move the card in place and rebuild only the
  // layers that reference it.
  function repaintGeom(ids) {
    if (!layers) return paint();
    const set = new Set(ids);
    let moved = 0;
    for (const id of set) {
      const r = byId(id);
      const el = layers.refs.querySelector(`.ref[data-id="${String(id).replace(/"/g, '\\"')}"]`);
      if (!r || !el) continue;
      el.style.left = L(r.x);
      el.style.top = T(r.y);
      el.style.width = Wp(r.w);
      el.style.height = Hp(r.h);
      moved++;
    }
    if (!moved) return paint();
    if (MOOD.groups.some((g) => g.members.some((m) => set.has(m)))) {
      layers.groups.innerHTML = MOOD.groups.map(groupHTML).join("");
    }
    if (MOOD.annots.some((a) => set.has(a.ref))) {
      layers.annots.innerHTML = MOOD.annots.map(annotHTML).join("");
    }
    if ((MOOD.links || []).some((l) => set.has(l.from) || set.has(l.to))) {
      layers.wires.innerHTML = wiresHTML();
    }
    updateOverlay();
    syncInspector();
    declutterCaptions();
  }

  // ---------------------------------------------------------------- selection
  function select(kind, ids, additive) {
    if (additive && state.sel && state.sel.kind === kind) {
      const merged = state.sel.ids.filter((id) => !ids.includes(id))
        .concat(ids.filter((id) => !state.sel.ids.includes(id)));
      state.sel = merged.length ? { kind, ids: merged } : null;
    } else {
      // clicking an item that is already selected keeps it selected: a click is
      // the start of a drag far more often than it is a request to deselect
      state.sel = ids.length ? { kind, ids } : null;
    }
    updateOverlay();
    renderInspector();
    say(describeSelection());
  }

  function selectedRefs() {
    if (!state.sel || state.sel.kind !== "ref") return [];
    return state.sel.ids.map(byId).filter(Boolean);
  }

  function selectedAnnots() {
    if (!state.sel || state.sel.kind !== "annot") return [];
    return state.sel.ids.map(annotById).filter(Boolean);
  }

  function selBounds() {
    const refs = selectedRefs();
    if (refs.length) {
      const x1 = Math.min(...refs.map((r) => r.x));
      const y1 = Math.min(...refs.map((r) => r.y));
      const x2 = Math.max(...refs.map((r) => r.x + r.w));
      const y2 = Math.max(...refs.map((r) => r.y + r.h));
      return { x1, y1, x2, y2, w: x2 - x1, h: y2 - y1, kind: "ref" };
    }
    const anns = selectedAnnots();
    if (anns.length === 1) {
      const a = anns[0], r = byId(a.ref);
      if (r) {
        let bx, by, bw, bh;
        if (a.box) {
          [bx, by, bw, bh] = a.box;
        } else if (a.path && a.path.length > 1) {
          const xs = a.path.map((p) => p[0]), ys = a.path.map((p) => p[1]);
          bx = Math.min(...xs); by = Math.min(...ys);
          bw = Math.max(...xs) - bx; bh = Math.max(...ys) - by;
        }
        if (bw != null && bw > 0 && bh > 0) {
          const x1 = r.x + (bx / 1000) * r.w;
          const y1 = r.y + (by / 1000) * r.h;
          return {
            x1, y1, x2: x1 + (bw / 1000) * r.w, y2: y1 + (bh / 1000) * r.h,
            w: (bw / 1000) * r.w, h: (bh / 1000) * r.h, kind: "annot",
          };
        }
      }
    }
    return null;
  }

  // A card could only be selected with a real pointer press — no keyboard path,
  // no announced state. Cards are focusable in the editor only; the read-only
  // view stays a document rather than a form.
  function wireCardKeys() {
    $$(".ref", layers.refs).forEach((el) => {
      if (el.dataset.keys === "1") return;
      el.dataset.keys = "1";
      el.tabIndex = 0;
      el.setAttribute("role", "button");
      const r = byId(el.dataset.id);
      if (r) el.setAttribute("aria-label", `card ${r.id}${r.note ? ": " + r.note : ""}`);
      el.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        e.stopPropagation();
        select("ref", [el.dataset.id]);
      });
      // keyboard focus opens the same ticket as hover, so the measured line
      // count has to be in place before :focus-within paints it
      el.addEventListener("focusin", () => openCap(el));
    });
  }

  function syncCardAria() {
    if (!layers) return;
    $$(".ref", layers.refs).forEach((el) => {
      const on = !!(state.sel && state.sel.kind === "ref" && state.sel.ids.includes(el.dataset.id));
      el.classList.toggle("sel", on);
      el.setAttribute("aria-selected", on ? "true" : "false");
      if (on) openCap(el);
    });
  }

  function updateOverlay() {
    if (!layers) return;
    syncCardAria();
    const sel = $("#ed-sel");
    if (!sel) return;
    const b = selBounds();
    if (!b) { sel.hidden = true; return; }
    const multi = state.sel && state.sel.ids.length > 1;
    sel.hidden = false;
    sel.dataset.kind = b.kind;
    sel.style.left = L(b.x1);
    sel.style.top = T(b.y1);
    sel.style.width = Wp(b.w);
    sel.style.height = Hp(b.h);
    sel.classList.toggle("multi", !!multi);
    const badge = $("#ed-sel-size");
    if (badge) badge.textContent = `${Math.round(b.w)} × ${Math.round(b.h)}`;
  }

  function describeSelection() {
    if (!state.sel) return "nothing selected";
    const n = state.sel.ids.length;
    if (state.sel.kind === "ref") return n === 1 ? `${state.sel.ids[0]} selected` : `${n} references selected`;
    const a = selectedAnnots()[0];
    return n === 1 ? `mark on ${a ? a.ref : ""}` : `${n} marks selected`;
  }

  // ---------------------------------------------------------------- inspector
  // the inspector is a readout as much as an editor: during a drag it has to
  // show the numbers the board is really at, without rebuilding the inputs the
  // user may be typing in
  function syncInspector() {
    const box = $("#ed-insp");
    if (!box || box.hidden) return;
    const set = (f, v) => {
      const i = box.querySelector(`input[data-f="${f}"]`);
      if (i && document.activeElement !== i) i.value = String(Math.round(v));
    };
    const refs = selectedRefs();
    const anns = selectedAnnots();
    if (refs.length === 1) {
      const r = refs[0];
      set("x", r.x); set("y", r.y); set("w", r.w); set("h", r.h);
    } else if (anns.length === 1 && anns[0].box) {
      const a = anns[0];
      set("bx", a.box[0]); set("by", a.box[1]); set("bw", a.box[2]); set("bh", a.box[3]);
    } else if (refs.length > 1) {
      // the group box follows a drag the same way a single card's does
      const b = selBounds();
      if (b) { set("gx", b.x1); set("gy", b.y1); set("gw", b.w); set("gh", b.h); }
    }
  }

  // The rail is always reserved, so it must always say something: an empty
  // strip of paper on the right made the sheet look off-centre and left a
  // stranger with no map of the file they are editing.
  function boardPanelHTML() {
    const n = MOOD.refs.length;
    const a = MOOD.annots.length;
    const g = MOOD.groups.length;
    const counts = [
      `${n} ${n === 1 ? "reference" : "references"}`,
      a ? `${a} ${a === 1 ? "mark" : "marks"}` : "",
      g ? `${g} ${g === 1 ? "group" : "groups"}` : "",
    ].filter(Boolean).join(" · ");
    // A board with no cards cannot be clicked or dragged: the first-run copy
    // names the three ways to put something on the sheet instead, and does not
    // repeat the two shortcut lines already printed inside the empty panel.
    const tips = n
      ? `<ul class="insp-tips">
        <li><kbd>click</kbd> a card to edit it</li>
        <li><kbd>drag</kbd> to move · <kbd>space</kbd> pans</li>
        <li><kbd>N</kbd> mark · <kbd>T</kbd> text · <kbd>?</kbd> keys</li>
      </ul>`
      : `<ul class="insp-tips">
        <li><kbd>⌘V</kbd> paste a picture</li>
        <li><kbd>I</kbd> place a file · <kbd>U</kbd> a link</li>
        <li><kbd>T</kbd> a text card · <kbd>?</kbd> every key</li>
      </ul>`;
    return `
      <div class="row head"><b>moodboard</b><span>${n ? "editing" : "empty"}</span></div>
      <p class="insp-counts">${esc(counts)}</p>
      ${tips}`;
  }

  function railFoot(on) {
    const f = $("#ed-railfoot") || (() => {
      const el = ensure("#ed-railfoot", "div");
      if (el) {
        el.innerHTML = `<div class="rf-hd"><b>keys</b><span>? for all of them</span></div>` +
          helpKeysHTML(KEYS_QUICK);
      }
      return el;
    })();
    if (f) f.hidden = !on;
  }

  // The inspector is a column, not an overlay, so the board's frame depends on
  // whether the card is mounted — and the frame used to be whatever it was
  // when the card was absent. At 800 a selection opened a 210x270 card at
  // (572,56) over #world 168..632 and covered 51.4px (37%) of the right-hand
  // column while the sheet never moved. Re-fit when the column's presence
  // changes; a hand-zoomed camera (cam.auto === false) is left alone.
  function renderInspector() {
    const box = $("#ed-insp");
    const wasVisible = !!(box && !box.hidden && box.getClientRects().length);
    paintInspector();
    if (!cam || !cam.auto) return;
    const isVisible = !!(box && !box.hidden && box.getClientRects().length);
    if (isVisible !== wasVisible) fit();
  }

  function paintInspector() {
    // the dock's enabled set depends on what is selected (duplicate/delete), so
    // every selection change has to re-sync it, not just the undo stack
    syncDock();
    const box = $("#ed-insp");
    if (!box) return;
    const refs = selectedRefs();
    const anns = selectedAnnots();
    box.classList.remove("welcome");
    if (!state.sel) {
      // an empty sheet still gets the column: hiding it moved the paper edge
      // 187px between the empty and loaded boards, so the same board looked
      // like two different products before and after the first paste
      box.hidden = false;
      box.classList.add("welcome");
      box.innerHTML = boardPanelHTML();
      // with nothing selected the rail's only job is orientation, so the keymap
      // closes the column at the bottom instead of leaving it open
      railFoot(true);
      return;
    }
    railFoot(false);
    box.hidden = false;

    if (refs.length === 1) {
      const r = refs[0];
      const targetLabel = r.kind === "url" ? "link" : r.kind === "img" ? "file" : r.kind === "color" ? "hex" : "text";
      const targetValue = r.kind === "text" ? (r.note || "") : (r.raw || "");
      box.innerHTML = `
        <div class="row head"><b>${esc(r.id)}</b><span>${esc(r.kind)}</span>
          <button data-cmd="sel.duplicate" title="Duplicate (⌘D)">${icon("copy")}</button>
          <button data-cmd="sel.delete" title="Delete (⌫)">${icon("trash")}</button>
        </div>
        <div class="row nums">
          <label>x<input data-f="x" type="number" step="1" value="${Math.round(r.x)}"></label>
          <label>y<input data-f="y" type="number" step="1" value="${Math.round(r.y)}"></label>
          <label>w<input data-f="w" type="number" step="1" value="${Math.round(r.w)}"></label>
          <label>h<input data-f="h" type="number" step="1" value="${Math.round(r.h)}"></label>
        </div>
        <label class="wide">${targetLabel}
          <input data-s="target" type="text" spellcheck="false" value="${esc(targetValue)}"${r.kind === "color" ? ' placeholder="#RRGGBB"' : ""}></label>
        ${r.kind === "text" ? "" : `<label class="wide">note
          <textarea data-s="note" rows="2" spellcheck="false" placeholder="what this reference is for">${esc(r.note || "")}</textarea></label>`}
        <div class="row nums">
          <label>by<input data-s="by" type="text" spellcheck="false" value="${esc(r.by || "")}" placeholder="human"></label>
          <label>prio<input data-s="prio" type="number" min="1" max="5" step="1" value="${esc(r.prio || "")}" placeholder="1-5"></label>
        </div>
        <label class="wide">tags
          <input data-s="tags" type="text" spellcheck="false" value="${esc((r.tags || []).join(", "))}" placeholder="dark, warm"></label>
        <div class="row tools" role="toolbar" aria-label="stacking order">
          ${btn("order.front", "front", "Bring to front")}
          ${btn("order.fwd", "fwd", "Bring forward")}
          ${btn("order.bwd", "bwd", "Send backward")}
          ${btn("order.back", "back", "Send to back")}
        </div>`;
      // a note is a sentence, so the field grows to hold it: at 206px wide the
      // 2-row box still clipped 48px of text into 34 and had to be scrolled
      const nt = box.querySelector('textarea[data-s="note"]');
      if (nt) {
        nt.style.height = "auto";
        nt.style.height = `${Math.min(150, Math.max(30, nt.scrollHeight + 2))}px`;
      }
      return;
    }
    if (anns.length === 1 && anns[0].box) {
      const a = anns[0];
      box.innerHTML = `
        <div class="row head"><b>${esc(a.id)}</b><span>mark on ${esc(a.ref)}</span>
          <button data-cmd="sel.delete" title="Delete (⌫)">${icon("trash")}</button>
        </div>
        <div class="row nums">
          <label>x<input data-f="bx" type="number" step="1" value="${Math.round(a.box[0])}"></label>
          <label>y<input data-f="by" type="number" step="1" value="${Math.round(a.box[1])}"></label>
          <label>w<input data-f="bw" type="number" step="1" value="${Math.round(a.box[2])}"></label>
          <label>h<input data-f="bh" type="number" step="1" value="${Math.round(a.box[3])}"></label>
        </div>`;
      return;
    }
    // more than one thing selected: the selection's box is editable as one
    // object, and the geometry verbs sit right under the numbers that show them
    const b = selBounds();
    const few = refs.length < 3;
    const many = refs.length + anns.length;
    const num = (f, label, v) => `<label>${label}<input data-f="${f}" type="number" step="1" value="${Math.round(v)}"></label>`;
    box.innerHTML = `
      <div class="row head"><b>${many}</b><span>selected</span>
        <button data-cmd="sel.duplicate" title="Duplicate (⌘D)">${icon("copy")}</button>
        <button data-cmd="sel.delete" title="Delete (⌫)">${icon("trash")}</button>
      </div>
      ${refs.length && b ? `<div class="row nums">
        ${num("gx", "x", b.x1)}${num("gy", "y", b.y1)}${num("gw", "w", b.w)}${num("gh", "h", b.h)}
      </div>
      <div class="row tools" role="toolbar" aria-label="align selection">
        ${btn("align.left", "al", "Align left edges")}
        ${btn("align.hcenter", "ac", "Align horizontal centres")}
        ${btn("align.right", "ar", "Align right edges")}
        ${btn("align.top", "at", "Align top edges")}
        ${btn("align.vcenter", "am", "Align vertical centres")}
        ${btn("align.bottom", "ab", "Align bottom edges")}
      </div>
      <div class="row tools" role="toolbar" aria-label="distribute selection">
        ${chip("dist.h", "dh", few ? "Select three or more cards to distribute" : "Equal gaps across", "across", few)}
        ${chip("dist.v", "dv", few ? "Select three or more cards to distribute" : "Equal gaps down", "down", few)}
      </div>` : ""}
      <div class="row tools" role="toolbar" aria-label="stacking order">
        ${btn("order.front", "front", "Bring to front")}
        ${btn("order.fwd", "fwd", "Bring forward")}
        ${btn("order.bwd", "bwd", "Send backward")}
        ${btn("order.back", "back", "Send to back")}
      </div>`;
  }

  function applyInspector(field, value) {
    const v = Number(value);
    if (!Number.isFinite(v)) return;
    const refs = selectedRefs();
    const anns = selectedAnnots();
    if (refs.length > 1 && ["gx", "gy", "gw", "gh"].includes(field)) {
      moveGroup(field.slice(1), v);
      say(`group ${field.slice(1)} set`);
      return;
    }
    if (refs.length === 1) {
      const r = refs[0];
      const pre = snap();
      if (field === "x") r.x = round(v);
      if (field === "y") r.y = round(v);
      if (field === "w") r.w = Math.max(8, round(v));
      if (field === "h") r.h = Math.max(8, round(v));
      if (snap() === pre) return;
      pushSnapshot(pre);
      paint();
      markDirty();
      return;
    }
    if (anns.length === 1 && anns[0].box) {
      const a = anns[0];
      const pre = snap();
      if (field === "bx") a.box[0] = clamp(round(v), 0, 1000 - a.box[2]);
      if (field === "by") a.box[1] = clamp(round(v), 0, 1000 - a.box[3]);
      if (field === "bw") a.box[2] = clamp(round(v), 4, 1000 - a.box[0]);
      if (field === "bh") a.box[3] = clamp(round(v), 4, 1000 - a.box[1]);
      if (snap() === pre) return;
      pushSnapshot(pre);
      paint();
      markDirty();
    }
  }

  // words, provenance and the target itself: the fields a model actually reads
  // out of the .mood, all of which were previously only reachable by hand-editing
  function applyText(field, raw) {
    const refs = selectedRefs();
    if (refs.length !== 1) return;
    const r = refs[0];
    const pre = snap();
    const value = String(raw == null ? "" : raw).trim();
    if (field === "target") {
      if (r.kind === "color") {
        if (!/^#[0-9a-f]{6}$/i.test(value)) { toast("a colour is #RRGGBB"); renderInspector(); return; }
        r.raw = value.toLowerCase();
      } else if (r.kind === "text") {
        r.note = value; r.raw = value;
      } else {
        if (!value) { toast("a reference needs a target"); renderInspector(); return; }
        r.raw = value;
        r.missing = false;
      }
    } else if (field === "note") {
      // a note is one quoted token on one line in the .mood file, so a pasted
      // paragraph has to arrive as a sentence, not as a broken record
      r.note = value.replace(/\s*\n+\s*/g, " ").trim();
    } else if (field === "by") {
      r.by = value;
    } else if (field === "prio") {
      const n = Number(value);
      r.prio = Number.isFinite(n) && n >= 1 && n <= 5 ? String(Math.round(n)) : "";
    } else if (field === "tags") {
      r.tags = value ? value.split(",").map((t) => t.trim()).filter(Boolean) : [];
    } else {
      return;
    }
    if (snap() === pre) return;
    pushSnapshot(pre);
    paint();
    renderInspector();
    markDirty();
    say(`${field} set`);
  }

  function commitField(el) {
    if (!el || !el.dataset) return;
    if (el.dataset.f) applyInspector(el.dataset.f, el.value);
    else if (el.dataset.s) applyText(el.dataset.s, el.value);
  }

  // ---------------------------------------------------------------- history
  // A snapshot is the durable model, not the transport: an inline data URI is a
  // preview of a file that lives in media/, and keeping it here would put ~120
  // copies of every pasted screenshot in memory and in every undo step.
  function snap() {
    const refs = MOOD.refs.map((r) =>
      typeof r.src === "string" && r.src.slice(0, 5) === "data:" && !r.sample
        ? { ...r, src: "" }
        : r
    );
    return JSON.stringify({
      refs, annots: MOOD.annots, groups: MOOD.groups, links: MOOD.links,
      brief: MOOD.brief || {},
    });
  }
  const history = { stack: [], i: -1 };

  // the history holds whole-model states; callers invoke this *after* mutating,
  // so the stack always records the state the user can see
  function pushSnapshot() {
    const s = snap();
    if (history.stack[history.i] === s) return;
    history.stack = history.stack.slice(0, history.i + 1);
    history.stack.push(s);
    if (history.stack.length > 120) history.stack.shift();
    history.i = history.stack.length - 1;
    syncDock();
  }

  function restore(s) {
    const m = JSON.parse(s);
    // Most undo steps move a card or change one line of text. When the set of
    // cards is the same, the DOM does not have to be rebuilt: undo became
    // 1.3 s on an 800-card board because it re-rendered every card to move one.
    const idsOf = (refs) => refs.map((r) => r.id).join(",");
    const sameCards = idsOf(MOOD.refs) === idsOf(m.refs || []) &&
      (MOOD.annots || []).map((a) => a.id).join(",") === (m.annots || []).map((a) => a.id).join(",");
    const before = new Map(MOOD.refs.map((r) => [r.id, r]));
    MOOD.refs = m.refs;
    MOOD.annots = m.annots;
    MOOD.groups = m.groups;
    MOOD.links = m.links;
    if (m.brief) MOOD.brief = m.brief;
    if (typeof syncBriefField === "function") syncBriefField();
    if (state.sel) {
      const live = state.sel.kind === "ref" ? selectedRefs() : selectedAnnots();
      if (!live.length) state.sel = null;
    }
    if (sameCards) {
      const moved = MOOD.refs.filter((r) => {
        const was = before.get(r.id);
        return !was || was.x !== r.x || was.y !== r.y || was.w !== r.w || was.h !== r.h;
      }).map((r) => r.id);
      const texts = MOOD.refs.some((r) => {
        const was = before.get(r.id);
        return was && (was.note !== r.note || was.raw !== r.raw || was.src !== r.src);
      });
      if (!texts) {
        if (moved.length) repaintGeom(moved);
        else { updateOverlay(); syncInspector(); }
        renderInspector();
        markDirty();
        return;
      }
    }
    paint();
    renderInspector();
    markDirty();
  }

  // What an undo *did*, in the board's own terms ("r1 back at 80, 64"), so the
  // status line describes the world instead of naming the command that ran.
  function diffNote(aJson, bJson) {
    let A, B;
    try { A = JSON.parse(aJson); B = JSON.parse(bJson); } catch (_) { return ""; }
    if (!A || !B) return "";
    const ma = new Map((A.refs || []).map((r) => [r.id, r]));
    const mb = new Map((B.refs || []).map((r) => [r.id, r]));
    const added = [...mb.keys()].filter((id) => !ma.has(id));
    const gone = [...ma.keys()].filter((id) => !mb.has(id));
    if (added.length || gone.length) {
      if (added.length === 1 && !gone.length) return `${added[0]} is back`;
      if (gone.length === 1 && !added.length) return `${gone[0]} gone again`;
      return `${added.length} back, ${gone.length} gone`;
    }
    const moved = [];
    for (const [id, r] of mb) {
      const o = ma.get(id);
      if (!o) continue;
      if (o.x !== r.x || o.y !== r.y) moved.push({ id, at: `${Math.round(r.x)}, ${Math.round(r.y)}` });
      else if (o.w !== r.w || o.h !== r.h) moved.push({ id, size: `${Math.round(r.w)} × ${Math.round(r.h)}` });
    }
    if (moved.length === 1) return moved[0].size ? `${moved[0].id} back to ${moved[0].size}` : `${moved[0].id} back at ${moved[0].at}`;
    if (moved.length) return `${moved.length} cards back where they were`;
    for (const [id, r] of mb) {
      const o = ma.get(id);
      if (o && (o.note !== r.note || o.raw !== r.raw)) return `${id}'s text is back`;
    }
    const an = (A.annots || []).length, bn = (B.annots || []).length;
    if (an !== bn) return `${bn} ${bn === 1 ? "mark" : "marks"}`;
    return "";
  }

  function undo() {
    if (history.i <= 0) { say("nothing to undo — this is the board you opened"); return; }
    const was = history.stack[history.i];
    history.i -= 1;
    restore(history.stack[history.i]);
    const note = diffNote(was, history.stack[history.i]);
    say(`${note || "last change undone"} · ${history.i} ${history.i === 1 ? "step" : "steps"} back`);
  }

  function redo() {
    if (history.i >= history.stack.length - 1) { say("nothing to redo — this is the newest state"); return; }
    history.i += 1;
    restore(history.stack[history.i]);
    const note = diffNote(history.stack[history.i - 1], history.stack[history.i]);
    say(`${note || "change reapplied"} · ${history.stack.length - 1 - history.i} forward`);
  }

  function markDirty() {
    const d = snap() !== savedSnap;
    document.body.classList.toggle("dirty", d);
    const bare = document.title.replace(/^● /, "");
    document.title = d ? `● ${bare}` : bare;
    const b = $('[data-cmd="board.save"]');
    if (b) b.classList.toggle("dirty", d && !b.disabled && !b.classList.contains("is-off"));
    syncDock();
  }

  function syncDock() {
    const u = $('[data-cmd="edit.undo"]');
    const r = $('[data-cmd="edit.redo"]');
    // "looks off" and "is off" have to be the same fact: a button dimmed to
    // 28% but still in the tab order states two things at once, and a keyboard
    // user finds out at the moment of pressing. Disabled is what it means.
    // aria-disabled, never the attribute: the dock already says "off" two ways
    // (a refused write, an empty history) and only one of them was reachable by
    // keyboard, so tab order visited save/export but skipped undo. One policy
    // for every inert control: focusable, aria-disabled, and a title that says
    // why — pressing it prints that sentence in the status line.
    const setOff = (b, off, why) => {
      if (!b) return;
      b.classList.toggle("is-off", off);
      if (off) {
        if (b.dataset.t0 === undefined) b.dataset.t0 = b.getAttribute("title") || "";
        b.setAttribute("aria-disabled", "true");
        b.title = why || b.dataset.t0;
      } else {
        b.removeAttribute("aria-disabled");
        if (b.dataset.t0 !== undefined) { b.title = b.dataset.t0; delete b.dataset.t0; }
      }
    };
    setOff(u, history.i <= 0, "nothing to undo yet");
    setOff(r, history.i >= history.stack.length - 1, "nothing to redo yet");
    // duplicate and delete act on a selection; with nothing selected they were
    // full-strength buttons that did nothing when pressed
    setOff($('[data-cmd="sel.duplicate"]'), !state.sel, "select a card first");
    setOff($('[data-cmd="sel.delete"]'), !state.sel, "select a card first");
  }

  // A page with no host behind it cannot write. Say so once, on the two
  // controls that would otherwise promise a write, and say it as a real
  // disabled state so the mouse, the keyboard and the 28% dim all agree.
  const NO_HOST_REASON = "not saved — this is a preview copy with no file behind it";
  function markNoHost() {
    [["board.save", true], ["board.export", false]].forEach(([cmd]) => {
      const b = document.querySelector(`[data-cmd="${cmd}"]`);
      if (!b) return;
      b.classList.add("is-off");
      b.dataset.off = "local";
      // aria-disabled, not disabled: the built-in attr removes the button from
      // the tab order, so the only explanation of why the write is refused
      // lived in a title a keyboard user could never focus. The command itself
      // already refuses in the reader's language, so a click still explains it.
      b.setAttribute("aria-disabled", "true");
      b.classList.remove("dirty");
      if (document.getElementById("ed-say")) b.setAttribute("aria-describedby", "ed-say");
      // One sentence for one fact. The title used to say "run serve.py", which
      // is false for a published preview, while the click said "preview copy";
      // two explanations of one dead control read as two bugs. The ⌘S in the
      // button's own label goes too — the help omits that key here precisely
      // because it cannot work, so the label must not promise it either.
      b.title = NO_HOST_REASON;
      b.setAttribute("aria-label", b.getAttribute("aria-label").replace(/\s*\(⌘S\)/, ""));
      // the label under the pair, not under each button: one fact, one word
      const pair = b.closest(".pair");
      if (pair) pair.dataset.off = "local only";
    });
    // the status line already says this once; a second copy in a toast over the
    // board is noise, and the reason belongs in the disabled button's title
    say("preview copy — nothing here is written to disk");
  }

  // ---------------------------------------------------------------- hud
  const hud = { el: null };

  function showHud(e, extra) {
    if (!hud.el) {
      hud.el = ensure("#ed-hud", "div");
      hud.el.innerHTML = '<span class="t"></span><span class="c"></span>';
    }
    const t = $(".t", hud.el), c = $(".c", hud.el);
    t.textContent = TOOL_KEY[state.tool] || state.tool;
    const bits = [];
    if (extra) bits.push(extra);
    else if (hovered) {
      const isAnnot = hovered.kind === "annot";
      const a = isAnnot ? annotById(hovered.id) : null;
      const r = isAnnot ? (a ? byId(a.ref) : null) : byId(hovered.id);
      if (r) bits.push(r.id);
      if (isAnnot) bits.push("mark");
      const note = isAnnot ? (a && a.note) : (r && r.note);
      // The caption under the pointer opens to its full note by itself; printing
      // the same sentence again in a bar that lands on top of it (339.6x50.5 at
      // 266,138 — 100px past the paper, over the inspector's left edge) hid the
      // words it was quoting. Marks have no caption, so they keep their note.
      if (isAnnot && note) bits.push(`“${short(note, 110)}”`);
      if (r && state.tool === "note") bits.push("drag to mark");
      else if (r && state.tool === "move") bits.push("drag to move");
    } else {
      bits.push(TOOL_HINT[state.tool] || "");
    }
    c.textContent = bits.filter(Boolean).join(" · ");
    // clamped to the stage, not the window: the reserved column is not ours
    const sr = stageRect();
    const x = clamp(e.clientX + 16, sr.left + 8,
      Math.max(sr.left + 8, sr.left + sr.width - hud.el.offsetWidth - 10));
    // Above the pointer, not below it: the caption under a card opens downward
    // from the card's bottom edge, and a pill parked at cursor+18 landed on the
    // first line of the very note it was describing (59.4 x 3.1px at 800, and
    // 53.4 x 9.1px at the other fit). Flip below only when there is no room
    // above, which is the one case where the caption cannot be in the way.
    const h = hud.el.offsetHeight;
    const above = e.clientY - h - 10;
    let y = clamp(above >= sr.top + 8 ? above : e.clientY + 18, 8,
      Math.max(8, sr.top + sr.height - h - 10));
    // "Above the pointer" is not enough: a note opens *upward* from its resting
    // line, so with the pointer in the lower half of a card the pill landed on
    // the first line of the note it was quoting (measured 118..140 over a note
    // at 117..189, 21px of overlap). Measure the open caption and park the pill
    // above its top edge; the only thing up there is the artwork, which is what
    // the pointer is already on.
    const capEl = document.querySelector(".ed-layer-refs .ref:hover .cap");
    if (capEl) {
      const cr = capEl.getBoundingClientRect();
      if (y + h > cr.top && y < cr.bottom) y = Math.max(8, cr.top - h - 6);
    }
    hud.el.style.transform = `translate(${x}px, ${y}px)`;
    hud.el.classList.add("on");
  }

  function hideHud() {
    if (hud.el) hud.el.classList.remove("on");
  }

  function placeSay() {
    // the message now lives in the dock's own row and needs no placement
  }

  function say(msg) {
    const el = ensure("#ed-say", "div");
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    el.textContent = msg;
    el.title = msg;
    placeSay();
  }

  // ---------------------------------------------------------------- tools
  const TOOL_KEY = { move: "V", hand: "H", note: "N", text: "T", image: "I", url: "U", color: "C" };
  const TOOL_HINT = {
    move: "drag a card to move · space pans",
    hand: "drag to pan · space also pans",
    note: "drag over a reference to mark a part · click to mark the whole card",
    text: "click anywhere to write",
    image: "click to place · paste an image (⌘V) or drop a file",
    url: "click to place a link card",
    color: "click to place a colour swatch",
  };
  const CURSOR = { move: "default", hand: "grab", note: "crosshair", text: "text", image: "copy", url: "copy", color: "copy" };

  function setTool(tool) {
    if (state.editing) commitEdit();
    state.tool = tool;
    document.body.dataset.tool = tool;
    stage.style.cursor = CURSOR[tool];
    $$("#ed-dock [data-tool]").forEach((b) => {
      const on = b.dataset.tool === tool;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    say(TOOL_HINT[tool]);
    updateOverlay();
  }

  // ---------------------------------------------------------------- hit tests
  function hitTest(e) {
    const el = e.target.closest(".annot, .ref");
    if (!el) return null;
    if (el.classList.contains("annot")) return { kind: "annot", id: el.dataset.id };
    return { kind: "ref", id: el.dataset.id };
  }

  function handleAt(e) {
    const h = e.target.closest("#ed-sel .ed-h");
    return h ? h.dataset.h : null;
  }

  // ---------------------------------------------------------------- gestures
  function begin(e) {
    try { stage.setPointerCapture(e.pointerId); } catch (_) { /* no active pointer */ }
    document.body.classList.add("gesturing");
  }

  function end() {
    document.body.classList.remove("gesturing");
    gesture = null;
    hideGuides();
    hideDraft();
  }

  stage.addEventListener("pointerdown", (e) => {
    if (state.editing && !e.target.closest("#ed-edit")) commitEdit();
    if (e.target.closest(CHROME)) return;
    if (state.space || e.button === 2) { panStart(e); return; }
    if (e.button !== 0) return;

    const side = handleAt(e);
    if (side) { resizeStart(e, side); return; }

    const hit = hitTest(e);
    if (state.tool === "hand") { panStart(e); return; }

    if (state.tool === "note") {
      let ref = null;
      if (hit) {
        if (hit.kind === "ref") ref = byId(hit.id);
        else {
          const a = annotById(hit.id);
          ref = a ? byId(a.ref) : null;
        }
      }
      if (ref) { drawStart(e, ref); return; }
      say("start the drag on a reference to mark it");
      return;
    }
    // the pointer's default action would move focus to the canvas and blur the
    // note box that was just opened, so an inline editor would close on itself
    if (state.tool === "text") { e.preventDefault(); createText(e); return; }
    if (state.tool === "image") { pickImage(e); return; }
    if (state.tool === "url") { e.preventDefault(); createUrl(e); return; }
    if (state.tool === "color") { e.preventDefault(); createColor(e); return; }

    if (hit) {
      // grabbing something that is already part of a selection moves the whole
      // selection: that is the only reason to select several cards at once
      const already = state.sel && state.sel.kind === hit.kind && state.sel.ids.includes(hit.id);
      if (hit.kind === "annot") {
        if (!already || e.shiftKey) select("annot", [hit.id], e.shiftKey);
        const a = selectedAnnots()[0];
        if (a && a.box) annotMoveStart(e);
      } else {
        if (!already || e.shiftKey) select("ref", [hit.id], e.shiftKey);
        moveStart(e);
      }
      return;
    }
    marqueeStart(e);
  });

  function panStart(e) {
    const r = stageRect();
    gesture = { kind: "pan", sx: e.clientX - r.left, sy: e.clientY - r.top, tx0: cam.tx, ty0: cam.ty };
    stage.classList.add("panning");
    stage.style.cursor = "grabbing";
    begin(e);
  }

  function moveStart(e) {
    const refs = selectedRefs();
    if (!refs.length) return;
    gesture = {
      kind: "move", start: toBoard(e), ids: refs.map((r) => r.id),
      orig: refs.map((r) => ({ id: r.id, x: r.x, y: r.y })), pre: snap(), moved: false,
    };
    begin(e);
  }

  function annotMoveStart(e) {
    const a = selectedAnnots()[0];
    gesture = {
      kind: "amove", id: a.id, start: toBoard(e), orig: a.box.slice(), box: a.box.slice(),
      pre: snap(), moved: false,
    };
    begin(e);
  }

  function resizeStart(e, side) {
    const b = selBounds();
    if (!b) return;
    const refs = selectedRefs();
    const single = state.sel.kind === "ref" ? refs[0] : selectedAnnots()[0];
    if (!single) return;
    if (state.sel.kind === "annot" && !single.box) return;
    gesture = {
      kind: "resize", side, start: toBoard(e), bounds: b, pre: snap(), moved: false,
      single: state.sel.kind === "ref" && refs.length === 1 ? single : state.sel.kind === "annot" ? single : null,
      multi: state.sel.kind === "ref" && refs.length > 1,
      origs: refs.map((r) => ({ id: r.id, x: r.x, y: r.y, w: r.w, h: r.h })),
      orig: state.sel.kind === "ref"
        ? { x: single.x, y: single.y, w: single.w, h: single.h }
        : { box: single.box.slice(), ref: byId(single.ref) },
    };
    begin(e);
  }

  function drawStart(e, ref) {
    gesture = { kind: "draw", ref, sx: toBoard(e).x, sy: toBoard(e).y, draft: null, moved: false };
    hovered = { kind: "ref", id: ref.id };
    showDraft(ref, { x: 0, y: 0, w: 0, h: 0 });
    begin(e);
  }

  function marqueeStart(e) {
    // shift adds to the selection instead of replacing it — the one modifier
    // every tool this replaces already uses
    const base = e.shiftKey && state.sel && state.sel.kind === "ref" ? state.sel.ids.slice() : [];
    gesture = { kind: "marquee", start: toBoard(e), moved: false, pre: snap(), base };
    if (!e.shiftKey) { state.sel = null; updateOverlay(); renderInspector(); }
    showMarquee(gesture.start, gesture.start);
    begin(e);
  }

  stage.addEventListener("pointermove", (e) => {
    if (!gesture) {
      if (e.target.closest(CHROME)) { hideHud(); hovered = null; clearHover(); return; }
      const hit = hitTest(e);
      const changed = (hit && hit.id) !== (hovered && hovered.id);
      hovered = hit;
      if (changed) paintHover(hit);
      stage.style.cursor = hit && state.tool === "move" ? "default" : CURSOR[state.tool];
      showHud(e);
      return;
    }

    const b = toBoard(e);
    const g = gesture;

    if (g.kind === "pan") {
      const r = stageRect();
      cam.tx = g.tx0 + (e.clientX - r.left - g.sx);
      cam.ty = g.ty0 + (e.clientY - r.top - g.sy);
      applyCam();
      showHud(e, "pan");
      return;
    }

    if (g.kind === "move") {
      let dx = b.x - g.start.x, dy = b.y - g.start.y;
      if (!e.altKey) {
        const s = snapMove(g.orig, dx, dy);
        dx = s.dx; dy = s.dy;
        drawGuides(s.guides);
      } else hideGuides();
      let moved = false;
      for (const o of g.orig) {
        const r = byId(o.id);
        if (!r) continue;
        r.x = round(o.x + dx);
        r.y = round(o.y + dy);
        const el = layers.refs.querySelector(`.ref[data-id="${r.id}"]`);
        if (el) { el.style.left = L(r.x); el.style.top = T(r.y); }
        moved = moved || Math.abs(dx) > 0.01 || Math.abs(dy) > 0.01;
      }
      g.moved = g.moved || moved;
      for (const a of MOOD.annots) {
        if (!g.ids.includes(a.ref)) continue;
        const el = layers.annots.querySelector(`.annot[data-id="${a.id}"]`);
        const r = byId(a.ref);
        if (el && r) { el.style.left = L(r.x); el.style.top = T(r.y); }
      }
      updateOverlayLive();
      showHud(e, moved ? `Δ ${Math.round(dx)}, ${Math.round(dy)}` : "drag to move");
      return;
    }

    if (g.kind === "amove") {
      const a = annotById(g.id);
      const r = byId(a.ref);
      const dx = ((b.x - g.start.x) / r.w) * 1000;
      const dy = ((b.y - g.start.y) / r.h) * 1000;
      a.box[0] = clamp(round(g.orig[0] + dx), 0, 1000 - g.orig[2]);
      a.box[1] = clamp(round(g.orig[1] + dy), 0, 1000 - g.orig[3]);
      a.box[2] = g.orig[2];
      a.box[3] = g.orig[3];
      g.moved = g.moved || Math.abs(dx) > 0.4 || Math.abs(dy) > 0.4;
      repaintOneAnnot(a);
      updateOverlayLive();
      showHud(e, `${Math.round(a.box[2] / 10)}% × ${Math.round(a.box[3] / 10)}%`);
      return;
    }

    if (g.kind === "resize") {
      const bd = g.bounds;
      const dx = b.x - g.start.x, dy = b.y - g.start.y;
      let { x1, y1, x2, y2 } = bd;
      if (g.side.includes("w")) x1 += dx;
      if (g.side.includes("e")) x2 += dx;
      if (g.side.includes("n")) y1 += dy;
      if (g.side.includes("s")) y2 += dy;

      // the minimum is a screen-space promise: 12 board px at 25% zoom is a
      // three-pixel sliver whose own handles cannot be grabbed again
      const MIN = 14 / cam.scale;
      if (x2 - x1 < MIN) { if (g.side.includes("w")) x1 = x2 - MIN; else x2 = x1 + MIN; }
      if (y2 - y1 < MIN) { if (g.side.includes("n")) y1 = y2 - MIN; else y2 = y1 + MIN; }

      // a dragged edge snaps to the neighbours it is lining up with, exactly
      // like a dragged card does
      if (g.single && !g.multi) {
        const tol = 6 / cam.scale;
        const self = g.origs[0] ? g.origs[0].id : null;
        const ex = [], ey = [];
        for (const o of MOOD.refs) {
          if (o.id === self) continue;
          ex.push(o.x, o.x + o.w);
          ey.push(o.y, o.y + o.h);
        }
        const pick = (v, set) => {
          let best = 0;
          for (const t of set) { const d = t - v; if (Math.abs(d) <= tol && Math.abs(d) > 0 && (!best || Math.abs(d) < Math.abs(best))) best = d; }
          return best;
        };
        if (g.side.includes("w")) x1 += pick(x1, ex);
        if (g.side.includes("e")) x2 += pick(x2, ex);
        if (g.side.includes("n")) y1 += pick(y1, ey);
        if (g.side.includes("s")) y2 += pick(y2, ey);
      }

      if (g.single && g.single.box) {
        const a = g.single, ref = g.orig.ref;
        if (!ref) return;
        a.box = [
          clamp(round(((x1 - ref.x) / ref.w) * 1000), 0, 996),
          clamp(round(((y1 - ref.y) / ref.h) * 1000), 0, 996),
          clamp(round(((x2 - x1) / ref.w) * 1000), 4, 1000 - clamp(round(((x1 - ref.x) / ref.w) * 1000), 0, 996)),
          clamp(round(((y2 - y1) / ref.h) * 1000), 4, 1000 - clamp(round(((y1 - ref.y) / ref.h) * 1000), 0, 996)),
        ];
        repaintOneAnnot(a);
      } else if (g.single) {
        const r = g.single;
        if (e.shiftKey && r.kind === "img") {
          const ratio = g.orig.w / g.orig.h;
          const nh = (x2 - x1) / ratio;
          if (g.side.includes("n")) y1 = y2 - nh; else y2 = y1 + nh;
        }
        r.x = round(x1); r.y = round(y1);
        r.w = round(Math.max(8, x2 - x1)); r.h = round(Math.max(8, y2 - y1));
        const el = layers.refs.querySelector(`.ref[data-id="${r.id}"]`);
        if (el) {
          el.style.left = L(r.x); el.style.top = T(r.y);
          el.style.width = Wp(r.w); el.style.height = Hp(r.h);
        }
      } else if (g.multi) {
        // a group scales as one object, which is the only reason to select a group
        let sx = bd.w > 0 ? (x2 - x1) / bd.w : 1;
        let sy = bd.h > 0 ? (y2 - y1) / bd.h : 1;
        if (e.shiftKey) { const s = Math.max(sx, sy); sx = s; sy = s; }
        for (const o of g.origs) {
          const r = byId(o.id);
          if (!r) continue;
          r.x = round(x1 + (o.x - bd.x1) * sx);
          r.y = round(y1 + (o.y - bd.y1) * sy);
          r.w = round(Math.max(8, o.w * sx));
          r.h = round(Math.max(8, o.h * sy));
          const el = layers.refs.querySelector(`.ref[data-id="${r.id}"]`);
          if (el) {
            el.style.left = L(r.x); el.style.top = T(r.y);
            el.style.width = Wp(r.w); el.style.height = Hp(r.h);
          }
        }
      }
      g.moved = true;
      updateOverlayLive();
      showHud(e, `${Math.round(x2 - x1)} × ${Math.round(y2 - y1)}`);
      return;
    }

    if (g.kind === "draw") {
      const ref = g.ref;
      const x1 = clamp(Math.min(g.sx, b.x), ref.x, ref.x + ref.w);
      const y1 = clamp(Math.min(g.sy, b.y), ref.y, ref.y + ref.h);
      const x2 = clamp(Math.max(g.sx, b.x), ref.x, ref.x + ref.w);
      const y2 = clamp(Math.max(g.sy, b.y), ref.y, ref.y + ref.h);
      g.draft = { x1, y1, x2, y2 };
      g.moved = (x2 - x1 > 4 / cam.scale) || (y2 - y1 > 4 / cam.scale);
      showDraft(ref, { x: x1 - ref.x, y: y1 - ref.y, w: x2 - x1, h: y2 - y1 });
      showHud(e, `${Math.round(x2 - x1)} × ${Math.round(y2 - y1)}`);
      return;
    }

    if (g.kind === "marquee") {
      g.moved = Math.abs(b.x - g.start.x) > 1 || Math.abs(b.y - g.start.y) > 1;
      showMarquee(g.start, b);
      const box = normBox(g.start, b);
      const hits = MOOD.refs.filter((r) => intersect(r, box)).map((r) => r.id);
      const ids = g.base.concat(hits.filter((id) => !g.base.includes(id)));
      state.sel = ids.length ? { kind: "ref", ids } : null;
      updateOverlay();
      renderInspector();
      showHud(e, ids.length ? `${ids.length} refs` : "select");
    }
  });

  function finishGesture(e, cancelled) {
    const g = gesture;
    if (!g) return;
    if (cancelled && (g.kind === "draw" || g.kind === "marquee")) {
      // an interrupted gesture leaves nothing behind
      hideMarquee();
      hideDraft();
      end();
      return;
    }
    try {
      if (stage.hasPointerCapture && stage.hasPointerCapture(e.pointerId)) {
        stage.releasePointerCapture(e.pointerId);
      }
    } catch (_) { /* pointer already gone */ }
    stage.classList.remove("panning");
    stage.style.cursor = state.tool === "hand" ? "grab" : CURSOR[state.tool];

    if (g.kind === "draw") {
      const ref = g.ref;
      let box;
      if (g.moved && g.draft) {
        box = [
          clamp(round(((g.draft.x1 - ref.x) / ref.w) * 1000), 0, 1000),
          clamp(round(((g.draft.y1 - ref.y) / ref.h) * 1000), 0, 1000),
          clamp(round(((g.draft.x2 - g.draft.x1) / ref.w) * 1000), 4, 1000),
          clamp(round(((g.draft.y2 - g.draft.y1) / ref.h) * 1000), 4, 1000),
        ];
        box[2] = Math.min(box[2], 1000 - box[0]);
        box[3] = Math.min(box[3], 1000 - box[1]);
      } else {
        box = [0, 0, 1000, 1000];
      }
      const a = { id: newId("a", MOOD.annots), ref: ref.id, box, path: [], note: "" };
      MOOD.annots.push(a);
      paint();
      select("annot", [a.id]);
      markDirty();
      hideDraft();
      const at = toScreen(ref.x + (box[0] / 1000) * ref.w, ref.y + (box[1] / 1000) * ref.h);
      openEdit({ kind: "annot", id: a.id, isNew: true }, at);
      end();
      return;
    }

    if (g.kind === "move" || g.kind === "amove" || g.kind === "resize") {
      if (snap() !== g.pre) {
        pushSnapshot(g.pre);
        markDirty();
        paint();
        const b = selBounds();
        if (b) say(`${g.kind === "resize" ? "resized" : "moved"} ${Math.round(b.w)} × ${Math.round(b.h)}`);
      } else if (g.kind === "resize") {
        paint();
      }
      end();
      updateOverlay();
      return;
    }

    if (g.kind === "marquee") {
      if (!g.moved) {
        state.sel = null;
        updateOverlay();
        renderInspector();
      }
      end();
      hideMarquee();
      say(describeSelection());
      return;
    }

    if (g.kind === "pan") { end(); return; }
    end();
  }

  stage.addEventListener("pointerup", (e) => finishGesture(e, false));
  stage.addEventListener("pointercancel", (e) => finishGesture(e, true));

  stage.addEventListener("dblclick", (e) => {
    if (e.target.closest(CHROME)) return;
    const hit = hitTest(e);
    if (!hit) { fit(); say(`whole board · ${Math.round(cam.scale * 100)}%`); return; }
    const at = { x: e.clientX, y: e.clientY };
    if (hit.kind === "ref") {
      const r = byId(hit.id);
      if (!r) return;
      openEdit({ kind: r.kind === "text" ? "text" : "caption", id: r.id }, at);
      return;
    }
    const a = annotById(hit.id);
    if (a) openEdit({ kind: "annot", id: a.id }, at);
  });

  stage.addEventListener("wheel", (e) => {
    if (e.target.closest(CHROME)) return;
    e.preventDefault();
    // a trackpad scroll pans — that is what two fingers mean on a canvas — and
    // only a pinch (which arrives as ctrl+wheel) or ⌘-scroll zooms
    if (e.ctrlKey || e.metaKey) {
      const k = Math.exp(-e.deltaY * 0.01);
      zoomAt(e.clientX, e.clientY, cam.scale * k);
      return;
    }
    if (e.shiftKey) { panBy(-e.deltaY, 0); return; }
    panBy(-e.deltaX, -e.deltaY);
  }, { passive: false });

  // ---------------------------------------------------------------- snap / drafts
  function snapMove(orig, dx, dy) {
    const tol = 6 / cam.scale;
    const ids = new Set(orig.map((o) => o.id));
    const xs = [], ys = [];
    for (const r of MOOD.refs) {
      if (ids.has(r.id)) continue;
      xs.push(r.x, r.x + r.w / 2, r.x + r.w);
      ys.push(r.y, r.y + r.h / 2, r.y + r.h);
    }
    xs.push(geom.x1 + PAD_X, geom.x1 + geom.w - PAD_X);
    ys.push(geom.y1 + PAD_TOP, geom.y1 + geom.h - PAD_BOTTOM);

    let bestX = null, bestY = null;
    for (const o of orig) {
      const r = byId(o.id);
      if (!r) continue;
      for (const c of [o.x + dx, o.x + dx + r.w / 2, o.x + dx + r.w]) {
        for (const t of xs) {
          const d = t - c;
          if (Math.abs(d) <= tol && (!bestX || Math.abs(d) < Math.abs(bestX.d))) bestX = { d, at: t };
        }
      }
      for (const c of [o.y + dy, o.y + dy + r.h / 2, o.y + dy + r.h]) {
        for (const t of ys) {
          const d = t - c;
          if (Math.abs(d) <= tol && (!bestY || Math.abs(d) < Math.abs(bestY.d))) bestY = { d, at: t };
        }
      }
    }
    const guides = [];
    if (bestX) { dx += bestX.d; guides.push({ axis: "x", at: bestX.at }); }
    if (bestY) { dy += bestY.d; guides.push({ axis: "y", at: bestY.at }); }
    return { dx, dy, guides };
  }

  function drawGuides(guides) {
    const layer = ensureLayer("#ed-guides");
    layer.innerHTML = guides.map((g) => (g.axis === "x"
      ? `<i class="gx" style="left:${L(g.at)}"></i>`
      : `<i class="gy" style="top:${T(g.at)}"></i>`)).join("");
    layer.classList.toggle("on", guides.length > 0);
  }

  function hideGuides() {
    const l = $("#ed-guides");
    if (l) { l.innerHTML = ""; l.classList.remove("on"); }
  }

  function ensureLayer(id) {
    if (!layers) buildLayers();
    let el = $(id);
    if (!el) {
      el = document.createElement("div");
      el.id = id.replace("#", "");
      layers.overlay.appendChild(el);
    }
    return el;
  }

  function showDraft(ref, b) {
    const l = ensureLayer("#ed-draft");
    l.style.left = L(ref.x + b.x);
    l.style.top = T(ref.y + b.y);
    l.style.width = Wp(Math.max(0, b.w));
    l.style.height = Hp(Math.max(0, b.h));
    l.classList.add("on");
    const t = ensureLayer("#ed-draft-t");
    t.textContent = b.w || b.h ? `${Math.round(b.w)} × ${Math.round(b.h)}` : "";
    t.style.left = L(ref.x + b.x);
    t.style.top = T(ref.y + b.y);
    t.classList.add("on");
  }

  function hideDraft() {
    ["#ed-draft", "#ed-draft-t"].forEach((s) => {
      const el = $(s);
      if (el) el.classList.remove("on");
    });
  }

  function showMarquee(a, b) {
    const l = ensureLayer("#ed-marq");
    const n = normBox(a, b);
    l.style.left = L(n.x1); l.style.top = T(n.y1);
    l.style.width = Wp(n.w); l.style.height = Hp(n.h);
    l.classList.add("on");
  }

  function hideMarquee() {
    const l = $("#ed-marq");
    if (l) l.classList.remove("on");
  }

  function normBox(a, b) {
    const x1 = Math.min(a.x, b.x), y1 = Math.min(a.y, b.y);
    return {
      x1, y1, x2: Math.max(a.x, b.x), y2: Math.max(a.y, b.y),
      w: Math.abs(b.x - a.x), h: Math.abs(b.y - a.y),
    };
  }

  function intersect(r, b) {
    return r.x < b.x2 && r.x + r.w > b.x1 && r.y < b.y2 && r.y + r.h > b.y1;
  }

  function updateOverlayLive() {
    const sel = $("#ed-sel");
    const b = selBounds();
    if (!sel || !b) return;
    sel.style.left = L(b.x1); sel.style.top = T(b.y1);
    sel.style.width = Wp(b.w); sel.style.height = Hp(b.h);
    const badge = $("#ed-sel-size");
    if (badge) badge.textContent = `${Math.round(b.w)} × ${Math.round(b.h)}`;
  }

  function repaintOneAnnot(a) {
    const el = layers.annots.querySelector(`.annot[data-id="${a.id}"]`);
    if (!el) return;
    const tmp = document.createElement("div");
    tmp.innerHTML = annotHTML(a);
    const fresh = tmp.firstElementChild;
    if (fresh) el.replaceWith(fresh);
  }

  // The reveal ticket is measured, not guessed: .cap clamps at 3 lines by
  // default, and a note that wraps to 4 in a 138.8px column lost its last line
  // with no ellipsis (the clamp is silent). The count comes from the caption
  // itself, wrapped, for one synchronous layout read. Measuring the rest state
  // is wrong: at rest the quiet caption is one nowrap line with a 1.15em
  // max-height, so offsetHeight/lineHeight returns 1 for every card and the
  // reveal clamps to the single line it was measured on. The reveal geometry is
  // applied for the read and then restored, and the child text has to wrap too
  // (the quiet layer sets .txt to nowrap). offsetHeight and lineHeight are both
  // layout px, so their ratio is exact at any zoom.
  function openCap(refEl) {
    const cap = $(".cap", refEl);
    if (!cap) return;
    const w = Math.round(cap.getBoundingClientRect().width);
    if (!w) return;
    if (cap.dataset.capw === String(w) && cap.style.getPropertyValue("--capopen")) return;
    const lh = parseFloat(getComputedStyle(cap).lineHeight);
    if (!lh) return;
    const txt = $(".txt", cap);
    const idEl = $(".id", cap), byEl = $(".by", cap);
    const prev = {
      display: cap.style.display, orient: cap.style.webkitBoxOrient,
      clamp: cap.style.getPropertyValue("-webkit-line-clamp"),
      maxh: cap.style.getPropertyValue("max-height"),
      ws: cap.style.whiteSpace, margin: cap.style.marginTop,
      txtWs: txt ? txt.style.whiteSpace : "",
      idD: idEl ? idEl.style.display : "", byD: byEl ? byEl.style.display : ""
    };
    cap.style.display = "-webkit-box";
    cap.style.webkitBoxOrient = "vertical";
    cap.style.setProperty("-webkit-line-clamp", "none");
    cap.style.setProperty("max-height", "none");
    cap.style.whiteSpace = "normal";
    cap.style.marginTop = "0";
    if (txt) txt.style.whiteSpace = "normal";
    // The ticket now opens with its id and byline (the viewer always did), so
    // the measurement has to include them: measured with them hidden, --capopen
    // came up a line short and the clamp silently ate the note's last line.
    if (idEl) idEl.style.display = "inline";
    if (byEl) byEl.style.display = "inline";
    const h = cap.offsetHeight;
    cap.style.display = prev.display;
    cap.style.webkitBoxOrient = prev.orient;
    if (prev.clamp) cap.style.setProperty("-webkit-line-clamp", prev.clamp);
    else cap.style.removeProperty("-webkit-line-clamp");
    if (prev.maxh) cap.style.setProperty("max-height", prev.maxh);
    else cap.style.removeProperty("max-height");
    cap.style.whiteSpace = prev.ws;
    cap.style.marginTop = prev.margin;
    if (txt) txt.style.whiteSpace = prev.txtWs;
    if (idEl) idEl.style.display = prev.idD;
    if (byEl) byEl.style.display = prev.byD;
    const lines = Math.max(1, Math.min(9, Math.round(h / lh)));
    cap.dataset.capw = String(w);
    cap.style.setProperty("--capopen", String(lines));
    // The lift is the lines the reveal ADDS, never (open - 1). Subtracting one
    // line assumes a one-line rest state; at 1100 a .cap--2 note already rests
    // on two, so a two-line reveal rose 16.2px for nothing and opened a hole
    // above the next row while its neighbours kept their 5.2px. Rest is 2 only
    // while .cap--2 survives, and the quiet layer always rests on one.
    const rest = cap.closest(".caps-quiet") ? 1 : (cap.classList.contains("cap--2") ? 2 : 1);
    cap.style.setProperty("--caplift", String(Math.max(0, lines - rest)));
  }

  function paintHover(hit) {
    const l = ensureLayer("#ed-hover");
    if (!hit) { l.classList.remove("on"); return; }
    if (hit.kind === "ref") {
      const r = byId(hit.id);
      if (!r) return;
      l.style.left = L(r.x); l.style.top = T(r.y);
      l.style.width = Wp(r.w); l.style.height = Hp(r.h);
      const el = layers.refs.querySelector(`.ref[data-id="${r.id}"]`);
      if (el) openCap(el);
    } else {
      const a = annotById(hit.id);
      if (!a) return;
      const r = byId(a.ref);
      if (!a.box || !r) { l.classList.remove("on"); return; }
      l.style.left = L(r.x + (a.box[0] / 1000) * r.w);
      l.style.top = T(r.y + (a.box[1] / 1000) * r.h);
      l.style.width = Wp((a.box[2] / 1000) * r.w);
      l.style.height = Hp((a.box[3] / 1000) * r.h);
    }
    l.classList.add("on");
  }

  function clearHover() {
    const l = $("#ed-hover");
    if (l) l.classList.remove("on");
  }

  // ---------------------------------------------------------------- inline edit
  function openEdit(target, at) {
    const item = target.kind === "annot" ? annotById(target.id) : byId(target.id);
    if (!item) return;
    hideHud();
    const box = ensure("#ed-edit", "div");
    const isText = target.kind === "text";
    const isTarget = target.kind === "target";
    const isColor = target.kind === "color";
    const value = target.kind === "annot" ? item.note
      : isText ? (item.note || item.raw)
      : (isTarget || isColor) ? item.raw : item.note;
    const placeholder = target.kind === "annot" ? "what should change?"
      : isTarget ? "https://… or media/…"
      : isColor ? "#RRGGBB"
      : "caption";
    box.innerHTML = `
      <div class="ed-edit-in">
        ${isText
          ? '<textarea rows="3" spellcheck="false" placeholder="what is this?"></textarea>'
          : `<input type="text" spellcheck="false" placeholder="${placeholder}">`}
        <div class="ed-edit-keys"><b>⏎</b> save <b>esc</b> cancel${isText ? " · <b>⇧⏎</b> newline" : ""}</div>
      </div>`;
    box.hidden = false;
    let ax = at.x - 12, ay = at.y + 20;
    if (target.isNew) {
      // a card born from the empty state is not under the pointer — anchor the
      // field to the card itself so you write where the words will land
      const el = document.querySelector(`.ref[data-id="${target.id}"]`);
      if (el) {
        const r = el.getBoundingClientRect();
        ax = r.left;
        ay = r.bottom + 8;
      }
    }
    box.style.transform = `translate(${clamp(ax, 12, Math.max(12, innerWidth - 340))}px, ${clamp(ay, 54, Math.max(54, innerHeight - 140))}px)`;

    const field = $("input, textarea", box);
    field.value = value || "";
    state.editing = {
      kind: target.kind, id: target.id, el: field,
      original: value || "", isNew: !!target.isNew,
    };
    document.body.classList.add("editing-text");
    paintPreview(target, field.value);
    field.focus();
    try { field.setSelectionRange(field.value.length, field.value.length); } catch (_) { /* textarea ok */ }

    field.addEventListener("input", () => paintPreview(target, field.value));
    field.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (ev.key === "Escape") { ev.preventDefault(); cancelEdit(); return; }
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); commitEdit(); }
    });
    field.addEventListener("blur", () => { if (state.editing) commitEdit(); });
  }

  function paintPreview(target, value) {
    if (target.kind === "annot") {
      const host = layers.annots.querySelector(`.annot[data-id="${target.id}"]`);
      if (!host) return;
      let tag = host.querySelector(".tag");
      if (!tag && value) {
        const a = annotById(target.id);
        if (a) { repaintOneAnnot(a); tag = layers.annots.querySelector(`.annot[data-id="${target.id}"] .tag`); }
      }
      if (tag) {
        tag.textContent = value;
        tag.style.display = value ? "" : "none";
      }
      return;
    }
    const host = layers.refs.querySelector(`.ref[data-id="${target.id}"]`);
    if (!host) return;
    if (target.kind === "color") {
      if (/^#[0-9a-f]{6}$/i.test(value)) host.style.background = value;
      return;
    }
    if (target.kind === "target") {
      const h = $(".host", host);
      if (h) h.textContent = value || "link";
      return;
    }
    if (target.kind === "text") {
      const inner = $(".frame > div", host);
      if (inner) inner.textContent = value;
    } else {
      const cap = $(".cap .txt", host);
      if (cap) cap.textContent = value;
    }
  }

  function commitEdit() {
    const ed = state.editing;
    if (!ed) return;
    const value = (ed.el.value || "").trim();

    // refuse the two states the format cannot hold, and say why — a save that
    // fails on a board the editor itself let you build is the worst kind of dead end
    if (ed.kind === "color" && !/^#[0-9a-f]{6}$/i.test(value)) {
      toast("a colour is #RRGGBB — try #1a1a1a");
      say("a colour is #RRGGBB — the board is still open");
      ed.el.focus();
      return;
    }
    if (ed.kind === "target" && !value) {
      toast("paste the link — a url card needs a target");
      say("paste the link — a url card needs a target");
      ed.el.focus();
      return;
    }

    state.editing = null;
    document.body.classList.remove("editing-text");
    const box = $("#ed-edit");
    if (box) box.hidden = true;

    const pre = snap();
    if (ed.kind === "annot") {
      const a = annotById(ed.id);
      if (!a) return;
      if (!value) {
        // a mark without words is invisible to the model, and the format refuses
        // it: an empty commit deletes the mark instead of leaving an invalid board
        MOOD.annots = MOOD.annots.filter((x) => x.id !== a.id);
        state.sel = null;
      } else {
        a.note = value;
      }
    } else if (ed.kind === "text") {
      const r = byId(ed.id);
      if (!r) return;
      if (!value) {
        MOOD.refs = MOOD.refs.filter((x) => x.id !== r.id);
        state.sel = null;
      } else {
        r.note = value;
        r.raw = value;
      }
    } else if (ed.kind === "target" || ed.kind === "color") {
      const r = byId(ed.id);
      if (!r) return;
      r.raw = ed.kind === "color" ? value.toLowerCase() : value;
      r.missing = false;
    } else if (ed.kind === "caption") {
      const r = byId(ed.id);
      if (!r) return;
      r.note = value;
    }
    if (snap() !== pre) {
      pushSnapshot(pre);
      paint();
      renderInspector();
      markDirty();
      if (ed.kind === "annot") say(value ? "marked" : "mark removed");
      else if (ed.kind === "text") say(value ? "text set" : "text card removed");
      else if (ed.kind === "color") say(`swatch ${value}`);
      else if (ed.kind === "target") say("link set");
    }
    updateOverlay();
  }

  function cancelEdit() {
    const ed = state.editing;
    if (!ed) return;
    state.editing = null;
    document.body.classList.remove("editing-text");
    const box = $("#ed-edit");
    if (box) box.hidden = true;
    const pre = snap();
    if (ed.isNew) {
      if (ed.kind === "annot") MOOD.annots = MOOD.annots.filter((x) => x.id !== ed.id);
      if (ed.kind === "text") MOOD.refs = MOOD.refs.filter((x) => x.id !== ed.id);
      if (snap() !== pre) { paint(); markDirty(); }
      state.sel = null;
    } else {
      paint();
    }
    renderInspector();
    say("cancelled");
  }

  // ---------------------------------------------------------------- cards in
  function createText(e) {
    const at = toBoard(e);
    const pre = snap();
    const r = {
      id: newId("r", MOOD.refs), kind: "text",
      x: round(at.x - 110), y: round(at.y - 32), w: 220, h: 92,
      raw: "", src: "", missing: false, note: "", by: "human",
      prio: "", tags: [], size: [0, 0],
    };
    MOOD.refs.push(r);
    paint();
    select("ref", [r.id]);
    markDirty();
    pushSnapshot(pre);
    setTool("move");
    openEdit({ kind: "text", id: r.id, isNew: true }, { x: e.clientX, y: e.clientY });
  }

  // a board of "this link, that swatch" has to be authorable, or half the
  // format can only be written by hand
  function createUrl(e) {
    const at = toBoard(e);
    const pre = snap();
    const r = {
      id: newId("r", MOOD.refs), kind: "url",
      x: round(at.x - 160), y: round(at.y - 90), w: 320, h: 180,
      raw: "", src: "", missing: false, note: "", by: "human",
      prio: "", tags: [], size: [0, 0],
    };
    MOOD.refs.push(r);
    paint();
    select("ref", [r.id]);
    markDirty();
    pushSnapshot(pre);
    setTool("move");
    openEdit({ kind: "target", id: r.id, isNew: true }, { x: e.clientX, y: e.clientY });
  }

  function createColor(e) {
    const at = toBoard(e);
    const pre = snap();
    const r = {
      id: newId("r", MOOD.refs), kind: "color",
      x: round(at.x - 90), y: round(at.y - 90), w: 180, h: 180,
      raw: "#808080", src: "", missing: false, note: "", by: "human",
      prio: "", tags: [], size: [0, 0],
    };
    MOOD.refs.push(r);
    paint();
    select("ref", [r.id]);
    markDirty();
    pushSnapshot(pre);
    setTool("move");
    openEdit({ kind: "color", id: r.id, isNew: true }, { x: e.clientX, y: e.clientY });
  }

  function pickImage(e) {
    const input = ensure("#ed-file", "input");
    input.type = "file";
    input.accept = "image/*";
    input.multiple = true;
    input.style.display = "none";
    input.value = "";
    const at = e ? { x: e.clientX, y: e.clientY } : { x: innerWidth / 2, y: innerHeight / 2 };
    input.onchange = () => {
      const files = Array.from(input.files || []);
      addImages(files, at).then(() => setTool("move"));
    };
    // The native picker can be cancelled without any other trace; the status
    // line is the page's own proof that the press did something and what to do
    // if the picker never opened (a headless or blocked file dialog).
    say("choose an image, or drag one onto the board");
    input.click();
  }

  function screenToBoardPoint(pt) {
    const r = stageRect();
    return {
      x: (pt.x - r.left - cam.tx) / cam.scale + geom.x1,
      y: (pt.y - r.top - cam.ty) / cam.scale + geom.y1,
    };
  }

  function fileB64(file) {
    return new Promise((ok, no) => {
      const fr = new FileReader();
      fr.onload = () => ok(String(fr.result).split(",")[1] || "");
      fr.onerror = no;
      fr.readAsDataURL(file);
    });
  }

  async function addImages(files, at) {
    if (!files || !files.length) return;
    const boardAt = screenToBoardPoint(at);
    let ox = 0;
    let placed = 0;
    let problem = "";
    let refused = "";
    let measured = "";
    for (const f of files) {
      if (!/^image\//.test(f.type)) { refused = `${f.name || "that file"} is not an image (${f.type || "no type"})`; continue; }
      const b64 = await fileB64(f);
      const pre = snap();
      const r = {
        id: newId("r", MOOD.refs), kind: "img",
        x: round(boardAt.x - 160 + ox), y: round(boardAt.y - 110), w: 320, h: 214,
        raw: f.name, src: "", missing: false, note: "", by: "human",
        prio: "", tags: [], size: [0, 0],
      };
      try {
        const res = await fetchSafe("./upload", JSON.stringify({ name: f.name, b64 }), 30000);
        if (!res.ok) throw new Error(await reason(res));
        const j = await res.json();
        r.src = j.src || j.path || "";
        r.raw = j.path || f.name;
        // the host measured the real bytes: trust it when the browser cannot
        // (an .svg sized in % or a viewBox alone has no naturalWidth)
        if (Array.isArray(j.size) && j.size[0] && j.size[1]) {
          r.size = [j.size[0], j.size[1]];
          r.h = round(r.size[1] * (320 / r.size[0]));
        }
      } catch (err) {
        const why = String((err && err.message) || err);
        if (state.host !== false) {
          // the host is there and said no. A ref to a file nobody wrote would be
          // saved into the board and read by the model as real media, so refuse
          // the placement rather than leave a ghost behind
          refused = `${f.name} — ${why}`;
          continue;
        }
        // no host at all (the single-file build): the picture is still worth
        // annotating here, but nothing may claim media/ received it
        r.src = `data:${f.type};base64,${b64}`;
        r.offline = true;
        problem = `kept in this tab only (${why})`;
      }
      const img = new Image();
      img.src = r.src;
      await new Promise((ok) => { img.onload = ok; img.onerror = ok; });
      // the host measured the bytes; the browser only fills in when it did not
      // (a %-sized or viewBox-only .svg reports a 300x150 default, not its size)
      if (img.naturalWidth && img.naturalHeight && !(r.size[0] && r.size[1])) {
        const k = 320 / img.naturalWidth;
        r.h = round(img.naturalHeight * k);
        r.size = [img.naturalWidth, img.naturalHeight];
      }
      if (!r.size[0] || !r.size[1]) {
        measured = `${f.name || "that image"} arrived without a readable size — the card is a placeholder until it does`;
      }
      MOOD.refs.push(r);
      pushSnapshot(pre);
      placed += 1;
      ox += 24;
    }
    if (!placed) {
      const why = refused || "nothing in that drop was an image the host accepted";
      toast(`not placed — ${why}`, 5200);
      say(`not placed — ${why}`);
      return;
    }
    paint();
    select("ref", [MOOD.refs[MOOD.refs.length - 1].id]);
    markDirty();
    if (problem) {
      toast(`placed, ${problem}`, 5200);
      say(`placed, ${problem} — this build cannot save`);
      return;
    }
    toast(placed > 1 ? `${placed} images placed` : "image placed");
    say(placed > 1 ? `${placed} images stored in media/` : "image stored in media/");
    if (measured) say(measured);
    if (refused) say(`stored; skipped ${refused}`);
  }

  async function pasteImage() {
    try {
      if (navigator.clipboard && navigator.clipboard.read) {
        const items = await navigator.clipboard.read();
        const files = [];
        for (const it of items) {
          for (const t of it.types) {
            if (/^image\//.test(t)) {
              const blob = await it.getType(t);
              files.push(new File([blob], `paste-${Date.now()}.png`, { type: t }));
            }
          }
        }
        if (files.length) { await addImages(files, { x: innerWidth / 2, y: innerHeight / 2 }); return; }
      }
      toast("nothing to paste — ⌘V works for images");
    } catch (_) {
      toast("clipboard blocked — drop the file instead");
    }
  }

  window.addEventListener("paste", async (e) => {
    if (state.editing) return;
    const files = Array.from((e.clipboardData && e.clipboardData.files) || [])
      .filter((f) => /^image\//.test(f.type));
    if (files.length) {
      // an image on the clipboard always wins over the editor's own copy,
      // otherwise ⌘V stays poisoned for the rest of the session
      e.preventDefault();
      await addImages(files, { x: innerWidth / 2, y: innerHeight / 2 });
      return;
    }
    if (clip && clip.length) {
      e.preventDefault();
      pasteSel();
    }
  });

  stage.addEventListener("dragover", (e) => { e.preventDefault(); document.body.classList.add("dropping"); });
  stage.addEventListener("dragleave", () => document.body.classList.remove("dropping"));
  stage.addEventListener("drop", async (e) => {
    e.preventDefault();
    document.body.classList.remove("dropping");
    const files = Array.from((e.dataTransfer && e.dataTransfer.files) || [])
      .filter((f) => /^image\//.test(f.type));
    if (files.length) await addImages(files, { x: e.clientX, y: e.clientY });
  });

  // ---------------------------------------------------------------- selection ops
  function del() {
    if (!state.sel) { toast("nothing selected"); return; }
    const pre = snap();
    const goneCount = state.sel.ids.length;
    const gone = goneCount === 1 ? state.sel.ids[0] : `${goneCount} ${state.sel.kind === "ref" ? "cards" : "marks"}`;
    if (state.sel.kind === "ref") {
      const ids = new Set(state.sel.ids);
      MOOD.refs = MOOD.refs.filter((r) => !ids.has(r.id));
      MOOD.annots = MOOD.annots.filter((a) => !ids.has(a.ref));
      MOOD.links = (MOOD.links || []).filter((l) => !ids.has(l.from) && !ids.has(l.to));
      MOOD.groups.forEach((g) => { g.members = g.members.filter((m) => !ids.has(m)); });
      MOOD.groups = MOOD.groups.filter((g) => g.members.length);
    } else {
      const ids = new Set(state.sel.ids);
      MOOD.annots = MOOD.annots.filter((a) => !ids.has(a.id));
    }
    state.sel = null;
    pushSnapshot(pre);
    paint({ shrink: true });
    renderInspector();
    markDirty();
    // name what left the board: "deleted" alone does not say what is gone
    say(`${gone} deleted · ⌘Z brings ${goneCount === 1 ? "it" : "them"} back`);
  }

  function duplicate() {
    if (!state.sel || state.sel.kind !== "ref") { toast("select a reference first"); return; }
    const pre = snap();
    const copies = [];
    for (const r of selectedRefs()) {
      const c = JSON.parse(JSON.stringify(r));
      c.id = newId("r", MOOD.refs.concat(copies));
      c.x = round(c.x + 28);
      c.y = round(c.y + 28);
      copies.push(c);
      MOOD.refs.push(c);
    }
    pushSnapshot(pre);
    paint();
    select("ref", copies.map((c) => c.id));
    markDirty();
    say(`duplicated ${copies.length}`);
  }

  function copySel() {
    if (!state.sel || state.sel.kind !== "ref") return;
    clip = selectedRefs().map((r) => JSON.parse(JSON.stringify(r)));
    toast(`${clip.length} copied`);
  }

  function pasteSel() {
    if (!clip || !clip.length) return;
    const pre = snap();
    const made = [];
    for (const r of clip) {
      const c = JSON.parse(JSON.stringify(r));
      c.id = newId("r", MOOD.refs.concat(made));
      c.x = round(c.x + 32);
      c.y = round(c.y + 32);
      made.push(c);
      MOOD.refs.push(c);
    }
    pushSnapshot(pre);
    paint();
    select("ref", made.map((c) => c.id));
    markDirty();
  }

  let nudgeAt = 0;

  // ---------------------------------------------------------------- layout ops
  // Align, distribute and z-order, all on the live model. Each op takes one
  // snapshot and writes once, so "align 5 cards" is one ⌘Z — the alternative
  // (grab each card and drag it) is five undos and five chances to be 1px off.

  function layoutOp(note, mutate) {
    const refs = selectedRefs();
    if (!refs.length) { toast("select a reference first"); return false; }
    const pre = snap();
    mutate(refs);
    if (snap() === pre) { say(`${note} — already there`); return false; }
    pushSnapshot(pre);
    paint();
    updateOverlay();
    renderInspector();
    markDirty();
    say(`${note} · ${refs.length} ${refs.length === 1 ? "card" : "cards"}`);
    return true;
  }

  // n=1 aligns against the canvas origin (x=0 / y=0), which is the only fixed
  // edge an unbounded board has; n>1 aligns within the selection, as expected.
  function alignRefs(side) {
    return layoutOp(`align ${side}`, (refs) => {
      const b = selBounds();
      refs.forEach((r) => {
        if (side === "left") r.x = round(b.x1);
        else if (side === "right") r.x = round(b.x2 - r.w);
        else if (side === "top") r.y = round(b.y1);
        else if (side === "bottom") r.y = round(b.y2 - r.h);
        else if (side === "hcenter") r.x = round(b.x1 + (b.w - r.w) / 2);
        else if (side === "vcenter") r.y = round(b.y1 + (b.h - r.h) / 2);
      });
    });
  }

  // equal *gaps*, not equal centres: what the eye reads as evenly spaced when
  // the cards are different widths. First and last stay put, the rest float.
  function distributeRefs(axis) {
    const refs = selectedRefs();
    if (refs.length < 3) {
      toast("distribute needs three or more cards", 4200);
      say("select three or more cards to distribute them");
      return false;
    }
    const size = (r) => (axis === "x" ? r.w : r.h);
    const at = (r) => (axis === "x" ? r.x : r.y);
    const put = (r, v) => { if (axis === "x") r.x = round(v); else r.y = round(v); };
    return layoutOp(`distribute ${axis === "x" ? "horizontally" : "vertically"}`, () => {
      const sorted = refs.slice().sort((a, b) => at(a) - at(b));
      const first = sorted[0], last = sorted[sorted.length - 1];
      const span = at(last) + size(last) - at(first);
      const used = sorted.reduce((sum, r) => sum + size(r), 0);
      // whole units only, and every gap the same number of them: (span - used)
      // rarely divides evenly, so the remainder goes to the tail instead of
      // being smeared into one gap that is a pixel wider than its neighbours
      const gap = Math.max(0, Math.floor((span - used) / (sorted.length - 1)));
      let cursor = at(first) + size(first) + gap;
      sorted.slice(1, -1).forEach((r) => { put(r, cursor); cursor += size(r) + gap; });
    });
  }

  // paint order is array order, so z-order is a re-array. Selection survives it
  // because selection is by id.
  function reorder(dir) {
    const ids = new Set(selectedRefs().map((r) => r.id));
    if (!ids.size) { toast("select a reference first"); return false; }
    const words = { front: "bring to front", forward: "bring forward", backward: "send backward", back: "send to back" };
    return layoutOp(words[dir], () => {
      const refs = MOOD.refs;
      if (dir === "front" || dir === "back") {
        const stay = refs.filter((r) => !ids.has(r.id));
        const move = refs.filter((r) => ids.has(r.id));
        const next = dir === "front" ? stay.concat(move) : move.concat(stay);
        refs.splice(0, refs.length, ...next);
        return;
      }
      // walk in the direction of travel so a multi-selection keeps its order
      const order = dir === "forward" ? refs.map((r, i) => i).reverse() : refs.map((r, i) => i);
      const step = dir === "forward" ? 1 : -1;
      for (const i of order) {
        const j = i + step;
        if (j < 0 || j >= refs.length) continue;
        if (!ids.has(refs[i].id) || ids.has(refs[j].id)) continue;
        [refs[i], refs[j]] = [refs[j], refs[i]];
      }
    });
  }

  // the group box, edited like a single object: X/Y move it, W/H scale it
  function moveGroup(field, value) {
    const b = selBounds();
    if (!b) return;
    const refs = selectedRefs();
    const pre = snap();
    if (field === "x" || field === "y") {
      const d = round(value) - round(field === "x" ? b.x1 : b.y1);
      refs.forEach((r) => {
        if (field === "x") r.x = round(r.x + d);
        else r.y = round(r.y + d);
      });
    } else {
      const want = Math.max(8, round(value));
      const from = field === "w" ? b.w : b.h;
      if (!from) return;
      const k = want / from;
      refs.forEach((r) => {
        if (field === "w") {
          r.x = round(b.x1 + (r.x - b.x1) * k);
          r.w = Math.max(8, round(r.w * k));
        } else {
          r.y = round(b.y1 + (r.y - b.y1) * k);
          r.h = Math.max(8, round(r.h * k));
        }
      });
    }
    pushSnapshot(pre);
    paint();
    updateOverlay();
    renderInspector();
    markDirty();
  }

  function nudge(dx, dy) {
    if (!state.sel) return;
    const pre = snap();
    const now = Date.now();
    const burst = now - nudgeAt < 700;
    nudgeAt = now;
    if (state.sel.kind === "ref") {
      selectedRefs().forEach((r) => { r.x = round(r.x + dx); r.y = round(r.y + dy); });
    } else {
      for (const a of selectedAnnots()) {
        if (!a.box) continue;
        a.box[0] = clamp(a.box[0] + dx, 0, 1000 - a.box[2]);
        a.box[1] = clamp(a.box[1] + dy, 0, 1000 - a.box[3]);
      }
    }
    // a burst of arrow taps is one edit, so it is one undo step: replacing the
    // top of the stack keeps ⌘Z meaning "undo the nudge", not "undo one pixel"
    if (burst && history.stack[history.i] === pre) {
      history.stack[history.i] = snap();
      syncDock();
    } else {
      pushSnapshot(pre);
    }
    if (state.sel.kind === "ref") repaintGeom(state.sel.ids);
    else paint();
    markDirty();
    const b = selBounds();
    const who = state.sel.ids.length === 1 ? state.sel.ids[0] : `${state.sel.ids.length} ${state.sel.kind === "ref" ? "cards" : "marks"}`;
    if (b) {
      // "86, 432" told the reader nothing. Name the direction, the distance and
      // the new corner, in that order.
      const ax = Math.abs(dx), ay = Math.abs(dy);
      const dir = ax >= ay ? (dx > 0 ? "right" : "left") : (dy > 0 ? "down" : "up");
      const far = Math.max(ax, ay);
      say(`${who} moved ${dir} ${far} px · now at ${Math.round(b.x1)}, ${Math.round(b.y1)}`);
    }
  }

  // ---------------------------------------------------------------- save
  // a hung or wedged host must not pin the save button forever
  async function fetchSafe(url, body, ms) {
    const ctl = typeof AbortController === "function" ? new AbortController() : null;
    const t = setTimeout(() => { if (ctl) ctl.abort(); }, ms || 20000);
    try {
      return await fetch(url, {
        method: body == null ? "GET" : "POST",
        headers: body == null ? undefined : { "Content-Type": "application/json" },
        body: body == null ? undefined : body,
        signal: ctl ? ctl.signal : undefined,
      });
    } catch (err) {
      // Chrome's own message for an unreachable host is "Failed to fetch", which
      // reads like the browser broke. The truth is the board server is not there.
      if (err && err.name === "TypeError") {
        const dead = new Error("could not reach the board server — your edits are still in this tab");
        dead.name = "NetworkError";
        throw dead;
      }
      throw err;
    } finally {
      clearTimeout(t);
    }
  }

  // the server's own diagnosis is the useful part: "422" tells nobody which
  // annot has no words or which line of the file is wrong
  async function reason(res) {
    let text = "";
    try { text = await res.text(); } catch (_) { return `failed (${res.status})`; }
    try {
      const j = JSON.parse(text);
      if (j && j.error) return String(j.error);
    } catch (_) { /* not json — fall through to the body */ }
    return text ? `${text.slice(0, 240)} (${res.status})` : `failed (${res.status})`;
  }

  function model() {
    computeGeom(true);
    MOOD.artboard = { x: round(geom.x1), y: round(geom.y1), w: round(geom.w), h: round(geom.h) };
    return MOOD;
  }

  async function ensureDiskHash() {
    if (state.diskHash) return state.diskHash;
    try {
      const res = await fetchSafe("./stat", null, 6000);
      if (res.ok) {
        state.host = true;
        const j = await res.json();
        if (j && j.hash) state.diskHash = j.hash;
      } else {
        state.host = false;
      }
    } catch (_) {
      // single-file build: no host, so no save either
      state.host = false;
    }
    return state.diskHash;
  }

  // --- modal dialogs -------------------------------------------------------
  // #ed-conflict carries the most expensive decision in the app, so it has to be
  // a real modal: the board behind it inert, Tab confined to its own buttons, and
  // focus returned to whatever opened it. A substring check in check.py can only
  // see that this wiring exists; the e2e presses Tab and Space to prove it holds.
  const DIALOG_BEHIND = ["#stage", "#ed-dock", "#ed-insp"];
  let dialogReturn = null;
  function dialogBehind(on, extra) {
    DIALOG_BEHIND.concat(extra || []).forEach((sel) => {
      const node = $(sel);
      if (node) node.inert = on;
    });
  }
  function openDialog(el) {
    if (el.hidden) dialogReturn = document.activeElement;
    dialogBehind(true);
    el.hidden = false;
  }
  function closeDialog(el) {
    el.hidden = true;
    dialogBehind(false);
    const back = dialogReturn;
    dialogReturn = null;
    if (back && back.isConnected && typeof back.focus === "function") back.focus();
  }
  // inert already stops the browser focusing the board; this keeps Tab inside
  // the dialog instead of dropping focus on <body> on the wrap.
  function trapFocus(el, shift) {
    const items = $$(
      'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
      el
    ).filter((n) => !n.disabled && n.offsetParent !== null);
    if (!items.length) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (shift && document.activeElement === first) last.focus();
    else if (!shift && document.activeElement === last) first.focus();
    else if (!el.contains(document.activeElement)) first.focus();
  }

  // two authors share this file; a save is only safe if nobody wrote since load.
  // A collision is a merge problem, not a choice between two losses, so the
  // dialog offers the merge first and keeps the destructive pair below it.
  function askConflict(detail, gone) {
    const el = ensure("#ed-conflict", "div");
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-modal", "true");
    // A deleted file is not a disagreement about content: there is no "theirs"
    // to merge with. Say what happened and offer only choices that mean
    // something — writing the page's cards back, or taking the empty sheet.
    el.innerHTML = `
      <div class="ed-conflict-card">
        <div class="hd"><b>${gone ? "the board file is gone" : "the board changed on disk"}</b></div>
        <p>${esc(detail || "another author wrote to this file while it was open here.")}</p>
        <p class="dim">${gone
          ? `Writing it back puts every card on this page into a file again.
            Reloading takes the empty sheet the disk now has, and drops what is here.`
          : `Merging keeps both: their cards land, and every edit you made here
          lands too. Where you both changed the same field, yours wins and the clash is listed.`}</p>
        <div class="row">
          ${gone ? "" : `<button data-act="merge" class="primary">Merge both</button>`}
          <button data-act="reload" aria-label="Reload theirs">${gone ? "Reload the empty sheet" : "Reload theirs"}</button>
          <button data-act="overwrite" aria-label="Keep mine"${gone ? ' class="primary"' : ""}>${gone ? "Write it back" : "Keep mine"}</button>
          <button data-act="cancel">Cancel</button>
        </div>
      </div>`;
    openDialog(el);
    $$("[data-act]", el).forEach((b) => {
      b.addEventListener("click", () => {
        const act = b.dataset.act;
        closeDialog(el);
        if (act === "reload") {
          // this page is about to be replaced: the unload guard must not ask a
          // second time for the decision the dialog just took
          savedSnap = snap();
          location.reload();
          return;
        }
        if (act === "merge") mergeBoth();
        else if (act === "overwrite") save(true);
        else say("not saved — the file on disk is untouched");
      });
    });
    const first = $('[data-act="merge"]', el) || $("[data-act]", el);
    if (first) first.focus();
  }

  // The page's model is a descendant of the text it loaded; the server needs
  // that ancestor to tell "I added this" apart from "they added this". The page
  // carries that text (see moodview._board_text), so the first merge does not
  // have to guess it from whatever is on disk by then.
  function ensureBaseText() {
    if (baseText) return baseText;
    baseSeed = (async () => {
      try {
        const res = await fetchSafe("./raw", null, 8000);
        if (res.ok) baseText = await res.text();
      } catch (_) { /* single-file copy: nothing on disk to merge against */ }
      return baseText;
    })();
    return baseSeed;
  }

  // both authors' work lands: this page sends its model plus the text it grew
  // from, and the host writes the merged board. Nothing here parses or emits
  // .mood itself — the browser must never become a second writer.
  //
  // Two phases on purpose. The first asks "what would happen?" and writes
  // nothing; only when every clash has an answer does the page ask for the
  // write. That is the difference between a merge and a coin toss.
  async function postMerge(base, prefer, dry) {
    // the ancestor stays in `base`; echoing it inside the model would just
    // carry the whole board twice over the wire
    const m = Object.assign({}, model());
    delete m.text;
    const res = await fetchSafe("./merge", JSON.stringify({
      base, model: m, prefer: prefer || [], dry: !!dry,
    }), 20000);
    if (!res.ok) throw new Error(await reason(res));
    return await res.json().catch(() => ({}));
  }

  async function mergeBoth(prefer) {
    if (state.busy) return;
    state.busy = true;
    const btn = $('[data-cmd="board.save"]');
    if (btn) btn.classList.add("busy");
    try {
      await ensureBaseText();
      if (!baseText) {
        const msg = "this copy has no board text to merge against — reload instead";
        toast(`could not merge — ${msg}`, 6000);
        say(`not merged: ${msg}`);
        return;
      }
      const dry = await postMerge(baseText, prefer, true);
      if ((dry.conflicts || []).length) {
        askClashes(dry);
        return;
      }
      if (!dry.changed) {
        // the merge changes nothing on disk — which is not the same as "nothing
        // happened": this page can still be showing values that the merge just
        // overruled (a clash answered "theirs" whose value was already on disk).
        // The file is the truth now, so the page has to take its word.
        if (snap() === savedSnap) {
          say("nothing to merge — the file already says this");
          toast("nothing to merge — the file already matches this page");
          return;
        }
        const note = "merged — the file already held the winning values · reloading to match it";
        try { sessionStorage.setItem("mood-merge-notice", note); } catch (_) { /* private mode */ }
        savedSnap = snap();
        say(note);
        location.reload();
        return;
      }
      const j = await postMerge(baseText, prefer, false);
      mergeDone(j);
    } catch (err) {
      const msg = err && err.name === "AbortError"
        ? "the host did not answer in time"
        : String((err && err.message) || err);
      toast(`could not merge — nothing was written (${msg})`, 7000);
      say(`could not merge — nothing was written (${msg})`);
    } finally {
      state.busy = false;
      if (btn) btn.classList.remove("busy");
    }
  }

  // what actually landed, in the fewest words that are still true
  function mergeSummary(j) {
    const landed = j.landed || {};
    const parts = [];
    const size = [["refs", "refs"], ["annots", "annots"]]
      .filter(([k]) => typeof landed[k] === "number")
      .map(([k, label]) => `${landed[k]} ${label}`)
      .join(", ");
    if (size) parts.push(`board now ${size}`);
    const arrivals = [
      j.added_from_disk ? `${j.added_from_disk} in from theirs` : "",
      j.added_by_me ? `${j.added_by_me} of yours kept` : "",
    ].filter(Boolean);
    if (arrivals.length) parts.push(arrivals.join(", "));
    if (j.from_disk > 0) parts.push(`${j.from_disk} field${j.from_disk === 1 ? "" : "s"} took theirs`);
    return parts.join(" · ") || "nothing changed";
  }

  // One row per clash, each with its own answer. The default the merge would
  // have picked is preselected, so "apply" without touching anything is the
  // same merge as before — but now it is a decision you can see and change.
  function askClashes(j) {
    const clashes = (j.clashes || []).filter((c) => c && c.key);
    const notes = Array.isArray(j.conflicts) ? j.conflicts : [];
    const el = ensure("#ed-conflict", "div");
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-modal", "true");
    el.setAttribute("aria-label", "resolve merge clashes");
    if (!clashes.length) {
      // nothing to choose between, but the merge still has something to say
      // (an annotation dropped with its reference, say) — say it before writing
      el.innerHTML = `
        <div class="ed-conflict-card">
          <div class="hd"><b>the merge has nothing to ask you</b></div>
          <p>Both authors' work fits together field by field, except for this:</p>
          <ul class="clashes">${notes.map((c) => `<li>${esc(String(c))}</li>`).join("")}</ul>
          <div class="row">
            <button data-act="apply" class="primary">Apply merge</button>
            <button data-act="cancel">Cancel — write nothing</button>
          </div>
        </div>`;
      openDialog(el);
      wireClashButtons(el, () => []);
      return;
    }
    const rows = clashes.map((c, i) => {
      // "—" on a side means that author has no value there (a delete), and the
      // server's own `took` is the default this dialog preselects — inferring it
      // from the values would get delete-versus-edit backwards
      const mineDefault = (c.took || (c.mine === "—" ? "theirs" : "mine")) === "mine";
      const label = c.note ? esc(c.note) : esc(`${c.field} differs`);
      const side = (v) => (v === "—" ? "<i>deleted</i>" : esc(String(v)));
      return `<li class="clash" data-key="${esc(c.key)}">
        <div class="clash-what"><b>${esc(c.where)}</b> · ${label}</div>
        <div class="clash-pick" role="radiogroup" aria-label="${esc(c.where)} ${esc(c.field)}">
          <label><input type="radio" name="clash${i}" value="mine"${mineDefault ? " checked" : ""}>
            <span>mine <span class="val">${side(c.mine)}</span></span></label>
          <label><input type="radio" name="clash${i}" value="theirs"${mineDefault ? "" : " checked"}>
            <span>theirs <span class="val">${side(c.theirs)}</span></span></label>
        </div>
      </li>`;
    });
    el.innerHTML = `
      <div class="ed-conflict-card">
        <div class="hd"><b>${clashes.length} clash${clashes.length === 1 ? "" : "es"} to settle</b></div>
        <p>Nothing has been written yet. Pick a side for each field both of you changed,
          then apply — both authors' cards land either way.</p>
        <ul class="clashes">${rows.join("")}</ul>
        <div class="row">
          <button data-act="apply" class="primary">Apply merge</button>
          <button data-act="cancel">Cancel — write nothing</button>
        </div>
      </div>`;
    openDialog(el);
    wireClashButtons(el);
  }

  // one place decides what "apply" means, so the two shapes of this dialog
  // (per-clash rows, or nothing to choose but something to say) cannot drift
  function wireClashButtons(el, answers) {
    const first = $("[data-act]", el);
    if (first) first.focus();
    $$("[data-act]", el).forEach((b) => {
      b.addEventListener("click", () => {
        if (b.dataset.act !== "apply") {
          closeDialog(el);
          say("merge cancelled — the file on disk is untouched");
          return;
        }
        const prefer = answers ? answers() : [];
        if (!answers) {
          $$("li.clash", el).forEach((li) => {
            const key = li.dataset.key;
            const picked = ($('input[value="theirs"]:checked', li) ? "theirs" : "mine");
            // "!" forces mine where the merge would default to theirs (delete vs edit)
            prefer.push(picked === "theirs" ? key : `!${key}`);
          });
        }
        closeDialog(el);
        mergeBoth(prefer);
      });
    });
  }

  // a merged board is a new page: the reload is the state change, so the notice
  // rides through sessionStorage instead of dying with the old document
  function mergeDone(j) {
    const settled = Array.isArray(j.settled) ? j.settled.length : 0;
    const left = Array.isArray(j.conflicts) ? j.conflicts : [];
    if (left.length) {
      // should not happen after askClashes, but never lie about an open clash
      const el = ensure("#ed-conflict", "div");
      el.setAttribute("role", "dialog");
      el.setAttribute("aria-modal", "true");
      el.innerHTML = `
        <div class="ed-conflict-card">
          <div class="hd"><b>merged, with ${left.length} clash${left.length === 1 ? "" : "es"} still open</b></div>
          <ul class="clashes">${left.map((c) => `<li>${esc(String(c))}</li>`).join("")}</ul>
          <div class="row"><button data-act="ok" class="primary">Show the merged board</button></div>
        </div>`;
      openDialog(el);
      $("[data-act]", el).addEventListener("click", () => {
        closeDialog(el);
        const note = `merged — ${mergeSummary(j)} · ${left.length} clash${left.length === 1 ? "" : "es"} kept yours`;
        try { sessionStorage.setItem("mood-merge-notice", note); } catch (_) { /* private mode */ }
        savedSnap = snap();
        say(note);
        location.reload();
      });
      return;
    }
    const note = `merged — ${mergeSummary(j)}${settled ? ` · ${settled} clash${settled === 1 ? "" : "es"} settled` : " · no clashes"}`;
    try { sessionStorage.setItem("mood-merge-notice", note); } catch (_) { /* private mode */ }
    savedSnap = snap();
    say(note);
    location.reload();
  }

  async function save(force) {
    if (state.busy) return;
    if (state.host === false) {
      // a read-only copy: refuse before the request, and say it in the one
      // place that keeps saying it. No toast — a second copy of the same
      // sentence read as a bug of its own.
      say(NO_HOST_REASON);
      return;
    }
    state.busy = true;
    const btn = $('[data-cmd="board.save"]');
    if (btn) btn.classList.add("busy");
    // what this request actually carries: edits made while it is in flight are
    // still unsaved, and still guarded on unload
    const sending = snap();
    try {
      if (diskSeed) { try { await diskSeed; } catch (_) { /* no host */ } }
      const res = await fetchSafe("./save", JSON.stringify({
        model: model(), base: state.diskHash, force: !!force,
      }));
      if (res.status === 409) {
        const j = await res.json().catch(() => ({}));
        state.diskChanged = (j && j.hash) || "?";
        // the server answers 409 for a file someone deleted, not only for one
        // someone edited: the dialog has to know which of the two it is
        askConflict(j && j.error, !!j && (j.mtime === 0 || /deleted/i.test(j.error || "")));
        return;
      }
      if (!res.ok) throw new Error(await reason(res));
      const j = await res.json().catch(() => ({}));
      if (j && j.hash) { state.diskHash = j.hash; state.diskChanged = ""; }
      savedSnap = sending;
      markDirty();
      say(`saved · ${j && j.bytes ? `${j.bytes} bytes on disk` : "board written"}`);
      // what just landed is now the ancestor of everything this page does next
      baseText = "";
      baseSeed = null;
      ensureBaseText();
    } catch (err) {
      const msg = err && err.name === "AbortError"
        ? "not saved — the host did not answer in time; your edits are still in this tab"
        : err && err.name === "NetworkError"
          ? "not saved — the board server is not answering; your edits are still in this tab"
          : `not saved — ${String((err && err.message) || err)}`;
      say(msg);
    } finally {
      state.busy = false;
      if (btn) btn.classList.remove("busy");
    }
  }

  // poll the file so the other author's edit is noticed while this page is open
  async function pollDisk() {
    if (document.hidden || state.editing || state.busy) return;
    try {
      const res = await fetchSafe("./stat", null, 6000);
      if (!res.ok) return;
      const j = await res.json();
      if (!j || !j.hash) return;
      if (!state.diskHash) { state.diskHash = j.hash; return; }
      if (j.hash !== state.diskHash) {
        if (state.diskChanged !== j.hash) {
          state.diskChanged = j.hash;
          const dirty = snap() !== savedSnap;
          say(dirty
            ? "file changed on disk — ⌘S will ask before overwriting"
            : "file changed on disk — reload (⌘R) to see their version");
        }
      } else if (state.diskChanged) {
        state.diskChanged = "";
        say("board file matches this page");
      }
    } catch (_) { /* no host, or the server went away */ }
  }

  async function exportBoard() {
    if (state.host === false) {
      // the serializer lives on the host; there is nothing local to fall back on
      say("not exported — this is a preview copy with no file behind it");
      return;
    }
    try {
      const res = await fetch("./serialize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: model() }),
      });
      if (!res.ok) throw new Error(await reason(res));
      const text = await res.text();
      download(new Blob([text], { type: "text/plain" }), `${MOOD.id}.mood`);
      say(`exported ${MOOD.id}.mood to your downloads`);
    } catch (err) {
      // never hand back a file that is not a board: the moment export fails is
      // the moment a silent substitute is most damaging
      const msg = String((err && err.message) || err);
      say(`not exported — nothing was written (${msg})`);
    }
  }

  function download(blob, name) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    const next = cur === "dark" ? "light" : "dark";
    // deliberately session-only: the light default is a doctrine (artwork is
    // judged on paper), so one stray keystroke must not change every future board
    document.documentElement.setAttribute("data-theme", next);
    say(`${next} theme — this session only`);
  }

  function toggleBrief() {
    const d = $("#brief");
    if (!d) return;
    d.open = !d.open;
    // the drawer changes the fit box, so the board has to be reframed: in fit
    // mode the whole sheet moves beside the panel; a board the reader has
    // zoomed themselves stays where they put it and simply pans.
    if (cam.auto) fit(); else applyCam();
    if (d.open) d.scrollIntoView({ block: "nearest" });
  }

  // The brief is the half of the board a model reads: intent, avoid, palette.
  // Leaving it display-only meant steering the other author required a text
  // editor and a reload, so it is edited here as `field: value` lines — the
  // same lines the .mood file holds, with no parsing of the derived digest.
  let briefField = null;
  function briefSource() {
    const b = MOOD.brief || {};
    return Object.keys(b).map((k) => `${k}: ${b[k]}`).join("\n");
  }
  function syncBriefField() {
    if (briefField && document.activeElement !== briefField) briefField.value = briefSource();
  }
  function wireBrief() {
    const d = $("#brief");
    if (!d) return;
    const pre = d.querySelector("pre");
    if (!pre || d.querySelector(".brief-edit")) return;
    const wrap = document.createElement("div");
    wrap.className = "brief-edit";
    const cap = document.createElement("label");
    cap.textContent = "the brief — one field: value per line · this is what steers the model";
    briefField = document.createElement("textarea");
    briefField.rows = 6;
    briefField.spellcheck = false;
    briefField.value = briefSource();
    briefField.setAttribute("aria-label", "brief fields, one per line");
    wrap.appendChild(cap);
    wrap.appendChild(briefField);
    pre.parentNode.insertBefore(wrap, pre);
    if (!pre.dataset.staleNote) {
      pre.dataset.staleNote = "1";
      pre.insertAdjacentHTML("beforebegin",
        '<div class="brief-note">the model\'s digest of this board — it changes when you save and reopen</div>');
    }
    let committed = briefField.value;
    const commit = () => {
      if (briefField.value === committed) return;
      const next = {};
      for (const line of briefField.value.split("\n")) {
        const t = line.trim();
        if (!t) continue;
        const m = t.match(/^([A-Za-z][\w-]*)\s*[:=]\s*(.*)$/);
        const key = m ? m[1] : t.split(/\s+/)[0];
        if (!key) continue;
        next[key] = m ? m[2].trim() : t.slice(key.length).trim();
      }
      MOOD.brief = next;
      committed = briefField.value;
      pushSnapshot();
      markDirty();
      say(`brief: ${Object.keys(next).length} fields — ⌘S to save`);
    };
    briefField.addEventListener("blur", commit);
    briefField.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        e.stopPropagation();
        commit();
        save(e.shiftKey);
      }
    });
    d.addEventListener("toggle", () => {
      if (d.open) setTimeout(() => briefField && briefField.focus({ preventScroll: true }), 40);
    });
  }

  // The document header is server-rendered from the file the page opened with;
  // a board loaded in the tab has to write its own name there too.
  function syncHeader() {
    const h = document.querySelector("header");
    if (!h) return;
    const meta = MOOD.meta || {};
    const h1 = h.querySelector("h1");
    if (h1) h1.textContent = meta.title || "untitled board";
    const scope = h.querySelector(".scope");
    if (scope) scope.textContent = meta.scope || "board";
    const who = h.querySelectorAll(".who span");
    if (who[0]) who[0].textContent = meta.owner || "";
    if (who[1]) who[1].textContent = meta.date || "";
  }

  // One keymap, three hosts: the ? modal (all of it), the foot of the right rail
  // (the moves you reach for constantly) and the tips in the welcome card. The
  // rail's short list is drawn from the same table so the two can never disagree
  // about what a key does.
  const KEYS_FULL = [
    ["V", "move / select"], ["H", "hand / pan"],
    ["N", "mark a reference"], ["T", "text card"],
    ["I", "place image"], ["U", "link card"],
    ["C", "colour swatch"], ["⌘V", "paste image"],
    ["⌘Z", "undo"], ["⇧⌘Z", "redo"],
    ["⌘D", "duplicate"], ["⌫", "delete"],
    ["⌘A", "select all"], ["⌘C", "copy"],
    ["← ↑ → ↓", "nudge · ⇧ 10"],
    ["0", "fit"], ["1", "actual size"],
    ["+ −", "zoom"], ["scroll", "pan"],
    ["⌘ scroll", "zoom"], ["space", "drag to pan"],
    ["⇧", "add to selection"],
    ["⏎", "commit a note"],
    ["esc", "cancel / deselect"], ["alt", "drag without snapping"],
    ["2+", "select two cards"], ["D", "light / dark"], ["?", "this list"],
  ];
  // the rail is a glance, not a manual: keys you press without thinking
  const KEYS_QUICK = ["V", "H", "N", "T", "⌘V", "⌘Z", "⌘D", "⌫", "0", "+ −", "space", "esc"];

  function helpKeysHTML(list) {
    const rows = list
      ? list.map((k) => {
        const row = KEYS_FULL.find((r) => r[0] === k);
        return row ? `<div><kbd>${row[0]}</kbd>${esc(row[1])}</div>` : "";
      }).join("")
      : KEYS_FULL.map((r) => `<div><kbd>${r[0]}</kbd>${esc(r[1])}</div>`).join("");
    // A preview copy has no file behind it, so ⌘S is not a shortcut here:
    // the help documents only what this page can actually do, rather than
    // listing a key that answers "nothing to save to".
    const save = state.host === false
      ? ""
      : list ? "" : `<div><kbd>⌘S</kbd>save</div><div><kbd>⌘⇧S</kbd>save, keeping mine</div>`;
    // A focusable scroll region: the sheet's only other focusable node is the
    // close button, so a keyboard user could never reach the list itself.
    return `<div class="ed-keys" tabindex="0" role="group" aria-label="Keyboard shortcuts">${rows}${save}</div>`;
  }

  // The help sheet is a modal, not a picture of one. The merge dialog already
  // owned the machinery (dialogBehind + trapFocus + a saved return target);
  // help borrows it instead of growing a second, weaker copy — the first cut
  // was a plain div, so six Tab presses left focus on the toolbar behind the
  // scrim and the board stayed fully operable underneath.
  // Everything the help sheet covers goes inert, not just the rail: modality
  // enforced only by the keyboard handler leaves #stage and the dock clickable
  // and programmatically focusable behind the scrim.
  const HELP_BEHIND = ["header", "#brief", "#ed-rail", "#ed-railfoot", "#stage", "#ed-dock", "#ed-insp"];
  let helpReturn = null;
  function toggleHelp() {
    const el = ensure("#ed-help", "div");
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-modal", "true");
    el.setAttribute("aria-labelledby", "ed-help-title");
    const on = el.classList.toggle("on");
    if (!on) {
      dialogBehind(false, HELP_BEHIND);
      const back = helpReturn;
      helpReturn = null;
      if (back && back.isConnected && typeof back.focus === "function") back.focus();
      return;
    }
    helpReturn = document.activeElement;
    dialogBehind(true, HELP_BEHIND);
    // A preview copy has no file behind it, so ⌘S is not a shortcut here: the
    // help documents only what this page can actually do.
    const canSave = state.host !== false;
    el.innerHTML = `
      <div class="ed-help-card">
        <div class="hd"><b id="ed-help-title">Editor</b><span>the dock, the keys and the API are one command layer</span>
          <button class="x" data-cmd="app.help" aria-label="Close" title="Close (esc)">✕</button></div>
        ${helpKeysHTML()}
        <div class="ft">${canSave
          ? "A mark is a box in the reference plus a note, so an agent reads exactly what you pointed at. Saving is checked against the file on disk: if an agent or another tab wrote since you loaded, you choose."
          : "A mark is a box in the reference plus a note, so an agent reads exactly what you pointed at. This is a read-only preview copy with no file behind it: changes stay in this tab and cannot be saved."}</div>
      </div>`;
    $$("#ed-help [data-cmd]").forEach((b) => {
      b.addEventListener("click", (ev) => { ev.preventDefault(); run(b.dataset.cmd); });
    });
    // the sheet is the only thing on screen that can take a keypress now, so
    // the first Tab from nowhere has to land inside it, not behind it
    const x = $("#ed-help .x");
    if (x) x.focus();
  }

  // ---------------------------------------------------------------- icons + dock
  const ICONS = {
    move: '<path d="M4 2.4v11.2l3.1-3.1 2 4.5 2-1-2-4.5H13z"/>',
    hand: '<path d="M6 8V4.6a1.1 1.1 0 0 1 2.2 0V8m0 0V3.6a1.1 1.1 0 0 1 2.2 0V8m0 0V4.2a1.1 1.1 0 0 1 2.2 0V9m0-1.4a1.1 1.1 0 0 1 2.2 0V11a4.5 4.5 0 0 1-4.5 4.5H9A5 5 0 0 1 4 10.5V9.4a1.1 1.1 0 0 1 2-.6"/>',
    note: '<path d="M3 13l1-3.2L10.6 3.2a1.6 1.6 0 0 1 2.2 0l.9.9a1.6 1.6 0 0 1 0 2.2L7.1 12 4 13z"/><path d="M9.8 4.4l2.2 2.2"/>',
    text: '<path d="M3.4 4h9.2M8 4v9"/>',
    image: '<rect x="2.5" y="3.5" width="11" height="9" rx="1.4"/><path d="M2.8 10.4l2.7-2.6 2.2 2.1 2-2.3 2.5 2.8"/>',
    link: '<path d="M6.6 9.4a2.6 2.6 0 0 1 0-3.7l1.6-1.6a2.6 2.6 0 0 1 3.7 3.7l-.8.8"/><path d="M9.4 6.6a2.6 2.6 0 0 1 0 3.7l-1.6 1.6a2.6 2.6 0 0 1-3.7-3.7l.8-.8"/>',
    swatch: '<path d="M8 2.6c2.3 2.6 3.5 4.3 3.5 5.8A3.5 3.5 0 0 1 4.5 8.4C4.5 6.9 5.7 5.2 8 2.6z"/>',
    brief: '<path d="M3.4 3.6h9.2M3.4 8h9.2M3.4 12.4h5.6"/>',
    undo: '<path d="M6.4 4.2L3.4 7l3 2.8"/><path d="M3.6 7h5.1a3.9 3.9 0 0 1 0 7.8H6.8"/>',
    redo: '<path d="M9.6 4.2L12.6 7l-3 2.8"/><path d="M12.4 7H7.3a3.9 3.9 0 0 0 0 7.8h1.9"/>',
    fit: '<path d="M3 6V3.6h2.4M13 6V3.6h-2.4M3 10v2.4h2.4M13 10v2.4h-2.4"/>',
    one: '<rect x="3" y="3" width="10" height="10" rx="1.6"/>',
    save: '<path d="M4 3.4h7.2L13 5.2V12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4.4a1 1 0 0 1 1-1z"/><path d="M5.4 3.6v3.2h5V3.6M5.2 13V9.6h5.6V13"/>',
    export: '<path d="M8 2.6v7.2M5.4 5.2L8 2.6l2.6 2.6"/><path d="M3.4 9.6v2.8a1 1 0 0 0 1 1h7.2a1 1 0 0 0 1-1V9.6"/>',
    theme: '<circle cx="8" cy="8" r="5.4"/><path d="M8 2.6v10.8a5.4 5.4 0 0 0 0-10.8z" fill="currentColor" stroke="none"/>',
    help: '<path d="M6.2 6.1a1.9 1.9 0 1 1 2.4 1.9c-.5.2-.7.6-.7 1.1v.4"/><circle cx="8" cy="11.9" r=".8" fill="currentColor" stroke="none"/>',
    copy: '<rect x="5.4" y="5.4" width="7.2" height="7.2" rx="1.2"/><path d="M3.4 10.6V4.2a.8.8 0 0 1 .8-.8h6.4"/>',
    trash: '<path d="M3.4 4.6h9.2M6.2 4.6V3.4h3.6v1.2M4.8 4.6l.6 8.1a.9.9 0 0 0 .9.8h3.4a.9.9 0 0 0 .9-.8l.6-8.1"/>',
    // Alignment: a thin guide bar plus two thick strokes, so the edge being
    // aligned and the things aligning to it are told apart at 15px. Outlined
    // rectangles at this size read as three grey smudges.
    al: '<path d="M2.8 2.4v11.2" stroke-width="1.1"/><path d="M5.4 5.2h8M5.4 10.4h5.2" stroke-width="2.2"/>',
    ar: '<path d="M13.2 2.4v11.2" stroke-width="1.1"/><path d="M2.6 5.2h8M2.6 10.4h5.2" stroke-width="2.2"/>',
    at: '<path d="M2.4 2.8h11.2" stroke-width="1.1"/><path d="M5.2 5.4v8M10.4 5.4v5.2" stroke-width="2.2"/>',
    ab: '<path d="M2.4 13.2h11.2" stroke-width="1.1"/><path d="M5.2 2.6v8M10.4 2.6v5.2" stroke-width="2.2"/>',
    ac: '<path d="M8 2.4v11.2" stroke-width="1.1"/><path d="M2.6 5.2h10.8M4.4 10.4h7.2" stroke-width="2.2"/>',
    am: '<path d="M2.4 8h11.2" stroke-width="1.1"/><path d="M5.2 2.6v10.8M10.4 4.4v7.2" stroke-width="2.2"/>',
    // Distribute: two guide bars with two evenly spaced strokes between them
    dh: '<path d="M2.6 2.6v10.8M13.4 2.6v10.8" stroke-width="1.1"/><path d="M6 4.4v7.2M10 4.4v7.2" stroke-width="2.2"/>',
    dv: '<path d="M2.6 2.6h10.8M2.6 13.4h10.8" stroke-width="1.1"/><path d="M4.4 6h7.2M4.4 10h7.2" stroke-width="2.2"/>',
    // Stacking order: an arrow travelling up or down, and a bar it travels to
    front: '<path d="M2.6 3h10.8" stroke-width="1.1"/><path d="M8 13.2V6.4"/><path d="M5.2 9.2L8 6.4l2.8 2.8"/>',
    fwd: '<path d="M8 13V5"/><path d="M5 8l3-3 3 3"/>',
    bwd: '<path d="M8 3v8"/><path d="M5 8l3 3 3-3"/>',
    back: '<path d="M2.6 13h10.8" stroke-width="1.1"/><path d="M8 2.8v6.8"/><path d="M5.2 6.8L8 9.6l2.8-2.8"/>',
  };

  function icon(name) {
    const body = ICONS[name] || ICONS.one;
    const filled = name === "move";
    return `<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"`
      + ` fill="${filled ? "currentColor" : "none"}" stroke="${filled ? "none" : "currentColor"}"`
      + ` stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
  }

  function btn(cmd, iconName, title, attrs) {
    return `<button data-cmd="${cmd}"${attrs || ""} title="${title}" aria-label="${title}">${icon(iconName)}</button>`;
  }

  // an icon alone cannot say "equal gaps" — the two width-of-the-row buttons in
  // the inspector get a word, so the verb is legible before it is learned
  function chip(cmd, iconName, title, label, off) {
    return `<button class="labelled" data-cmd="${cmd}" title="${title}" aria-label="${title}"`
      + `${off ? ' disabled aria-disabled="true"' : ""}>${icon(iconName)}<span>${label}</span></button>`;
  }

  function buildDock() {
    const dock = ensure("#ed-dock", "div");
    // the status line lives outside the dock: a dock that reflows whenever a
    // message changes length moves the button under the user's pointer
    const sayBox = ensure("#ed-say", "div");
    sayBox.className = "say";
    sayBox.setAttribute("role", "status");
    sayBox.setAttribute("aria-live", "polite");
    dock.innerHTML = `<div class="row">
      <div class="grp tools">
        ${btn("tool.move", "move", "Move / select (V)", ' data-tool="move"')}
        ${btn("tool.hand", "hand", "Hand / pan (H)", ' data-tool="hand"')}
        <i class="sep"></i>
        ${btn("tool.note", "note", "Mark a reference (N)", ' data-tool="note"')}
        ${btn("tool.text", "text", "Text card (T)", ' data-tool="text"')}
        ${btn("tool.image", "image", "Place an image (I)", ' data-tool="image"')}
        ${btn("tool.url", "link", "Link card (U)", ' data-tool="url"')}
        ${btn("tool.color", "swatch", "Colour swatch (C)", ' data-tool="color"')}
      </div>
      <i class="sep"></i>
      <div class="grp">
        ${btn("edit.undo", "undo", "Undo (⌘Z)")}
        ${btn("edit.redo", "redo", "Redo (⇧⌘Z)")}
        ${btn("sel.duplicate", "copy", "Duplicate (⌘D)")}
        ${btn("sel.delete", "trash", "Delete (⌫)")}
      </div>
      <i class="brk" aria-hidden="true"></i>
      <i class="sep"></i>
      <div class="grp zoom">
        <button data-cmd="view.zout" class="z" title="Zoom out (−)">−</button>
        <button data-cmd="view.fit" class="zval" id="ed-zoom" title="Fit to screen (0)"><span id="ed-zoom-v">100%</span></button>
        <button data-cmd="view.zin" class="z" title="Zoom in (+)">+</button>
      </div>
      <i class="sep"></i>
      <div class="grp">
        ${btn("view.actual", "one", "Actual size (1)")}
      </div>
      <i class="sep"></i>
      <div class="grp">
        <span class="pair">${btn("board.save", "save", "Save board (⌘S)")}${btn("board.export", "export", "Export .mood")}</span>
        ${btn("board.brief", "brief", "The brief the model is told to build")}
        ${btn("app.theme", "theme", "Light / dark (D)")}
        ${btn("app.help", "help", "Shortcuts (?)")}
      </div></div>`;
    // the message rides above the buttons inside the same pill, so it can never
    // sit on a card and never moves a button sideways under the pointer
    dock.insertBefore(sayBox, dock.firstChild);
    $$("[data-cmd]", dock).forEach((b) => {
      b.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        // aria-disabled keeps the control in the tab order so its reason is
        // reachable; the command itself refuses in the reader's language. An
        // inert control that only refuses in silence is the same as a dead
        // one, so its own title is the sentence the click prints.
        if (b.getAttribute("aria-disabled") === "true" && !b.dataset.off && b.title) {
          say(b.title);
          return;
        }
        run(b.dataset.cmd);
      });
    });
    dock.addEventListener("pointerdown", (e) => e.stopPropagation());
  }

  function buildSel() {
    const sel = document.createElement("div");
    sel.id = "ed-sel";
    sel.hidden = true;
    sel.innerHTML = '<div class="ed-sel-ring"></div>'
      + '<div id="ed-sel-size" class="ed-sel-size"></div>'
      + ["nw", "n", "ne", "e", "se", "s", "sw", "w"].map((h) => `<i class="ed-h" data-h="${h}"></i>`).join("");
    layers.overlay.appendChild(sel);
  }

  // ---------------------------------------------------------------- commands
  const CMD = {
    "tool.move": () => setTool("move"),
    "tool.hand": () => setTool("hand"),
    "tool.note": () => setTool("note"),
    "tool.text": () => setTool("text"),
    "tool.image": () => setTool("image"),
    "tool.url": () => setTool("url"),
    "tool.color": () => setTool("color"),
    "edit.undo": undo,
    "edit.redo": redo,
    "view.fit": () => { fit(); say(`whole board · ${Math.round(cam.scale * 100)}%`); },
    "view.actual": () => { zoomTo(1); say("100%"); },
    "view.zin": () => zoomBy(1.25),
    "view.zout": () => zoomBy(0.8),
    "sel.delete": del,
    "sel.duplicate": duplicate,
    "align.left": () => alignRefs("left"),
    "align.right": () => alignRefs("right"),
    "align.top": () => alignRefs("top"),
    "align.bottom": () => alignRefs("bottom"),
    "align.hcenter": () => alignRefs("hcenter"),
    "align.vcenter": () => alignRefs("vcenter"),
    "dist.h": () => distributeRefs("x"),
    "dist.v": () => distributeRefs("y"),
    "order.front": () => reorder("front"),
    "order.fwd": () => reorder("forward"),
    "order.bwd": () => reorder("backward"),
    "order.back": () => reorder("back"),
    "sel.deselect": () => { state.sel = null; updateOverlay(); renderInspector(); say(`nothing selected · ${MOOD.refs.length} ${MOOD.refs.length === 1 ? "card" : "cards"}`); },
    "board.save": save,
    "board.export": exportBoard,
    "board.paste": pasteImage,
    "board.brief": toggleBrief,
    "app.theme": toggleTheme,
    "app.help": toggleHelp,
  };

  function run(name) {
    const fn = CMD[name];
    if (!fn) return false;
    fn();
    return true;
  }

  // ---------------------------------------------------------------- keys
  const KEYS = {
    v: "tool.move", h: "tool.hand", n: "tool.note", t: "tool.text", i: "tool.image",
    u: "tool.url", c: "tool.color",
    "0": "view.fit", "1": "view.actual",
    "=": "view.zin", "+": "view.zin", "-": "view.zout",
    d: "app.theme", "?": "app.help", "/": "app.help",
  };

  window.addEventListener("keydown", (e) => {
    const el = document.activeElement;
    // an open dialog owns the keyboard, not just escape: while a merge is waiting
    // on an answer, nothing may reach the board behind it (it is inert for the
    // pointer and for tab order; this keeps ⌘S, ⌘Z and arrows off it too)
    const dlg = $("#ed-conflict");
    if (dlg && !dlg.hidden) {
      if (e.key === "Escape") {
        e.preventDefault();
        closeDialog(dlg);
        say("merge cancelled — the file on disk is untouched");
      } else if (e.key === "Tab") {
        e.preventDefault();
        trapFocus(dlg, e.shiftKey);
      }
      return;
    }
    // The help sheet is modal too: while it is up, nothing may reach the board
    // behind it (it is inert for the pointer and for tab order; this keeps ⌘Z,
    // ⌘S, delete and the arrow keys off it as well), and Tab cycles inside it.
    const helpDlg = $("#ed-help");
    if (helpDlg && helpDlg.classList.contains("on")) {
      if (e.key === "Escape" || e.key === "?" || e.key === "/") {
        e.preventDefault();
        toggleHelp();
      } else if (e.key === "Tab") {
        e.preventDefault();
        trapFocus(helpDlg, e.shiftKey);
      }
      return;
    }
    const typing = el && /^(INPUT|TEXTAREA)$/.test(el.tagName);
    const mod = e.metaKey || e.ctrlKey;
    const k = e.key;

    // ⌘S must work from the inspector: commit the field being typed in first,
    // or the typed value is dropped and nothing saves, with no message
    if (mod && k.toLowerCase() === "s") {
      e.preventDefault();
      if (typing) commitField(el);
      save(e.shiftKey);
      return;
    }

    if (typing) return;

    if (k === "Enter" && el && el.closest && el.closest(".ref") && !state.editing) {
      // a card reached by tab can be opened without the mouse
      const r = byId(el.closest(".ref").dataset.id);
      if (r) {
        e.preventDefault();
        openEdit({ kind: r.kind === "text" ? "text" : "caption", id: r.id },
          toScreen(r.x + r.w / 2, r.y + r.h / 2));
      }
      return;
    }

    if (mod && k.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return; }
    if (mod && k.toLowerCase() === "d") { e.preventDefault(); duplicate(); return; }
    if (mod && k.toLowerCase() === "c") { copySel(); return; }
    // ⌘V is deliberately not handled here: preventing it on keydown suppresses
    // the paste event, which would block pasting an image from Finder forever
    if (mod && k.toLowerCase() === "a") { e.preventDefault(); select("ref", MOOD.refs.map((r) => r.id)); return; }
    if (k === "Escape") {
      if (gesture) {
        if (gesture.pre) restore(gesture.pre);
        hideMarquee();
        hideDraft();
        end();
        say("cancelled");
        return;
      }
      if (state.editing) { cancelEdit(); return; }
      state.sel = null; updateOverlay(); renderInspector(); say(`nothing selected · ${MOOD.refs.length} ${MOOD.refs.length === 1 ? "card" : "cards"}`);
      return;
    }
    if (k === "Delete" || k === "Backspace") { e.preventDefault(); del(); return; }
    if (k.indexOf("Arrow") === 0) {
      if (!state.sel) return;
      e.preventDefault();
      const step = e.shiftKey ? 10 : 1;
      if (k === "ArrowLeft") nudge(-step, 0);
      if (k === "ArrowRight") nudge(step, 0);
      if (k === "ArrowUp") nudge(0, -step);
      if (k === "ArrowDown") nudge(0, step);
      return;
    }
    if (k === " ") {
      // a focused card is a button, so space selects it — never a pan
      const card = el && el.closest ? el.closest(".ref") : null;
      if (card) { e.preventDefault(); select("ref", [card.dataset.id], e.shiftKey); return; }
      if (el && el.closest && el.closest("button, a, [data-cmd]")) return;
      state.space = true;
      stage.style.cursor = "grab";
      e.preventDefault();
      return;
    }
    const cmd = KEYS[k] || KEYS[k.toLowerCase()];
    if (cmd && !mod) {
      if (e.repeat) return;   // a held key must not flip the theme ten times
      e.preventDefault();
      run(cmd);
    }
  });

  window.addEventListener("keyup", (e) => {
    if (e.key === " ") {
      state.space = false;
      stage.style.cursor = state.tool === "hand" ? "grab" : CURSOR[state.tool];
    }
  });

  document.addEventListener("change", (e) => {
    const f = e.target.closest("#ed-insp input[data-f], #ed-insp input[data-s], #ed-insp textarea[data-s]");
    if (!f) return;
    commitField(f);
  });
  // Enter commits a field everywhere in the inspector, including the note
  // textarea: a newline there would land in the .mood file as a broken record
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
    const t = e.target;
    if (!t || t.tagName !== "TEXTAREA" || !t.closest("#ed-insp")) return;
    e.preventDefault();
    t.blur();
  }, true);

  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-cmd]");
    if (!b || b.closest("#ed-dock") || b.closest("#ed-help")) return;
    e.preventDefault();
    run(b.dataset.cmd);
  });

  ["#ed-insp", "#ed-help", "#brief", "header"].forEach((sel) => {
    const el = $(sel);
    if (el) el.addEventListener("pointerdown", (e) => e.stopPropagation());
  });

  // ---------------------------------------------------------------- chrome css
  const EDIT_CSS = `
  body.editing { overflow: hidden; }
  body.editing #nav, body.editing #ed-tip { display: none; }
  body.editing #stage { cursor: default; }
  body.editing[data-tool="hand"] #stage { cursor: grab; }
  body.editing[data-tool="note"] #stage { cursor: crosshair; }
  body.editing[data-tool="text"] #stage { cursor: text; }
  body.editing[data-tool="image"] #stage { cursor: copy; }
  body.editing.dropping #stage { outline: 2px dashed var(--ink); outline-offset: -10px; }
  body.editing .ref { cursor: default; }
  body.editing .ref:focus { outline: none; }
  body.editing .ref:focus-visible {
    outline: calc(2px * var(--k)) solid var(--ink);
    outline-offset: calc(3px * var(--k));
  }
  body.editing .ref img { -webkit-user-drag: none; user-select: none; }
  /* at fit zoom a 12px caption renders near 4px: structure stays, mush goes */
  body.lod-far .ref .note { display: none; }
  /* At 31% the group's 24 board px of headroom is 7 screen px and the label is
     11px of type: it cannot sit above its first card without printing half the
     word behind the artwork (measured at 800x513 — label 67.9..78.9, card top
     73.0, 6px of the name under the image). The dashed frame still says where a
     group begins, so the name stands down until the padding can hold it. */
  body.lod-far .group > .label { display: none; }

  /* a board too dense for words: the mosaic keeps the cards, not the captions */
  /* A name is not decoration, and "r1 · LLM" is not a name. Hiding the whole
     caption here made every card anonymous at 800; hiding only the sentence
     left every card labelled with its own machine key. So the quiet layer
     shows the first words of the note — the only words on the card a reader
     can actually read — and drops the key and the attribution instead. One
     line, ellipsised; hover, focus or selection brings the whole ticket back,
     where .ref has already lifted its z-index over the row below. */
  .caps-quiet .cap {
    /* Same formula as the base .cap rule, so the quiet layer renders at the
       same 12.5px on screen as the full ticket: 12.5 * --k board px, whatever
       the fit scale is. A fixed board size (this used to be 50px) drifts --
       at an 800 fit it measured 13.9px while the viewer showed 12.5px, so the
       two modes had different type. 1.15 keeps the line box under the 68-board
       px row gutter. */
    font-size: calc(12.5px * var(--k, 1)); line-height: 1.15;
    /* One line at rest. Two was measured at 800×513 and every one of the three
       truncated notes (r1, r2, r6) then painted over the plate below it — the
       row gutter holds 14.37px, not 28.75px. The sentence is not recovered by
       growing here; it is recovered by the ticket, which lifts instead. */
    display: block; max-height: 1.15em; overflow: hidden;
    white-space: nowrap; text-overflow: ellipsis;
  }
  .caps-quiet .cap .id, .caps-quiet .cap .by { display: none; }
  /* ...but the open ticket carries them, exactly as the viewer's does. They
     used to stay hidden here on the strength of a comment saying the id lived
     in the hover HUD — there is no such HUD (paintHover draws a ring and no
     text), so at 31% a card had no reachable name at all. */
  .caps-quiet .ref:hover .cap .id, .caps-quiet .ref:hover .cap .by,
  .caps-quiet .ref:focus-within .cap .id, .caps-quiet .ref:focus-within .cap .by,
  .caps-quiet .ref.sel .cap .id, .caps-quiet .ref.sel .cap .by { display: inline; }
  /* fitCaptions adds .cap--2 wherever two lines clear the neighbouring cards;
     the quiet layer has no gutter to spend, so the class is cancelled here —
     the class is a measurement, not a mode. */
  .caps-quiet .cap--2 {
    display: block; -webkit-line-clamp: unset; line-clamp: unset;
    max-height: 1.15em; white-space: nowrap; overflow: hidden;
  }
  .caps-quiet .cap--2 .txt { white-space: nowrap; }
  .caps-quiet .ref:hover .cap, .caps-quiet .ref:focus-within .cap,
  .caps-quiet .ref.sel .cap {
    /* The ticket's line count is measured, not assumed: a note that wraps to
       four lines in a 138.8px column was clamped to three and lost its last two
       words with no ellipsis. openCap() writes --capopen from the note's own
       wrapped height at this width; the clamp and the lift both read it, so the
       box is exactly as tall as the sentence and the lift below moves the box
       up by the lines it adds — the bottom edge lands on the rest state's own
       bottom edge and the ticket grows upward into empty paper instead of
       reaching the row beneath. The id and byline ride at the head of the
       reveal, so the machine key that marks and comments cite ("r3") is
       reachable from the card itself. */
    display: -webkit-box; -webkit-box-orient: vertical;
    -webkit-line-clamp: var(--capopen, 3); line-clamp: var(--capopen, 3);
    /* 1lh, not 1.15em: the note renders on a 1.3 line-height, so sizing the
       box in 1.15em units left every open ticket 5.6px short of its own last
       line and the clamp cut the descenders off it. */
    max-height: calc(1lh * var(--capopen, 3) + .2em); overflow: hidden;
    white-space: normal;
    /* A negative top margin pulls the box off its static position under the
       card. An auto top plus a bottom offset collapsed the reveal to one
       clipped line in Chrome, so the static position stays the anchor and the
       margin supplies the lift. */
    margin-top: calc(-1.15em * var(--caplift, calc(var(--capopen, 3) - 1)));
    /* An expanded caption is opaque paper laid over the art below. Without an
       edge it reads as a hole in the picture; a paper halo plus a soft shadow
       makes it read as a ticket held in front of the board. Sizes are board
       units like the type (40px/1.15), so they scale with --k. */
    box-shadow: 0 0 0 6px var(--paper), 0 14px 34px rgba(0, 0, 0, .13);
  }
  .caps-quiet .ref:hover .cap .txt, .caps-quiet .ref:focus-within .cap .txt,
  .caps-quiet .ref.sel .cap .txt { white-space: normal; }
  /* The id and byline stay hidden in the quiet layer even while open: they cost
     a whole line of a two-line ticket, and the HUD under the cursor already
     names the card ("r4 · matte oak grain"). The reveal is for the sentence. */
  /* a caption that cannot fit whole is clamped to one line, not deleted; the
     sentence comes back on hover, focus or when the card is selected */
  .cap--1 {
    display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    max-width: 100%;
  }
  /* .ref sits at z-index 1, so a caption lifted inside it still paints under
     the neighbouring plate: at 800 a hovered sentence measured 63.5px tall
     with 49.8px of it hidden behind the next card. The card comes forward. */
  .ref:hover, .ref:focus-within, .ref.sel, .ref.dragging { z-index: 8; }
  /* Two lines before one: at 1440 the gutter under a row is 31.7px of clear
     paper, which holds a wrapped sentence and does not hold an ellipsis. */
  .cap--2 {
    display: -webkit-box; -webkit-box-orient: vertical;
    -webkit-line-clamp: 2; line-clamp: 2; white-space: normal;
    overflow: hidden; max-width: 100%;
  }
  /* the sentence is nowrap by default (one line, ellipsis); inside a two-line
     box it has to wrap or it overflows the clamp instead of filling it */
  .cap--2 .txt { white-space: normal; }
  .cap--1 .txt { white-space: nowrap; }
  .ref:hover .cap--1, .ref:focus-within .cap--1, .ref.sel .cap--1 {
    display: -webkit-box; -webkit-box-orient: vertical;
    /* Same measured clamp as the quiet ticket: a four-line note in a 125.5px
       viewer column stopped at three lines with no ellipsis. --capopen is
       written by openCap() from the note's wrapped height; without it the
       three-line default keeps the old behaviour. */
    -webkit-line-clamp: var(--capopen, 3); line-clamp: var(--capopen, 3);
    max-height: calc(1lh * var(--capopen, 3) + .2em);
    white-space: normal;
    margin-top: calc(-1lh * var(--caplift, calc(var(--capopen, 3) - 1)));
    background: var(--paper); z-index: 6;
    box-shadow: 0 0 0 4px var(--paper); border-radius: 2px;
  }
  .ref:hover .cap--1 .txt, .ref:focus-within .cap--1 .txt, .ref.sel .cap--1 .txt {
    white-space: normal;
  }
  /* only a caption with no room even for one line is dimmed out; hover or
     focus brings it back on a paper chip */
  .cap--off { opacity: 0; transition: opacity .12s ease; }
  /* A caption with no clear space under its card still names the card: a chip
     on the picture's lower edge, clipped with an ellipsis, never on a neighbour. */
  .cap--on {
    top: auto !important; bottom: calc(4px * var(--k, 1)) !important;
    left: calc(6px * var(--k, 1)) !important; right: auto; max-width: calc(100% - 12px * var(--k, 1));
    /* One tight line, not a slab: at 800 a padded chip measured 35.7px tall on a
       104px card and hid 45px of the bottom of every reference. */
    padding: calc(1px * var(--k, 1)) calc(4px * var(--k, 1));
    border-radius: calc(3px * var(--k, 1)); background: var(--paper); color: var(--ink);
    box-shadow: 0 0 0 calc(2px * var(--k, 1)) var(--paper), 0 1px 0 var(--line);
  }
  .cap--on .txt { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ref:hover .cap--off, .ref:focus-within .cap--off {
    opacity: 1; z-index: 6; background: var(--paper);
    box-shadow: 0 0 0 4px var(--paper); border-radius: 2px;
  }
  #ed-empty {
    position: fixed; left: 50%; top: 50%; transform: translate(-50%, -50%);
    /* Clamped to the sheet, not the window: at 800×513 a 402.5px block sat
       inside a 390.4px sheet, so the first-run copy ran 6.0px off the paper on
       each side and its longest line took 92.2% of the paper's width. --sheetw
       is #world's painted width in CSS px, set on every camera apply. */
    width: min(46ch, 82%, calc(var(--sheetw, 100vw) - 48px));
    text-align: center; color: var(--ink);
    font: 500 13.5px/1.6 var(--sans); pointer-events: none; z-index: 4;
  }
  #ed-empty[hidden] { display: none; }
  #ed-empty .eyebrow {
    margin: 0 0 12px; font: 600 10px/1 var(--mono); letter-spacing: .18em;
    text-transform: uppercase; color: var(--dim);
  }
  #ed-empty .t {
    font: 600 21px/1.3 var(--sans); margin: 0 0 10px; letter-spacing: -.015em;
    text-wrap: balance;
  }
  #ed-empty .lede { color: var(--dim); margin: 0 0 18px; text-wrap: balance; }
  #ed-empty .acts { display: flex; gap: 8px; justify-content: center; flex-wrap: wrap; margin: 0 0 14px; }
  /* The sample board is a way in, not a third peer action: two 35px outline
     buttons stacked with the same weight read as a choice between equals. */
  #ed-empty .try { margin: 0 0 14px; }
  #ed-empty button.link {
    pointer-events: auto; font: 500 12.5px/1.4 var(--sans); color: var(--dim);
    background: none; border: 0; border-radius: 4px; padding: 3px 8px;
    /* 40, not 32: the doors beside it are 40 tall, and the text door was the
       one target on the empty sheet a thumb would miss. The words stay small;
       only the hit box grows. */
    min-height: 40px; display: inline-flex; align-items: center;
    cursor: pointer; text-decoration: underline; text-decoration-thickness: 1px;
    text-underline-offset: 3px; text-decoration-color: var(--line);
  }
  #ed-empty button.link:hover { color: var(--ink); background: none; text-decoration-color: currentColor; }
  #ed-empty button.link span { margin-left: 2px; }
  /* 40px is the smallest thing a hand should be asked to hit; the doors were
     33px tall and the text door 23.5px. Padding no longer decides it. */
  #ed-empty button {
    pointer-events: auto; font: 600 13px/1 var(--sans); color: var(--ink);
    background: var(--paper); border: 1px solid var(--ink); border-radius: 7px;
    padding: 0 18px; min-height: 40px; cursor: pointer;
    display: inline-flex; align-items: center; justify-content: center;
  }
  #ed-empty button:hover { background: var(--ink); color: var(--paper); }
  #ed-empty button:focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }
  #ed-empty button.primary { background: var(--ink); color: var(--paper); }
  #ed-empty button.primary:hover { background: var(--paper); color: var(--ink); }
  #ed-empty .k { color: var(--dim); font: 500 11.5px/1.5 var(--mono); }
  /* A small window gets the same words at a size that still leaves a margin:
     at 800×513 the block already took 262.9px of a 297px sheet (88.5%) before
     its door row wrapped into three. Shrinking the copy buys back the air the
     clamp above just restored on the sides. */
  @media (max-width: 1000px) {
    #ed-empty { font-size: 12.5px; }
    #ed-empty .t { font-size: 17px; line-height: 1.25; margin-bottom: 8px; }
    #ed-empty .eyebrow { margin-bottom: 8px; }
    #ed-empty .lede { margin-bottom: 10px; }
    #ed-empty .acts { margin-bottom: 8px; gap: 6px; }
    #ed-empty .try { margin-bottom: 8px; }
  }
  body.editing .annot .hit { fill: transparent; pointer-events: auto; cursor: pointer; }
  body.editing .annot .tag { pointer-events: auto; cursor: pointer; }
  /* captions live on the board at board scale (the viewer shows the same thing);
     the full note is surfaced in the cursor HUD instead of blown up in place */
  body.editing .annot .tag {
    background: var(--chip-solid, #fff); color: var(--ink);
    border: 1px solid var(--ink); border-radius: 3px;
    padding: 2px 4px; box-shadow: 0 1px 0 #17171726;
  }
  /* a caption is reading material: it gets one more step of contrast on black */
  html[data-theme="dark"] body.editing .cap { color: #a8a8a8; }
  html[data-theme="dark"] body.editing .cap .txt { color: #a8a8a8; }
  body.editing .ed-layer { position: absolute; inset: 0; }
  body.editing .ed-layer-refs, body.editing .ed-layer-annots,
  body.editing .ed-layer-groups, body.editing .ed-layer-wires,
  body.editing .ed-layer-overlay { pointer-events: none; }
  body.editing .ed-layer-refs > .ref { pointer-events: auto; }
  body.editing .annot { pointer-events: none; }
  body.editing .ed-layer-wires > svg { width: 100%; height: 100%; position: absolute; inset: 0; overflow: visible; }
  body.editing .ed-layer-wires path { fill: none; stroke: var(--line); stroke-width: 1.2; }

  /* the brief chip is bottom-anchored in the page; in the editor it must clear
     the dock (buttons + the status row), or the toolbar paints over the label
     that says what a brief is */
  /* The floating "brief" chip sat over the bottom row of cards; in the editor
     the brief is a dock command, so the closed chip goes. Opened, it is a
     panel above the dock, which the reader asked for. */
  body.editing #brief:not([open]) { display: none; }
  body.editing #brief {
    /* both edges, so the panel cannot cross the header (an opaque header hid
       its summary at y=23..48) or the dock: 68 is the header plus its air, 116
       the dock plus its air */
    top: 68px; bottom: 116px;
    max-height: none;
    /* a bare panel printed its label and note on the card underneath: at 1440
       that was 262 of the first column's 284px, with no scrim between them */
    box-sizing: border-box; width: 360px; padding: 10px 12px;
    background: var(--chip-solid); border: 1px solid var(--line);
    border-radius: 12px; box-shadow: 0 10px 30px #00000014;
  }
  body.editing #brief[open] > summary { background: var(--chip-solid); }
  #ed-dock {
    /* centered by margin, not by a transform: left:50% would cap the dock at
       half the window and wrap a one-row toolbar into a ragged stack */
    position: fixed; left: 0; right: 0; bottom: 18px; margin: 0 auto;
    width: max-content; max-width: calc(100vw - 24px);
    display: flex; align-items: center; gap: 4px; padding: 6px 8px;
    flex-wrap: wrap; justify-content: center; row-gap: 3px;
    background: var(--chip-solid, #fff); color: var(--ink);
    border: 1px solid var(--line); border-radius: 14px; z-index: 40;
    box-shadow: 0 10px 30px #0000001f, 0 1px 2px #00000014;
    -webkit-backdrop-filter: blur(10px); backdrop-filter: blur(10px);
    font: 500 12px var(--sans);
  }
  /* The status line lives in the dock, on a row of its own: it used to float
     over the sheet where it covered the very cards it was describing, and the
     message is UI, not part of the board. Empty, the row takes no space. */
  #ed-dock .brk { display: none; }
  #ed-dock .row { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; justify-content: center; }
  /* one line, never a reflow: a longer status must not resize the dock and move
     the buttons out from under the pointer */
  /* The cap was 64ch, which is 424px: narrower than the dock it sits in, so a
     70-character status ("… fitted at 28%, press 1 to read") lost its last
     clause to an ellipsis at 800 while 300px of the dock row sat empty. The
     line is now as wide as the dock and only truncates when the window really
     is too narrow for the sentence. */
  #ed-say { flex: 0 0 100%; font: 500 11px/1.5 var(--mono); color: var(--dim);
    /* the tool row above is optically centred on the dock; a left-aligned status
       line under it read as a stray label (its text centre sat 186px left of the
       dock's at 1100, 163px at 1440) */
    padding: 0 3px 5px; text-align: center; max-width: min(96ch, calc(100% - 2px));
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  #ed-say:empty { display: none; }
  #ed-dock .grp { display: flex; align-items: center; gap: 1px; }
  #ed-dock button {
    appearance: none; -webkit-appearance: none; border: 0; background: transparent;
    color: var(--ink); width: 32px; height: 30px; border-radius: 9px;
    display: grid; place-items: center; cursor: pointer; padding: 0;
    transition: background .12s ease, color .12s ease, transform .06s ease;
  }
  #ed-dock button:hover { background: var(--shade); }
  #ed-dock button:active { transform: scale(.94); }
  #ed-dock button:focus-visible { outline: 2px solid var(--ink); outline-offset: 1px; }
  #ed-dock button.on { background: var(--ink); color: var(--paper); }
  #ed-dock button.dirty { position: relative; }
  #ed-dock button.dirty::after {
    content: ""; position: absolute; top: 5px; right: 5px;
    width: 5px; height: 5px; border-radius: 50%; background: currentColor;
  }
  #ed-dock button.busy { opacity: .45; }
  /* "cannot work in this preview" is not "nothing to undo yet": the pair that
     needs the local host carries a named reason under the glyph, at a lighter
     dim than an empty undo stack, so the two states stop being pixel-identical
     (all six used to be opacity .28 + default cursor). */
  #ed-dock button[data-off] { position: relative; opacity: .55; cursor: not-allowed; }
  /* Save and export are one fact — neither can reach the local app — so they
     carry one label under the pair. Printed per button they read as the single
     string "LOCAL LOCAL" under the wrong icons; 6.5px type is dirt, so it
     prints at 8.5px full ink, centred in the 61px the pair occupies. */
  #ed-dock .pair { position: relative; display: flex; gap: 1px; }
  #ed-dock .pair[data-off]::after {
    content: "local only"; position: absolute; left: 0; right: 0; bottom: 1px;
    font: 600 8.5px/1 var(--mono); letter-spacing: .02em; text-transform: uppercase;
    color: var(--ink); opacity: 1; pointer-events: none; text-align: center;
  }
  /* the glyph is centred in a 30px box, so its bottom edge lands at 23 while the
     word occupies 20..28: 3px of every icon was struck through by its own badge.
     Lift the glyph when the word is present; the pair reads as a glyph over a
     caption, not one thing printed twice. */
  #ed-dock button[data-off] > svg, #ed-dock button[data-off] > img {
    transform: translateY(-3px);
  }
  #ed-dock button[data-off]:hover { background: none; }
  /* a disabled control answers no pointer, except the pair above: its title is
     the only place the reason is spelled out, so it keeps hover and the
     not-allowed cursor */
  #ed-dock button[disabled]:not([data-off]) { pointer-events: none; }
  /* ...and no wash even when a pointer is forced onto it: a forced :hover
     (devtools, automated audit) still painted rgba(0,0,0,.07) under an inert
     control, which is the one signal that means "pressable". */
  #ed-dock button[disabled]:hover, #ed-dock button[aria-disabled="true"]:hover { background: none; }
  #ed-dock .sep { width: 1px; height: 18px; background: var(--line); margin: 0 4px; display: block; }
  #ed-dock .sep[hidden] { display: none; }
  #ed-dock .zoom .z { width: 26px; }
  #ed-dock .zoom .zval { width: auto; min-width: 48px; padding: 0 4px; }
  #ed-dock #ed-zoom-v { font: 500 11px var(--mono); color: var(--dim); letter-spacing: .02em; }
  #ed-dock .zoom .zval:hover #ed-zoom-v { color: var(--ink); }

  #ed-hud {
    position: fixed; left: 0; top: 0; z-index: 45; display: flex; align-items: center; gap: 6px;
    padding: 3px 9px 3px 4px; border-radius: 999px; background: var(--ink); color: var(--paper);
    font: 500 11px var(--mono); pointer-events: none; white-space: nowrap;
    opacity: 0; transition: opacity .12s ease; will-change: transform;
  }
  #ed-hud.on { opacity: 1; }
  #ed-hud .t {
    width: 16px; height: 16px; border-radius: 50%; background: var(--paper); color: var(--ink);
    display: grid; place-items: center; font: 600 10px var(--mono);
  }
  #ed-hud .c { opacity: .95; max-width: 46ch; white-space: normal; line-height: 1.35; }

  /* the status line is the editor's only truthful channel: never hidden, and now
     it rides inside the dock, on its own row, so it never covers the board */
  #ed-say {
    color: var(--ink); letter-spacing: .03em;
    /* One line, every time. This rule used to wrap ("an ellipsis hides the verb
       that matters"), and a wrapped status made the dock 38px instead of 21.5px
       — and because fit() measures the dock, the whole sheet resized between
       loads (dock 68.5 -> 85, board 909.7x692 -> 892.6x679). The full string is
       still there: title= for the pointer, and the live region reads it out. */
    white-space: nowrap; text-align: center; text-overflow: ellipsis;
  }
  /* Off means disabled: the same class sets the attribute, so a dimmed control
     can never still be pressed with the keyboard. pointer-events stays on so
     the title can explain why. */
  /* .44, not .28: at .28 the glyph was 1.4:1 on white and undo/redo/duplicate/
     delete read as empty slots in the row — a control you cannot see is not a
     control you know exists. The inset ring gives the slot an edge without
     giving the icon any weight it has not earned. */
  #ed-dock button.is-off {
    opacity: .44; box-shadow: inset 0 0 0 1px rgb(0 0 0 / 9%);
  }
  /* "nothing to undo" and "cannot be saved here" were the same pixels: both
     .28, both aria-disabled, separated only by a cursor and an 8px word whose
     1.8:1 grey came from the button's own dimming. The reason is the one thing
     that has to survive the dim, so the glyph carries it and the word does
     not: the button stays full strength, the icon drops to .38, and the badge
     prints at 9px in full ink (15.9:1 on white). */
  /* .72, not 1: at full strength the pair was pixel-identical to an enabled
     button and the only tell was the word. Still well above the .28 of a
     disabled control, so the three states read as three. */
  #ed-dock button[data-off] { opacity: .72; }
  #ed-dock button[data-off] > svg, #ed-dock button[data-off] > img { opacity: .5; }
  #ed-dock button:disabled { cursor: default; }
  /* An inert control that washes on hover reads as available. pointer-events
     stays on for the title, so the wash has to be switched off by hand. */
  #ed-dock button.is-off:hover, #ed-dock button[disabled]:hover,
  #ed-dock button[aria-disabled="true"]:hover { background: transparent; }
  /* the brief is editable here: same type as the digest, but it is a field */
  #brief .brief-edit { display: flex; flex-direction: column; gap: 6px; margin: 10px 0 12px; }
  #brief .brief-edit label { font: 500 10px var(--mono); color: var(--dim); letter-spacing: .02em; }
  #brief .brief-edit textarea {
    width: 100%; box-sizing: border-box; resize: vertical;
    padding: 8px 10px; border: 1px solid var(--line); border-radius: 4px;
    background: var(--paper); color: var(--ink);
    font: 400 12px/1.55 var(--mono);
  }
  #brief .brief-edit textarea:focus { outline: 2px solid var(--ink); outline-offset: 1px; }
  #brief .brief-note { font: 500 10px var(--mono); color: var(--dim); margin: 6px 0 2px; }

  #ed-sel { position: absolute; pointer-events: none; z-index: 5; }
  #ed-sel[hidden] { display: none; }
  #ed-sel .ed-sel-ring {
    position: absolute; inset: 0;
    outline: calc(1.5px * var(--k)) solid var(--ink); outline-offset: 0;
    box-shadow: 0 0 0 calc(1.5px * var(--k)) var(--paper);
    border-radius: calc(2px * var(--k));
  }
  #ed-sel .ed-sel-size {
    /* Only while a gesture runs. At rest it is redundant — the inspector already
       prints W and H — and every resting position collides with words: above the
       card it printed across the row above's caption (at 800x513, y 181..199 over
       r1's line at 186..200), inside the card it is under the art (the overlay is
       z-index 5, cards paint at 6). Above the card, mid-drag, nothing is being
       read. */
    display: none;
    position: absolute; left: 0; top: 0; transform: translate(0, calc(-100% - 4px));
    background: var(--ink); color: var(--paper); border-radius: calc(4px * var(--k));
    padding: calc(3px * var(--k)) calc(6px * var(--k)); font: 500 calc(10px * var(--k)) var(--mono);
    white-space: nowrap; pointer-events: none;
  }
  body.gesturing #ed-sel .ed-sel-size { display: block; }
  #ed-sel .ed-h {
    position: absolute; width: calc(10px * var(--k)); height: calc(10px * var(--k));
    background: var(--paper); border: calc(1.2px * var(--k)) solid var(--ink);
    border-radius: calc(2px * var(--k)); pointer-events: auto;
  }
  /* the handle looks small; the thing you can hit is 24px, per WCAG 2.5.8 */
  #ed-sel .ed-h::after {
    content: ""; position: absolute; inset: calc(-7px * var(--k));
  }
  #ed-sel .ed-h[data-h="nw"] { left: 0; top: 0; transform: translate(-50%, -50%); cursor: nwse-resize; }
  #ed-sel .ed-h[data-h="n"]  { left: 50%; top: 0; transform: translate(-50%, -50%); cursor: ns-resize; }
  #ed-sel .ed-h[data-h="ne"] { left: 100%; top: 0; transform: translate(-50%, -50%); cursor: nesw-resize; }
  #ed-sel .ed-h[data-h="e"]  { left: 100%; top: 50%; transform: translate(-50%, -50%); cursor: ew-resize; }
  #ed-sel .ed-h[data-h="se"] { left: 100%; top: 100%; transform: translate(-50%, -50%); cursor: nwse-resize; }
  #ed-sel .ed-h[data-h="s"]  { left: 50%; top: 100%; transform: translate(-50%, -50%); cursor: ns-resize; }
  #ed-sel .ed-h[data-h="sw"] { left: 0; top: 100%; transform: translate(-50%, -50%); cursor: nesw-resize; }
  #ed-sel .ed-h[data-h="w"]  { left: 0; top: 50%; transform: translate(-50%, -50%); cursor: ew-resize; }
  #ed-sel.multi .ed-h { display: block; }

  #ed-hover {
    position: absolute; pointer-events: none; opacity: 0;
    outline: calc(1.4px * var(--k)) dashed var(--ink); outline-offset: calc(3px * var(--k));
    border-radius: calc(3px * var(--k)); transition: opacity .1s ease; z-index: 4;
  }
  #ed-hover.on { opacity: .45; }

  #ed-draft {
    position: absolute; display: none; pointer-events: none; z-index: 6;
    border: calc(1.4px * var(--k)) dashed var(--ink);
    background: #1717170f;
  }
  #ed-draft.on { display: block; }
  #ed-draft-t {
    position: absolute; display: none; pointer-events: none; z-index: 7;
    transform: translateY(calc(-100% - 4px * var(--k)));
    background: var(--ink); color: var(--paper); border-radius: calc(3px * var(--k));
    padding: calc(2px * var(--k)) calc(5px * var(--k)); font: 500 calc(10px * var(--k)) var(--mono);
    white-space: nowrap;
  }
  #ed-draft-t.on { display: block; }

  #ed-marq {
    position: absolute; display: none; pointer-events: none; z-index: 3;
    border: calc(1px * var(--k)) solid var(--ink); background: #1717170a;
  }
  #ed-marq.on { display: block; }

  #ed-guides { position: absolute; inset: 0; display: none; pointer-events: none; z-index: 8; }
  #ed-guides.on { display: block; }
  #ed-guides i { position: absolute; background: var(--hi); opacity: .8; }
  #ed-guides .gx { top: 0; bottom: 0; width: calc(1px * var(--k)); }
  #ed-guides .gy { left: 0; right: 0; height: calc(1px * var(--k)); }

  #ed-insp {
    /* 16px of air on every side of its own column. At right:18/top:56 the card
       sat flush against the header (top 56.0 = header bottom 56.0) and flush
       against the rail's left edge (left 1196 = rail left 1196), with 18px on
       the third side — three insets, two of them zero, which reads as a card
       that fell into the corner rather than one placed in a column. */
    position: fixed; right: 16px; top: 72px; z-index: 40; display: grid; gap: 6px;
    align-content: start; overflow: auto; overscroll-behavior: contain;
    /* hug the content: a fixed 826px column holding 300px of fields read as a
       panel that had failed to load */
    max-height: calc(100vh - 88px);
    width: 212px; min-width: 204px; padding: 8px 9px;
    background: var(--chip-solid, #fff); color: var(--ink);
    border: 1px solid var(--line); border-radius: 12px; box-shadow: 0 10px 28px #00000018;
    font: 500 11px var(--mono);
  }
  #ed-insp[hidden] { display: none; }
  /* The strip the rail reserves is painted as a column: a hairline at its edge
     and a wash. Reserving 268px and leaving them the same grey as the canvas is
     what made the right third read as a panel that had failed to load; painted,
     the board's off-centre axis reads as a canvas beside a sidebar rather than
     a board someone forgot to centre.
     The column is exactly as wide as the card plus its 16px insets on both
     sides (16 + 212 + 16 = 244). It used to be 268, which put a 24px strip of
     wash to the left of a card that starts at 1196: the board was centred on
     the hairline at 1172 while the eye centres on the card, so at 1440 the
     gutters measured 137.7 left and 161.7 right — a lean a reader sees as
     "failed to centre". */
  #ed-rail {
    /* top:44 painted the column's wash over the header's lower 12px, so the
       band went 233 | 225 at x=1196 and stopped dead in a vertical seam. The
       header owns its 56px corner to corner. */
    position: fixed; top: 56px; right: 0; bottom: 0; width: 244px; z-index: 36;
    pointer-events: none;
    border-left: 1px solid var(--line);
    /* 2.5% was 233 -> 228: a delta of 5, 1.02:1, i.e. no plane at all — the
       244px column read as plain desk and only the floating cards defined it.
       5% lands on ~221 (1.11:1), the same step the dashed group frames use. */
    background: color-mix(in srgb, var(--ink) 5%, transparent);
  }
  body:has(#ed-insp[hidden]) #ed-rail { display: none; }
  #ed-insp .insp-t {
    margin: 3px 0 0; font: 600 13px/1.35 var(--sans); letter-spacing: -.01em;
    text-transform: none; color: var(--ink);
  }
  #ed-insp .insp-meta, #ed-insp .insp-counts {
    margin: 0; font: 500 10px/1.45 var(--mono); letter-spacing: 0;
    text-transform: none; color: var(--dim);
  }
  #ed-insp .insp-tips {
    margin: 4px 0 0; padding: 7px 0 0; list-style: none; border-top: 1px solid var(--line);
    display: grid; gap: 5px; color: var(--dim);
    font: 500 10.5px/1.4 var(--sans); letter-spacing: 0; text-transform: none;
  }
  #ed-insp kbd {
    font: 600 9.5px/1 var(--mono); color: var(--ink); background: var(--shade);
    border: 1px solid var(--line); border-radius: 4px; padding: 2px 4px;
    text-transform: none; letter-spacing: 0;
  }
  #ed-insp .row { display: flex; align-items: center; gap: 5px; }
  /* The type, not a second title. Set as a plain bold word it read as the
     board's name 60px above "0 references" while the header said "Untitled
     board" — two names for one board. A ruled chip says category. */
  #ed-insp .head b {
    font: 600 9px/1 var(--mono); letter-spacing: .07em; text-transform: uppercase;
    border: 1px solid rgb(0 0 0 / 24%); border-radius: 2px; padding: 2px 4px;
  }
  #ed-insp .head span {
    color: var(--dim); font-size: 9px; text-transform: uppercase;
    letter-spacing: .07em; margin-right: auto;
  }
  #ed-insp .head button {
    width: 22px; height: 22px; border-radius: 6px; border: 1px solid var(--line);
    background: transparent; color: var(--ink); display: grid; place-items: center; cursor: pointer;
  }
  #ed-insp .head button:hover { background: var(--shade); }
  #ed-insp .nums { display: grid; grid-template-columns: 1fr 1fr; gap: 3px 8px; }
  #ed-insp label {
    display: flex; align-items: center; gap: 4px; color: var(--dim);
    font-size: 9px; text-transform: uppercase; letter-spacing: .06em;
  }
  #ed-insp input, #ed-insp textarea {
    width: 100%; min-width: 0; border: 0; border-bottom: 1px solid var(--line);
    background: transparent; font: 500 11px var(--mono); color: var(--ink);
    padding: 2px 0; outline: none; -moz-appearance: textfield;
  }
  /* the note is the one field whose whole point is its length: a single-line
     input clipped it at 206px with 459px of text inside */
  #ed-insp textarea {
    resize: none; line-height: 1.45; min-height: 30px;
    font-size: 10px; text-transform: none; letter-spacing: .01em;
  }
  #ed-insp input:focus, #ed-insp textarea:focus { border-color: var(--ink); }
  #ed-insp input::-webkit-outer-spin-button, #ed-insp input::-webkit-inner-spin-button {
    -webkit-appearance: none; margin: 0;
  }
  #ed-insp label.wide { display: grid; gap: 1px; }
  #ed-insp label.wide input { font-size: 10px; letter-spacing: .01em; text-transform: none; }
  #ed-insp .row.nums > label { flex: 1; }
  /* align / distribute / order: one row of equal chips, tall enough to hit */
  #ed-insp .tools { display: flex; gap: 3px; }
  #ed-insp .tools button {
    flex: 1; height: 22px; display: grid; place-items: center; padding: 0;
    border: 1px solid var(--line); border-radius: 6px; background: transparent;
    color: var(--ink); cursor: pointer; transition: background .12s ease, border-color .12s ease;
  }
  #ed-insp .tools button:hover { background: var(--shade); border-color: var(--ink); }
  #ed-insp .tools button:active { transform: translateY(.5px); }
  #ed-insp .tools button.labelled {
    display: flex; align-items: center; justify-content: center; gap: 5px;
    font: 500 9px var(--mono); text-transform: uppercase; letter-spacing: .07em;
  }
  #ed-insp .tools button.labelled svg { width: 13px; height: 13px; }
  #ed-insp .tools button:disabled {
    opacity: .38; cursor: not-allowed; background: transparent; border-color: var(--line);
  }

  /* the one dialog in the editor: two authors, one file, and a real choice */
  #ed-conflict {
    position: fixed; inset: 0; z-index: 70; display: grid; place-items: center;
    background: #0000001f; -webkit-backdrop-filter: blur(3px); backdrop-filter: blur(3px);
  }
  #ed-conflict[hidden] { display: none; }
  #ed-conflict .ed-conflict-card {
    width: min(430px, calc(100vw - 32px));
    background: var(--card); color: var(--ink); border: 1px solid var(--line);
    border-radius: 14px; padding: 15px 16px 13px; box-shadow: 0 26px 64px #0000002e;
    font: 500 12px var(--sans); line-height: 1.55;
  }
  #ed-conflict .hd { font-size: 13px; letter-spacing: -.01em; margin-bottom: 7px; }
  #ed-conflict p { margin: 0 0 8px; }
  #ed-conflict p.dim { color: var(--dim); font-size: 11px; }
  #ed-conflict .row { display: flex; gap: 6px; justify-content: flex-end; margin-top: 10px; }
  #ed-conflict button {
    border: 1px solid var(--line); background: transparent; color: var(--ink);
    border-radius: 8px; padding: 5px 10px; font: 600 11px var(--sans); cursor: pointer;
  }
  #ed-conflict button:hover { background: var(--shade); }
  /* the merge is the recommended way out; the lossy pair sits quieter beside it */
  #ed-conflict button.primary { background: var(--ink); color: var(--paper); border-color: var(--ink); }
  #ed-conflict button.primary:hover { background: var(--ink); opacity: .88; }
  #ed-conflict button[data-act="overwrite"] { color: var(--dim); }
  /* when the file is gone, writing the page back is the safe choice, so it is
     the primary one — and the dimmed-overwrite rule must not grey it out */
  #ed-conflict button.primary[data-act="overwrite"] { color: var(--paper); }
  #ed-conflict ul.clashes { margin: 6px 0 2px; padding: 0; list-style: none; max-height: 46vh; overflow: auto; }
  #ed-conflict ul.clashes li { margin: 0 0 3px; }
  #ed-conflict li.clash {
    display: grid; gap: 5px; padding: 7px 0; border-top: 1px solid var(--line);
    font: 500 11px/1.5 var(--sans); color: var(--ink);
  }
  #ed-conflict li.clash:first-child { border-top: 0; }
  #ed-conflict .clash-what b { font-family: var(--mono); font-weight: 600; }
  #ed-conflict .clash-pick { display: flex; gap: 6px; }
  #ed-conflict .clash-pick label {
    flex: 1; display: flex; align-items: center; gap: 5px; cursor: pointer;
    border: 1px solid var(--line); border-radius: 8px; padding: 4px 7px;
    color: var(--dim); font-size: 10px; text-transform: uppercase; letter-spacing: .05em;
  }
  #ed-conflict .clash-pick label:has(input:checked) {
    border-color: var(--ink); color: var(--ink); background: var(--shade);
  }
  #ed-conflict .clash-pick input { accent-color: var(--ink); margin: 0; }
  #ed-conflict .clash-pick .val {
    font-family: var(--mono); font-size: 11px; text-transform: none; letter-spacing: 0;
    color: var(--ink); overflow-wrap: anywhere;
  }
  #ed-conflict .clash-pick i { color: var(--dim); font-style: normal; }

  /* a visible ring on everything focusable: the dock, the inspector, the dialogs */
  #ed-insp input:focus-visible,
  #ed-insp .head button:focus-visible,
  #ed-insp .tools button:focus-visible,
  #ed-conflict button:focus-visible,
  #ed-conflict input:focus-visible,
  #ed-help button:focus-visible {
    outline: 2px solid var(--ink); outline-offset: 2px;
  }

  #ed-edit { position: fixed; left: 0; top: 0; z-index: 60; width: 320px; }
  #ed-edit[hidden] { display: none; }
  #ed-edit .ed-edit-in {
    background: var(--chip-solid, #fff); border: 1px solid var(--ink); border-radius: 10px;
    box-shadow: 0 14px 36px #00000026; padding: 5px 6px 3px; display: grid; gap: 2px;
  }
  #ed-edit input, #ed-edit textarea {
    width: 100%; border: 0; outline: none; resize: none; background: transparent;
    color: var(--ink); font: 500 13px/1.45 var(--sans); padding: 4px 3px;
  }
  #ed-edit input::placeholder, #ed-edit textarea::placeholder { color: var(--dim); }
  #ed-edit .ed-edit-keys {
    font: 500 9px var(--mono); color: var(--dim); padding: 0 3px 3px; letter-spacing: .05em;
  }
  #ed-edit .ed-edit-keys b { color: var(--ink); font-weight: 600; }

  #ed-toast {
    /* below the header, never across it: a long message wraps instead of
       running over the board title */
    position: fixed; left: 50%; top: 52px; transform: translate(-50%, -8px); z-index: 70;
    max-width: min(560px, calc(100vw - 32px)); text-align: center; line-height: 1.45;
    white-space: normal; overflow-wrap: anywhere;
    background: var(--ink); color: var(--paper); font: 500 11px var(--mono);
    padding: 6px 12px; border-radius: 12px; opacity: 0; pointer-events: none;
    transition: opacity .16s ease, transform .16s ease; box-shadow: 0 8px 22px #00000026;
  }
  #ed-toast.on { opacity: 1; transform: translate(-50%, 0); }

  #ed-help {
    position: fixed; inset: 0; z-index: 80; display: none; place-items: center;
    /* A scrim at #00000014 left the board fully legible under the card, so the
       modal competed with its own background. White, not black and not paper:
       the chrome contract is achromatic (tools/check.py rejects any literal
       whose channels differ) and a grey veil over a light page reads as a
       rendering fault. */
    /* The first cut (.867 + 3px) still let 60px headings read through and the
       card competed with its own background; .93 + 6px puts the board behind
       the paper rather than behind glass. --veil, not a literal: the scrim has
       to follow the theme, or opening help in dark mode turns the whole screen
       white. Both values are equal-channel, as the chrome contract requires. */
    background: var(--veil); -webkit-backdrop-filter: blur(6px); backdrop-filter: blur(6px);
  }
  #ed-help.on { display: grid; }
  #ed-help .ed-help-card {
    width: min(540px, calc(100vw - 32px)); max-height: calc(100vh - 64px); overflow: auto;
    background: var(--card); color: var(--ink);
    border: 1px solid var(--line); border-radius: 16px; padding: 16px 18px;
    box-shadow: 0 28px 70px #00000030; font: 500 12px var(--sans);
    /* centred on the board, not the glass: with the rail mounted the two axes
       are 134px apart and a window-centred card hangs off its own page.
       position+left, not margin: a margin on a grid-centred item is split by
       the centring and only moves the card half the distance (measured 653
       against the board's 586). */
    position: relative; left: var(--help-dx, 0px);
  }
  #ed-help .hd { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
  #ed-help .hd b { font-size: 13px; letter-spacing: -.01em; }
  #ed-help .hd span { color: var(--dim); font-size: 11px; }
  #ed-help .hd .x {
    margin-left: auto; width: 24px; height: 24px; border-radius: 7px; border: 1px solid var(--line);
    background: transparent; color: var(--ink); cursor: pointer; display: grid; place-items: center;
  }
  #ed-help .ed-keys {
    display: grid; grid-template-columns: 1fr 1fr; gap: 6px 22px;
    font: 500 11px var(--mono); color: var(--dim);
    /* The card already scrolls, but the header and the footer have to stay put
       while the list moves: a keymap is read against its own heading. */
    max-height: calc(100vh - 200px); overflow: auto; overscroll-behavior: contain;
  }
  #ed-help kbd {
    display: inline-block; min-width: 15px; padding: 1px 4px; margin-right: 6px;
    border: 1px solid var(--line); border-bottom-width: 2px; border-radius: 4px;
    background: transparent; color: var(--ink); font: 600 10px var(--mono);
    text-align: center;
  }
  #ed-help .ft { margin-top: 12px; color: var(--dim); font-size: 11px; line-height: 1.5;
    /* the footer's last line carried one word ("saved.") on its own — the only
       ragged line in an otherwise strict sheet */
    text-wrap: balance; }
  /* Foot of the right rail: the keymap, in view whenever nothing is selected.
     It anchors the bottom of the column, so the rail reads as a panel with two
     ends instead of one card floating over 600px of empty paper. */
  #ed-railfoot {
    /* Same 16px inset and 212px width as #ed-insp: the rail's two cards used to
       start 16px apart (936 vs 952) and differ by 14px in width, so the column
       read as hand-placed rather than gridded. */
    position: fixed; right: 16px; bottom: 18px; z-index: 39; width: 212px;
    max-height: min(54vh, 430px); overflow: auto; overscroll-behavior: contain;
    padding: 9px 10px 10px; border-radius: 12px;
    background: var(--chip-solid, #fff); border: 1px solid var(--line);
    box-shadow: 0 10px 28px #0000000f; color: var(--dim);
    font: 500 11px var(--mono);
  }
  #ed-railfoot[hidden] { display: none; }
  #ed-railfoot .rf-hd { display: flex; align-items: baseline; gap: 7px; margin-bottom: 7px; }
  #ed-railfoot .rf-hd b {
    color: var(--ink); font: 600 10px var(--mono); letter-spacing: .08em; text-transform: uppercase;
  }
  #ed-railfoot .rf-hd span { font-size: 10px; color: var(--dim); }
  #ed-railfoot .ed-keys {
    display: grid; grid-template-columns: 1fr; gap: 4px;
    font: 500 10.5px var(--mono); color: var(--dim);
  }
  #ed-railfoot kbd {
    display: inline-block; min-width: 14px; padding: 0 4px; margin-right: 6px;
    border: 1px solid var(--line); border-bottom-width: 2px; border-radius: 4px;
    background: transparent; color: var(--ink); font: 600 9.5px var(--mono); text-align: center;
  }
  /* below this width the rail keeps one card, not two: the inspector doubles
     as the orientation card, and it owns a reserved column rather than
     floating over the board's own third column */
  @media (max-width: 1100px) {
    #ed-railfoot { display: none; }
    /* The column is still reserved here — the stage gives up the inspector's
       226+18 whether or not the keymap is in it — so hiding the plane as well
       left the board pinned at 34 with 278px of bare desk to its right and the
       card floating in it. Keep the plane: the reserved column reads as a panel
       edge at 1100 exactly as it does at 1180. */
    #ed-rail { display: block; }
    /* The rail's column is gone here but the pill keeps its 720px floor, so 20
       controls have to fit inside ~702px of content: at 32px each they need
       ~760 and wrapped to two rows 102.5px tall at 1001 while 1099 stayed on
       one. 30px is the width the bar already uses below 1000. */
    #ed-dock button { width: 30px; height: 30px; }
    #ed-dock .sep { margin: 0 2px; }
    /* Three pixels of gutter, not four: at 1001 the 720px pill fits the row by
       exactly 718 of 718, so a wider zoom label ("1.25") wrapped the whole
       toolbar. 19px of slack costs nothing a person can name. */
    #ed-dock { gap: 3px; }
  }
  @media (max-width: 1000px) {
    /* A bar on the window's edge, not a pill: the rule above measures the pill
       against the paper (720px of toolbar under a 390px sheet at 800×513), and
       a 18px inset plus a 38px padded pill also cost fit() ~56px of the 457px
       stage. Square, edge-to-edge and one hairline on top.
       1000, not 900: at 901 the rail cut left the pill 637px for ~700px of
       controls, so it wrapped to two rows 102.5px tall while the board lost
       34px of stage to a bar-shaped reserve. One breakpoint, no band where the
       dock changes shape halfway. */
    #ed-dock {
      left: 0; right: 0; bottom: 0; margin: 0;
      width: auto; max-width: none;
      border-radius: 0; border-left: 0; border-right: 0; border-bottom: 0;
      box-shadow: 0 -10px 30px #00000014;
    }
    #ed-dock { gap: 2px; padding: 5px 8px 6px; }
    /* Here the inspector is a card over the desk, not a column, so the plane it
       was docked in has nothing to hold: 244px of wash behind a floating card
       would be chrome around chrome. */
    #ed-rail { display: none; }
    /* The welcome card is 210px of counts and key hints that the header scope,
       the dock status line and the help sheet all repeat. At the strict
       viewport it took 26% of the glass and shrank the sheet to 351x267 (25% of
       the window) while reading as a column whose content had failed to load.
       Nothing is lost: a real selection still opens the card. */
    #ed-insp.welcome { display: none; }
    /* The inspector is a floating card at this width, so the dock gets the
       whole window (720px at 800) instead of the 544px it had when the rail
       still took a column. The 20-tool row measures 649px at 28px buttons and
       fits on one line: the dock is 60.5px tall, not 93.5px, and the sheet is
       394x300 instead of 351x267 — 23% more board. The old forced break put
       9 controls on a second row for no reason once the rail stopped cutting
       the width, so it is gone and flex-wrap handles narrow phones. */
    /* 30px, not 28: the single row still fits (600px of glyph boxes + 89px of
       gaps and separators inside a 708px content box), and the target grows. */
    #ed-dock button { width: 30px; height: 30px; }
    #ed-dock .sep { margin: 0 2px; }
    /* The panel is still a column, just a narrower one: as a card above the
       dock it measured 210x236 over the board's right column at 800 and cut
       "not a widget you dism…" in half, and taking that height out of the
       frame left the board at 40% of a 513px window. A side card costs the
       board 240px of width and covers none of it. */
    #ed-insp {
      /* the header owns the top 56px: at 44 the white sheet crossed 12px into
         the title's band (elementFromPoint(600,44) returned #ed-insp) */
      /* content height, not column height: the sheet was 210x457 with ~90px
         of copy and ~360px of dead white, the largest empty surface on screen
         after the board. auto keeps it a card that grows with a selection and
         still cannot run off the glass. */
      top: 72px; bottom: auto; height: auto; left: auto; right: 16px;
      width: 210px; min-width: 0; max-height: calc(100vh - 88px); overflow: auto;
    }
  }
  @media (max-width: 720px) {
    #ed-dock { gap: 2px; padding: 5px 6px; }
    #ed-dock button { width: 30px; height: 30px; }
    #ed-dock .sep { margin: 0 2px; }
    #ed-insp { right: 18px; top: 56px; width: 196px; min-width: 0; }
  }
  /* a thumb gets a two-row dock, with the tools nearest the bottom edge */
  @media (pointer: coarse) {
    #ed-dock {
      left: 8px; right: 8px; bottom: 10px; margin: 0; width: auto;
      flex-wrap: wrap; justify-content: center; row-gap: 2px;
      padding: 5px 4px; border-radius: 13px;
    }
    #ed-dock .sep { display: none; }
    #ed-dock button { width: 36px; height: 36px; }
    #ed-dock .grp { gap: 0; }
    #ed-dock .grp.zoom .zval { min-width: 54px; }
    /* the thumb reaches the tools first, then the commands, then zoom */
    #ed-dock .grp { order: 1; }
    #ed-dock .grp.tools { order: 0; }
    #ed-dock .grp.zoom { order: 2; }
    /* the status floats above the dock on a thumb too, never silence */
    #ed-say { max-width: 90vw; font-size: 11px; }
    body.editing #brief { bottom: 148px; }
    #ed-edit { left: 8px; width: auto; right: 8px; }
    #ed-edit input, #ed-edit textarea { font-size: 16px; }
    #ed-edit .ed-edit-keys { display: none; }
    #ed-insp {
      left: 8px; right: 8px; top: auto; bottom: 116px; min-width: 0;
    }
    #ed-hud { font-size: 12px; }
    #ed-sel .ed-h {
      width: calc(16px * var(--k)); height: calc(16px * var(--k));
      border-width: calc(1.6px * var(--k));
    }
    #ed-help .ed-keys { grid-template-columns: 1fr; }
  }
  /* motion is decoration here: nothing hides, jumps or reflows when it is off */
  @media (prefers-reduced-motion: reduce) {
    #ed-toast, #ed-toast.on, #ed-insp .tools button,
    #ed-conflict, #ed-conflict .ed-conflict-card,
    #ed-sel .ed-h, #ed-dock button, #ed-say { transition: none !important; animation: none !important; }
    #ed-toast.on { transform: translate(-50%, 0); }
  }`;

  // ---------------------------------------------------------------- boot
  function boot() {
    const style = document.createElement("style");
    style.id = "ed-style";
    style.textContent = EDIT_CSS;
    document.head.appendChild(style);

    document.body.classList.add("js", "editing");
    document.body.dataset.tool = state.tool;
    buildLayers();
    buildSel();
    const empty = ensure("#ed-empty", "div", stage);
    // NN/g's empty-state rule: say what this is, teach the first move, and give
    // real doors. A blank sheet plus a dock tells a stranger nothing.
    const sampleEl = $("#mood-sample");
    const sample = sampleEl ? JSON.parse(sampleEl.textContent) : null;
    empty.innerHTML = `
      <p class="eyebrow">moodboard</p>
      <p class="t">A brief made of pictures,<br>and the words that hold them together.</p>
      <p class="lede">Start with one image the room has to obey.</p>
      <div class="acts">
        <button type="button" data-act="pick" class="primary">Add a picture…</button>
        <button type="button" data-act="text">Add a text card</button>
      </div>
      ${sample ? '<p class="try"><button type="button" data-act="sample" class="link">Open the sample board <span aria-hidden="true">→</span></button></p>' : ""}
      <p class="k">or drop an image anywhere on the sheet</p>`;
    // The overlay is a child of #stage, whose pointerdown starts a marquee and
    // repaints the board under the pointer — that detaches the button before
    // pointerup, so the click never landed and every door read as dead. Swallow
    // the whole press at the overlay, not just the click.
    ["pointerdown", "pointerup", "mousedown", "mouseup", "click"].forEach((type) => {
      empty.addEventListener(type, (e) => {
        if (e.target.closest("button[data-act]")) e.stopPropagation();
      });
    });
    empty.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      if (b.dataset.act === "pick") pickImage();
      else if (b.dataset.act === "text") {
        // the middle of the stage, not of the window: the rail on the right is
        // not part of the sheet
        const r = stageRect();
        createText({ clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 });
      } else if (b.dataset.act === "sample" && sample) {
        // an honest door: the sample arrives as ordinary refs, so the board you
        // land on is editable
        MOOD.refs = sample.refs.map((r) => ({ ...r, sample: true }));
        MOOD.annots = sample.annots || [];
        MOOD.groups = sample.groups || [];
        MOOD.links = sample.links || [];
        if (sample.brief) MOOD.brief = sample.brief;
        if (sample.meta) MOOD.meta = { ...(MOOD.meta || {}), ...sample.meta };
        paint({ fit: true });
        // Opening a board is not editing it: name the tab, make this state the
        // save baseline and start with an empty undo history, or the empty page
        // stays "Empty" and looks dirty the moment the sample appears.
        const loadedTitle = (MOOD.meta && MOOD.meta.title) || "sample board";
        syncHeader();
        document.title = `🐴 ${loadedTitle} · moodboard`;
        // Opening a board is not editing it: this state is the save baseline,
        // so the page does not open dirty. The empty sheet stays one undo away.
        savedSnap = snap();
        markDirty();
        pushSnapshot();
        say("sample board — edit anything");
      }
    });
    buildDock();
    // the reserved rail is painted, not just emptied: see #ed-rail
    ensure("#ed-rail", "div");
    const insp = ensure("#ed-insp", "div");
    insp.hidden = true;
    ["#ed-guides", "#ed-draft", "#ed-draft-t", "#ed-marq", "#ed-hover"]
      .forEach((s) => ensureLayer(s));

    // the light default is part of the doctrine (artwork is judged on paper):
    // the theme is a session choice, never a stored preference
    document.documentElement.setAttribute("data-theme", "light");

    paint();
    // The rail is an input to the frame (stageRect nets it off the canvas), so
    // it has to exist before the first fit. Mounted afterwards it floated over
    // the board's right column — 45.8px at 800, 9.5px at 1440 — and nothing
    // re-framed, because the stage width had not changed, only the panel had
    // appeared. Measured cold load, both previews.
    renderInspector();
    fit();
    setTool("move");
    // an empty board is already taught in the middle of the sheet; repeating the
    // same three verbs down here just splits the reader's attention
    // A copy with no host behind it has exactly one thing to say, and it is not
    // a keyboard hint: the /stat probe rejects on file:// before this frame, so
    // announcing here overwrote the preview-copy notice with "N marks a
    // reference…" and the copy never told the reader its edits could not land.
    const NO_HOST = "preview copy — nothing here is written to disk";
    const announce = () => say(
      state.host === false
        ? NO_HOST
        : MOOD.refs.length === 0
          ? "an empty board — the sheet says where to start · ? for keys"
          : `N marks a reference · space pans · fitted at ${Math.round(cam.scale * 100)}%, press 1 to read`
    );
    announce();
    // The dock only wraps after its labels exist, and on an empty board that
    // happened after the first fit: it framed the sheet against a 72px toolbar
    // that settles at 89.5px, so the empty sheet measured 401x305 at 800 while
    // the loaded one was 377x287 — the paper jumped 24px the moment the first
    // plate landed. One settled re-fit makes both states agree.
    requestAnimationFrame(() => {
      if (cam.user) return;
      fit();
      announce();
    });
    // ...and the dock can still be mid-settle one frame later, which is what
    // left 800x513 reserving 96px instead of 120 on cold load. The observer
    // catches the height whenever it actually lands.
    watchChrome();

    // the shared pinch/double-tap layer drives this camera too, so a touchscreen
    // behaves the same in the editor as in the viewer
    if (window.MoodGestures && window.MoodGestures.attach) {
      window.MoodGestures.attach(stage, {
        scale: () => cam.scale,
        zoomAt: (ns, px, py) => {
          const r = stageRect();
          zoomAt(r.left + px, r.top + py, ns);
        },
        panBy: (dx, dy) => panBy(dx, dy),
        cancel: () => {
          if (gesture) finishGesture({ pointerId: -1 }, true);
        },
      });
    }
    savedSnap = snap();
    pushSnapshot(snap());
    syncDock();
    renderInspector();
    wireCardKeys();
    syncCardAria();
    wireBrief();
    // a merge ends with a reload, so its outcome is spoken from here, not from
    // the document that is already gone by the time the merged board renders
    try {
      const notice = sessionStorage.getItem("mood-merge-notice");
      if (notice) {
        sessionStorage.removeItem("mood-merge-notice");
        toast(notice, 6000);
        say(notice);
      }
    } catch (_) { /* private mode, or no storage */ }
    // learn the file's content hash at load time (and keep watching it): this is
    // what makes a save safe while two authors share one board
    diskSeed = ensureDiskHash();
    // ...and its text, which is the ancestor a merge needs to keep both authors
    baseSeed = ensureBaseText();
    setInterval(pollDisk, 5000);
    diskSeed.then(() => {
      // no /stat means no host behind this page (a bare file:// build, or a
      // shared read-only copy): writes cannot land, so say it now rather than
      // at the moment someone presses ⌘S and loses an hour of annotation
      if (state.host !== false) return;
      markNoHost();
    });
    // a preview copy already knows at build time, and waiting for the hash
    // probe left Save and Export looking and *being* two different things for a
    // round trip: Export measured disabled=false with the 28% dim on it.
    if (state.host === false) markNoHost();
    window.addEventListener("resize", () => { placeSay(); if (cam.auto || !cam.user) fit(); });
    // The dock's height is an input to the fit, and it changes after the fact:
    // a status line arrives, the buttons re-wrap at a new width. Framing once at
    // load left the last row under the toolbar (measured 11.5px at 800x513), so
    // watch the dock itself and re-frame whenever its height actually moves.
    if (window.ResizeObserver) {
      let dockH = 0;
      const reframe = () => requestAnimationFrame(() => {
        if (cam.auto || !cam.user) fit(); else placeChrome();
      });
      // The dock's height is an input to the fit (it is the floor of the
      // frame); the rail's presence is the other half (it is the right wall).
      // Both arrive after the first paint — the welcome card is rendered later
      // in boot — so without these the sheet sat 33.6px under the rail at 1440
      // and 109.4px at 1180 until an unrelated resize snapped it right.
      new ResizeObserver(() => {
        const d = $("#ed-dock");
        const h = Math.round((d ? d.offsetHeight : 0) * 10) / 10;
        if (h === dockH) return;
        dockH = h;
        reframe();
      }).observe($("#ed-dock"));
      let railW = Math.round(railCut(stage.getBoundingClientRect().width));
      const railWatch = () => {
        // The rail's *width* is what the frame cares about, not the stage's: a
        // panel appearing or growing changes railCut while the stage keeps its
        // size, so watching stageRect left the board fitted to the window.
        const w = Math.round(railCut(stage.getBoundingClientRect().width));
        if (w === railW) return;
        railW = w;
        reframe();
      };
      ["#ed-insp", "#ed-railfoot"].forEach((sel) => {
        const el = $(sel);
        if (el) new ResizeObserver(railWatch).observe(el);
      });
    }
    window.addEventListener("beforeunload", (e) => {
      if (snap() !== savedSnap) {
        e.preventDefault();
        e.returnValue = "";
      }
    });

    state.ready = true;
    document.body.dataset.moodReady = "1";

    window.__mood = {
      api: "mood-editor/2",
      get ready() { return state.ready; },
      state: () => ({
        tool: state.tool,
        selection: state.sel ? { kind: state.sel.kind, ids: state.sel.ids.slice() } : null,
        refs: MOOD.refs.length,
        annots: MOOD.annots.length,
        groups: MOOD.groups.length,
        dirty: snap() !== savedSnap,
        zoom: Math.round(cam.scale * 100) / 100,
        editing: !!state.editing,
        undo: Math.max(0, history.i),
        redo: Math.max(0, history.stack.length - 1 - history.i),
        stack: history.stack.length,
        base: !!baseText,
      }),
      model: () => JSON.parse(JSON.stringify(model())),
      commands: () => Object.keys(CMD),
      run,
      merge: () => mergeBoth(),
      tool: setTool,
      select: (kind, ids) => select(kind, ids),
      refBounds: (id) => {
        const r = byId(id);
        return r ? { x: r.x, y: r.y, w: r.w, h: r.h } : null;
      },
      annot: (id) => {
        const a = annotById(id);
        return a ? JSON.parse(JSON.stringify(a)) : null;
      },
      screenOf: (x, y) => toScreen(x, y),
      boardOf: (x, y) => ({
        x: (x - stageRect().left - cam.tx) / cam.scale + geom.x1,
        y: (y - stageRect().top - cam.ty) / cam.scale + geom.y1,
      }),
      geom: () => ({ ...geom }),
      hud: () => {
        const h = $("#ed-hud");
        return h && h.classList.contains("on") ? h.textContent : null;
      },
      edit: (kind, id) => openEdit({ kind, id }, { x: innerWidth / 2, y: innerHeight / 3 }),
      dom: () => ({
        dock: !!$("#ed-dock"),
        dockButtons: $$("#ed-dock [data-cmd]").length,
        insp: !!($("#ed-insp") && !$("#ed-insp").hidden),
        sel: !!($("#ed-sel") && !$("#ed-sel").hidden),
        help: !!($("#ed-help") && $("#ed-help").classList.contains("on")),
        say: ($("#ed-say") || {}).textContent || null,
        activeTool: ($("#ed-dock [data-tool].on") || {}).dataset
          ? $("#ed-dock [data-tool].on").dataset.tool : null,
      }),
    };
    document.dispatchEvent(new CustomEvent("mood:ready"));
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
