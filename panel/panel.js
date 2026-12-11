/* Panel runtime: gets the layout, builds the grid, streams metrics over WebSocket.
   Also runs inside the Settings editor's live preview (PREVIEW): there the layout is pushed in with
   postMessage so unsaved edits show instantly, and buttons never fire real actions. */
(function () {
  const W = window.DOCKLY_WIDGETS;
  const esc = window.DOCKLY_ESC;
  const grid = document.getElementById("grid");
  const statusEl = document.getElementById("status");
  const pager = document.getElementById("pager");
  const PREVIEW = window.parent !== window;

  // ---------- real viewport size ----------
  // iOS Safari's 100vh includes the area behind its toolbars, so bottom rows got cut off. Measure what is
  // actually visible and expose it as CSS variables (--vh = 1% of the visible height, --app-h = all of it).
  const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  function setViewport() {
    const h = (window.visualViewport && window.visualViewport.height) || window.innerHeight;
    const root = document.documentElement.style;
    root.setProperty("--vh", h / 100 + "px"); root.setProperty("--app-h", h + "px");
  }
  setViewport();
  window.addEventListener("resize", setViewport);
  window.addEventListener("orientationchange", () => setTimeout(setViewport, 250)); // iOS reports the old size at first
  if (window.visualViewport) window.visualViewport.addEventListener("resize", setViewport);
  // iOS ignores user-scalable=no: block pinch-zoom and double-tap zoom explicitly
  for (const ev of ["gesturestart", "gesturechange"]) document.addEventListener(ev, (e) => e.preventDefault());

  // Token: from ?token=... (first time) then remembered on the phone
  const params = new URLSearchParams(location.search);
  let token = params.get("token");
  window.DOCKLY_DEMO = !!params.get("demo");   // ?demo=1: sample data for screenshots/docs (read here, before the URL is cleaned)
  try {
    if (token) {
      localStorage.setItem("dockly-token", token);
      // Keep the token out of the address bar/history, except on iOS: a Home Screen app is a separate
      // storage jail there and can only learn the token from the URL it was added with.
      if (!IOS) history.replaceState(null, "", location.pathname);
    } else token = localStorage.getItem("dockly-token");
  } catch {}
  // After a one-time pairing the server sets an HttpOnly cookie that identifies this phone for a year, so no header is
  // needed. The header is only used for an old "?token=" link or the editor's own preview.
  const authHeaders = () => (token ? { "x-dockly-token": token } : {});
  window.DOCKLY_AUTH = authHeaders;   // widgets that call the agent (weather) use it

  let layout = null, page = Math.max(0, parseInt(params.get("page"), 10) || 0), mounted = [], cleanups = [], ws = null;   // ?page=2 opens that page
  const FULL_ROW = new Set(["calendar", "claude", "ccagents", "cclaunch", "github", "sysmon", "pnl", "reminder", "nowplaying", "mediacontrol"]);   // portrait: these always take the whole row
  const states = {}; // per-widget state that survives re-renders (e.g. a running timer)

  // ---------- theme ----------
  if (window.DOCKLY_DEMO) document.body.classList.add("demo");
  const hexToRgb = (h) => { const n = parseInt(h.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };
  function shiftHue(hex, deg) { // accent2 = accent rotated around the colour wheel
    let [r, g, b] = hexToRgb(hex).map((v) => v / 255);
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
    let h = 0, s = 0;
    if (d) {
      s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
      h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4; h *= 60;
    }
    h = (h + deg + 360) % 360; s = Math.max(s, 0.55); const ll = Math.min(Math.max(l, 0.6), 0.72);
    const f = (n) => { const k = (n + h / 30) % 12, a = s * Math.min(ll, 1 - ll); return Math.round(255 * (ll - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)))); };
    return [f(0), f(8), f(4)];
  }
  function applyTheme() {
    const t = layout && layout.theme; if (!t) return;
    const root = document.documentElement.style;
    const a = hexToRgb(t.accent), a2 = shiftHue(t.accent, 55);
    root.setProperty("--accent", t.accent); root.setProperty("--accent-rgb", a.join(", "));
    root.setProperty("--on-accent", (0.299 * a[0] + 0.587 * a[1] + 0.114 * a[2]) > 150 ? "#0b0f17" : "#fff");   // readable text on a light or dark accent
    root.setProperty("--accent2", `rgb(${a2.join(",")})`); root.setProperty("--accent2-rgb", a2.join(", "));
    root.setProperty("--accent3-rgb", shiftHue(t.accent, 150).join(", ")); root.setProperty("--accent4-rgb", shiftHue(t.accent, 215).join(", "));   // the Liquid glass backdrop follows your accent colour
    root.setProperty("--bg", t.background);
    root.setProperty("--radius", (t.radius ?? 22) + "px");
    root.setProperty("--gap", ({ compact: 6, cozy: 10, roomy: 16 }[t.density || "cozy"]) + "px");
    document.body.dataset.card = t.card || "glass";
    const lowEnd = (navigator.deviceMemory && navigator.deviceMemory <= 2) || (navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 2);   // an old phone: lighter by itself
    document.body.classList.toggle("eco", !!(layout.ui && layout.ui.eco) || !!lowEnd);   // battery saver: no blur, no moving backdrop
    // Liquid glass: five soft colour shapes behind the cards, each drifting a little on its own (CSS only, see .lq-bg)
    let lq = document.querySelector(".lq-bg");
    if (t.card === "liquid" && !lq) { lq = document.createElement("div"); lq.className = "lq-bg"; lq.innerHTML = "<i></i><i></i><i></i><i></i><i></i>"; document.body.prepend(lq); }
    else if (t.card !== "liquid" && lq) lq.remove();
    // Glass strength from the transparency slider (default 50 %). Down to 50 %: the white sheen fades (--gk). Below 50 %: it stays
    // see-through but gets a smoky dark tint (--gd) instead of turning milky white.
    const gs = (100 - Math.max(10, Math.min(90, t.transparency ?? 50))) / 50;
    root.setProperty("--gk", Math.min(1, gs).toFixed(3)); root.setProperty("--gd", (Math.max(0, gs - 1) * 0.3).toFixed(3));
    document.body.classList.toggle("nolabels", !!(layout.ui && layout.ui.labels === false)); // icon-only buttons = bigger logos
    if (window.DOCKLY_SOUND_ON) window.DOCKLY_SOUND_ON(!PREVIEW && !(layout.ui && layout.ui.sound === false));   // Settings -> Look -> Click sound (silent in the editor's preview)
    if (window.DOCKLY_HAPTICS) window.DOCKLY_HAPTICS(!(layout.ui && layout.ui.haptics === false));   // Settings -> Look -> Buzz on tap
    if (window.DOCKLY_ISLAND) window.DOCKLY_ISLAND.configure(!(layout.ui && layout.ui.island === false));
    const meta = document.querySelector('meta[name="theme-color"]'); if (meta) meta.content = t.background;
  }

  // ---------- chrome ----------
  let statusTimer = null;
  const setStatus = (text, cls) => {
    statusEl.textContent = text; statusEl.className = "status show " + (cls || "");
    clearTimeout(statusTimer);
    if (cls === "ok") statusTimer = setTimeout(() => statusEl.classList.remove("show"), 1800);
  };

  // Pairing screen: one-time code (shown on the PC) -> the server remembers this phone with a cookie, for good.
  function askForToken(msg) {
    document.body.innerHTML = `<div class="error-screen"><h2>Dockly</h2><p>${esc(msg)}</p>
      <input id="t" placeholder="XXXX-XXXX" maxlength="9" autocapitalize="characters" autocomplete="off" autocorrect="off" spellcheck="false" style="text-align:center;letter-spacing:.2em;font-size:22px;font-weight:700" />
      <button id="b">Pair this phone</button><p id="pe" style="color:var(--bad);min-height:1.2em;font-size:13px"></p>
      <small style="color:var(--muted);max-width:360px;line-height:1.5">On the PC open Dockly Settings, go to <b>Connect phone</b> and press <b>New code</b>. A code works once and expires after 10 minutes.</small></div>`;
    const input = document.getElementById("t"), err = document.getElementById("pe");
    input.oninput = () => { // XXXX-XXXX while typing
      const v = input.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 8);
      input.value = v.length > 4 ? v.slice(0, 4) + "-" + v.slice(4) : v;
    };
    const go = async () => {
      err.textContent = "";
      try {
        const r = await fetch("/api/pair/claim", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code: input.value }) });
        if (r.ok) { try { localStorage.setItem("dockly-token", (await r.json()).token); } catch {} location.replace(location.pathname); return; }
        err.textContent = r.status === 429 ? "Too many tries - wait a minute." : "That code didn't work. It may be used or expired - show a new one on the PC.";
      } catch { err.textContent = "Can't reach the PC. Same Wi-Fi?"; }
    };
    document.getElementById("b").onclick = go;
    input.onkeydown = (e) => { if (e.key === "Enter") go(); };
  }

  // Run a Control Deck action. opts.new = long-press: open a NEW window/tab instead of focusing the one already open.
  // Returns { ok, did } where did is "focused" (existing window brought forward) or "launched".
  async function runAction(id, opts) {
    if (PREVIEW) return { ok: true, did: "" }; // the editor preview must never trigger real actions
    try {
      const r = await fetch(`/api/action/${encodeURIComponent(id)}${opts && opts.new ? "?new=1" : ""}`, { method: "POST", headers: authHeaders(), keepalive: true });
      let did = ""; try { did = (await r.json()).did || ""; } catch {}
      return { ok: r.ok, did };
    } catch { return { ok: false, did: "" }; }
  }

  // transport controls + cover art for the Now Playing widget and the island (built-in, not Control Deck actions)
  async function mediaCmd(cmd, arg, sid) {   // sid: which player (the stacked media card); none = the active one
    if (PREVIEW) return true;
    try {
      const qs = new URLSearchParams(); if (arg != null) qs.set("pos", arg); if (sid) qs.set("sid", sid);
      const q = qs.toString() ? "?" + qs : "";
      const r = await fetch(`/api/media/${encodeURIComponent(cmd)}${q}`, { method: "POST", headers: authHeaders() });
      return r.ok;
    } catch { return false; }
  }
  async function volumeCmd({ level, mute } = {}) { // slider / mute button: { level: 0-100 } or { mute: "toggle"|"on"|"off" }
    if (PREVIEW) return true;
    const q = new URLSearchParams(); if (level != null) q.set("level", level); if (mute != null) q.set("mute", mute);
    try { return (await fetch(`/api/volume?${q}`, { method: "POST", headers: authHeaders() })).ok; } catch { return false; }
  }
  // The phone's cover art loads with its device cookie; only the editor's preview (this PC, localhost) puts the token in the URL.
  const artUrl = (id, sid) => `/api/nowplaying/art?id=${encodeURIComponent(id)}${sid ? "&sid=" + encodeURIComponent(sid) : ""}${PREVIEW && token ? "&token=" + encodeURIComponent(token) : ""}`;
  window.DOCKLY_API = { media: mediaCmd, volume: volumeCmd, artUrl };

  // ---------- render ----------
  function render() {
    if (!layout) return;
    const { cols, rows } = layout.grid;
    // Portrait: the 12x6 landscape layout is re-flowed into 4 columns and scrolls vertically.
    const portrait = window.innerHeight > window.innerWidth;
    document.body.classList.toggle("portrait", portrait);
    document.documentElement.style.overflowY = portrait ? "auto" : "hidden";
    document.documentElement.style.height = portrait ? "auto" : "";
    if (portrait) { grid.style.gridTemplateColumns = "repeat(4, minmax(0, 1fr))"; grid.style.gridTemplateRows = ""; }
    else {
      grid.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
      grid.style.gridTemplateRows = `repeat(${rows}, minmax(0, 1fr))`;
    }
    for (const stop of cleanups) { try { stop(); } catch {} }  // clear old widget timers before rebuilding
    cleanups = []; grid.innerHTML = ""; mounted = [];
    if (page >= layout.pages.length) page = 0;                 // a page was deleted in Settings
    const p = layout.pages[page];
    document.body.classList.toggle("multi", layout.pages.length > 1);
    // the island is for pages WITHOUT a What's Playing card; if this page has one, the card does the job
    if (window.DOCKLY_ISLAND) window.DOCKLY_ISLAND.suppress(p.widgets.some((w) => w.type === "nowplaying" || w.type === "mediacontrol"));
    // reading order (top-to-bottom, left-to-right) is what portrait flows in
    const ordered = portrait ? [...p.widgets].sort((a, b) => a.y - b.y || a.x - b.x) : p.widgets;
    ordered.forEach((w, i) => {
      const def = W[w.type];
      const el = document.createElement("div");
      el.className = "card";
      el.style.setProperty("--i", i);
      if (portrait) { // buttons stay 1 column, normal cards take half the width, wide ones the full width
        const pr = def && def.portrait;   // a card can say how much room it needs in portrait: { cols: 1-4, rows: n }
        el.style.gridColumn = `span ${pr ? pr.cols : w.w <= 2 ? 1 : (w.w <= 6 && !FULL_ROW.has(w.type)) ? 2 : 4}`;   // big cards (calendar, monitor...) need the full width
        el.style.gridRow = `span ${pr ? pr.rows : FULL_ROW.has(w.type) && w.h >= 4 ? 3 : (w.type === "nowplaying" || w.type === "reminder") ? Math.max(2, Math.ceil(w.h / 2)) : Math.max(1, Math.ceil(w.h / 2))}`;   // tall cards get 3 rows in portrait
      } else {
        el.style.gridColumn = `${w.x + 1} / span ${w.w}`;
        el.style.gridRow = `${w.y + 1} / span ${w.h}`;
        const cols = (layout.grid && layout.grid.cols) || 12;
        if (w.x === 0) el.classList.add("edge-l");               // touches the left / right screen edge: its text keeps clear of the notch
        if (w.x + w.w >= cols) el.classList.add("edge-r");
      }
      grid.appendChild(el);
      if (!def) { el.innerHTML = `<div class="label">Unknown widget: ${esc(w.type)}</div>`; return; }
      try {
        const stop = def.mount(el, { ...(def.defaults || {}), ...(w.opts || {}) }, { id: w.id, actions: layout.actions, runAction, media: mediaCmd, volume: volumeCmd, artUrl, state: (states[w.id] ||= {}) });
        if (typeof stop === "function") cleanups.push(stop);
      } catch (e) { console.error(e); el.innerHTML = `<div class="label">${esc(w.type)} failed to load</div>`; return; }
      if (def.update) { mounted.push({ def, el }); if (lastMetrics) { try { def.update(lastMetrics, el); } catch {} } }
    });
    drawPager();
  }

  // Page indicator: a tiny overlay pill (page name above the dots) that appears when you change page or swipe, then slides away.
  // It takes no layout space at all, so the dashboard uses the whole screen.
  let pagerTimer = null;
  function drawPager() {
    const nm = (layout.pages[page] && layout.pages[page].name || "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");   // which template / page this is
    pager.innerHTML = layout.pages.length > 1
      ? `<span class="pg-name">${nm}</span><span class="pg-dots">${layout.pages.map((_, i) => `<span data-i="${i}" class="${i === page ? "on" : ""}"></span>`).join("")}</span>`
      : "";
  }
  function showPager(ms = 1700) {
    if (!layout || layout.pages.length < 2) return;
    pager.classList.add("show"); clearTimeout(pagerTimer);
    pagerTimer = setTimeout(() => pager.classList.remove("show"), ms);
  }

  function goPage(n, dir, vertical) {
    if (!layout || layout.pages.length < 2) return;
    const total = layout.pages.length;
    page = (n + total) % total;
    grid.classList.remove("slide-l", "slide-r", "slide-u", "slide-d"); void grid.offsetWidth; // restart the animation
    grid.classList.add(vertical ? (dir < 0 ? "slide-d" : "slide-u") : (dir < 0 ? "slide-r" : "slide-l"));
    render(); showPager();
  }

  // Swipe left/right OR up/down to change pages; tap a pager dot to jump.
  // Up/down is left to scrolling when the page itself (portrait) or the thing under the finger (a long list) can scroll.
  const canScrollY = (el) => {
    for (; el && el !== document.body && el.nodeType === 1; el = el.parentElement) {
      const oy = getComputedStyle(el).overflowY;
      if ((oy === "auto" || oy === "scroll") && el.scrollHeight > el.clientHeight + 2) return true;
    }
    return false;
  };
  const pageScrolls = () => document.documentElement.scrollHeight > window.innerHeight + 8;
  let sx = null, sy = null, lx = 0, ly = 0, sTarget = null, dir = "";
  document.addEventListener("touchstart", (e) => {
    if (e.touches.length > 1) { sx = null; return; }                                // multi-finger = gesture, not a swipe
    // sliders / progress bars / note text use horizontal drags themselves: never turn those into page swipes
    if (e.target.closest && e.target.closest("[data-noswipe],textarea,input")) { sx = null; return; }
    sx = lx = e.touches[0].clientX; sy = ly = e.touches[0].clientY; sTarget = e.target; dir = "";
    if (sy > window.innerHeight - 46) showPager(2200);          // touching the bottom edge peeks the indicator
  }, { passive: true });
  // Not passive: once the finger clearly moves up/down on a page that does not scroll, we take the gesture ourselves.
  // Otherwise the browser may claim it (and cancel the touch) when it starts on a card, so swipes only worked at the screen edges.
  document.addEventListener("touchmove", (e) => {
    if (sx === null) return;
    lx = e.touches[0].clientX; ly = e.touches[0].clientY;
    const adx = Math.abs(lx - sx), ady = Math.abs(ly - sy);
    if (adx > 28 || ady > 28) showPager(1200);                  // a swipe has started
    if (!dir && (adx > 10 || ady > 10)) dir = ady > adx * 1.2 ? "v" : "h";
    if (dir === "v" && e.cancelable && !pageScrolls() && !canScrollY(sTarget)) e.preventDefault();
  }, { passive: false });
  const swipeEnd = (x, y) => {
    if (sx === null || !layout) { sx = null; return; }
    const dx = x - sx, dy = y - sy, tgt = sTarget; sx = null;
    if (tgt && tgt.closest && tgt.closest("textarea")) return;  // don't swipe while selecting note text
    if (Math.abs(dx) >= 80 && Math.abs(dx) >= Math.abs(dy) * 1.5) return goPage(page + (dx < 0 ? 1 : -1), dx < 0 ? 1 : -1);   // left / right
    if (Math.abs(dy) >= 60 && Math.abs(dy) >= Math.abs(dx) * 1.3 && !pageScrolls() && !canScrollY(tgt)) return goPage(page + (dy < 0 ? 1 : -1), dy < 0 ? 1 : -1, true);   // up / down
  };
  document.addEventListener("touchend", (e) => swipeEnd(e.changedTouches[0].clientX, e.changedTouches[0].clientY));
  document.addEventListener("touchcancel", () => swipeEnd(lx, ly));   // the browser took the gesture: use where the finger had got to
  pager.addEventListener("click", (e) => {
    const i = e.target.dataset && e.target.dataset.i;
    if (i != null) goPage(+i, +i > page ? 1 : -1);
  });

  // First tap: go fullscreen in a normal browser (the Android app is already fullscreen)
  if (!PREVIEW) {
    document.addEventListener("click", function fs() {
      document.removeEventListener("click", fs);
      const d = document.documentElement;
      if (!document.fullscreenElement && d.requestFullscreen) d.requestFullscreen().catch(() => {});
    });
    // Keep the screen awake: it's a desk panel
    const keepAwake = async () => { try { if (navigator.wakeLock) await navigator.wakeLock.request("screen"); } catch {} };
    keepAwake(); document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") keepAwake(); });
  }

  // ---------- live updates ----------
  // The agent stamps every WebSocket message with the layout version (v) and the panel code version (build):
  //   v changed     -> someone pressed Save in Settings: re-fetch the layout now (no 30s wait)
  //   build changed -> Dockly's own files were updated: reload this page
  let lastMetrics = null, serverV = null, serverBuild = null;

  async function refreshLayout() {
    if (PREVIEW) return; // the editor pushes unsaved layouts into the preview
    try {
      const r = await fetch("/api/layout", { headers: authHeaders(), cache: "no-store" });
      if (r.status === 401) return askForToken("This phone was signed out on the PC. Pair it again to continue.");
      if (!r.ok) return;
      const fresh = await r.json();
      if (JSON.stringify(fresh) !== JSON.stringify(layout)) { layout = fresh; applyTheme(); render(); window.dispatchEvent(new Event("dockly-layout")); }
    } catch {}
  }

  function drawAll() {
    if (!lastMetrics) return;
    if (window.DOCKLY_ISLAND) window.DOCKLY_ISLAND.update(lastMetrics.media, lastMetrics.volume);
    for (const m of mounted) { try { m.def.update(lastMetrics, m.el); } catch (e) { console.error(e); } }
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) drawAll(); });   // back on screen: catch up in one go

  function connectWs() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    // The token rides in the subprotocol list, not the URL (URLs end up in logs); without one the device cookie is used.
    ws = token ? new WebSocket(`${proto}://${location.host}/ws`, ["dockly", "dockly-token." + token]) : new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => { setStatus("live", "ok"); window.dispatchEvent(new CustomEvent("dockly-ws", { detail: true })); refreshLayout(); }; // catch edits made while we were disconnected
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "media") { // quick update (4x/s when something changed): redraw only the player UI
        if (!lastMetrics) return;
        lastMetrics.media = msg.media; lastMetrics.volume = msg.volume;
        if (window.DOCKLY_ISLAND) window.DOCKLY_ISLAND.update(msg.media, msg.volume);
        for (const m of mounted) if (m.def.live) { try { m.def.update(lastMetrics, m.el); } catch (e) { console.error(e); } }
        return;
      }
      if (msg.type !== "metrics") return;
      if (msg.build) { if (serverBuild && msg.build !== serverBuild) return location.reload(); serverBuild = msg.build; }
      if (msg.v != null) { if (serverV !== null && msg.v !== serverV) refreshLayout(); serverV = msg.v; }
      lastMetrics = msg.delta && lastMetrics ? { ...lastMetrics, ...msg.data } : msg.data;   // the PC only sends what changed
      if (document.hidden || dimEl.classList.contains("on")) return;   // screen off / dimmed to the clock: keep the data, skip the drawing
      drawAll();
    };
    ws.onclose = (ev) => {
      if (ev.code === 4401) return askForToken("This phone was signed out on the PC. Pair it again to continue.");
      setStatus("reconnecting…", "bad");
      window.dispatchEvent(new CustomEvent("dockly-ws", { detail: false }));
      setTimeout(connectWs, 2000);
    };
  }

  async function start() {
    try {
      const r = await fetch("/api/layout", { headers: authHeaders() });
      if (r.status === 401) {
        return askForToken(params.get("pair") === "expired"
          ? "That QR code was already used or has expired. Scan the new one, or type the code shown on your PC."
          : "Pair this phone with your PC: type the code shown in Dockly Settings → Connect phone.");
      }
      layout = await r.json();
    } catch {
      setStatus("PC agent not reachable, retrying…", "bad");
      return setTimeout(start, 3000);
    }
    applyTheme();
    render(); showPager(2400); // a quick hint on launch that there are more pages
    connectWs();
    window.dispatchEvent(new Event("dockly-layout")); // starts the idle-dim timer
    if (PREVIEW) return; // the editor pushes layout changes; never overwrite them from the server
    // Changes arrive instantly over the WebSocket (see above); this slow poll is only a safety net.
    setInterval(refreshLayout, 30000);
  }

  // Settings editor -> preview iframe (same origin only)
  window.addEventListener("message", (e) => {
    if (!PREVIEW || e.origin !== location.origin || e.source !== window.parent) return;
    const d = e.data;
    if (!d || d.type !== "dockly-preview" || !d.layout) return;
    layout = d.layout; if (Number.isInteger(d.page)) page = d.page;
    applyTheme(); render();
  });

  // ---------- rotate: re-flow when the phone changes orientation ----------
  let wasPortrait = window.innerHeight > window.innerWidth, resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const now = window.innerHeight > window.innerWidth;
      if (now !== wasPortrait) { wasPortrait = now; render(); }
    }, 150);
  });

  // ---------- "waiting for PC" overlay (only after 4 s, so short blips stay quiet) ----------
  const offlineEl = document.createElement("div");
  offlineEl.className = "offline";
  offlineEl.innerHTML = `<div class="pulse"></div><b>Waiting for your PC…</b><small>Is the Dockly agent running? On Wi-Fi, check that both devices are on the same network. Reconnecting automatically.</small>`;
  document.body.appendChild(offlineEl);
  let offlineTimer = null;
  const showOffline = () => { clearTimeout(offlineTimer); offlineTimer = setTimeout(() => offlineEl.classList.add("on"), 4000); };
  const hideOffline = () => { clearTimeout(offlineTimer); offlineEl.classList.remove("on"); };
  window.addEventListener("dockly-ws", (e) => (e.detail ? hideOffline() : !PREVIEW && showOffline()));

  // ---------- idle dim (Settings -> Appearance): dark clock after N idle minutes, tap to wake ----------
  const dimEl = document.createElement("div");
  dimEl.className = "dim"; dimEl.innerHTML = `<div class="t"></div><div class="d"></div>`;
  document.body.appendChild(dimEl);
  let idleTimer = null, swallowUntil = 0, dimClock = null;
  function drawDimClock() {
    const d = new Date();
    dimEl.querySelector(".t").textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    dimEl.querySelector(".d").textContent = d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
  }
  function wake() {
    if (dimEl.classList.contains("on")) { swallowUntil = Date.now() + 450; clearInterval(dimClock); }
    dimEl.classList.remove("on"); setTimeout(drawAll, 0);
    clearTimeout(idleTimer);
    const m = (layout && layout.ui && layout.ui.dim_after_min) | 0;
    if (!m || PREVIEW) return;
    idleTimer = setTimeout(() => { drawDimClock(); dimClock = setInterval(drawDimClock, 15000); dimEl.classList.add("on"); }, m * 60000);
  }
  for (const ev of ["pointerdown", "touchstart", "keydown"]) document.addEventListener(ev, wake, { passive: true });
  // the tap that wakes the screen must not also press whatever button is underneath
  document.addEventListener("click", (e) => { if (Date.now() < swallowUntil) { e.stopPropagation(); e.preventDefault(); } }, true);
  window.addEventListener("dockly-layout", wake);


  // ---------- three fingers anywhere = mute / unmute, with a big animation ----------
  const fx = document.createElement("div");
  fx.className = "mutefx";
  fx.innerHTML = `<div class="vig"></div><div class="ring"></div><div class="ring"></div><div class="ring"></div>
    <div class="core"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
      <path class="spk" d="M3 9h4l5-4v14l-5-4H3z" fill="currentColor" stroke="none"/>
      <path class="w1" d="M15 9q3 3 0 6"/><path class="w2" d="M18 6.5q5 5.5 0 11"/>
      <path class="x1" d="M16 9.5l5 5"/><path class="x2" d="M21 9.5l-5 5"/></svg></div><div class="txt"></div>`;
  document.body.appendChild(fx);
  let fxTimer = null;
  function playMuteFx(muted) {
    fx.classList.remove("show"); void fx.offsetWidth;                   // restart the animation if it is already running
    fx.classList.toggle("on", !muted);
    fx.querySelector(".txt").textContent = muted ? "MUTED" : "SOUND ON";
    fx.classList.add("show");
    clearTimeout(fxTimer); fxTimer = setTimeout(() => fx.classList.remove("show"), 1250);
    if (navigator.vibrate) navigator.vibrate(muted ? [30, 40, 60] : [20, 30, 20, 30, 20]);
  }
  let threeDown = false, muteHold = null;
  document.addEventListener("touchstart", (e) => {
    if (PREVIEW || e.touches.length !== 3 || threeDown) return;
    threeDown = true;
    const vol = lastMetrics && lastMetrics.volume;
    // our own last gesture wins for 2 s, so a server update that is still on its way can't make a quick second gesture repeat it
    const current = muteHold && Date.now() < muteHold.until ? muteHold.val : !!(vol && vol.muted);
    const muted = !current;                                             // the state we are switching to
    muteHold = { val: muted, until: Date.now() + 2000 };
    if (vol) vol.muted = muted;                                         // optimistic; the next update confirms it
    volumeCmd({ mute: muted ? "on" : "off" });                          // explicit on/off, never a blind toggle
    playMuteFx(muted);
    swallowUntil = Date.now() + 700;                                    // the lift-off must not press a button
  }, { passive: true });
  const threeEnd = (e) => { if (e.touches.length === 0) threeDown = false; };
  document.addEventListener("touchend", threeEnd, { passive: true });
  document.addEventListener("touchcancel", threeEnd, { passive: true });

  start();
  if (PREVIEW) window.parent.postMessage({ type: "dockly-preview-ready" }, location.origin);
})();
