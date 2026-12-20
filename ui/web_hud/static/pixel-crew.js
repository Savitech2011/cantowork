/* ═══════════════════════════════════════════════════════════════════════
   pixel-preview — CantoWork pixel crew (PREVIEW, fully removable)

   Echo, Pixel and Tempo redrawn as pixel-art sprites with a hand-tuned
   animation rig: walk cycles, natural waves (anticipation → raise → wrist
   swings that ease off → lower → settle), jumps with squash and stretch,
   a pull-out-the-laptop-and-type routine, thinking, peeking, sleeping…

   This file takes over window.CantoCrew.render, so every existing
   <div class="mascot" data-mascot="…" data-pose="…"> on the site and in the
   app becomes a pixel sprite. (The on/off preview switch was retired.)

   Remove for good:  python tools/pixel_preview.py remove
   (deletes this file everywhere and every line tagged "pixel-preview").

   Also provides:
     PixelCrew.createPet(canvas, kind, opts)  same API as pet3d.js createPet
     PixelCrew.createStage(canvas, opts)      same API as crew3d.js createCrew
     PixelCrew.mountCoder(host)               CantoCode's laptop coder
     PixelCrew.walkers(host)                  three characters strolling a lane
     AgentAvatars style "sprite"              12 pixel logos for agents
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  if (window.PixelCrew) return;

  const ON = true;     // the pixel crew is the crew now (preview switch retired 2026-12-08)
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ── tiny maths ── */
  const W = 40, H = 48, FEET = 45;          // sprite grid; feet rest on row 45
  const D2R = Math.PI / 180;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const seg = (t, a, b) => clamp((t - a) / (b - a), 0, 1);
  const eOut = (t) => 1 - Math.pow(1 - t, 3);
  const eIn = (t) => t * t * t;
  const eIO = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const eBack = (t) => { const c = 1.7; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); };
  const rnd = (a, b) => a + Math.random() * (b - a);
  const hash = (n) => { const s = Math.sin(n * 127.1 + 311.7) * 43758.5453; return s - Math.floor(s); };

  /* ── colours → packed RGBA (little-endian ABGR) ── */
  const CC = {};
  function col(hex, a = 255) {
    const k = hex + a;
    if (CC[k] !== undefined) return CC[k];
    const n = parseInt(hex.slice(1), 16);
    return (CC[k] = ((a << 24) | ((n & 255) << 16) | (((n >> 8) & 255) << 8) | ((n >> 16) & 255)) >>> 0);
  }

  const PAL = {
    echo: { o: "#241c5c", l: "#b9b1ff", m: "#8d80ff", d: "#6656ec", dd: "#4a3bcc", hi: "#ece9ff", limb: "#7465f4", hand: "#a59bff",
      leg: "#5242dc", visor: "#16152c", glare: "#2c2a52", eye: "#7ff0ff", bulb: "#22d3ee", bulbHi: "#c8fbff", cheek: "#ff9ec7" },
    pixel: { o: "#0c4232", l: "#a4f8e2", m: "#55dbab", d: "#2db083", dd: "#1d8b66", hi: "#e2fff6", limb: "#36c592", hand: "#7eecc6",
      leg: "#20996f", lens: "#17171d", lensHi: "#3a3a48", bulb: "#22d3ee", bulbHi: "#c8fbff", eye: "#ffffff", pupil: "#17171d", cheek: "#ff9ec7" },
    tempo: { o: "#5a1913", l: "#ffd7a1", m: "#ffa06e", d: "#f2694f", dd: "#c9483a", hi: "#fff3e0", limb: "#ff8360", hand: "#ffb88e",
      leg: "#e0503f", phone: "#1c1c23", phoneHi: "#3b3b48", accent: "#22d3ee", eye: "#1c1c23", mouth: "#7a1d18", tongue: "#ff6f7d", cheek: "#ffb7a3" },
  };
  // body boxes in sprite pixels: x0..x1, y0..y1 (continuous edges)
  const GEO = {
    echo: { x0: 9, x1: 31, y0: 15, y1: 42, r: 11, sh: 14, legs: [14, 22], L1: 5, L2: 4 },
    pixel: { x0: 9, x1: 31, y0: 17, y1: 42, r: 6, sh: 13, legs: [14, 22], L1: 5, L2: 4 },
    tempo: { x0: 9, x1: 31, y0: 16, y1: 42, r: 0, sh: 14, legs: [14, 22], L1: 5, L2: 4 },
  };

  /* ═══ raster ═════════════════════════════════════════════════════════ */
  class Raster {
    constructor() { this.buf = new Uint32Array(W * H); this.flip = false; }
    clear() { this.buf.fill(0); }
    set(x, y, c) {
      x = Math.round(x); y = Math.round(y);
      if (this.flip) x = W - 1 - x;
      if (x < 0 || y < 0 || x >= W || y >= H) return;
      this.buf[y * W + x] = c;
    }
    get(x, y) { x = Math.round(x); y = Math.round(y); if (this.flip) x = W - 1 - x; return x < 0 || y < 0 || x >= W || y >= H ? 0 : this.buf[y * W + x]; }
    rect(x, y, w, h, c) { for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) this.set(x + i, y + j, c); }
    line(x0, y0, x1, y1, c, t = 1) {
      x0 = Math.round(x0); y0 = Math.round(y0); x1 = Math.round(x1); y1 = Math.round(y1);
      const dx = Math.abs(x1 - x0), dy = -Math.abs(y1 - y0), sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1, o = Math.floor(t / 2);
      let err = dx + dy;
      for (let guard = 0; guard < 200; guard++) {
        if (t === 1) this.set(x0, y0, c); else this.rect(x0 - o, y0 - o, t, t, c);
        if (x0 === x1 && y0 === y1) break;
        const e2 = 2 * err;
        if (e2 >= dy) { err += dy; x0 += sx; }
        if (e2 <= dx) { err += dx; y0 += sy; }
      }
    }
    shape(test, x0, y0, x1, y1, paint) {
      for (let y = Math.floor(y0); y < Math.ceil(y1); y++)
        for (let x = Math.floor(x0); x < Math.ceil(x1); x++)
          if (test(x + 0.5, y + 0.5)) this.set(x, y, paint(x, y));
    }
    // 1px outline around everything opaque (alpha ≥ 200), then soft layers
    outline(c) {
      const b = this.buf, out = new Uint32Array(b);
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        const i = y * W + x;
        if (b[i]) continue;
        if ((x > 0 && b[i - 1] >>> 24 >= 200) || (x < W - 1 && b[i + 1] >>> 24 >= 200) ||
            (y > 0 && b[i - W] >>> 24 >= 200) || (y < H - 1 && b[i + W] >>> 24 >= 200)) out[i] = c;
      }
      this.buf = out;
    }
    under(x, y, c) { // paint only where empty (shadows, glows)
      x = Math.round(x); y = Math.round(y); if (this.flip) x = W - 1 - x;
      if (x < 0 || y < 0 || x >= W || y >= H) return;
      if (!this.buf[y * W + x]) this.buf[y * W + x] = c;
    }
  }
  const rrTest = (x0, y0, x1, y1, r) => (x, y) => {
    if (x < x0 || x > x1 || y < y0 || y > y1) return false;
    if (r <= 0) return true;
    const cx = x < x0 + r ? x0 + r : x > x1 - r ? x1 - r : x;
    const cy = y < y0 + r ? y0 + r : y > y1 - r ? y1 - r : y;
    const dx = x - cx, dy = y - cy;
    return dx * dx + dy * dy <= r * r;
  };
  const elTest = (cx, cy, rx, ry) => (x, y) => ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1;
  // Tempo: a chunky squircle, a touch wider at the bottom
  const eggTest = (x0, y0, x1, y1) => {
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2 + 1, ry = (y1 - y0) / 2;
    return (x, y) => {
      const v = (y - cy) / ry, rx = (x1 - x0) / 2 * (v > 0 ? 1.03 : 0.97);
      return Math.abs((x - cx) / rx) ** 2.6 + Math.abs(v) ** 2.3 <= 1;
    };
  };
  function shader(P, x0, y0, x1, y1) {
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, rx = (x1 - x0) / 2, ry = (y1 - y0) / 2;
    const L = col(P.l), M = col(P.m), D = col(P.d), DD = col(P.dd);
    return (x, y) => {
      const u = (x + 0.5 - cx) / rx, v = (y + 0.5 - cy) / ry, d = u * 0.5 + v * 0.86;
      return d < -0.66 ? L : d > 0.86 ? DD : d > 0.5 ? D : M;
    };
  }

  /* ═══ one character ═══════════════════════════════════════════════════
     A frame is a plain object (see blank()); behaviours fill it in,
     paint() turns it into pixels. */
  const REST = () => [{ a1: 20, a2: 10 }, { a1: 20, a2: 10 }];
  function blank() {
    return { air: 0, bob: 0, sq: 0, lean: 0, hide: 0, flip: false, legs: [[0, 0], [0, 0]], arms: REST(),
      eyes: "open", look: [0, 0], mouth: "smile", talk: 0, glow: 0, bubble: -1, notes: -1, zzz: -1, sparkle: -1,
      laptop: null, shadow: 1, bits: null, cover: 0, ear: 0 };
  }

  function paint(R, kind, F, t) {
    const P = PAL[kind], G = GEO[kind];
    R.clear(); R.flip = F.flip;
    const air = Math.round(F.air), bob = Math.round(F.bob), sq = Math.round(F.sq), lean = Math.round(F.lean), hide = Math.round(F.hide);
    const wid = sq > 0 ? Math.floor(sq / 2) : sq < 0 ? -1 : 0;
    const x0 = G.x0 + lean - wid, x1 = G.x1 + lean + wid;
    const y0 = G.y0 + bob + sq - air + hide, y1 = G.y1 + bob - air + hide;
    const cx = (x0 + x1) / 2;
    const sy = y0 + G.sh - Math.round(sq / 2);
    const shoulders = [[x0 + 1.5, sy], [x1 - 1.5, sy]];
    const O = col(P.o);

    // arms behind the body
    const hands = [null, null];
    F.arms.forEach((a, i) => { if (!a.front) hands[i] = arm(R, P, G, shoulders[i], i ? 1 : -1, a); });

    // legs
    for (let i = 0; i < 2; i++) {
      const [dx, lift] = F.legs[i];
      const lx = G.legs[i] + dx + Math.round(lean / 2);
      const top = y1 - 2, foot = FEET - air - lift + hide;
      const h = Math.max(2, foot - top + 1);
      R.rect(lx, top, 4, h, col(P.leg));
      R.rect(lx, top + h - 1, 4, 1, col(P.dd));
    }

    // body
    const test = kind === "tempo" ? eggTest(x0, y0, x1, y1) : rrTest(x0, y0, x1, y1, Math.min(G.r, (x1 - x0) / 2));
    R.shape(test, x0, y0, x1, y1, shader(P, x0, y0, x1, y1));
    // specular
    const hi = col(P.hi);
    if (kind === "echo") { R.rect(x0 + 4, y0 + 3, 3, 1, hi); R.rect(x0 + 3, y0 + 4, 2, 2, hi); }
    if (kind === "pixel") { R.rect(x0 + 3, y0 + 2, 4, 1, hi); R.rect(x0 + 2, y0 + 3, 2, 2, hi); }
    if (kind === "tempo") { R.rect(x0 + 5, y0 + 3, 3, 1, hi); R.rect(x0 + 4, y0 + 4, 2, 1, hi); }

    FACES[kind](R, P, F, { x0, x1, y0, y1, cx, t });

    // laptop and arms in front
    if (F.laptop) laptop(R, F.laptop, t, air, hide);
    F.arms.forEach((a, i) => { if (a.front) hands[i] = arm(R, P, G, shoulders[i], i ? 1 : -1, a); });
    if (F.laptop && F.laptop.held) heldSlab(R, hands[F.laptop.held === "L" ? 0 : 1]);
    if (F.bubble >= 0) bubble(R, F.bubble, y0);

    R.outline(O);

    // soft layers (no outline)
    if (F.laptop && F.laptop.open >= 1) glow(R, F.laptop, t, x0, x1);
    if (F.bits) codeBits(R, F.bits, t);
    if (F.notes >= 0) notes(R, F.notes, x1, y0);
    if (F.zzz >= 0) zzz(R, F.zzz, x1, y0);
    if (F.sparkle >= 0) sparkle(R, F.sparkle, cx, y0);
    if (hide < 8) {
      const rx = Math.max(3, Math.round(9 * F.shadow)), sc = col("#16162a", 46);
      for (let x = -rx; x <= rx; x++) { R.under(20 + x, 46, sc); if (Math.abs(x) < rx - 2) R.under(20 + x, 47, sc); }
    }
    R.flip = false;
  }

  function arm(R, P, G, [sx, sy], side, a) {
    let ex, ey, hx, hy;
    if (a.hand) {
      [hx, hy] = a.hand;
      // elbow pushed out to the side so the arm reads as bent, not a stick
      const bend = a.bend ?? 1.5;
      ex = (sx + hx) / 2 + side * bend; ey = (sy + hy) / 2 + 0.5;
    } else {
      const a1 = a.a1 * D2R, a2 = (a.a2 ?? a.a1) * D2R;
      ex = sx + Math.sin(a1) * side * G.L1; ey = sy + Math.cos(a1) * G.L1;
      hx = ex + Math.sin(a2) * side * G.L2; hy = ey + Math.cos(a2) * G.L2;
    }
    const O = col(P.o), C = col(P.limb);
    R.line(sx, sy, ex, ey, O, 5); R.line(ex, ey, hx, hy, O, 5);
    R.line(sx, sy, ex, ey, C, 3); R.line(ex, ey, hx, hy, C, 3);
    R.rect(Math.round(hx) - 1, Math.round(hy) - 1, 3, 3, col(P.hand));
    return [hx, hy];
  }

  /* ── faces ── */
  function eyePair(R, kind, F, ex, ey, c, w = 2, h = 4) {
    const lx = Math.round(clamp(F.look[0], -1, 1) * (kind === "echo" ? 2 : 1)), ly = Math.round(clamp(F.look[1], -1, 1) * 1.4);
    for (const x of ex) {
      const X = x + lx, Y = ey + ly;
      switch (F.eyes) {
        case "closed": R.rect(X - 1, Y + h - 2, w + 2, 1, c); break;
        case "happy": R.set(X - 1, Y + 2, c); R.rect(X, Y + 1, w, 1, c); R.set(X + w, Y + 2, c); break;
        case "wide": R.rect(X, Y - 1, w + 1, h + 1, c); break;
        case "sad": R.rect(X, Y + 1, w, h - 1, c); R.set(x === ex[0] ? X + w : X - 1, Y - 1, c); break;
        case "x": R.set(X - 1, Y, c); R.set(X, Y + 1, c); R.set(X + 1, Y + 2, c); R.set(X + 1, Y, c); R.set(X - 1, Y + 2, c); break;
        case "half": R.rect(X, Y + 2, w, h - 2, c); break;
        default: R.rect(X, Y, w, h, c);
      }
    }
  }
  function mouthAt(R, F, mx, my, c, inner) {
    const m = F.mouth;
    if (m === "open" || m === "talk") {
      const h = m === "talk" ? 1 + Math.round(F.talk * 2) : 2;
      R.rect(mx - 1, my, 4, 1, c); R.rect(mx - 1, my + 1, 4, h, inner || c); R.rect(mx, my + h, 2, 1, c);
    } else if (m === "o") { R.rect(mx, my, 2, 2, c); }
    else if (m === "flat") { R.rect(mx - 1, my + 1, 4, 1, c); }
    else if (m === "frown") { R.set(mx - 1, my + 2, c); R.rect(mx, my + 1, 2, 1, c); R.set(mx + 2, my + 2, c); }
    else { R.set(mx - 1, my, c); R.rect(mx, my + 1, 2, 1, c); R.set(mx + 2, my, c); } // smile
  }
  const FACES = {
    echo(R, P, F, B) {
      const { x0, x1, y0, cx, t } = B, c = Math.round(cx);
      // antenna + bulb
      const stemTop = y0 - 4;
      R.rect(c - 1 + 1, stemTop, 1, 4, col(P.leg));
      const pulse = F.glow > 0 ? (Math.sin(t * 14) > 0) : (Math.sin(t * 2.2) > -0.2);
      R.rect(c - 1, stemTop - 3, 3, 3, col(pulse ? P.bulb : "#17a8bf"));
      if (pulse) R.set(c, stemTop - 3, col(P.bulbHi));
      // visor
      R.shape(rrTest(c - 8, y0 + 6, c + 8, y0 + 18, 4), c - 8, y0 + 6, c + 8, y0 + 18, () => col(P.visor));
      R.rect(c - 6, y0 + 7, 3, 1, col(P.glare));
      if (F.cover > 0.5) return;
      const E = col(P.eye);
      eyePair(R, "echo", F, [c - 5, c + 3], y0 + 9, E);
      mouthAt(R, F, c - 1, y0 + 14, E, col("#0b3a44"));
      R.rect(x0 + 2, y0 + 20, 2, 1, col(P.cheek)); R.rect(x1 - 4, y0 + 20, 2, 1, col(P.cheek));
    },
    pixel(R, P, F, B) {
      const { x0, x1, y0, cx, t } = B, c = Math.round(cx);
      // camera on top
      R.rect(c - 4, y0 - 4, 8, 5, col(P.lens));
      R.rect(c - 3, y0 - 4, 2, 1, col(P.lensHi));
      const on = F.glow > 0 ? Math.sin(t * 16) > 0 : true;
      R.rect(c - 1, y0 - 3, 2, 2, col(on ? P.bulb : "#178aa0"));
      if (on) R.set(c - 1, y0 - 3, col(P.bulbHi));
      if (F.cover > 0.5) return;
      const lx = Math.round(clamp(F.look[0], -1, 1) * 1.6), ly = Math.round(clamp(F.look[1], -1, 1) * 1.6);
      const ink = col(P.pupil), white = col(P.eye);
      for (const ex of [c - 6, c + 5]) {
        const ecx = ex + 0.5, ecy = y0 + 10.5;
        if (F.eyes === "closed") { R.rect(ex - 3, y0 + 11, 7, 1, ink); continue; }
        if (F.eyes === "happy") { R.set(ex - 3, y0 + 11, ink); R.rect(ex - 2, y0 + 10, 5, 1, ink); R.set(ex + 3, y0 + 11, ink); continue; }
        if (F.eyes === "x") { R.line(ex - 2, y0 + 8, ex + 2, y0 + 12, ink); R.line(ex + 2, y0 + 8, ex - 2, y0 + 12, ink); continue; }
        const r = F.eyes === "wide" ? 5 : 4.5;
        R.shape(elTest(ecx, ecy, r, r), ecx - r, ecy - r, ecx + r, ecy + r, () => white);
        const pw = F.eyes === "wide" ? 2 : 3;
        R.rect(ex - 1 + lx, y0 + 9 + ly, pw, 3, ink);
        R.set(ex + lx + (pw - 2), y0 + 9 + ly, white);
        if (F.eyes === "sad" || F.eyes === "half") R.rect(ex - 4, y0 + 6, 9, F.eyes === "half" ? 4 : 3, col(P.m));
      }
      mouthAt(R, F, c - 1, y0 + 17, ink, col("#ff8fa3"));
      R.rect(x0 + 2, y0 + 15, 2, 1, col(P.cheek)); R.rect(x1 - 4, y0 + 15, 2, 1, col(P.cheek));
    },
    tempo(R, P, F, B) {
      const { x0, x1, y0, cx } = B, c = Math.round(cx);
      const ph = col(P.phone), phHi = col(P.phoneHi);
      // headband over the top
      const bcx = cx, bcy = y0 + 13, brx = (x1 - x0) / 2 + 0.5, bry = 15;
      R.shape((x, y) => {
        if (y > bcy) return false;
        const d = ((x - bcx) / brx) ** 2 + ((y - bcy) / bry) ** 2;
        return d <= 1 && d >= 0.76;
      }, x0 - 1, y0 - 3, x1 + 1, bcy, () => ph);
      // ear cups
      const cupY = y0 + 10 + (F.ear ? -1 : 0);
      R.rect(x0 - 2, cupY, 4, 9, ph); R.rect(x0 - 2, cupY, 1, 9, phHi); R.rect(x0 - 1, cupY + 2, 1, 5, col(P.accent));
      R.rect(x1 - 2, cupY, 4, 9, ph); R.rect(x1 + 1, cupY, 1, 9, phHi);
      if (F.cover > 0.5) return;
      const E = col(P.eye);
      const look = F.look[0];
      const eyes = F.eyes === "open" ? "happy" : F.eyes;   // Tempo's resting face is the blissed-out ^ ^
      eyePair(R, "tempo", { ...F, eyes, look: [look, F.look[1]] }, [c - 5, c + 3], y0 + 9, E, 2, 3);
      const m = F.mouth === "smile" ? "open" : F.mouth;
      mouthAt(R, { ...F, mouth: m }, c - 1, y0 + 15, E, col(P.mouth));
      R.rect(x0 + 3, y0 + 16, 2, 1, col(P.cheek)); R.rect(x1 - 5, y0 + 16, 2, 1, col(P.cheek));
    },
  };

  /* ── props ── */
  const LAP = { x0: 10, x1: 30 };
  function laptop(R, L, t, air, hide) {
    if (L.held) return;
    const base = 43 + hide;
    // keyboard deck seen from behind
    R.rect(LAP.x0, base, LAP.x1 - LAP.x0, 2, col("#3b3e4b"));
    R.rect(LAP.x0, base + 2, LAP.x1 - LAP.x0, 1, col("#2a2c36"));
    const lidH = [0, 3, 6, 10][clamp(Math.round(L.open * 3), 0, 3)];
    if (lidH) {
      const top = base - lidH;
      R.rect(LAP.x0 + 1, top, LAP.x1 - LAP.x0 - 2, lidH, col("#5d6274"));
      R.rect(LAP.x0 + 1, top, LAP.x1 - LAP.x0 - 2, 1, col("#7d8296"));
      if (lidH >= 6) {
        const lit = L.open >= 1;
        R.rect(19, top + Math.floor(lidH / 2) - 1, 2, 2, col(lit ? "#a5ecff" : "#4a4e5e"));
      }
    } else {
      R.rect(LAP.x0 + 1, base - 1, LAP.x1 - LAP.x0 - 2, 1, col("#5d6274"));
    }
  }
  function heldSlab(R, hand) {
    if (!hand) return;
    const [hx, hy] = hand;
    R.rect(Math.round(hx) - 6, Math.round(hy) - 1, 12, 2, col("#5d6274"));
    R.rect(Math.round(hx) - 6, Math.round(hy) - 1, 12, 1, col("#7d8296"));
  }
  function glow(R, L, t, x0, x1) {
    const top = 43 - 10;
    const g = col("#d2f9ff");
    for (let x = LAP.x0 + 3; x < LAP.x1 - 3; x++) if (hash(x + Math.floor(t * 6)) > 0.35) {
      // the screen's light on the tummy just above the lid
      const cur = R.get(x, top - 1);
      if (cur && cur >>> 24 === 255) R.set(x, top - 1, g);
    }
  }
  const BIT_COLORS = ["#7ff0ff", "#a6f4c5", "#ffb38a", "#b9b0ff", "#ffffff"];
  function codeBits(R, B, t) {
    for (let k = 0; k < 7; k++) {
      const life = (t * 0.9 + k / 7) % 1;
      const seed = Math.floor(t * 0.9 + k / 7) * 7 + k;
      const x = LAP.x0 + 3 + Math.floor(hash(seed) * (LAP.x1 - LAP.x0 - 6));
      const y = 32 - Math.round(life * 12);
      if (life > 0.85) continue;
      const c = col(BIT_COLORS[Math.floor(hash(seed + 3) * BIT_COLORS.length)], life > 0.6 ? 140 : 230);
      R.under(x, y, c); if (hash(seed + 9) > 0.5) R.under(x + 1, y, c);
    }
  }
  function bubble(R, phase, y0) {
    const W_ = col("#ffffff"), ink = col("#2a2a36");
    R.rect(29, Math.max(0, y0 - 2), 1, 1, W_);
    R.rect(31, Math.max(0, y0 - 5), 2, 2, W_);
    const cy = Math.max(4, y0 - 10);
    R.shape(elTest(34, cy, 5.6, 3.8), 28, cy - 4, 40, cy + 4, () => W_);
    for (let i = 0; i < 3; i++) {
      const on = Math.floor(phase * 3) % 3 === i;
      R.set(32 + i * 2, cy + (on ? -1 : 0), on ? ink : col("#9a9aac"));
    }
  }
  function notes(R, t, x1, y0) {
    const cs = ["#6b5cff", "#22b8d6", "#1c1c23"];
    for (let k = 0; k < 3; k++) {
      const life = (t * 0.45 + k / 3) % 1;
      if (life > 0.9) continue;
      const x = Math.round(x1 + 1 + Math.sin((life + k) * 6) * 1.5 - (k === 1 ? 30 : 0));
      const y = Math.round(y0 + 4 - life * 14);
      const c = col(cs[k], life > 0.65 ? 120 : 255);
      R.under(x, y, c); R.under(x + 1, y, c); R.under(x, y + 1, c); R.under(x + 1, y + 1, c);
      for (let s = 1; s <= 4; s++) R.under(x + 1, y - s, c);
      R.under(x + 2, y - 4, c); R.under(x + 3, y - 3, c);
    }
  }
  function zzz(R, t, x1, y0) {
    for (let k = 0; k < 3; k++) {
      const life = (t * 0.35 + k / 3) % 1;
      const s = life < 0.5 ? 2 : 3, x = Math.round(x1 - 2 + life * 7), y = Math.round(y0 - 1 - life * 12);
      const c = col("#8b80ff", life > 0.7 ? 110 : 230);
      for (let i = 0; i < s; i++) { R.under(x + i, y, c); R.under(x + i, y + s - 1, c); R.under(x + s - 1 - i, y + i, c); }
    }
  }
  function sparkle(R, t, cx, y0) {
    const pts = [[-12, 2], [13, -1], [-8, -6], [10, 8]];
    pts.forEach(([dx, dy], k) => {
      const on = (Math.floor(t * 8) + k) % 3 !== 0;
      if (!on) return;
      const x = Math.round(cx + dx), y = Math.round(y0 + dy), c = col(k % 2 ? "#ffd166" : "#7ff0ff");
      R.under(x, y, c); R.under(x - 1, y, c); R.under(x + 1, y, c); R.under(x, y - 1, c); R.under(x, y + 1, c);
    });
  }

  /* ═══ behaviour ═══════════════════════════════════════════════════════ */
  // one-shot moves; each fills the frame for local time p (seconds)
  const ACT = {
    wave: { dur: 2.35, fn: waveFn },
    wave2: { dur: 2.35, fn: (F, p, A) => { waveFn(F, p, A); if (p < 0.42) { const k = seg(p, 0.02, 0.38); F.air = Math.sin(k * Math.PI) * 4; F.sq = p < 0.06 ? 1 : 0; } F.eyes = p > 0.3 && p < 1.95 ? "wide" : F.eyes; } },
    wave3: { dur: 2.35, fn: (F, p, A) => { waveFn(F, p, A); if (p > 0.3 && p < 1.9) F.bob = Math.sin((p - 0.3) * Math.PI * 2 * 2.6) > 0.2 ? 1 : 0; } },
    smallwave: { dur: 1.4, fn(F, p) {
      const up = eOut(seg(p, 0.05, 0.3)), down = eIO(seg(p, 1.05, 1.35));
      const k = up * (1 - down);
      const flick = p > 0.3 && p < 1.05 ? Math.sin((p - 0.3) * Math.PI * 2 * 2.8) * 22 : 0;
      F.arms[1] = { a1: lerp(20, 100, k), a2: lerp(10, 150 + flick, k) };
      F.eyes = k > 0.6 ? "happy" : F.eyes; F.mouth = k > 0.6 ? "open" : F.mouth;
    } },
    jump: { dur: 1.05, fn: jumpFn },
    hop: { dur: 0.62, fn(F, p) {
      if (p < 0.12) { F.bob = 1; F.sq = 1; }
      else if (p < 0.5) { const k = seg(p, 0.12, 0.5); F.air = Math.sin(k * Math.PI) * 5; F.sq = k < 0.3 ? -1 : 0; F.legs = [[0, 1], [0, 1]]; F.arms = [{ a1: 60, a2: 80 }, { a1: 60, a2: 80 }]; }
      else if (p < 0.62) { F.bob = 1; F.sq = 1; }
      F.shadow = 1 - F.air / 12;
    } },
    happy: { dur: 1.3, fn(F, p, A) { jumpFn(F, p * 1.05 / 1.3, A); F.eyes = "happy"; F.mouth = "open"; F.sparkle = p; if (p > 0.15 && p < 0.9) F.arms = [{ a1: 155, a2: 170 }, { a1: 155, a2: 170 }]; } },
    dance: { dur: 2.2, fn(F, p) {
      const beat = p * 2.4, s = Math.sin(beat * Math.PI * 2);
      F.lean = Math.round(s * 2); F.bob = Math.abs(s) > 0.6 ? 0 : 1;
      F.legs = s > 0 ? [[0, 0], [0, Math.abs(s) > 0.5 ? 2 : 0]] : [[0, Math.abs(s) > 0.5 ? 2 : 0], [0, 0]];
      const up = Math.floor(beat * 2) % 2;
      F.arms = up ? [{ a1: 150, a2: 175 }, { a1: 40, a2: 70 }] : [{ a1: 40, a2: 70 }, { a1: 150, a2: 175 }];
      F.eyes = "happy"; F.mouth = "open"; F.notes = p;
    } },
    nod: { dur: 0.9, fn(F, p) { F.bob = (p > 0.1 && p < 0.3) || (p > 0.5 && p < 0.7) ? 1 : 0; F.eyes = "happy"; F.mouth = "open"; } },
    spin: { dur: 1.2, fn(F, p) {
      const k = Math.floor(p * 8);
      F.flip = k % 2 === 1; F.air = Math.sin(seg(p, 0, 1) * Math.PI) * 3; F.sq = k % 2 ? -1 : 0;
      F.arms = [{ a1: 80, a2: 90 }, { a1: 80, a2: 90 }]; F.eyes = "happy"; F.mouth = "open";
    } },
    poke: { dur: 0.75, fn(F, p) {
      const k = Math.exp(-p * 6) * Math.cos(p * 30);
      F.sq = Math.round(k * 3); F.eyes = p < 0.45 ? "x" : "open"; F.mouth = "o";
      F.arms = [{ a1: 50, a2: 60 }, { a1: 50, a2: 60 }];
    } },
    stretch: { dur: 2.0, fn(F, p) {
      const k = eIO(seg(p, 0.05, 0.6)) * (1 - eIO(seg(p, 1.4, 1.9)));
      F.arms = [{ a1: lerp(20, 168, k), a2: lerp(10, 178, k) }, { a1: lerp(20, 168, k), a2: lerp(10, 178, k) }];
      F.sq = k > 0.7 ? -1 : 0; F.eyes = k > 0.5 ? "closed" : "open"; F.mouth = k > 0.5 ? "o" : "smile";
      if (p > 1.9) F.bob = 1;
    } },
    lookaround: { dur: 2.3, fn(F, p) {
      const x = p < 0.15 ? 0 : p < 0.85 ? -1 : p < 0.95 ? 0 : p < 1.7 ? 1 : 0;
      F.look = [x, -0.2]; F.lean = p > 0.25 && p < 0.8 ? -1 : p > 1.05 && p < 1.65 ? 1 : 0;
    } },
    scan: { dur: 2.2, fn(F, p) {
      F.glow = 1; F.eyes = "wide"; F.look = [Math.sin(p * Math.PI * 1.4) * 1, -0.2];
      F.lean = Math.round(Math.sin(p * Math.PI * 1.4));
    } },
    shrug: { dur: 1.3, fn(F, p) {
      const k = eOut(seg(p, 0.05, 0.3)) * (1 - eIO(seg(p, 0.9, 1.2)));
      F.arms = [{ a1: lerp(20, 95, k), a2: lerp(10, 160, k) }, { a1: lerp(20, 95, k), a2: lerp(10, 160, k) }];
      F.bob = k > 0.5 ? -0 : 0; F.sq = k > 0.5 ? 1 : 0; F.mouth = k > 0.5 ? "flat" : "smile"; F.look = [0, -0.5];
    } },
  };
  function waveFn(F, p) {
    // a real wave: dip, raise, three wrist swings that relax, lower, settle
    const raise = eOut(seg(p, 0.12, 0.44));
    const lower = eIO(seg(p, 1.78, 2.15));
    const k = raise * (1 - lower);
    let a1 = lerp(20, 138, k), a2 = lerp(10, 162, k);
    if (p < 0.12) { F.bob = 1; a1 = 20 - 8 * seg(p, 0, 0.12); }
    if (p > 0.44 && p < 1.78) {
      const w = p - 0.44, amp = 30 * (1 - 0.45 * seg(p, 1.25, 1.78));
      a2 = 162 + Math.sin(w * Math.PI * 2 * 2.5) * amp;
      a1 = 138 + Math.sin(w * Math.PI * 2 * 2.5 - 0.8) * 5;
      F.lean = -1;
      F.bob = Math.sin(w * Math.PI * 2 * 1.25) > 0.75 ? 1 : 0;
    }
    if (p > 2.15) { const s = seg(p, 2.15, 2.35); a1 = 20 + Math.sin(s * Math.PI) * 6; }
    F.arms[1] = { a1, a2 };
    F.arms[0] = { a1: 20 + 8 * k, a2: 10 + 6 * k };
    if (p > 0.28 && p < 1.98) { F.eyes = "happy"; F.mouth = "open"; F.look = [0, 0]; }
  }
  function jumpFn(F, p) {
    if (p < 0.16) { const k = eOut(seg(p, 0, 0.16)); F.bob = Math.round(2 * k); F.sq = Math.round(1 * k); F.arms = [{ a1: 20 + 25 * k, a2: 30 + 30 * k }, { a1: 20 + 25 * k, a2: 30 + 30 * k }]; F.eyes = "happy"; }
    else if (p < 0.72) {
      const k = seg(p, 0.16, 0.72);
      F.air = Math.sin(k * Math.PI) * 10; F.sq = k < 0.18 ? -1 : 0; F.legs = [[0, k > 0.2 && k < 0.8 ? 1 : 0], [0, k > 0.2 && k < 0.8 ? 1 : 0]];
      const up = Math.sin(Math.min(1, k * 1.6) * Math.PI / 2);
      F.arms = [{ a1: lerp(45, 150, up), a2: lerp(60, 168, up) }, { a1: lerp(45, 150, up), a2: lerp(60, 168, up) }];
      F.eyes = "wide"; F.mouth = "open";
    } else if (p < 0.86) { F.bob = 2; F.sq = 2; F.arms = [{ a1: 55, a2: 70 }, { a1: 55, a2: 70 }]; F.eyes = "happy"; }
    else { const k = seg(p, 0.86, 1.05); F.bob = k < 0.5 ? 1 : 0; F.sq = k < 0.5 ? -1 : 0; }
    F.shadow = 1 - F.air / 14;
  }

  const GREET = { echo: "wave", pixel: "wave2", tempo: "wave3" };
  const FIDGETS = { echo: ["smallwave", "stretch", "lookaround", "nod"], pixel: ["hop", "scan", "lookaround", "shrug"], tempo: ["dance", "nod", "lookaround", "smallwave"] };
  const SIGNATURE = { echo: "wave", pixel: "jump", tempo: "dance" };

  class Actor {
    constructor(kind, pose) {
      this.kind = PAL[kind] ? kind : "echo"; this.pose = pose || "idle";
      this.R = new Raster(); this.t = rnd(0, 10); this.act = null; this.queue = [];
      this.blinkAt = rnd(1, 4); this.blinkEnd = 0; this.lookAt = 0; this.look = [0, 0]; this.lookGoal = [0, 0];
      this.fidgetAt = rnd(5, 9); this.lap = { st: "none", t: 0, open: 0 }; this.walkT = 0;
      this.walking = false; this.facing = 1; this.mood = "idle"; this.level = 0; this.leanV = 0; this.pointDir = 0;
      this.target = null; this.lastInput = performance.now(); this.poseT = 0; this.nextWave = 0; this.coder = false;
      this.thinkTapT = 0; this.typePause = rnd(4, 7); this.sleepy = false;
      if (this.pose === "type") this.startLaptop();
    }
    setPose(p) {
      if (p === this.pose) return;
      const was = this.pose; this.pose = p; this.poseT = 0;
      if (p === "type" && (this.lap.st === "none" || this.lap.st === "stow" || this.lap.st === "close")) this.startLaptop();
      if (was === "type" && p !== "type") this.stopLaptop();
      if (p === "wave") { this.play(GREET[this.kind], true); this.nextWave = rnd(4.5, 7); }
    }
    play(name, force) {
      if (!ACT[name]) return false;
      if (this.act && !force && this.act.t < ACT[this.act.name].dur * 0.6) return false;
      if (this.act && force && this.act.name === name && this.act.t < ACT[name].dur * 0.5) return false;
      this.act = { name, t: 0 }; this.lastInput = performance.now(); this.sleepy = false;
      return true;
    }
    greet() { return this.play(GREET[this.kind]); }
    startLaptop() { if (this.lap.st === "none" || this.lap.st === "stow") this.lap = { st: "pull", t: 0, open: 0 }; else if (this.lap.st === "close") this.lap = { st: "open", t: 0, open: this.lap.open }; }
    stopLaptop() { if (this.lap.st === "typing" || this.lap.st === "open") this.lap = { st: "close", t: 0, open: this.lap.open }; else if (this.lap.st === "pull") this.lap.st = "stow", this.lap.t = 0.3; }

    step(dt) {
      this.t += dt; this.poseT += dt;
      if (this.act) { this.act.t += dt; if (this.act.t >= ACT[this.act.name].dur) this.act = null; }
      // blink
      if (this.t > this.blinkAt) { this.blinkEnd = this.t + 0.12; this.blinkAt = this.t + (Math.random() < 0.18 ? 0.28 : rnd(2.4, 5.2)); }
      // wandering gaze
      if (this.t > this.lookAt) {
        this.lookGoal = Math.random() < 0.4 ? [0, 0] : [rnd(-1, 1), rnd(-0.5, 0.4)];
        this.lookAt = this.t + rnd(1.2, 3.6);
      }
      const goal = this.target || this.lookGoal;
      this.look[0] += (goal[0] - this.look[0]) * Math.min(1, dt * 7);
      this.look[1] += (goal[1] - this.look[1]) * Math.min(1, dt * 7);
      // laptop routine
      const L = this.lap;
      if (L.st !== "none") {
        L.t += dt;
        if (L.st === "pull" && L.t > 1.05) { L.st = "open"; L.t = 0; }
        else if (L.st === "open") { L.open = Math.min(1, L.t / 0.48); if (L.t > 0.55) { L.st = "typing"; L.t = 0; L.open = 1; } }
        else if (L.st === "typing" && this.codeUntil && this.t > this.codeUntil && !this.busy) { this.codeUntil = 0; this.stopLaptop(); }
        else if (L.st === "close") { L.open = Math.max(0, 1 - L.t / 0.42); if (L.t > 0.48) { L.st = "stow"; L.t = 0; L.open = 0; } }
        else if (L.st === "stow" && L.t > 0.85) { L.st = "none"; L.t = 0; }
      }
      // periodic waves / fidgets
      if (!this.act && !this.walking && L.st === "none" && this.mood === "idle") {
        if (this.pose === "wave" && this.poseT > this.nextWave) { this.play(GREET[this.kind]); this.nextWave = this.poseT + rnd(5, 8); }
        else if (this.pose === "idle" && this.t > this.fidgetAt && this.fidgets !== false) {
          const list = FIDGETS[this.kind]; this.play(list[Math.floor(Math.random() * list.length)]);
          this.fidgetAt = this.t + rnd(6, 12);
        }
      }
      if (this.walking) this.walkT += dt * (this.walkSpeed || 1);
      // pets doze off when left alone
      if (this.petMode && this.mood === "idle" && performance.now() - this.lastInput > 75000) this.sleepy = true;
    }

    frame() {
      const F = blank(), t = this.t, k = this.kind;
      F.look = [this.look[0], this.look[1]];
      F.flip = this.facing < 0;
      // breathing / groove
      if (k === "tempo") F.bob = Math.sin(t * 7.3) > 0.35 ? 1 : 0;
      else F.bob = Math.sin(t * 2.4 + (k === "pixel" ? 1.3 : 0)) > 0.45 ? 1 : 0;
      if (k === "tempo" && this.pose === "idle" && !this.walking && this.lap.st === "none") F.notes = t;

      // poses
      const pose = this.pose;
      if (pose === "think" || this.mood === "think") this.think(F, t);
      if (pose === "peek") this.peek(F, this.poseT);
      if (this.mood !== "idle") this.moodFrame(F, t);
      if (this.sleepy) this.sleepFrame(F, t);
      if (this.lap.st !== "none") this.laptopFrame(F, t);
      if (this.walking) this.walkFrame(F);
      if (this.pointDir) {
        const i = this.pointDir > 0 ? 1 : 0;
        F.arms[i] = { a1: 92, a2: 88 }; F.look = [this.pointDir * (this.facing < 0 ? -1 : 1), -0.1]; F.lean = this.pointDir > 0 ? 1 : -1;
      }
      if (this.leanV) F.lean += Math.round(this.leanV);
      // one-shot on top
      if (this.act) ACT[this.act.name].fn(F, this.act.t, this);
      // blink last (unless the move set its own eyes)
      if (this.t < this.blinkEnd && (F.eyes === "open" || F.eyes === "wide")) F.eyes = "closed";
      return F;
    }
    think(F, t) {
      const i = 1;
      const tap = Math.sin(t * 5) > 0.6 ? 1 : 0;
      F.arms[i] = { front: true, hand: [GEO[this.kind].x1 - 7, GEO[this.kind].y0 + 19 + F.bob + tap], bend: 2 };
      F.look = [0.7, -0.9]; F.mouth = "flat"; F.bubble = t * 1.6; F.glow = this.kind === "echo" ? 1 : 0;
      F.lean = Math.sin(t * 0.9) > 0.5 ? 1 : 0;
    }
    peek(F, p) {
      const c = p % 6.2;
      let h;
      if (c < 0.55) h = lerp(26, 0, eBack(seg(c, 0, 0.55)));
      else if (c < 4.6) h = 0;
      else if (c < 5.0) h = lerp(0, 26, eIn(seg(c, 4.6, 5.0)));
      else h = 26;
      F.hide = Math.round(clamp(h, -2, 26));
      F.look = c < 1.0 ? [0, 0] : c < 2.0 ? [-1, -0.3] : c < 3.0 ? [1, -0.3] : [0, 0];
      F.lean = c > 1.1 && c < 1.9 ? -1 : c > 2.1 && c < 2.9 ? 1 : 0;
      if (c > 3.0 && c < 4.4) { F.eyes = "happy"; F.mouth = "open"; const w = c - 3.0, kk = eOut(seg(w, 0, 0.25)) * (1 - eIO(seg(w, 1.1, 1.4))); F.arms[1] = { a1: lerp(20, 105, kk), a2: lerp(10, 150 + Math.sin(w * 16) * 20, kk) }; }
      F.shadow = 0;
    }
    walkFrame(F) {
      const fr = Math.floor(this.walkT * 10) % 8;
      const T = [[2, 0, -2, 0, 0, 1], [1, 0, -1, 0, 1, 0.6], [0, 0, 0, 2, 0, 0], [-1, 0, 1, 1, -1, -0.6],
                 [-2, 0, 2, 0, 0, -1], [-1, 0, 1, 0, 1, -0.6], [0, 2, 0, 0, 0, 0], [1, 1, -1, 0, -1, 0.6]][fr];
      F.legs = [[T[0], T[1]], [T[2], T[3]]];
      F.bob = T[4] > 0 ? 1 : 0; F.air = T[4] < 0 ? 1 : 0;
      F.arms = [{ a1: 20 + 16 * T[5], a2: 12 + 22 * T[5] }, { a1: 20 - 16 * T[5], a2: 12 - 22 * T[5] }];
      F.lean = 1; F.look = [1, 0]; F.notes = -1;
    }
    laptopFrame(F, t) {
      const L = this.lap, G = GEO[this.kind];
      const c = 20, deck = 42;
      F.notes = -1; F.bubble = -1;
      if (L.st === "pull") {
        const p = L.t;
        if (p < 0.32) { // reach behind
          const k = eOut(seg(p, 0, 0.32));
          F.arms[1] = { a1: lerp(20, 70, k), a2: lerp(10, 40, k) }; F.lean = Math.round(k); F.look = [1, 0.3];
        } else if (p < 0.8) { // bring it round to the front and set it down
          const k = eIO(seg(p, 0.32, 0.8));
          F.arms[1] = { front: k > 0.45, hand: [lerp(G.x1 + 4, c + 3, k), lerp(G.y0 + G.sh + 4, deck - 1, k)], bend: 2 };
          F.laptop = { held: "R", open: 0 }; F.bob = k > 0.5 ? 2 : 1; F.look = [lerp(1, 0, k), lerp(0.3, 1, k)];
          F.eyes = k > 0.6 ? "wide" : "open";
        } else { // let go, straighten up
          const k = eOut(seg(p, 0.8, 1.05));
          F.laptop = { open: 0 }; F.arms[1] = { a1: lerp(-20, 20, k), a2: lerp(-10, 10, k), front: k < 0.5 };
          F.bob = k < 0.5 ? 1 : 0; F.look = [0, 1];
        }
        return;
      }
      if (L.st === "stow") {
        const p = L.t;
        if (p < 0.3) { const k = eOut(seg(p, 0, 0.3)); F.laptop = { open: 0 }; F.arms[1] = { front: true, hand: [lerp(G.x1 - 4, c + 3, k), lerp(G.y0 + G.sh + 6, deck - 1, k)], bend: 2 }; F.bob = 1 + Math.round(k); F.look = [0, 1]; }
        else if (p < 0.62) { const k = eIO(seg(p, 0.3, 0.62)); F.laptop = { held: "R", open: 0 }; F.arms[1] = { front: k < 0.5, hand: [lerp(c + 3, G.x1 + 5, k), lerp(deck - 1, G.y0 + G.sh + 3, k)], bend: 2 }; F.bob = k < 0.5 ? 1 : 0; F.look = [1, 0.2]; }
        else { const k = eOut(seg(p, 0.62, 0.85)); F.arms[1] = { a1: lerp(70, 20, k), a2: lerp(40, 10, k) }; F.lean = k < 0.5 ? 1 : 0; }
        return;
      }
      F.laptop = { open: L.open };
      const lidTop = deck + 1 - [0, 3, 6, 10][clamp(Math.round(L.open * 3), 0, 3)];
      if (L.st === "open" || L.st === "close") {
        F.arms = [{ front: true, hand: [c - 6, lidTop], bend: 2 }, { front: true, hand: [c + 6, lidTop], bend: 2 }];
        F.look = [0, 1]; F.eyes = L.open > 0.7 ? "wide" : "open"; F.bob = 1;
        return;
      }
      // typing
      const paused = (t % this.typePause) > this.typePause - 1.0;
      const fr = Math.floor(t * 9);
      const tapL = hash(fr * 2.1) > 0.45 ? 1 : 0, tapR = hash(fr * 3.7 + 1) > 0.45 ? 1 : 0;
      if (paused) {
        F.arms = [{ front: true, hand: [c - 5, lidTop], bend: 2 }, { front: true, hand: [G.x1 - 7, G.y0 + 19 + F.bob], bend: 2 }];
        F.look = [0.6, -0.8]; F.mouth = "flat";
      } else {
        F.arms = [{ front: true, hand: [c - 5, lidTop - tapL], bend: 2 }, { front: true, hand: [c + 4, lidTop - tapR], bend: 2 }];
        F.look = [Math.sin(t * 1.3) * 0.4, 1]; F.mouth = this.kind === "tempo" ? "open" : "smile";
        F.bits = true;
      }
      F.bob = Math.sin(t * 2) > 0.6 ? 1 : 0;
    }
    moodFrame(F, t) {
      const m = this.mood;
      if (m === "listen") { F.eyes = "wide"; F.look = [0, -0.2]; F.lean = 1; F.glow = 1; F.ear = 1; F.mouth = "o"; F.arms[0] = { front: true, hand: [GEO[this.kind].x0 + 1, GEO[this.kind].y0 + 11], bend: -2 }; }
      else if (m === "talk") {
        F.mouth = "talk"; F.talk = clamp(this.level + Math.abs(Math.sin(t * 13)) * 0.5, 0, 1);
        const g = Math.sin(t * 2.6);
        F.arms[1] = { a1: 50 + g * 25, a2: 90 + g * 30 }; F.arms[0] = { a1: 28 - g * 6, a2: 20 };
        F.bob = Math.sin(t * 6) > 0.5 ? 1 : 0;
      }
      else if (m === "sad") { F.eyes = "sad"; F.mouth = "frown"; F.bob = 1; F.look = [0, 0.8]; F.arms = [{ a1: 6, a2: 2 }, { a1: 6, a2: 2 }]; }
      else if (m === "shy") {
        if (this.kind === "echo") { F.cover = 1; F.arms = [{ front: true, hand: [15, GEO.echo.y0 + 11 + F.bob], bend: 2 }, { front: true, hand: [25, GEO.echo.y0 + 11 + F.bob], bend: 2 }]; }
        else { F.eyes = this.kind === "pixel" ? "half" : "closed"; F.look = [-1, 0.6]; F.lean = -1; F.arms = [{ a1: 10, a2: -10 }, { a1: 10, a2: -10 }]; }
      }
      else if (m === "watch") { F.lean = this.target ? Math.round(clamp(this.target[0], -1, 1)) : 0; F.eyes = "open"; }
      else if (m === "happy") { F.eyes = "happy"; F.mouth = "open"; F.sparkle = t; }
    }
    sleepFrame(F, t) {
      F.eyes = "closed"; F.mouth = this.kind === "tempo" ? "flat" : "o"; F.zzz = t; F.bob = Math.sin(t * 1.2) > 0 ? 1 : 0;
      F.arms = [{ a1: 8, a2: 0 }, { a1: 8, a2: 0 }]; F.notes = -1; F.sq = Math.sin(t * 1.2) > 0 ? 1 : 0;
    }
    draw() {
      const F = this.frame();
      paint(this.R, this.kind, F, this.t);
      return this.R.buf;
    }
  }

  /* ═══ loop ════════════════════════════════════════════════════════════ */
  const live = new Set();
  let raf = 0, last = 0;
  const STEP = 1 / 12;     // pixel animation runs on twos-ish: 12 fps poses
  function loop(now) {
    raf = requestAnimationFrame(loop);
    const dt = Math.min(0.1, (now - (last || now)) / 1000); last = now;
    for (const v of live) {
      if (!v.alive()) { live.delete(v); continue; }
      v.tick(dt);
    }
    if (!live.size) { cancelAnimationFrame(raf); raf = 0; last = 0; }
  }
  function track(v) { live.add(v); if (!raf) raf = requestAnimationFrame(loop); }

  function makeImage() { return new ImageData(W, H); }
  function blit(ctx, img, buf) { new Uint32Array(img.data.buffer).set(buf); ctx.putImageData(img, 0, 0); }

  /* ═══ DOM mascots (replaces CantoCrew.render) ═══════════════════════ */
  const CSS = `
  .mascot.px { aspect-ratio: 40 / 48; position: relative; }
  .mascot.px > canvas.px-c { width: 100%; height: 100%; display: block; image-rendering: pixelated; image-rendering: crisp-edges; cursor: inherit; }
  .mascot.px { animation: none !important; }
  .px-lane { position: absolute; left: 3%; right: 3%; bottom: 100%; height: 76px; pointer-events: none; z-index: 4; }
  .px-lane .mascot.px { position: absolute; bottom: -3px; left: 0; width: 60px; pointer-events: auto; cursor: pointer; will-change: transform; }
  .aud-frame.px-has-lane .peek { display: none !important; }
  .px-coder { position: absolute; right: 28px; bottom: calc(100% - 8px); width: 66px; z-index: 6; cursor: pointer; }
  .px-coder .mascot.px { width: 100%; }
  .px-coder-tip { position: absolute; right: 100%; bottom: 60%; margin-right: 4px; white-space: nowrap; font: 500 11.5px/1 Inter, system-ui, sans-serif; color: #5b5b6b;
    background: rgba(255,255,255,.92); border: 1px solid rgba(22,22,27,.1); border-radius: 999px; padding: 6px 10px; box-shadow: 0 6px 18px rgba(22,22,40,.08);
    opacity: 0; transform: translateY(4px); transition: opacity .2s, transform .2s; pointer-events: none; }
  .px-coder:hover .px-coder-tip, .px-coder.tip .px-coder-tip { opacity: 1; transform: none; }
  @media (max-width: 720px) { .px-lane .mascot.px { width: 44px; } .px-lane { height: 56px; } .px-coder { width: 44px; right: 18px; } }
  `;

  class DomMascot {
    constructor(el) {
      this.el = el; this.vis = true; this.seen = false; this.acc = 0;
      this.actor = new Actor(el.dataset.mascot, el.dataset.pose);
      this.canvas = document.createElement("canvas"); this.canvas.width = W; this.canvas.height = H; this.canvas.className = "px-c";
      this.ctx = this.canvas.getContext("2d"); this.img = makeImage();
      el.classList.add("px"); el.innerHTML = ""; el.appendChild(this.canvas);
      el.setAttribute("role", "img");
      if (!el.getAttribute("aria-label")) el.setAttribute("aria-label", `${this.actor.kind[0].toUpperCase() + this.actor.kind.slice(1)}, a CantoWork companion`);
      el.addEventListener("click", () => { this.actor.greet(); });
      if ("IntersectionObserver" in window) {
        this.io = new IntersectionObserver((es) => es.forEach((e) => {
          this.vis = e.isIntersecting;
          if (e.isIntersecting && !this.seen) { this.seen = true; this.entrance(); }
        }), { threshold: 0.2 });
        this.io.observe(el);
      } else { this.seen = true; this.entrance(); }
      this.paintNow();
      track(this);
    }
    entrance() {
      const a = this.actor;
      if (a.pose === "idle" && !this.el.closest(".a-head")) setTimeout(() => a.play(SIGNATURE[a.kind]), 250 + Math.random() * 500);
    }
    update() {
      const k = this.el.dataset.mascot, p = this.el.dataset.pose || "idle";
      if (PAL[k] && k !== this.actor.kind) { const pose = this.actor.pose; this.actor = new Actor(k, pose); this.actor.setPose(p); this.entrance(); }
      else this.actor.setPose(p);
      if (this.canvas.parentNode !== this.el) { this.el.innerHTML = ""; this.el.appendChild(this.canvas); this.el.classList.add("px"); }
    }
    alive() { if (!this.el.isConnected) { this.io?.disconnect(); this.el.__px = null; return false; } return true; }
    tick(dt) {
      if (!this.vis || REDUCED) return;
      this.actor.step(dt);
      this.acc += dt;
      if (this.acc < STEP) return;
      this.acc = 0;
      this.paintNow();
    }
    paintNow() { blit(this.ctx, this.img, this.actor.draw()); }
  }
  function render(el) {
    if (!el || !el.dataset || !PAL[el.dataset.mascot]) return;
    if (el.__px) { el.__px.update(); return; }
    el.__px = new DomMascot(el);
  }

  /* ═══ walkers: three characters strolling along a lane ═════════════ */
  function walkers(host) {
    const lane = document.createElement("div"); lane.className = "px-lane"; lane.setAttribute("aria-hidden", "true");
    host.appendChild(lane); host.classList.add("px-has-lane");
    const crew = ["pixel", "echo", "tempo"].map((k, i) => {
      const el = document.createElement("div"); el.className = "mascot"; el.dataset.mascot = k; el.dataset.pose = "idle";
      lane.appendChild(el); render(el);
      const m = el.__px; m.actor.fidgets = false;
      return { el, m, a: m.actor, x: 0.18 + i * 0.3, goal: null, wait: 0.6 + i * 0.9, speed: 0, mode: "rest", restUntil: 0, met: 0 };
    });
    const v = {
      alive: () => lane.isConnected,
      tick(dt) {
        const w = lane.clientWidth; if (!w) return;
        const t = performance.now() / 1000;
        crew.forEach((c, i) => {
          const a = c.a, sw = c.el.clientWidth || 60;
          const span = Math.max(1, w - sw);
          if (c.mode === "rest" && t > c.restUntil && !a.act) {
            // pick somewhere new, not too close to where we are
            let g = rnd(0, 1); if (Math.abs(g - c.x) < 0.22) g = c.x > 0.5 ? rnd(0, 0.35) : rnd(0.65, 1);
            c.goal = g; c.mode = "walk"; a.walking = true; a.walkSpeed = 1; a.facing = g > c.x ? 1 : -1;
            c.speed = (38 + i * 6) / span;     // css px per second → lane fraction
          }
          if (c.mode === "walk") {
            const dir = Math.sign(c.goal - c.x);
            c.x += dir * c.speed * dt;
            // bump into a friend → both stop and say hi
            for (const o of crew) {
              if (o === c || t < c.met) continue;
              const gap = (o.x - c.x) * span;
              if (Math.abs(gap) < sw * 0.95 && Math.sign(gap) === dir) {
                c.met = o.met = t + 9; stop(c, t, 0); stop(o, t, 0);
                c.a.facing = Math.sign(gap) || 1; o.a.facing = -c.a.facing;
                setTimeout(() => c.a.play(GREET[c.a.kind], true), 120);
                setTimeout(() => o.a.play(GREET[o.a.kind], true), 650);
                c.restUntil = o.restUntil = t + 2.9;
              }
            }
            if (c.mode === "walk" && (dir === 0 || Math.sign(c.goal - c.x) !== dir)) {
              c.x = c.goal; stop(c, t, 1);
            }
          }
          c.x = clamp(c.x, 0, 1);
          const px = Math.round(c.x * span / (sw / 40)) * (sw / 40);     // snap to sprite pixels
          c.el.style.transform = `translateX(${px}px)`;
        });
      },
    };
    function stop(c, t, choose) {
      c.mode = "rest"; c.a.walking = false;
      c.restUntil = t + rnd(1.4, 3.2);
      if (!choose) return;
      const r = Math.random();
      const pick = r < 0.28 ? (() => { c.a.facing = 1; return GREET[c.a.kind]; })() : r < 0.48 ? "jump" : r < 0.66 ? "lookaround" : r < 0.8 ? SIGNATURE[c.a.kind] : null;
      if (pick) { setTimeout(() => c.a.play(pick, true), 160); c.restUntil = t + (ACT[pick]?.dur || 1) + rnd(0.6, 1.8); }
      if (r >= 0.28 && Math.random() < 0.5) c.a.facing = 1;   // turn to face the viewer now and then
    }
    track(v);
    return v;
  }

  /* ═══ CantoCode coder: pulls out a laptop and types ═════════════════ */
  function mountCoder(host, kind = "tempo") {
    if (!host || host.querySelector(".px-coder")) return null;
    const box = document.createElement("div"); box.className = "px-coder";
    box.innerHTML = `<span class="px-coder-tip">Tempo writes the code</span>`;
    const el = document.createElement("div"); el.className = "mascot"; el.dataset.mascot = kind; el.dataset.pose = "idle";
    if (getComputedStyle(host).position === "static") host.style.position = "relative";
    box.appendChild(el); host.appendChild(box); render(el);
    const a = el.__px.actor; a.fidgets = false; a.coder = true;
    const session = (secs) => { a.codeUntil = a.t + secs + 1.6; if (a.lap.st === "none" || a.lap.st === "stow" || a.lap.st === "close") a.startLaptop(); };
    setTimeout(() => session(5.5), 500);   // first launch
    box.addEventListener("click", (e) => { e.stopPropagation(); if (a.lap.st === "typing") a.codeUntil = a.t + 4; else session(5); });
    const busyEl = () => document.getElementById("btn-ctx");
    const v = {
      alive: () => box.isConnected,
      tick() {
        const busy = !!busyEl()?.classList.contains("busy");
        if (busy && !a.busy) session(3);
        a.busy = busy;
        if (busy) a.codeUntil = Math.max(a.codeUntil || 0, a.t + 2);
      },
    };
    track(v);
    return el;
  }

  /* ═══ stage: the sign-in crew (crew3d.js API) ═══════════════════════ */
  function createStage(canvas, opts = {}) {
    const ctx = canvas.getContext("2d");
    const CAST = [
      { kind: "tempo", x: 0.3, s: 0.82, delay: 0.38 },
      { kind: "pixel", x: 0.7, s: 0.82, delay: 0.2 },
      { kind: "echo", x: 0.5, s: 1, delay: 0 },
    ];
    const actors = CAST.map((c) => {
      const a = new Actor(c.kind, "idle"); a.fidgets = true;
      const off = document.createElement("canvas"); off.width = W; off.height = H;
      return { ...c, a, off, octx: off.getContext("2d"), img: makeImage(), drop: opts.dropIn === false ? 1 : -c.delay, landed: opts.dropIn === false };
    });
    const S = { mood: "idle", pointer: null, target: null };
    let alive = true, acc = 0;
    function layout() {
      const dpr = Math.min(devicePixelRatio || 1, 2);
      const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
      return { w, h, dpr };
    }
    function screenPos(c, L) {
      const base = Math.max(2, Math.floor(Math.min(L.h * 0.2, L.w * 0.2) / H));
      const scale = c.s === 1 ? base + 1 : base;      // Echo stands in front, a size up
      const x = Math.round(L.w * c.x - (W * scale) / 2), y = Math.round(L.h * 0.74 - FEET * scale) + (c.s === 1 ? Math.round(L.h * 0.03) : 0);
      return { x, y, scale };
    }
    const v = {
      alive: () => alive && canvas.isConnected,
      tick(dt) {
        const L = layout();
        acc += dt;
        actors.forEach((c) => {
          if (c.drop < 1) {
            c.drop += dt * 1.6;
            if (c.drop >= 1 && !c.landed) { c.landed = true; c.a.play("poke", true); setTimeout(() => c.a.play(SIGNATURE[c.kind]), 700); }
          }
          // eyes follow the pointer or the watched field
          const P = screenPos(c, L), r = canvas.getBoundingClientRect();
          let goal = null;
          const tgt = S.mood === "watch" && S.target ? S.target.getBoundingClientRect() : null;
          const pt = tgt ? { x: tgt.left + tgt.width / 2, y: tgt.top + tgt.height / 2 } : S.pointer && performance.now() - S.pointerT < 4000 ? S.pointer : null;
          if (pt) {
            const cxp = r.left + (P.x + (W * P.scale) / 2) / L.dpr, cyp = r.top + (P.y + 24 * P.scale) / L.dpr;
            goal = [clamp((pt.x - cxp) / 260, -1, 1), clamp((pt.y - cyp) / 200, -1, 1)];
          }
          c.a.target = goal;
          c.a.step(dt);
        });
        if (acc < STEP) return;
        acc = 0;
        ctx.clearRect(0, 0, L.w, L.h);
        ctx.imageSmoothingEnabled = false;
        actors.forEach((c) => {
          const P = screenPos(c, L);
          let y = P.y;
          if (c.drop < 1) { const k = clamp(c.drop, 0, 1); y = Math.round(lerp(-H * P.scale - 40, P.y, eIn(k))); if (c.drop < 0) return; }
          blit(c.octx, c.img, c.a.draw());
          ctx.drawImage(c.off, P.x, Math.round(y / P.scale) * P.scale, W * P.scale, H * P.scale);
        });
      },
    };
    track(v);
    return {
      dropIn() { actors.forEach((c) => { c.drop = -c.delay; c.landed = false; }); },
      advance(seconds) { for (let k = 0; k < seconds * 60; k++) v.tick(1 / 60); },
      pointer(x, y) { S.pointer = { x, y }; S.pointerT = performance.now(); },
      watch(el) { S.target = el; if (el) this.setMood("watch"); },
      setMood(m) {
        S.mood = m;
        actors.forEach((c) => {
          c.a.mood = m === "think" || m === "sad" || m === "shy" || m === "watch" || m === "happy" ? m : "idle";
          if (m === "think") c.a.pose = "think"; else if (c.a.pose === "think") c.a.pose = "idle";
          if (m === "happy") setTimeout(() => c.a.play("happy", true), c.delay * 400);
          if (m === "sad") c.a.act = null;
        });
        if (m !== "watch") S.target = null;
      },
      snapshot() { return canvas.toDataURL("image/png"); },
      cheer() { this.setMood("happy"); },
      dispose() { alive = false; },
    };
  }

  /* ═══ pet: same API as pet3d.js createPet ════════════════════════════ */
  const CHARACTERS = {
    echo: { name: "Echo", blurb: "Friendly and chatty. Loves a good conversation.", voice: "en-US-AvaMultilingualNeural" },
    pixel: { name: "Pixel", blurb: "Curious and sharp-eyed. Notices everything.", voice: "en-US-AndrewMultilingualNeural" },
    tempo: { name: "Tempo", blurb: "Upbeat and creative. Always in rhythm.", voice: "en-US-EmmaMultilingualNeural" },
  };
  function createPet(canvas, kind = "echo", opts = {}) {
    const ctx = canvas.getContext("2d", { willReadFrequently: !!opts.onRender });
    let a = new Actor(kind, "idle"); a.petMode = true;
    const off = document.createElement("canvas"); off.width = W; off.height = H;
    const octx = off.getContext("2d"), img = makeImage();
    let alive = true, acc = 0, readBuf = null;
    function layout() {
      const dpr = Math.min(devicePixelRatio || 1, 2);
      const w = Math.max(1, Math.round((canvas.clientWidth || canvas.width) * dpr)), h = Math.max(1, Math.round((canvas.clientHeight || canvas.height) * dpr));
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
      return { w, h };
    }
    // a stand-in for the three.js renderer so pet.html's readPixels path works unchanged
    const fake = {
      getContext: () => ({
        get drawingBufferWidth() { return canvas.width; }, get drawingBufferHeight() { return canvas.height; },
        RGBA: 0, UNSIGNED_BYTE: 0,
        readPixels(x, y, w, h, f, t, out) {
          const d = ctx.getImageData(0, 0, w, h).data, row = w * 4;
          for (let j = 0; j < h; j++) out.set(d.subarray((h - 1 - j) * row, (h - j) * row), j * row);  // bottom-up like WebGL
        },
      }),
    };
    const v = {
      alive: () => alive,
      tick(dt) {
        a.step(dt); acc += dt;
        if (acc < STEP && !opts.onRender) return;
        if (acc >= STEP) {
          acc = 0;
          const L = layout();
          blit(octx, img, a.draw());
          const scale = Math.max(1, Math.floor(Math.min(L.w / W, (L.h * 0.92) / H)));
          ctx.clearRect(0, 0, L.w, L.h); ctx.imageSmoothingEnabled = false;
          const x = Math.round((L.w - W * scale) / 2), y = Math.round(L.h * 0.95 - (FEET + 2) * scale);
          ctx.drawImage(off, x, y, W * scale, H * scale);
        }
        if (opts.onRender) opts.onRender(fake);
      },
    };
    track(v);
    const touch = () => { a.lastInput = performance.now(); a.sleepy = false; };
    return {
      get character() { return a.kind; },
      setCharacter(k) { const mood = a.mood; a = new Actor(k, "idle"); a.petMode = true; a.mood = mood; },
      setMood(m) {
        if (m === "sleep") { a.mood = "idle"; a.sleepy = true; a.lastInput = 0; return; }
        a.mood = ["think", "listen", "talk", "sad", "happy", "shy", "watch"].includes(m) ? m : "idle"; touch();
        if (a.mood === "think") a.pose = "think"; else if (a.pose === "think") a.pose = "idle";
      },
      react(name = "hover") {
        const map = { hover: GREET[a.kind], wave: GREET[a.kind] };
        a.play(map[name] || name, name !== "hover"); touch();
      },
      lookAt(x, y) { if (x === null || x === undefined) { a.target = null; return; } a.target = [clamp(x, -1, 1), clamp(-y, -1, 1)]; touch(); },
      lean(v2, dir) { a.leanV = clamp(v2, 0, 1) * 2 * (dir < 0 ? -1 : 1); },
      level(v2) { a.level = clamp(v2, 0, 1); },
      poke() { touch(); },
      point(dir) { a.pointDir = dir < 0 ? -1 : dir > 0 ? 1 : 0; touch(); },
      walk(on) { a.walking = !!on; touch(); },
      dispose() { alive = false; },
    };
  }

  /* ═══ agent logos: 12 pixel designs × the 10 colours ════════════════ */
  // 12×12 grids · o outline · b body · l light · d dark · w white · k ink · p pink · a accent(cyan) · y yellow
  const LOGOS = [
    ["....aa......", "....kk......", "..oooooooo..", ".obbbbbbbbo.", ".obkkkkkkbo.", ".obkakkakbo.", ".obkkkkkkbo.", ".obbbbbbbbo.", "..obbbbbbo..", "..oddddddo..", "...oo..oo...", "............"],   // bot
    [".o........o.", ".oo......oo.", ".obo....obo.", ".obbooooobo.", ".obbbbbbbbo.", ".obwkbbwkbo.", ".obkkbbkkbo.", ".obbpkkpbbo.", "..obbbbbbo..", "...oddddo...", "....oooo....", "............"],   // cat
    ["............", "...oooooo...", "..obbbbbbo..", ".obbbbbbbbo.", ".obwkbbwkbo.", ".obkkbbkkbo.", ".obbbbbbbbo.", ".obbbookbbo.", ".obbbbbbbbo.", ".obobbobbo..", ".o.o.oo.o.o.", "............"],   // ghost
    ["............", "............", "....oooo....", "...obllbo...", "..obllbbbo..", ".obbbbbbbbo.", ".obkbbbbkbo.", ".obbbkkbbbo.", ".obbbbbbbbo.", "..oddddddo..", "...oooooo...", "............"],   // slime
    ["..o......o..", "..oo....oo..", "..obooooobo.", ".obbbbbbbbo.", ".owwkbbwwko.", ".owkkbbwkko.", ".obbbyybbbo.", ".obllyyllbo.", ".obllllllbo.", "..obllllbo..", "...oyooyo...", "............"],   // owl
    ["..ooo..ooo..", ".owwko.owwko", ".owkko.owkko", ".obbbbbbbbbo", "obbbbbbbbbbo", "obkbbbbbbkbo", "obbkkkkkkbbo", ".obbbbbbbbo.", "..obbbbbbo..", ".obo.oo.obo.", ".oo......oo.", "............"],   // frog
    [".oo......oo.", "obbo....obbo", "obloooooolbo", ".obbbbbbbbo.", ".obkbbbbkbo.", ".obbbbbbbbo.", ".obbllllbbo.", ".obllkkllbo.", "..obllllbo..", "..obbbbbbo..", "...oooooo...", "............"],   // bear
    [".....oo.....", "....obbo....", "....obbo....", "oooobbbboooo", "obbbbbbbbbbo", ".obbkbbkbbo.", "..obbbbbbo..", "..obbppbbo..", ".obbboobbbo.", ".obbo..obbo.", ".ooo....ooo.", "............"],   // star buddy
    [".....oo.....", "....obbo....", "...obwwbo...", "...obwabo...", "...obwwbo...", "...obbbbo...", "..obbbbbbo..", "..obdbbdbo..", ".obdo..odbo.", ".oo.oyyo.oo.", "....oyyo....", ".....oo....."],   // rocket
    ["............", ".ooo...ooo..", "obblo.obbbo.", "oblbbobbbbo.", "obbbbbbbbbo.", "obbbbbbbbbo.", ".obbbbbbbo..", "..obbbbbo...", "...obbbo....", "....obo.....", ".....o......", "............"],   // heart
    [".....a......", ".....o......", "...oooooo...", "..obbbbbbo..", ".obkkkkkkbo.", ".obkabbakbo.", ".obkkaakkbo.", ".obbbbbbbbo.", ".obpbbbbpbo.", "..obbbbbbo..", "...oo..oo...", "............"],   // little Echo
    ["...oooooo...", "..okbbbbko..", ".okbbbbbbko.", "okkbbbbbbkko", "okabkbbkbako", "okkbbbbbbkko", ".obbbkkbbbo.", ".obbbppbbbo.", ".obbbbbbbbo.", "..obbbbbbo..", "...oo..oo...", "............"],   // little Tempo
  ];
  function installAvatars() {
    const AV = window.AgentAvatars;
    if (!AV || AV.__px) return;
    AV.__px = true;
    const orig = AV.svg;
    function sprite(v, c) {
      const sh = AV.shade || ((h) => h);
      const P = { o: sh(c, -0.62), b: c, l: sh(c, 0.38), d: sh(c, -0.22), w: "#ffffff", k: "#17171c", p: "#ff9ec7", a: "#7ff0ff", y: "#ffd166" };
      const g = LOGOS[v % LOGOS.length];
      let rects = "";
      g.forEach((row, y) => {
        let x = 0;
        while (x < row.length) {
          const ch = row[x];
          if (ch === ".") { x++; continue; }
          let n = 1; while (row[x + n] === ch) n++;
          rects += `<rect x="${x}" y="${y}" width="${n}" height="1" fill="${P[ch]}"/>`;
          x += n;
        }
      });
      return `<rect width="64" height="64" fill="${sh(c, 0.84)}"/><g transform="translate(8 9) scale(4)" shape-rendering="crispEdges">${rects}</g>`;
    }
    AV.svg = function (av, size = 40, extra = "") {
      if (!av || av.image || av.style !== "sprite") return orig.call(AV, av, size, extra);
      const c = AV.COLORS[(av.color ?? 5) % AV.COLORS.length];
      const id = "px" + Math.random().toString(36).slice(2, 8);
      return `<svg class="ag-av ${extra}" viewBox="0 0 64 64" width="${size}" height="${size}" aria-hidden="true" style="flex:none"><defs><clipPath id="k${id}"><circle cx="32" cy="32" r="32"/></clipPath></defs><g clip-path="url(#k${id})">${sprite(av.variant ?? 0, c)}</g></svg>`;
    };
    if (ON && !AV.STYLES.some((s) => s.id === "sprite")) AV.STYLES.push({ id: "sprite", name: "Pixel" });
  }

  /* ═══ boot ═══════════════════════════════════════════════════════════ */
  window.PixelCrew = { on: ON, render, walkers, mountCoder, createStage, createPet, CHARACTERS, Actor, installAvatars };
  installAvatars();
  const ready = (f) => (document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", f) : f());
  ready(() => installAvatars());
  if (!ON) return;

  const style = document.createElement("style"); style.id = "px-crew-css"; style.textContent = CSS;
  (document.head || document.documentElement).appendChild(style);

  function takeOver() {
    const crew = window.CantoCrew || (window.CantoCrew = {});
    crew.render = render;
    crew.renderAll = (root = document) => root.querySelectorAll("[data-mascot]").forEach(render);
  }
  takeOver();
  ready(() => {
    takeOver();
    window.CantoCrew.renderAll();
    // website: the crew strolls along the top of the video player
    const frame = document.querySelector(".aud-frame");
    if (frame && !frame.querySelector(".px-lane")) walkers(frame);
  });
})();
