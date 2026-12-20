/* CantoWork marketing site — behaviour layer (no dependencies). */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ── signed in? (Supabase keeps the session under "cw-auth") ─────────── */
  document.addEventListener("DOMContentLoaded", () => {
    let signedIn = false;
    try { signedIn = !!JSON.parse(localStorage.getItem("cw-auth") || "null")?.refresh_token; } catch { /* private mode */ }
    if (!signedIn) return;
    $$("[data-auth-link]").forEach((a) => { a.textContent = "Account"; a.href = "account.html"; });
    $$("[data-auth-hide]").forEach((a) => a.remove());
  });

  /* ── release info (written by packaging/make_release.py) ──────────────── */
  const FALLBACK = {
    version: "1.0.0",
    platforms: {
      "win-x64": { file: "CantoWork-Setup-win-x64.exe", size: 18086913,
        url: "CantoWork-Setup-win-x64.exe" },  // hosted next to the site
      "mac-arm64": null,
      "linux-x64": null,
    },
  };
  const OS = {
    win: { key: "win-x64", name: "Windows", icon: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M3 5.1l7.4-1v7.2H3V5.1zm0 13.8l7.4 1v-7.1H3v6.1zm8.3 1.1L21 21.3v-8.5h-9.7V20zm0-15.9v7.2H21V2.7l-9.7 1.4z"/></svg>' },
    mac: { key: "mac-arm64", name: "macOS", icon: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M16.4 12.6c0-2.6 2.1-3.8 2.2-3.9-1.2-1.8-3.1-2-3.7-2-1.6-.2-3.1.9-3.9.9-.8 0-2-.9-3.4-.9-1.7 0-3.3 1-4.2 2.6-1.8 3.1-.5 7.7 1.3 10.2.9 1.2 1.9 2.6 3.2 2.6 1.3-.1 1.8-.8 3.3-.8s2 .8 3.4.8c1.4 0 2.3-1.3 3.1-2.5 1-1.4 1.4-2.8 1.4-2.9-.1 0-2.7-1-2.7-4.1zM13.9 5c.7-.9 1.2-2 1-3.2-1 0-2.3.7-3 1.6-.7.8-1.3 2-1.1 3.1 1.2.1 2.3-.6 3.1-1.5z"/></svg>' },
    linux: { key: "linux-x64", name: "Linux", icon: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2c-2.2 0-3.6 1.9-3.6 4.6 0 1.4.4 2.4.2 3.3-.3 1.2-2.6 3.3-3.2 6.1-.3 1.5.2 2.6 1 3.1.9.6 2 .3 3 .9.9.6 1.5 1.4 2.6 1.4s1.7-.8 2.6-1.4c1-.6 2.1-.3 3-.9.8-.5 1.3-1.6 1-3.1-.6-2.8-2.9-4.9-3.2-6.1-.2-.9.2-1.9.2-3.3C15.6 3.9 14.2 2 12 2z"/></svg>' },
  };

  function detectOS() {
    const p = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "";
    const ua = navigator.userAgent;
    if (/android|iphone|ipad|ipod/i.test(ua)) return "mobile";
    if (/win/i.test(p) || /windows/i.test(ua)) return "win";
    if (/mac/i.test(p) || /mac os/i.test(ua)) return "mac";
    if (/linux|x11|cros/i.test(p + ua)) return "linux";
    return "win";
  }
  const mb = (n) => (n / 1048576).toFixed(n > 1e8 ? 0 : 1) + " MB";
  const LOCAL = new URLSearchParams(location.search).has("local"); // test against files next to the page

  async function releaseInfo() {
    try {
      const r = await fetch("downloads.json", { cache: "no-store" });
      if (r.ok) return await r.json();
    } catch (e) { /* static preview / not published yet */ }
    return FALLBACK;
  }

  async function wireDownloads() {
    const data = await releaseInfo();
    const os = detectOS();
    const mine = OS[os];
    const pick = (o) => o && data.platforms && data.platforms[o.key];
    const avail = pick(mine);
    const winBuild = pick(OS.win);
    window.CANTO_RELEASE = { data, os };

    $$("[data-download]").forEach((a) => {
      const label = $("[data-download-label]", a);
      const icon = $("[data-download-icon]", a);
      // data-try: one main button with a fixed label; the platform shows in the line under it.
      if ("try" in a.dataset) {
        if (os !== "mobile" && avail) {
          a.href = LOCAL ? avail.file : avail.url;
          a.setAttribute("download", "");
          a.addEventListener("click", () => { if (a.dataset.thanks !== "off") setTimeout(afterDownload, 600); });
          if (icon) icon.innerHTML = mine.icon;
        } else {
          a.href = "download.html";
          if (icon) icon.innerHTML = "";
        }
        return;
      }
      if (os === "mobile") {
        a.href = "download.html";
        if (label) label.textContent = "short" in a.dataset ? "Get the app" : "Get CantoWork for desktop";
        if (icon) icon.innerHTML = OS.win.icon;
        return;
      }
      if (avail) {
        a.href = LOCAL ? avail.file : avail.url;
        a.setAttribute("download", "");
        a.addEventListener("click", () => { if (a.dataset.thanks !== "off") setTimeout(afterDownload, 600); });
        if (label) label.textContent = "short" in a.dataset ? "Download" : `Download for ${mine.name}`;
        if (icon) icon.innerHTML = mine.icon;
      } else {
        a.href = "download.html";
        if (label) label.textContent = "short" in a.dataset ? "Download" : `Download for ${OS.win.name}`;
        if (icon) icon.innerHTML = OS.win.icon;
      }
    });
    // The other desktop OS, always offered next to the main button (Mac visitors get
    // Windows, everyone else gets macOS), so nobody depends on OS detection.
    const otherOS = os === "mac" ? "win" : "mac";
    const other = pick(OS[otherOS]);
    $$("[data-download-other]").forEach((a) => {
      if (!other) { a.hidden = true; return; }
      a.hidden = false;
      a.href = LOCAL ? other.file : other.url;
      a.setAttribute("download", "");
      const label = $("[data-download-label]", a);
      const icon = $("[data-download-icon]", a);
      if (label) label.textContent = `Download for ${OS[otherOS].name}`;
      if (icon) icon.innerHTML = OS[otherOS].icon;
      a.title = otherOS === "mac" ? "Macs with Apple silicon (M1 or newer)" : "Windows 10 & 11, 64-bit";
    });
    $$("[data-download-meta]").forEach((el) => {
      if (el.dataset.downloadMeta === "platforms") {
        // Under a data-try button: "Free and open source · For Windows 10 & 11 · Also for macOS"
        const plat = (o) => o === "win" ? "Windows 10 & 11" : o === "mac" ? "Macs with Apple silicon" : OS[o].name;
        el.textContent = "";
        if (os === "mobile") { el.textContent = "Free and open source · CantoWork runs on your computer. Open this page there to install."; return; }
        const here = avail ? os : "win";
        el.append(`Free and open source · For ${plat(here)}`);
        const alt = here === "mac" ? "win" : "mac";
        const altBuild = pick(OS[alt]);
        if (altBuild) {
          const link = document.createElement("a");
          link.href = LOCAL ? altBuild.file : altBuild.url;
          link.setAttribute("download", "");
          link.textContent = `Also for ${OS[alt].name}`;
          el.append(" · ", link);
        }
        return;
      }
      if (os === "mobile") el.textContent = "CantoWork runs on your computer. Open this page there to install.";
      else if (avail) el.textContent = `Free and open source · v${data.version} · ${mine.name}${os === "win" ? " 10 & 11" : os === "mac" ? " · Apple silicon (M1 or newer)" : ""}`;
      else el.textContent = `${mine.name} is coming soon. Available now for Windows.`;
    });
    if (data.version) $$("[data-app-version]").forEach((el) => (el.textContent = `v${data.version} · open source`));
    document.dispatchEvent(new CustomEvent("canto:release", { detail: { data, os, avail, winBuild } }));
  }

  /* ── nav ──────────────────────────────────────────────────────────────── */
  function wireNav() {
    const nav = $(".nav");
    if (!nav) return;
    const onScroll = () => nav.classList.toggle("scrolled", scrollY > 8);
    addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    const t = $(".nav-toggle");
    if (t) t.addEventListener("click", () => {
      const open = nav.classList.toggle("open");
      t.setAttribute("aria-expanded", String(open));
    });
    $$(".nav-links a").forEach((a) => a.addEventListener("click", () => nav.classList.remove("open")));
  }

  /* ── scroll flow ───────────────────────────────────────────────────────
     Every block on the page (plus anything marked .reveal) drifts up and
     sharpens as it scrolls into view. Blocks that arrive together follow
     one another, top to bottom. Large pictures and videos also get a soft,
     eased parallax while on screen. Reduced motion: everything just shows. */
  const FLOW_SKIP = "script, style, template, link, nav, footer, aside.toc, .improve-scrim, .mm, .sr-only, canvas.matrix, [hidden]";
  const FLOW_WRAP = /^(SECTION|HEADER|ARTICLE|MAIN|FORM)$/;
  function flowBlocks(root) {
    const out = [];
    const visit = (el, depth) => {
      for (const c of el.children) {
        if (c.matches(FLOW_SKIP) || c.classList.contains("reveal")) continue;
        const cs = getComputedStyle(c);
        if (cs.display === "none" || cs.position === "fixed" || cs.position === "absolute" || cs.position === "sticky") continue;
        if (c.querySelector(".reveal")) { if (depth < 5) visit(c, depth + 1); continue; }
        const kids = [...c.children].filter((k) => k.offsetHeight > 0 && !k.matches(FLOW_SKIP));
        const layout = /grid|flex/.test(cs.display) && kids.length >= 2 && kids.length <= 16;
        const wrapper = FLOW_WRAP.test(c.tagName) || c.classList.contains("wrap") || cs.display === "contents";
        const tall = c.offsetHeight > innerHeight * 1.1;
        if (depth < 4 && kids.length > 1 && (wrapper || layout || tall)) { visit(c, depth + 1); continue; }
        if (c.offsetHeight > 0) out.push(c);
      }
    };
    visit(root, 0);
    return out;
  }
  function wireFlow() {
    const main = document.querySelector("main");
    const auto = main && !reduceMotion && "IntersectionObserver" in window ? flowBlocks(main) : [];
    auto.forEach((e) => e.classList.add("flow"));
    const els = [...new Set([...$$(".reveal"), ...auto])];
    if (reduceMotion || !("IntersectionObserver" in window)) { els.forEach((e) => e.classList.add("in")); return; }
    const io = new IntersectionObserver((entries) => {
      const hits = entries.filter((en) => en.isIntersecting).map((en) => en.target);
      hits.sort((a, b) => { const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect(); return (ra.top - rb.top) || (ra.left - rb.left); });
      hits.forEach((el, i) => {
        if (hits.length > 1 && !/\bd[123]\b/.test(el.className)) el.style.setProperty("--flow-d", Math.min(i * 0.07, 0.42).toFixed(2) + "s");
        el.classList.add("in");
        io.unobserve(el);
        // drop the stagger once it has played, so later hovers aren't delayed
        setTimeout(() => el.style.removeProperty("--flow-d"), 1700);
      });
    }, { rootMargin: "0px 0px -6% 0px", threshold: 0.06 });
    els.forEach((e) => io.observe(e));
    wireParallax(main);
  }
  function wireParallax(main) {
    if (!main || reduceMotion) return;
    const items = $$("img, video", main).filter((m) => m.offsetHeight > 180 && !m.closest(".marquee, .apps-wall, .lbx, nav, footer")).map((el) => {
      const box = el.parentElement, bs = box && getComputedStyle(box);
      // clipped by a frame of the same size: zoom in a touch and drift inside it, so no edge shows
      const clipped = !!bs && bs.overflow !== "visible" && Math.abs(box.offsetHeight - el.offsetHeight) < 24;
      el.classList.add("flow-px");
      if (clipped) el.style.setProperty("--flow-s", "1.06");
      return { el, range: clipped ? el.offsetHeight * 0.025 : 14, y: 0, on: false };
    });
    if (!items.length) return;
    let raf = 0;
    const kick = () => { if (!raf) raf = requestAnimationFrame(tick); };
    const vis = new IntersectionObserver((entries) => entries.forEach((en) => {
      const it = items.find((x) => x.el === en.target); if (it) it.on = en.isIntersecting;
      if (en.isIntersecting) kick();
    }), { rootMargin: "120px 0px" });
    items.forEach((it) => vis.observe(it.el));
    function tick() {
      raf = 0;
      let moving = false;
      const vh = innerHeight;
      for (const it of items) {
        if (!it.on) continue;
        const r = it.el.getBoundingClientRect();
        const p = Math.max(-1, Math.min(1, (r.top + r.height / 2 - vh / 2) / (vh / 2 + r.height / 2)));
        const target = -p * it.range;
        it.y += (target - it.y) * 0.12;   // ease toward the target: the flowing lag
        if (Math.abs(target - it.y) > 0.05) moving = true;
        it.el.style.setProperty("--flow-y", it.y.toFixed(2) + "px");
      }
      if (moving) kick();
    }
    addEventListener("scroll", kick, { passive: true });
    addEventListener("resize", kick);
    kick();
  }

  /* ── dot matrix field ─────────────────────────────────────────────────── */
  function DotMatrix(canvas, opts = {}) {
    const dark = !!opts.dark;
    const ctx = canvas.getContext("2d");
    const gap = opts.gap || 22;
    let w = 0, h = 0, dpr = 1, mouse = { x: -9999, y: -9999 }, raf = 0, t0 = performance.now(), visible = true;

    function resize() {
      const r = canvas.getBoundingClientRect();
      dpr = Math.min(devicePixelRatio || 1, 2);
      w = r.width; h = r.height;
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    function frame(now) {
      const dark = !!opts.dark || document.documentElement.dataset.theme === "dark";   // follows the theme switch
      const t = (now - t0) / 1000;
      ctx.clearRect(0, 0, w, h);
      const cols = Math.ceil(w / gap) + 1, rows = Math.ceil(h / gap) + 1;
      const ox = (w - (cols - 1) * gap) / 2;
      for (let j = 0; j < rows; j++) {
        for (let i = 0; i < cols; i++) {
          const x = ox + i * gap, y = 10 + j * gap;
          const wave = Math.sin(i * 0.33 + j * 0.21 - t * 0.9) * 0.5 + 0.5;          // slow diagonal shimmer
          const dx = x - mouse.x, dy = y - mouse.y;
          const near = Math.max(0, 1 - Math.sqrt(dx * dx + dy * dy) / 170);          // cursor lens
          const r = 1.1 + wave * 0.9 + near * 2.3;
          let a = (dark ? 0.07 : 0.07) + wave * (dark ? 0.08 : 0.07) + near * 0.55;
          if (near > 0.02) {
            const mix = Math.min(1, near * 1.4);
            const c = i % 3 === 0 ? [34, 211, 238] : [107, 92, 255];
            const base = dark ? [255, 255, 255] : [22, 22, 27];
            const rgb = base.map((v, k) => Math.round(v + (c[k] - v) * mix));
            ctx.fillStyle = `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a})`;
          } else {
            ctx.fillStyle = dark ? `rgba(255,255,255,${a})` : `rgba(22,22,27,${a})`;
          }
          ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
        }
      }
      if (!reduceMotion && visible) raf = requestAnimationFrame(frame);
    }
    resize();
    addEventListener("resize", () => { resize(); if (reduceMotion) frame(performance.now()); });
    addEventListener("cw-theme", () => { if (reduceMotion || !visible) frame(performance.now()); });
    const host = opts.host || canvas.parentElement;
    host.addEventListener("pointermove", (e) => { const r = canvas.getBoundingClientRect(); mouse = { x: e.clientX - r.left, y: e.clientY - r.top }; });
    host.addEventListener("pointerleave", () => { mouse = { x: -9999, y: -9999 }; });
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(([en]) => {
        visible = en.isIntersecting;
        cancelAnimationFrame(raf);
        if (visible) raf = requestAnimationFrame(frame);
      }).observe(canvas);
    }
    raf = requestAnimationFrame(frame);
  }
  function wireMatrices() {
    $$("canvas.matrix, canvas.matrix-dark").forEach((c) =>
      DotMatrix(c, { dark: c.classList.contains("matrix-dark"), host: c.closest("section, header, .dark-band") || c.parentElement }));
  }

  /* ── "You are a…" film picker ─────────────────────────────────────────
     A scroll-snap word wheel (swipe, drag, tap, arrows or keys) picks the
     audience; one player crossfades to that film. Plays muted while in
     view, Sound on is one tap, and a finished film moves to the next. */
  function wireAudience() {
    const root = $("[data-aud]");
    if (!root) return;
    const track = $("[data-aud-track]", root);      // optional: the homepage now has one film, no word wheel
    const words = track ? $$(".aud-word", track) : [];
    const player = $("[data-aud-player]", root);
    const video = $("[data-aud-video]", root);
    const art = $("[data-aud-art]", root);
    const bar = $("[data-aud-bar]", root);
    const sound = $("[data-aud-sound]", root);
    const soundLabel = $("[data-aud-sound-label]", root);
    const out = { title: $("[data-aud-title]", root), desc: $("[data-aud-desc]", root), len: $("[data-aud-len]", root) };
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let cur = 0, inView = false, wantPlay = !calm, swapTimer = 0, settleTimer = 0, raf = 0;

    const centerOf = (el) => el.offsetLeft + el.offsetWidth / 2;
    const scrollToWord = (i, smooth = true) => track && words[i] &&
      track.scrollTo({ left: centerOf(words[i]) - track.clientWidth / 2, behavior: smooth && !calm ? "smooth" : "auto" });

    /* distance of each word from the centre drives its fade and scale */
    function paintWheel() {
      if (!track) return;
      const mid = track.scrollLeft + track.clientWidth / 2;
      const span = Math.max(1, track.clientWidth * 0.42);
      words.forEach((w) => w.style.setProperty("--d", Math.min(1, Math.abs(centerOf(w) - mid) / span).toFixed(3)));
    }
    function nearest() {
      const mid = track.scrollLeft + track.clientWidth / 2;
      let best = 0, dist = Infinity;
      words.forEach((w, i) => { const d = Math.abs(centerOf(w) - mid); if (d < dist) { dist = d; best = i; } });
      return best;
    }

    function tryPlay() {
      if (!wantPlay || !inView) return;
      const p = video.play();
      if (p) p.catch(() => { video.muted = true; syncSound(); video.play().catch(() => {}); });
    }
    function syncSound() {
      sound.setAttribute("aria-pressed", String(!video.muted));
      soundLabel.textContent = video.muted ? "Sound on" : "Mute";
    }
    function select(i, { scroll = true, autoplay = true } = {}) {
      if (!words.length) return;
      i = (i + words.length) % words.length;
      if (scroll) scrollToWord(i);
      if (i === cur && video.getAttribute("src") === words[i].dataset.src) return;
      cur = i;
      const w = words[i];
      words.forEach((x, k) => { x.setAttribute("aria-selected", String(k === i)); x.tabIndex = k === i ? 0 : -1; });
      if (art && art.textContent !== w.dataset.art) {
        art.classList.add("swap");
        setTimeout(() => { art.textContent = w.dataset.art; art.classList.remove("swap"); }, 160);
      }
      out.title.textContent = w.dataset.title;
      out.desc.textContent = w.dataset.desc;
      out.len.textContent = w.dataset.len;
      video.setAttribute("aria-label", `CantoWork for ${w.textContent}: ${w.dataset.title}`);
      // crossfade: fade the frame out, swap the film, fade back in once it can play
      player.classList.add("switching");
      clearTimeout(swapTimer);
      swapTimer = setTimeout(() => {
        video.poster = w.dataset.poster;
        video.src = w.dataset.src;
        bar.style.transform = "scaleX(0)";
        if (autoplay) wantPlay = wantPlay || !calm;
        video.load();
        tryPlay();
        const show = () => player.classList.remove("switching");
        video.addEventListener("loadeddata", show, { once: true });
        setTimeout(show, 900);
      }, calm ? 0 : 200);
    }

    /* wheel: swipe/scroll settles on the nearest word */
    if (track) {
    track.addEventListener("scroll", () => {
      paintWheel();
      clearTimeout(settleTimer);
      settleTimer = setTimeout(() => { if (!track.classList.contains("dragging")) select(nearest(), { scroll: false }); }, 140);
    }, { passive: true });
    /* mouse drag (touch already scrolls natively) */
    let drag = null;
    track.addEventListener("pointerdown", (e) => {
      if (e.pointerType !== "mouse" || e.button !== 0) return;
      drag = { x: e.clientX, left: track.scrollLeft, moved: false };
    });
    window.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x;
      if (!drag.moved && Math.abs(dx) > 4) { drag.moved = true; track.classList.add("dragging"); }
      if (drag.moved) track.scrollLeft = drag.left - dx;
    });
    window.addEventListener("pointerup", () => {
      if (!drag) return;
      const moved = drag.moved;
      drag = null;
      track.classList.remove("dragging");
      if (moved) { track.dataset.justDragged = "1"; setTimeout(() => delete track.dataset.justDragged, 0); select(nearest()); }
    });
    words.forEach((w, i) => w.addEventListener("click", () => { if (!track.dataset.justDragged) select(i); }));
    $$("[data-aud-step]", root).forEach((b) => b.addEventListener("click", () => select(cur + Number(b.dataset.audStep))));
    track.addEventListener("keydown", (e) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (e.key === "Home" || e.key === "End") { e.preventDefault(); select(e.key === "Home" ? 0 : words.length - 1); words[cur].focus({ preventScroll: true }); }
      else if (step) { e.preventDefault(); select(cur + step); words[cur].focus({ preventScroll: true }); }
    });
    }

    /* player */
    const toggle = () => {
      if (video.paused) { wantPlay = true; inView = true; tryPlay(); }
      else { wantPlay = false; video.pause(); }
    };
    video.addEventListener("click", toggle);
    $$("[data-aud-toggle]", root).forEach((b) => b.addEventListener("click", toggle));
    sound.addEventListener("click", () => {
      video.muted = !video.muted;
      syncSound();
      if (!video.muted) { wantPlay = true; tryPlay(); }
    });
    const syncPlay = () => {
      const paused = video.paused;
      player.classList.toggle("paused", paused);
      $$("[data-aud-toggle]", root).forEach((b) => b.setAttribute("aria-label", paused ? "Play" : "Pause"));
      cancelAnimationFrame(raf);
      if (!paused) {
        const tick = () => {
          if (video.duration) bar.style.transform = `scaleX(${(video.currentTime / video.duration).toFixed(4)})`;
          raf = requestAnimationFrame(tick);
        };
        raf = requestAnimationFrame(tick);
      }
    };
    video.addEventListener("play", syncPlay);
    video.addEventListener("pause", syncPlay);
    video.addEventListener("ended", () => { bar.style.transform = "scaleX(1)"; if (!calm) select(cur + 1); });

    /* play only while the player is on screen */
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(([en]) => {
        inView = en.isIntersecting;
        if (inView) tryPlay(); else if (!video.paused) video.pause();
      }, { threshold: 0.45 }).observe(player);
    } else { inView = true; tryPlay(); }

    /* the hero's "Watch it work" is a real tap, so it may start with sound */
    $$("a[href='#demo']").forEach((link) => link.addEventListener("click", () => {
      wantPlay = true; inView = true;
      video.muted = false; syncSound();
      tryPlay();
    }));

    if (track) window.addEventListener("resize", () => { scrollToWord(cur, false); paintWheel(); });
    words.forEach((x, k) => { x.setAttribute("aria-selected", String(k === 0)); x.tabIndex = k === 0 ? 0 : -1; });
    requestAnimationFrame(() => { scrollToWord(0, false); paintWheel(); });
    syncSound();
  }

  /* ── departments showcase (homepage): tabs beside one real screenshot ──
     Arrow keys move between tabs; a panel's images load only when it is shown. */
  function wireDepts() {
    const root = $("[data-depts]");
    if (!root) return;
    const tabs = $$("[role=tab]", root);
    const panels = tabs.map((t) => document.getElementById(t.getAttribute("aria-controls")));
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    function pick(i, focus) {
      tabs.forEach((t, k) => {
        const on = k === i;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
        panels[k].hidden = !on;
      });
      if (focus) tabs[i].focus({ preventScroll: true });
      // keep the picked tab in view on the phone scroller
      const bar = tabs[i].parentElement;
      if (bar.scrollWidth > bar.clientWidth + 4) {
        const left = tabs[i].offsetLeft - (bar.clientWidth - tabs[i].offsetWidth) / 2;
        bar.scrollTo({ left, behavior: calm ? "auto" : "smooth" });
      }
    }
    tabs.forEach((t, i) => {
      t.addEventListener("click", () => pick(i));
      t.addEventListener("keydown", (e) => {
        const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
        if (step) { e.preventDefault(); pick((i + step + tabs.length) % tabs.length, true); }
        else if (e.key === "Home" || e.key === "End") { e.preventDefault(); pick(e.key === "Home" ? 0 : tabs.length - 1, true); }
      });
    });
  }

  /* ── film players (features page): the hero player's look, for any film ──
     Tap to play with sound; one film plays at a time; the progress line
     seeks; full screen; pauses when scrolled away. */
  function wireFilms() {
    const films = $$("[data-film]");
    if (!films.length) return;
    const fmt = (t) => { t = Math.max(0, Math.floor(t || 0)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`; };
    const all = [];
    films.forEach((root) => {
      const player = $("[data-film-player]", root);
      const video = $("video", player);
      const bar = $("[data-film-bar]", root);
      const seek = $("[data-film-seek]", root);
      const sound = $("[data-film-sound]", root);
      const soundLabel = $("[data-film-sound-label]", root);
      const time = $("[data-film-time]", root);
      const total = time ? time.textContent : "";
      let raf = 0;
      all.push(video);

      const syncSound = () => {
        sound.setAttribute("aria-pressed", String(!video.muted));
        soundLabel.textContent = video.muted ? "Sound on" : "Mute";
      };
      const paint = () => {
        const p = video.duration ? video.currentTime / video.duration : 0;
        bar.style.transform = `scaleX(${p.toFixed(4)})`;
        seek.setAttribute("aria-valuenow", String(Math.round(p * 100)));
        if (time && video.duration) time.textContent = `${fmt(video.currentTime)} / ${fmt(video.duration)}`;
      };
      const syncPlay = () => {
        const paused = video.paused;
        player.classList.toggle("paused", paused);
        $$("[data-film-toggle]", root).forEach((b) => b.setAttribute("aria-label", paused ? "Play" : "Pause"));
        cancelAnimationFrame(raf);
        if (!paused) { const tick = () => { paint(); raf = requestAnimationFrame(tick); }; raf = requestAnimationFrame(tick); }
      };
      const play = () => {
        all.forEach((v) => { if (v !== video && !v.paused) v.pause(); });
        const p = video.play();
        if (p) p.catch(() => { video.muted = true; syncSound(); video.play().catch(() => {}); });
      };
      const toggle = () => (video.paused ? play() : video.pause());

      video.addEventListener("click", toggle);
      $$("[data-film-toggle]", root).forEach((b) => b.addEventListener("click", toggle));
      sound.addEventListener("click", () => { video.muted = !video.muted; syncSound(); });
      $("[data-film-full]", root).addEventListener("click", () => {
        const el = video.requestFullscreen ? video : player;
        (el.requestFullscreen || el.webkitRequestFullscreen || video.webkitEnterFullscreen || (() => {})).call(el);
      });
      const seekTo = (clientX) => {
        if (!video.duration) return;
        const r = seek.getBoundingClientRect();
        video.currentTime = Math.min(1, Math.max(0, (clientX - r.left) / r.width)) * video.duration;
        paint();
      };
      seek.addEventListener("click", (e) => { if (video.readyState) seekTo(e.clientX); else { play(); } });
      seek.addEventListener("keydown", (e) => {
        const step = { ArrowRight: 5, ArrowLeft: -5 }[e.key];
        if (step && video.duration) { e.preventDefault(); video.currentTime = Math.min(video.duration, Math.max(0, video.currentTime + step)); paint(); }
      });
      video.addEventListener("play", syncPlay);
      video.addEventListener("pause", syncPlay);
      video.addEventListener("ended", () => { bar.style.transform = "scaleX(1)"; if (time) time.textContent = total; });
      if ("IntersectionObserver" in window) {
        new IntersectionObserver(([en]) => { if (!en.isIntersecting && !video.paused) video.pause(); }, { threshold: 0.2 }).observe(player);
      }
      video.muted = false;
      syncSound();
    });
  }

  /* ── agent run card (plays when scrolled into view, then loops) ───────── */
  function wireRun() {
    const card = $("[data-run]");
    if (!card) return;
    const steps = $$(".steps-run li", card);
    const result = $(".run-result", card);
    let playing = false;
    async function play() {
      if (playing) return;
      playing = true;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      while (true) {
        steps.forEach((s) => s.className = "");
        result.classList.remove("show");
        await wait(500);
        for (const s of steps) {
          s.className = "show working";
          await wait(reduceMotion ? 0 : 900 + Math.random() * 500);
          s.className = "show ok";
        }
        result.classList.add("show");
        if (reduceMotion) return;
        await wait(5200);
      }
    }
    if ("IntersectionObserver" in window) {
      const io = new IntersectionObserver(([en]) => { if (en.isIntersecting) { play(); io.disconnect(); } }, { threshold: 0.35 });
      io.observe(card);
    } else play();
  }

  /* ── crew cards highlight their mascot ────────────────────────────────── */
  function wireCrew() {
    $$(".crew-card[data-for]").forEach((c) => {
      c.addEventListener("mouseenter", () => {
        const m = $(`.crew-stage [data-mascot="${c.dataset.for}"]`);
        if (m) { m.style.transform = "translateY(-10px) scale(1.04)"; m.style.transition = "transform .35s cubic-bezier(.2,.8,.2,1)"; }
      });
      c.addEventListener("mouseleave", () => {
        const m = $(`.crew-stage [data-mascot="${c.dataset.for}"]`);
        if (m) m.style.transform = "";
      });
    });
  }

  function wireYear() { $$("[data-year]").forEach((e) => (e.textContent = new Date().getFullYear())); }

  /* ── plugins: three drifting rows of app tiles ────────────────────────── */
  const APP_ROWS = [
    ["whatsapp", "gmail", "googledrive", "googledocs", "googlesheets", "googlecalendar", "linkedin", "telegram", "slack", "hubspot", "notion", "outlook", "shopify", "zoom"],
    ["salesforce", "github", "tiktok", "pinterest", "airtable", "asana", "trello", "canva", "figma", "dropbox", "stripe", "discord", "calendly", "googlemeet"],
    ["youtube", "instagram", "reddit", "twitter", "spotify", "mailchimp", "clickup", "linear", "jira", "intercom", "zendesk", "quickbooks", "microsoft_teams", "gemini"],
  ];
  function wireApps() {
    const wall = $("[data-app-wall]");
    if (!wall) return;
    wall.innerHTML = APP_ROWS.map((row, i) => {
      // two copies per row so the -50% marquee loop is seamless
      const tiles = row.concat(row).map((a) => `<span class="app-tile"><img src="assets/apps/${a}.svg" alt="" width="44" height="44" decoding="async"></span>`).join("");
      return `<div class="app-row${i % 2 ? " rev" : ""}">${tiles}</div>`;
    }).join("");
  }

  /* ── plugins: a prompt box that types real requests, apps as chips ────── */
  const APP = {
    sheets: ["googlesheets", "Google Sheet", "#188038"], gmail: ["gmail", "Gmail", "#d93025"], slack: ["slack", "Slack", "#611f69"],
    stripe: ["stripe", "Stripe", "#635bff"], hubspot: ["hubspot", "HubSpot", "#ff5c35"], notion: ["notion", "Notion", "#16161b"],
    drive: ["googledrive", "Google Drive", "#1a73e8"], outlook: ["outlook", "Outlook", "#0f6cbd"], asana: ["asana", "Asana", "#f06a6a"],
    calendar: ["googlecalendar", "Google Calendar", "#1a73e8"], linkedin: ["linkedin", "LinkedIn", "#0a66c2"], shopify: ["shopify", "Shopify", "#5e8e3e"],
  };
  const PROMPTS = [
    ["I have 300 leads in this ", "@sheets", " — write a personal intro for each one and save them as drafts in ", "@gmail", "."],
    ["Every Monday, post last week's sales from ", "@stripe", " in #team on ", "@slack", "."],
    ["Turn my meeting notes in ", "@notion", " into a client proposal and share it from ", "@drive", "."],
    ["Summarise today's unread ", "@outlook", " emails and add anything I need to do to ", "@asana", "."],
    ["Find everyone who signed up this week in ", "@hubspot", " and book intro calls on my ", "@calendar", "."],
    ["Check which ", "@shopify", " orders haven't shipped yet and email each customer an update in ", "@gmail", "."],
  ];
  function wirePromptDemo() {
    const out = $("[data-pd-text]");
    if (!out) return;
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const chip = (key) => {
      const [slug, name, color] = APP[key];
      const el = document.createElement("span");
      el.className = "pd-chip"; el.style.setProperty("--chip", color);
      el.innerHTML = `<img src="assets/apps/${slug}.svg" alt="">${name}`;
      return el;
    };
    let visible = true;
    if ("IntersectionObserver" in window) new IntersectionObserver(([e]) => { visible = e.isIntersecting; }).observe(out);
    (async () => {
      for (let i = 0; ; i = (i + 1) % PROMPTS.length) {
        out.textContent = "";
        for (const part of PROMPTS[i]) {
          if (part[0] === "@") { out.appendChild(chip(part.slice(1))); await wait(260); continue; }
          const t = document.createTextNode("");
          out.appendChild(t);
          for (const ch of part) {
            while (!visible) await wait(400);
            t.data += ch;
            await wait(ch === " " ? 22 : 26 + Math.random() * 38);
          }
        }
        await wait(2600);
        // erase from the end, a few characters at a time
        while (out.lastChild) {
          const n = out.lastChild;
          if (n.nodeType === 3 && n.data.length > 3) n.data = n.data.slice(0, -3); else n.remove();
          await wait(12);
        }
        await wait(380);
      }
    })();
  }

  /* ── open source: GitHub button + "Mind helping us improve?" ──────────────
     The app needs no account. After a download or a GitHub visit, people who
     aren't signed in land on signin.html with a skippable pop-up asking them to
     sign up so we know who's using CantoWork. */
  const GITHUB_URL = "https://github.com/Savitech2011/cantowork";
  const GH_ICON = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="currentColor" d="M12 .5a11.5 11.5 0 0 0-3.64 22.41c.58.1.79-.25.79-.56v-2c-3.2.7-3.88-1.37-3.88-1.37-.52-1.33-1.28-1.69-1.28-1.69-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.69 0-1.26.45-2.29 1.19-3.1-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11 11 0 0 1 5.79 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.12 3.05.74.81 1.18 1.84 1.18 3.1 0 4.42-2.69 5.39-5.26 5.68.41.36.78 1.06.78 2.14v3.17c0 .31.21.67.8.56A11.5 11.5 0 0 0 12 .5z"/></svg>';
  function signedIn() {
    try { return !!localStorage.getItem("cw-auth"); } catch { return false; }
  }
  function afterDownload() {
    location.assign(signedIn() ? "download.html?started=1" : "signin.html?from=download");
  }
  function wireGitHub() {
    const go = () => { if (!signedIn()) setTimeout(() => location.assign("signin.html?from=github"), 400); };
    $$(".nav-cta").forEach((cta) => {
      if ($(".nav-gh", cta)) return;
      const a = document.createElement("a");
      a.className = "btn btn-secondary btn-sm nav-gh";
      a.href = GITHUB_URL; a.target = "_blank"; a.rel = "noopener";
      a.setAttribute("aria-label", "CantoWork on GitHub");
      a.innerHTML = `${GH_ICON}<span>GitHub</span>`;
      a.addEventListener("click", go);
      cta.insertBefore(a, $("[data-download]", cta) || null);
    });
    $$(".nav-links").forEach((links) => {
      if ($(".nav-gh-m", links)) return;
      const a = document.createElement("a");
      a.className = "nav-mobile-only nav-gh-m"; a.href = GITHUB_URL; a.target = "_blank"; a.rel = "noopener";
      a.textContent = "GitHub"; a.addEventListener("click", go);
      links.appendChild(a);
    });
  }
  function wireImprove() {
    const from = new URLSearchParams(location.search).get("from");
    if (!document.body.classList.contains("auth")) return;          // signin.html only
    if ((from !== "download" && from !== "github") || signedIn()) return;
    const later = from === "download" ? "download.html?started=1" : "index.html";
    const box = document.createElement("div");
    box.className = "improve-scrim";
    box.innerHTML = `<div class="improve-modal" role="dialog" aria-modal="true" aria-labelledby="improve-title">
      <span class="improve-badge"><i></i>${from === "download" ? "Your download has started" : "Thanks for checking out the code"}</span>
      <h2 id="improve-title">Mind helping us improve?</h2>
      <p>CantoWork is free and open source, and you don't need an account to use it. A free account tells us who's using it, so we know what to build next. It also lets you share skills and run automations in the cloud.</p>
      <div class="improve-actions">
        <button class="btn btn-secondary" type="button" data-later>Maybe later</button>
        <button class="btn btn-primary" type="button" data-yes>Sign up</button>
      </div>
      <p class="improve-fine">It takes a few seconds, and we never sell your data. <a href="privacy.html">Privacy</a></p>
    </div>`;
    document.body.appendChild(box);
    document.documentElement.style.overflow = "hidden";
    const hide = () => { box.hidden = true; document.documentElement.style.overflow = ""; };
    $("[data-yes]", box).onclick = hide;
    $("[data-later]", box).onclick = () => location.assign(later);
    box.addEventListener("click", (e) => { if (e.target === box) hide(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
    setTimeout(() => $("[data-yes]", box)?.focus({ preventScroll: true }), 60);
  }

  // A link to #some-faq opens that <details> answer.
  function wireDetailsHash() {
    const open = () => {
      const el = location.hash && document.getElementById(location.hash.slice(1));
      if (el && el.tagName === "DETAILS") el.open = true;
    };
    window.addEventListener("hashchange", open);
    open();
  }

  document.addEventListener("DOMContentLoaded", () => {
    wireGitHub(); wireImprove(); wireDetailsHash();
    wireNav(); wireFlow(); wireMatrices(); wireAudience(); wireDepts(); wireFilms(); wireRun(); wireCrew(); wireYear(); wireDownloads(); wireApps(); wirePromptDemo();
  });
})();
