/* ═══════════════════════════════════════════════════════════════════════
   Canto kit — two small things every CantoWork page shares.

   1. Icons. One quiet line-icon set (24px grid, 1.75 stroke, currentColor)
      so page headers, tiles and chips never fall back to emoji.
        <span data-ico="zap"></span>      → filled with the SVG on load
        CantoIcon("zap")                  → the SVG markup, for JS templates
   2. Dropdowns. Every native <select> keeps working as before (value,
      change events, page CSS for the closed control), but its popup is
      replaced by the same glass menu the rest of the app uses.
      Opt out with <select data-native>.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
(function () {
  if (window.CantoIcon) return;

  /* ── 1. icons ─────────────────────────────────────────────────────── */
  const P = {
    zap: '<path d="M13 2.5 4.5 13.5H12l-1 8 8.5-11H12z"/>',
    pencil: '<path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z"/><path d="m14.5 5.5 3 3"/>',
    sparkle: '<path d="M12 3.5c.6 3.9 2.6 5.9 6.5 6.5-3.9.6-5.9 2.6-6.5 6.5-.6-3.9-2.6-5.9-6.5-6.5 3.9-.6 5.9-2.6 6.5-6.5z"/><path d="M18.5 15.5c.2 1.3.9 2 2.2 2.2-1.3.2-2 .9-2.2 2.2-.2-1.3-.9-2-2.2-2.2 1.3-.2 2-.9 2.2-2.2z"/>',
    folder: '<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    send: '<path d="M21 3 10.5 13.5"/><path d="M21 3 14.5 21l-4-7.5L3 9.5z"/>',
    cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9.5 9.5h5v5h-5zM9 2.5V6M15 2.5V6M9 18v3.5M15 18v3.5M2.5 9H6M2.5 15H6M18 9h3.5M18 15h3.5"/>',
    pause: '<rect x="6.5" y="5" width="3.5" height="14" rx="1"/><rect x="14" y="5" width="3.5" height="14" rx="1"/>',
    alert: '<path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.2h.01"/>',
    plug: '<path d="M9 2.5V7M15 2.5V7"/><path d="M6 7h12v3.5a6 6 0 0 1-12 0z"/><path d="M12 16.5v5"/>',
    mail: '<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m3.5 7 8.5 6 8.5-6"/>',
    clock: '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M5 3 2.5 5.5M19 3l2.5 2.5"/>',
    book: '<path d="M4 4.5A1.5 1.5 0 0 1 5.5 3H19v15H5.5A1.5 1.5 0 0 0 4 19.5z"/><path d="M4 19.5A1.5 1.5 0 0 0 5.5 21H19v-3"/><path d="M8.5 7.5h6"/>',
    scan: '<path d="M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16"/><circle cx="12" cy="10.5" r="2.5"/><path d="M8 16.5c.8-1.6 2.2-2.5 4-2.5s3.2.9 4 2.5"/>',
    shield: '<path d="M12 2.5 4.5 5.5v6c0 4.8 3.2 8.4 7.5 10 4.3-1.6 7.5-5.2 7.5-10v-6z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
    key: '<circle cx="8" cy="15.5" r="4"/><path d="m11 12.5 9-9M16.5 7l2.5 2.5M14.5 9l2 2"/>',
    check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    x: '<path d="M6 6l12 12M18 6 6 18"/>',
    calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    cloud: '<path d="M7 18.5a4.5 4.5 0 0 1-.6-9A6 6 0 0 1 18 10a4 4 0 0 1-.5 8.5z"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/>',
    film: '<rect x="3.5" y="4" width="17" height="16" rx="2.5"/><path d="M7.5 4v16M16.5 4v16M3.5 9h4M3.5 15h4M16.5 9h4M16.5 15h4"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v2.2M12 19.3v2.2M4.6 4.6l1.6 1.6M17.8 17.8l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.6 19.4l1.6-1.6M17.8 6.2l1.6-1.6"/>',
    wand: '<path d="m4 20 10.5-10.5M14.5 9.5l2-2M15 4v2M20 9h-2M18.5 5.5l-1.4 1.4M10 4.5l.6 1.4M19.5 14l-1.4-.6"/>',
    history: '<path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1L3.5 8.5"/><path d="M3.5 4v4.5H8M12 8v4.5l3 2"/>',
    bell: '<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z"/><path d="M10 21h4"/>',
    user: '<circle cx="12" cy="8.5" r="4"/><path d="M4.5 20.5c1.3-3.6 4-5.5 7.5-5.5s6.2 1.9 7.5 5.5"/>',
    users: '<circle cx="9" cy="9" r="3.5"/><path d="M2.5 20c1-3.2 3.4-5 6.5-5s5.5 1.8 6.5 5"/><path d="M15.5 5.6a3.5 3.5 0 0 1 0 6.8M18 15.3c1.7.6 2.9 2.2 3.5 4.7"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.7 5.6 3.7 9s-1.2 6.4-3.7 9c-2.5-2.6-3.7-5.6-3.7-9S9.5 5.6 12 3z"/>',
    chart: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
    music: '<path d="M9 18V5.5l11-2V16"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
    party: '<path d="m4 20 4.5-12 7.5 7.5z"/><path d="M14 4.5c0 1.5 1 2 2 2M19.5 9c-1.5 0-2 1-2 2M18 3.5l.5 1M21 6l-1 .3"/>',
    bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    cap: '<path d="M2.5 9.5 12 5l9.5 4.5L12 14z"/><path d="M6.5 11.5V16c1.5 1.5 3.4 2.2 5.5 2.2s4-.7 5.5-2.2v-4.5M21.5 9.5V15"/>',
    briefcase: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
    flask: '<path d="M9.5 3h5M10 3v6L4.8 18.2A1.9 1.9 0 0 0 6.5 21h11a1.9 1.9 0 0 0 1.7-2.8L14 9V3"/><path d="M7 15h10"/>',
    play: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9.2 5 2.8-5 2.8z"/>',
    chevron: '<path d="m6 9 6 6 6-6"/>',
  };
  function CantoIcon(name, cls) {
    return `<svg class="cw-i${cls ? " " + cls : ""}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[name] || P.sparkle}</svg>`;
  }
  CantoIcon.has = (n) => !!P[n];
  window.CantoIcon = CantoIcon;

  function hydrate(root) {
    (root || document).querySelectorAll("[data-ico]").forEach((el) => {
      if (el.dataset.icoDone === el.dataset.ico) return;
      el.innerHTML = CantoIcon(el.dataset.ico);
      el.dataset.icoDone = el.dataset.ico;
    });
  }
  CantoIcon.hydrate = hydrate;

  /* ── 2. dropdowns ─────────────────────────────────────────────────── */
  const css = `
.cw-sel-pop { position: fixed; z-index: 2147483000; min-width: 180px; max-width: min(420px, calc(100vw - 16px)); max-height: min(340px, 60vh);
  overflow-y: auto; padding: 6px; border-radius: 14px; font: 13.5px/1.35 var(--sans, "Inter", system-ui, sans-serif); color: var(--ink-2, #3a3a44);
  background-color: var(--card, #fff); background-image: var(--g-pop, none);
  box-shadow: inset 0 1px 0 var(--g-hi, rgba(255,255,255,.9)), inset 0 0 0 1px var(--g-edge, rgba(22,22,27,.09)), var(--g-float, 0 24px 60px -24px rgba(22,22,27,.3));
  animation: cw-sel-in .14s cubic-bezier(.2,.8,.2,1); outline: none; scrollbar-width: thin; scrollbar-color: var(--line-2, rgba(128,128,140,.35)) transparent; }
.cw-sel-pop.up { animation-name: cw-sel-up; }
@keyframes cw-sel-in { from { opacity: 0; transform: translateY(-4px) scale(.985); } }
@keyframes cw-sel-up { from { opacity: 0; transform: translateY(4px) scale(.985); } }
.cw-sel-opt { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 34px; padding: 7px 10px; border-radius: 9px; cursor: pointer; user-select: none; }
.cw-sel-opt span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cw-sel-opt .cw-i { width: 15px; height: 15px; flex: none; color: var(--iris, #6b5cff); visibility: hidden; }
.cw-sel-opt.on { color: var(--ink, #16161b); font-weight: 500; }
.cw-sel-opt.on .cw-i { visibility: visible; }
.cw-sel-opt.act { color: var(--ink, #16161b); background: var(--g-sel, var(--hover, rgba(22,22,27,.05))); box-shadow: inset 0 1px 0 var(--g-hi, transparent), inset 0 0 0 1px var(--g-edge, transparent); }
.cw-sel-opt.dis { opacity: .4; cursor: default; }
.cw-sel-grp { padding: 8px 10px 4px; font-size: 12px; font-weight: 500; color: var(--faint, #9b9ba5); }
.cw-sel-grp:first-child { padding-top: 4px; }
.cw-sel-sep { height: 1px; margin: 5px 4px; background: var(--line, rgba(22,22,27,.08)); }
.cw-sel-empty { padding: 10px; color: var(--faint, #9b9ba5); font-size: 13px; }`;
  function addCss() {
    if (document.getElementById("cw-sel-css")) return;
    const s = document.createElement("style");
    s.id = "cw-sel-css";
    s.textContent = css;
    (document.head || document.documentElement).appendChild(s);
  }

  let pop = null, cur = null, items = [], active = -1, typed = "", typedAt = 0;
  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const usable = (s) => s && s.tagName === "SELECT" && !s.multiple && !(s.size > 1) && !s.disabled && !s.hasAttribute("data-native");

  function close(refocus) {
    if (!pop) return;
    pop.remove();
    pop = null;
    const s = cur;
    cur = null;
    items = [];
    if (refocus && s) s.focus({ preventScroll: true });
  }

  function setActive(i, scroll, step) {
    if (!items.length) return;
    let n = i;
    step = step || (i >= active ? 1 : -1);
    while (n >= 0 && n < items.length && items[n].disabled) n += step;
    if (n < 0 || n >= items.length) return;
    pop.querySelectorAll(".cw-sel-opt.act").forEach((el) => el.classList.remove("act"));
    active = n;
    items[n].el.classList.add("act");
    if (scroll) items[n].el.scrollIntoView({ block: "nearest" });
  }

  function choose(i) {
    const it = items[i];
    if (!it || it.disabled || !cur) return;
    const s = cur;
    close(true);
    if (s.selectedIndex !== it.index) {
      s.selectedIndex = it.index;
      s.dispatchEvent(new Event("input", { bubbles: true }));
      s.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }

  function open(s) {
    addCss();
    close(false);
    cur = s;
    pop = document.createElement("div");
    pop.className = "cw-sel-pop";
    pop.setAttribute("role", "listbox");
    items = [];
    let html = "", prevGroup = null;
    [...s.options].forEach((o, index) => {
      if (o.hidden) return;
      const g = o.parentElement && o.parentElement.tagName === "OPTGROUP" ? o.parentElement : null;
      if (g !== prevGroup) {
        if (g) html += `<div class="cw-sel-grp">${esc(g.label)}</div>`;
        else if (prevGroup) html += '<div class="cw-sel-sep"></div>';
        prevGroup = g;
      }
      const dis = o.disabled || (g && g.disabled);
      html += `<div class="cw-sel-opt${index === s.selectedIndex ? " on" : ""}${dis ? " dis" : ""}" role="option" data-k="${items.length}"${index === s.selectedIndex ? ' aria-selected="true"' : ""}>`
        + `<span>${esc(o.label || o.text)}</span>${CantoIcon("check")}</div>`;
      items.push({ index, disabled: !!dis, text: (o.label || o.text).toLowerCase() });
    });
    pop.innerHTML = html || '<div class="cw-sel-empty">Nothing to choose yet</div>';
    pop.querySelectorAll(".cw-sel-opt").forEach((el) => { items[+el.dataset.k].el = el; });
    document.body.appendChild(pop);

    const r = s.getBoundingClientRect();
    pop.style.minWidth = Math.max(180, Math.round(r.width)) + "px";
    const pw = pop.offsetWidth, ph = pop.offsetHeight;
    let left = Math.min(r.left, innerWidth - pw - 8);
    let top = r.bottom + 6;
    if (top + ph > innerHeight - 8 && r.top - ph - 6 > 8) { top = r.top - ph - 6; pop.classList.add("up"); }
    else if (top + ph > innerHeight - 8) top = Math.max(8, innerHeight - ph - 8);
    pop.style.left = Math.max(8, left) + "px";
    pop.style.top = top + "px";

    active = -1;
    const selK = items.findIndex((it) => it.index === s.selectedIndex);
    setActive(selK >= 0 ? selK : 0, true, 1);
    pop.addEventListener("mousemove", (e) => {
      const el = e.target.closest(".cw-sel-opt");
      if (el && +el.dataset.k !== active && !items[+el.dataset.k].disabled) setActive(+el.dataset.k, false);
    });
    pop.addEventListener("mousedown", (e) => e.preventDefault());
    pop.addEventListener("click", (e) => {
      const el = e.target.closest(".cw-sel-opt");
      if (el) choose(+el.dataset.k);
    });
  }

  document.addEventListener("mousedown", (e) => {
    if (pop && pop.contains(e.target)) return;
    const s = e.target.closest && e.target.closest("select");
    if (e.button !== 0 || !usable(s)) { close(false); return; }
    e.preventDefault();
    if (cur === s) { close(true); return; }
    s.focus({ preventScroll: true });
    open(s);
  }, true);

  document.addEventListener("keydown", (e) => {
    const s = e.target;
    if (pop && cur) {
      const k = e.key;
      if (k === "Escape" || k === "Tab") { if (k === "Escape") { e.preventDefault(); e.stopPropagation(); } close(k === "Escape"); return; }
      if (k === "ArrowDown") { e.preventDefault(); setActive(Math.min(items.length - 1, active + 1), true, 1); return; }
      if (k === "ArrowUp") { e.preventDefault(); setActive(Math.max(0, active - 1), true, -1); return; }
      if (k === "Home") { e.preventDefault(); setActive(0, true, 1); return; }
      if (k === "End") { e.preventDefault(); setActive(items.length - 1, true, -1); return; }
      if (k === "Enter" || k === " ") { e.preventDefault(); choose(active); return; }
      if (k.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const now = Date.now();
        typed = (now - typedAt < 700 ? typed : "") + k.toLowerCase();
        typedAt = now;
        const hit = items.findIndex((it) => !it.disabled && it.text.startsWith(typed));
        if (hit >= 0) setActive(hit, true, 1);
        e.preventDefault();
      }
      return;
    }
    if (usable(s) && (e.key === " " || e.key === "Enter" || (e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp")) || e.key === "F4")) {
      e.preventDefault();
      open(s);
    }
  }, true);

  addEventListener("resize", () => close(false));
  addEventListener("blur", () => close(false));
  document.addEventListener("scroll", (e) => { if (pop && !pop.contains(e.target)) close(false); }, true);

  /* ── boot ─────────────────────────────────────────────────────────── */
  const boot = () => {
    addCss();
    hydrate(document);
    new MutationObserver((muts) => {
      for (const m of muts) for (const n of m.addedNodes) if (n.nodeType === 1 && (n.hasAttribute("data-ico") || n.querySelector("[data-ico]"))) { hydrate(n.parentNode || n); return; }
    }).observe(document.body, { childList: true, subtree: true });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
