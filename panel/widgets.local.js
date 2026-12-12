/* Dockly LOCAL widget — cckeys: a Stream-Deck-style page of Claude Code session keys.
 *
 * Phase 2 of the phone project. Lives in widgets.local.js on purpose: that file is git-ignored
 * and never shipped by upstream, so pulling new Dockly versions never touches this. It only READS
 * m.cc from the live stream and calls Dockly's own documented /api/claude/* endpoints.
 *
 * One big key per live session, colour-coded:
 *   needs  -> yellow   (Claude is waiting on you)
 *   working-> blue     (busy)
 *   done   -> green    (finished)
 *   error  -> red      (wired; the backend currently emits needs/working/done/idle, so red lights
 *                       up only if a session is ever marked errored — we never fake it)
 *   idle   -> dimmed
 * Tap a key  -> /api/claude/focus/{id}  (jump the PC to that session's window).
 * Action keys: Approve / Reject (answer the oldest pending permission request), Type (send a message into a
 * terminal session's prompt — phase 4) and New (start a session).
 */
(function () {
  const W = window.DOCKLY_WIDGETS;
  if (!W) return;
  const esc = window.DOCKLY_ESC || ((s) => String(s ?? ""));
  const PREVIEW = window.parent !== window;
  const auth = () => (window.DOCKLY_AUTH && window.DOCKLY_AUTH()) || {};
  const buzz = (p) => { try { if (navigator.vibrate) navigator.vibrate(p); } catch {} };
  const fmt = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? Math.round(n / 1e3) + "k" : String(n || 0));
  const modelName = (id) => {
    const m = /claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?/.exec(id || "");
    return m ? m[1][0].toUpperCase() + m[1].slice(1) + " " + m[2] + (m[3] ? "." + m[3] : "") : "";
  };
  const STATE = { needs: "Needs you", working: "Working", done: "Done", idle: "Idle", error: "Error" };

  async function post(url, body) {
    if (PREVIEW) return { ok: true, msg: "" };               // the Settings live-preview never touches the real PC
    try {
      const r = await fetch(url, {
        method: "POST",
        headers: { ...auth(), ...(body ? { "content-type": "application/json" } : {}) },
        body: body ? JSON.stringify(body) : undefined,
      });
      let msg = ""; try { const j = await r.json(); msg = j.detail || j.did || ""; } catch {}
      return { ok: r.ok, msg };
    } catch { return { ok: false, msg: "PC not reachable" }; }
  }

  // demo data for the Settings preview / ?demo=1
  const DEMO = () => ({
    approve: true, launch: true, hook: true, cli: true,
    folders: ["D:\\code\\dockly", "D:\\code\\api-server"], models: ["opus", "sonnet", "haiku"], modes: ["manual", "acceptEdits", "plan"],
    pending: [{ id: "p1", session: "a1", tool: "Bash", summary: "npm run migrate -- --env staging", cwd: "api-server", age: 12, always: true }],
    sessions: [
      { id: "a1", name: "api-server", kind: "terminal", state: "needs", model: "claude-opus-5-5", ctx: 142000, ctx_max: 200000, tokens: 3100000, age: 12, claude: "Want me to run the migration against staging?" },
      { id: "a2", name: "dockly", kind: "terminal", state: "working", model: "claude-sonnet-5-5", ctx: 311000, ctx_max: 1000000, tokens: 5400000, age: 3, claude: "Wiring the session-keys page…" },
      { id: "a3", name: "website", kind: "background", state: "done", model: "claude-haiku-5-5", ctx: 38000, ctx_max: 200000, tokens: 410000, age: 840, claude: "Done. All 14 tests pass." },
    ],
  });
  const data = (m) => (window.DOCKLY_DEMO ? DEMO() : (m && m.cc)) || null;

  // Claude writes Markdown; the key shows a one-line gist, so drop the markup (**bold**, `code`, # headings, [links](url), bullets)
  const plain = (t) => String(t)
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(\*\*|__|`|~~)(?=\S)([^\n]*?\S)\1/g, "$2")
    .replace(/(^|[^\w*])([*_])(?=\S)([^\n*_]*?\S)\2(?![\w*])/g, "$1$3")   // single * or _ only at word edges (keeps my_var and 2*3)
    .replace(/^\s{0,3}(#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s?)/gm, "")
    .replace(/\s+/g, " ").trim();

  W.cckeys = {
    title: "Claude session keys", icon: "🎛️", size: { w: 12, h: 6 }, portrait: { cols: 4, rows: 3 },   // upright phone: full width, top half
    defaults: { showaction: true, snippets: true, autosnap: true },
    fields: [
      { key: "showaction", label: "Show Approve / Reject / New keys", type: "bool" },
      { key: "snippets", label: "Show what Claude last said on each key", type: "bool" },
      { key: "autosnap", label: "Auto-switch to this page when Claude needs you", type: "bool" },
    ],
    mount(el, o) {
      el.classList.add("cck"); el._o = o || {};
      // teach the snap watcher which pager dot is this (the Claude) page
      setTimeout(() => { try {
        const dots = [...document.querySelectorAll('#pager .pg-dots span')];
        const i = dots.findIndex((d) => d.classList.contains('on'));
        if (i >= 0 && window.__ccSnap) window.__ccSnap.claudeIdx = i;
      } catch {} }, 60);
      el.innerHTML =
        `<div class="cck-head"><span class="cck-title">Claude Code</span><span class="cck-sum"></span></div>
         <div class="cck-keys"></div>
         <div class="cck-acts"></div>
         <div class="cck-toast"></div>
         <div class="cck-sheet-wrap"></div>`;
      el._toast = (t, bad) => {
        const x = el.querySelector(".cck-toast"); x.textContent = t;
        x.className = "cck-toast show" + (bad ? " bad" : "");
        clearTimeout(el._tt); el._tt = setTimeout(() => (x.className = "cck-toast"), 2600);
      };
      // tap a session key -> jump the PC to that session
      el.querySelector(".cck-keys").addEventListener("click", async (e) => {
        const k = e.target.closest("[data-id]"); if (!k) return;
        el._lastId = k.dataset.id;                             // the Type box starts on the session you last tapped
        buzz(15); k.classList.add("tapped"); setTimeout(() => k.classList.remove("tapped"), 180);
        const r = await post(`/api/claude/focus/${k.dataset.id}`);
        el._toast(r.ok ? "Jumped to it on your PC" : (r.msg || "Window not found"), !r.ok);
      });
      // action keys: approve / reject the oldest pending request, or open the New-session sheet
      el.querySelector(".cck-acts").addEventListener("click", async (e) => {
        const b = e.target.closest("[data-do]"); if (!b) return;
        const c = el._cc || {};
        if (b.dataset.do === "new") { buzz(15); return openSheet(el, c); }
        if (b.dataset.do === "type") { buzz(15); return openTypeSheet(el, c); }
        const pend = (c.pending || []).filter((p) => !p.decision);
        if (!pend.length) { buzz([20, 40, 20]); return el._toast("Nothing waiting to approve", true); }
        const p = pend[0];
        buzz(b.dataset.do === "deny" ? [20, 40, 20] : 20);
        const r = await post(`/api/claude/permission/${p.id}/${b.dataset.do === "deny" ? "deny" : "allow"}`);
        el._toast(r.ok ? (b.dataset.do === "deny" ? "Rejected" : "Approved") : (r.msg || "Could not answer"), !r.ok);
      });
      if (window.DOCKLY_DEMO) W.cckeys.update({}, el);
    },
    update(m, el) {
      const c = data(m), o = el._o || {}; el._cc = c || {};
      if (window.__ccSnap) window.__ccSnap.on = (o.autosnap !== false);   // default on
      const keys = el.querySelector(".cck-keys"), acts = el.querySelector(".cck-acts"), sum = el.querySelector(".cck-sum");
      if (!c) { keys.innerHTML = `<div class="cck-empty">Waiting for your PC…</div>`; acts.innerHTML = ""; sum.textContent = ""; return; }
      if (!c.cli) { keys.innerHTML = `<div class="cck-empty">The <code>claude</code> command was not found on your PC.</div>`; acts.innerHTML = ""; return; }

      const sess = c.sessions || [];
      const need = sess.filter((s) => s.state === "needs").length;
      const busy = sess.filter((s) => s.state === "working").length;
      sum.textContent = need ? `${need} need${need > 1 ? "" : "s"} you` : busy ? `${busy} working` : sess.length ? "all quiet" : "";

      const kh = sess.map((s) => {
        const pct = Math.min(100, Math.round((s.ctx / Math.max(1, s.ctx_max)) * 100));
        return `<button class="cck-key ${esc(s.state)}" data-id="${esc(s.id)}">
            <span class="cck-k-top"><b class="cck-k-name">${esc(s.name)}</b>${s.kind === "background" ? `<span class="cck-k-bg">bg</span>` : ""}</span>
            <span class="cck-k-state">${esc(STATE[s.state] || s.state)}</span>
            ${o.snippets !== false && s.claude ? `<span class="cck-k-snip">${esc(plain(s.claude))}</span>` : ""}
            <span class="cck-k-foot"><span>${s.model ? esc(modelName(s.model)) : ""}</span><span>${fmt(s.tokens)} · ctx ${pct}%</span></span>
            <span class="cck-k-bar"><i style="width:${pct}%"></i></span>
          </button>`;
      }).join("") || `<div class="cck-empty">No Claude Code session is running.<br>Start one with <code>claude</code> in a project — or tap <b>New</b>.</div>`;
      if (el._kh !== kh) { el._kh = kh; keys.innerHTML = kh; }   // only rebuild on real change, so a tap is never lost

      if (o.showaction === false) { acts.innerHTML = ""; el._ah = ""; return; }
      const waiting = (c.pending || []).filter((p) => !p.decision).length;
      const ah =
        `<button class="cck-act allow${waiting ? "" : " cck-off"}" data-do="allow"><span class="cck-ai">✓</span><span class="cck-al">Approve</span>${waiting ? ` <span class="cck-badge">${waiting}</span>` : ""}</button>
         <button class="cck-act deny${waiting ? "" : " cck-off"}" data-do="deny"><span class="cck-ai">✕</span><span class="cck-al">Reject</span></button>
         <button class="cck-act type${c.approve && sess.some((s) => s.kind !== "background") ? "" : " cck-off"}" data-do="type"><span class="cck-ai">⌨</span><span class="cck-al">Type</span></button>
         <button class="cck-act new${c.launch ? "" : " cck-off"}" data-do="new"><span class="cck-ai">＋</span><span class="cck-al">New</span></button>`;
      if (el._ah !== ah) { el._ah = ah; acts.innerHTML = ah; }
    },
  };

  // compact, self-contained New-session sheet (so we don't depend on claude.js internals)
  function openSheet(el, c) {
    if (!c.launch) return el._toast("Turn on 'start sessions from the phone' in Settings", true);
    const wrap = el.querySelector(".cck-sheet-wrap");
    const opt = (arr) => (arr || []).map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    const folders = (c.folders || []).map((f) => `<option value="${esc(f)}">${esc(f.split(/[\\/]/).slice(-2).join("/"))}</option>`).join("");
    wrap.innerHTML =
      `<div class="cck-sheet" data-noswipe>
         <div class="cck-sheet-t">New Claude session</div>
         <label>Folder<select data-f="cwd">${folders}</select></label>
         <div class="cck-sheet-row">
           <label>Model<select data-f="model"><option value="">default</option>${opt(c.models)}</select></label>
           <label>Permissions<select data-f="mode">${opt(c.modes || ["manual"])}</select></label>
         </div>
         <input data-f="prompt" type="text" placeholder="First message for Claude (optional)" maxlength="2000" />
         <div class="cck-sheet-b"><button data-s="go" class="go">Start</button><button data-s="x">Cancel</button></div>
       </div>`;
    wrap.querySelector(".cck-sheet").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-s]"); if (!b) return;
      if (b.dataset.s === "x") { wrap.innerHTML = ""; return; }
      const v = (k) => (wrap.querySelector(`[data-f="${k}"]`) || {}).value || "";
      buzz(20);
      const r = await post("/api/claude/new", { cwd: v("cwd"), model: v("model"), mode: v("mode") || "manual", prompt: v("prompt"), name: "phone" });
      el._toast(r.ok ? "Started" : (r.msg || "Could not start"), !r.ok);
      if (r.ok) wrap.innerHTML = "";
    });
  }

  // Phase 4: type a message straight into a running terminal session's prompt (+ Enter) via /api/claude/type/{id}
  function openTypeSheet(el, c) {
    if (!c.approve) return el._toast("Turn on approvals from the phone in Settings to type", true);
    const sess = (c.sessions || []).filter((s) => s.kind !== "background");
    if (!sess.length) return el._toast("No terminal session to type into", true);
    const pick = sess.some((s) => s.id === el._lastId) ? el._lastId : sess[0].id;
    const wrap = el.querySelector(".cck-sheet-wrap");
    wrap.innerHTML =
      `<div class="cck-sheet" data-noswipe>
         <div class="cck-sheet-t">Type to Claude</div>
         <label>Session<select data-f="sid">${sess.map((s) =>
           `<option value="${esc(s.id)}"${s.id === pick ? " selected" : ""}>${esc(s.name)} · ${esc(STATE[s.state] || s.state)}</option>`).join("")}</select></label>
         <textarea data-f="text" class="cck-type-in" rows="3" maxlength="2000" placeholder="Message — sent as if you typed it, then Enter"></textarea>
         <div class="cck-sheet-b"><button data-s="go" class="go">Send ⏎</button><button data-s="x">Close</button></div>
       </div>`;
    const box = wrap.querySelector('[data-f="text"]');
    setTimeout(() => { try { box.focus(); } catch {} }, 50);
    let busy = false;
    const send = async () => {
      const text = box.value.trim(), sid = wrap.querySelector('[data-f="sid"]').value;
      if (!text || busy) return;
      busy = true; buzz(20);
      const r = await post(`/api/claude/type/${encodeURIComponent(sid)}`, { text });
      busy = false;
      el._toast(r.ok ? "Sent" : (r.msg || "Could not send"), !r.ok);
      if (r.ok) { el._lastId = sid; wrap.innerHTML = ""; }
    };
    box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
    wrap.querySelector(".cck-sheet").addEventListener("click", (e) => {
      const b = e.target.closest("[data-s]"); if (!b) return;
      if (b.dataset.s === "x") { wrap.innerHTML = ""; return; }
      send();
    });
  }

  /* ===================================================================================
   * Phase 3 — Clawd: an ORIGINAL pixel-art pet (not Anthropic's mascot) that reacts to
   * Claude Code hook events, with 5h / weekly usage bars on the same card.
   *   file-delete request  -> ghost   (the PreToolUse/permission hook sees an rm/delete)
   *   risky Bash request   -> "court" (a command is on trial, waiting for your verdict)
   *   a session needs you  -> needs
   *   a session is working -> working
   *   a session just done  -> happy
   *   nothing going on      -> sleep
   * Drawn pixel-by-pixel on a 48x48 canvas, scaled up crisp. No external art.
   * =================================================================================== */
  const PAL = { body: "#b97af0", body2: "#9a5fd6", belly: "#efe3ff", eye: "#1b1030", white: "#ffffff",
                blush: "#ff8db0", ghost: "#e3e9ff", ghost2: "#bcc8ef", wood: "#d7a86e", drop: "#5ec8ff", acc: "#ffcf3f", bad: "#ff5d5d" };
  const MOOD_TXT = { sleep: "Zzz… napping", working: "On it…", needs: "Needs you!", happy: "All done ♥", court: "Uh-oh — on trial", ghost: "A file vanished…" };

  function moodFrom(c) {
    if (!c) return "sleep";
    const pend = (c.pending || []).filter((p) => !p.decision);
    const txt = (p) => ((p.summary || "") + " " + (p.tool || "")).toLowerCase();
    if (pend.some((p) => /\brm\b|\brmdir\b|\bunlink\b|\bdel\b|\brd\b|remove-item|\bdelete\b/.test(txt(p)))) return "ghost";
    if (pend.some((p) => (p.tool || "") === "Bash")) return "court";
    const s = c.sessions || [];
    if (pend.length || s.some((x) => x.state === "needs")) return "needs";
    if (s.some((x) => x.state === "working")) return "working";
    if (s.some((x) => x.state === "done")) return "happy";
    return "sleep";
  }

  function drawClawd(ctx, mood, t) {
    const P = PAL, R = (x, y, w, h, c) => { ctx.fillStyle = c; ctx.fillRect(x, y, w, h); };
    ctx.clearRect(0, 0, 48, 48);
    const ghost = mood === "ghost";
    const body = ghost ? P.ghost : P.body, body2 = ghost ? P.ghost2 : P.body2, belly = ghost ? P.ghost : P.belly;
    let bob = Math.round(Math.sin(t / 380) * 1.5);
    if (mood === "needs") bob = -Math.round(Math.abs(Math.sin(t / 150)) * 3);
    else if (mood === "ghost") bob = Math.round(Math.sin(t / 300) * 2) - 3;
    else if (mood === "court") bob = Math.round(Math.sin(t / 60)) ; // nervous shiver
    else if (mood === "working") bob = Math.round(Math.sin(t / 220) * 1);
    const oy = bob;

    // ground shadow (shrinks as Clawd hops) so it sits in the card instead of floating stiff
    const lift = Math.max(0, -bob);
    ctx.fillStyle = ghost ? "rgba(0,0,0,.10)" : "rgba(0,0,0,.22)";
    ctx.beginPath();
    ctx.ellipse(24, 41.5, Math.max(4, 11 - lift * 0.9), Math.max(1.2, 2.4 - lift * 0.18), 0, 0, Math.PI * 2);
    ctx.fill();

    // gentle sway: Clawd leans with a little life rather than standing straight up
    let sway = Math.sin(t / 620) * 0.09;                       // ~5deg idle lean
    if (mood === "needs") sway = Math.sin(t / 170) * 0.16;
    else if (mood === "court") sway = Math.sin(t / 55) * 0.05; // quick nervous wobble
    else if (mood === "happy") sway = Math.sin(t / 300) * 0.14;
    else if (mood === "ghost") sway = Math.sin(t / 420) * 0.12;
    else if (mood === "working") sway = Math.sin(t / 500) * 0.06;
    ctx.save();
    ctx.translate(24, 35); ctx.rotate(sway); ctx.translate(-24, -35);
    // ears
    R(14, 9 + oy, 5, 6, body2); R(29, 9 + oy, 5, 6, body2);
    R(15, 8 + oy, 3, 3, body); R(30, 8 + oy, 3, 3, body);
    // body blob (blocky-rounded)
    R(14, 13 + oy, 20, 23, body);
    R(12, 16 + oy, 24, 17, body);
    R(13, 14 + oy, 22, 21, body);
    // belly
    R(19, 25 + oy, 10, 9, belly);
    // feet or wavy tail
    if (!ghost) { R(17, 35 + oy, 5, 3, body2); R(26, 35 + oy, 5, 3, body2); }
    else for (let i = 0; i < 20; i += 4) R(14 + i, 35 + oy, 2, 3, P.ghost);

    const blink = (t % 3800) < 130 && mood !== "sleep";
    const ey = 22 + oy;
    const eyes = (drawL, drawR) => { drawL(18); drawR(27); };
    const dot = (x) => { R(x, ey, 3, 3, P.eye); R(x + 1, ey, 1, 1, P.white); };
    const line = (x) => R(x - 1, ey + 2, 5, 1, P.eye);
    const ring = (x) => { R(x, ey, 3, 3, P.eye); R(x + 1, ey + 1, 1, 1, ghost ? P.ghost : body); };
    const caret = (x) => { R(x, ey + 2, 1, 1, P.eye); R(x + 1, ey + 1, 1, 1, P.eye); R(x + 2, ey + 1, 1, 1, P.eye); R(x + 3, ey + 2, 1, 1, P.eye); };

    if (blink) eyes(line, line);
    else if (mood === "sleep") eyes(line, line);
    else if (mood === "happy") { eyes(caret, caret); R(16, ey + 4, 2, 2, P.blush); R(29, ey + 4, 2, 2, P.blush); }
    else if (mood === "ghost") eyes(ring, ring);
    else if (mood === "needs") { eyes(dot, dot); }
    else if (mood === "working") { R(18, ey + 1, 3, 2, P.eye); R(27, ey + 1, 3, 2, P.eye); } // looking down, focused
    else if (mood === "court") { eyes(dot, dot); R(32, ey + 3, 2, 2, P.drop); R(32, ey + 5, 1, 2, P.drop); } // sweat drop
    else eyes(dot, dot);

    // mouth
    if (mood === "happy") R(22, ey + 6, 4, 1, P.eye);
    else if (mood === "needs" || mood === "court") { R(22, ey + 6, 3, 2, P.eye); } // open "o"
    else if (mood !== "sleep") R(23, ey + 6, 2, 1, P.eye);

    // props / floating accents
    if (mood === "sleep") { // z z z
      R(34, 10 + oy, 4, 1, P.acc); R(34, 11 + oy, 4, 1, P.acc); R(33, 13 + oy, 3, 1, P.acc);
    } else if (mood === "needs") { // "!" bubble
      R(36, 9 + oy, 2, 5, P.acc); R(36, 15 + oy, 2, 2, P.acc);
    } else if (mood === "working") { // "..." progress
      const p = Math.floor(t / 300) % 4; for (let i = 0; i < p; i++) R(34 + i * 3, 30 + oy, 2, 2, P.acc);
    } else if (mood === "court") { // little gavel up top
      R(33, 8 + oy, 7, 3, P.wood); R(35, 11 + oy, 3, 4, P.wood); R(31, 14 + oy, 11, 2, P.wood);
    } else if (mood === "happy") { // sparkle
      R(35, 11 + oy, 1, 3, P.acc); R(34, 12 + oy, 3, 1, P.acc);
    }
    ctx.restore();
  }

  W.ccpet = {
    title: "Clawd (pixel pet)", icon: "🐾", size: { w: 6, h: 6 }, portrait: { cols: 4, rows: 3 },   // upright phone: a full-width strip, pet beside its stats
    defaults: { five_budget: 0, week_budget: 0 },
    fields: [
      { key: "five_budget", label: "5-hour budget, million tokens (0 = just show usage)", type: "number", min: 0, max: 1000 },
      { key: "week_budget", label: "Weekly budget, million tokens (0 = just show usage)", type: "number", min: 0, max: 10000 },
    ],
    mount(el, o) {
      el.classList.add("clawd"); el._o = o || {}; el._mood = "sleep";
      el.innerHTML =
        `<div class="clawd-stage"><canvas class="clawd-cv" width="48" height="48"></canvas></div>
         <div class="clawd-mood">Zzz… napping</div>
         <div class="clawd-use">
           <div class="clawd-u" data-u="five"><div class="clawd-u-top"><span>Last 5 h</span><b>-</b></div><div class="clawd-bar"><i></i></div></div>
           <div class="clawd-u" data-u="week"><div class="clawd-u-top"><span>Last 7 days</span><b>-</b></div><div class="clawd-bar"><i></i></div></div>
         </div>`;
      const cv = el.querySelector(".clawd-cv"), ctx = cv.getContext("2d");
      ctx.imageSmoothingEnabled = false;
      let raf = 0, last = 0;
      const loop = (ts) => {
        raf = requestAnimationFrame(loop);
        if (ts - last < 55) return;          // ~18 fps is plenty for pixel art
        last = ts; drawClawd(ctx, el._mood, ts);
      };
      raf = requestAnimationFrame(loop);
      if (window.DOCKLY_DEMO) W.ccpet.update({}, el);
      return () => cancelAnimationFrame(raf);   // panel.js calls this on unmount
    },
    update(m, el) {
      const c = data(m), o = el._o || {};
      const mood = moodFrom(c);
      if (mood !== el._mood) { el._mood = mood; el.querySelector(".clawd-mood").textContent = MOOD_TXT[mood] || mood; el.querySelector(".clawd-mood").dataset.m = mood; }
      const u = (c && c.usage) || { five_hour: { tokens: 0 }, week: { tokens: 0 } };
      const setBar = (sel, used, budgetM) => {
        const row = el.querySelector(sel); if (!row) return;
        const b = Number(budgetM) * 1e6, pct = b ? Math.min(100, Math.round((used / b) * 100)) : 0;
        row.querySelector("b").textContent = fmt(used) + (b ? " / " + fmt(b) : "");
        const bar = row.querySelector(".clawd-bar"); bar.style.display = b ? "" : "none";
        row.querySelector(".clawd-bar i").style.width = pct + "%";
        row.querySelector(".clawd-bar i").className = pct >= 85 ? "bad" : pct >= 60 ? "warn" : "ok";
      };
      setBar('[data-u="five"]', (u.five_hour || {}).tokens || 0, o.five_budget);
      setBar('[data-u="week"]', (u.week || {}).tokens || 0, o.week_budget);
    },
  };

  /* ---- ccfeed: "Activity" — a live feed of what one session is doing (commands, edits, reads), newest first ----
     Reads Dockly's own GET /api/claude/thread/{id} (allowed for the buttons role). Follows the session that needs you /
     is working unless you tap a chip to pin one. Polls only while the card is on screen: fast while busy, slow when idle. */
  const TOOL = {
    Bash: ["⌨", "Ran"], PowerShell: ["⌨", "Ran"], Edit: ["✎", "Edited"], MultiEdit: ["✎", "Edited"], Write: ["＋", "Wrote"],
    Read: ["👁", "Read"], Grep: ["⌕", "Searched"], Glob: ["⌕", "Found"], WebFetch: ["🌐", "Fetched"], WebSearch: ["🌐", "Searched web"],
    Agent: ["🤖", "Agent"], Task: ["🤖", "Agent"], TodoWrite: ["☑", "Planned"], NotebookEdit: ["✎", "Edited"],
  };
  const toolOf = (n) => TOOL[n] || (/^mcp__/.test(n) ? ["🔌", n.replace(/^mcp__[^_]+(?:_[^_]+)*?__/, "").replace(/_/g, " ")] : ["•", n || "Tool"]);
  const FILE_TOOLS = new Set(["Edit", "MultiEdit", "Write", "Read", "NotebookEdit"]);
  const ago = (ts) => { if (!ts) return ""; const s = Math.max(0, Math.round(Date.now() / 1000 - ts)); return s < 60 ? s + "s" : s < 3600 ? Math.round(s / 60) + "m" : Math.round(s / 3600) + "h"; };
  // keep the part of a command that says what it does: drop "cd <dir> &&" / "export X=..;" preambles, shorten home paths to ~
  const home = (t) => String(t || "").replace(/(?:[A-Za-z]:|\/[a-z]|)[\\/]Users[\\/][^\\/"']+/gi, "~");
  const cleanCmd = (t) => {
    let c = home(t).trim(), prev;
    do { prev = c; c = c.replace(/^(?:export\s+\S+=\S*\s*;\s*|[A-Z_][A-Z0-9_]*=("[^"]*"|'[^']*'|\S*)\s*;\s*|cd\s+("[^"]*"|'[^']*'|\S+)\s*(?:&&|;)\s*)/, ""); } while (c !== prev);
    return c;
  };
  const DEMO_THREAD = () => {
    const t = Date.now() / 1000;
    return { branch: "main", turns: [
      { role: "you", text: "Make the panel look good when the phone is standing upright", tools: [], ts: t - 300 },
      { role: "claude", text: "", ts: t - 200, tools: [
        { name: "Bash", desc: "git status -sb", out: "## main...origin/main", diff: "" },
        { name: "Read", desc: "C:\\code\\dockly\\panel\\panel.js", out: "", diff: "" },
        { name: "Grep", desc: "portrait", out: "panel.js:158 panel.css:31", diff: "" } ] },
      { role: "claude", text: "", ts: t - 40, tools: [
        { name: "Edit", desc: "C:\\code\\dockly\\panel\\extra.local.css", out: "", diff: "+12 -2" },
        { name: "Edit", desc: "C:\\code\\dockly\\panel\\widgets.local.js", out: "", diff: "+31 -0" },
        { name: "Bash", desc: "python -m pytest -q", out: "169 passed, 4 skipped in 26.9s", diff: "" } ] },
    ] };
  };

  W.ccfeed = {
    title: "Claude activity feed", icon: "📜", size: { w: 6, h: 6 }, portrait: { cols: 4, rows: 3 },
    defaults: { follow: true, output: true },
    fields: [
      { key: "follow", label: "Follow the session that needs you / is working", type: "bool" },
      { key: "output", label: "Show a line of each command's output", type: "bool" },
    ],
    mount(el, o) {
      el.classList.add("ccf"); el._o = o || {};
      el.innerHTML = `<div class="ccf-head"><span class="ccf-title">Activity</span><span class="ccf-chips" data-noswipe></span></div>
        <div class="ccf-task"></div><div class="ccf-list" data-noswipe><div class="ccf-empty">Waiting for a Claude Code session…</div></div>`;
      const S = el._s = { pinned: null, sid: null, sessions: [], last: "", timer: 0, busy: false, gone: false };
      el.querySelector(".ccf-chips").addEventListener("click", (e) => {
        const b = e.target.closest("[data-sid]"); if (!b) return;
        S.pinned = b.dataset.sid === "auto" ? null : b.dataset.sid; buzz(8);
        W.ccfeed._pick(el); W.ccfeed._chips(el); S.last = ""; W.ccfeed._poll(el, true);
      });
      const tick = () => { if (S.gone) return; W.ccfeed._poll(el); const st = (S.sessions.find((s) => s.id === S.sid) || {}).state;
        S.timer = setTimeout(tick, document.hidden ? 20000 : (st === "working" || st === "needs") ? 3000 : 12000); };
      S.timer = setTimeout(tick, 600);
      if (window.DOCKLY_DEMO) W.ccfeed.update({}, el);
      return () => { S.gone = true; clearTimeout(S.timer); };
    },
    update(m, el) {
      const c = data(m), S = el._s; if (!S) return;
      S.sessions = (c && c.sessions) || [];
      const prev = S.sid; W.ccfeed._pick(el); W.ccfeed._chips(el);
      if (S.sid !== prev) { S.last = ""; W.ccfeed._poll(el, true); }
    },
    _pick(el) {   // pinned session if still alive, else (follow) the one that needs you / is busy / most recent
      const S = el._s, o = el._o, ss = S.sessions;
      if (S.pinned && ss.some((s) => s.id === S.pinned)) { S.sid = S.pinned; return; }
      S.pinned = null;
      const rank = { needs: 0, working: 1, done: 2, idle: 3 };
      const best = [...ss].sort((a, b) => (rank[a.state] ?? 4) - (rank[b.state] ?? 4) || (a.age || 0) - (b.age || 0))[0];
      if (o.follow !== false || !S.sid || !ss.some((s) => s.id === S.sid)) S.sid = best ? best.id : null;
    },
    _chips(el) {
      const S = el._s, box = el.querySelector(".ccf-chips");
      const html = (S.sessions.length > 1 ? `<button data-sid="auto" class="ccf-chip${S.pinned ? "" : " on"}">Auto</button>` : "") +
        S.sessions.slice(0, 6).map((s) => `<button data-sid="${esc(s.id)}" class="ccf-chip st-${esc(s.state)}${s.id === S.sid && (S.pinned || S.sessions.length === 1) ? " on" : ""}${s.id === S.sid ? " cur" : ""}"><i></i>${esc(s.name)}</button>`).join("");
      if (box._h !== html) { box._h = html; box.innerHTML = html; }
    },
    async _poll(el, force) {
      const S = el._s; if (S.busy || S.gone || (!force && document.hidden)) return;
      if (!S.sid) { W.ccfeed._draw(el, null); return; }
      S.busy = true;
      try {
        let th;
        if (window.DOCKLY_DEMO) th = DEMO_THREAD();
        else { const r = await fetch(`/api/claude/thread/${encodeURIComponent(S.sid)}`, { headers: auth(), cache: "no-store" }); th = r.ok ? await r.json() : { err: r.status }; }
        W.ccfeed._draw(el, th);
      } catch { W.ccfeed._draw(el, { err: "offline" }); }
      S.busy = false;
    },
    _draw(el, th) {
      const S = el._s, o = el._o, list = el.querySelector(".ccf-list"), task = el.querySelector(".ccf-task");
      let rows = [], ask = "";
      if (th && th.turns) {
        for (const t of th.turns) {
          if (t.role === "you") { ask = t.text; continue; }
          (t.tools || []).forEach((x) => rows.push({ ...x, ts: t.ts }));
        }
        rows = rows.slice(-14).reverse();
      }
      const key = JSON.stringify([S.sid, ask, rows.map((r) => [r.name, r.desc, r.diff, r.out]), th && th.err]);
      const sess = S.sessions.find((s) => s.id === S.sid);
      task.innerHTML = ask ? `<span class="ccf-tk">Task</span>${esc(plain(ask))}` : "";
      if (key === S.last) { list.querySelectorAll("[data-ts]").forEach((n) => { n.textContent = ago(+n.dataset.ts); }); return; }
      S.last = key;
      if (!S.sid) { list.innerHTML = `<div class="ccf-empty">Waiting for a Claude Code session…</div>`; return; }
      if (th && th.err) { list.innerHTML = `<div class="ccf-empty">${th.err === 404 ? "No activity yet in " + esc(sess ? sess.name : "this session") : th.err === 403 ? "This phone may not read sessions" : "Can't reach the PC"}</div>`; return; }
      if (!rows.length) { list.innerHTML = `<div class="ccf-empty">${esc(sess ? sess.name : "Session")} hasn't run anything yet</div>`; return; }
      let shown = "";
      list.innerHTML = rows.map((r, i) => {
        const when = ago(r.ts), showWhen = when !== shown; shown = when;   // tools of one reply share a time: show it once
        const [ic, verb] = toolOf(r.name);
        const file = FILE_TOOLS.has(r.name) && r.desc ? r.desc.split(/[\\/]/) : null;
        const what = file ? `<b>${esc(file.pop())}</b><span class="ccf-dir">${esc(file.slice(-2).join("/"))}</span>` : `<code>${esc(/^(Bash|PowerShell)$/.test(r.name) ? cleanCmd(r.desc) : home(r.desc))}</code>`;
        const diff = r.diff ? r.diff.split(" ").map((d) => `<span class="${d[0] === "+" ? "ccf-add" : "ccf-del"}">${esc(d.replace("-", "−"))}</span>`).join("") : "";
        return `<div class="ccf-row t-${esc(r.name)}${i === 0 ? " new" : ""}">
          <span class="ccf-ic">${ic}</span>
          <div class="ccf-body"><div class="ccf-l1"><span class="ccf-verb">${esc(verb)}</span>${diff}${showWhen ? `<span class="ccf-ago" data-ts="${r.ts || 0}">${when}</span>` : ""}</div>
          <div class="ccf-what">${what}</div>${o.output !== false && r.out && !file ? `<div class="ccf-out">${esc(home(r.out))}</div>` : ""}</div></div>`;
      }).join("");
    },
  };

})();

