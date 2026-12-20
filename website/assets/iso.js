/* ═══════════════════════════════════════════════════════════════════════
   CantoWork website — isometric line figures.

   <div class="iso" data-iso="layers|stack|cubes|plates"></div>  → animated SVG
   <canvas class="dotcube"></canvas>                              → dot-matrix cube

   Drawn in true isometric projection with hairline strokes and faint
   shaded faces; colours come from CSS variables (iso.css) so they follow the
   light/dark theme. Motion is slow and small, and pauses off-screen and
   under prefers-reduced-motion.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var C30 = 0.8660254;
  var uid = 0;

  function proj(cx, cy) {
    return function (x, y, z) { return [cx + (x - y) * C30, cy + (x + y) * 0.5 - (z || 0)]; };
  }
  function pts(list) { return list.map(function (p) { return p[0].toFixed(1) + "," + p[1].toFixed(1); }).join(" "); }
  function poly(list, cls) { return '<polygon class="' + cls + '" points="' + pts(list) + '"/>'; }
  /* a solid box: the three faces the viewer sees, back faces skipped */
  function box(P, x, y, z, w, d, h, extra) {
    var top = [P(x, y, z + h), P(x + w, y, z + h), P(x + w, y + d, z + h), P(x, y + d, z + h)];
    var right = [P(x + w, y, z), P(x + w, y + d, z), P(x + w, y + d, z + h), P(x + w, y, z + h)];
    var left = [P(x, y + d, z), P(x + w, y + d, z), P(x + w, y + d, z + h), P(x, y + d, z + h)];
    return poly(left, "f-l") + poly(right, "f-r") + poly(top, "f-t") + (extra || "");
  }
  function rhomb(P, x, y, z, w, d, cls) {
    return poly([P(x, y, z), P(x + w, y, z), P(x + w, y + d, z), P(x, y + d, z)], cls);
  }
  function dotsOnTop(P, x, y, z, w, d, n, r) {
    var s = "";
    for (var i = 0; i < n; i++) for (var j = 0; j < n; j++) {
      var p = P(x + w * (i + 1) / (n + 1), y + d * (j + 1) / (n + 1), z);
      s += '<circle class="dot" cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="' + r + '"/>';
    }
    return s;
  }
  function line(a, b, cls) { return '<line class="' + cls + '" x1="' + a[0].toFixed(1) + '" y1="' + a[1].toFixed(1) + '" x2="' + b[0].toFixed(1) + '" y2="' + b[1].toFixed(1) + '"/>'; }

  var FIGS = {
    /* stacked planes on a glowing axis, a pulse rising through them */
    layers: function (el) {
      var W = 360, Hh = 400, P = proj(180, 300), L = 150, gap = 62, n = 4, id = "g" + (++uid);
      var labels = (el.dataset.isoLabels || "").split("|").filter(Boolean);
      var s = '<defs><linearGradient id="' + id + 'ax" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--iso-a1)" stop-opacity=".9"/><stop offset="1" stop-color="var(--iso-a2)"/></linearGradient>' +
        '<radialGradient id="' + id + 'gl"><stop offset="0" stop-color="var(--iso-a2)" stop-opacity=".9"/><stop offset=".35" stop-color="var(--iso-a2)" stop-opacity=".35"/><stop offset="1" stop-color="var(--iso-a2)" stop-opacity="0"/></radialGradient></defs>';
      var h = L / 2;
      // dotted uprights at the side corners
      s += line(P(-h, h, 0), P(-h, h, gap * (n - 1)), "dash") + line(P(h, -h, 0), P(h, -h, gap * (n - 1)), "dash");
      // central axis, extending below the lowest plane
      var axTop = P(0, 0, gap * (n - 1)), axBot = P(0, 0, -64);
      s += '<line class="axis" x1="' + axTop[0] + '" y1="' + axTop[1] + '" x2="' + axBot[0] + '" y2="' + axBot[1] + '" stroke="url(#' + id + 'ax)"/>';
      for (var i = 0; i < n; i++) {
        var z = gap * i, delay = (-i * 0.6).toFixed(2);
        var g = '<g class="float" style="animation-delay:' + delay + 's;--amp:' + (i === n - 1 ? -7 : -3 - i) + 'px">';
        g += rhomb(P, -h, -h, z, L, L, i === 0 ? "plane base" : "plane l" + i);
        g += rhomb(P, -18, -18, z, 36, 36, "inner");
        var cl = P(-h, h, z), cr = P(h, -h, z);
        g += '<circle class="node" cx="' + cl[0] + '" cy="' + cl[1] + '" r="2.6"/><circle class="node" cx="' + cr[0] + '" cy="' + cr[1] + '" r="2.6"/>';
        if (labels[n - 1 - i]) g += '<text class="lab" x="' + (cl[0] - 12) + '" y="' + (cl[1] + 4) + '" text-anchor="end">' + labels[n - 1 - i] + "</text>";
        s += g + "</g>";
      }
      // glow at the foot of the axis + a pulse climbing it
      s += '<circle cx="' + axBot[0] + '" cy="' + (axBot[1] - 20) + '" r="22" fill="url(#' + id + 'gl)"/>';
      s += '<circle class="core" cx="' + axBot[0] + '" cy="' + (axBot[1] - 20) + '" r="4.5"/>';
      s += '<circle class="pulse" cx="' + axBot[0] + '" r="3.2"><animate attributeName="cy" values="' + (axBot[1] - 20) + ";" + axTop[1] + '" dur="3.2s" repeatCount="indefinite" calcMode="spline" keySplines=".45 0 .25 1"/>' +
        '<animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.1;.85;1" dur="3.2s" repeatCount="indefinite"/></circle>';
      return { vb: "0 0 " + W + " " + Hh, svg: s };
    },

    /* a stack of slabs; the top one lifts off and settles */
    stack: function () {
      var P = proj(180, 214), S = 150, t = 13, s = "";
      for (var i = 0; i < 5; i++) {
        s += '<g class="float" style="animation-delay:' + (-i * 0.35) + 's;--amp:' + (-1 - i * 0.6).toFixed(1) + 'px">' + box(P, -S / 2, -S / 2, i * (t + 5), S, S, t) + "</g>";
      }
      var zt = 5 * (t + 5) + 26;
      s += line(P(-S / 2, S / 2, 4 * (t + 5) + t), P(-S / 2, S / 2, zt), "dash") + line(P(S / 2, -S / 2, 4 * (t + 5) + t), P(S / 2, -S / 2, zt), "dash");
      s += '<g class="float lift" style="--amp:-12px">' + box(P, -S / 2, -S / 2, zt, S, S, t + 2, dotsOnTop(P, -S / 2, -S / 2, zt + t + 2, S, S, 3, 3.2)) + "</g>";
      return { vb: "0 0 360 300", svg: s };
    },

    /* a cluster of cubes; each takes a turn lifting, like agents picking up jobs */
    cubes: function () {
      var P = proj(180, 150), c = 68, s = "";
      var list = [
        { x: -74, y: -74, h: 76 }, { x: 6, y: -74, h: 58 }, { x: -74, y: 6, h: 58 }, { x: 6, y: 6, h: 70 },
      ];
      list.forEach(function (b, i) {
        var top = dotsOnTop(P, b.x, b.y, b.h, c, c, 2, 2.4);
        s += '<g class="float hop" style="animation-delay:' + (i * 1.1) + 's">' + box(P, b.x, b.y, 0, c, c, b.h, top) + "</g>";
      });
      // faint floor
      s = rhomb(P, -98, -98, 0, 196, 196, "floor") + s;
      return { vb: "0 0 360 300", svg: s };
    },

    /* a fan of plates; a slow wave runs through them */
    plates: function () {
      var P = proj(196, 222), n = 12, s = "";
      for (var i = 0; i < n; i++) {
        var x = -96 + i * 15, h = 150 - i * 11;
        s += '<g class="float wave" style="animation-delay:' + (i * 0.11).toFixed(2) + 's">' + box(P, x, -44, 0, 4, 88, h) + "</g>";
      }
      return { vb: "0 0 380 300", svg: s };
    },
  };

  /* ── draw + pause off-screen ── */
  var io = "IntersectionObserver" in window ? new IntersectionObserver(function (es) {
    es.forEach(function (e) {
      var svg = e.target.querySelector("svg");
      e.target.classList.toggle("iso-run", e.isIntersecting && !reduce);
      if (svg && svg.pauseAnimations) { if (e.isIntersecting && !reduce) svg.unpauseAnimations(); else svg.pauseAnimations(); }
    });
  }, { rootMargin: "80px" }) : null;

  function draw(root) {
    (root || document).querySelectorAll(".iso[data-iso]").forEach(function (el) {
      if (el.dataset.isoDone) return;
      var f = FIGS[el.dataset.iso];
      if (!f) return;
      var out = f(el);
      el.innerHTML = '<svg viewBox="' + out.vb + '" preserveAspectRatio="xMidYMid meet" aria-hidden="true" focusable="false">' + out.svg + "</svg>";
      el.dataset.isoDone = "1";
      if (io) io.observe(el); else el.classList.add("iso-run");
      if (reduce) { var svg = el.querySelector("svg"); if (svg && svg.pauseAnimations) svg.pauseAnimations(); }
    });
  }

  /* ═══ dot-matrix cube (canvas) ═════════════════════════════════════════
     An isometric cube frame built from small glowing dots; a band of light
     sweeps along the edges and the dots twinkle. */
  function dotcube(cv) {
    var ctx = cv.getContext("2d");
    var dots = [], W = 0, Hh = 0, dpr = Math.min(window.devicePixelRatio || 1, 2), visible = false, raf = 0;
    function build() {
      var r = cv.getBoundingClientRect();
      W = r.width; Hh = r.height;
      cv.width = Math.round(W * dpr); cv.height = Math.round(Hh * dpr);
      dots = [];
      var S = Math.min(W * 0.7, Hh * 0.9) / 1.75;       // cube edge in px
      var P = proj(W * 0.5, Hh * 0.5 + S * 0.15);
      var a = S, t = Math.max(6, S * 0.07), step = Math.max(5, S * 0.05);
      // 12 edges of a cube from (0,0,0) to (a,a,a), centred
      var o = -a / 2;
      var V = function (i, j, k) { return [o + i * a, o + j * a, k * a - a * 0.35]; };
      var edges = [
        [V(0, 0, 0), V(1, 0, 0)], [V(1, 0, 0), V(1, 1, 0)], [V(1, 1, 0), V(0, 1, 0)], [V(0, 1, 0), V(0, 0, 0)],
        [V(0, 0, 1), V(1, 0, 1)], [V(1, 0, 1), V(1, 1, 1)], [V(1, 1, 1), V(0, 1, 1)], [V(0, 1, 1), V(0, 0, 1)],
        [V(0, 0, 0), V(0, 0, 1)], [V(1, 0, 0), V(1, 0, 1)], [V(1, 1, 0), V(1, 1, 1)], [V(0, 1, 0), V(0, 1, 1)],
      ];
      var seen = {};
      edges.forEach(function (e, ei) {
        var len = Math.hypot(e[1][0] - e[0][0], e[1][1] - e[0][1], e[1][2] - e[0][2]);
        for (var s = -t; s <= len + t; s += step) {
          var u = Math.max(0, Math.min(1, s / len));
          var cx = e[0][0] + (e[1][0] - e[0][0]) * u, cy = e[0][1] + (e[1][1] - e[0][1]) * u, cz = e[0][2] + (e[1][2] - e[0][2]) * u;
          // a square tube of dots around the edge
          var axis = e[1][0] !== e[0][0] ? 0 : e[1][1] !== e[0][1] ? 1 : 2;
          for (var dx = -t; dx <= t + 0.01; dx += step) for (var dz = -t; dz <= t + 0.01; dz += step) {
            var off = [0, 0, 0];
            off[(axis + 1) % 3] = dx; off[(axis + 2) % 3] = dz;
            var x = cx + off[0], y = cy + off[1], z = cz + off[2];
            var p = P(x, y, z);
            var key = Math.round(p[0] / step * 1.4) + ":" + Math.round(p[1] / step * 1.4);
            if (seen[key]) continue;
            seen[key] = 1;
            dots.push({ x: p[0], y: p[1], d: (x + y + z) / a, ph: Math.random() * 6.28, k: Math.random(), e: ei });
          }
        }
      });
      dots.sort(function (p, q) { return p.d - q.d; });
    }
    function frame(ts) {
      raf = 0;
      var t = (ts || 0) / 1000;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, Hh);
      var sweep = (t * 0.22) % 2.6 - 0.8;
      for (var i = 0; i < dots.length; i++) {
        var p = dots[i];
        var band = Math.max(0, 1 - Math.abs((p.d + 1.2) / 2.4 - sweep) * 3.2);
        var tw = 0.55 + 0.45 * Math.sin(t * 1.6 + p.ph);
        var b = 0.3 + 0.3 * tw * p.k + band * 0.9;
        var mix = Math.min(1, Math.max(0, (p.d + 1) / 2));
        var r = Math.round(107 + (34 - 107) * mix), g = Math.round(92 + (211 - 92) * mix), bl = Math.round(255 + (238 - 255) * mix);
        ctx.fillStyle = "rgba(" + r + "," + g + "," + bl + "," + Math.min(1, b).toFixed(3) + ")";
        var size = 1.3 + band * 1.4 + p.k * 0.6;
        ctx.beginPath(); ctx.arc(p.x, p.y, size, 0, 6.283); ctx.fill();
      }
      if (visible && !reduce) raf = requestAnimationFrame(frame);
    }
    build(); frame(0);
    if ("IntersectionObserver" in window) new IntersectionObserver(function (es) {
      visible = es[0].isIntersecting;
      if (visible && !raf && !reduce) raf = requestAnimationFrame(frame);
    }).observe(cv);
    var rt = 0;
    addEventListener("resize", function () { clearTimeout(rt); rt = setTimeout(function () { build(); frame(performance.now()); }, 150); });
  }

  window.CantoIso = { draw: draw };
  function init() {
    draw(document);
    document.querySelectorAll("canvas.dotcube").forEach(dotcube);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
