/* ═══════════════════════════════════════════════════════════════════════
   CantoCode themes — animated backgrounds behind the workspace.

   window.CCScenes   the four built-in scenes, drawn on a <canvas>
                     run(canvas, id, {thumb, still}) → {event, setMotion, stop}
   window.CCBackdrop the layer behind the app: built-in canvas, or a custom
                     theme (AI image / video + a sandboxed code scene on top)

   Scenes are plain canvas 2D: one rAF loop, DPR capped at 1.5, static layers
   pre-rendered on resize, paused while the window is hidden.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const TAU = Math.PI * 2;
  const rnd = (a, b) => a + Math.random() * (b - a);
  const pick = (arr) => arr[(Math.random() * arr.length) | 0];
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const smooth = (e0, e1, x) => { const t = clamp((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t); };
  function offscreen(w, h) { const c = document.createElement("canvas"); c.width = Math.max(1, w | 0); c.height = Math.max(1, h | 0); return c; }
  // how busy a spot may be: calm in the middle column where the chat sits
  const edge = (x, W) => 0.32 + 0.68 * smooth(0.12, 0.34, Math.abs(x / W - 0.5));

  /* ─────────────────────────────────────────────────────────────────────
     1. CODE RAIN — glyph columns in two depths, bright heads, long trails
     ───────────────────────────────────────────────────────────────────── */
  function codeRain(ctx, o) {
    const GLYPHS = "ｦｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ0123456789Z:.=*+-<>¦";
    let W = 0, H = 0, drops = [], bg = null, surge = 0;
    const g = () => GLYPHS[(Math.random() * GLYPHS.length) | 0];
    function make(layer, x, fs) {
      const len = (rnd(14, 38) * (layer ? 1 : 0.8)) | 0;
      return { layer, x, fs, y: rnd(-H / fs, H / fs), v: rnd(5, 13) * (layer ? 1 : 0.6), len,
        chars: Array.from({ length: len }, g), a: 0.55 + 0.45 * edge(x, W) };
    }
    function resize(w, h) {
      W = w; H = h; drops = [];
      const near = o.thumb ? 9 : 17, far = o.thumb ? 6 : 12;
      for (let x = near / 2; x < W; x += near) if (Math.random() < 0.82) drops.push(make(1, x, near));
      for (let x = far / 2; x < W; x += far) if (Math.random() < 0.7) drops.push(make(0, x, far));
      drops.sort((a, b) => a.layer - b.layer);
      bg = offscreen(W, H); const b = bg.getContext("2d");
      b.fillStyle = "#010503"; b.fillRect(0, 0, W, H);
      const glow = b.createRadialGradient(W * 0.5, H * 1.1, 0, W * 0.5, H * 1.1, H * 1.1);
      glow.addColorStop(0, "rgba(16,90,48,0.32)"); glow.addColorStop(1, "rgba(0,0,0,0)");
      b.fillStyle = glow; b.fillRect(0, 0, W, H);
    }
    function frame(t, dt) {
      ctx.drawImage(bg, 0, 0, W, H);
      surge = Math.max(0, surge - dt * 0.8);
      let font = 0;
      for (const d of drops) {
        if (font !== d.fs) { font = d.fs; ctx.font = `${d.fs}px "MS Gothic","Yu Gothic","Geist Mono",monospace`; ctx.textAlign = "center"; ctx.textBaseline = "top"; }
        d.y += d.v * (1 + surge * 2.5) * dt;
        if ((d.y - d.len) * d.fs > H) { Object.assign(d, make(d.layer, d.x, d.fs)); d.y = rnd(-12, 0); }
        const head = Math.floor(d.y);
        const base = (d.layer ? 1 : 0.5) * d.a;
        for (let i = 0; i < d.len; i++) {
          const row = head - i, y = row * d.fs;
          if (y < -d.fs || y > H) continue;
          if (Math.random() < 0.012) d.chars[i] = g();
          if (i === 0) {
            ctx.fillStyle = `rgba(214,255,228,${Math.min(1, base * 1.25 + surge * 0.4)})`;
          } else {
            const f = Math.pow(1 - i / d.len, 1.15);
            ctx.fillStyle = `hsla(${142 - i * 0.3},100%,${40 + f * 22}%,${base * (0.12 + f * 0.88)})`;
          }
          ctx.fillText(d.chars[(i + row) % d.len], d.x, y);
        }
      }
    }
    return { resize, frame, fps: o.thumb ? 24 : 30, event(n) { if (n === "turn_end") surge = 1; }, busy: () => surge > 0 };
  }

  /* ─────────────────────────────────────────────────────────────────────
     2. SYNTHWAVE SUNSET — striped sun, wireframe peaks, endless neon grid
     ───────────────────────────────────────────────────────────────────── */
  function synthwave(ctx, o) {
    let W = 0, H = 0, hy = 0, sky = null, hills = null, sunC = null, R = 0, sx = 0, sy = 0;
    let stars = [], shoot = [], flare = 0;
    function peaks(b, x0, x1, base, hmax, seed, glow) {
      const pts = [[x0, base]]; let x = x0, i = 0;
      while (x < x1) { x += rnd(28, 70) * (o.thumb ? 0.35 : 1); i++; pts.push([Math.min(x, x1), base - (i % 2 ? rnd(0.45, 1) : rnd(0.12, 0.4)) * hmax]); }
      pts.push([x1, base]);
      // fill
      const fill = b.createLinearGradient(0, base - hmax, 0, base);
      fill.addColorStop(0, "#2a0b4a"); fill.addColorStop(1, "#12031f");
      b.beginPath(); pts.forEach(([px, py], k) => k ? b.lineTo(px, py) : b.moveTo(px, py)); b.closePath();
      b.fillStyle = fill; b.fill();
      // inner wireframe facets
      b.strokeStyle = "rgba(90,220,255,0.18)"; b.lineWidth = 1;
      for (let k = 1; k < pts.length - 1; k++) {
        const [px, py] = pts[k];
        b.beginPath(); b.moveTo(px, py); b.lineTo(px + rnd(-30, 30), base); b.stroke();
        if (pts[k + 1]) { b.beginPath(); b.moveTo(px, py); b.lineTo((px + pts[k + 1][0]) / 2, base - hmax * 0.08); b.stroke(); }
      }
      // neon ridge
      b.shadowColor = glow; b.shadowBlur = o.thumb ? 6 : 16;
      b.strokeStyle = glow; b.lineWidth = o.thumb ? 1 : 1.8;
      b.beginPath(); pts.slice(0, -1).forEach(([px, py], k) => k ? b.lineTo(px, py) : b.moveTo(px, py)); b.stroke();
      b.shadowBlur = 0;
    }
    function resize(w, h) {
      W = w; H = h; hy = Math.round(H * 0.68);
      R = Math.min(W * 0.2, H * 0.3); sx = W * 0.79; sy = hy - R * 0.42;
      sky = offscreen(W, H); const b = sky.getContext("2d");
      const g = b.createLinearGradient(0, 0, 0, hy);
      g.addColorStop(0, "#07021a"); g.addColorStop(0.45, "#1c0640"); g.addColorStop(0.8, "#4a0f63"); g.addColorStop(1, "#8a1f6e");
      b.fillStyle = g; b.fillRect(0, 0, W, hy);
      const f = b.createLinearGradient(0, hy, 0, H);
      f.addColorStop(0, "#2b0838"); f.addColorStop(0.35, "#160424"); f.addColorStop(1, "#090114");
      b.fillStyle = f; b.fillRect(0, hy, W, H - hy);
      // big glow behind the sun
      const sg = b.createRadialGradient(sx, sy, R * 0.4, sx, sy, R * 2.6);
      sg.addColorStop(0, "rgba(255,90,170,0.34)"); sg.addColorStop(1, "rgba(255,60,160,0)");
      b.fillStyle = sg; b.fillRect(0, 0, W, hy);
      hills = offscreen(W, H); const m = hills.getContext("2d");
      peaks(m, -20, W * 0.36, hy, H * 0.3, 1, "#3ff0ff");
      peaks(m, W * 0.62, W * 1.02, hy, H * 0.2, 2, "#b45cff");
      peaks(m, W * 0.86, W + 20, hy, H * 0.34, 3, "#3ff0ff");
      sunC = offscreen(R * 2 + 4, R * 2 + 4);
      stars = Array.from({ length: o.thumb ? 40 : 170 }, () => ({ x: rnd(0, W), y: hy * 0.85 * Math.random() ** 1.4, r: rnd(0.4, 1.4), p: rnd(0, TAU), s: rnd(0.6, 2) }));
    }
    function drawSun(t) {
      const c = sunC.getContext("2d"), s = R + 2;
      c.globalCompositeOperation = "source-over";
      c.clearRect(0, 0, sunC.width, sunC.height);
      const g = c.createLinearGradient(0, 2, 0, 2 + R * 2);
      g.addColorStop(0, "#ffe27a"); g.addColorStop(0.45, "#ff9b55"); g.addColorStop(0.75, "#ff4f8b"); g.addColorStop(1, "#d61f9f");
      c.fillStyle = g; c.beginPath(); c.arc(s, s, R, 0, TAU); c.fill();
      c.globalCompositeOperation = "destination-out";
      const gap = R * 0.16, off = (t * R * 0.05) % gap;
      for (let y = s - R * 0.05 + off - gap; y < s + R; y += gap) {
        const k = clamp((y - (s - R * 0.05)) / R, 0, 1);
        const th = 1 + k * gap * 0.55;
        if (y > s - R * 0.1) c.fillRect(0, y, sunC.width, th);
      }
      c.globalCompositeOperation = "source-over";
    }
    function frame(t, dt) {
      ctx.drawImage(sky, 0, 0, W, H);
      for (const s of stars) {
        const a = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * s.s + s.p));
        ctx.fillStyle = `rgba(255,236,255,${a * 0.85})`; ctx.fillRect(s.x, s.y, s.r, s.r);
      }
      // shooting stars
      if (!o.thumb && Math.random() < dt * 0.12) shoot.push({ x: rnd(W * 0.05, W * 0.6), y: rnd(10, hy * 0.4), life: 1 });
      for (const s of shoot) {
        s.life -= dt * 1.1; s.x += dt * 520; s.y += dt * 170;
        const g = ctx.createLinearGradient(s.x - 90, s.y - 30, s.x, s.y);
        g.addColorStop(0, "rgba(255,255,255,0)"); g.addColorStop(1, `rgba(255,240,255,${Math.max(0, s.life)})`);
        ctx.strokeStyle = g; ctx.lineWidth = 1.4; ctx.beginPath(); ctx.moveTo(s.x - 90, s.y - 30); ctx.lineTo(s.x, s.y); ctx.stroke();
      }
      shoot = shoot.filter((s) => s.life > 0);
      // sun (a soft breathing glow + flare on finished work)
      flare = Math.max(0, flare - dt * 0.6);
      const pulse = 0.5 + 0.5 * Math.sin(t * 0.8);
      const halo = ctx.createRadialGradient(sx, sy, R * 0.8, sx, sy, R * (1.5 + flare * 0.8));
      halo.addColorStop(0, `rgba(255,120,160,${0.22 + pulse * 0.08 + flare * 0.4})`); halo.addColorStop(1, "rgba(255,80,160,0)");
      ctx.fillStyle = halo; ctx.fillRect(sx - R * 2.4, sy - R * 2.4, R * 4.8, R * 4.8);
      drawSun(t);
      ctx.save(); ctx.beginPath(); ctx.rect(0, 0, W, hy); ctx.clip();
      ctx.drawImage(sunC, sx - R - 2, sy - R - 2); ctx.restore();
      ctx.drawImage(hills, 0, 0, W, H);
      // horizon haze
      const hz = ctx.createLinearGradient(0, hy - H * 0.08, 0, hy + H * 0.06);
      hz.addColorStop(0, "rgba(255,70,180,0)"); hz.addColorStop(0.55, "rgba(255,90,200,0.28)"); hz.addColorStop(1, "rgba(255,70,180,0)");
      ctx.fillStyle = hz; ctx.fillRect(0, hy - H * 0.08, W, H * 0.14);
      // neon grid
      const vx = W * 0.5, depth = H - hy;
      const gs = ctx.createLinearGradient(0, hy, 0, H);
      gs.addColorStop(0, "rgba(255,60,210,0)"); gs.addColorStop(0.25, "rgba(255,60,210,0.55)"); gs.addColorStop(1, "rgba(255,110,230,0.95)");
      const N = 16, phase = (t * 0.55) % 1;
      for (const [lw, al] of [[o.thumb ? 2 : 4, 0.18], [1, 1]]) {
        ctx.globalAlpha = al; ctx.strokeStyle = gs; ctx.lineWidth = lw; ctx.beginPath();
        for (let i = 0; i < N; i++) {
          const z = (i + phase) / N, y = hy + depth * z * z * z * 1.04;
          ctx.moveTo(0, y); ctx.lineTo(W, y);
        }
        const span = W * 2.4, cols = o.thumb ? 14 : 28;
        for (let j = -cols; j <= cols; j++) {
          const bx = vx + (j / cols) * span;
          ctx.moveTo(vx + (bx - vx) * 0.02, hy); ctx.lineTo(bx, H);
        }
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
      // floor fog toward the horizon
      const fog = ctx.createLinearGradient(0, hy, 0, hy + depth * 0.4);
      fog.addColorStop(0, "rgba(60,8,70,0.85)"); fog.addColorStop(1, "rgba(60,8,70,0)");
      ctx.fillStyle = fog; ctx.fillRect(0, hy, W, depth * 0.4);
    }
    return { resize, frame, event(n) { if (n === "turn_end") { flare = 1; for (let i = 0; i < 3; i++) shoot.push({ x: rnd(W * 0.1, W * 0.5), y: rnd(10, hy * 0.35), life: 1 + i * 0.2 }); } },
      busy: () => flare > 0 || shoot.length > 0 };
  }

  /* ─────────────────────────────────────────────────────────────────────
     3. WINTER NIGHT — snow, ASCII pines, a warm cabin, fireworks on finish
     ───────────────────────────────────────────────────────────────────── */
  function winter(ctx, o) {
    let W = 0, H = 0, bg = null, fg = null, flakes = [], twinkles = [], lights = [], cabin = null;
    let rockets = [], sparks = [], blooms = [], flash = 0, wind = 0;
    const MONO = '"Cascadia Mono","Consolas","Geist Mono",monospace';
    const PALETTES = [["#ff6ad5", "#ffd1f3"], ["#ffd36b", "#fff3c4"], ["#5ef2d6", "#d8fff7"], ["#b79bff", "#efe6ff"], ["#ff8a5c", "#ffe0cc"], ["#7cc6ff", "#e3f3ff"]];

    function tree(b, cx, baseY, rows, fs, alpha, store) {
      b.font = `${fs}px ${MONO}`; b.textAlign = "left"; b.textBaseline = "alphabetic";
      const cw = fs * 0.6, lh = fs * 0.92;
      for (let r = 0; r < rows; r++) {
        const half = Math.max(1, Math.round((r + 1) * 0.52 + (r % 3 === 0 ? -0.6 : 0.4)));
        const y = baseY - (rows - r) * lh;
        for (let k = -half; k < half; k++) {
          const left = k < 0;
          let ch = left ? pick(["/", "/", "/", ":", "/"]) : pick(["\\", "\\", "\\", ":", "\\"]);
          let col = `rgba(${left ? "64,190,170" : "38,140,138"},${alpha})`;
          const snowy = (left && k === -half) || Math.random() < 0.06;
          if (snowy) col = `rgba(235,240,255,${alpha * 0.95})`;
          const x = cx + k * cw;
          if (!snowy && Math.random() < 0.05 && r > 1 && store) { store.push({ x: x + cw / 2, y: y - fs * 0.35, c: pick(PALETTES)[0], p: rnd(0, TAU) }); continue; }
          b.fillStyle = col; b.fillText(ch, x, y);
        }
      }
      b.fillStyle = `rgba(150,110,170,${alpha})`; b.fillText("|_|", cx - cw * 1.5, baseY);
      if (store) store.push({ x: cx, y: baseY - (rows + 0.4) * lh, c: "#ffd36b", p: 0, star: true, fs });
    }
    function resize(w, h) {
      W = w; H = h;
      bg = offscreen(W, H); const b = bg.getContext("2d");
      const g = b.createLinearGradient(0, 0, 0, H);
      g.addColorStop(0, "#0a0a26"); g.addColorStop(0.5, "#1d1747"); g.addColorStop(1, "#3a2a6a");
      b.fillStyle = g; b.fillRect(0, 0, W, H);
      const moon = b.createRadialGradient(W * 0.5, H * 1.05, 0, W * 0.5, H * 1.05, H * 0.9);
      moon.addColorStop(0, "rgba(160,120,255,0.22)"); moon.addColorStop(1, "rgba(0,0,0,0)");
      b.fillStyle = moon; b.fillRect(0, 0, W, H);
      // far, faint tree line
      const k = o.thumb ? 0.45 : 1;
      fg = offscreen(W, H); const f = fg.getContext("2d");
      lights = [];
      for (let x = -10; x < W * 0.28; x += 34 * k) tree(b, x + rnd(-8, 8), H - rnd(16, 40) * k, (rnd(7, 11) * (o.thumb ? 0.6 : 1)) | 0, 10 * k + 2, 0.32, null);
      for (let x = W * 0.74; x < W + 20; x += 34 * k) tree(b, x + rnd(-8, 8), H - rnd(16, 40) * k, (rnd(7, 11) * (o.thumb ? 0.6 : 1)) | 0, 10 * k + 2, 0.32, null);
      // near trees, left and right clusters
      const fs = o.thumb ? 7 : Math.round(clamp(H / 50, 12, 21));
      const plan = [[0.015, 15], [0.07, 21], [0.13, 14], [0.19, 25], [0.245, 17], [0.295, 10], [0.8, 18], [0.845, 25], [0.955, 15], [0.995, 21]];
      for (const [px, rows] of plan) tree(f, W * px, H - 6, Math.round(rows * (o.thumb ? 0.6 : 1) * clamp(H / 880, 0.75, 1.3)), fs, 0.95, lights);
      // snow bank
      const sb = f.createLinearGradient(0, H - 26 * k, 0, H);
      sb.addColorStop(0, "rgba(220,215,255,0)"); sb.addColorStop(1, "rgba(220,215,255,0.22)");
      f.fillStyle = sb; f.fillRect(0, H - 26 * k, W, 26 * k);
      // the cabin
      const cf = o.thumb ? 7 : Math.round(fs * 1.05), cw = cf * 0.6;
      const cx = W * 0.9 - cw * 4.5, cy = H - 8;
      f.clearRect(cx - cw, cy - cf * 4.2, cw * 11, cf * 4.6);   // a clearing for the cabin
      f.font = `${cf}px ${MONO}`; f.textBaseline = "alphabetic";
      const rows = [[" /^^^^^\\", "rgba(235,240,255,0.9)"], ["/^^^^^^^\\", "rgba(235,240,255,0.9)"], ["|  [ ]  |", "rgba(160,140,200,0.9)"], ["|_______|", "rgba(130,110,170,0.9)"]];
      rows.forEach(([s, c], i) => { f.fillStyle = c; f.fillText(s, cx, cy - (rows.length - 1 - i) * cf); });
      lights = lights.filter((l) => !(l.x > cx - cw && l.x < cx + cw * 10 && l.y > cy - cf * 4.2));
      cabin = { x: cx + cw * 4.5, y: cy - cf * 1.35, r: cf * 2.2, cw, cf, wx: cx + cw * 4.5, wy: cy - cf };
      // twinkling + and * glyphs
      twinkles = Array.from({ length: o.thumb ? 26 : 90 }, () => ({ x: rnd(0, W), y: rnd(0, H * 0.7), ch: pick(["+", "+", "*", "·", "✦"]), s: rnd(8, 15) * k, p: rnd(0, TAU), f: rnd(0.4, 1.6) }));
      const count = Math.min(o.thumb ? 70 : 300, (W * H) / 7000);
      flakes = Array.from({ length: count | 0 }, () => flake(true));
    }
    function flake(any) {
      const z = Math.random();
      return { x: rnd(-20, W + 20), y: any ? rnd(-H, H) : rnd(-40, -5), z, r: 0.6 + z * 2.1 * (o.thumb ? 0.6 : 1), v: 18 + z * 46, p: rnd(0, TAU), a: 0.35 + z * 0.6 };
    }
    function burst(x, y) {
      const [c1, c2] = pick(PALETTES), n = o.thumb ? 36 : (rnd(70, 110) | 0), ring = Math.random() < 0.35;
      for (let i = 0; i < n; i++) {
        const ang = (i / n) * TAU + rnd(-0.05, 0.05), sp = ring ? rnd(235, 255) : rnd(60, 290);
        sparks.push({ x, y, vx: Math.cos(ang) * sp * (o.thumb ? 0.5 : 1), vy: Math.sin(ang) * sp * (o.thumb ? 0.5 : 1), life: rnd(1.3, 2.2), max: 2.2, c: Math.random() < 0.25 ? c2 : c1, tw: Math.random() < 0.3 });
      }
      blooms.push({ x, y, c: c1, r: o.thumb ? 20 : 70, life: 1 });
      flash = Math.min(1, flash + 0.5);
    }
    function launch(delay) {
      // ballistic: reaches its apex (the burst point) in T seconds
      const ty = rnd(H * 0.12, H * 0.42), T = rnd(0.75, 1.05), g = (2 * (H + 10 - ty)) / (T * T);
      rockets.push({ x: rnd(W * 0.12, W * 0.88), y: H + 10, ty, g, vy: -g * T, vx: rnd(-20, 20), delay, trail: [] });
    }
    function frame(t, dt) {
      ctx.drawImage(bg, 0, 0, W, H);
      // flash of colored light from the fireworks
      if (flash > 0) { ctx.fillStyle = `rgba(190,140,255,${flash * 0.12})`; ctx.fillRect(0, 0, W, H); flash = Math.max(0, flash - dt * 1.4); }
      // twinkles
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      for (const s of twinkles) {
        const a = Math.max(0, Math.sin(t * s.f + s.p)) * 0.75 * edge(s.x, W);
        if (a < 0.03) continue;
        ctx.font = `${s.s}px ${MONO}`; ctx.fillStyle = `rgba(220,210,255,${a})`; ctx.fillText(s.ch, s.x, s.y);
      }
      // starburst, top right
      const bx = W * 0.86, by = H * 0.13, br = Math.min(W, H) * (o.thumb ? 0.2 : 0.15), rot = t * 0.05, pul = 1 + 0.06 * Math.sin(t * 1.3);
      ctx.save(); ctx.translate(bx, by); ctx.rotate(rot); ctx.lineCap = "round";
      for (let i = 0; i < 22; i++) {
        const a = (i / 22) * TAU, len = br * (i % 2 ? 0.62 : 1) * pul * (0.85 + 0.15 * Math.sin(t * 2 + i));
        ctx.strokeStyle = `rgba(255,95,190,${0.55 + 0.25 * Math.sin(t * 1.7 + i * 1.3)})`; ctx.lineWidth = o.thumb ? 1 : 1.6;
        ctx.beginPath(); ctx.moveTo(Math.cos(a) * br * 0.22, Math.sin(a) * br * 0.22); ctx.lineTo(Math.cos(a) * len, Math.sin(a) * len); ctx.stroke();
      }
      const core = ctx.createRadialGradient(0, 0, 0, 0, 0, br * 0.2);
      core.addColorStop(0, "#f6c9ec"); core.addColorStop(0.8, "#d58cc8"); core.addColorStop(1, "rgba(213,140,200,0)");
      ctx.fillStyle = core; ctx.beginPath(); ctx.arc(0, 0, br * 0.2, 0, TAU); ctx.fill();
      ctx.restore();
      // fireworks
      ctx.globalCompositeOperation = "lighter";
      for (const r of rockets) {
        if (r.delay > 0) { r.delay -= dt; continue; }
        r.vy += r.g * dt; r.y += r.vy * dt; r.x += r.vx * dt; r.trail.push([r.x + rnd(-0.6, 0.6), r.y]); if (r.trail.length > 14) r.trail.shift();
        r.trail.forEach(([x, y], i) => { ctx.fillStyle = `rgba(255,220,180,${(i / r.trail.length) * 0.8})`; ctx.fillRect(x - 1, y, 2, 2); });
        if (r.vy >= 0 || r.y <= r.ty) { burst(r.x, r.y); r.done = true; }
      }
      rockets = rockets.filter((r) => !r.done);
      for (const s of sparks) {
        const drag = Math.pow(0.28, dt); s.vx *= drag; s.vy = s.vy * drag + 95 * dt; s.x += s.vx * dt; s.y += s.vy * dt; s.life -= dt;
        let a = clamp(s.life / s.max, 0, 1); if (s.tw && s.life < 0.8) a *= Math.random() < 0.5 ? 0.2 : 1;
        // a motion streak (the last ~70 ms of flight) with a hot head
        const k = o.thumb ? 0.05 : 0.07;
        ctx.strokeStyle = s.c; ctx.globalAlpha = a * 0.85; ctx.lineWidth = o.thumb ? 1 : 2;
        ctx.beginPath(); ctx.moveTo(s.x - s.vx * k, s.y - s.vy * k); ctx.lineTo(s.x, s.y); ctx.stroke();
        ctx.globalAlpha = a; ctx.fillStyle = "#fff8f0"; ctx.fillRect(s.x - 1, s.y - 1, 2, 2);
      }
      for (const b of blooms) {
        b.life -= dt * 1.8; const a = Math.max(0, b.life), r = b.r * (1.4 - a * 0.4);
        const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r);
        g.addColorStop(0, `rgba(255,255,255,${a * 0.9})`); g.addColorStop(0.25, b.c); g.addColorStop(1, "rgba(0,0,0,0)");
        ctx.globalAlpha = a * 0.6; ctx.fillStyle = g; ctx.fillRect(b.x - r, b.y - r, r * 2, r * 2);
      }
      blooms = blooms.filter((b) => b.life > 0);
      ctx.globalAlpha = 1;
      sparks = sparks.filter((s) => s.life > 0);
      ctx.globalCompositeOperation = "source-over";
      // trees, lights, cabin
      ctx.drawImage(fg, 0, 0, W, H);
      for (const l of lights) {
        const a = l.star ? 0.75 + 0.25 * Math.sin(t * 2) : 0.35 + 0.65 * Math.max(0, Math.sin(t * 1.8 + l.p));
        const r = l.star ? (l.fs || 12) * 0.9 : 5;
        const g = ctx.createRadialGradient(l.x, l.y, 0, l.x, l.y, r);
        g.addColorStop(0, l.c); g.addColorStop(1, "rgba(0,0,0,0)");
        ctx.globalAlpha = a; ctx.fillStyle = g; ctx.fillRect(l.x - r, l.y - r, r * 2, r * 2);
        ctx.fillStyle = "#fff"; ctx.fillRect(l.x - 0.8, l.y - 0.8, 1.6, 1.6);
      }
      ctx.globalAlpha = 1;
      if (cabin) {
        const fl = 0.75 + 0.25 * Math.sin(t * 7) * Math.sin(t * 2.3);
        const g = ctx.createRadialGradient(cabin.wx, cabin.wy, 0, cabin.wx, cabin.wy, cabin.cf * 3);
        g.addColorStop(0, `rgba(255,190,90,${0.55 * fl})`); g.addColorStop(1, "rgba(255,150,60,0)");
        ctx.fillStyle = g; ctx.fillRect(cabin.wx - cabin.cf * 3, cabin.wy - cabin.cf * 3, cabin.cf * 6, cabin.cf * 6);
        ctx.fillStyle = `rgba(255,205,120,${fl})`; ctx.fillRect(cabin.wx - cabin.cw * 0.45, cabin.wy - cabin.cf * 0.62, cabin.cw * 0.9, cabin.cf * 0.55);
      }
      // snow, in front of everything
      wind = Math.sin(t * 0.13) * 14 + Math.sin(t * 0.41) * 6;
      for (const f of flakes) {
        f.y += f.v * dt; f.x += (wind * (0.4 + f.z) + Math.sin(t * 0.9 + f.p) * 8) * dt;
        if (f.y > H + 5) Object.assign(f, flake(false));
        if (f.x > W + 20) f.x = -20; else if (f.x < -20) f.x = W + 20;
        ctx.globalAlpha = f.a * (f.z > 0.75 ? 1 : 0.6 + 0.4 * edge(f.x, W));
        ctx.fillStyle = "#f4f2ff"; ctx.beginPath(); ctx.arc(f.x, f.y, f.r, 0, TAU); ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    function fireworks() { const n = o.thumb ? 3 : 7; for (let i = 0; i < n; i++) launch(i * rnd(0.18, 0.32)); }
    return { resize, frame, debug: () => ({ rockets: rockets.length, sparks: sparks.length, flash }), event(n) { if (n === "turn_end" || n === "fireworks") fireworks(); }, busy: () => rockets.length > 0 || sparks.length > 0 || flash > 0 };
  }

  /* ─────────────────────────────────────────────────────────────────────
     4. CANTO SIGNAL — aurora in the Canto signal colors over a living agent
        network; an orbiting Canto mark; a signal ripple when work finishes
     ───────────────────────────────────────────────────────────────────── */
  function cantoSignal(ctx, o) {
    let W = 0, H = 0, bg = null, low = null, lw = 0, lh = 0, nodes = [], packets = [], ripples = [], grid = null;
    const SIG = [[107, 92, 255], [79, 139, 255], [34, 211, 238], [194, 92, 255]];
    const LINK = o.thumb ? 70 : 150;
    function resize(w, h) {
      W = w; H = h;
      bg = offscreen(W, H); const b = bg.getContext("2d");
      const g = b.createLinearGradient(0, 0, 0, H);
      g.addColorStop(0, "#04051a"); g.addColorStop(0.6, "#070a24"); g.addColorStop(1, "#0b1236");
      b.fillStyle = g; b.fillRect(0, 0, W, H);
      const v = b.createRadialGradient(W * 0.5, H * 1.15, 0, W * 0.5, H * 1.15, H);
      v.addColorStop(0, "rgba(79,139,255,0.22)"); v.addColorStop(1, "rgba(79,139,255,0)");
      b.fillStyle = v; b.fillRect(0, 0, W, H);
      // perspective dot floor
      grid = offscreen(W, H); const d = grid.getContext("2d");
      const hz = H * 0.72;
      for (let i = 1; i < 26; i++) {
        const z = i / 26, y = hz + (H - hz) * z * z;
        const n = 28 + i * 3, a = 0.05 + z * 0.22;
        for (let j = -n; j <= n; j++) {
          const x = W / 2 + (j / n) * W * (0.6 + z * 1.4);
          d.fillStyle = `rgba(140,170,255,${a})`; d.fillRect(x, y, 1 + z, 1 + z);
        }
      }
      lw = Math.max(32, Math.round(W / 8)); lh = Math.max(20, Math.round(H / 8)); low = offscreen(lw, lh);
      const count = Math.min(o.thumb ? 22 : 74, Math.round((W * H) / 24000));
      nodes = Array.from({ length: count }, () => ({ x: rnd(0, W), y: rnd(H * 0.08, H * 0.95), vx: rnd(-8, 8), vy: rnd(-6, 6), r: rnd(1.1, 2.4), c: pick(SIG), f: 0, p: rnd(0, TAU) }));
    }
    function aurora(t) {
      const c = low.getContext("2d");
      c.globalCompositeOperation = "source-over"; c.clearRect(0, 0, lw, lh);
      c.globalCompositeOperation = "lighter";
      const bands = [[0.24, 0.11, 0, 0.55], [0.3, 0.09, 1, 0.45], [0.2, 0.08, 2, 0.4], [0.36, 0.07, 3, 0.28]];
      bands.forEach(([base, amp, ci, alpha], bi) => {
        const [r, g, b2] = SIG[ci];
        for (let x = 0; x <= lw; x++) {
          const u = x / lw;
          const y = lh * (base + amp * Math.sin(u * 5.1 + t * 0.21 + bi * 1.7) + amp * 0.5 * Math.sin(u * 11.3 - t * 0.33 + bi));
          const hgt = lh * (0.18 + 0.12 * Math.sin(u * 7 + t * 0.4 + bi * 2));
          const ray = 0.55 + 0.45 * Math.sin(u * 47 + t * 0.9 + bi * 3) * Math.sin(u * 13 - t * 0.5);
          const grad = c.createLinearGradient(0, y - hgt, 0, y + lh * 0.03);
          grad.addColorStop(0, `rgba(${r},${g},${b2},0)`);
          grad.addColorStop(0.8, `rgba(${r},${g},${b2},${alpha * ray})`);
          grad.addColorStop(1, `rgba(${r},${g},${b2},0)`);
          c.fillStyle = grad; c.fillRect(x, y - hgt, 1.2, hgt + lh * 0.03);
        }
      });
      ctx.save(); ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";
      ctx.globalAlpha = 0.9; ctx.drawImage(low, 0, 0, W, H); ctx.restore();
    }
    function orbit(t) {
      const cx = W * 0.85, cy = H * 0.8, R = Math.min(W, H) * (o.thumb ? 0.26 : 0.2);
      const core = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 0.55);
      core.addColorStop(0, "rgba(124,140,255,0.5)"); core.addColorStop(0.35, "rgba(79,139,255,0.16)"); core.addColorStop(1, "rgba(34,211,238,0)");
      ctx.fillStyle = core; ctx.fillRect(cx - R, cy - R, R * 2, R * 2);
      [[1, 0.36, 0.3, 0.16], [0.74, 0.5, -0.45, 0.24], [0.5, 0.7, 0.8, 0.34]].forEach(([k, sq, tilt, sp], i) => {
        ctx.save(); ctx.translate(cx, cy); ctx.rotate(tilt + Math.sin(t * 0.05 + i) * 0.05);
        const g = ctx.createLinearGradient(-R * k, 0, R * k, 0);
        g.addColorStop(0, "rgba(107,92,255,0.05)"); g.addColorStop(0.5, "rgba(79,139,255,0.35)"); g.addColorStop(1, "rgba(34,211,238,0.12)");
        ctx.strokeStyle = g; ctx.lineWidth = 1; ctx.beginPath(); ctx.ellipse(0, 0, R * k, R * k * sq, 0, 0, TAU); ctx.stroke();
        for (let j = 0; j < 2; j++) {
          const a = t * sp * (j ? -0.6 : 1) + i * 2 + j * Math.PI;
          const x = Math.cos(a) * R * k, y = Math.sin(a) * R * k * sq;
          const dg = ctx.createRadialGradient(x, y, 0, x, y, 7);
          dg.addColorStop(0, "rgba(220,235,255,0.95)"); dg.addColorStop(0.3, "rgba(120,170,255,0.6)"); dg.addColorStop(1, "rgba(120,170,255,0)");
          ctx.fillStyle = dg; ctx.fillRect(x - 7, y - 7, 14, 14);
        }
        ctx.restore();
      });
      // the mark: a small signal-gradient dot at the core
      const m = ctx.createLinearGradient(cx - 5, cy - 5, cx + 5, cy + 5);
      m.addColorStop(0, "#6b5cff"); m.addColorStop(0.5, "#4f8bff"); m.addColorStop(1, "#22d3ee");
      ctx.fillStyle = m; ctx.beginPath(); ctx.arc(cx, cy, o.thumb ? 2.5 : 4.5, 0, TAU); ctx.fill();
    }
    function frame(t, dt) {
      ctx.drawImage(bg, 0, 0, W, H);
      aurora(t);
      ctx.drawImage(grid, 0, 0, W, H);
      orbit(t);
      // network
      for (const n of nodes) {
        n.x += n.vx * dt; n.y += n.vy * dt; n.f = Math.max(0, n.f - dt * 0.9);
        if (n.x < -20) n.x = W + 20; else if (n.x > W + 20) n.x = -20;
        if (n.y < H * 0.05 || n.y > H * 0.98) n.vy *= -1;
      }
      ctx.lineWidth = 1;
      const links = [];
      for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i], b = nodes[j], dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy;
        if (d2 > LINK * LINK) continue;
        const k = 1 - Math.sqrt(d2) / LINK, e = Math.min(edge(a.x, W), edge(b.x, W));
        ctx.strokeStyle = `rgba(120,150,255,${(k * 0.34 + Math.max(a.f, b.f) * 0.45) * e})`;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        links.push([a, b]);
      }
      if (links.length && packets.length < (o.thumb ? 4 : 14) && Math.random() < dt * 4) {
        const [a, b] = pick(links); packets.push({ a, b, u: 0, sp: rnd(0.5, 1.1) });
      }
      ctx.globalCompositeOperation = "lighter";
      for (const p of packets) {
        p.u += p.sp * dt; if (p.u >= 1) { p.b.f = Math.max(p.b.f, 0.6); p.done = true; continue; }
        const x = p.a.x + (p.b.x - p.a.x) * p.u, y = p.a.y + (p.b.y - p.a.y) * p.u;
        const g = ctx.createRadialGradient(x, y, 0, x, y, 6);
        g.addColorStop(0, `rgba(150,230,255,${0.9 * edge(x, W)})`); g.addColorStop(1, "rgba(34,211,238,0)");
        ctx.fillStyle = g; ctx.fillRect(x - 6, y - 6, 12, 12);
      }
      packets = packets.filter((p) => !p.done);
      for (const n of nodes) {
        const e = edge(n.x, W), tw = 0.6 + 0.4 * Math.sin(t * 1.4 + n.p), [r, g, b] = n.c;
        const rr = n.r * (3 + n.f * 5);
        const halo = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, rr);
        halo.addColorStop(0, `rgba(${r},${g},${b},${(0.35 + n.f * 0.6) * e * tw})`); halo.addColorStop(1, `rgba(${r},${g},${b},0)`);
        ctx.fillStyle = halo; ctx.fillRect(n.x - rr, n.y - rr, rr * 2, rr * 2);
        ctx.fillStyle = `rgba(230,236,255,${(0.55 + n.f * 0.45) * e})`; ctx.beginPath(); ctx.arc(n.x, n.y, n.r * 0.7, 0, TAU); ctx.fill();
      }
      // ripples (finished work)
      for (const rp of ripples) {
        rp.r += dt * Math.max(W, H) * 0.55; const a = clamp(1 - rp.r / rp.max, 0, 1);
        for (const n of nodes) if (Math.abs(Math.hypot(n.x - rp.x, n.y - rp.y) - rp.r) < 18) n.f = 1;
        const g = ctx.createRadialGradient(rp.x, rp.y, Math.max(0, rp.r - 26), rp.x, rp.y, rp.r);
        g.addColorStop(0, "rgba(107,92,255,0)"); g.addColorStop(0.7, `rgba(79,139,255,${a * 0.22})`); g.addColorStop(1, `rgba(34,211,238,${a * 0.5})`);
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(rp.x, rp.y, rp.r, 0, TAU); ctx.fill();
      }
      ripples = ripples.filter((r) => r.r < r.max);
      ctx.globalCompositeOperation = "source-over";
    }
    return { resize, frame, event(n) { if (n === "turn_end") ripples.push({ x: W * 0.5, y: H * 0.9, r: 0, max: Math.hypot(W, H) }); },
      busy: () => ripples.length > 0 || nodes.some((n) => n.f > 0) };
  }

  const SCENES = { "code-rain": codeRain, synthwave, "winter-night": winter, "canto-signal": cantoSignal };
  const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* the loop: size, DPR, pause when hidden, still mode, events */
  function run(canvas, id, opts = {}) {
    const factory = SCENES[id]; if (!factory) return null;
    const ctx = canvas.getContext("2d", { alpha: false });
    const scene = factory(ctx, { thumb: !!opts.thumb });
    let W = 0, H = 0, raf = 0, last = 0, t = rnd(5, 40), alive = true, motion = opts.still ? false : !reduceMotion();
    const fps = scene.fps || 60;
    function resize() {
      const r = canvas.getBoundingClientRect();
      const w = Math.max(1, Math.round(r.width)), h = Math.max(1, Math.round(r.height));
      if (w === W && h === H) return;
      W = w; H = h;
      const dpr = Math.min(window.devicePixelRatio || 1, opts.thumb ? 1.25 : 1.5);
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      scene.resize(W, H);
      scene.frame(t, 0);
      kick();
    }
    function loop(now) {
      raf = 0; if (!alive || document.hidden) return;
      if (last && now - last < 1000 / fps - 3) { raf = requestAnimationFrame(loop); return; }
      const dt = last ? Math.min(0.05, (now - last) / 1000) : 0.016; last = now;
      t += dt; scene.frame(t, dt);
      if (motion || (scene.busy && scene.busy())) raf = requestAnimationFrame(loop); else last = 0;
    }
    function kick() { if (!raf && alive && !document.hidden && W) { last = 0; raf = requestAnimationFrame(loop); } }
    const ro = new ResizeObserver(resize); ro.observe(canvas);
    const vis = () => { if (!document.hidden) kick(); };
    document.addEventListener("visibilitychange", vis);
    resize();
    return {
      id, scene,
      event(name) { scene.event && scene.event(name); kick(); },
      setMotion(on) { motion = !!on && !reduceMotion(); kick(); },
      stop() { alive = false; if (raf) cancelAnimationFrame(raf); ro.disconnect(); document.removeEventListener("visibilitychange", vis); },
    };
  }
  window.CCScenes = { ids: Object.keys(SCENES), run };

  /* ═══ the backdrop behind the app ═══════════════════════════════════ */
  const DEFAULTS = { "code-rain": { dim: 0.1, blur: 14 }, synthwave: { dim: 0.2, blur: 16 }, "winter-night": { dim: 0.12, blur: 14 }, "canto-signal": { dim: 0.1, blur: 16 } };
  const B = { el: null, runner: null, frame: null, key: "", theme: null, prefs: {} };

  function hexRgb(h) { const m = /^#?([0-9a-f]{6})$/i.exec(h || ""); if (!m) return null; const n = parseInt(m[1], 16); return [n >> 16, (n >> 8) & 255, n & 255]; }
  function setAccent(hex) {
    const root = document.documentElement.style, rgb = hexRgb(hex);
    if (!rgb) { ["--iris", "--iris-2", "--iris-soft"].forEach((v) => root.removeProperty(v)); return; }
    const lift = rgb.map((c) => Math.round(c + (255 - c) * 0.25));
    root.setProperty("--iris", hex); root.setProperty("--iris-2", `rgb(${lift.join(",")})`); root.setProperty("--iris-soft", `rgba(${rgb.join(",")},0.16)`);
  }
  function clear() {
    B.runner?.stop(); B.runner = null; B.frame = null; B.el?.remove(); B.el = null; B.key = ""; B.theme = null;
    document.documentElement.removeAttribute("data-bg");
    setAccent("");
  }
  /* theme: catalog entry (built-in or custom) or null; prefs: {dim, blur, motion, effects}; api: server base URL */
  function apply(theme, prefs = {}, api = "") {
    if (!theme) { clear(); return; }
    B.prefs = prefs; B.theme = theme;
    const def = DEFAULTS[theme.id] || { dim: theme.dim ?? 0.35, blur: theme.blur ?? 14 };
    const dim = prefs.dim ?? def.dim, blur = prefs.blur ?? def.blur;
    const html = document.documentElement;
    html.setAttribute("data-bg", theme.id);
    html.style.setProperty("--bg-dim", String(dim));
    html.style.setProperty("--glass-blur", blur + "px");
    setAccent(theme.accent);
    const key = theme.id + "|" + (theme.created || "");
    if (key !== B.key) {
      B.runner?.stop(); B.runner = null; B.frame = null; B.el?.remove();
      const el = document.createElement("div"); el.id = "cc-bg"; el.setAttribute("aria-hidden", "true");
      if (!theme.custom) {
        const c = document.createElement("canvas"); el.appendChild(c);
        document.body.prepend(el);
        B.runner = run(c, theme.id, { still: prefs.motion === false });
      } else {
        const base = `${api}/api/cantocode/themes/${encodeURIComponent(theme.id)}/file/`;
        if (theme.media) {
          const m = document.createElement(theme.video ? "video" : "img");
          m.className = "bg-media" + (!theme.video && theme.motion !== "none" ? " kb" : "");
          if (theme.video) Object.assign(m, { autoplay: true, loop: true, muted: true, playsInline: true });
          m.src = base + encodeURIComponent(theme.media) + `?v=${theme.created || 0}`;
          el.appendChild(m);
        }
        if (theme.scene) {
          const f = document.createElement("iframe");
          f.className = "bg-scene"; f.setAttribute("sandbox", "allow-scripts"); f.setAttribute("tabindex", "-1");
          f.setAttribute("allowtransparency", "true"); f.title = "";
          f.src = base + encodeURIComponent(theme.scene) + `?v=${theme.created || 0}`;
          f.addEventListener("load", () => post("motion", { on: B.prefs.motion !== false }));
          el.appendChild(f); B.frame = f;
        }
        document.body.prepend(el);
      }
      const veil = document.createElement("div"); veil.className = "bg-veil"; el.appendChild(veil);
      B.el = el; B.key = key;
    }
    // motion on/off
    B.runner?.setMotion(prefs.motion !== false);
    const vid = B.el.querySelector("video"); if (vid) { if (prefs.motion === false) vid.pause(); else vid.play().catch(() => {}); }
    B.el.classList.toggle("still", prefs.motion === false);
    post("motion", { on: prefs.motion !== false });
  }
  function post(event, extra = {}) {
    try { B.frame?.contentWindow?.postMessage({ source: "cantocode", event, ...extra }, "*"); } catch { /* scene gone */ }
  }
  /* app events: turn_start, turn_end {ok}, fireworks (preview) */
  function event(name, data = {}) {
    if (!B.theme) return;
    if (name === "turn_end" && (B.prefs.effects === false || data.ok === false)) return;
    B.runner?.event(name);
    post(name, data);
  }
  window.CCBackdrop = { apply, clear, event, active: () => B.theme, runner: () => B.runner, defaults: (id) => DEFAULTS[id] };

  // paint the last background at once (the server's choice arrives a moment later)
  try {
    const cached = JSON.parse(localStorage.getItem("cc:bg") || "null");
    if (cached && cached.theme && document.body) {
      document.documentElement.setAttribute("data-theme", cached.theme.tone === "light" ? "light" : "dark");
      apply(cached.theme, cached.prefs || {}, cached.api || "");
    }
  } catch { /* nothing cached */ }
})();