/* ===================================================================================
 * Auto-snap watcher — flip the phone to the Claude page the moment a session needs you.
 *
 * Runs once, globally (not tied to any page's widget), so it works even while you're
 * looking at another page. It taps the panel's own websocket (this file loads before
 * panel.js, so we wrap window.WebSocket) and keeps a shallow-merged copy of the stream
 * to read cc even on delta frames. It snaps ONLY on a NEW "needs you" (a session entering
 * the needs state or a brand-new pending permission request) — never on every frame, and
 * never on the first payload after load — so it won't fight your own swiping. Turn it off
 * per-device by unticking "Auto-switch…" on the Claude session-keys card.
 * =================================================================================== */
(function installCcSnap() {
  if (window.__ccSnapInstalled) return;
  if (window.parent !== window) return;            // never in the Settings live-preview
  window.__ccSnapInstalled = true;
  const S = window.__ccSnap = { on: true, claudeIdx: null, state: null, needs: new Set(), pend: new Set(), primed: false };

  const dotFor = () => {
    const idx = (S.claudeIdx != null) ? S.claudeIdx : ((document.querySelectorAll('#pager .pg-dots span').length || 1) - 1);
    return document.querySelector(`#pager .pg-dots span[data-i="${idx}"]`);
  };
  const currentIdx = () => [...document.querySelectorAll('#pager .pg-dots span')].findIndex((d) => d.classList.contains('on'));
  const snap = () => {
    try { window.dispatchEvent(new Event('dockly-layout')); } catch {}   // wake the screen out of the idle-dim clock
    const dot = dotFor(); if (!dot) return;
    const idx = S.claudeIdx != null ? S.claudeIdx : -2;
    if (currentIdx() === idx) return;              // already on the Claude page
    dot.click();                                   // panel.js's pager handler runs goPage()
  };
  const handle = (cc) => {
    if (!cc || !S.on) return;
    const needs = new Set((cc.sessions || []).filter((s) => s.state === 'needs').map((s) => s.id));
    const pend = new Set((cc.pending || []).filter((p) => !p.decision).map((p) => p.id));
    let fresh = false;
    needs.forEach((id) => { if (!S.needs.has(id)) fresh = true; });
    pend.forEach((id) => { if (!S.pend.has(id)) fresh = true; });
    S.needs = needs; S.pend = pend;
    if (fresh && S.primed) snap();                 // skip the first payload (page just loaded)
    S.primed = true;
  };

  const _WS = window.WebSocket;
  function Patched(...a) {
    const ws = new _WS(...a);
    try {
      if (String(a[0]).indexOf('/ws') >= 0) {
        ws.addEventListener('message', (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (msg.type !== 'metrics') return;
            S.state = (msg.delta && S.state) ? { ...S.state, ...msg.data } : msg.data;   // same shallow merge panel.js uses
            handle(S.state && S.state.cc);
          } catch {}
        });
      }
    } catch {}
    return ws;
  }
  Patched.prototype = _WS.prototype;
  try { Object.getOwnPropertyNames(_WS).forEach((k) => { try { Patched[k] = _WS[k]; } catch {} }); } catch {}
  window.WebSocket = Patched;
})();


