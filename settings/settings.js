/* Settings editor: widget palette, drag/resize canvas, inspector, templates, actions, pairing, live preview.
   Everything is edited in `cfg` (in memory); "Save" PUTs it to the agent. The preview iframe gets the
   unsaved layout through postMessage, so what you see is what the phone will show. */
(function () {
  const W = window.DOCKLY_WIDGETS, PRESETS = window.DOCKLY_PRESETS || [], esc = window.DOCKLY_ESC;
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => [...document.querySelectorAll(s)];
  let cfg = null, page = 0, selected = null, savedJson = "", serverRev = null, token = "";   // serverRev = layout revision the PC had when we last looked

  const ACCENTS = ["#4f9dff", "#7c5cff", "#ff5d8f", "#ff8a3d", "#ffc83d", "#3ddc97", "#2ee6d6", "#e8edf5"];
  const BACKGROUNDS = ["#0b0f17", "#000000", "#0d1117", "#120d1a", "#0c1512", "#161616", "#10131c", "#1a1020"];
  const KINDS = {
    url: { icon: "🌐", ph: "https://example.com" }, app: { icon: "🚀", ph: "notepad · code · spotify: · notion:" },
    command: { icon: "⌨️", ph: 'wt claude · python C:/scripts/x.py' }, browser: { icon: "🧭" }, hotkey: { icon: "⌥", ph: "ctrl+shift+p" },
    media: { icon: "🎵", options: ["playpause", "next", "prev", "volup", "voldown", "mute"] },
    system: { icon: "⚙️", options: ["lock", "sleep"] },
  };

  // Browser button: its logo + name come from the PC ("default" = this PC's default browser), never from the saved icon
  let BR = { default: null, items: [] };
  async function loadBrowsers() { try { BR = await (await fetch("/api/browsers")).json(); } catch {} }
  const browserKey = (v) => (v && v !== "default" ? v : BR.default);
  const browserName = (k) => ((BR.items.find((b) => b.key === k) || {}).label) || "Browser";
  function shown(a) {
    if (!a || a.kind !== "browser") return a;
    const k = browserKey(a.value);
    return { ...a, icon: k ? "ic:" + k : "ic:globe", label: a.label || browserName(k) };
  }

  const uid = (p) => p + Math.random().toString(36).slice(2, 7);
  const curPage = () => cfg.pages[page];
  const widgetOf = (id) => curPage().widgets.find((x) => x.id === id);
  const hueOf = (s) => { let h = 0; for (const ch of String(s)) h = (h * 31 + ch.charCodeAt(0)) % 360; return h; };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  let toastTimer = null;
  function toast(msg, err) {
    const t = $("#toast"); t.textContent = msg; t.className = "show" + (err ? " err" : "");
    clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.className = ""), 2200);
  }

  // ---------- change tracking + live preview ----------
  let previewTimer = null, histTimer = null, restoring = false;
  function changed() {
    $("#dirty").hidden = JSON.stringify(cfg) === savedJson;
    clearTimeout(previewTimer); previewTimer = setTimeout(sendPreview, 60);
    if (!restoring) { clearTimeout(histTimer); histTimer = setTimeout(snapshot, 350); } // drags coalesce into one undo step
  }
  function sendPreview() {
    const f = $("#preview"); if (!f.contentWindow || !cfg) return;
    const layout = {
      grid: cfg.grid, theme: cfg.theme, ui: cfg.ui, pages: cfg.pages,
      actions: Object.fromEntries(Object.entries(cfg.actions).map(([k, a]) =>
        [k, { label: shown(a).label, icon: shown(a).icon, repeat: a.kind === "media" && (a.value === "volup" || a.value === "voldown") }])),
    };
    f.contentWindow.postMessage({ type: "dockly-preview", layout, page }, location.origin);
  }

  // ---------- undo / redo ----------
  let hist = [], hi = -1;
  function updateUndo() { $("#undo").disabled = hi <= 0; $("#redo").disabled = hi >= hist.length - 1; }
  function snapshot() {
    const j = JSON.stringify(cfg); if (hist[hi] === j) return;
    hist = hist.slice(0, hi + 1); hist.push(j); if (hist.length > 100) hist.shift(); hi = hist.length - 1; updateUndo();
  }
  function restore(j) {
    cfg = JSON.parse(j); page = Math.min(page, cfg.pages.length - 1); if (!widgetOf(selected)) selected = null;
    restoring = true; renderAll(); changed(); restoring = false; updateUndo();
  }
  function undo() { clearTimeout(histTimer); snapshot(); if (hi > 0) restore(hist[--hi]); }
  function redo() { clearTimeout(histTimer); if (hi < hist.length - 1) restore(hist[++hi]); }
  function renderAll() { applyThemeToUi(); renderPages(); renderEditor(); renderProps(); renderActions(); }
  $("#undo").onclick = undo; $("#redo").onclick = redo;
  document.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    const k = e.key.toLowerCase();
    if (k === "z" && !e.shiftKey) { e.preventDefault(); undo(); } else if (k === "y" || (k === "z" && e.shiftKey)) { e.preventDefault(); redo(); }
  });
  window.addEventListener("message", (e) => {
    if (e.origin === location.origin && e.source === $("#preview").contentWindow && e.data && e.data.type === "dockly-preview-ready") sendPreview();
  });
  window.addEventListener("beforeunload", (e) => {
    if (cfg && JSON.stringify(cfg) !== savedJson) { e.preventDefault(); e.returnValue = ""; }
  });

  // The preview iframe renders at a real phone size and is scaled down to fit its frame:
  // landscape 800x360, portrait 360x760 (the panel re-flows itself when its viewport turns portrait).
  let orient = "land";
  function fitPreview() {
    const s = $("#screen"), f = $("#preview"); if (!s || !s.clientWidth) return;
    const base = orient === "land" ? { w: 800, h: 360 } : { w: 360, h: 760 };
    const k = s.clientWidth / base.w;
    f.style.width = base.w + "px"; f.style.height = base.h + "px";
    f.style.transform = `scale(${k})`; s.style.height = `${base.h * k}px`;
  }
  $$("#orientSeg button").forEach((b) => b.onclick = () => {
    orient = b.dataset.v;
    $$("#orientSeg button").forEach((x) => x.classList.toggle("on", x === b));
    $(".phone").classList.toggle("portrait", orient === "port");
    fitPreview(); setTimeout(sendPreview, 250);
  });
  window.addEventListener("resize", fitPreview);
  if (window.ResizeObserver && $("#screen")) new ResizeObserver(fitPreview).observe($("#screen"));

  // ---------- tabs ----------
  $$("#tabs button").forEach((b) => b.onclick = () => {
    $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b));
    $$(".tab").forEach((t) => t.classList.toggle("on", t.id === "tab-" + b.dataset.tab));
    if (b.dataset.tab === "connect") loadPairing();
    if (b.dataset.tab === "actions") renderActions();
  });

  // ---------- appearance ----------
  function applyThemeToUi() {
    // The control panel always keeps Dockly's own colours (blue to violet). The accent you pick here is for the PHONE,
    // so it is only used in the live preview, never to colour this page's buttons.
    $("#accent").value = cfg.theme.accent;
    $$("#accentSwatches .sw").forEach((s) => s.classList.toggle("on", s.dataset.c.toLowerCase() === cfg.theme.accent.toLowerCase()));
    $$("#bgSwatches .sw").forEach((s) => s.classList.toggle("on", s.dataset.c.toLowerCase() === cfg.theme.background.toLowerCase()));
    $$("#cardSeg button").forEach((b) => b.classList.toggle("on", b.dataset.v === cfg.theme.card));
    $$("#densitySeg button").forEach((b) => b.classList.toggle("on", b.dataset.v === cfg.theme.density));
    $("#radius").value = cfg.theme.radius; $("#radiusVal").textContent = cfg.theme.radius + "px";
    const tr = cfg.theme.transparency ?? 50; $("#trans").value = tr; $("#transVal").textContent = tr + "%";
    loadClaude(); $("#dimSel").value = String(cfg.ui.dim_after_min); $("#islandOn").checked = cfg.ui.island !== false; $("#singlePlayer").checked = cfg.ui.single_player !== false; $("#ecoOn").checked = !!cfg.ui.eco; $("#labelsOn").checked = cfg.ui.labels !== false; $("#hapticsOn").checked = cfg.ui.haptics !== false; $("#soundOn").checked = cfg.ui.sound !== false;
  }
  $$("#cardSeg button").forEach((b) => b.onclick = () => { cfg.theme.card = b.dataset.v; applyThemeToUi(); changed(); });
  $$("#densitySeg button").forEach((b) => b.onclick = () => { cfg.theme.density = b.dataset.v; applyThemeToUi(); changed(); });
  $("#trans").oninput = (e) => { cfg.theme.transparency = +e.target.value; $("#transVal").textContent = e.target.value + "%"; changed(); };
  $("#radius").oninput = (e) => { cfg.theme.radius = +e.target.value; $("#radiusVal").textContent = e.target.value + "px"; changed(); };
  $("#dimSel").onchange = (e) => { cfg.ui.dim_after_min = +e.target.value; changed(); };
  $("#islandOn").onchange = (e) => { cfg.ui.island = e.target.checked; changed(); };
  $("#singlePlayer").onchange = (e) => { cfg.ui.single_player = e.target.checked; changed(); };
  $("#ecoOn").onchange = (e) => { cfg.ui.eco = e.target.checked; changed(); };

  // ---------- Claude Code on the phone (both switches are on by default) ----------
  async function refreshHook() {
    try {
      const h = await (await fetch("/api/claude/hook")).json();
      $("#ccHookState").textContent = !h.cli ? " The claude command was not found on this PC." : h.installed ? " Hook installed in Claude Code." : " Switching this on adds one hook to Claude Code.";
      $("#ccHookRemove").hidden = !h.installed;
      return h;
    } catch { return {}; }
  }
  function loadClaude() {
    const c = cfg.claude || (cfg.claude = { approve: true, launch: true, approve_timeout: 60 });
    $("#ccApprove").checked = !!c.approve; $("#ccLaunch").checked = !!c.launch; $("#ccWait").value = String(c.approve_timeout || 60);
    refreshHook();
  }
  $("#ccApprove").onchange = async (e) => {
    const on = e.target.checked;
    if (on) {
      const h = await refreshHook();
      if (!h.cli) { e.target.checked = false; return toast("Claude Code (the claude command) was not found on this PC", true); }
      if (!h.installed) {
        if (!confirm("Dockly will add ONE entry (a PermissionRequest hook) to your Claude Code settings file, ~/.claude/settings.json, so Claude can ask your phone. A backup is saved next to it, and you can remove it here any time.\n\nContinue?")) { e.target.checked = false; return; }
        const r = await fetch("/api/claude/hook", { method: "POST" });
        if (!r.ok) { e.target.checked = false; let m = ""; try { m = (await r.json()).detail; } catch {} return toast(m || "Could not edit the Claude Code settings", true); }
        refreshHook();
      }
    }
    cfg.claude.approve = on; changed(); toast(on ? "Click Save to turn approvals on" : "Click Save to turn approvals off");
  };
  $("#ccLaunch").onchange = (e) => { cfg.claude.launch = e.target.checked; changed(); };
  $("#ccWait").onchange = (e) => { cfg.claude.approve_timeout = Number(e.target.value); changed(); };
  $("#ccHookRemove").onclick = async () => {
    if (!confirm("Remove Dockly's hook from your Claude Code settings? Phone approvals will stop working.")) return;
    await fetch("/api/claude/hook", { method: "DELETE" }); cfg.claude.approve = false; $("#ccApprove").checked = false; changed(); refreshHook(); toast("Removed. Click Save.");
  };
  $("#labelsOn").onchange = (e) => { cfg.ui.labels = e.target.checked; changed(); };
  $("#hapticsOn").onchange = (e) => { cfg.ui.haptics = e.target.checked; changed(); };
  $("#soundOn").onchange = (e) => { cfg.ui.sound = e.target.checked; changed(); };
  function renderSwatches() {
    $("#accentSwatches").innerHTML = ACCENTS.map((c) => `<button class="sw" data-c="${c}" style="background:${c}" title="${c}"></button>`).join("");
    $("#bgSwatches").innerHTML = BACKGROUNDS.map((c) => `<button class="sw" data-c="${c}" style="background:${c}" title="${c}"></button>`).join("");
    $$("#accentSwatches .sw").forEach((s) => s.onclick = () => { cfg.theme.accent = s.dataset.c; applyThemeToUi(); changed(); });
    $$("#bgSwatches .sw").forEach((s) => s.onclick = () => { cfg.theme.background = s.dataset.c; applyThemeToUi(); changed(); });
  }
  $("#accent").oninput = (e) => { cfg.theme.accent = e.target.value; applyThemeToUi(); changed(); };

  // ---------- palette ----------
  const PAL_GROUPS = [
    ["Time & weather", ["clock", "worldclock", "weather", "calendar", "timer"]],
    ["PC status", ["sysmon", "cpu", "ram", "gpu", "net", "disk", "processes", "battery"]],
    ["Music", ["mediacontrol", "nowplaying"]],
    ["Work", ["claude", "github", "reminder", "notes"]],
    ["Buttons", ["button"]],
  ];
  function renderPalette() {
    const q = (($("#palSearch") || {}).value || "").trim().toLowerCase();
    const used = new Set(PAL_GROUPS.flatMap((g) => g[1]));
    const groups = PAL_GROUPS.map(([name, keys]) => [name, keys.filter((k) => W[k])]);
    const other = Object.keys(W).filter((k) => !used.has(k));
    const cats = {};   // cards that bring their own category (widgets-more.js): one palette group per category
    for (const k of other) (cats[W[k].cat || "More"] ||= []).push(k);
    for (const c of Object.keys(cats)) groups.push([c, cats[c]]);
    const row = (k) => {
      const v = W[k], title = v.title.replace(/ \(.*\)/, ""), sz = v.size ? `${v.size.w}×${v.size.h}` : "";
      return `<button class="pal" data-type="${esc(k)}" title="${esc(v.title)}"><i>${esc(v.icon || "▫️")}</i><span>${esc(title)}</span><small>${sz}</small></button>`;
    };
    let html = "";
    for (const [name, keys] of groups) {
      const shown = keys.filter((k) => !q || (W[k].title + " " + k).toLowerCase().includes(q));
      if (shown.length) html += `<h5>${esc(name)}</h5>` + shown.map(row).join("");
    }
    $("#palette").innerHTML = html || `<p class="muted small" style="margin:8px 2px">No card matches "${esc(q)}".</p>`;
    $$("#palette .pal").forEach((b) => b.onclick = () => addWidget(b.dataset.type));
  }
  if ($("#palSearch")) $("#palSearch").oninput = renderPalette;
  const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  function findSpot(w, h) {
    const { cols, rows } = cfg.grid;
    for (let y = 0; y + h <= rows; y++) for (let x = 0; x + w <= cols; x++)
      if (!curPage().widgets.some((o) => overlaps({ x, y, w, h }, o))) return { x, y };
    return { x: 0, y: 0 };
  }
  function addWidget(type) {
    const def = W[type], size = def.size || { w: 3, h: 2 };
    const w = clamp(size.w, 1, cfg.grid.cols), h = clamp(size.h, 1, cfg.grid.rows);
    const opts = { ...(def.defaults || {}) };
    if (type === "button") opts.action = Object.keys(cfg.actions)[0] || "";
    const wd = { id: uid("w"), type, ...findSpot(w, h), w, h, opts };
    curPage().widgets.push(wd); selected = wd.id; renderEditor(); renderProps(); changed();
  }

  // ---------- pages ----------
  function renderPages() {
    $("#pageChips").innerHTML = cfg.pages.map((p, i) => `<button class="chip ${i === page ? "on" : ""}" data-i="${i}">${esc(p.name)}</button>`).join("");
    $$("#pageChips .chip").forEach((c) => c.onclick = () => { page = +c.dataset.i; selected = null; renderPages(); renderEditor(); renderProps(); sendPreview(); });
  }
  $("#addPage").onclick = () => {
    const name = prompt("Page name?", `Page ${cfg.pages.length + 1}`); if (!name) return;
    if (cfg.pages.length >= 20) return toast("Max 20 pages", true);
    cfg.pages.push({ name: name.slice(0, 40), widgets: [] }); page = cfg.pages.length - 1; selected = null;
    renderPages(); renderEditor(); renderProps(); changed();
  };
  $("#renamePage").onclick = () => {
    const name = prompt("Rename page", curPage().name); if (!name) return;
    curPage().name = name.slice(0, 40); renderPages(); changed();
  };
  $("#delPage").onclick = () => {
    if (cfg.pages.length < 2) return toast("Need at least one page", true);
    if (!confirm(`Delete page "${curPage().name}"?`)) return;
    cfg.pages.splice(page, 1); page = 0; selected = null; renderPages(); renderEditor(); renderProps(); changed();
  };

  // ---------- canvas ----------
  function renderEditor() {
    const ed = $("#editor"), { cols, rows } = cfg.grid;
    ed.style.backgroundSize = `${100 / cols}% ${100 / rows}%`;
    ed.innerHTML = "";
    if (!curPage().widgets.length) {
      ed.innerHTML = `<div class="empty-canvas"><div class="big">🧩</div><b>This page is empty</b>
        <span>Click a widget in the palette, or start from a ready-made template.</span>
        <button id="emptyTpl" class="primary">✨ Browse templates</button></div>`;
      $("#emptyTpl").onclick = () => $("#openTemplates").click();
    }
    for (const w of curPage().widgets) {
      const def = W[w.type] || {};
      const el = document.createElement("div");
      el.className = "w" + (selected === w.id ? " sel" : "");
      el.dataset.id = w.id;
      el.style.left = `${(w.x / cols) * 100}%`; el.style.top = `${(w.y / rows) * 100}%`;
      el.style.width = `${(w.w / cols) * 100}%`; el.style.height = `${(w.h / rows) * 100}%`;
      const a = w.type === "button" ? shown(cfg.actions[w.opts.action]) : null;
      const ico = a ? a.icon || "▶" : def.icon || "❓";
      const title = a ? a.label || "button" : (def.title || w.type).replace(/ \(.*\)/, "");
      const icoHtml = a ? `<div class="ico tile">${window.DOCKLY_ICON(ico)}</div>` : `<div class="ico">${esc(ico)}</div>`;
      el.innerHTML = `<div class="in">${icoHtml}<div class="t">${esc(title)}</div><div class="s">${esc(w.w)}×${esc(w.h)}</div></div><div class="rz"></div>`;
      el.addEventListener("pointerdown", (e) => startDrag(e, w, e.target.classList.contains("rz")));
      ed.appendChild(el);
    }
  }

  function startDrag(e, w, resizing) {
    if (e.button !== 0) return;
    e.preventDefault();
    selected = w.id;
    const ed = $("#editor").getBoundingClientRect();
    const cw = ed.width / cfg.grid.cols, ch = ed.height / cfg.grid.rows;
    const start = { x: e.clientX, y: e.clientY, wx: w.x, wy: w.y, ww: w.w, wh: w.h };
    let moved = false;
    renderEditor(); renderProps();
    const mark = () => { const el = $(`.w[data-id="${w.id}"]`); if (el) el.classList.add("drag"); };
    const move = (ev) => {
      const dx = Math.round((ev.clientX - start.x) / cw), dy = Math.round((ev.clientY - start.y) / ch);
      if (resizing) {
        w.w = clamp(start.ww + dx, 1, cfg.grid.cols - w.x); w.h = clamp(start.wh + dy, 1, cfg.grid.rows - w.y);
      } else {
        w.x = clamp(start.wx + dx, 0, cfg.grid.cols - w.w); w.y = clamp(start.wy + dy, 0, cfg.grid.rows - w.h);
      }
      if (dx || dy) moved = true;
      renderEditor(); mark(); if (moved) changed();
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      renderEditor(); renderProps(); if (moved) changed();
    };
    mark();
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  }

  document.addEventListener("keydown", (e) => {
    if (!cfg || !selected || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || !$("#tab-layout").classList.contains("on")) return;
    const w = widgetOf(selected); if (!w) return;
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (step) {
      e.preventDefault();
      if (e.shiftKey) { w.w = clamp(w.w + step[0], 1, cfg.grid.cols - w.x); w.h = clamp(w.h + step[1], 1, cfg.grid.rows - w.y); }
      else { w.x = clamp(w.x + step[0], 0, cfg.grid.cols - w.w); w.y = clamp(w.y + step[1], 0, cfg.grid.rows - w.h); }
      renderEditor(); renderProps(); changed();
    } else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); deleteSelected(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d") { e.preventDefault(); duplicateSelected(); }
  });
  function deleteSelected() {
    curPage().widgets = curPage().widgets.filter((x) => x.id !== selected); selected = null;
    renderEditor(); renderProps(); changed();
  }
  function duplicateSelected() {
    const w = widgetOf(selected); if (!w) return;
    const copy = JSON.parse(JSON.stringify(w)); copy.id = uid("w");
    Object.assign(copy, findSpot(w.w, w.h)); curPage().widgets.push(copy); selected = copy.id;
    renderEditor(); renderProps(); changed();
  }

  // ---------- inspector ----------
  function fieldHtml(f, w, def) {
    const val = w.opts[f.key] ?? (def.defaults || {})[f.key] ?? "";
    if (f.type === "lines") return `<label>${esc(f.label)}<textarea data-opt="${f.key}" data-lines rows="5" placeholder="One item per line">${esc((Array.isArray(val) ? val : String(val).split("\n").filter(Boolean)).join("\n"))}</textarea></label>`;
    if (f.type === "select") return `<label>${esc(f.label)}<select data-opt="${f.key}">${(f.options || []).map(([v, n]) => `<option value="${esc(v)}" ${String(val) === String(v) ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>`;
    if (f.type === "bool") return `<label class="check"><input type="checkbox" data-opt="${f.key}" ${val ? "checked" : ""}/> ${esc(f.label)}</label>`;
    if (f.type === "city") return `<label>${esc(f.label)}<div class="city-row"><input data-opt="${f.key}" value="${esc(val)}" placeholder="Type a city…"/><button data-find>Find</button></div></label>
      <div class="city-hint">lat ${esc(w.opts.lat ?? "–")} · lon ${esc(w.opts.lon ?? "–")}</div>`;
    return `<label>${esc(f.label)}<input data-opt="${f.key}" type="${f.type === "number" ? "number" : "text"}" value="${esc(val)}"
      ${f.min != null ? `min="${f.min}"` : ""} ${f.max != null ? `max="${f.max}"` : ""} placeholder="${esc(f.placeholder || "")}"/></label>`;
  }

  function renderProps() {
    const box = $("#props"), w = widgetOf(selected);
    if (!w) { box.innerHTML = `<p class="empty">Click a widget on the canvas to edit it, or add one from the palette.</p>`; return; }
    const def = W[w.type] || {};
    const actionOpts = Object.entries(cfg.actions).map(([id, a]) =>
      `<option value="${esc(id)}" ${w.opts.action === id ? "selected" : ""}>${a.kind === "browser" ? "🧭" : esc(a.icon || "")} ${esc(shown(a).label)}</option>`).join("");
    box.innerHTML = `
      <div class="ptitle"><span>${esc(def.icon || "")}</span> ${esc((def.title || w.type))}</div>
      <div class="grid4">
        ${["x", "y", "w", "h"].map((k) => `<label>${k.toUpperCase()}<input type="number" data-geo="${k}" value="${esc(w[k])}" /></label>`).join("")}
      </div>
      ${w.type === "button" ? `<label>Action<select id="pAction">${actionOpts}</select></label>
        <label class="check"><input type="checkbox" id="pLabel" ${w.opts.label === false ? "" : "checked"} /> Show label under the icon</label>
        <div class="city-hint">Tip: edit what the action does in the Control Deck tab.</div>` : ""}
      ${(def.fields || []).map((f) => fieldHtml(f, w, def)).join("")}
      <div class="row"><button id="pDup">Duplicate</button><button id="pDel" class="danger">Delete</button></div>
      <details><summary>Advanced (JSON options)</summary>
        <textarea id="pOpts">${esc(JSON.stringify(w.opts, null, 2))}</textarea>
        <button id="pApply" style="margin-top:6px">Apply JSON</button></details>`;

    box.querySelectorAll("[data-geo]").forEach((inp) => inp.onchange = () => {
      const k = inp.dataset.geo, v = parseInt(inp.value, 10); if (Number.isNaN(v)) return renderProps();
      if (k === "x") w.x = clamp(v, 0, cfg.grid.cols - w.w); if (k === "y") w.y = clamp(v, 0, cfg.grid.rows - w.h);
      if (k === "w") w.w = clamp(v, 1, cfg.grid.cols - w.x); if (k === "h") w.h = clamp(v, 1, cfg.grid.rows - w.y);
      renderEditor(); renderProps(); changed();
    });
    box.querySelectorAll("[data-opt]").forEach((inp) => inp.oninput = inp.onchange = () => {
      const k = inp.dataset.opt;
      if (inp.dataset.lines !== undefined) w.opts[k] = inp.value.split("\n").map((x) => x.trim()).filter(Boolean);
      else if (inp.type === "checkbox") w.opts[k] = inp.checked;
      else if (inp.type === "number") { const n = Number(inp.value); if (inp.value !== "" && !Number.isNaN(n)) w.opts[k] = n; else delete w.opts[k]; }
      else if (inp.value === "") delete w.opts[k]; else w.opts[k] = inp.value;
      $("#pOpts").value = JSON.stringify(w.opts, null, 2); changed();
    });
    const find = box.querySelector("[data-find]");
    if (find) find.onclick = async () => {
      const q = box.querySelector('[data-opt="city"]').value.trim(); if (!q) return;
      try {
        const r = await fetch(`/api/geocode?q=${encodeURIComponent(q)}`);   // the PC looks it up
        if (r.status === 404) return toast("City not found", true);
        if (!r.ok) throw new Error(r.status);
        const hit = await r.json();
        Object.assign(w.opts, { auto: false, city: hit.city, lat: hit.lat, lon: hit.lon });
        renderProps(); changed(); toast(`${hit.city}${hit.country ? ", " + hit.country : ""} ✓`);
      } catch { toast("Lookup failed (offline?)", true); }
    };
    const pa = $("#pAction");
    if (pa) pa.onchange = () => { w.opts.action = pa.value; renderEditor(); renderProps(); changed(); };
    const pl = $("#pLabel");
    if (pl) pl.onchange = () => { if (pl.checked) delete w.opts.label; else w.opts.label = false; $("#pOpts").value = JSON.stringify(w.opts, null, 2); changed(); };
    $("#pDup").onclick = duplicateSelected;
    $("#pDel").onclick = deleteSelected;
    $("#pApply").onclick = () => {
      try {
        const o = JSON.parse($("#pOpts").value || "{}");
        if (typeof o !== "object" || Array.isArray(o) || o === null) throw 0;
        w.opts = o; renderEditor(); renderProps(); changed(); toast("Options applied");
      } catch { toast("Invalid JSON", true); }
    };
  }

  // ---------- templates ----------
  const tplPage = {};   // which page of each template is shown in its preview
  function miniHtml(pre, pi) {
    const { cols, rows } = cfg.grid;
    return (pre.pages[pi] || pre.pages[0]).widgets.map((w) => {
      const a = w.type === "button" ? shown(pre.actions[w.opts.action]) : null;
      const icon = a ? a.icon : (W[w.type] || {}).icon || "";
      const big = !a && w.w * w.h >= 6;     // a large card gets its name written on it
      const inner = a ? window.DOCKLY_ICON(icon) : (big ? `<span class="mi">${esc(icon)}</span><em>${esc(((W[w.type] || {}).title || w.type).replace(/ \(.*\)/, ""))}</em>` : esc(icon));
      return `<b style="--h:${w.type === "button" ? hueOf(w.opts.action) : hueOf(w.type)};left:${(w.x / cols) * 100}%;top:${(w.y / rows) * 100}%;width:calc(${(w.w / cols) * 100}% - 3px);height:calc(${(w.h / rows) * 100}% - 3px);margin:1.5px">${inner}</b>`;
    }).join("");
  }
  // "What's inside": the cards (clock, weather...) and how many buttons, in plain words
  function insideChips(pre) {
    const names = [], seen = new Set(); let buttons = 0;
    for (const pg of pre.pages) for (const w of pg.widgets) {
      if (w.type === "button") { buttons++; continue; }
      if (seen.has(w.type)) continue; seen.add(w.type);
      names.push(((W[w.type] || {}).title || w.type).replace(/ \(.*\)/, ""));
    }
    return names.slice(0, 5).map((n) => `<i>${esc(n)}</i>`).join("") + (names.length > 5 ? `<i>+${names.length - 5} more</i>` : "") + (buttons ? `<i class="btnchip">${buttons} buttons</i>` : "");
  }
  function renderTemplates() {
    $("#tplGrid").innerHTML = PRESETS.map((p) => {
      const pi = Math.min(tplPage[p.key] || 0, p.pages.length - 1), n = p.pages.length;
      return `
      <div class="tpl" style="--h:${p.hue}" data-key="${p.key}">
        <div class="mini">${miniHtml(p, pi)}</div>
        <div class="tpl-dots">${n > 1 ? p.pages.map((pg, i) => `<button data-page="${i}" class="${i === pi ? "on" : ""}" title="${esc(pg.name)}">${esc(pg.name)}</button>`).join("") : `<span class="muted small">1 page</span>`}</div>
        <h3>${esc(p.icon)} ${esc(p.name)} ${p._mine ? '<span class="tpl-mine" title="Saved from your own edits">✎ your version</span>' : ""}</h3>
        <p>${esc(p.desc)}</p>
        <div class="tpl-in">${insideChips(p)}</div>
        <div class="row"><button data-add="${p.key}" class="primary" title="Keeps your current pages and adds this one">＋ Add to my pages</button><button data-replace="${p.key}" title="Replaces ALL your pages and buttons with this template">Replace all</button></div>
        ${p._mine ? `<button class="tpl-reset ghost" data-reset="${p.key}">↺ Back to the original</button>` : ""}
      </div>`;
    }).join("");
    $$("#tplGrid [data-add]").forEach((b) => b.onclick = () => applyPreset(b.dataset.add, false));
    $$("#tplGrid [data-replace]").forEach((b) => b.onclick = () => applyPreset(b.dataset.replace, true));
    $$("#tplGrid .tpl-dots [data-page]").forEach((b) => b.onclick = () => { tplPage[b.closest(".tpl").dataset.key] = +b.dataset.page; renderTemplates(); });
    $$("#tplGrid [data-reset]").forEach((b) => b.onclick = () => resetTemplate(b.dataset.reset));
  }
  async function resetTemplate(key) {
    const orig = BUILTIN.find((p) => p.key === key), cur = PRESETS.find((p) => p.key === key);
    if (!orig || !cur || !confirm(`Go back to the original ${cur.name} template? Your saved edits to it are forgotten (your current pages stay as they are).`)) return;
    try {
      const mine = await (await fetch("/api/templates/user")).json(); delete mine[key];
      await fetch("/api/templates/user", { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(mine) });
    } catch {}
    Object.assign(cur, JSON.parse(JSON.stringify(orig)), { _mine: false });
    renderTemplates(); toast(`${cur.name} is back to the original`);
  }
  // ---------- your own template defaults ----------
  // Pages that came from a template (same page name) are remembered whenever you Save, and the Templates gallery then
  // gives you YOUR version of them. The built-in layouts are only the starting point.
  const BUILTIN = JSON.parse(JSON.stringify(PRESETS));
  async function loadUserTemplates() {
    try {
      const mine = await (await fetch("/api/templates/user")).json();
      for (const p of PRESETS) {
        const m = mine[p.key]; if (!m || !Array.isArray(m.pages)) continue;
        const byName = new Map(m.pages.map((pg) => [pg.name, pg]));
        p.pages = p.pages.map((pg) => (byName.has(pg.name) ? { name: pg.name, widgets: byName.get(pg.name).widgets } : pg));
        Object.assign(p.actions, m.actions || {});
        p._mine = true;
      }
    } catch {}
  }
  async function saveTemplateDefaults() {
    try {
      const mine = await (await fetch("/api/templates/user")).json();
      for (const b of BUILTIN) {
        const names = new Set(b.pages.map((pg) => pg.name));
        const pages = cfg.pages.filter((pg) => names.has(pg.name));
        if (!pages.length) continue;
        const actions = {};
        for (const pg of pages) for (const w of pg.widgets) if (w.type === "button" && cfg.actions[w.opts.action]) actions[w.opts.action] = cfg.actions[w.opts.action];
        mine[b.key] = { pages: pages.map((pg) => ({ name: pg.name, widgets: pg.widgets.map(({ id, ...w }) => w) })), actions };
      }
      await fetch("/api/templates/user", { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(mine) });
      await loadUserTemplates();
    } catch {}
  }
  function applyPreset(key, replace) {
    const pre = PRESETS.find((p) => p.key === key); if (!pre) return;
    if (replace && !confirm(`Replace all pages and actions with the "${pre.name}" template?`)) return;
    const pages = JSON.parse(JSON.stringify(pre.pages)).map((p) => ({ name: p.name, widgets: p.widgets.map((w) => ({ id: uid("w"), ...w })) }));
    const actions = JSON.parse(JSON.stringify(pre.actions));
    if (replace) { cfg.pages = pages; cfg.actions = actions; page = 0; }
    else {
      if (cfg.pages.length + pages.length > 20) return toast("Too many pages", true);
      const names = new Set(cfg.pages.map((p) => p.name));
      for (const p of pages) { let n = p.name, i = 2; while (names.has(n)) n = `${p.name} ${i++}`; p.name = n; names.add(n); }
      Object.assign(cfg.actions, actions); cfg.pages.push(...pages); page = cfg.pages.length - pages.length;
    }
    selected = null; $("#modal").hidden = true;
    renderPages(); renderEditor(); renderProps(); renderActions(); changed();
    toast(`${pre.name} ${replace ? "applied" : "added"} - remember to Save`);
  }
  $("#openTemplates").onclick = () => { renderTemplates(); $("#modal").hidden = false; };
  $("#closeModal").onclick = () => ($("#modal").hidden = true);
  $("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") $("#modal").hidden = true; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#modal").hidden = true; });

  // ---------- actions ----------
  function valueControl(a) {
    const k = KINDS[a.kind] || {};
    if (a.kind === "browser") {
      const have = BR.items.filter((b) => b.installed || b.key === a.value);
      return `<select data-f="value" title="Which browser this button opens"><option value="default" ${a.value === "default" ? "selected" : ""}>Default browser${BR.default ? " (" + esc(browserName(BR.default)) + ")" : ""}</option>${have.map((b) => `<option value="${esc(b.key)}" ${a.value === b.key ? "selected" : ""}>${esc(b.label)}</option>`).join("")}</select>`;
    }
    if (k.options) return `<select data-f="value">${k.options.map((o) => `<option ${a.value === o ? "selected" : ""}>${o}</option>`).join("")}</select>`;
    return `<input data-f="value" value="${esc(a.value || "")}" placeholder="${esc(k.ph || "")}" />`;
  }
  let actKind = "all";
  function pagesUsing(id) {
    return cfg.pages.filter((p) => p.widgets.some((w) => w.type === "button" && w.opts.action === id)).map((p) => p.name);
  }
  function renderActions() {
    const all = Object.entries(cfg.actions), q = (($("#actSearch") || {}).value || "").trim().toLowerCase();
    // kind chips with counts
    const kinds = {}; all.forEach(([, a]) => (kinds[a.kind] = (kinds[a.kind] || 0) + 1));
    $("#actKinds").innerHTML = [["all", "All", all.length], ...Object.keys(KINDS).filter((k) => kinds[k]).map((k) => [k, `${KINDS[k].icon} ${k}`, kinds[k]])]
      .map(([k, n, c]) => `<button class="kchip ${actKind === k ? "on" : ""}" data-k="${k}">${n} <small>${c}</small></button>`).join("");
    $$("#actKinds .kchip").forEach((b) => b.onclick = () => { actKind = b.dataset.k; renderActions(); });
    const list = all.filter(([id, a]) => (actKind === "all" || a.kind === actKind) && (!q || `${a.label} ${a.value} ${a.kind} ${id}`.toLowerCase().includes(q)));
    $("#actionList").innerHTML = list.map(([id, a]) => {
      const where = pagesUsing(id);
      return `
      <div class="act" data-id="${esc(id)}">
        <div class="act-top">
          <button class="a-iconbtn" data-icon title="${a.kind === "browser" ? "The browser's own logo" : "Change icon"}">${window.DOCKLY_ICON(shown(a).icon || "")}</button>
          <input class="act-name" data-f="label" value="${esc(a.label || "")}" placeholder="${a.kind === "browser" ? esc(shown(a).label) : "Button name"}" maxlength="40" />
          <div class="btns"><button class="test" data-test title="Run this button now on the PC (saved version)">▶ Test</button><button data-del class="danger" title="Delete this button">✕</button></div>
        </div>
        <div class="act-row">
          <select data-f="kind" title="What the button does">${Object.keys(KINDS).map((k) => `<option value="${k}" ${a.kind === k ? "selected" : ""}>${KINDS[k].icon} ${k}</option>`).join("")}</select>
          ${valueControl(a)}
        </div>
        <div class="a-id" title="id: ${esc(id)}">${where.length ? "On: " + where.map(esc).join(", ") : "Not on any page yet"}</div>
      </div>`;
    }).join("") || `<p class="muted" style="padding:14px 2px">${all.length ? "No button matches your search." : "No buttons yet. Press <b>New button</b> or pick a template in the Layout tab."}</p>`;
    $$("#actionList .act").forEach((row) => {
      const id = row.dataset.id;
      row.querySelectorAll("[data-f]").forEach((inp) => inp.oninput = inp.onchange = () => {
        const f = inp.dataset.f; cfg.actions[id][f] = inp.value;
        if (f === "kind") { const k = KINDS[inp.value]; cfg.actions[id].value = inp.value === "browser" ? "default" : k.options ? k.options[0] : ""; renderActions(); }
        renderEditor(); changed();
      });
      row.querySelector("[data-icon]").onclick = () => (cfg.actions[id].kind === "browser" ? toast("A Browser button wears its browser's own logo") : openIconPicker(id));
      row.querySelector("[data-test]").onclick = () => testAction(id);
      row.querySelector("[data-del]").onclick = () => {
        const used = cfg.pages.some((p) => p.widgets.some((w) => w.type === "button" && w.opts.action === id));
        if (used && !confirm("A button uses this action. Delete anyway?")) return;
        delete cfg.actions[id]; renderActions(); renderEditor(); renderProps(); changed();
      };
    });
  }
  // ---------- icon picker ----------
  let pickFor = null;
  function openIconPicker(id) {
    pickFor = id;
    const groups = {};
    for (const i of window.DOCKLY_ICON_LIST) (groups[i.group] ||= []).push(i);
    $("#iconGrid").innerHTML = Object.entries(groups).map(([g, items]) =>
      `<h5>${esc(g)}</h5>` + items.map((i) => `<button class="ic-item" data-key="${esc(i.key)}" title="${esc(i.label)}">${window.DOCKLY_ICON(i.key)}<span>${esc(i.label)}</span></button>`).join("")).join("");
    $$("#iconGrid .ic-item").forEach((b) => b.onclick = () => setIcon(b.dataset.key));
    $("#iconEmoji").value = ""; $("#iconModal").hidden = false;
  }
  function setIcon(value) {
    if (!pickFor || !cfg.actions[pickFor]) return;
    cfg.actions[pickFor].icon = value; $("#iconModal").hidden = true;
    renderActions(); renderEditor(); changed();
  }
  $("#iconEmojiUse").onclick = () => { const v = $("#iconEmoji").value.trim(); if (v) setIcon(v); };
  $("#closeIcons").onclick = () => ($("#iconModal").hidden = true);
  $("#iconModal").addEventListener("click", (e) => { if (e.target.id === "iconModal") $("#iconModal").hidden = true; });

  $("#addAction").onclick = () => {
    if (Object.keys(cfg.actions).length >= 100) return toast("Max 100 actions", true);
    const id = uid("a"); cfg.actions[id] = { label: "New action", icon: "⭐", kind: "url", value: "https://" };
    renderActions(); changed();
    document.querySelector(`.act[data-id="${id}"] [data-f="label"]`).select();
  };
  async function testAction(id) {
    if (JSON.stringify(cfg) !== savedJson) return toast("Save first, then test", true);
    try {
      const r = await fetch(`/api/action/${encodeURIComponent(id)}`, { method: "POST", headers: { "x-dockly-token": token } });
      if (r.ok) toast("Ran ✓"); else toast("Failed: " + ((await r.json()).detail || r.status), true);
    } catch { toast("Request failed", true); }
  }

  // ---------- connect tab: one-time pairing code + paired devices ----------
  let codeTimer = null, codeExpires = 0, lastDeviceCount = -1, qrVia = "wifi", qrViaChosen = false, lastCode = "", tsInfo = null;
  function showQr() { if (lastCode) $("#qr").src = "/api/pair/qr.svg?code=" + encodeURIComponent(lastCode) + "&via=" + qrVia + "&t=" + Date.now(); }
  function showTailscale(c) {
    const t = tsInfo || {}, ok = t.connected && cfg.lan_enabled && c && c.tailscale_url;
    $("#tsRows").style.display = ok ? "" : "none";
    $("#tsHelp").style.display = ok ? "none" : "";
    $("#tsState").textContent = !t.installed ? "· not found on this PC" : !t.connected ? "· installed, but not connected: open Tailscale and sign in" : !cfg.lan_enabled ? "· connected, but Wi-Fi access is off (switch it on above)" : `· connected · ${t.ip}${t.name ? " · " + t.name : ""}`;
    $("#tsState").style.color = ok ? "#3ddc97" : "";
    $("#tsBadge").hidden = !ok;
    if (ok) {
      $("#tsUrl").value = c.tailscale_url;
      // Tailscale traffic is encrypted end to end, plain Wi-Fi is not: make it the QR's default unless you picked one
      if (!qrViaChosen && qrVia !== "tailscale") { qrVia = "tailscale"; $$("#qrVia button").forEach((b) => b.classList.toggle("on", b.dataset.via === "tailscale")); }
    }
    else if (qrVia === "tailscale") { qrVia = "wifi"; $$("#qrVia button").forEach((b) => b.classList.toggle("on", b.dataset.via === "wifi")); }
  }
  async function newCode() {
    clearInterval(codeTimer);
    try {
      const c = await (await fetch("/api/pair/new", { method: "POST" })).json();
      $("#pairCode").textContent = c.display; $("#pairCode").classList.remove("stale");
      lastCode = c.code; showTailscale(c); showQr();
      $("#usbUrl").value = c.usb_url;
      $("#wifiUrl").value = c.wifi_url || "Switch on Allow phone over Wi-Fi above, then restart Dockly";
      $("#nameUrl").value = c.name_url || "";
      $("#nameRow").style.display = c.name_url ? "" : "none";
      $("#lanWarn").hidden = !c.wifi_url;
      codeExpires = Date.now() + c.expires_in * 1000;
      const tick = () => {
        const left = Math.max(0, Math.round((codeExpires - Date.now()) / 1000));
        $("#pairTimer").textContent = left ? `valid for ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")} · works once` : "expired";
        if (!left) { $("#pairCode").classList.add("stale"); clearInterval(codeTimer); }
      };
      tick(); codeTimer = setInterval(tick, 1000);
    } catch { $("#pairTimer").textContent = "could not create a code"; }
  }
  const ago = (t) => { if (!t) return ""; const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
  async function loadAgentInfo() {
    try {
      const s = await (await fetch("/api/status")).json(), up = Math.max(0, Date.now() / 1000 - s.started);
      const t = up >= 86400 ? Math.floor(up / 86400) + " d " + Math.floor((up % 86400) / 3600) + " h" : up >= 3600 ? Math.floor(up / 3600) + " h " + Math.round((up % 3600) / 60) + " min" : Math.max(1, Math.round(up / 60)) + " min";
      const hints = (s.media_support && s.media_support.hints) || [], note = $("#setupNote");
      note.hidden = !hints.length;
      note.replaceChildren(...(hints.length ? [Object.assign(document.createElement("b"), { textContent: "To get every feature on this PC:" })] : []),
        ...hints.map((h) => Object.assign(document.createElement("div"), { textContent: "• " + h })));
      $("#agentInfo").textContent = `Dockly agent running for ${t}` + (s.supervised ? ` · kept alive automatically${s.restarts ? ` · restarted ${s.restarts}x (last: ${s.last_exit || "?"})` : ""}` : " · started without the watchdog (use dockly start to keep it alive)");
    } catch {}
  }
  async function loadActivity() {
    try {
      const list = await (await fetch("/api/actionlog")).json();
      const when = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      $("#actLog").innerHTML = list.slice(0, 15).map((e) => `<div class="act-row ${e.result === "ok" ? "" : "bad"}"><span>${when(e.t)}</span><b>${esc(e.device)}</b><span>${esc(e.label)}</span><em>${e.result === "ok" ? "" : esc(e.result)}</em></div>`).join("") || `<p class="muted small">Nothing yet. Buttons you press on a phone show up here.</p>`;
    } catch {}
  }
  async function loadDevices() {
    try {
      const list = await (await fetch("/api/devices")).json();
      $("#deviceList").innerHTML = list.map((d) => `<div class="dev ${d.online ? "online" : ""}"><i></i>
        <div class="nm"><b>${esc(d.name)}</b><small>${d.online ? "connected now" + (d.since ? " (" + ago(d.since).replace(" ago", "") + ")" : "") : d.last_seen ? "last seen " + ago(d.last_seen) : "not used yet"}${d.ip ? " · " + esc(d.ip) : ""}</small></div>
        ${d.id === "legacy" ? "" : `<select data-role="${esc(d.id)}" title="What this phone may do"><option value="full"${d.role === "full" ? " selected" : ""}>Full control</option><option value="buttons"${d.role === "buttons" ? " selected" : ""}>Buttons only (no commands)</option><option value="view"${d.role === "view" ? " selected" : ""}>View only</option></select>
        <select data-exp="${esc(d.id)}" title="Forget this phone after this many days without use"><option value="0"${!d.expire_days ? " selected" : ""}>Never forget</option><option value="7"${d.expire_days === 7 ? " selected" : ""}>Forget after 7 days</option><option value="30"${d.expire_days === 30 ? " selected" : ""}>Forget after 30 days</option><option value="90"${d.expire_days === 90 ? " selected" : ""}>Forget after 90 days</option></select>`}
        <button data-rm="${esc(d.id)}" class="danger" style="margin:0">Remove</button></div>`).join("") || `<p class="muted">No phone paired yet. Scan the QR or type the code.</p>`;
      $$("#deviceList [data-role], #deviceList [data-exp]").forEach((sel) => sel.onchange = async () => {
        const id = sel.dataset.role || sel.dataset.exp, row = sel.closest(".dev");
        const role = row.querySelector("[data-role]").value, expire_days = +row.querySelector("[data-exp]").value;
        const r = await fetch("/api/devices/" + encodeURIComponent(id), { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ role, expire_days }) });
        toast(r.ok ? "Saved" : "Could not save", !r.ok);
      });
      loadActivity(); loadAgentInfo();
      $$("#deviceList [data-rm]").forEach((b) => b.onclick = async () => {
        if (!confirm("Remove this phone? It will have to pair again.")) return;
        await fetch("/api/devices/" + encodeURIComponent(b.dataset.rm), { method: "DELETE" }); loadDevices(); toast("Phone removed");
      });
      // a new phone paired: the code that was just spent is dead, so show a fresh one
      if (lastDeviceCount >= 0 && list.length > lastDeviceCount) { toast("📱 Phone paired!"); newCode(); }
      lastDeviceCount = list.length;
    } catch {}
  }
  async function loadPairing() {
    const p = await (await fetch("/api/pair")).json();
    token = p.admin_token;            // only for this editor (preview / Test buttons)
    tsInfo = p.tailscale;
    $("#lan").checked = cfg.lan_enabled;
    updateLanNote();
    await loadDevices(); newCode();
    return p;
  }
  setInterval(() => { if ($("#tab-connect").classList.contains("on")) loadDevices(); }, 4000);
  $("#newCode").onclick = newCode;
  $$("#qrVia button").forEach((b) => b.onclick = () => { qrVia = b.dataset.via; qrViaChosen = true; $$("#qrVia button").forEach((x) => x.classList.toggle("on", x === b)); showQr(); });
  // What this running agent actually listens on (a Wi-Fi switch only takes effect after a restart).
  let running = { lan: false, port: 0 };
  async function updateLanNote() {
    try { const st = await (await fetch("/api/status")).json(); running = { lan: st.running_lan, port: st.running_port }; } catch {}
    const note = $("#lanNote");
    if (cfg.lan_enabled !== running.lan) {
      note.hidden = false;
      note.innerHTML = `Wi-Fi is switched <b>${cfg.lan_enabled ? "on" : "off"}</b>, but Dockly is still running with it <b>${running.lan ? "on" : "off"}</b>. <br><button id="restartBtn" class="primary">Save &amp; restart Dockly</button>`;
      $("#restartBtn").onclick = restartAgent;
    } else if (!running.lan) {
      note.hidden = false;
      note.innerHTML = `Wi-Fi is <b>off</b>, so a phone can only connect over USB. To use your home Wi-Fi, switch <b>Allow phone over Wi-Fi</b> on. Dockly restarts in a few seconds and the QR code then works.`;
    } else note.hidden = true;
  }
  async function restartAgent() {
    const btn = $("#restartBtn"); btn.disabled = true; btn.textContent = "Restarting...";
    if (JSON.stringify(cfg) !== savedJson) { await $("#save").onclick(); if (JSON.stringify(cfg) !== savedJson) { btn.disabled = false; btn.textContent = "Save & restart Dockly"; return; } }
    const before = (await (await fetch("/api/status")).json()).started;
    await fetch("/api/restart", { method: "POST" });
    for (let i = 0; i < 60; i++) {   // wait for the new copy (it has a new start time)
      await new Promise((r) => setTimeout(r, 700));
      try { const st = await (await fetch("/api/status", { cache: "no-store" })).json(); if (st.started !== before) { location.reload(); return; } } catch {}
    }
    toast("Dockly did not come back. Start it again with dockly.bat", true);
  }
  $("#lan").onchange = (e) => { cfg.lan_enabled = e.target.checked; changed(); updateLanNote(); };
  $("#rotate").onclick = async () => {
    if (!confirm("Sign out ALL phones? Each one will have to pair again with a new code.")) return;
    await fetch("/api/token/rotate", { method: "POST" }); lastDeviceCount = -1; await loadPairing(); loadPreview(); toast("All phones signed out");
  };
  $$("[data-copy]").forEach((b) => b.onclick = async () => {
    const inp = $("#" + b.dataset.copy);
    try { await navigator.clipboard.writeText(inp.value); } catch { inp.select(); document.execCommand("copy"); }
    toast("Copied ✓");
  });

  // ---------- save ----------
  $("#save").onclick = async () => {
    try {   // the layout changed somewhere else since this page loaded: don't silently overwrite it
      const latest = await fetchCfg();
      if (latest._rev !== serverRev) {
        if (!confirm("The layout was changed somewhere else since you opened this page. Saving will overwrite those changes. Save anyway?")) return;
        cfg._rev = latest._rev;
      }
    } catch {}
    const r = await fetch("/api/settings", { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(cfg) });
    if (r.ok) {
      try { cfg._rev = serverRev = (await r.json()).rev; } catch {}
      savedJson = JSON.stringify(cfg); changed(); toast("Saved ✓");
      saveTemplateDefaults();
    } else { let msg = ""; try { msg = (await r.json()).detail; } catch {} toast("Save failed: " + (msg || r.status), true); }
  };
  document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); $("#save").click(); } });

  async function loadPreview() {
    const p = await (await fetch("/api/pair")).json();
    token = p.admin_token;
    $("#preview").src = "/panel/?token=" + encodeURIComponent(token) + "&t=" + Date.now() + (new URLSearchParams(location.search).get("demo") ? "&demo=1" : "");
  }

  // ---------- phone status chip + first-run onboarding ----------
  let lastCount = 0, statusReady = false;
  const ONB = "dockly-onboarded";
  const onboarded = () => { try { return localStorage.getItem(ONB) === "1"; } catch { return false; } };
  function hideOnboarding(remember) { $("#onboard").hidden = true; if (remember) try { localStorage.setItem(ONB, "1"); } catch {} }
  $("#obHide").onclick = () => hideOnboarding(true);
  $("#obConnect").onclick = () => $('#tabs [data-tab="connect"]').click();
  $("#obTemplates").onclick = () => $("#openTemplates").click();
  $("#phoneChip").onclick = () => $('#tabs [data-tab="connect"]').click();
  async function pollStatus() {
    try {
      const s = await (await fetch("/api/status", { cache: "no-store" })).json();
      const n = s.phones.length, chip = $("#phoneChip");
      chip.classList.toggle("on", n > 0);
      // say WHICH device: "iPhone (Safari) connected", or "2 phones" with the names in the tooltip
      chip.querySelector("span").textContent = n === 1 ? `${s.phones[0].name || "Phone"} connected` : n > 1 ? `${n} phones connected` : s.ever_connected ? "Phone disconnected" : "No phone yet";
      chip.title = n > 0 ? s.phones.map((p) => `${p.name || "Phone"} · ${p.ip} · connected ${ago(p.since)}`).join(String.fromCharCode(10)) : "Open Connect phone";
      if (n > 0 && lastCount === 0 && statusReady) toast("📱 Phone connected!");
      if (n > 0) hideOnboarding(true);
      else if (!statusReady && !s.ever_connected && !onboarded()) $("#onboard").hidden = false;
      lastCount = n; statusReady = true;
    } catch {}
  }
  setInterval(pollStatus, 3000);

  // Fetch the saved settings. Older config files don't have the newer appearance keys yet.
  async function fetchCfg() {
    const c = await (await fetch("/api/settings")).json();
    c.theme = { card: "glass", radius: 22, density: "cozy", ...c.theme };
    c.ui = { dim_after_min: 0, island: true, labels: true, haptics: true, sound: true, ...(c.ui || {}) };
    return c;
  }
  // A Settings tab left open goes stale when the layout changes elsewhere (another tab, a template applied by script),
  // and saving it would silently undo that. So: when you come back to this tab with no unsaved edits, load the latest.
  async function refreshIfStale() {
    if (!cfg || document.hidden || JSON.stringify(cfg) !== savedJson) return;   // never touch unsaved edits
    try {
      const fresh = await fetchCfg();
      if (fresh._rev === serverRev) return;
      cfg = fresh; savedJson = JSON.stringify(cfg); serverRev = cfg._rev;
      page = Math.min(page, cfg.pages.length - 1); selected = null;
      renderSwatches(); applyThemeToUi(); renderPages(); renderEditor(); renderProps(); renderActions(); changed();
      toast("Settings updated from the PC ✓");
    } catch {}
  }
  document.addEventListener("visibilitychange", refreshIfStale);
  window.addEventListener("focus", refreshIfStale);
  setInterval(refreshIfStale, 5000);

  (async function init() {
    cfg = await fetchCfg();
    savedJson = JSON.stringify(cfg); serverRev = cfg._rev;
    await Promise.all([loadUserTemplates(), loadBrowsers()]);
    renderSwatches(); applyThemeToUi(); renderPalette();
    renderPages(); renderEditor(); renderProps(); renderActions();
    snapshot(); pollStatus();
    // deep links (also used to take the documentation screenshots): ?tab=actions  ?templates=1  ?demo=1
    const qp = new URLSearchParams(location.search);
    if (qp.get("demo")) $("#onboard").hidden = true;
    if (qp.get("tab")) { const b = $(`#tabs [data-tab="${qp.get("tab")}"]`); if (b) b.click(); }
    if (qp.get("templates")) $("#openTemplates").click();
    await loadPreview();
  })();
})();
