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
 * Action keys: Approve / Reject (answer the oldest pending permission request) and New (start a session).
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

  W.cckeys = {
    title: "Claude session keys", icon: "🎛️", size: { w: 12, h: 6 },
    defaults: { showaction: true, snippets: true },
    fields: [
      { key: "showaction", label: "Show Approve / Reject / New keys", type: "bool" },
      { key: "snippets", label: "Show what Claude last said on each key", type: "bool" },
    ],
    mount(el, o) {
      el.classList.add("cck"); el._o = o || {};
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
        buzz(15); k.classList.add("tapped"); setTimeout(() => k.classList.remove("tapped"), 180);
        const r = await post(`/api/claude/focus/${k.dataset.id}`);
        el._toast(r.ok ? "Jumped to it on your PC" : (r.msg || "Window not found"), !r.ok);
      });
      // action keys: approve / reject the oldest pending request, or open the New-session sheet
      el.querySelector(".cck-acts").addEventListener("click", async (e) => {
        const b = e.target.closest("[data-do]"); if (!b) return;
        const c = el._cc || {};
        if (b.dataset.do === "new") { buzz(15); return openSheet(el, c); }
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
            ${o.snippets !== false && s.claude ? `<span class="cck-k-snip">${esc(s.claude)}</span>` : ""}
            <span class="cck-k-foot"><span>${s.model ? esc(modelName(s.model)) : ""}</span><span>${fmt(s.tokens)} · ctx ${pct}%</span></span>
            <span class="cck-k-bar"><i style="width:${pct}%"></i></span>
          </button>`;
      }).join("") || `<div class="cck-empty">No Claude Code session is running.<br>Start one with <code>claude</code> in a project — or tap <b>New</b>.</div>`;
      if (el._kh !== kh) { el._kh = kh; keys.innerHTML = kh; }   // only rebuild on real change, so a tap is never lost

      if (o.showaction === false) { acts.innerHTML = ""; el._ah = ""; return; }
      const waiting = (c.pending || []).filter((p) => !p.decision).length;
      const ah =
        `<button class="cck-act allow${waiting ? "" : " dim"}" data-do="allow">✓ Approve${waiting ? ` <span class="cck-badge">${waiting}</span>` : ""}</button>
         <button class="cck-act deny${waiting ? "" : " dim"}" data-do="deny">✕ Reject</button>
         <button class="cck-act new${c.launch ? "" : " dim"}" data-do="new">＋ New</button>`;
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
})();