/* ---- Upright phone polish: a row of small buttons that does not fill its row is widened to fill it ----
   (portrait re-flows every page into 4 columns; e.g. Lock + Sleep used to sit in half a row) */
(function () {
  const grid = document.getElementById("grid") || document.querySelector(".grid");
  if (!grid) return;
  let busy = false;
  const fill = () => {
    if (busy) return;
    if (!document.body.classList.contains("portrait")) { grid.style.gridAutoRows = ""; return; }
    busy = true;
    // 1) rows share the screen height evenly (min 104px, so a long page scrolls instead of squashing its cards)
    grid.style.gridAutoRows = "104px";                          // measure the row count at the minimum size
    const cs = getComputedStyle(grid);
    const nRows = Math.max(1, cs.gridTemplateRows.split(" ").filter(Boolean).length);
    const gap = parseFloat(cs.rowGap) || 0, pad = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
    const H = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    grid.style.gridAutoRows = `${Math.max(104, Math.floor((H - pad - gap * (nRows - 1)) / nRows))}px`;
    // 2) a row made only of 1-wide buttons that leaves a gap is widened to fill it
    const cards = [...grid.children];
    cards.forEach((c) => { if (c._lpSpan) { c.style.gridColumn = c._lpSpan; c._lpSpan = null; } });   // undo the last pass
    const rows = new Map();                                     // group the cards by the row they start on
    cards.forEach((c) => { const t = c.offsetTop; (rows.get(t) || rows.set(t, []).get(t)).push(c); });
    rows.forEach((row) => {
      const spans = row.map((c) => parseInt((c.style.gridColumn.match(/span (\d+)/) || [])[1], 10) || 1);
      const used = spans.reduce((a, b) => a + b, 0);
      if (used >= 4 || !spans.every((n) => n === 1)) return;   // only rows made purely of 1-wide buttons
      row.forEach((c, i) => {
        const w = Math.floor(4 / row.length) + (i < 4 % row.length ? 1 : 0);
        c._lpSpan = c.style.gridColumn; c.style.gridColumn = `span ${w}`; c.classList.add("lp-wide");
      });
    });
    busy = false;
  };
  const kick = () => requestAnimationFrame(() => requestAnimationFrame(fill));
  new MutationObserver(kick).observe(grid, { childList: true });
  window.addEventListener("resize", kick);
  kick();
})();

