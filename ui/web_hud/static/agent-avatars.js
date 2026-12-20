/* ═══════════════════════════════════════════════════════════════════════
   CantoWork agent avatars — drawn as SVG, no image files.
   Every avatar is a circle, flat and quiet, so a list of them reads as one
   set. Four families × 12 designs × 10 colours:
     buddy  a soft character rising from the bottom of a tinted circle
     bot    a minimal robot head on a tinted circle
     mark   a white line mark on a solid colour (old "pixel" agents land here)
     orb    a smooth two-tone gradient, no glyph
   AgentAvatars.svg(avatar, size) → markup; avatar = {style, variant, color}
   or {image: dataURL} for an uploaded picture.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
(function () {
  const COLORS = ["#ff7a45", "#f5a524", "#1fb57a", "#4fb3a9", "#22b8d6", "#3d7cff", "#7a5cff", "#8b5cf6", "#e5487d", "#64748b"];
  const INK = "#17171c";
  let uid = 0;
  const shade = (hex, amt) => {
    const n = parseInt(hex.slice(1), 16);
    const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    const f = (c) => Math.max(0, Math.min(255, Math.round(amt > 0 ? c + (255 - c) * amt : c * (1 + amt))));
    return "#" + [f(r), f(g), f(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
  };

  /* ── buddies: a body that rises out of the bottom edge (clipped by the circle) ── */
  const BODIES = [
    "M11 72C11 36 20 23 32 23S53 36 53 72Z",                                                   // dome
    "M3 72C3 42 15 30 32 30S61 42 61 72Z",                                                     // wide
    "M18 72V33a14 14 0 0 1 28 0v39Z",                                                          // pill
    "M12 72V36c0-8 4-14 9-16 1-5 5-6 6-2 3-1 7-1 10 0 1-4 5-3 6 2 5 2 9 8 9 16v36Z",            // ears
    "M32 15c8 11 20 19 20 34 0 23-40 23-40 0 0-15 12-23 20-34Z",                                // drop
    "M8 72C6 45 18 27 36 27c14 0 22 12 20 45Z",                                                // lean
  ];
  // eyes sit on the body: [left x, right x, y]
  const EYE_POS = [[25, 39, 40], [24, 40, 44], [27, 37, 40], [25, 39, 37], [26, 38, 44], [28, 42, 42]];
  function eyes(kind, [lx, rx, y]) {
    const dot = (x) => `<circle cx="${x}" cy="${y}" r="2.6" fill="${INK}"/>`;
    switch (kind) {
      case 1: return [lx, rx].map((x) => `<path d="M${x - 3} ${y + 1}q3-4 6 0" stroke="${INK}" stroke-width="2.2" fill="none" stroke-linecap="round"/>`).join("");
      case 2: return [lx, rx].map((x) => `<ellipse cx="${x}" cy="${y}" rx="2" ry="3.2" fill="${INK}"/>`).join("");
      case 3: return `<circle cx="${(lx + rx) / 2}" cy="${y}" r="5" fill="#fff"/><circle cx="${(lx + rx) / 2 + 1}" cy="${y + 0.5}" r="2.6" fill="${INK}"/>`;
      case 4: return [lx, rx].map((x) => `<path d="M${x - 3} ${y}h6" stroke="${INK}" stroke-width="2.2" stroke-linecap="round"/>`).join("");
      case 5: return dot(lx) + dot(rx) + `<circle cx="${lx - 3}" cy="${y + 6}" r="2.4" fill="#fff" opacity=".35"/><circle cx="${rx + 3}" cy="${y + 6}" r="2.4" fill="#fff" opacity=".35"/>`;
      default: return dot(lx) + dot(rx);
    }
  }
  function buddy(v, c) {
    const shape = v % 6, kind = (v + Math.floor(v / 6) * 3) % 6;
    const mouth = v % 4 === 1 ? `<path d="M29 ${EYE_POS[shape][2] + 7}q3 2.4 6 0" stroke="${INK}" stroke-width="1.8" fill="none" stroke-linecap="round" opacity=".7"/>` : "";
    return `<rect width="64" height="64" fill="${shade(c, 0.82)}"/><path d="${BODIES[shape]}" fill="${c}"/>${eyes(kind, EYE_POS[shape])}${mouth}`;
  }

  /* ── bots ── */
  function bot(v, c) {
    const head = [
      `<rect x="15" y="22" width="34" height="28" rx="9"/>`, `<rect x="13" y="24" width="38" height="25" rx="12.5"/>`,
      `<rect x="17" y="20" width="30" height="31" rx="15"/>`,
    ][v % 3];
    const top = [22, 24, 20][v % 3];
    const glow = shade(c, 0.75);
    const face = [
      `<circle cx="26" cy="36" r="2.6" fill="${glow}"/><circle cx="38" cy="36" r="2.6" fill="${glow}"/>`,
      `<rect x="22" y="34.5" width="7" height="3" rx="1.5" fill="${glow}"/><rect x="35" y="34.5" width="7" height="3" rx="1.5" fill="${glow}"/>`,
      `<path d="M23 37q3-3.5 6 0M35 37q3-3.5 6 0" stroke="${glow}" stroke-width="2" fill="none" stroke-linecap="round"/>`,
      `<rect x="23" y="34.5" width="18" height="3" rx="1.5" fill="${glow}"/>`,
    ][Math.floor(v / 3) % 4];
    const antenna = v % 2 === 0
      ? `<path d="M32 ${top}v-6" stroke="${c}" stroke-width="2" stroke-linecap="round"/><circle cx="32" cy="${top - 7}" r="2.4" fill="${c}"/>`
      : `<rect x="9" y="32" width="4" height="9" rx="2" fill="${c}"/><rect x="51" y="32" width="4" height="9" rx="2" fill="${c}"/>`;
    return `<rect width="64" height="64" fill="${shade(c, 0.84)}"/><g transform="translate(32 36) scale(1.22) translate(-32 -36)">${antenna}<g fill="${c}">${head}</g>
      <rect x="20" y="30" width="24" height="12" rx="6" fill="${INK}" opacity=".9"/>${face}</g>`;
  }

  /* ── marks: simple white line marks ── */
  const MARKS = [
    "M32 20v24M20 32h24",                                   // plus
    "M20 36c4-8 8-8 12 0s8 8 12 0",                         // wave
    "M22 22h20v20H22Z",                                     // square
    "M32 20l13 22H19Z",                                     // triangle
    "M32 21a11 11 0 1 0 0 22 11 11 0 1 0 0-22Z",            // ring
    "M21 26l11 6-11 6M33 40h10",                            // prompt
    "M22 42V30M32 42V22M42 42V34",                          // bars
    "M21 32l7 7 15-15",                                     // check
    "M32 19l3.6 9.4L45 32l-9.4 3.6L32 45l-3.6-9.4L19 32l9.4-3.6Z", // spark
    "M21 41a11 11 0 0 1 22 0M27 41a5 5 0 0 1 10 0",          // arcs
    "M24 24h6v6h-6ZM34 24h6v6h-6ZM24 34h6v6h-6ZM34 34h6v6h-6Z", // grid
    "M22 24h20M22 32h14M22 40h18",                          // lines
  ];
  function mark(v, c, id) {
    const fill = v === 8;
    return `<defs><linearGradient id="g${id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${shade(c, 0.12)}"/><stop offset="1" stop-color="${shade(c, -0.14)}"/></linearGradient></defs>
      <rect width="64" height="64" fill="url(#g${id})"/>
      <path d="${MARKS[v]}" ${fill ? `fill="#fff"` : `fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"`}/>`;
  }

  /* ── orbs: a soft two-colour gradient ── */
  const SPOTS = [[0.25, 0.2], [0.75, 0.2], [0.5, 0.15], [0.2, 0.6], [0.8, 0.65], [0.3, 0.85], [0.7, 0.85], [0.5, 0.5], [0.15, 0.35], [0.85, 0.4], [0.4, 0.3], [0.6, 0.7]];
  function orb(v, c, id) {
    const [x, y] = SPOTS[v];
    const second = COLORS[(COLORS.indexOf(c) + 1 + (v % 3)) % COLORS.length];
    return `<defs><radialGradient id="g${id}" cx="${x}" cy="${y}" r="0.95"><stop offset="0" stop-color="${shade(second, 0.35)}"/><stop offset="0.55" stop-color="${c}"/><stop offset="1" stop-color="${shade(c, -0.25)}"/></radialGradient></defs>
      <rect width="64" height="64" fill="url(#g${id})"/>`;
  }

  const STYLES = [
    { id: "buddy", name: "Characters" }, { id: "bot", name: "Bots" }, { id: "mark", name: "Marks" }, { id: "orb", name: "Gradients" },
  ];

  function svg(av, size = 40, extra = "") {
    av = av || {};
    if (av.image) return `<img class="ag-av ${extra}" src="${av.image}" width="${size}" height="${size}" alt="" style="width:${size}px;height:${size}px;border-radius:50%;object-fit:cover;flex:none">`;
    const c = COLORS[(av.color ?? 5) % COLORS.length];
    const v = (av.variant ?? 0) % 12;
    const id = "av" + (++uid);
    const style = av.style === "pixel" ? "mark" : av.style;
    const body = style === "bot" ? bot(v, c) : style === "mark" ? mark(v, c, id) : style === "orb" ? orb(v, c, id) : buddy(v, c);
    return `<svg class="ag-av ${extra}" viewBox="0 0 64 64" width="${size}" height="${size}" aria-hidden="true" style="flex:none"><defs><clipPath id="k${id}"><circle cx="32" cy="32" r="32"/></clipPath></defs><g clip-path="url(#k${id})">${body.replace(/\s*\n\s*/g, " ")}</g></svg>`;
  }
  function dataUrl(av, size = 64) {
    if (av && av.image) return av.image;
    const s = svg(av, size).replace(/class="[^"]*"/, 'xmlns="http://www.w3.org/2000/svg"');
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(s);
  }
  window.AgentAvatars = { svg, dataUrl, STYLES, COLORS, shade };
})();
