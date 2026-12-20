/* ═══════════════════════════════════════════════════════════════════════
   Business Builder — Canto's screen
     WM        app windows on the desk: open, focus, drag, minimise, maximise
     Cursor    Canto's cursor (and one per worker) with a status tag
     Director  turns backend events into visible work: open the app from the
               dock, move to the control the action belongs to, click, then let
               the app draw the result. The backend never waits for this — when
               events pile up the director skips the cursor travel and only
               renders, so the screen can't fall behind the real work.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const { $, h, icon, esc, APPS, DOCK, tile } = Biz;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  /* ═══ dock ═══
     Mac-style: icons near the pointer grow (the dock widens with them), the
     rest settle back with a softer ease when the pointer leaves. */
  function buildDock() {
    const dock = $("dock");
    dock.innerHTML = "";
    for (const id of DOCK) {
      if (id === "|") { dock.appendChild(h(`<span class="dock-sep"></span>`)); continue; }
      const a = APPS[id];
      const b = h(`<button class="dock-app" data-app="${id}" aria-label="${esc(a.name)} — ${esc(a.desc)}">${tile(id)}<span class="lbl">${esc(a.name)}</span><i class="open-dot"></i></button>`);
      b.onclick = () => { if (!WM.isOpen(id)) bounce(id); WM.open(id, { by: "owner" }); };
      dock.appendChild(b);
    }
    const apps = () => dock.querySelectorAll(".dock-app");
    const RANGE = 150, MAX = 0.62;
    let raf = 0, px = null;
    const paint = () => {
      raf = 0;
      if (px == null) return;
      apps().forEach((b) => {
        const r = b.getBoundingClientRect();
        const d = Math.abs(px - (r.left + r.width / 2));
        const k = Math.max(0, 1 - d / RANGE);
        b.style.setProperty("--s", (1 + MAX * (1 - Math.cos(k * Math.PI)) / 2).toFixed(3));
      });
    };
    dock.addEventListener("pointermove", (e) => {
      if (e.pointerType === "touch" || innerWidth < 680) return;
      dock.classList.remove("leaving");
      px = e.clientX;
      if (!raf) raf = requestAnimationFrame(paint);
    });
    dock.addEventListener("pointerleave", () => {
      px = null;
      dock.classList.add("leaving");
      apps().forEach((b) => b.style.setProperty("--s", "1"));
    });
  }
  function bounce(app) {
    const b = document.querySelector(`.dock-app[data-app="${app}"]`);
    if (!b) return;
    b.classList.remove("bounce"); void b.offsetWidth; b.classList.add("bounce");
    setTimeout(() => b.classList.remove("bounce"), 820);
  }
  function dockBadges() {
    const S = Biz.state || {};
    document.querySelectorAll(".dock-app").forEach((b) => {
      const app = BizApps.get(b.dataset.app);
      const n = app && app.badge ? app.badge(S) : 0;
      let badge = b.querySelector(".badge");
      if (n && !badge) { badge = document.createElement("i"); badge.className = "badge"; b.appendChild(badge); }
      if (badge) { if (n) badge.textContent = n > 99 ? "99+" : n; else badge.remove(); }
      b.classList.toggle("open", WM.isOpen(b.dataset.app));
    });
  }

  /* ═══ window manager ═══ */
  const wins = new Map();          // app -> win
  let z = 10, cascade = 0;

  const WM = {
    wins,
    isOpen(app) { const w = wins.get(app); return !!(w && !w.minimized); },
    get(app) { return wins.get(app); },

    open(app, opts = {}) {
      const def = BizApps.get(app);
      if (!def) return null;
      let w = wins.get(app);
      if (w) {
        if (w.minimized) { w.minimized = false; w.el.classList.remove("min"); w.el.style.display = ""; w.el.style.animation = "none"; void w.el.offsetWidth; w.el.style.animation = ""; }
        this.focus(w);
        if (opts.view && def.setView) def.setView(w, opts.view);
        dockBadges();
        return w;
      }
      const desk = $("desk");
      const dw = desk.clientWidth, dh = desk.clientHeight;
      const [pw, ph] = APPS[app].size || [760, 480];
      const width = Math.round(Math.min(Math.max(pw, dw * 0.8), dw - 24));
      const height = Math.round(Math.min(Math.max(ph, dh * 0.84), dh - 20));
      const left = Math.max(12, Math.round((dw - width) / 2 + (cascade % 4) * 22 - 33));
      const top = Math.max(10, Math.round((dh - height) / 2 + (cascade % 4) * 16 - 24));
      cascade++;
      const el = h(`<section class="win" data-win="${app}" role="dialog" aria-label="${esc(APPS[app].name)}">
        <header class="win-bar">
          <div class="win-ctl"><button class="c-close" title="Close" data-i="x"></button><button class="c-min" title="Minimise" data-i="minus"></button><button class="c-max" title="Maximise" data-i="plus"></button></div>
          <div class="win-title">${tile(app, "xs")}<span class="t">${esc(APPS[app].name)}</span></div>
          <div class="win-tools"></div>
        </header>
        <div class="win-body"></div>
      </section>`);
      Object.assign(el.style, { left: left + "px", top: top + "px", width: width + "px", height: height + "px" });
      // grow out of the dock icon
      const dockBtn = document.querySelector(`.dock-app[data-app="${app}"]`);
      if (dockBtn) {
        const dr = dockBtn.getBoundingClientRect(), kr = desk.getBoundingClientRect();
        el.style.setProperty("--ox", `${dr.left + dr.width / 2 - kr.left - left}px`);
        el.style.setProperty("--oy", `${height + 40}px`);
      }
      desk.appendChild(el);
      w = { app, el, body: el.querySelector(".win-body"), tools: el.querySelector(".win-tools"), titleEl: el.querySelector(".win-title .t"), def, minimized: false, view: opts.view || null, data: {} };
      wins.set(app, w);
      el.querySelector(".c-close").onclick = (e) => { e.stopPropagation(); this.close(app); };
      el.querySelector(".c-min").onclick = (e) => { e.stopPropagation(); this.minimize(app); };
      el.querySelector(".c-max").onclick = (e) => { e.stopPropagation(); el.classList.toggle("max"); };
      el.addEventListener("pointerdown", () => this.focus(w));
      drag(w);
      this.focus(w);
      this.render(w);
      this.trim(app);
      idle();
      dockBadges();
      return w;
    },

    render(w) {
      if (!w || !w.def) return;
      try { w.def.render(w, Biz.state || {}); } catch (e) { console.error(e); w.body.innerHTML = `<div class="empty"><b>Couldn't draw ${esc(APPS[w.app].name)}</b><p>${esc(e.message)}</p></div>`; }
      Biz.hydrate(w.el);
      Biz.paintAvatars(w.el);
      if (w.def.title) w.titleEl.innerHTML = w.def.title(Biz.state || {}, w);
    },
    refreshAll() {
      for (const w of wins.values()) {
        if (w.minimized || w.busy) continue;
        const a = document.activeElement;
        if (a && w.el.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) {   // owner is typing here: repaint when they leave
          if (!w.stale) { w.stale = true; a.addEventListener("blur", () => setTimeout(() => { if (w.stale && wins.get(w.app) === w) { w.stale = false; this.render(w); } }, 150), { once: true }); }
          continue;
        }
        w.stale = false;
        this.render(w);
      }
      dockBadges();
    },

    focus(w) {
      for (const o of wins.values()) o.el.classList.remove("front");
      w.el.classList.add("front");
      w.el.style.zIndex = ++z;
    },
    close(app) {
      const w = wins.get(app);
      if (!w) return;
      wins.delete(app);
      w.el.classList.add("closing");
      setTimeout(() => { w.el.remove(); idle(); }, 230);
      dockBadges();
    },
    minimize(app) {
      const w = wins.get(app);
      if (!w) return;
      w.minimized = true;
      w.el.classList.add("min");
      setTimeout(() => { if (w.minimized) w.el.style.display = "none"; idle(); }, 290);
      dockBadges();
    },
    trim(keep) {
      // keep the desk readable: at most three visible windows
      const vis = [...wins.values()].filter((w) => !w.minimized && w.app !== keep);
      while (vis.length > 2) this.minimize(vis.shift().app);
    },
    status(w, text, mood = "work") {
      if (!w) return;
      let s = w.el.querySelector(".win-status");
      if (!text) { if (s) s.remove(); return; }
      if (!s) { s = h(`<div class="win-status"></div>`); w.el.appendChild(s); }
      s.innerHTML = `${mood === "wait" ? icon("clock", "sm") : `<span class="spin" style="border-color:rgba(255,255,255,.3);border-top-color:#fff"></span>`}${esc(text)}`;
    },
    closeAll() { for (const app of [...wins.keys()]) this.close(app); },
  };

  function drag(w) {
    const bar = w.el.querySelector(".win-bar");
    bar.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button") || w.el.classList.contains("max")) return;
      const desk = $("desk").getBoundingClientRect();
      const sx = e.clientX, sy = e.clientY, ox = w.el.offsetLeft, oy = w.el.offsetTop;
      bar.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const x = Math.max(-w.el.offsetWidth + 80, Math.min(desk.width - 80, ox + ev.clientX - sx));
        const y = Math.max(0, Math.min(desk.height - 40, oy + ev.clientY - sy));
        w.el.style.left = x + "px"; w.el.style.top = y + "px";
      };
      const up = () => { bar.removeEventListener("pointermove", move); bar.removeEventListener("pointerup", up); };
      bar.addEventListener("pointermove", move);
      bar.addEventListener("pointerup", up);
    });
  }

  /* idle state of the desk */
  function idle() {
    const any = [...wins.values()].some((w) => !w.minimized);
    const S = Biz.state || {};
    $("desk-idle").classList.toggle("gone", any || !!(S.business && S.business.name));
    const dw = $("desk-widget"); if (dw) dw.classList.toggle("dim", any);
    if (typeof paintDesk === "function") setTimeout(paintDesk, 0);
  }
  function paintIdle() {
    const S = Biz.state || {};
    const shift = (S.business && S.business.shift) || {};
    const el = $("desk-idle");
    const working = shift.status === "working";
    el.innerHTML = `<span class="big-av" data-canto="${working ? "idle" : "idle"}"></span>
      <h3>${working ? "Canto is getting started…" : shift.status === "paused" ? "Canto is paused" : "Canto's desk"}</h3>
      <p>${working ? "Apps open here as Canto works. You can open any app from the dock yourself, too."
        : "When Canto works, you'll see each app open and every step it takes. Open any app from the dock to look around."}</p>`;
    Biz.paintAvatars(el);
  }

  /* ═══ desk widgets ═══ */
  const KIND = { mail: "Email", leads: "Customers", social: "Social post", ads: "Ad", build: "Website", research: "Research", docs: "Document", schedule: "Plan", image: "Picture", videos: "Video", messages: "Messages" };
  const GLOW = { mail: "rgba(69,196,250,.4)", leads: "rgba(47,208,176,.4)", social: "rgba(255,124,152,.4)", ads: "rgba(255,176,103,.45)", build: "rgba(154,143,255,.45)", docs: "rgba(253,214,98,.4)", schedule: "rgba(124,132,148,.45)" };
  let hiddenWidget = false, shownSugg = "";
  function paintDesk() {
    const S = Biz.state || {}, b = S.business || {};
    const w = $("desk-widget");
    const anyWin = [...wins.values()].some((x) => !x.minimized);
    if (b.name && !hiddenWidget) {
      w.classList.remove("hidden");
      w.classList.toggle("dim", anyWin);
      const what = b.tagline || (b.plan && b.plan.offer) || (b.profile && b.profile.offer) || "";
      w.innerHTML = `<button class="ib dw-x" title="Hide">${icon("x", "sm")}</button>
        <div class="dw-row">${Biz.logoHtml(b)}<div style="min-width:0"><small>Your business</small><b>${esc(b.name)}</b></div></div>
        ${what ? `<div class="dw-row"><span class="dw-ico">${icon("list", "sm")}</span><div style="min-width:0"><small>What it does</small><p>${esc(what)}</p></div></div>` : ""}`;
      w.querySelector(".dw-x").onclick = () => { hiddenWidget = true; paintDesk(); };
    } else w.classList.add("hidden");

    const box = $("desk-sugg");
    const sh = b.shift || {};
    const top = (S.suggestions || []).slice().sort((x, y) => (y.state === "shown") - (x.state === "shown") || y.rank - x.rank)[0];
    const show = sh.status === "waiting" && top && !running && !queue.length && !anyWin;
    if (!show) { if (!box.classList.contains("hidden")) { box.classList.add("out"); setTimeout(() => { box.classList.add("hidden"); box.classList.remove("out"); }, 280); } shownSugg = ""; return; }
    if (shownSugg === top.id && !box.classList.contains("hidden")) return;
    shownSugg = top.id;
    const app = top.app && APPS[top.app] ? top.app : "research";
    box.classList.remove("hidden", "out");
    box.style.setProperty("--glow", GLOW[app] || "rgba(91,140,255,.4)");
    box.innerHTML = `<h3>Here's where I'd go next.</h3>
      <div class="ds-art">${tile(app)}</div>
      <div class="ds-kind">${esc(KIND[app] || APPS[app].name)}</div>
      <h4>${esc(top.title)}</h4>${top.why ? `<p>${esc(top.why)}</p>` : ""}
      <div class="ds-act"><button class="btn btn-ghost lg" data-no>Not now</button><button class="btn btn-primary lg" data-yes>Explore this ${icon("arrowRight", "sm")}</button></div>`;
    box.style.animation = "none"; void box.offsetWidth; box.style.animation = "";
    box.querySelector("[data-yes]").onclick = () => BizApps.action(`/suggestions/${top.id}/explore`, {});
    box.querySelector("[data-no]").onclick = () => BizApps.action(`/suggestions/${top.id}/dismiss`, { reason: "not_now" });
  }

  /* ═══ cursors ═══ */
  class Cursor {
    constructor(id, name, color) {
      this.id = id; this.color = color;
      this.el = h(`<div class="cur hide" style="--cc:${color}">
        <svg class="arrow" viewBox="0 0 24 24"><path d="M5 2.8v16.6l4.3-4.1 2.8 6.3 2.6-1.1-2.7-6.2 5.9-.3z" fill="#fff" stroke="#14161f" stroke-width="1.4" stroke-linejoin="round"/></svg>
        <span class="tag"><i class="pulse"></i><span class="tx">Working</span></span></div>`);
      $("cursors").appendChild(this.el);
      const s = $("screen");
      this.x = s.clientWidth * 0.62; this.y = s.clientHeight * 0.45;
      this.place(this.x, this.y, 0);
      this.hideT = null;
    }
    place(x, y, ms) {
      this.el.style.setProperty("--dur", `${ms}ms`);
      this.el.style.transform = `translate(${x}px, ${y}px)`;
      this.x = x; this.y = y;
    }
    show() { clearTimeout(this.hideT); this.el.classList.remove("hide"); }
    sleepSoon(ms = 2500) { clearTimeout(this.hideT); this.hideT = setTimeout(() => this.el.classList.add("hide"), ms); }
    say(text) { this.el.querySelector(".tx").textContent = text; }
    async moveTo(x, y) {
      this.show();
      const d = Math.hypot(x - this.x, y - this.y);
      const ms = Math.round(Math.min(480, Math.max(180, d * 0.6)));   // quick: it is showing the work, not doing it by hand
      this.place(x, y, ms);
      await sleep(ms + 30);
    }
    async moveToEl(el) {
      if (!el) return;
      const s = $("screen").getBoundingClientRect(), r = el.getBoundingClientRect();
      if (!r.width) return;
      await this.moveTo(r.left - s.left + Math.min(r.width / 2, 40), r.top - s.top + Math.min(r.height / 2, 18));
    }
    async click() {
      const rp = h(`<span class="ripple" style="--cc:${this.color};left:${this.x + 4}px;top:${this.y + 3}px"></span>`);
      $("cursors").appendChild(rp);
      setTimeout(() => rp.remove(), 600);
      await sleep(170);
    }
    remove() { this.el.remove(); }
  }
  const cursors = new Map();
  function cursorFor(actor) {
    if (cursors.has(actor)) return cursors.get(actor);
    let name = "Canto", color = "#3a74ff";
    if (actor && actor.startsWith("worker:")) {
      const wid = actor.slice(7);
      const w = ((Biz.state && Biz.state.workers) || []).find((x) => x.id === wid);
      name = w ? w.name : "Helper";
      color = (w && w.color) || Biz.colorFor(wid);
    }
    const c = new Cursor(actor, name, color);
    cursors.set(actor, c);
    return c;
  }

  /* ═══ director ═══ */
  const queue = [];
  let running = false;
  const SKIP_APPS = new Set(["system", "chat", "shift", "plan", "worker", "suggest"]);

  // work done in another product (CantoWork, CantoCode, Notebook…) shows in the feed, not as Canto's cursor
  const OTHER_PRODUCTS = new Set(["cantowork", "cantocode", "notebook", "design", "meetings"]);
  function enqueue(ev) {
    if (!ev || SKIP_APPS.has(ev.app) || !APPS[ev.app] || OTHER_PRODUCTS.has(ev.actor)) return;
    queue.push(ev);
    if (!running) run();
  }
  async function run() {
    running = true;
    while (queue.length) {
      const ev = queue.shift();
      try { await play(ev, queue.length > 3 || document.hidden || !document.getElementById("view-home").classList.contains("on")); }
      catch (e) { console.error("director", e); }
    }
    running = false;
    for (const c of cursors.values()) c.sleepSoon();
    setNow(null);
    paintDesk();
  }
  async function play(ev, fast) {
    const def = BizApps.get(ev.app);
    const cur = cursorFor(ev.actor || "canto");
    const label = ev.label || "";
    if (label && ev.phase !== "done") cur.say(shortLabel(label));
    setNow(label, ev.phase);
    let w = WM.get(ev.app);
    if (!w || w.minimized) {
      if (!fast) {
        const dockBtn = document.querySelector(`.dock-app[data-app="${ev.app}"]`);
        await cur.moveToEl(dockBtn);
        dockBtn && dockBtn.classList.add("press");
        await cur.click();
        dockBtn && dockBtn.classList.remove("press");
      }
      w = WM.open(ev.app, { by: ev.actor });
      if (!fast) await sleep(380);
    } else WM.focus(w);
    if (def.view && def.setView) { const v = def.view(ev); if (v && v !== w.view) { def.setView(w, v); } }
    if (!fast) {
      const target = (def.target && def.target(ev, w)) || w.el.querySelector(`[data-act="${ev.target}"]`);
      if (target) { await cur.moveToEl(target); await cur.click(); }
    }
    if (ev.phase === "start" || ev.phase === "progress") WM.status(w, label);
    else WM.status(w, null);
    if (def.apply) def.apply(ev, w, Biz.state || {}); else WM.render(w);
    Biz.hydrate(w.el); Biz.paintAvatars(w.el);
    dockBadges();
    await sleep(fast ? 30 : ev.phase === "done" ? 520 : 300);
  }
  function shortLabel(s) { s = String(s); return s.length > 42 ? s.slice(0, 40) + "…" : s; }
  function setNow(label, phase) {
    const n = $("sb-now");
    if (!label || phase === "done" && !running) { n.innerHTML = ""; return; }
    n.innerHTML = `${phase === "done" ? icon("check", "sm") : '<span class="spin"></span>'}<span>${esc(label)}</span>`;
  }

  /* clock in the screen bar */
  function tick() {
    const d = new Date();
    $("sb-clock").textContent = d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }) + "  " + d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  function init() {
    buildDock();
    paintIdle();
    tick(); setInterval(tick, 15000);
    Biz.on("event", enqueue);
    Biz.on("state", () => { paintIdle(); idle(); WM.refreshAll(); paintDesk(); });
    Biz.on("patch", () => { WM.refreshAll(); paintDesk(); });
    $("sb-help").onclick = () => Biz.chat && Biz.chat.open();
    addEventListener("resize", () => {
      const desk = $("desk");
      for (const w of wins.values()) {
        if (w.el.offsetLeft + 80 > desk.clientWidth) w.el.style.left = Math.max(8, desk.clientWidth - w.el.offsetWidth - 8) + "px";
        if (w.el.offsetWidth > desk.clientWidth - 16) w.el.style.width = desk.clientWidth - 16 + "px";
        if (w.el.offsetHeight > desk.clientHeight - 16) w.el.style.height = desk.clientHeight - 16 + "px";
      }
    });
  }

  Biz.ws = { WM, init, enqueue, busy: () => running || queue.length > 0, dockBadges, cursorFor, paintIdle, reset() { hiddenWidget = false; shownSugg = ""; WM.closeAll(); queue.length = 0; for (const c of cursors.values()) c.remove(); cursors.clear(); } };
})();
