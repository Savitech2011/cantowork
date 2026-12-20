/* ═══════════════════════════════════════════════════════════════════════
   Business Builder — workspace themes
   A full-page living background behind every panel (the panels are glass,
   so the scene shows through). Plain canvas 2D, one rAF loop, DPR ≤ 1.5,
   cloud sprites pre-rendered once, paused when the tab is hidden, a still
   frame for reduced motion.

     window.BizThemes.list           [{id, name, mode}]
     window.BizThemes.apply(id)      switch scene + light/dark tokens
     window.BizThemes.run(canvas,id) draw a scene into any canvas (thumbs)
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const THEMES = [
    { id: "night", name: "Night sky", mode: "dark", sky: ["#070b16", "#111a2e", "#1c2742"], cloud: [62, 78, 112], cloudA: 0.42, stars: 1 },
    { id: "aurora", name: "Aurora", mode: "dark", sky: ["#04090f", "#08151d", "#0d1f2a"], cloud: [30, 52, 70], cloudA: 0.3, stars: 0.8, aurora: true },
    { id: "dusk", name: "Dusk", mode: "dark", sky: ["#120d24", "#2a1a3d", "#53304d"], cloud: [120, 86, 130], cloudA: 0.34, stars: 0.6 },
    { id: "daybreak", name: "Daybreak", mode: "light", sky: ["#b9d4f5", "#dbe8fa", "#f3f6fc"], cloud: [255, 255, 255], cloudA: 0.85, stars: 0 },
    { id: "sand", name: "Sand", mode: "light", sky: ["#f2dcc7", "#f6e8dc", "#faf5ef"], cloud: [255, 250, 244], cloudA: 0.8, stars: 0 },
    { id: "paper", name: "Paper", mode: "light", sky: ["#efede8", "#f4f2ee", "#f8f7f4"], cloud: [255, 255, 255], cloudA: 0.55, stars: 0, still: true },
  ];
  const KEY = "cw:biz:theme";
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const rnd = (a, b) => a + Math.random() * (b - a);

  function cloudSprite(rgb, alpha, w, h, seed) {
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    const x = c.getContext("2d");
    let s = seed;
    const r = () => ((s = (s * 9301 + 49297) % 233280) / 233280);
    const puffs = 26;
    for (let i = 0; i < puffs; i++) {
      const px = w * (0.12 + r() * 0.76), py = h * (0.35 + r() * 0.4) - (Math.abs(px - w / 2) / w) * h * 0.25;
      const pr = Math.min(w, h) * (0.16 + r() * 0.26);
      const g = x.createRadialGradient(px, py, 0, px, py, pr);
      const a = alpha * (0.18 + r() * 0.22);
      g.addColorStop(0, `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a})`);
      g.addColorStop(0.6, `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a * 0.45})`);
      g.addColorStop(1, `rgba(${rgb[0]},${rgb[1]},${rgb[2]},0)`);
      x.fillStyle = g;
      x.beginPath(); x.arc(px, py, pr, 0, Math.PI * 2); x.fill();
    }
    return c;
  }

  function scene(ctx, t0, opts) {
    let W = 0, H = 0, clouds = [], stars = [], sky = null;
    function resize(w, h) {
      W = w; H = h;
      sky = ctx.createLinearGradient(0, 0, 0, H);
      sky.addColorStop(0, t0.sky[0]); sky.addColorStop(0.55, t0.sky[1]); sky.addColorStop(1, t0.sky[2]);
      const n = opts.thumb ? 5 : 9;
      clouds = Array.from({ length: n }, (_, i) => {
        const cw = rnd(0.45, 0.95) * Math.max(W, 600), ch = cw * rnd(0.35, 0.5);
        return { img: cloudSprite(t0.cloud, t0.cloudA, Math.round(cw), Math.round(ch), 11 + i * 37), x: rnd(-0.3, 1) * W, y: rnd(-0.15, 0.85) * H, v: rnd(4, 11) * (i % 2 ? 1 : 0.7) };
      });
      const ns = t0.stars ? Math.round((W * H) / (opts.thumb ? 3500 : 5200) * t0.stars) : 0;
      stars = Array.from({ length: ns }, () => ({ x: Math.random() * W, y: Math.random() * H * 0.9, r: rnd(0.3, 1.2), p: rnd(0, 6.28), s: rnd(0.6, 1.8) }));
    }
    function aurora(t) {
      for (let b = 0; b < 3; b++) {
        ctx.beginPath();
        const base = H * (0.22 + b * 0.09);
        for (let x = 0; x <= W; x += 24) {
          const y = base + Math.sin(x * 0.004 + t * 0.15 + b) * 40 + Math.sin(x * 0.011 - t * 0.22) * 18;
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.lineTo(W, 0); ctx.lineTo(0, 0); ctx.closePath();
        const g = ctx.createLinearGradient(0, base - 160, 0, base + 40);
        const col = ["40,220,170", "90,140,255", "170,90,255"][b];
        g.addColorStop(0, `rgba(${col},0)`); g.addColorStop(0.8, `rgba(${col},0.10)`); g.addColorStop(1, `rgba(${col},0)`);
        ctx.fillStyle = g; ctx.fill();
      }
    }
    function frame(t, dt) {
      ctx.fillStyle = sky; ctx.fillRect(0, 0, W, H);
      for (const s of stars) {
        const a = 0.35 + 0.5 * Math.abs(Math.sin(t * s.s + s.p));
        ctx.fillStyle = `rgba(255,255,255,${a})`;
        ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 6.283); ctx.fill();
      }
      if (t0.aurora) aurora(t);
      for (const c of clouds) {
        if (!opts.still) c.x += c.v * dt;
        if (c.x > W + 40) c.x = -c.img.width - 40;
        ctx.drawImage(c.img, c.x, c.y);
      }
    }
    return { resize, frame };
  }

  function run(canvas, id, opts = {}) {
    const t0 = THEMES.find((t) => t.id === id) || THEMES[0];
    const ctx = canvas.getContext("2d", { alpha: false });
    const sc = scene(ctx, t0, { ...opts, still: opts.still || t0.still || reduce });
    let raf = 0, last = 0, alive = true, W = 0, H = 0, start = performance.now();
    function size() {
      const r = canvas.getBoundingClientRect();
      W = Math.max(1, r.width); H = Math.max(1, r.height);
      const dpr = Math.min(devicePixelRatio || 1, opts.thumb ? 1 : 1.5);
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      sc.resize(W, H);
      sc.frame((performance.now() - start) / 1000, 0);
    }
    function loop(now) {
      raf = 0;
      if (!alive) return;
      const dt = last ? Math.min(0.1, (now - last) / 1000) : 0;
      last = now;
      sc.frame((now - start) / 1000, dt);
      if (!(opts.still || t0.still || reduce) && !document.hidden) raf = requestAnimationFrame(loop);
    }
    const ro = new ResizeObserver(size); ro.observe(canvas);
    size();
    if (!(opts.still || t0.still || reduce)) raf = requestAnimationFrame(loop);
    const vis = () => { if (!document.hidden && alive && !raf && !(opts.still || t0.still || reduce)) { last = 0; raf = requestAnimationFrame(loop); } };
    document.addEventListener("visibilitychange", vis);
    return { stop() { alive = false; cancelAnimationFrame(raf); ro.disconnect(); document.removeEventListener("visibilitychange", vis); } };
  }

  let current = null, running = null;
  function get() { try { return localStorage.getItem(KEY) || "night"; } catch { return "night"; } }
  function apply(id) {
    const t = THEMES.find((x) => x.id === id) || THEMES[0];
    current = t.id;
    try { localStorage.setItem(KEY, t.id); } catch { /* storage blocked */ }
    document.documentElement.setAttribute("data-theme", t.mode);
    document.documentElement.dataset.bizTheme = t.id;
    const cv = document.getElementById("bz-bg");
    if (cv) { if (running) running.stop(); running = run(cv, t.id); }
    window.dispatchEvent(new CustomEvent("biz:theme", { detail: t }));
  }

  window.BizThemes = { list: THEMES, apply, run, get current() { return current || get(); }, saved: get };
})();
