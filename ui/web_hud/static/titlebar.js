/* The app's own title bar (desktop app, Windows): the native title strip is removed
   (utils/titlebar.py), so the top bar here holds minimise / maximise / close, its empty
   space drags the window (double-click maximises), and a thin top edge resizes it. */
(() => {
  const NO_DRAG = "button, a, input, textarea, select, label, [contenteditable], [role=button], [role=tab], .pill, .biz-pill, .rec-pill, .crumb b, .title-edit, .menu";
  const svg = (d) => `<svg viewBox="0 0 12 12" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.1" stroke-linecap="round">${d}</svg>`;
  const ICON = {
    min: svg('<path d="M1.5 6h9"/>'),
    max: svg('<rect x="1.75" y="1.75" width="8.5" height="8.5" rx="1.6"/>'),
    restore: svg('<rect x="1.75" y="3.5" width="6.75" height="6.75" rx="1.4"/><path d="M3.75 3.5V2.9c0-.7.5-1.15 1.15-1.15h4.2c.7 0 1.15.5 1.15 1.15v4.2c0 .7-.45 1.15-1.15 1.15h-.6"/>'),
    close: svg('<path d="M2 2l8 8M10 2l-8 8"/>'),
  };
  let api = null, isMax = false;

  const css = `
    body.cw-own-title .topbar { padding-right: 0; }
    .cw-winbtns { display: flex; align-items: stretch; align-self: stretch; margin-left: 6px; }
    .cw-winbtns button { width: 46px; border: 0; background: none; color: var(--ink-2, #444); display: grid;
      place-items: center; cursor: default; border-radius: 0; transition: background .12s, color .12s; }
    .cw-winbtns button:hover { background: var(--hover, rgba(0,0,0,.06)); color: var(--ink, #111); }
    .cw-winbtns button.cw-close:hover { background: #e81123; color: #fff; }
    .cw-winbtns button:active { filter: brightness(.92); }
    body.cw-own-title .sb-top { -webkit-user-select: none; user-select: none; }
    .cw-edge { position: fixed; z-index: 2147483000; }
    .cw-edge.top { left: 8px; right: 8px; top: 0; height: 4px; cursor: ns-resize; }
    .cw-edge.topleft { left: 0; top: 0; width: 8px; height: 8px; cursor: nwse-resize; }
    .cw-edge.topright { right: 0; top: 0; width: 8px; height: 8px; cursor: nesw-resize; }
    body.cw-max .cw-edge { display: none; }`;

  function paintMax() {
    document.body.classList.toggle("cw-max", isMax);
    const b = document.querySelector(".cw-winbtns .cw-max");
    if (b) { b.innerHTML = isMax ? ICON.restore : ICON.max; b.title = isMax ? "Restore down" : "Maximize"; }
  }
  async function refresh() {
    try { const i = await api.win_info(); isMax = !!(i && i.max); paintMax(); } catch (e) { /* closing */ }
  }

  function dragFrom(el) {
    if (!el) return;
    el.addEventListener("mousedown", (e) => {
      if (e.button !== 0 || e.detail > 1 || e.target.closest(NO_DRAG)) return;
      e.preventDefault();
      api.win_drag();
    });
    el.addEventListener("dblclick", (e) => {
      if (e.target.closest(NO_DRAG)) return;
      api.win_max().then(() => setTimeout(refresh, 250));
    });
  }

  async function setup() {
    api = window.pywebview && window.pywebview.api;
    if (!api || !api.win_info) return;
    let info = null;
    for (let i = 0; i < 12; i++) {             // the window drops its title strip as it's shown: wait for it
      try { info = await api.win_info(); } catch (e) { return; }
      if (info && info.own) break;
      await new Promise((r) => setTimeout(r, 400));
    }
    if (!info || !info.own) {                    // not yet (a window started hidden): check again when it's shown
      window.addEventListener("focus", setup, { once: true });
      return;
    }
    if (document.body.classList.contains("cw-own-title")) return;
    isMax = !!info.max;
    const st = document.createElement("style");
    st.textContent = css;
    document.head.appendChild(st);
    document.body.classList.add("cw-own-title");

    const bar = document.getElementById("topbar");
    if (bar && !bar.querySelector(".cw-winbtns")) {
      const box = document.createElement("div");
      box.className = "cw-winbtns";
      box.innerHTML = `<button class="cw-min" title="Minimize" aria-label="Minimize">${ICON.min}</button>
        <button class="cw-max" aria-label="Maximize">${ICON.max}</button>
        <button class="cw-close" title="Close" aria-label="Close">${ICON.close}</button>`;
      box.querySelector(".cw-min").onclick = () => api.win_min();
      box.querySelector(".cw-max").onclick = () => api.win_max().then(() => setTimeout(refresh, 250));
      box.querySelector(".cw-close").onclick = () => api.win_close();
      bar.appendChild(box);
    }
    dragFrom(bar);
    dragFrom(document.querySelector(".sb-top"));
    for (const edge of ["top", "topleft", "topright"]) {
      const d = document.createElement("div");
      d.className = `cw-edge ${edge}`;
      d.addEventListener("mousedown", (e) => { if (e.button === 0) { e.preventDefault(); api.win_resize(edge); } });
      document.body.appendChild(d);
    }
    paintMax();
    let t = 0;
    window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(refresh, 120); });
  }

  if (window.pywebview && window.pywebview.api) setup();
  else window.addEventListener("pywebviewready", setup, { once: true });
})();
