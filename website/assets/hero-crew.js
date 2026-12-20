/* ═══════════════════════════════════════════════════════════════════════
   hero-crew — homepage only (needs crew-fx.js + pixel-crew.js)

   "The crew drops in": Echo falls onto the headline, bounces off and lands
   on its right; Tempo then Pixel crash down on its left, lie dazed, get up
   rubbing their heads, suddenly notice you and freeze, turn to stare at the
   headline, then wave at you and stay by it, happy, while the page is open.

   Plays on each visit once the headline has flowed in (and the early-beta
   popup is closed). With reduced motion, or when the page opens scrolled
   away from the top, the crew simply stands by the headline.
   (The old "agents build the page" act was removed on 2026-12-19.)
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const FX = window.CrewFX, html = document.documentElement;
  const hero = document.querySelector(".hero"), h1 = hero && hero.querySelector("h1");
  if (!FX || !window.PixelCrew || !hero || !h1) return;
  const { Sprite, geo, px, clamp, lerp, seg, eOut, eIO } = FX;
  const REDUCED = FX.REDUCED;
  const eBack = (t, c = 1.7) => 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2);
  const frame = hero.querySelector(".aud-frame"); if (frame) frame.classList.add("cw-crew-home");

  /* ─── shared tiny scheduler (skippable) ─── */
  let skipping = false;
  const raf = () => new Promise((r) => requestAnimationFrame(r));
  const wait = (ms) => new Promise((r) => { if (skipping) return r(); const t0 = performance.now(); (function f() { if (skipping || performance.now() - t0 >= ms) r(); else requestAnimationFrame(f); })(); });
  function tween(ms, fn, ease = eIO) {
    return new Promise((res) => {
      const t0 = performance.now();
      (function f() {
        const k = skipping ? 1 : clamp((performance.now() - t0) / ms, 0, 1);
        fn(ease(k), k); if (k >= 1) res(); else requestAnimationFrame(f);
      })();
    });
  }

  const lineRects = (el) => { const r = document.createRange(); r.selectNodeContents(el); return [...r.getClientRects()].filter((q) => q.width > 4); };

  /* ═══ ACT 2: the crew drops in ══════════════════════════════════════ */
  const CREW = ["echo", "tempo", "pixel"];
  function measure() {
    const hr = hero.getBoundingClientRect(), fs = parseFloat(getComputedStyle(h1).fontSize);
    const lines = lineRects(h1);
    const first = lines[0], last = lines[lines.length - 1];
    const left = Math.min(...lines.map((q) => q.left)) - hr.left, right = Math.max(...lines.map((q) => q.right)) - hr.left;
    const base = last.bottom - hr.top - fs * 0.2;          // baseline of the last line
    const capTop = first.bottom - hr.top - fs * 0.2 - fs * 0.71;
    const wrapL = (hero.querySelector(".wrap") || hero).getBoundingClientRect().left - hr.left;
    let S = clamp(fs * 0.034, 1.2, 2.8);
    const gapL = left - 8, gapR = hr.width - right - 8;
    const wide = gapL > 100 * S && gapR > 40 * S;
    if (!wide && gapL > 100 * 1.2 && gapR > 40 * 1.2) { S = Math.min(gapL / 100, gapR / 40); return finish(true); }
    if (!wide) S = clamp(fs * 0.024, 1, 1.6);
    return finish(wide);
    function finish(wide) {
    // the "l" of "employee" (Echo's landing spot) — fall back to 70% along the first line
    let lx = left + (right - left) * 0.7;
    try {
      const em = h1.querySelector(".serif"), tn = em && em.firstChild;
      if (tn && tn.nodeType === 3) { const i = tn.textContent.indexOf("l"); if (i >= 0) { const r = document.createRange(); r.setStart(tn, i); r.setEnd(tn, i + 1); const q = r.getBoundingClientRect(); lx = q.left + q.width / 2 - hr.left; } }
    } catch (_) { /* keep the fallback */ }
    return { hr, fs, S, wide, left, right, base, capTop, lx, heroTop: hr.top };
    }
  }
  function crewSpots(M) {
    const S = M.S;
    if (M.wide) return { echo: M.right + 26 * S, tempo: M.left - 20 * S, pixel: M.left - 66 * S, floor: M.base, echoLand: [M.lx, M.capTop] };
    // narrow screens: everybody ends up standing on top of the headline
    return { echo: M.right - 14 * S, tempo: M.left + 14 * S, pixel: M.left + 44 * S, floor: M.capTop, echoLand: [M.right - 40 * S, M.capTop] };
  }

  function makeCrew(M) {
    const layer = document.createElement("div"); layer.className = "hero-crew"; layer.setAttribute("aria-hidden", "true");
    hero.appendChild(layer);
    const crew = {};
    CREW.forEach((k) => {
      const sp = new Sprite(k, { l: 14, t: 18, r: 14, b: 4 });
      const el = document.createElement("div"); el.className = "hc";
      el.appendChild(sp.canvas); layer.appendChild(el);
      const fx = document.createElement("div"); fx.className = "hc-fx"; layer.appendChild(fx);
      const c = { k, sp, el, fx, x: 0, y: 0, rot: 0, sx: 1, sy: 1, S: M.S };
      el.addEventListener("mouseenter", () => { if (c.free) sp.a.play({ echo: "wave", pixel: "wave2", tempo: "wave3" }[k]); });
      el.addEventListener("click", () => { if (c.free) sp.a.play("happy", true); });
      size(c, M.S);
      crew[k] = c;
    });
    return { layer, crew };
  }
  function size(c, S) {
    c.S = S; const sp = c.sp;
    c.el.style.width = sp.w * S + "px"; c.el.style.height = sp.h * S + "px";
    c.foot = [(sp.pad.l + 20) * S, (sp.pad.t + 46) * S];
    c.el.style.transformOrigin = `${c.foot[0]}px ${c.foot[1]}px`;
  }
  function place(c) {
    // lying down: lift so the body rests on the floor instead of half through it
    const lift = 11 * c.S * Math.abs(Math.sin(c.rot * Math.PI / 180));
    c.el.style.transform = `translate(${(c.x - c.foot[0]).toFixed(1)}px, ${(c.y - c.foot[1] - lift).toFixed(1)}px) rotate(${c.rot.toFixed(1)}deg) scale(${c.sx.toFixed(3)}, ${c.sy.toFixed(3)})`;
  }
  function dust(layer, x, y, n = 6) {
    for (let i = 0; i < n; i++) {
      const d = document.createElement("i"); d.className = "hc-dust";
      const dir = i % 2 ? 1 : -1;
      d.style.cssText = `left:${x + dir * (6 + i * 3)}px;top:${y - 6}px;--x:${dir * (14 + i * 5)}px`;
      layer.appendChild(d); setTimeout(() => d.remove(), 650);
    }
  }

  // per-character sprite extras: dizzy stars, a bump on the head, a sweat drop
  function extras(c) {
    return (ctx, F, sp) => {
      const g = geo(c.k, F), cx = Math.round(g.cx);
      if (c.stars) {
        const t = sp.a.t;
        for (let i = 0; i < 3; i++) {
          const a = t * 5 + i * 2.1, sx = cx + Math.cos(a) * 10, sy = g.y0 - (c.k === "echo" ? 10 : 6) + Math.sin(a) * 2.6;
          const [x, y] = sp.pt(F, sx, sy), col = i === 1 ? "#7ff0ff" : "#ffd166";
          px(ctx, x, y, 1, 1, col); px(ctx, x - 1, y, 1, 1, col); px(ctx, x + 1, y, 1, 1, col); px(ctx, x, y - 1, 1, 1, col); px(ctx, x, y + 1, 1, 1, col);
        }
      }
      if (c.bump) {
        const bx = c.k === "pixel" ? g.x0 + 5 : cx + 5, by = g.y0 - (c.k === "tempo" ? 3 : 1);
        const [x, y] = sp.pt(F, bx, by);
        px(ctx, x - 1, y - 1, 3, 2, "#ff8fa3"); px(ctx, x - 1, y - 2, 2, 1, "#ff8fa3"); px(ctx, x - 1, y - 2, 1, 1, "#ffd0da");
      }
      if (c.sweat) {
        const [x, y] = sp.pt(F, g.x1 + 1, g.y0 + 3);
        px(ctx, x, y, 1, 1, "#c8fbff"); px(ctx, x, y + 1, 2, 2, "#7ff0ff");
      }
    };
  }
  function flail(F, t, k) { // arms and legs going everywhere mid-fall
    const s = Math.sin(t * 22), s2 = Math.sin(t * 22 + 1.7);
    F.arms = [{ a1: 145 + s * 22, a2: 165 + s2 * 25 }, { a1: 145 - s2 * 22, a2: 165 - s * 25 }];
    F.legs = [[0, s > 0 ? 2 : 0], [0, s > 0 ? 0 : 2]];
    F.eyes = "wide"; F.mouth = k === "tempo" ? "open" : "open"; F.look = [0, -1]; F.notes = -1; F.bob = 0; F.shadow = 0;
  }

  function drop(M) {
    const { layer, crew } = makeCrew(M);
    const P = crewSpots(M), S = M.S, g = 2300 * clamp(S / 2, 0.7, 1.1);
    const yStart = -M.heroTop - 70 * S;      // just above the top of the window
    const E = crew.echo, T = crew.tempo, Pp = crew.pixel;
    [E, T, Pp].forEach((c) => { c.sp.fx = extras(c); c.el.style.visibility = "hidden"; });

    // ── timings (seconds) ──
    const fallT = (from, to) => Math.sqrt(2 * Math.max(10, to - from) / g);
    const e1 = fallT(yStart, P.echoLand[1]);           // Echo hits the headline
    const e2 = e1 + 0.09;                              // leaves it again
    const eFly = 0.8, e3 = e2 + eFly;                  // lands on the right
    const t0 = e3 + 0.35, t1 = t0 + fallT(yStart, P.floor);   // Tempo falls…
    const p0 = t0 + 0.42, p1 = p0 + fallT(yStart, P.floor);   // …then Pixel
    const tw = p1 + 1.35, pw = p1 + 1.6;               // they come round
    const shock = pw + 1.35 + 2.1;                     // notice you
    const look = shock + 1.25;                         // stare at the headline
    const wave = look + 1.55;                          // wave
    const end = wave + 2.6;
    const vy0 = (P.floor - P.echoLand[1] - 0.5 * g * eFly * eFly) / eFly;

    let freezeArms = {}, t = 0, last = 0;
    const said = {};
    function fx(c, text, on) { c.fx.textContent = text; c.fx.classList.toggle("on", on); }
    function once(key, f) { if (!said[key]) { said[key] = 1; f(); } }

    // ── per-character choreography; each returns the frame override ──
    function upright(c, F, at) { // getting up from lying on the floor, rubbing the head
      const p = t - at;
      if (p < 0) { F.eyes = "x"; F.mouth = "o"; F.arms = [{ a1: 70, a2: 90 }, { a1: 30, a2: 20 }]; F.legs = [[0, 1], [0, 0]]; c.stars = true; return; }
      c.stars = p < 0.5;
      if (p < 0.35) { c.rot = -90; F.eyes = "closed"; F.mouth = "frown"; F.sq = p % 0.2 < 0.1 ? 1 : 0; F.arms = [{ a1: 40, a2: 30 }, { a1: 40, a2: 30 }]; return; }
      if (p < 0.6) { c.rot = lerp(-90, -55, eOut(seg(p, 0.35, 0.6))); F.eyes = "closed"; F.mouth = "frown"; F.arms = [{ a1: 10, a2: -10 }, { a1: 10, a2: -10 }]; return; }
      if (p < 0.85) { c.rot = -55 + Math.sin(p * 60) * 1.5; F.eyes = "closed"; F.mouth = "frown"; F.arms = [{ a1: 5, a2: -15 }, { a1: 5, a2: -15 }]; return; }
      if (p < 1.4) { const k = seg(p, 0.85, 1.4); c.rot = lerp(-55, 0, eBack(k, 1.2)); F.eyes = "closed"; F.mouth = "frown"; F.bob = 1; return; }
      c.rot = 0; c.bump = true;
      // rubbing / patting the sore head
      const q = p - 1.4, gg = geo(c.k, F);
      F.eyes = q % 1.6 < 1.25 ? "closed" : "sad"; F.mouth = "frown"; F.lean = Math.sin(q * 3) > 0.6 ? -1 : 0;
      if (c.k === "tempo") {
        F.arms[1] = { hand: [gg.cx + 4 + Math.round(Math.sin(q * 13) * 2.4), gg.y0 - 1], bend: 2 };     // rubbing the top of the head
        F.arms[0] = { a1: 24, a2: 14 };
      } else {
        F.arms[0] = { hand: [gg.x0 + 5, gg.y0 - (Math.sin(q * 11) > 0 ? 1 : -1)], bend: 2 };      // patting the bump
        F.arms[1] = { hand: [gg.x1 + 1, gg.y0 + 7], bend: -1 };                                     // the other hand on the back of the head
      }
    }
    function freeze(c, F) { // spotted you: wide eyes, no breathing, arms stuck where they were
      if (!freezeArms[c.k]) freezeArms[c.k] = JSON.parse(JSON.stringify(c.sp.F ? c.sp.F.arms : F.arms));
      F.arms = JSON.parse(JSON.stringify(freezeArms[c.k]));
      const p = t - shock;
      F.eyes = "wide"; F.mouth = "o"; F.look = [0, 0]; F.bob = 0; F.lean = 0; F.notes = -1; F.flip = false;
      F.air = p < 0.14 ? Math.sin(seg(p, 0, 0.14) * Math.PI) * 2 : 0;
      c.sweat = p > 0.4; c.stars = false;
    }
    function stare(c, F, dirRight) { // turn to the headline, still shocked
      const p = t - look;
      F.eyes = "wide"; F.mouth = "o"; F.bob = 0; F.notes = -1; c.sweat = false;
      if (p < 0.16) { F.flip = false; F.look = [dirRight ? 1 : -1, -0.2]; }        // eyes first…
      else { F.flip = !dirRight; F.look = [1, -0.5]; F.lean = p > 0.3 ? 1 : 0; }   // …then the body
      F.arms = [{ a1: 35, a2: 55 }, { a1: 35, a2: 55 }];
      if (p > 0.7) { F.eyes = Math.floor(p * 10) === 9 ? "closed" : "wide"; }
    }

    E.sp.ov = (F) => {
      F.notes = -1;
      if (t < e1) { flail(F, t, "echo"); return; }
      if (t < e2) { F.eyes = "x"; F.mouth = "o"; F.sq = 2; F.arms = [{ a1: 90, a2: 120 }, { a1: 90, a2: 120 }]; return; }
      if (t < e3) { F.eyes = "wide"; F.mouth = "open"; F.arms = [{ a1: 120, a2: 150 }, { a1: 120, a2: 150 }]; F.legs = [[0, 2], [0, 2]]; F.bob = 0; F.shadow = 0; return; }
      const p = t - e3;
      if (p < 0.16) { F.sq = 2; F.bob = 2; F.eyes = "x"; F.mouth = "o"; F.arms = [{ a1: 70, a2: 100 }, { a1: 70, a2: 100 }]; return; }
      if (p < 0.85) { F.eyes = "x"; F.mouth = "flat"; F.lean = Math.round(Math.sin(p * 18) * 2 * (1 - seg(p, 0.16, 0.85))); F.arms = [{ a1: 55 + Math.sin(p * 18) * 20, a2: 60 }, { a1: 55 - Math.sin(p * 18) * 20, a2: 60 }]; return; }
      if (p < 1.3) { F.look = [Math.sin(p * 40) > 0 ? 1 : -1, 0]; F.eyes = "closed"; F.mouth = "flat"; return; }   // shakes it off
      if (t < shock) {
        F.flip = true; F.look = [1, 0.3];                                           // watches the other two
        if ((t > t1 && t < t1 + 0.3) || (t > p1 && t < p1 + 0.3)) { F.eyes = "closed"; F.sq = 1; F.mouth = "frown"; }
        else if (t > p1) { F.eyes = "sad"; F.mouth = "flat"; }
        else { F.eyes = "wide"; F.mouth = "o"; }
        return;
      }
      if (t < look) return freeze(E, F);
      if (t < wave) return stare(E, F, false);
    };
    const fallerOv = (c, start, land, wake, dir) => (F) => {
      F.notes = -1;
      if (t < land) { flail(F, t, c.k); return; }
      const p = t - land;
      if (p < 0.1) { F.sq = 2; F.bob = 2; F.eyes = "x"; F.mouth = "o"; F.arms = [{ a1: 80, a2: 110 }, { a1: 80, a2: 110 }]; return; }
      if (t < shock) return upright(c, F, wake);
      if (t < look) return freeze(c, F);
      if (t < wave) return stare(c, F, dir);
    };
    T.sp.ov = fallerOv(T, t0, t1, tw, true);
    Pp.sp.ov = fallerOv(Pp, p0, p1, pw, true);

    // ── positions (CSS, every frame) ──
    function pos() {
      // Echo
      if (t < e1) { E.x = P.echoLand[0]; E.y = yStart + 0.5 * g * t * t; E.rot = Math.sin(t * 9) * 8; E.sx = 0.94; E.sy = 1.08; }
      else if (t < e2) { E.x = P.echoLand[0]; E.y = P.echoLand[1]; E.rot = 0; E.sx = 1.22; E.sy = 0.76; once("e1", () => dust(layer, E.x, E.y, 4)); }
      else if (t < e3) { const s = t - e2; E.x = lerp(P.echoLand[0], P.echo, s / eFly); E.y = P.echoLand[1] + vy0 * s + 0.5 * g * s * s; E.rot = 360 * eIO(s / eFly); E.sx = 0.92; E.sy = 1.1; }
      else { const p = t - e3; E.x = P.echo; E.y = P.floor; E.rot = 0; const k = Math.exp(-p * 9) * Math.cos(p * 30); E.sx = 1 + 0.22 * k; E.sy = 1 - 0.24 * k; once("e3", () => dust(layer, E.x, E.y, 6)); }
      // Tempo & Pixel
      for (const [c, start, land, wake, x] of [[T, t0, t1, tw, P.tempo], [Pp, p0, p1, pw, P.pixel]]) {
        c.x = x;
        if (t < start) { c.y = yStart - 400; continue; }
        if (t < land) { const s = t - start; c.y = yStart + 0.5 * g * s * s; c.rot = Math.sin(s * 11 + (c.k === "pixel" ? 2 : 0)) * 14; c.sx = 0.94; c.sy = 1.08; continue; }
        const p = t - land;
        if (p < 0.1) { c.y = P.floor; c.rot = 0; c.sx = 1.28; c.sy = 0.7; once(c.k + "l", () => dust(layer, c.x, c.y, 8)); continue; }
        c.y = P.floor; c.sx = 1; c.sy = 1;
        if (t < wake) {
          // topple over backwards, bounce once on the floor
          const q = p - 0.1;
          if (q < 0.32) { const k = seg(q, 0, 0.32); c.rot = -90 * k * k; }
          else if (q < 0.62) { const k = seg(q, 0.32, 0.62); c.rot = -90 + Math.sin(k * Math.PI) * 14 * (1 - k * 0.3); once(c.k + "t", () => dust(layer, c.x - 26 * S, c.y, 6)); }
          else c.rot = -90;
        }
        // upright() handles the rotation from wake onwards
      }
      if (t > shock && t < look) { [E, T, Pp].forEach((c) => fx(c, "!", true)); }
      else if (t >= look && t < wave) { [E, T, Pp].forEach((c) => fx(c, "!?", t - look > 0.3)); }
      else [E, T, Pp].forEach((c) => fx(c, "", false));
      [E, T, Pp].forEach((c) => {
        if (c.y > -9000) c.el.style.visibility = "visible";
        place(c);
        c.fx.style.transform = `translate(${Math.round(c.x + 6 * c.S)}px, ${Math.round(c.y - (c.k === "echo" ? 44 : 38) * c.S - 22)}px)`;
      });
    }

    return new Promise((done) => {
      function frameLoop(now) {
        const dt = Math.min(0.05, (now - (last || now)) / 1000); last = now; t += dt;
        pos();
        [E, T, Pp].forEach((c) => c.sp.step(dt, 20));
        if (t >= wave && !said.wave) {
          said.wave = 1;
          [E, T, Pp].forEach((c, i) => { c.sp.ov = null; c.bump = false; c.sweat = false; c.stars = false; c.sp.a.facing = 1; setTimeout(() => c.sp.a.play({ echo: "wave", pixel: "wave2", tempo: "wave3" }[c.k], true), 120 + i * 260); });
        }
        if (t >= end) { settle(crew); done(crew); return; }
        requestAnimationFrame(frameLoop);
      }
      requestAnimationFrame(frameLoop);
    });
  }

  // after the show (or straight away when it has already played): idle by the headline
  function settle(crew) {
    const M = measure(), P = crewSpots(M);
    const list = Object.values(crew);
    function layout() {
      const m = measure(), p = crewSpots(m);
      list.forEach((c) => { size(c, m.S); c.x = p[c.k]; c.y = p.floor; c.rot = 0; c.sx = c.sy = 1; place(c); c.fx.classList.remove("on"); });
    }
    // they stay overjoyed for as long as the page is open: happy face, little bounces,
    // and a steady rhythm of jumps for joy and waves (each with its own timing)
    const JOY = {
      echo: ["happy", "wave", "hop", "wave", "happy", "hop", "wave"],
      pixel: ["hop", "wave2", "happy", "hop", "wave2", "jump"],
      tempo: ["wave3", "happy", "hop", "dance", "wave3", "happy"],
    };
    list.forEach((c, i) => {
      c.free = true; c.x = P[c.k]; c.y = P.floor; c.rot = 0; c.sx = c.sy = 1; c.el.style.visibility = "visible";
      c.sp.fx = null; c.sp.a.fidgets = false; c.joy = { i: i, next: c.sp.a.t + 0.4 + i * 0.35 };
      c.sp.ov = (F) => {
        const a = c.sp.a;
        if (a.act) return;                                   // the move sets its own face
        F.eyes = "happy"; F.mouth = "open";
        F.bob = Math.sin(a.t * 9 + i) > 0.3 ? 1 : 0;           // can't stand still
        F.arms = [{ a1: 40 + Math.sin(a.t * 9 + i) * 10, a2: 60 }, { a1: 40 - Math.sin(a.t * 9 + i) * 10, a2: 60 }];
      };
      place(c);
    });
    function joyTick(c) {
      const a = c.sp.a;
      if (a.act || a.t < c.joy.next) return;
      const seq = JOY[c.k]; const move = seq[c.joy.i++ % seq.length];
      a.facing = 1; a.play(move, true);
      c.joy.next = a.t + 0.15 + Math.random() * 0.35;        // short breath, then the next one
    }
    let last = 0, vis = true;
    if ("IntersectionObserver" in window) new IntersectionObserver((es) => { vis = es[0].isIntersecting; }).observe(h1);
    (function loop(now) {
      requestAnimationFrame(loop);
      now = now || performance.now();
      const dt = Math.min(0.05, (now - (last || now)) / 1000); last = now;
      if (vis && !REDUCED) list.forEach((c) => { joyTick(c); c.sp.step(dt, 14); });
    })();
    let rt; addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(layout, 120); });
    if (document.fonts) document.fonts.ready.then(layout);
  }

  function standOnly() {
    const M = measure(), { crew } = makeCrew(M);
    Object.values(crew).forEach((c) => c.sp.paint());
    settle(crew);
  }

  /* ─── run ─── */
  function betaOpen() { const s = document.querySelector(".beta-scrim"); return s && s.isConnected && getComputedStyle(s).opacity > 0.05 && getComputedStyle(s).display !== "none"; }
  async function start() {
    if (REDUCED || scrollY > innerHeight * 0.5) { standOnly(); return; }
    if (document.fonts) await Promise.race([document.fonts.ready, wait(1500)]);
    // the early-beta popup comes first; drop in once it is closed
    let firstVisit = false;
    try { firstVisit = localStorage.getItem("cw-beta-notice-v1") !== "1"; } catch (_) { /* private mode */ }
    if (firstVisit) { const t0 = performance.now(); while (!betaOpen() && performance.now() - t0 < 2500) await raf(); }
    while (betaOpen()) await raf();
    // wait for the headline's scroll-flow entrance to settle, so they land on it, not beside it
    const t0 = performance.now();
    while (!h1.classList.contains("in") && performance.now() - t0 < 3000) await raf();
    await wait(1250);
    if (scrollY > innerHeight * 0.5) { standOnly(); return; }
    await drop(measure());
  }
  const go = () => setTimeout(start, 60);
  if (document.readyState === "complete") go(); else addEventListener("load", go, { once: true });
})();
