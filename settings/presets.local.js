/* Dockly LOCAL settings extension (git-ignored like the other *.local.* files, force-added to this fork).
   Settings already loads this file (before settings.js). It adds a "Big preview": the Live preview phone pops out
   large in the middle of the screen, landscape or upright, and keeps showing unsaved edits as you make them
   (it is the same preview iframe, just enlarged, so settings.js keeps feeding it). */
(function () {
  const css = `
  .lp-bigbtn { margin-left: 8px; font-size: 12px; padding: 3px 9px; border-radius: 8px; cursor: pointer;
    border: 1px solid rgba(255,255,255,.16); background: rgba(255,255,255,.06); color: inherit; vertical-align: middle; }
  .lp-bigbtn:hover { background: rgba(120,160,255,.18); border-color: rgba(120,160,255,.45); }
  #lpShade, #lpBar { display: none; }
  body.lp-big #lpShade { display: block; position: fixed; inset: 0; z-index: 900; background: rgba(3,5,10,.82); backdrop-filter: blur(3px); }
  /* the sticky sidebar is its own stacking layer: lift it over the shade and hide everything in it but the phone */
  body.lp-big .side.right { z-index: 901; background: transparent; border-color: transparent; box-shadow: none; }
  body.lp-big .side.right > :not(.phone) { visibility: hidden; }
  body.lp-big .phone { position: fixed; z-index: 901; left: 50%; top: calc(50% + 28px); transform: translate(-50%, -50%);
    width: min(92vw, calc((100vh - 150px) * 780 / 360)); margin: 0; box-shadow: 0 30px 90px rgba(0,0,0,.7); }
  body.lp-big .phone.portrait { width: min(92vw, calc((100vh - 170px) * 360 / 780 + 24px)); }
  body.lp-big #lpBar { display: flex; position: fixed; z-index: 902; top: 18px; left: 50%; transform: translateX(-50%);
    align-items: center; gap: 10px; padding: 8px 10px; border-radius: 14px; white-space: nowrap;
    background: rgba(16,21,34,.96); border: 1px solid rgba(255,255,255,.12); box-shadow: 0 10px 30px rgba(0,0,0,.5); font-size: 13px; }
  #lpBar .lp-grp { display: flex; gap: 4px; }
  #lpBar button { padding: 6px 12px; border-radius: 9px; border: 1px solid rgba(255,255,255,.12); background: rgba(255,255,255,.05); color: #e9eefb; cursor: pointer; font: inherit; }
  #lpBar button.on { background: rgba(110,150,255,.28); border-color: rgba(110,150,255,.6); }
  #lpBar .lp-sep { width: 1px; align-self: stretch; background: rgba(255,255,255,.12); }
  #lpBar .lp-note { opacity: .6; font-size: 12px; }
  #lpBar .lp-x { font-weight: 700; }`;

  function setup() {
    const seg = document.getElementById("orientSeg"), phone = document.querySelector(".phone");
    if (!seg || !phone || document.getElementById("lpBar")) return;
    const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

    const btn = document.createElement("button");
    btn.className = "lp-bigbtn"; btn.type = "button"; btn.textContent = "⤢ Big preview"; btn.title = "Show the live preview large (Esc to close)";
    seg.insertAdjacentElement("afterend", btn);

    const shade = document.createElement("div"); shade.id = "lpShade";
    const bar = document.createElement("div"); bar.id = "lpBar";
    document.body.append(shade, bar);

    // the bar mirrors Settings' own page chips + orientation switch and simply clicks them, so everything stays in sync
    const drawBar = () => {
      const chips = [...document.querySelectorAll("#pageChips .chip")];
      const port = phone.classList.contains("portrait");
      bar.innerHTML =
        `<span class="lp-grp">${chips.map((c, i) => `<button data-pg="${i}" class="${c.classList.contains("on") ? "on" : ""}">${c.textContent.replace(/[<>&]/g, "")}</button>`).join("")}</span>
         <span class="lp-sep"></span>
         <span class="lp-grp"><button data-or="land" class="${port ? "" : "on"}" title="Landscape">▭ Lying down</button><button data-or="port" class="${port ? "on" : ""}" title="Portrait">▯ Upright</button></span>
         <span class="lp-sep"></span>
         <span class="lp-note">Unsaved edits show live</span>
         <button class="lp-x" title="Close (Esc)">✕</button>`;
    };
    bar.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.pg != null) { const c = document.querySelectorAll("#pageChips .chip")[+b.dataset.pg]; if (c) c.click(); }
      else if (b.dataset.or) { const o = seg.querySelector(`button[data-v="${b.dataset.or}"]`); if (o) o.click(); }
      else if (b.classList.contains("lp-x")) close();
      setTimeout(drawBar, 0);
    });
    // keep the bar right when pages are renamed / added / switched in the editor underneath
    new MutationObserver(() => { if (document.body.classList.contains("lp-big")) drawBar(); })
      .observe(document.getElementById("pageChips"), { childList: true, subtree: true, attributes: true });

    const refit = () => window.dispatchEvent(new Event("resize"));   // settings.js re-scales the iframe on resize
    const open = () => { document.body.classList.add("lp-big"); drawBar(); requestAnimationFrame(refit); };
    function close() { document.body.classList.remove("lp-big"); requestAnimationFrame(refit); }
    btn.onclick = open;
    shade.onclick = close;
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("lp-big")) close(); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", setup); else setup();
})();


/* ---- Preview at MY phone's exact size ----
   Dockly's preview renders a generic phone (800x360 lying down, 360x760 upright). This OnePlus runs the panel
   fullscreen at 360x780 CSS px (measured on the phone: innerWidth/innerHeight, devicePixelRatio 3), so the preview
   is re-scaled to that after settings.js sizes it. Change PHONE if the phone (or its Display size setting) changes. */
(function () {
  const PHONE = { w: 360, h: 780 };   // upright; lying down is the same, swapped
  function fit() {
    const s = document.getElementById("screen"), f = document.getElementById("preview"), ph = document.querySelector(".phone");
    if (!s || !f || !ph || !s.clientWidth) return;
    const port = ph.classList.contains("portrait");
    const w = port ? PHONE.w : PHONE.h, h = port ? PHONE.h : PHONE.w, k = s.clientWidth / w;
    const want = { width: w + "px", height: h + "px", transform: `scale(${k})` };
    if (f.style.width !== want.width || f.style.height !== want.height || f.style.transform !== want.transform) Object.assign(f.style, want);
    const sh = `${h * k}px`; if (s.style.height !== sh) s.style.height = sh;
    s.style.aspectRatio = `${w} / ${h}`;
  }
  function setup() {
    const f = document.getElementById("preview"), s = document.getElementById("screen"), ph = document.querySelector(".phone");
    if (!f || !s || !ph) return;
    // settings.js re-applies its own sizes on resize / rotate; put ours back right after (fit() only writes when different, so no loop)
    new MutationObserver(fit).observe(f, { attributes: true, attributeFilter: ["style"] });
    new MutationObserver(fit).observe(ph, { attributes: true, attributeFilter: ["class"] });
    if (window.ResizeObserver) new ResizeObserver(fit).observe(s);
    window.addEventListener("resize", () => requestAnimationFrame(fit));
    fit();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", setup); else setup();
})();
