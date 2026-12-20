/* ═══════════════════════════════════════════════════════════════════════
   crew-fx — site-wide extras built on the pixel crew (pixel-crew.js)

   1. Screenshot lightbox: app screenshots open in a viewer on the page
      (zooms out of the thumbnail; Esc / click outside / × to close;
      ← → between screenshots). Ctrl/Cmd-click still opens a new tab.
   2. Pixel cursor + Tempo buddy (mouse/trackpad only, not touch and not
      under reduced motion): a 3D pixel arrow (pixel hand over links) with
      Tempo floating beside it.
        · good clicks (Get started, Download, sign up…) → jumps for joy
        · leaving (links to other sites, pointer flies off the top of the
          window) → terrified, then pleads with you to stay
        · reading a long time without clicking → checks his watch, taps
          his foot, points at Get started: "Let's start now!"
   Exposes window.CrewFX { Sprite, geo, px, say, PAL }.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  if (window.CrewFX) return;
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const seg = (t, a, b) => clamp((t - a) / (b - a), 0, 1);
  const eOut = (t) => 1 - Math.pow(1 - t, 3);
  const eIO = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const ready = (f) => (document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", f) : f());

  /* ═══ shared: a pixel sprite on its own canvas, with a frame override ═══ */
  const SW = 40, SH = 48;
  const GEO = { echo: { x0: 9, x1: 31, y0: 15 }, pixel: { x0: 9, x1: 31, y0: 17 }, tempo: { x0: 9, x1: 31, y0: 16 } };
  const PAL = { echo: "#8d80ff", pixel: "#55dbab", tempo: "#ff8360" };
  // body box of a frame in sprite pixels (same maths as pixel-crew's paint)
  function geo(kind, F) {
    const G = GEO[kind], sq = Math.round(F.sq), lean = Math.round(F.lean);
    const wid = sq > 0 ? Math.floor(sq / 2) : sq < 0 ? -1 : 0;
    const x0 = G.x0 + lean - wid, x1 = G.x1 + lean + wid;
    const y0 = G.y0 + Math.round(F.bob) + sq - Math.round(F.air) + Math.round(F.hide);
    return { x0, x1, y0, cx: (x0 + x1) / 2 };
  }
  class Sprite {
    constructor(kind, pad = { l: 12, t: 16, r: 12, b: 2 }) {
      const PC = window.PixelCrew;
      this.kind = kind; this.pad = pad;
      this.a = new PC.Actor(kind, "idle"); this.a.fidgets = false;
      this.canvas = document.createElement("canvas");
      this.canvas.width = SW + pad.l + pad.r; this.canvas.height = SH + pad.t + pad.b;
      this.ctx = this.canvas.getContext("2d"); this.img = new ImageData(SW, SH);
      this.ov = null; this.fx = null; this.F = null; this.acc = 0;
      const self = this, base = PC.Actor.prototype.frame;
      this.a.frame = function () { const F = base.call(this); if (self.ov) self.ov(F, this.t); self.F = F; return F; };
    }
    get w() { return this.canvas.width; } get h() { return this.canvas.height; }
    step(dt, fps = 15) {
      this.a.step(dt); this.acc += dt;
      if (this.acc >= 1 / fps) { this.acc = 0; this.paint(); }
    }
    paint() {
      const buf = this.a.draw();
      new Uint32Array(this.img.data.buffer).set(buf);
      this.ctx.clearRect(0, 0, this.w, this.h);
      this.ctx.putImageData(this.img, this.pad.l, this.pad.t);
      if (this.fx && this.F) this.fx(this.ctx, this.F, this);
    }
    // sprite-space point → canvas pixel (honours the mirror flip)
    pt(F, x, y) { return [this.pad.l + (F.flip ? SW - 1 - x : x), this.pad.t + y]; }
  }
  function px(ctx, x, y, w, h, c) { ctx.fillStyle = c; ctx.fillRect(Math.round(x), Math.round(y), w, h); }

  /* speech / thought bubble that follows a box */
  function say(text, opts = {}) {
    const el = document.createElement("div");
    el.className = "px-say" + (opts.think ? " think" : "");
    el.textContent = text; el.setAttribute("aria-hidden", "true");
    (opts.parent || document.body).appendChild(el);
    requestAnimationFrame(() => el.classList.add("show"));
    let gone = false;
    const api = {
      el,
      place(x, y, flip) { // x,y = where the tail points (viewport px)
        const w = el.offsetWidth, h = el.offsetHeight;
        let left = flip ? x - w + 18 : x - 18;
        left = clamp(left, 6, innerWidth - w - 6);
        el.classList.toggle("flip", !!flip);
        el.style.left = Math.round(left) + "px"; el.style.top = Math.round(y - h - (opts.think ? 30 : 12)) + "px";
      },
      text(t) { el.textContent = t; },
      close() { if (gone) return; gone = true; el.classList.remove("show"); el.style.opacity = "0"; setTimeout(() => el.remove(), 250); },
    };
    if (opts.ms) setTimeout(api.close, opts.ms);
    return api;
  }

  window.CrewFX = { Sprite, geo, px, say, PAL, SW, SH, REDUCED, clamp, lerp, seg, eOut, eIO };

  /* ═══ 1. screenshot lightbox ═════════════════════════════════════════ */
  function initLightbox() {
    const ICON = {
      x: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M5 5l10 10M15 5L5 15"/></svg>',
      l: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12.5 4.5L7 10l5.5 5.5"/></svg>',
      r: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M7.5 4.5L13 10l-5.5 5.5"/></svg>',
    };
    let box = null, img, cap, count, list = [], idx = 0, from = null, lastFocus = null, busy = false;
    const isDark = () => document.documentElement.getAttribute("data-theme") === "dark";
    function srcOf(a) {
      const imgs = [...a.querySelectorAll("img")];
      const pick = imgs.find((i) => i.classList.contains(isDark() ? "th-dark" : "th-light")) || imgs.find((i) => !i.classList.contains("th-dark")) || imgs[0];
      return { src: (pick && (pick.currentSrc || pick.src)) || a.href, alt: (pick && pick.alt) || "", thumb: pick };
    }
    function label(a, alt) {
      const l = (a.getAttribute("aria-label") || "").replace(/^View full screenshot:\s*/i, "");
      return l ? l[0].toUpperCase() + l.slice(1) : alt;
    }
    function build() {
      box = document.createElement("div"); box.className = "lbx"; box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-label", "Screenshot");
      box.innerHTML = `<div class="lbx-bg"></div><span class="lbx-count"></span>
        <button class="lbx-btn lbx-close" type="button" aria-label="Close">${ICON.x}</button>
        <button class="lbx-btn lbx-prev" type="button" aria-label="Previous screenshot">${ICON.l}</button>
        <button class="lbx-btn lbx-next" type="button" aria-label="Next screenshot">${ICON.r}</button>
        <figure class="lbx-fig"><img class="lbx-img" alt=""><figcaption class="lbx-cap"></figcaption></figure>`;
      document.body.appendChild(box);
      img = box.querySelector(".lbx-img"); cap = box.querySelector(".lbx-cap"); count = box.querySelector(".lbx-count");
      box.querySelector(".lbx-bg").addEventListener("click", close);
      box.querySelector(".lbx-fig").addEventListener("click", (e) => { if (e.target === e.currentTarget) close(); });
      img.addEventListener("click", close);
      box.querySelector(".lbx-close").addEventListener("click", close);
      box.querySelector(".lbx-prev").addEventListener("click", () => go(-1));
      box.querySelector(".lbx-next").addEventListener("click", () => go(1));
      box.addEventListener("keydown", (e) => {
        if (e.key === "Escape") { e.preventDefault(); close(); }
        else if (e.key === "ArrowRight") go(1);
        else if (e.key === "ArrowLeft") go(-1);
        else if (e.key === "Tab") { // keep focus inside
          const f = [...box.querySelectorAll("button")].filter((b) => b.offsetParent);
          const i = f.indexOf(document.activeElement);
          if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
          else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
        }
      });
    }
    function flipFrom(rect) { // transform that puts the big image over `rect`
      const r = img.getBoundingClientRect();
      if (!rect || !r.width) return null;
      const s = rect.width / r.width;
      return `translate(${rect.left - r.left}px, ${rect.top - r.top}px) scale(${s}, ${rect.height / r.height})`;
    }
    function show(a, animate) {
      const { src, alt, thumb } = srcOf(a);
      from = a;
      cap.textContent = label(a, alt);
      count.textContent = `${idx + 1} / ${list.length}`;
      box.toggleAttribute("data-single", list.length < 2);
      const done = () => {
        if (!animate) { img.animate([{ opacity: 0, transform: "scale(.98)" }, { opacity: 1, transform: "none" }], { duration: 220, easing: "ease-out" }); return; }
        const t = thumb && thumb.offsetParent ? flipFrom(thumb.getBoundingClientRect()) : null;
        if (t && !REDUCED) img.animate([{ transform: t, borderRadius: "10px" }, { transform: "none" }], { duration: 460, easing: "cubic-bezier(.2,.85,.2,1)" });
        else img.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200 });
      };
      img.alt = alt;
      if (img.getAttribute("src") === src && img.complete) { done(); return; }
      img.style.visibility = "hidden";
      img.onload = () => { img.style.visibility = ""; done(); };
      img.src = src;
    }
    function open(a) {
      if (!box) build();
      list = [...document.querySelectorAll("a.la-shot, a[data-lightbox]")];
      idx = Math.max(0, list.indexOf(a));
      lastFocus = document.activeElement;
      box.classList.add("open"); document.documentElement.classList.add("lbx-lock");
      show(a, true);
      box.querySelector(".lbx-close").focus({ preventScroll: true });
    }
    function go(d) { if (list.length < 2) return; idx = (idx + d + list.length) % list.length; show(list[idx], false); }
    function close() {
      if (!box || !box.classList.contains("open") || busy) return;
      busy = true;
      const finish = () => { box.classList.remove("open"); document.documentElement.classList.remove("lbx-lock"); busy = false; lastFocus && lastFocus.focus && lastFocus.focus({ preventScroll: true }); };
      const thumb = from && srcOf(from).thumb;
      const t = thumb && thumb.offsetParent && !REDUCED ? flipFrom(thumb.getBoundingClientRect()) : null;
      box.querySelector(".lbx-bg").style.opacity = "0";
      const anim = img.animate(t ? [{ transform: "none" }, { transform: t, borderRadius: "10px" }] : [{ opacity: 1 }, { opacity: 0 }], { duration: t ? 360 : 180, easing: "cubic-bezier(.4,0,.2,1)", fill: "forwards" });
      anim.onfinish = () => { finish(); anim.cancel(); box.querySelector(".lbx-bg").style.opacity = ""; };
    }
    document.addEventListener("click", (e) => {
      const a = e.target.closest && e.target.closest("a.la-shot, a[data-lightbox]");
      if (!a || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      e.preventDefault(); e.stopPropagation();
      open(a);
    }, true);
  }

  /* ═══ 2. pixel cursor + Tempo buddy ═════════════════════════════════ */
  // 3D pixel arrow & hand. o outline · w highlight · l face · m shade ; the
  // extrusion (e/E) is the same silhouette pushed down-right a step.
  const ARROW = ["o", "oo", "owo", "owlo", "owllo", "owlllo", "owllllo", "owlllllo", "owllllllo", "owlllllllo",
    "owlllmooooo", "owlolmo", "omo.olmo", "oo..olmo", "o....olmo", ".....olmo", "......oo"];
  const HAND = ["....oo", "...owlo", "...owlo", "...owlo", "...owlooo", "...owlowlooo", "...owlowlowloo", "...owlowlowlomo",
    "oo.owlllllllmmo", "owoowlllllllmmo", "owlowllllllllmo", ".owlllllllllmmo", "..owllllllllmo", "..owlllllllmmo",
    "...owllllllmo", "...owlllllmmo", "....ollllmmo", "....oooooooo"];
  const CUR_COL = { o: "#1d1838", w: "#ffffff", l: "#ece9ff", m: "#b9b1ff" };
  function pixSVG(grid, cls, size, pal = CUR_COL, ext = "#5242dc") {
    let back = "", front = "";
    grid.forEach((row, y) => {
      for (let x = 0; x < row.length; x++) {
        const ch = row[x]; if (ch === ".") continue;
        back += `<rect x="${x + 1}" y="${y + 1}" width="1" height="1"/>`;
        front += `<rect x="${x}" y="${y}" width="1" height="1" fill="${pal[ch]}"/>`;
      }
    });
    const w = Math.max(...grid.map((r) => r.length)) + 2, h = grid.length + 2;
    return `<svg class="${cls}" viewBox="0 0 ${w} ${h}" width="${w * size}" height="${h * size}" shape-rendering="crispEdges" aria-hidden="true">
      <g fill="${ext}">${back}</g>${front}</svg>`;
  }

  window.CrewFX.cursorSVG = (pal, ext, size = 1.7) => pixSVG(ARROW, "arrow", size, pal, ext);

  function initCursor() {
    if (REDUCED || !matchMedia("(hover: hover) and (pointer: fine)").matches || !window.PixelCrew) return;
    const S = 1.7;                          // css px per cursor pixel
    const HOT = { arrow: [1, 1], hand: [4.5 * S, 0.6 * S] };
    const root = document.createElement("div"); root.className = "pxc hidden"; root.setAttribute("aria-hidden", "true");
    const arrow = document.createElement("div"); arrow.className = "pxc-arrow";
    arrow.innerHTML = pixSVG(ARROW, "arrow", S) + pixSVG(HAND, "hand", S);
    const buddyEl = document.createElement("div"); buddyEl.className = "pxc-buddy";
    const sp = new Sprite("tempo", { l: 12, t: 16, r: 12, b: 2 });
    const BS = 1.2;                         // css px per sprite pixel
    buddyEl.style.width = sp.w * BS + "px"; buddyEl.style.height = sp.h * BS + "px";
    buddyEl.appendChild(sp.canvas);
    root.append(buddyEl, arrow);
    document.body.appendChild(root);
    document.documentElement.classList.add("pxc-on");
    const a = sp.a;

    // where the sprite's feet are inside the buddy element
    const FOOT = [(sp.pad.l + 20) * BS, (sp.pad.t + 46) * BS];
    let mx = -100, my = -100, bx = -100, by = -100, vx = 0, vy = 0, seen = false, inside = false, linkMode = false;
    let mode = "follow", modeT = 0, bubble = null, target = null, lastEngage = performance.now(), watchCount = 0, parked = null;

    function setMode(m) {
      mode = m; modeT = 0;
      sp.ov = OV[m] || null; sp.fx = FX[m] || null;
      if (m !== "watch" && target) { target.classList.remove("pxc-target"); target = null; }
      if (bubble && m === "follow") { bubble.close(); bubble = null; }
    }
    function talk(text, ms, think) { if (bubble) bubble.close(); bubble = say(text, { ms, think }); if (ms) { const b = bubble; setTimeout(() => { if (bubble === b) bubble = null; }, ms); } }

    // ── behaviour overrides (sprite-space, Tempo) ──
    const OV = {
      worried(F, t) { F.eyes = "wide"; F.mouth = "o"; F.look = [parked ? 0 : (target ? 0.8 : 0), -0.2]; F.arms = [{ a1: 30, a2: 60 }, { a1: 30, a2: 60 }]; F.notes = -1; },
      plead(F) {
        const p = modeT; F.notes = -1;
        if (p < 1.0) { // terrified: startle hop, hands to cheeks, trembling
          const k = seg(p, 0, 0.28);
          F.air = p < 0.28 ? Math.sin(k * Math.PI) * 5 : 0; F.sq = p < 0.05 ? 1 : p > 0.28 && p < 0.36 ? 1 : 0;
          F.lean = p > 0.3 ? (Math.floor(p * 24) % 2 ? 1 : -1) : 0;
          F.eyes = "wide"; F.mouth = "o"; F.look = [0, -0.2]; F.bob = 0;
          const g = geo("tempo", F);
          F.arms = [{ front: true, hand: [g.x0 + 3, g.y0 + 14], bend: -2.5 }, { front: true, hand: [g.x1 - 3, g.y0 + 14], bend: -2.5 }];
        } else { // pleading: hands clasped, big sad eyes, little begging bobs
          const q = p - 1.0;
          F.bob = Math.sin(q * 8) > 0.2 ? 1 : 0; F.eyes = "sad"; F.mouth = q % 2.4 < 1.2 ? "frown" : "o"; F.look = [0, -0.8];
          const g = geo("tempo", F), rub = Math.round(Math.sin(q * 16));
          F.arms = [{ front: true, hand: [g.cx - 2 + rub, g.y0 + 19], bend: 2.5 }, { front: true, hand: [g.cx + 2 + rub, g.y0 + 19], bend: 2.5 }];
          F.legs = [[0, 0], [0, 0]];
        }
      },
      relief(F) { F.notes = -1; },
      watch(F) {
        const p = modeT; F.notes = -1;
        const g0 = geo("tempo", F);
        if (p < 0.5) { // lift the wrist up in front of the chest
          const k = eOut(seg(p, 0.05, 0.5));
          F.arms[0] = { front: k > 0.3, hand: [lerp(g0.x0 - 1, g0.cx + 2, k), lerp(g0.y0 + 26, g0.y0 + 21, k)], bend: 2 };
          F.look = [lerp(0, 0.6, k), lerp(0, 0.9, k)];
        } else if (p < 2.3) { // look at the watch… sigh
          F.arms[0] = { front: true, hand: [g0.cx + 2, g0.y0 + 21 - (p > 1.25 && p < 1.4 ? 1 : 0)], bend: 2 };
          F.look = [0.6, 0.9]; F.eyes = "half"; F.mouth = "flat";
          if (p > 1.6) { F.look = [0, -0.1]; F.eyes = "half"; F.mouth = p > 1.9 ? "frown" : "flat"; }
        } else if (p < 4.6) { // hands on hips, tapping a foot
          const q = p - 2.3, tap = Math.sin(q * Math.PI * 2 * 2.6) > 0.1;
          F.legs = [[0, 0], [1, tap ? 2 : 0]]; F.bob = tap ? 0 : 1;
          const g = geo("tempo", F);
          F.arms = [{ front: true, hand: [g.x0 + 1, g.y0 + 21], bend: 3.5 }, { front: true, hand: [g.x1 - 1, g.y0 + 21], bend: -3.5 }];
          F.eyes = "half"; F.mouth = "flat"; F.look = q < 1.1 ? [0, 0] : [Math.sin(q * 2) * 0.6, -0.2];
          F.lean = q > 1.4 ? (tap ? 1 : 0) : 0;
        } else { // point at the button: let's start now!
          const q = p - 4.6, k = eOut(seg(q, 0, 0.3));
          const dir = pointDir();
          F.flip = dir.dx < 0;
          F.arms[1] = { a1: lerp(20, dir.a, k), a2: lerp(10, dir.a, k) };
          F.arms[0] = { a1: 20 + 25 * k, a2: 40 * k };
          F.eyes = "open"; F.mouth = "open"; F.look = [1, dir.a > 120 ? -1 : dir.a < 60 ? 0.6 : -0.1]; F.lean = Math.round(k);
          if (q < 0.25) F.air = Math.sin(seg(q, 0, 0.25) * Math.PI) * 2;
          F.bob = Math.sin(q * 6) > 0.6 ? 1 : 0;
        }
      },
    };
    const FX = {
      watch(ctx, F) { // a little wristwatch while it's being looked at
        const p = modeT; if (p < 0.3 || p > 2.35) return;
        const g = geo("tempo", F), hx = g.cx + 2, hy = g.y0 + 21;
        const [x, y] = sp.pt(F, hx - 3, hy - 1);
        const xx = F.flip ? x - 2 : x;
        px(ctx, xx, y, 3, 3, "#1c1c23"); px(ctx, xx + 1, y + 1, 1, 1, Math.floor(p * 4) % 2 ? "#22d3ee" : "#c8fbff");
      },
      plead(ctx, F) { // a tear when pleading
        const p = modeT; if (p < 1.4) return;
        const g = geo("tempo", F), c = Math.round(g.cx), drop = ((p - 1.4) * 7) % 7;
        const [x, y] = sp.pt(F, c - 5, g.y0 + 12 + Math.floor(drop));
        px(ctx, x, y, 1, 2, "#7ff0ff");
      },
    };
    function pointDir() {
      if (!target) return { dx: 1, a: 90 };
      const r = target.getBoundingClientRect();
      const dx = r.left + r.width / 2 - (bx + FOOT[0]), dy = r.top + r.height / 2 - (by + FOOT[1] - 30);
      return { dx, a: Math.atan2(Math.abs(dx), dy) * 180 / Math.PI };
    }
    function findCTA() {
      const cands = [...document.querySelectorAll('a[href*="mode=signup"], a[href*="signup"], [data-download], .btn-primary')]
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.bottom > 0 && r.top < innerHeight && getComputedStyle(e).visibility !== "hidden"; });
      return cands.find((e) => /get started/i.test(e.textContent)) || cands[0] || null;
    }

    // ── input ──
    const sel = 'a, button, [role="button"], label, summary, select, .btn, [data-mascot], .hc, input[type="submit"], input[type="button"], input[type="checkbox"], input[type="radio"], [tabindex]:not([tabindex="-1"])';
    const textSel = 'input:not([type=button]):not([type=submit]):not([type=checkbox]):not([type=radio]), textarea, [contenteditable="true"], iframe';
    addEventListener("pointermove", (e) => {
      if (e.pointerType && e.pointerType !== "mouse" && e.pointerType !== "pen") return;
      mx = e.clientX; my = e.clientY;
      if (!seen) { seen = true; bx = mx + 30; by = my + 20; root.classList.remove("hidden"); }
      if (!inside) { inside = true; root.classList.remove("away"); if (mode === "plead") { setMode("relief"); a.play("happy", true); talk(["Phew!", "Yay, you're back!"][Math.random() * 2 | 0], 1600); setTimeout(() => mode === "relief" && setMode("follow"), 1300); } }
      parked = null;
      placeArrow();
    }, { passive: true });
    function placeArrow() {
      const h = linkMode ? HOT.hand : HOT.arrow;
      arrow.style.transform = `translate(${mx - h[0]}px, ${my - h[1]}px)`;
    }
    document.addEventListener("pointerover", (e) => {
      const t = e.target;
      const isText = !!(t.closest && t.closest(textSel));
      const link = !isText && !!(t.closest && t.closest(sel));
      root.classList.toggle("text", isText);
      if (link !== linkMode) { linkMode = link; root.classList.toggle("link", link); placeArrow(); }
      // hovering a link that leaves the site → worried
      const out = t.closest && t.closest("a[href]");
      if (out && isLeaving(out) && mode === "follow") { target = null; setMode("worried"); talk("Leaving already?", 1800); }
      else if (mode === "worried" && !(out && isLeaving(out))) setMode("follow");
    });
    document.addEventListener("pointerdown", (e) => { if (e.pointerType === "mouse") { root.classList.add("down"); burst(e.clientX, e.clientY); } });
    addEventListener("pointerup", () => root.classList.remove("down"));
    document.addEventListener("mouseout", (e) => {
      if (e.relatedTarget) return;
      inside = false; root.classList.add("away");
      parked = [clamp(bx, 4, innerWidth - sp.w * BS - 4), clamp(by, 4, innerHeight - sp.h * BS - 4)];
      if (e.clientY <= 8 && mode !== "plead") { // heading for the tabs / close button
        setMode("plead"); talk("Wait… don't go!", 0);
        setTimeout(() => { if (mode === "plead" && bubble) bubble.text("Please stay? 🥺"); }, 2200);
      }
    });
    document.addEventListener("visibilitychange", () => { if (document.hidden && mode === "plead") setMode("follow"); });
    document.addEventListener("click", (e) => {
      lastEngage = performance.now();
      const kind = classify(e.target);
      if (kind === "good") { setMode("follow"); a.play("happy", true); talk(["Yay!", "Let's go!", "Woohoo!", "Great choice!"][Math.random() * 4 | 0], 1500); confetti(); }
      else if (kind === "leave") { setMode("plead"); talk("Nooo, come back soon!", 2600); setTimeout(() => mode === "plead" && setMode("follow"), 3400); }
    }, true);
    addEventListener("keydown", () => { lastEngage = performance.now(); });
    addEventListener("scroll", () => { if (mode === "watch" && modeT < 4.4) { setMode("follow"); } }, { passive: true });

    function isLeaving(el) {
      try { const u = new URL(el.getAttribute("href"), location.href); return /^https?:$/.test(u.protocol) && u.host !== location.host; } catch (_) { return false; }
    }
    function classify(t) {
      const el = t.closest && t.closest('a, button, input[type="submit"], [role="button"]');
      if (!el) return null;
      if (el.tagName === "A" && isLeaving(el)) return "leave";
      const txt = (el.textContent || el.value || "").trim().toLowerCase(), href = el.getAttribute("href") || "";
      if (el.matches("[data-download], [data-download-other]") || /signup|download|\.exe$|\.dmg$/.test(href) ||
          /get started|sign up|create (an )?account|download|start now|continue|finish|join|try it|submit|send message/.test(txt) || el.type === "submit") return "good";
      return null;
    }
    function burst(x, y) {
      const b = document.createElement("div"); b.className = "pxc-burst"; b.style.transform = `translate(${x - 2}px, ${y - 2}px)`;
      const cs = ["#8d80ff", "#55dbab", "#ff8360", "#22d3ee"];
      for (let i = 0; i < 8; i++) {
        const ang = (i / 8) * Math.PI * 2 + 0.3, d = 14 + (i % 2) * 6;
        const s = document.createElement("i");
        s.style.cssText = `--x:${Math.round(Math.cos(ang) * d / 2) * 2}px;--y:${Math.round(Math.sin(ang) * d / 2) * 2}px;--c:${cs[i % 4]}`;
        b.appendChild(s);
      }
      root.appendChild(b); setTimeout(() => b.remove(), 520);
    }
    function confetti() {
      const cx = bx + FOOT[0], cy = by + FOOT[1] - 40;
      const b = document.createElement("div"); b.className = "pxc-burst"; b.style.transform = `translate(${cx}px, ${cy}px)`;
      const cs = ["#8d80ff", "#55dbab", "#ff8360", "#ffd166", "#22d3ee"];
      for (let i = 0; i < 16; i++) {
        const ang = -Math.PI / 2 + (Math.random() - 0.5) * 2.6, d = 30 + Math.random() * 34;
        const s = document.createElement("i");
        s.style.cssText = `--x:${Math.round(Math.cos(ang) * d)}px;--y:${Math.round(Math.sin(ang) * d)}px;--c:${cs[i % 5]};animation-duration:.8s`;
        b.appendChild(s);
      }
      root.appendChild(b); setTimeout(() => b.remove(), 850);
    }

    // ── loop ──
    let last = 0;
    function loop(now) {
      requestAnimationFrame(loop);
      const dt = Math.min(0.05, (now - (last || now)) / 1000); last = now;
      if (!seen) return;
      modeT += dt;
      // where the buddy wants to be: beside the cursor, flipping away from edges
      const W_ = sp.w * BS, H_ = sp.h * BS;
      let gx, gy;
      if (parked) [gx, gy] = parked;
      else {
        const right = mx + 10 + W_ < innerWidth - 4, below = my + H_ < innerHeight - 4;
        gx = right ? mx + 4 : mx - W_ + 6;
        gy = below ? my - 16 : my - H_ - 4;
      }
      const k = 1 - Math.exp(-dt * (mode === "plead" ? 3 : 7.5));
      const nx = bx + (gx - bx) * k, ny = by + (gy - by) * k;
      vx = lerp(vx, (nx - bx) / Math.max(dt, 1e-3), 0.2); vy = lerp(vy, (ny - by) / Math.max(dt, 1e-3), 0.2);
      bx = nx; by = ny;
      const speed = Math.hypot(vx, vy);
      if (mode === "follow" || mode === "relief") {
        a.walking = speed > 70; a.walkSpeed = clamp(speed / 260, 0.7, 2.2);
        if (Math.abs(vx) > 40) a.facing = vx > 0 ? 1 : -1;
        if (!a.walking) {
          const fx = mx - (bx + FOOT[0]), fy = my - (by + FOOT[1] - 34);
          a.target = [clamp(fx / 70 * a.facing, -1, 1), clamp(fy / 70, -1, 1)];
          if (fx * a.facing < -30 && !a.act) a.facing = -a.facing;    // turn to look at the cursor
        } else a.target = null;
      } else { a.walking = false; a.target = null; }
      // reading for a while without clicking → impatient routine
      if (mode === "follow" && !a.act && inside && now - lastEngage > 30000 && watchCount < 3 && speed < 30) {
        watchCount++; lastEngage = now; target = findCTA(); setMode("watch");
      }
      if (mode === "watch") {
        if (modeT > 4.6 && target && !target.classList.contains("pxc-target")) { target.classList.add("pxc-target"); talk("Let's start now!", 0, true); }
        if (modeT > 8.6) setMode("follow");
      }
      buddyEl.style.transform = `translate(${Math.round(bx)}px, ${Math.round(by)}px)`;
      if (bubble) bubble.place(bx + (a.facing < 0 && mode !== "watch" ? W_ * 0.25 : W_ * 0.62), by + sp.pad.t * BS + 4, bx + W_ > innerWidth - 150);
      sp.step(dt, 14);
    }
    sp.paint();
    requestAnimationFrame(loop);
    window.CrewFX.buddy = { sprite: sp, play: (n) => a.play(n, true), say: talk, setMode, impatient() { target = findCTA(); setMode("watch"); }, plead() { setMode("plead"); talk("Wait… don't go!", 2500); }, get pos() { return [bx + FOOT[0], by + FOOT[1]]; } };
  }

  ready(() => { initLightbox(); initCursor(); });
})();
