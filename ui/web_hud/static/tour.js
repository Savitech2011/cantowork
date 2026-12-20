/* ═══════════════════════════════════════════════════════════════════════
   CantoWork onboarding tour.
   First time a person gets into the app, a small card walks them round the
   interface: everything else dims and the part being described is cut out
   of the shade and outlined. Next / Skip / Back on every step, Esc ends it.
   Help → "Show me around" replays it; Help → "Tour steps" (also on
   right-click of the ☰ button) lists every step so anyone stuck can jump
   straight to the one they need.
   Loaded after app.js and uses its globals ($, S, api, go, prefs, icon, esc).
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
(() => {
  ICONS.compass = '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5z"/>';
  ICONS.listChecks = '<path d="m3 6 1.5 1.5L7 5M3 12l1.5 1.5L7 11M3 18l1.5 1.5L7 17M11 6h10M11 12h10M11 18h10"/>';

  const composerPart = (sel) => () => document.querySelector(`#home-composer ${sel}`);
  const visible = (el) => {
    if (!el || el.closest(".hidden")) return false;
    const r = el.getBoundingClientRect();
    return r.width > 2 && r.height > 2;
  };

  /* every step: target() → element to spotlight (none = centred card),
     prep() runs first so the target exists and is on screen */
  const STEPS = [
    {
      id: "welcome", title: () => `Welcome to CantoWork${firstName() ? ", " + firstName() : ""}`,
      body: "Here's a one-minute look around so you know where everything lives. Skip any step, or end the tour whenever you like.",
      mascot: "echo", pose: "wave",
    },
    {
      id: "provider", title: "Connect an AI provider first",
      body: "CantoWork needs a model to think with. Add a free OpenRouter or Gemini key here. It's stored on this computer only.",
      target: () => $("setup-callout"), onlyIfVisible: true,
    },
    {
      id: "composer", title: "Ask for anything here",
      body: "Type what you want done in plain words: research, emails, a video, a website, a spreadsheet. Press Enter to send. Shift Enter adds a new line.",
      target: () => $("home-composer"),
    },
    {
      id: "plus", title: "Files, agent teams and quick actions",
      body: "Attach files (or drop them on the box), start an agent collaboration so several agents debate the answer, or pick a ready-made action.",
      target: composerPart('[data-act="plus"]'), pad: 6,
    },
    {
      id: "model", title: "Choose the model and effort",
      body: "Effort sets how hard CantoWork works on a request. The model picker switches which AI does the thinking. If one fails, CantoWork falls back to the next automatically.",
      target: () => {
        const a = composerPart('[data-act="effort"]')(), b = composerPart('[data-act="model"]')();
        return a && b ? [a, b] : a || b;
      }, pad: 6,
    },
    {
      id: "voice", title: "Talk instead of typing",
      body: "The mic dictates into the box. The wave button starts a voice chat, where you talk with CantoWork out loud.",
      target: () => {
        const a = composerPart('[data-act="mic"]')(), b = composerPart('[data-act="send"]')();
        return a && b ? [a, b] : a || b;
      }, pad: 6,
    },
    {
      id: "chats", title: "Your chats are saved here",
      body: "Every conversation is kept on this computer and listed under Chats, newest first. Click one to pick up where you left off. Use the ⋯ next to a chat to rename, pin or delete it.",
      target: () => document.querySelector('.sb-group[data-group="chats"]'),
      prep: () => openGroup("chats"), sidebar: true,
    },
    {
      id: "new-chat", title: "Start fresh any time",
      body: "New chat clears the slate for a new task. Shortcut: Ctrl N.",
      target: () => $("new-chat"), sidebar: true,
    },
    {
      id: "search", title: "Find any old chat",
      body: "Search looks through all your saved chats and jumps around the app. Shortcut: Ctrl K.",
      target: () => $("open-search"), sidebar: true,
    },
    {
      id: "workspace", title: "Your workspace",
      body: "Agents, automations, files, plugins and the other tools that work for you in the background live here.",
      target: () => document.querySelector('.sb-group[data-group="workspace"]'),
      prep: () => openGroup("workspace"), sidebar: true,
    },
    {
      id: "studios", title: "Studios",
      body: "Focused spaces for creative work, like video and notebooks. They open right inside CantoWork.",
      target: () => document.querySelector('.sb-group[data-group="studio"]'),
      prep: () => openGroup("studio"), sidebar: true,
    },
    {
      id: "products", title: "Switch products",
      body: "Jump between CantoWork, CantoCode for coding and Canto Design for visuals. Each keeps its own work.",
      target: () => $("products"), sidebar: true, pad: 4,
    },
    {
      id: "menu", title: "The menu and help",
      body: "Click ☰ (or press Alt) for File, View, Developer and Help. Stuck later? Right-click ☰ to jump straight to Help, where Tour steps lists everything shown here.",
      target: () => $("am-btn"), sidebar: true, pad: 6,
    },
    {
      id: "account", title: "Your account and settings",
      body: "Your account, the desktop pet, light or dark mode, and Settings are here. Settings is also where you add keys and change voice.",
      target: () => $("me-btn")?.closest(".sb-foot") || $("me-btn"), sidebar: true, pad: 4,
    },
    {
      id: "pet-helper", title: "Ask about anything on your screen",
      body: "In any app, hold Ctrl + Win and ask out loud — your pet looks at your screen, answers, and can point at the buttons to click. Hold Ctrl + Win + Alt to dictate text wherever your cursor is. Change it in Settings → Pet.",
      mascot: "tempo", pose: "wave",
    },
    {
      id: "done", title: "You're all set",
      body: "Try asking CantoWork for something real. If you need this tour again, open ☰ → Help → Show me around.",
      mascot: "tempo", pose: "wave", last: true,
    },
  ];

  /* ── helpers ─────────────────────────────────────────────────────────── */
  function firstName() { return (S.account?.name || "").split(" ")[0] || ""; }
  function userKey() { return String(S.account?.id || S.account?.email || S.user || "local"); }
  const DONE_KEY = () => "tourDone:" + userKey();
  const SEEN_KEY = () => "tourSeen:" + userKey();
  function seen() { return new Set(prefs.get(SEEN_KEY(), [])); }
  function markSeen(id) { const s = seen(); s.add(id); prefs.set(SEEN_KEY(), [...s]); }
  function openGroup(name) {
    const g = document.querySelector(`.sb-group[data-group="${name}"]`);
    if (g?.classList.contains("closed")) g.querySelector(".sb-label")?.click();
  }
  let sbState = null;     // what we changed about the sidebar, so we can put it back
  function showSidebar() {
    const app = $("app");
    if (innerWidth <= 980) {
      if (!app.classList.contains("sb-open")) { app.classList.add("sb-open"); sbState = sbState || "open"; }
    } else if (app.classList.contains("sb-collapsed")) {
      app.classList.remove("sb-collapsed"); $("sb-expand").classList.add("hidden"); sbState = sbState || "collapsed";
    }
  }
  function restoreSidebar() {
    const app = $("app");
    if (sbState === "open") app.classList.remove("sb-open");
    if (sbState === "collapsed") { app.classList.add("sb-collapsed"); $("sb-expand").classList.remove("hidden"); }
    sbState = null;
  }
  /* bring a part into view by scrolling only its vertical scroll container
     (scrollIntoView also shifts overflow:hidden ancestors sideways) */
  function reveal(el) {
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const oy = getComputedStyle(p).overflowY;
      if (!/(auto|scroll)/.test(oy) || p.scrollHeight <= p.clientHeight) continue;
      const pr = p.getBoundingClientRect(), r = el.getBoundingClientRect();
      if (r.top < pr.top) p.scrollTop -= pr.top - r.top + 8;
      else if (r.bottom > pr.bottom) p.scrollTop += Math.min(r.bottom - pr.bottom + 8, r.top - pr.top - 8);
      break;
    }
  }
  const val = (v) => (typeof v === "function" ? v() : v);
  function targetsOf(step) {
    if (!step.target) return [];
    const t = step.target();
    return (Array.isArray(t) ? t : [t]).filter(visible);
  }
  function usable(step) {
    if (!step.target) return true;
    return targetsOf(step).length > 0;
  }

  /* ── overlay ─────────────────────────────────────────────────────────── */
  let ui = null, idx = 0, order = STEPS, single = false, raf = 0, lastRect = "";

  function build() {
    const root = document.createElement("div");
    root.className = "tour";
    root.setAttribute("role", "dialog");
    root.setAttribute("aria-modal", "true");
    root.setAttribute("aria-labelledby", "tour-title");
    root.innerHTML = `
      <div class="tour-shade" aria-hidden="true"></div>
      <div class="tour-catch"></div>
      <div class="tour-hole"></div>
      <div class="tour-card" tabindex="-1">
        <button class="icon-btn tour-x" data-t="end" title="End tour (Esc)" aria-label="End tour">${icon("x", "sm")}</button>
        <div class="tour-head">
          <div class="mascot tour-mascot" data-mascot="echo" data-pose="idle"></div>
          <div class="tour-count"></div>
        </div>
        <h4 id="tour-title"></h4>
        <p class="tour-body"></p>
        <div class="tour-dots" aria-hidden="true"></div>
        <div class="tour-actions">
          <button class="btn btn-ghost btn-sm" data-t="back">Back</button>
          <div class="spacer"></div>
          <button class="btn btn-ghost btn-sm" data-t="skip">Skip</button>
          <button class="btn btn-primary btn-sm" data-t="next">Next</button>
        </div>
      </div>`;
    document.body.appendChild(root);
    root.addEventListener("click", (e) => {
      const b = e.target.closest("[data-t]");
      if (!b) { if (e.target.classList.contains("tour-catch")) nudge(); return; }
      const t = b.dataset.t;
      if (t === "next") next(true);
      else if (t === "skip") next(false);
      else if (t === "back") back();
      else if (t === "end") end(false);
      else if (t === "list") { end(false); stepsList(); }
    });
    return {
      root, hole: root.querySelector(".tour-hole"), shade: root.querySelector(".tour-shade"), card: root.querySelector(".tour-card"),
      title: root.querySelector("#tour-title"), body: root.querySelector(".tour-body"),
      count: root.querySelector(".tour-count"), dots: root.querySelector(".tour-dots"),
      mascot: root.querySelector(".tour-mascot"),
      back: root.querySelector('[data-t="back"]'), skip: root.querySelector('[data-t="skip"]'), next: root.querySelector('[data-t="next"]'),
    };
  }
  function nudge() {   // clicked the shade: point at the card instead of silently doing nothing
    ui.card.classList.remove("nudge"); void ui.card.offsetWidth; ui.card.classList.add("nudge");
  }
  function onKey(e) {
    if (!ui) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); end(false); }
    else if (e.key === "ArrowRight" || (e.key === "Enter" && !e.target.closest?.("button"))) { e.preventDefault(); e.stopPropagation(); next(true); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); back(); }
  }

  function start(opts = {}) {
    if (ui) end(false, true);
    closeMenus?.();
    if (S.view !== "home") go("#/home");
    single = !!opts.single;
    order = STEPS;
    idx = Math.max(0, opts.at ? STEPS.findIndex((s) => s.id === opts.at) : 0);
    ui = build();
    document.addEventListener("keydown", onKey, true);
    addEventListener("resize", place);
    requestAnimationFrame(() => ui.root.classList.add("on"));
    setTimeout(() => show(idx, 1), S.view === "home" ? 30 : 260);
  }

  function show(i, dir) {
    // step past anything that isn't on screen (e.g. the provider callout once a key is set)
    while (i >= 0 && i < order.length) {
      const st = order[i];
      if (st.sidebar) showSidebar();
      st.prep?.();
      if (usable(st)) break;
      i += dir || 1;
    }
    if (i < 0) i = 0;
    if (i >= order.length) { end(true); return; }
    idx = i;
    const st = order[i];
    const list = order.filter((s) => s.target && usable(s));
    const pos = list.indexOf(st);
    ui.title.textContent = val(st.title);
    ui.body.textContent = val(st.body);
    ui.count.textContent = st.target ? `${pos + 1} of ${list.length}` : (st.last ? "Tour complete" : "Quick tour");
    ui.dots.innerHTML = list.map((s, j) => `<i class="${j === pos ? "on" : j < pos ? "past" : ""}"></i>`).join("");
    ui.mascot.dataset.mascot = st.mascot || "pixel";
    ui.mascot.dataset.pose = st.pose || "idle";
    window.CantoCrew?.render(ui.mascot);
    ui.back.style.visibility = i > 0 && !single ? "" : "hidden";
    ui.skip.classList.toggle("hidden", !!st.last);
    ui.skip.textContent = i === 0 ? "Skip tour" : "Skip";
    ui.next.textContent = single ? "Got it" : st.last ? "Start using CantoWork" : i === 0 ? "Show me around" : "Next";
    if (single) {
      ui.skip.textContent = "All steps"; ui.skip.dataset.t = "list"; ui.skip.classList.remove("hidden");
    } else ui.skip.dataset.t = "skip";
    ui.root.classList.toggle("centered", !st.target);
    // swap content with a small fade so moving between parts reads as one card travelling
    ui.card.classList.remove("swap"); void ui.card.offsetWidth; ui.card.classList.add("swap");
    const t = targetsOf(st)[0];
    if (t) reveal(t);
    lastRect = "";
    place();
    cancelAnimationFrame(raf);
    const track = () => { place(); shade(); raf = requestAnimationFrame(track); };  // follows layout shifts and sidebar slides
    raf = requestAnimationFrame(track);
    setTimeout(() => ui?.next.focus({ preventScroll: true }), 60);
  }

  function place() {
    if (!ui) return;
    const st = order[idx];
    const ts = targetsOf(st);
    const pad = st.pad ?? 8;
    const vw = innerWidth, vh = innerHeight;
    const cw = ui.card.offsetWidth, ch = ui.card.offsetHeight;
    if (!ts.length) {
      const key = `c${vw}x${vh}x${ch}`;
      if (key === lastRect) return;
      lastRect = key;
      ui.hole.style.cssText = `left:${vw / 2}px;top:${vh / 2}px;width:2px;height:2px;border-radius:50%`;
      ui.card.style.left = Math.round((vw - cw) / 2) + "px";
      ui.card.style.top = Math.round((vh - ch) / 2) + "px";
      ui.card.dataset.side = "center";
      return;
    }
    let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
    for (const el of ts) {
      const rc = el.getBoundingClientRect();
      l = Math.min(l, rc.left); t = Math.min(t, rc.top); r = Math.max(r, rc.right); b = Math.max(b, rc.bottom);
    }
    l = Math.max(4, l - pad); t = Math.max(4, t - pad); r = Math.min(vw - 4, r + pad); b = Math.min(vh - 4, b + pad);
    const key = [l, t, r, b, vw, vh, cw, ch].map(Math.round).join(",");
    if (key === lastRect) return;
    lastRect = key;
    const radius = Math.min(16, (b - t) / 2);
    ui.hole.style.cssText = `left:${l}px;top:${t}px;width:${r - l}px;height:${b - t}px;border-radius:${radius}px`;

    // card: right of the target, else left, below, above — whichever fits
    const gap = 16, m = 12;
    const room = { right: vw - r - gap - m, left: l - gap - m, bottom: vh - b - gap - m, top: t - gap - m };
    const prefs4 = (r - l) > vw * 0.4 ? ["bottom", "top", "right", "left"] : ["right", "left", "bottom", "top"];   // wide parts: card above/below
    let side = prefs4.find((sd) => room[sd] >= (sd === "left" || sd === "right" ? cw : ch)) || "bottom";
    let x, y;
    if (side === "right" || side === "left") {
      x = side === "right" ? r + gap : l - gap - cw;
      y = Math.min(Math.max(m, (t + b) / 2 - ch / 2), vh - ch - m);
    } else {
      x = Math.min(Math.max(m, (l + r) / 2 - cw / 2), vw - cw - m);
      y = side === "bottom" ? b + gap : t - gap - ch;
      y = Math.min(Math.max(m, y), vh - ch - m);
    }
    ui.card.style.left = Math.round(x) + "px";
    ui.card.style.top = Math.round(y) + "px";
    ui.card.dataset.side = side;
    // little arrow pointing at the target's middle
    const ax = side === "top" || side === "bottom" ? Math.min(Math.max(22, (l + r) / 2 - x), cw - 22) : null;
    const ay = side === "left" || side === "right" ? Math.min(Math.max(22, (t + b) / 2 - y), ch - 22) : null;
    ui.card.style.setProperty("--ax", ax == null ? "" : ax + "px");
    ui.card.style.setProperty("--ay", ay == null ? "" : ay + "px");
  }

  /* the dim layer: full screen minus a rounded box where the ring is right now
     (read every frame, so it rides the ring's CSS transition) */
  let lastShade = "";
  function shade() {
    if (!ui) return;
    const vw = innerWidth, vh = innerHeight;
    const h = ui.hole.getBoundingClientRect();
    const rad = Math.min(parseFloat(getComputedStyle(ui.hole).borderTopLeftRadius) || 0, h.width / 2, h.height / 2);
    const key = [h.left, h.top, h.width, h.height, rad, vw, vh].map((n) => n.toFixed(1)).join();
    if (key === lastShade) return;
    lastShade = key;
    let d = `M0 0H${vw}V${vh}H0Z`;
    if (h.width > 3 && h.height > 3) {
      const { left: x, top: y, width: w, height: hh } = h, r = rad;
      d += `M${x + r} ${y}H${x + w - r}A${r} ${r} 0 0 1 ${x + w} ${y + r}V${y + hh - r}A${r} ${r} 0 0 1 ${x + w - r} ${y + hh}`
        + `H${x + r}A${r} ${r} 0 0 1 ${x} ${y + hh - r}V${y + r}A${r} ${r} 0 0 1 ${x + r} ${y}Z`;
    }
    ui.shade.style.clipPath = `path(evenodd, "${d}")`;
  }

  function next(viewed) {
    if (!ui) return;
    const st = order[idx];
    if (viewed) markSeen(st.id);
    if (single || st.last) { end(true); return; }
    show(idx + 1, 1);
  }
  function back() { if (ui && idx > 0) show(idx - 1, -1); }

  function end(finished, silent) {
    if (!ui) return;
    cancelAnimationFrame(raf);
    document.removeEventListener("keydown", onKey, true);
    removeEventListener("resize", place);
    prefs.set(DONE_KEY(), true);           // skipping counts too: never auto-show again
    const root = ui.root;
    ui = null;
    restoreSidebar();
    if (silent) { root.remove(); return; }
    root.classList.remove("on");
    setTimeout(() => root.remove(), 260);
    if (!finished && !single) toast("Tour closed. Replay it any time from ☰ → Help → Show me around.");
    setTimeout(() => composers[0]?.focus(), 120);
  }

  /* ── Help → Tour steps: every step, jump to any of them ─────────────── */
  function stepsList() {
    const s = seen();
    const rows = STEPS.filter((st) => st.target && (!st.onlyIfVisible || usable(st)) && st.id !== "welcome")
      .map((st, i) => `<button class="tour-row${s.has(st.id) ? " seen" : ""}" data-step="${st.id}">
          <span class="tr-n">${s.has(st.id) ? icon("check", "sm") : i + 1}</span>
          <span class="tr-t"><b>${esc(val(st.title))}</b><small>${esc(val(st.body))}</small></span>
          <span class="tr-go">Show me ${icon("chevRight", "sm")}</span>
        </button>`).join("");
    const m = modal(`<h4>Tour steps</h4>
      <p>Pick any part of CantoWork and it'll be highlighted for you.</p>
      <div class="tour-list">${rows}</div>
      <div class="actions"><button class="btn btn-ghost" data-x>Close</button><button class="btn btn-primary" data-all>${icon("compass", "sm")} Take the full tour</button></div>`);
    m.el.classList.add("tour-modal");
    m.el.querySelector("[data-all]").onclick = () => { m.close(); start(); };
    m.el.querySelectorAll("[data-step]").forEach((b) => b.onclick = () => {
      m.close(); start({ at: b.dataset.step, single: true });
    });
  }

  /* ── first run: once per account, only for people with no chats yet ── */
  async function maybeAutoStart() {
    if (/[?&]tour=1\b/.test(location.search)) { setTimeout(() => start(), 600); return; }
    for (let i = 0; i < 20 && !S.user && !S.account; i++) await sleep(250);   // wait for /api/app/info
    if (prefs.get(DONE_KEY(), false)) return;
    let chats;
    try { chats = (await api("/api/chats", { timeout: 5000 })).chats || []; } catch { return; }  // offline: decide next launch
    if (chats.some((c) => c.count > 0)) { prefs.set(DONE_KEY(), true); return; }   // existing user upgrading: don't interrupt
    await sleep(700);   // let the home screen and mascots settle first
    if (!document.querySelector(".scrim, .tour") && S.view === "home") start();
  }

  window.CantoTour = { start, steps: stepsList, reset: () => { prefs.set(DONE_KEY(), false); prefs.set(SEEN_KEY(), []); } };
  window.addEventListener("DOMContentLoaded", () => setTimeout(maybeAutoStart, 400));
})();