/* ---- verse: Verse of the Day ----
   New King James Version (NKJV), built in, so it works offline and nothing leaves your network.
   The same verse shows all day on every screen (picked from the date); tap for another. Add your own in Settings. */
(function () {
  const W = window.DOCKLY_WIDGETS; if (!W) return;
  const esc = window.DOCKLY_ESC || ((s) => String(s ?? ""));
  // New King James Version. Scripture taken from the New King James Version®. Copyright © 1982 by Thomas Nelson.
  // Used by permission. All rights reserved. (Thomas Nelson allows quoting up to 500 verses with this notice.)
  // Text checked against the published NKJV on 2026-12-12.
  const NKJV = [
    ["For God so loved the world that He gave His only begotten Son, that whoever believes in Him should not perish but have everlasting life.", "John 3:16"],
    ["The LORD is my shepherd; I shall not want.", "Psalm 23:1"],
    ["I can do all things through Christ who strengthens me.", "Philippians 4:13"],
    ["Trust in the LORD with all your heart, And lean not on your own understanding; In all your ways acknowledge Him, And He shall direct your paths.", "Proverbs 3:5–6"],
    ["For I know the thoughts that I think toward you, says the LORD, thoughts of peace and not of evil, to give you a future and a hope.", "Jeremiah 29:11"],
    ["But those who wait on the LORD Shall renew their strength; They shall mount up with wings like eagles, They shall run and not be weary, They shall walk and not faint.", "Isaiah 40:31"],
    ["And we know that all things work together for good to those who love God, to those who are the called according to His purpose.", "Romans 8:28"],
    ["Have I not commanded you? Be strong and of good courage; do not be afraid, nor be dismayed, for the LORD your God is with you wherever you go.", "Joshua 1:9"],
    ["Be still, and know that I am God; I will be exalted among the nations, I will be exalted in the earth!", "Psalm 46:10"],
    ["Come to Me, all you who labor and are heavy laden, and I will give you rest.", "Matthew 11:28"],
    ["This is the day the LORD has made; We will rejoice and be glad in it.", "Psalm 118:24"],
    ["Through the LORD’s mercies we are not consumed, Because His compassions fail not. They are new every morning; Great is Your faithfulness.", "Lamentations 3:22–23"],
    ["Your word is a lamp to my feet And a light to my path.", "Psalm 119:105"],
    ["Fear not, for I am with you; Be not dismayed, for I am your God. I will strengthen you, Yes, I will help you, I will uphold you with My righteous right hand.", "Isaiah 41:10"],
    ["But seek first the kingdom of God and His righteousness, and all these things shall be added to you.", "Matthew 6:33"],
    ["Be anxious for nothing, but in everything by prayer and supplication, with thanksgiving, let your requests be made known to God; and the peace of God, which surpasses all understanding, will guard your hearts and minds through Christ Jesus.", "Philippians 4:6–7"],
    ["And now abide faith, hope, love, these three; but the greatest of these is love.", "1 Corinthians 13:13"],
    ["The LORD is my light and my salvation; Whom shall I fear? The LORD is the strength of my life; Of whom shall I be afraid?", "Psalm 27:1"],
    ["Now faith is the substance of things hoped for, the evidence of things not seen.", "Hebrews 11:1"],
    ["And do not be conformed to this world, but be transformed by the renewing of your mind, that you may prove what is that good and acceptable and perfect will of God.", "Romans 12:2"],
    ["But the fruit of the Spirit is love, joy, peace, longsuffering, kindness, goodness, faithfulness, gentleness, self-control. Against such there is no law.", "Galatians 5:22–23"],
    ["For God has not given us a spirit of fear, but of power and of love and of a sound mind.", "2 Timothy 1:7"],
    ["Delight yourself also in the LORD, And He shall give you the desires of your heart.", "Psalm 37:4"],
    ["Commit your works to the LORD, And your thoughts will be established.", "Proverbs 16:3"],
    ["He has shown you, O man, what is good; And what does the LORD require of you But to do justly, To love mercy, And to walk humbly with your God?", "Micah 6:8"],
    ["Let your light so shine before men, that they may see your good works and glorify your Father in heaven.", "Matthew 5:16"],
    ["Peace I leave with you, My peace I give to you; not as the world gives do I give to you. Let not your heart be troubled, neither let it be afraid.", "John 14:27"],
    ["These things I have spoken to you, that in Me you may have peace. In the world you will have tribulation; but be of good cheer, I have overcome the world.", "John 16:33"],
    ["Now may the God of hope fill you with all joy and peace in believing, that you may abound in hope by the power of the Holy Spirit.", "Romans 15:13"],
    ["Casting all your care upon Him, for He cares for you.", "1 Peter 5:7"],
    ["Oh, taste and see that the LORD is good; Blessed is the man who trusts in Him!", "Psalm 34:8"],
    ["I will lift up my eyes to the hills—From whence comes my help? My help comes from the LORD, Who made heaven and earth.", "Psalm 121:1–2"],
    ["You will keep him in perfect peace, Whose mind is stayed on You, Because he trusts in You.", "Isaiah 26:3"],
    ["The LORD is good, A stronghold in the day of trouble; And He knows those who trust in Him.", "Nahum 1:7"],
    ["Cast your burden on the LORD, And He shall sustain you; He shall never permit the righteous to be moved.", "Psalm 55:22"],
    ["If any of you lacks wisdom, let him ask of God, who gives to all liberally and without reproach, and it will be given to him.", "James 1:5"],
    ["He who dwells in the secret place of the Most High Shall abide under the shadow of the Almighty.", "Psalm 91:1"],
    ["Be strong and of good courage, do not fear nor be afraid of them; for the LORD your God, He is the One who goes with you. He will not leave you nor forsake you.", "Deuteronomy 31:6"],
    ["For His anger is but for a moment, His favor is for life; Weeping may endure for a night, But joy comes in the morning.", "Psalm 30:5"],
    ["Therefore, if anyone is in Christ, he is a new creation; old things have passed away; behold, all things have become new.", "2 Corinthians 5:17"],
    ["Let the words of my mouth and the meditation of my heart Be acceptable in Your sight, O LORD, my strength and my Redeemer.", "Psalm 19:14"],
    ["The name of the LORD is a strong tower; The righteous run to it and are safe.", "Proverbs 18:10"],
    ["You will show me the path of life; In Your presence is fullness of joy; At Your right hand are pleasures forevermore.", "Psalm 16:11"],
    ["Blessed are the peacemakers, For they shall be called sons of God.", "Matthew 5:9"],
    ["Then Jesus spoke to them again, saying, “I am the light of the world. He who follows Me shall not walk in darkness, but have the light of life.”", "John 8:12"],
    ["Jesus said to him, “I am the way, the truth, and the life. No one comes to the Father except through Me.”", "John 14:6"],
    ["We love Him because He first loved us.", "1 John 4:19"],
    ["He who does not love does not know God, for God is love.", "1 John 4:8"],
    ["But God demonstrates His own love toward us, in that while we were still sinners, Christ died for us.", "Romans 5:8"],
    ["Enter into His gates with thanksgiving, And into His courts with praise. Be thankful to Him, and bless His name.", "Psalm 100:4"],
    ["Rejoice always, pray without ceasing, in everything give thanks; for this is the will of God in Christ Jesus for you.", "1 Thessalonians 5:16–18"],
    ["Jesus Christ is the same yesterday, today, and forever.", "Hebrews 13:8"],
    ["I will praise You, for I am fearfully and wonderfully made; Marvelous are Your works, And that my soul knows very well.", "Psalm 139:14"],
    ["But Jesus looked at them and said, “With men it is impossible, but not with God; for with God all things are possible.”", "Mark 10:27"],
    ["The LORD your God in your midst, The Mighty One, will save; He will rejoice over you with gladness, He will quiet you with His love, He will rejoice over you with singing.", "Zephaniah 3:17"],
    ["Truly my soul silently waits for God; From Him comes my salvation.", "Psalm 62:1"],
    ["A friend loves at all times, And a brother is born for adversity.", "Proverbs 17:17"],
    ["And let us not grow weary while doing good, for in due season we shall reap if we do not lose heart.", "Galatians 6:9"],
    ["The LORD is near to all who call upon Him, To all who call upon Him in truth.", "Psalm 145:18"],
    ["Therefore, having been justified by faith, we have peace with God through our Lord Jesus Christ.", "Romans 5:1"],
    ["Wait on the LORD; Be of good courage, And He shall strengthen your heart; Wait, I say, on the LORD!", "Psalm 27:14"],
    ["A soft answer turns away wrath, But a harsh word stirs up anger.", "Proverbs 15:1"],
    ["Beloved, let us love one another, for love is of God; and everyone who loves is born of God and knows God.", "1 John 4:7"],
    ["God is our refuge and strength, A very present help in trouble.", "Psalm 46:1"],
    ["“Ask, and it will be given to you; seek, and you will find; knock, and it will be opened to you.”", "Matthew 7:7"],
  ];
  // "text — reference" (also accepts " - " or "|"); a line with no reference is shown without one
  const parseMine = (v) => (Array.isArray(v) ? v : String(v || "").split("\n")).map((l) => String(l).trim()).filter(Boolean)
    .map((l) => { const m = /^(.*\S)\s*(?:—|–|\s-\s|\|)\s*([^—–|]+)$/.exec(l); return m ? [m[1].replace(/^["“]|["”]$/g, ""), m[2].trim()] : [l, ""]; });
  const dayNo = () => { const d = new Date(); return Math.floor((Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) - Date.UTC(d.getFullYear(), 0, 0)) / 864e5) + d.getFullYear() * 366; };

  W.verse = {
    title: "Verse of the day", icon: "📖", cat: "Fun", size: { w: 4, h: 3 }, portrait: { cols: 4, rows: 2 },
    defaults: { mine: "", only_mine: false, every: "day" },
    fields: [
      { key: "mine", label: "Your own verses — one per line, like: Be still, and know that I am God — Psalm 46:10", type: "lines" },
      { key: "only_mine", label: "Only show my verses", type: "bool" },
      { key: "every", label: "New verse", type: "select", options: [["day", "Every day"], ["hour", "Every hour"], ["tap", "Only when I tap"]] },
    ],
    mount(el, o) {
      el.classList.add("vod");
      el.innerHTML = `<div class="vod-label">Verse of the day</div>
        <div class="vod-mid"><blockquote class="vod-text"><span class="vod-t"></span> <span class="vod-ref vod-ref-in"></span></blockquote><div class="vod-ref vod-ref-out"></div></div>`;
      const mine = parseMine(o.mine), list = o.only_mine && mine.length ? mine : mine.concat(NKJV);
      const text = el.querySelector(".vod-text"), mid = el.querySelector(".vod-mid");
      const base = () => (o.every === "hour" ? dayNo() * 24 + new Date().getHours() : dayNo());
      let shift = 0, shownFor = null;
      const fits = () => mid.scrollHeight <= mid.clientHeight + 1 && mid.scrollWidth <= mid.clientWidth + 1;
      const size = (min) => {   // largest font that still fits the card
        let lo = min, hi = 40;
        while (hi - lo > 0.5) { const m = (lo + hi) / 2; text.style.fontSize = m + "px"; fits() ? (lo = m) : (hi = m); }
        text.style.fontSize = lo + "px";
      };
      const fit = () => {   // a short card drops its label and puts the reference on the verse's last line before going tiny
        el.classList.remove("vod-tight"); size(14);
        if (!fits()) { el.classList.add("vod-tight"); size(10.5); }
      };
      const draw = () => {
        const v = list[(((base() * 7919) % list.length) + shift + list.length) % list.length] || ["", ""];
        el.querySelector(".vod-t").textContent = v[0];
        const ref = v[1] ? v[1] + (NKJV.includes(v) ? " NKJV" : "") : "";   // built-in verses are credited as NKJV
        el.querySelectorAll(".vod-ref").forEach((r) => { r.textContent = ref; r.hidden = !ref; });
        shownFor = base(); fit();
      };
      el.addEventListener("click", () => { shift++; draw(); try { navigator.vibrate && navigator.vibrate(8); } catch {} });
      draw();
      const iv = setInterval(() => { if (o.every !== "tap" && base() !== shownFor) { shift = 0; draw(); } }, 60000);
      const ro = window.ResizeObserver ? new ResizeObserver(() => fit()) : null; if (ro) ro.observe(el);
      return () => { clearInterval(iv); if (ro) ro.disconnect(); };
    },
  };
})();
