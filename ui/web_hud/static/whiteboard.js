/* CantoWork pet whiteboard — draws a board spec stroke by stroke while narrating it.
   Layouts: flow · steps · cycle · tree · timeline · compare · 3d (three.js). */
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const API = `${location.protocol}//${location.host}`;
const $ = (s) => document.querySelector(s);
const NS = "http://www.w3.org/2000/svg";
const api = () => window.pywebview?.api;
const W = 1000, H = 620;

const HI = {
  replay: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  min: '<path d="M5 12h14"/>', close: '<path d="M18 6 6 18M6 6l12 12"/>',
};
for (const [id, k] of [["b-replay", "replay"], ["b-copy", "copy"], ["b-min", "min"], ["b-close", "close"]])
  $(`#${id}`).innerHTML = `<svg viewBox="0 0 24 24">${HI[k]}</svg>`;

/* our own small sketch icon set (24×24, stroked) */
const ICON = {
  laptop: "M4 6h16v10H4zM2 19h20", server: "M4 4h16v6H4zM4 14h16v6H4zM7.5 7h.01M7.5 17h.01",
  globe: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
  cloud: "M7 18h10a4 4 0 0 0 0-8a6 6 0 0 0-11.5 1.5A3.5 3.5 0 0 0 7 18z",
  database: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3zM5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3",
  user: "M12 12a4 4 0 1 0 0-8a4 4 0 1 0 0 8M4 21c0-4 4-6 8-6s8 2 8 6",
  users: "M9 11a3.5 3.5 0 1 0 0-7a3.5 3.5 0 1 0 0 7M2 20c0-3.5 3-5.5 7-5.5s7 2 7 5.5M16 4.5a3.5 3.5 0 0 1 0 7M18 14.8c2.4.6 4 2.4 4 5.2",
  phone: "M8 2h8v20H8zM11 18h2", mail: "M3 6h18v12H3zM3 6l9 7 9-7", lock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
  key: "M8 15a4 4 0 1 0 0-8a4 4 0 1 0 0 8M11 11h10M18 11v3M21 11v2",
  gear: "M12 15a3 3 0 1 0 0-6a3 3 0 1 0 0 6M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2",
  bulb: "M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0 0 12 3z",
  chart: "M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6", house: "M3 11l9-7 9 7M5 9.5V20h14V9.5M10 20v-6h4v6",
  building: "M5 21V4h10v17M15 9h4v12M8 8h2M8 12h2M8 16h2", car: "M3 16v-3l2-5h14l2 5v3zM6 16v2M18 16v2M7 12h.01M17 12h.01",
  rocket: "M12 2c4 3 5 8 3 13H9C7 10 8 5 12 2zM9 15l-3 3 1-5M15 15l3 3-1-5M12 8h.01",
  book: "M4 4h7a2 2 0 0 1 2 2v14a2 2 0 0 0-2-2H4zM20 4h-7a2 2 0 0 0-2 2v14a2 2 0 0 1 2-2h7z",
  camera: "M3 7h4l2-3h6l2 3h4v13H3zM12 17a4 4 0 1 0 0-8a4 4 0 1 0 0 8",
  heart: "M12 20s-8-5-8-11a4.5 4.5 0 0 1 8-2.8A4.5 4.5 0 0 1 20 9c0 6-8 11-8 11z",
  star: "M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z",
  clock: "M12 21a9 9 0 1 0 0-18a9 9 0 1 0 0 18M12 7v5l3 2", money: "M3 6h18v12H3zM12 15a3 3 0 1 0 0-6a3 3 0 1 0 0 6M6 9v.01M18 15v.01",
  cart: "M3 4h2l2.5 11h11l2-8H6.2M9 20h.01M17 20h.01", doc: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
  folder: "M3 6h6l2 2h10v11H3z", search: "M11 18a7 7 0 1 0 0-14a7 7 0 1 0 0 14M16 16l5 5",
  wifi: "M2 9a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 19.5h.01", bolt: "M13 2L4 14h7l-1 8 9-12h-7z",
  leaf: "M5 19c0-9 6-14 15-14 0 9-5 15-14 15M5 19l7-7",
  sun: "M12 17a5 5 0 1 0 0-10a5 5 0 1 0 0 10M12 1v2M12 21v2M1 12h2M21 12h2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4",
  water: "M12 3s6 7 6 11a6 6 0 0 1-12 0c0-4 6-11 6-11z", flag: "M5 21V4M5 4h11l-2 4 2 4H5",
  film: "M3 4h18v16H3zM7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4", mountain: "M2 20l7-12 4 6 3-4 6 10z",
  tent: "M3 20L12 4l9 16zM12 4v16M9 20l3-6 3 6",
  brain: "M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 3 3h1V4zM15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-3 3h-1V4z",
  atom: "M12 3c2 0 3 4 3 9s-1 9-3 9-3-4-3-9 1-9 3-9M4.2 7.5c1-1.7 5.1-.6 9.4 1.9s7.2 5.7 6.2 7.4-5.1.6-9.4-1.9S3.2 9.2 4.2 7.5M4.2 16.5c-1-1.7 1.9-4.9 6.2-7.4s8.4-3.6 9.4-1.9-1.9 4.9-6.2 7.4-8.4 3.6-9.4 1.9",
  code: "M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16", shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
  plane: "M2 13l20-7-7 20-3-9z", ship: "M3 17l2 4h14l2-4zM5 17V11h14v6M12 11V4M12 4l5 4h-5",
  music: "M9 18V5l11-2v13M6 21a3 3 0 1 0 0-6a3 3 0 1 0 0 6M17 19a3 3 0 1 0 0-6a3 3 0 1 0 0 6",
  chat: "M4 5h16v11H9l-5 4z", target: "M12 21a9 9 0 1 0 0-18a9 9 0 1 0 0 18M12 16a4 4 0 1 0 0-8a4 4 0 1 0 0 8M12 12h.01",
};
const TINTS = ["#eef0ff", "#eaf4ff", "#ecfbf5", "#fff4e8", "#fdeef6", "#f1f0ff", "#eefaf9", "#fff9e6"];

/* ── sketchy geometry ── */
let seed = 7;
const rnd = () => { seed = (seed * 9301 + 49297) % 233280; return seed / 233280 - 0.5; };
const wob = (k = 1.6) => rnd() * k;
function roughRect(x, y, w, h, r = 14) {
  const o = () => wob(1.8);
  return `M${x + r + o()} ${y + o()} L${x + w - r + o()} ${y + o()} Q${x + w} ${y} ${x + w + o()} ${y + r + o()} ` +
    `L${x + w + o()} ${y + h - r + o()} Q${x + w} ${y + h} ${x + w - r + o()} ${y + h + o()} ` +
    `L${x + r + o()} ${y + h + o()} Q${x} ${y + h} ${x + o()} ${y + h - r + o()} L${x + o()} ${y + r + o()} Q${x} ${y} ${x + r + 2 + o()} ${y - 1 + o()}`;
}
function roughLine(x1, y1, x2, y2, bow = 0.04) {
  const mx = (x1 + x2) / 2 + wob(4) + -(y2 - y1) * bow, my = (y1 + y2) / 2 + wob(4) + (x2 - x1) * bow;
  return `M${x1} ${y1} Q${mx} ${my} ${x2} ${y2}`;
}
function arrowHead(x, y, ang, s = 11) {
  return `M${x - s * Math.cos(ang - 0.45)} ${y - s * Math.sin(ang - 0.45)} L${x} ${y} L${x - s * Math.cos(ang + 0.45)} ${y - s * Math.sin(ang + 0.45)}`;
}
function curveArrow(x1, y1, x2, y2, bend = 0.18) {
  const dx = x2 - x1, dy = y2 - y1;
  const mx = (x1 + x2) / 2 - dy * bend, my = (y1 + y2) / 2 + dx * bend;
  const ang = Math.atan2(y2 - my, x2 - mx);
  return { d: `M${x1} ${y1} Q${mx} ${my} ${x2} ${y2}`, head: arrowHead(x2, y2, ang), mid: [(x1 + 2 * mx + x2) / 4, (y1 + 2 * my + y2) / 4] };
}
function roughEllipse(cx, cy, rx, ry) {
  let d = ""; const a0 = -2.3, n = 60;
  for (let i = 0; i <= n; i++) {
    const a = a0 + (i / n) * Math.PI * 2.12, k = 1 + Math.sin(a * 3) * 0.02 + i * 0.0006;
    d += `${i ? "L" : "M"}${(cx + Math.cos(a) * rx * k).toFixed(1)} ${(cy + Math.sin(a) * ry * k).toFixed(1)} `;
  }
  return d;
}
function wrap(text, max = 18) {
  const words = String(text || "").split(/\s+/); const lines = []; let cur = "";
  for (const w of words) { if ((cur + " " + w).trim().length > max && cur) { lines.push(cur); cur = w; } else cur = (cur + " " + w).trim(); }
  if (cur) lines.push(cur);
  return lines.slice(0, 3);
}

/* ── svg helpers ── */
const svg = $("#board");
function el(tag, attrs = {}, parent) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}
function group(id, kind) { const g = el("g", { class: "el", "data-id": id, "data-kind": kind }, layers.main); return g; }
function path(g, d, cls = "stroke", extra = {}) { return el("path", { d, class: cls, ...extra }, g); }
function text(g, x, y, str, cls, anchor = "start") {
  const t = el("text", { x, y, class: cls, "text-anchor": anchor }, g); t.textContent = str; return t;
}
function textLines(g, x, y, lines, cls, lh, anchor = "middle") { lines.forEach((ln, i) => text(g, x, y + i * lh, ln, cls, anchor)); }
function iconAt(g, name, cx, cy, size = 30) {
  const d = ICON[name]; if (!d) return;
  const k = size / 24;
  const gg = el("g", { transform: `translate(${cx - size / 2} ${cy - size / 2}) scale(${k})` }, g);
  el("path", { d, class: "stroke", style: `stroke-width:${2.1 / k}px` }, gg);
}
let layers = {};
function resetSvg() {
  svg.innerHTML = "";
  layers = { edges: el("g", {}, svg), main: el("g", {}, svg), focus: el("g", {}, svg), pen: el("g", {}, svg) };
  addPen();
}

/* ── node card used by flow / steps / cycle / tree ── */
function nodeCard(n, cx, cy, w, h, i, num = null) {
  const g = group(n.id, "node");
  {   // grow the card to fit its words (two-line titles with a subtitle overflowed)
    const icon = !!ICON[n.icon], tl = wrap(n.text, icon ? 13 : 17).length, sl = n.sub ? Math.min(2, wrap(n.sub, icon ? 22 : 26).length) : 0;
    h = Math.max(h, 30 + tl * 22 + sl * 17);
  }
  g.dataset.cx = cx; g.dataset.cy = cy; g.dataset.w = w; g.dataset.h = h;
  path(g, roughRect(cx - w / 2, cy - h / 2, w, h, 16), "fill-soft", { fill: TINTS[i % TINTS.length], "data-nodraw": "1" });
  path(g, roughRect(cx - w / 2, cy - h / 2, w, h, 16));
  path(g, roughRect(cx - w / 2 + 2, cy - h / 2 + 1, w - 3, h - 2, 16), "stroke thin");
  const hasIcon = !!ICON[n.icon];
  const lines = wrap(n.text, hasIcon ? 13 : 17);
  if (num !== null) {
    el("circle", { cx: cx - w / 2, cy: cy - h / 2, r: 15, fill: "#6d5dfc", "data-nodraw": "1" }, g);
    text(g, cx - w / 2, cy - h / 2 + 5, String(num), "t-num", "middle");
  }
  if (hasIcon) {
    iconAt(g, n.icon, cx - w / 2 + 34, cy - (n.sub ? 6 : 0), 30);
    const tx = cx - w / 2 + 62;
    const top = cy - ((lines.length - 1) * 22) / 2 + 6 - (n.sub ? 9 : 0);
    lines.forEach((ln, k) => text(g, tx, top + k * 22, ln, "t-main", "start"));
    if (n.sub) wrap(n.sub, 22).slice(0, 2).forEach((ln, k) => text(g, tx, top + lines.length * 22 - 2 + k * 17, ln, "t-sub", "start"));
  } else {
    const top = cy - ((lines.length - 1) * 22) / 2 + 6 - (n.sub ? 10 : 0);
    textLines(g, cx, top, lines, "t-main", 22);
    if (n.sub) textLines(g, cx, top + lines.length * 22 - 2, wrap(n.sub, 26).slice(0, 2), "t-sub", 17);
  }
  return g;
}
function edgeBetween(e, a, b, mode = "h") {
  const ax = +a.dataset.cx, ay = +a.dataset.cy, aw = +a.dataset.w, ah = +a.dataset.h;
  const bx = +b.dataset.cx, by = +b.dataset.cy, bw = +b.dataset.w, bh = +b.dataset.h;
  let x1, y1, x2, y2;
  if (mode === "v") { x1 = ax; y1 = ay + ah / 2 + 6; x2 = bx; y2 = by - bh / 2 - 8; }
  else if (Math.abs(bx - ax) > Math.abs(by - ay)) { const s = Math.sign(bx - ax); x1 = ax + s * (aw / 2 + 6); y1 = ay; x2 = bx - s * (bw / 2 + 10); y2 = by; }
  else { const s = Math.sign(by - ay) || 1; x1 = ax; y1 = ay + s * (ah / 2 + 6); x2 = bx; y2 = by - s * (bh / 2 + 10); }
  const c = curveArrow(x1, y1, x2, y2, mode === "cycle" ? 0.22 : 0.12);
  const g = el("g", { class: "el", "data-edge": `${e.from}>${e.to}`, "data-from": e.from, "data-to": e.to }, layers.edges);
  path(g, c.d); path(g, c.head);
  if (e.text) {
    const t = text(g, c.mid[0], c.mid[1] - 8, e.text, "t-edge", "middle");
    t.setAttribute("paint-order", "stroke"); t.setAttribute("stroke", "#fbfbfd"); t.setAttribute("stroke-width", "5");
  }
  return g;
}

/* ── layouts ── */
function layoutFlow(spec) {
  const nodes = spec.nodes, edges = spec.edges, id = (x) => nodes.findIndex((n) => n.id === x);
  const level = nodes.map(() => 0);
  for (let pass = 0; pass < nodes.length; pass++)
    for (const e of edges) { const a = id(e.from), b = id(e.to); if (level[b] < level[a] + 1 && level[a] + 1 < nodes.length) level[b] = level[a] + 1; }
  if (!edges.length) nodes.forEach((_, i) => { level[i] = i; });
  const maxL = Math.max(...level), cols = maxL + 1;
  const wrapRows = cols > 4;
  const perRow = wrapRows ? Math.ceil(cols / 2) : cols;
  const byLevel = {}; nodes.forEach((n, i) => (byLevel[level[i]] = byLevel[level[i]] || []).push(i));
  const w = Math.min(210, (W - 80) / perRow - 40), h = 96;
  const pos = {};
  for (let L = 0; L <= maxL; L++) {
    const row = wrapRows ? Math.floor(L / perRow) : 0, col = wrapRows ? L % perRow : L;
    const cx = 40 + ((W - 80) / perRow) * (col + 0.5);
    const list = byLevel[L] || [];
    const bandTop = wrapRows ? 40 + row * 290 : 40, bandH = wrapRows ? 250 : H - 80;
    list.forEach((i, k) => { pos[i] = [cx, bandTop + (bandH / (list.length)) * (k + 0.5)]; });
  }
  const g = nodes.map((n, i) => nodeCard(n, pos[i][0], pos[i][1], w, h, i));
  const edgeList = edges.length ? edges : nodes.slice(1).map((n, i) => ({ from: nodes[i].id, to: n.id }));
  edgeList.forEach((e) => edgeBetween(e, g[id(e.from)], g[id(e.to)]));
}
function layoutSteps(spec) {
  const n = spec.nodes.length;
  if (n <= 4) {
    const w = Math.min(200, (W - 80) / n - 46), h = 110;
    const g = spec.nodes.map((nd, i) => nodeCard(nd, 40 + ((W - 80) / n) * (i + 0.5), H / 2 - 10, w, h, i, i + 1));
    spec.nodes.slice(1).forEach((nd, i) => edgeBetween({ from: spec.nodes[i].id, to: nd.id }, g[i], g[i + 1]));
    return;
  }
  const rows = Math.ceil(n / 2), w = 380, h = 74;
  const g = spec.nodes.map((nd, i) => {
    const col = i < rows ? 0 : 1, row = i < rows ? i : i - rows;
    return nodeCard(nd, col ? 730 : 270, 70 + ((H - 120) / rows) * (row + 0.5), w, h, i, i + 1);
  });
  spec.nodes.slice(1).forEach((nd, i) => edgeBetween({ from: spec.nodes[i].id, to: nd.id }, g[i], g[i + 1], i + 1 === rows ? "h" : "v"));
}
function layoutCycle(spec) {
  // keep the ring clear of the caption that sits along the bottom of the board
  const n = spec.nodes.length, cx = W / 2, cy = H / 2 - 18, rx = n <= 3 ? 250 : 320, ry = n <= 3 ? 160 : 182;
  const w = n > 5 ? 170 : 190, h = 88;
  const g = spec.nodes.map((nd, i) => { const a = -Math.PI / 2 + (i / n) * Math.PI * 2; return nodeCard(nd, cx + Math.cos(a) * rx, cy + Math.sin(a) * ry, w, h, i); });
  spec.nodes.forEach((nd, i) => edgeBetween({ from: nd.id, to: spec.nodes[(i + 1) % n].id }, g[i], g[(i + 1) % n], "cycle"));
  const center = el("g", { class: "el", "data-id": "__c" }, layers.main);
  path(center, roughEllipse(cx, cy, 34, 34), "stroke thin");
  path(center, `M${cx + 14} ${cy - 22} l8 -4 l-2 9`, "stroke thin");
}
function layoutTree(spec) {
  const nodes = spec.nodes, edges = spec.edges, idx = (x) => nodes.findIndex((n) => n.id === x);
  const hasParent = new Set(edges.map((e) => e.to));
  const root = nodes.find((n) => !hasParent.has(n.id)) || nodes[0];
  const level = {}; level[root.id] = 0; const order = [root.id];
  for (let i = 0; i < order.length; i++) for (const e of edges) if (e.from === order[i] && level[e.to] === undefined) { level[e.to] = level[order[i]] + 1; order.push(e.to); }
  nodes.forEach((n) => { if (level[n.id] === undefined) { level[n.id] = 1; order.push(n.id); } });
  const rows = {}; order.forEach((id) => (rows[level[id]] = rows[level[id]] || []).push(id));
  const depth = Object.keys(rows).length, rowH = (H - 60) / depth;
  const g = {};
  Object.entries(rows).forEach(([L, ids]) => {
    const w = Math.min(200, (W - 60) / ids.length - 30);
    ids.forEach((id, k) => { g[id] = nodeCard(nodes[idx(id)], 30 + ((W - 60) / ids.length) * (k + 0.5), 30 + rowH * (+L + 0.5), w, 90, idx(id)); });
  });
  const list = edges.length ? edges : nodes.filter((n) => n.id !== root.id).map((n) => ({ from: root.id, to: n.id }));
  list.forEach((e) => g[e.from] && g[e.to] && edgeBetween(e, g[e.from], g[e.to], "v"));
}
function layoutTimeline(spec) {
  const items = spec.items, n = items.length, x = 330, top = 60, bottom = H - 60;
  const lineG = el("g", { class: "el", "data-id": "__line" }, layers.edges);
  path(lineG, roughLine(x, top - 20, x, bottom + 20, 0.004));
  const step = (bottom - top) / Math.max(1, n - 1);
  items.forEach((it, i) => {
    const y = n === 1 ? H / 2 : top + step * i;
    const g = group(it.id, "item");
    g.dataset.cx = 560; g.dataset.cy = y; g.dataset.w = 520; g.dataset.h = 50;
    el("circle", { cx: x, cy: y, r: 7, fill: "#6d5dfc", "data-nodraw": "1" }, g);
    el("circle", { cx: x, cy: y, r: 12, fill: "none", stroke: "rgba(109,93,252,.25)", "stroke-width": 5, "data-nodraw": "1" }, g);
    text(g, x - 26, y + 5, it.when, "t-when", "end");
    if (ICON[it.icon]) iconAt(g, it.icon, x + 50, y, 34);
    text(g, x + (ICON[it.icon] ? 84 : 32), y + 7, it.text, "t-main", "start");
  });
}
function layoutCompare(spec) {
  const cols = spec.columns, n = cols.length, gap = 34, w = (W - 80 - gap * (n - 1)) / n, top = 50, h = H - 100;
  cols.forEach((c, i) => {
    const x = 40 + i * (w + gap);
    const g = group(c.id, "column");
    g.dataset.cx = x + w / 2; g.dataset.cy = top + h / 2; g.dataset.w = w; g.dataset.h = h;
    path(g, roughRect(x, top, w, h, 20), "fill-soft", { fill: TINTS[i % TINTS.length], "data-nodraw": "1" });
    path(g, roughRect(x, top, w, h, 20));
    if (ICON[c.icon]) iconAt(g, c.icon, x + w / 2, top + 48, 40);
    text(g, x + w / 2, top + (ICON[c.icon] ? 104 : 60), c.title, "t-col", "middle");
    path(g, roughLine(x + 30, top + (ICON[c.icon] ? 124 : 80), x + w - 30, top + (ICON[c.icon] ? 124 : 80), 0.01), "stroke thin");
    let y = top + (ICON[c.icon] ? 166 : 122);
    c.points.forEach((p) => {
      const lines = wrap(p, Math.max(16, Math.floor(w / 10)));
      path(g, `M${x + 30} ${y - 5} l10 0`, "stroke accent");
      lines.forEach((ln, k) => text(g, x + 50, y + k * 21, ln, "t-pt", "start"));
      y += lines.length * 21 + 22;
    });
  });
}

/* ── 3D: physically based materials, studio lighting, soft shadows, named parts ── */
const MATS = {
  steel: { color: "#b9bec6", metalness: 1, roughness: 0.32 }, aluminum: { color: "#d3d7dc", metalness: 1, roughness: 0.42 },
  chrome: { color: "#eef0f3", metalness: 1, roughness: 0.07 }, iron: { color: "#5f636a", metalness: 0.85, roughness: 0.6 },
  brass: { color: "#c9a24a", metalness: 1, roughness: 0.3 }, copper: { color: "#c47a4b", metalness: 1, roughness: 0.3 },
  gold: { color: "#e2b950", metalness: 1, roughness: 0.2 }, rubber: { color: "#202124", metalness: 0, roughness: 0.92 },
  plastic: { color: "#3d6fe0", metalness: 0, roughness: 0.38, clearcoat: 0.35 }, painted: { color: "#c8352e", metalness: 0.25, roughness: 0.32, clearcoat: 1, clearcoatRoughness: 0.08 },
  wood: { color: "#a87545", metalness: 0, roughness: 0.78 }, ceramic: { color: "#f1efe9", metalness: 0, roughness: 0.25, clearcoat: 0.6 },
  matte: { color: "#9aa0aa", metalness: 0, roughness: 0.85 }, glass: { color: "#dcecff" }, emissive: { color: "#ffcf6b" },
};
function material(p) {
  const base = MATS[p.material] || MATS.matte, color = p.color || base.color;
  if (p.material === "glass" || p.glass)
    return new THREE.MeshPhysicalMaterial({ color: p.color || "#dcecff", metalness: 0, roughness: 0.06, transparent: true, opacity: 0.2,
      clearcoat: 1, clearcoatRoughness: 0.05, envMapIntensity: 1.6, depthWrite: false, side: THREE.DoubleSide });
  if (p.material === "emissive")
    return new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 1.3, roughness: 0.4 });
  return new THREE.MeshPhysicalMaterial({ ...base, color, envMapIntensity: base.metalness ? 1.25 : 0.9 });
}
function roundedBoxGeo(w, h, d, r) {
  r = Math.min(r, w / 2 - 0.001, h / 2 - 0.001, d / 2 - 0.001);
  const s = new THREE.Shape(), x = -w / 2 + r, y = -h / 2 + r, iw = w - 2 * r, ih = h - 2 * r;
  s.moveTo(x, y - r); s.lineTo(x + iw, y - r); s.quadraticCurveTo(x + iw + r, y - r, x + iw + r, y);
  s.lineTo(x + iw + r, y + ih); s.quadraticCurveTo(x + iw + r, y + ih + r, x + iw, y + ih + r);
  s.lineTo(x, y + ih + r); s.quadraticCurveTo(x - r, y + ih + r, x - r, y + ih); s.lineTo(x - r, y); s.quadraticCurveTo(x - r, y - r, x, y - r);
  const depth = Math.max(0.001, d - 2 * r);
  const g = new THREE.ExtrudeGeometry(s, { depth, bevelEnabled: true, bevelThickness: r, bevelSize: r * 0.98, bevelSegments: 4, curveSegments: 8 });
  g.translate(0, 0, -depth / 2); return g;
}
function gearGeo(rOut, thick, teeth = 18) {
  teeth = Math.max(6, Math.min(60, teeth | 0)); const rIn = rOut * 0.84, s = new THREE.Shape();
  for (let i = 0; i < teeth; i++) {
    const a = (i / teeth) * Math.PI * 2, st = (Math.PI * 2) / teeth;
    const pts = [[rIn, a], [rOut, a + st * 0.18], [rOut, a + st * 0.48], [rIn, a + st * 0.66]];
    pts.forEach(([r, b], k) => (i === 0 && k === 0 ? s.moveTo : s.lineTo).call(s, Math.cos(b) * r, Math.sin(b) * r));
  }
  s.closePath();
  const hole = new THREE.Path(); hole.absarc(0, 0, rOut * 0.22, 0, Math.PI * 2, true); s.holes.push(hole);
  const g = new THREE.ExtrudeGeometry(s, { depth: thick, bevelEnabled: true, bevelThickness: thick * 0.08, bevelSize: thick * 0.06, bevelSegments: 2, curveSegments: 18 });
  g.translate(0, 0, -thick / 2); g.rotateX(Math.PI / 2); return g;
}
function geometryFor(p) {
  const [sx, sy, sz] = p.size;
  switch (p.shape) {
    case "cylinder": return new THREE.CylinderGeometry(sx / 2, (p.taper ?? 1) * sx / 2, sy, 56);
    case "sphere": { const g = new THREE.SphereGeometry(0.5, 48, 32); g.scale(sx, sy, sz); return g; }
    case "cone": return new THREE.ConeGeometry(sx / 2, sy, 48);
    case "torus": return new THREE.TorusGeometry(sx / 2, Math.max(0.02, sz / 2), 24, 64);
    case "capsule": return new THREE.CapsuleGeometry(sx / 2, Math.max(0.01, sy - sx), 10, 32);
    case "roundbox": return roundedBoxGeo(sx, sy, sz, Math.min(sx, sy, sz) * 0.12);
    case "tube": {
      const ro = sx / 2, ri = ro * (1 - (p.wall ?? 0.15)), h = sy / 2;
      return new THREE.LatheGeometry([[ri, -h], [ro, -h], [ro, h], [ri, h], [ri, -h]].map(([x, y]) => new THREE.Vector2(x, y)), 56);
    }
    case "gear": return gearGeo(sx / 2, sy, p.teeth || 18);
    case "spring": {
      const turns = p.turns || 6, r = sx / 2, h = sy;
      class Helix extends THREE.Curve { getPoint(t) { const a = t * turns * Math.PI * 2; return new THREE.Vector3(Math.cos(a) * r, t * h - h / 2, Math.sin(a) * r); } }
      return new THREE.TubeGeometry(new Helix(), turns * 40, Math.max(0.015, sz / 2), 10, false);
    }
    case "lathe": {
      const prof = (p.profile || []).map(([r, y]) => new THREE.Vector2(Math.max(0, r), y));
      return prof.length >= 2 ? new THREE.LatheGeometry(prof, 56) : new THREE.CylinderGeometry(sx / 2, sx / 2, sy, 48);
    }
    case "wheel": {
      const g = new THREE.TorusGeometry(sx / 2 - sz / 2, sz / 2, 24, 64); return g;
    }
    default: return new THREE.BoxGeometry(sx, sy, sz);
  }
}
const T = { on: false, renderer: null, scene: null, camera: null, meshes: {}, yaw: 0.7, pitch: 0.32, dist: 9, drag: null, raf: 0, focus: "", labels: [] };
function setup3d(spec) {
  const host = $("#three");
  host.classList.add("on"); host.innerHTML = "";
  const r = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  r.setPixelRatio(Math.min(2, devicePixelRatio)); host.appendChild(r.domElement);
  r.outputColorSpace = THREE.SRGBColorSpace; r.toneMapping = THREE.ACESFilmicToneMapping; r.toneMappingExposure = 1.05;
  r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene();
  const pm = new THREE.PMREMGenerator(r);
  scene.environment = pm.fromScene(new RoomEnvironment(r), 0.04).texture;
  const key = new THREE.DirectionalLight("#ffffff", 1.6); key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -0.0004; key.shadow.radius = 6;
  scene.add(key); scene.add(new THREE.HemisphereLight("#ffffff", "#d9dbe6", 0.35));
  const cam = new THREE.PerspectiveCamera(34, 1, 0.05, 200);
  Object.assign(T, { on: true, renderer: r, scene, camera: cam, meshes: {}, focus: "", key });
  const root = new THREE.Group(); scene.add(root);
  spec.parts.forEach((p) => {
    const geo = geometryFor(p), mat = material(p);
    const n = Math.max(1, Math.min(12, p.repeat?.n || 1)), step = p.repeat?.step || [0, 0, 0];
    T.meshes[p.id] = [];
    for (let k = 0; k < n; k++) {
      const m = new THREE.Mesh(geo, k ? mat : mat);
      m.position.set(p.pos[0] + step[0] * k, p.pos[1] + step[1] * k, p.pos[2] + step[2] * k);
      m.rotation.set(...p.rot.map((v) => (v * Math.PI) / 180));
      const glass = p.material === "glass" || p.glass;
      m.castShadow = !glass; m.receiveShadow = !glass;
      if (glass) m.add(new THREE.LineSegments(new THREE.EdgesGeometry(geo, 30), new THREE.LineBasicMaterial({ color: "#7d93b8", transparent: true, opacity: 0.45 })));
      if (p.shape === "wheel") {             // rim + hub inside the tyre
        const rim = new THREE.Mesh(new THREE.CylinderGeometry(p.size[0] / 2 - p.size[2], p.size[0] / 2 - p.size[2], p.size[2] * 0.9, 40), material({ material: "aluminum" }));
        rim.rotation.x = Math.PI / 2; rim.castShadow = true; m.add(rim);
        if (!p.material) m.material = material({ material: "rubber" });
      }
      m.userData = { target: 0, part: p, base: m.material.emissive ? m.material.emissive.clone() : null };
      root.add(m); T.meshes[p.id].push(m);
    }
  });
  // a casing that hides other parts becomes a glass cut-away, so the inside always shows
  root.updateMatrixWorld(true);
  const all = Object.values(T.meshes).flat();
  const centres = all.map((m) => new THREE.Box3().setFromObject(m).getCenter(new THREE.Vector3()));
  for (const m of all) {
    const p = m.userData.part;
    if (p.material === "glass" || p.material === "emissive") continue;
    const b = new THREE.Box3().setFromObject(m).expandByScalar(-0.001);
    const inside = all.filter((o, i) => o !== m && o.userData.part.id !== p.id && b.containsPoint(centres[i])).length;
    if (inside >= 2) {
      m.material = material({ material: "glass", color: p.color || "#dcecff" });
      m.castShadow = false;
      m.add(new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 30), new THREE.LineBasicMaterial({ color: "#7d93b8", transparent: true, opacity: 0.45 })));
      m.userData.part = { ...p, material: "glass" };
    }
  }
  // frame the model from its real bounds
  const box = new THREE.Box3().setFromObject(root), size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3());
  const radius = Math.max(0.5, size.length() / 2);
  T.center = center; T.radius = radius; T.dist = radius / Math.sin((cam.fov * Math.PI) / 360) * 1.08;
  Object.values(T.meshes).flat().forEach((m) => m.scale.setScalar(0.001));
  key.position.set(center.x + radius * 1.6, center.y + radius * 3, center.z + radius * 1.4); key.target.position.copy(center); scene.add(key.target);
  const sc = key.shadow.camera; sc.left = sc.bottom = -radius * 1.6; sc.right = sc.top = radius * 1.6; sc.near = 0.1; sc.far = radius * 8; sc.updateProjectionMatrix();
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(radius * 8, radius * 8), new THREE.ShadowMaterial({ opacity: 0.16 }));
  ground.rotation.x = -Math.PI / 2; ground.position.y = box.min.y - 0.002; ground.receiveShadow = true; scene.add(ground);
  // labels: two tidy columns with leader lines (like a technical illustration)
  const L = $("#labels"); L.innerHTML = '<canvas id="lead"></canvas>';
  // one label per kind of part: "Valve 1" … "Valve 8" become a single "Valves", like a real illustration
  const groups = new Map();
  spec.parts.filter((p) => p.name && !p.nolabel).forEach((p) => {
    const base = p.name.replace(/\s*#?\d+$|\s+[A-H]$/i, "").trim() || p.name;
    if (!groups.has(base)) groups.set(base, []);
    groups.get(base).push(p);
  });
  T.labels = [...groups.entries()].map(([base, ps]) => {
    const many = ps.length > 1 || (ps[0].repeat?.n || 1) > 1;
    const name = many && !/s$/i.test(base) ? `${base}s` : base;
    const d = document.createElement("div"); d.className = "lbl3"; d.dataset.id = ps[0].id; d.dataset.ids = ps.map((p) => p.id).join(" ");
    d.textContent = many ? name : ps[0].name; L.appendChild(d); return d;
  });
  host.onpointerdown = (e) => { T.drag = { x: e.clientX, y: e.clientY, yaw: T.yaw, pitch: T.pitch }; host.setPointerCapture(e.pointerId); };
  host.onpointermove = (e) => { if (!T.drag) return; T.yaw = T.drag.yaw - (e.clientX - T.drag.x) * 0.008; T.pitch = Math.max(-0.15, Math.min(1.25, T.drag.pitch + (e.clientY - T.drag.y) * 0.006)); };
  host.onpointerup = () => { T.drag = null; };
  host.onwheel = (e) => { T.dist = Math.max(T.radius * 1.2, Math.min(T.radius * 8, T.dist * (1 + Math.sign(e.deltaY) * 0.08))); };
  cancelAnimationFrame(T.raf); loop3d();
}
function loop3d() {
  if (!T.on) return;
  T.raf = requestAnimationFrame(loop3d);
  const host = $("#three"), w = host.clientWidth, h = host.clientHeight;
  if (T.renderer.domElement.width !== Math.round(w * T.renderer.getPixelRatio())) { T.renderer.setSize(w, h); T.camera.aspect = w / h; T.camera.updateProjectionMatrix(); }
  if (!T.drag) T.yaw += 0.0018;
  const c = T.center || new THREE.Vector3();
  // leave room for the label columns: the model sits in the middle ~60%
  const dist = T.dist * (w / h < 1.3 ? 1.25 : 1);
  T.camera.position.set(c.x + Math.sin(T.yaw) * Math.cos(T.pitch) * dist, c.y + Math.sin(T.pitch) * dist, c.z + Math.cos(T.yaw) * Math.cos(T.pitch) * dist);
  T.camera.lookAt(c);
  const t = performance.now() / 1000;
  for (const [id, list] of Object.entries(T.meshes)) for (const m of list) {
    const s = m.scale.x + (m.userData.target - m.scale.x) * 0.14;
    m.scale.setScalar(Math.max(0.001, s));
    const foc = T.focus === id, mat = m.material;
    if (mat.emissive && m.userData.part.material !== "emissive" && !(m.userData.part.material === "glass" || m.userData.part.glass)) {
      mat.emissive.set(foc ? "#6d5dfc" : "#000000"); mat.emissiveIntensity = foc ? 0.32 + Math.sin(t * 5) * 0.14 : 0;
    }
  }
  T.renderer.render(T.scene, T.camera);
  layoutLabels(w, h);
}
function layoutLabels(w, h) {
  const lead = $("#lead"); if (!lead) return;
  if (lead.width !== w || lead.height !== h) { lead.width = w; lead.height = h; }
  const g = lead.getContext("2d"); g.clearRect(0, 0, w, h);
  const vis = [];
  for (const d of T.labels) {
    const list = T.meshes[d.dataset.id]; if (!list || !d.classList.contains("on")) continue;
    const m = list[0], v = new THREE.Vector3(); m.getWorldPosition(v);
    if (m.userData.part.anchor) v.add(new THREE.Vector3(...m.userData.part.anchor));
    const p = v.project(T.camera);
    vis.push({ d, ax: (p.x * 0.5 + 0.5) * w, ay: (-p.y * 0.5 + 0.5) * h });
  }
  const mid = w / 2, colL = Math.max(16, w * 0.04), colR = w - Math.max(16, w * 0.04), gap = 30;
  // left half of the parts (by screen x) to the left column, the rest right: both columns stay balanced
  const byX = [...vis].sort((a, b) => a.ax - b.ax), half = Math.ceil(byX.length / 2);
  byX.forEach((v, i) => { v.side = byX.length > 3 ? (i < half ? -1 : 1) : (v.ax < mid ? -1 : 1); });
  for (const side of [-1, 1]) {
    const col = vis.filter((v) => v.side === side).sort((a, b) => a.ay - b.ay);
    col.forEach((v) => (v.y = Math.min(Math.max(v.ay, 40), h - 40)));
    for (let i = 1; i < col.length; i++) if (col[i].y < col[i - 1].y + gap) col[i].y = col[i - 1].y + gap;
    const over = col.length ? col[col.length - 1].y - (h - 30) : 0;
    if (over > 0) col.forEach((v) => (v.y -= over));
    for (let i = col.length - 2; i >= 0; i--) if (col[i].y > col[i + 1].y - gap) col[i].y = col[i + 1].y - gap;
    col.forEach((v) => {
      const foc = v.d.dataset.ids.split(" ").includes(T.focus), lw = v.d.offsetWidth;
      const lx = side < 0 ? colL : colR - lw, ex = side < 0 ? colL + lw + 10 : colR - lw - 10;
      v.d.style.left = `${lx}px`; v.d.style.top = `${v.y}px`;
      v.d.classList.toggle("focus", foc);
      g.strokeStyle = foc ? "#6d5dfc" : "rgba(29,29,34,.62)"; g.lineWidth = foc ? 2 : 1.2;
      const elbow = ex + side * -Math.min(60, Math.abs(v.ax - ex) * 0.35);
      g.beginPath(); g.moveTo(ex, v.y); g.lineTo(elbow, v.y); g.lineTo(v.ax, v.ay); g.stroke();
      g.fillStyle = g.strokeStyle; g.beginPath(); g.arc(v.ax, v.ay, foc ? 4 : 3, 0, Math.PI * 2); g.fill();
    });
  }
}

/* ── the pen: one hand draws every stroke and writes every word, and you see its cursor ── */
const PEN = { q: [], busy: false, x: 500, y: 330, speed: 1, gen: 0, idle: [] };
const PEN_RATE = 820, WRITE_RATE = 26;           // svg units / s, characters / s
function penNode() { return layers.pen?.querySelector(".pen"); }
function penAt(x, y, down = false) {
  PEN.x = x; PEN.y = y;
  const n = penNode(); if (!n) return;
  n.setAttribute("transform", `translate(${x.toFixed(1)} ${y.toFixed(1)})`);
  n.classList.toggle("down", down); n.style.opacity = 1;
}
function toBoard(node, x, y) {
  const a = node.getScreenCTM(), b = layers.pen.getScreenCTM();
  if (!a || !b) return [x, y];
  const p = new DOMPoint(x, y).matrixTransform(a).matrixTransform(b.inverse());
  return [p.x, p.y];
}
// next animation frame — or a short timer when the window is hidden or covered (frames pause there),
// so the pen never stalls halfway through a board
const frame = () => new Promise((r) => { let done = false; const go = () => { if (!done) { done = true; r(); } };
  requestAnimationFrame(go); setTimeout(go, document.hidden ? 0 : 60); });
async function glide(x, y, gen) {
  const x0 = PEN.x, y0 = PEN.y, d = Math.hypot(x - x0, y - y0);
  const dur = Math.min(420, 60 + d / 3.2) / PEN.speed, t0 = performance.now();
  if (d < 2) return;
  while (gen === PEN.gen) {
    const p = Math.min(1, (performance.now() - t0) / dur), e = 1 - Math.pow(1 - p, 3);
    penAt(x0 + (x - x0) * e, y0 + (y - y0) * e - Math.sin(p * Math.PI) * Math.min(24, d * 0.08));
    if (p >= 1) break; await frame();
  }
}
async function strokeOn(p, gen, rate = 1) {
  let len = 0; try { len = p.getTotalLength(); } catch { len = 0; }
  if (!len) { p.style.strokeDasharray = ""; p.style.strokeDashoffset = ""; return; }
  const st = p.getPointAtLength(0), [sx, sy] = toBoard(p, st.x, st.y);
  await glide(sx, sy, gen);
  const dur = Math.max(110, Math.min(1500, (len / (PEN_RATE * rate)) * 1000)) / PEN.speed, t0 = performance.now();
  p.style.transition = "none"; p.style.strokeDasharray = `${len} ${len}`;
  while (gen === PEN.gen) {
    const k = Math.min(1, (performance.now() - t0) / dur), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    p.style.strokeDashoffset = `${len * (1 - e)}`;
    const q = p.getPointAtLength(len * e), [x, y] = toBoard(p, q.x, q.y); penAt(x, y, true);
    if (k >= 1) break; await frame();
  }
  p.style.strokeDashoffset = "0";
}
async function writeOn(t, gen) {
  const full = t.dataset.full ?? t.textContent; t.dataset.full = full; t.textContent = "";
  if (!full) return;
  const anchor = t.getAttribute("text-anchor") || "start";
  const x0 = +t.getAttribute("x"), y0 = +t.getAttribute("y");
  const [sx, sy] = toBoard(t, x0, y0); await glide(sx + (anchor === "middle" ? -full.length * 4 : anchor === "end" ? -full.length * 8 : 0), sy, gen);
  const dur = Math.max(160, (full.length / WRITE_RATE) * 1000) / PEN.speed, t0 = performance.now();
  t.style.opacity = 1;
  while (gen === PEN.gen) {
    const k = Math.min(1, (performance.now() - t0) / dur), n = Math.ceil(full.length * k);
    if (t.textContent.length !== n) t.textContent = full.slice(0, n);
    let bb; try { bb = t.getBBox(); } catch { bb = null; }
    if (bb) { const [x, y] = toBoard(t, bb.x + bb.width, bb.y + bb.height * 0.82); penAt(x, y, true); }
    if (k >= 1) break; await frame();
  }
  t.textContent = full;
}
/* every stroke, text and fill of one group, in drawing order */
function partsOf(node) {
  return [...node.querySelectorAll("path, circle, text, ellipse, line, polyline")].filter((n) => !n.closest(".pen"));
}
function prime(node) {                // hide strokes and texts until the pen gets to them
  partsOf(node).forEach((n) => {
    if (n.dataset.nodraw) { n.style.opacity = 0; return; }
    if (n.tagName === "text") { n.dataset.full = n.dataset.full ?? n.textContent; n.textContent = ""; return; }
    let len = 0; try { len = n.getTotalLength(); } catch {}
    n.style.transition = "none"; n.style.strokeDasharray = `${len} ${len}`; n.style.strokeDashoffset = `${len}`;
  });
}
function estimate(node) {             // seconds the pen needs for this group at speed 1
  let s = 0;
  partsOf(node).forEach((n) => {
    if (n.dataset.nodraw) return;
    if (n.tagName === "text") { s += (n.dataset.full ?? n.textContent).length / WRITE_RATE + 0.1; return; }
    let len = 0; try { len = n.getTotalLength(); } catch {}
    s += Math.max(0.11, Math.min(1.5, len / (PEN_RATE * (n.classList.contains("thin") ? 3 : 1)))) + 0.12;
  });
  return s;
}
function penDraw(node) {
  if (!node || node.dataset.queued) return;
  node.dataset.queued = "1";
  prime(node); node.classList.add("on");
  PEN.q.push(node); if (!PEN.busy) runPen();
}
async function runPen() {
  PEN.busy = true; const gen = PEN.gen;
  while (PEN.q.length && gen === PEN.gen) {
    const node = PEN.q.shift();
    const fills = partsOf(node).filter((n) => n.dataset.nodraw);
    fills.forEach((f) => { f.style.transition = "opacity .5s ease"; requestAnimationFrame(() => { f.style.opacity = 1; }); });
    for (const n of partsOf(node)) {
      if (gen !== PEN.gen) break;
      if (n.dataset.nodraw) continue;
      if (n.tagName === "text") await writeOn(n, gen);
      else await strokeOn(n, gen, n.classList.contains("thin") ? 3 : 1);
    }
  }
  if (gen !== PEN.gen) return;
  PEN.busy = false;
  const waiters = PEN.idle; PEN.idle = []; waiters.forEach((r) => r());
  const n = penNode(); if (n) { n.classList.remove("down"); }
}
function penIdle() { return PEN.busy || PEN.q.length ? new Promise((r) => PEN.idle.push(r)) : Promise.resolve(); }
function penReset() {
  PEN.gen++; PEN.q = []; PEN.busy = false; PEN.speed = 1;
  const w = PEN.idle; PEN.idle = []; w.forEach((r) => r());
}
function addPen() {
  const g = el("g", { class: "pen", transform: `translate(${PEN.x} ${PEN.y})` }, layers.pen);
  const k = el("g", { class: "pen-body", transform: "scale(1.35)" }, g);
  el("path", { d: "M0 0L0 21L5.2 16.4L8.6 24.4L12.2 22.8L8.9 15.1L15.6 15.1Z", class: "pen-shape" }, k);
}

/* ── reveal: the pen draws each thing as the narration reaches it ── */
const shown = new Set();
function reveal(id) {
  shown.add(id);
  if (T.on) {
    (T.meshes[id] || []).forEach((m, k) => setTimeout(() => { m.userData.target = 1; }, k * 90));
    document.querySelectorAll(".lbl3").forEach((d) => { if (d.dataset.ids.split(" ").includes(id)) d.classList.add("on"); });
    return;
  }
  penDraw(layers.main.querySelector(`[data-id="${id}"]`) || layers.edges.querySelector(`[data-id="${id}"]`));
  layers.edges.querySelectorAll(".el:not(.on)").forEach((e) => {
    if (e.dataset.kind === "edge") return;          // sketch arrows come with their own beat
    if (e.dataset.from && shown.has(e.dataset.from) && shown.has(e.dataset.to)) penDraw(e);
    if (!e.dataset.from) penDraw(e);
  });
}
function focusOn(id) {
  if (!id) return;
  if (T.on) { T.focus = id; return; }
  const g = layers.main.querySelector(`[data-id="${id}"]`); if (!g) return;
  const cx = +g.dataset.cx, cy = +g.dataset.cy, w = +g.dataset.w, h = +g.dataset.h;
  let d;
  if (g.dataset.kind === "item") d = roughLine(cx - w / 2 + 40, cy + 20, cx + Math.min(w / 2, 220), cy + 20, 0.01);
  else d = roughEllipse(cx, cy, w / 2 + 22, h / 2 + 20);
  layers.focus.querySelectorAll("g").forEach((old) => { old.style.transition = "opacity .35s"; old.style.opacity = "0"; setTimeout(() => old.remove(), 400); });
  const fg = el("g", { class: "el" }, layers.focus);
  el("path", { d, class: "focus-mark" }, fg);
  penDraw(fg);
}

/* ── sketch: free drawings, words and arrows placed on the board (like a real whiteboard) ── */
function markBox(g, x, y, w, h, kind) { g.dataset.cx = x + w / 2; g.dataset.cy = y + h / 2; g.dataset.w = w; g.dataset.h = h; g.dataset.kind = kind; }
function layoutSketch(spec) {
  const byId = {};
  for (const m of spec.marks) {
    if (m.kind === "arrow") continue;
    const g = group(m.id, m.kind === "text" ? "item" : "node");
    if (m.kind === "drawing") {
      const [x, y, w, h] = m.box, k = Math.min(w, h) / 100, ox = x + (w - 100 * k) / 2, oy = y + (h - 100 * k) / 2;
      markBox(g, x, y, w, h, "node");
      const gg = el("g", { transform: `translate(${ox} ${oy}) scale(${k})` }, g);
      if (m.fill) (m.paths || []).slice(0, 1).forEach((d) => el("path", { d, class: "fill-soft", fill: m.fill, "data-nodraw": "1" }, gg));
      if (m.icon && ICON[m.icon]) { const ik = 100 / 24; el("path", { d: ICON[m.icon], class: "stroke", transform: `scale(${ik})`, style: `stroke-width:${2.4 / (k * ik)}px` }, gg); }
      (m.paths || []).forEach((d) => el("path", { d, class: "stroke", style: `stroke-width:${2.4 / k}px` }, gg));
      if (m.label) textLines(g, x + w / 2, y + h + 26, wrap(m.label, 24), "t-main", 22);
      byId[m.id] = g;
    } else if (m.kind === "box") {
      const [x, y, w, h] = m.box; markBox(g, x, y, w, h, "node");
      path(g, roughRect(x, y, w, h, 14), "fill-soft", { fill: m.fill || TINTS[spec.marks.indexOf(m) % TINTS.length], "data-nodraw": "1" });
      path(g, roughRect(x, y, w, h, 14));
      const lines = wrap(m.text, Math.max(8, Math.floor(w / 11)));
      textLines(g, x + w / 2, y + h / 2 - ((lines.length - 1) * 22) / 2 + 7, lines, "t-main", 22);
      byId[m.id] = g;
    } else if (m.kind === "text") {
      const cls = m.size === "title" ? "t-title" : m.size === "note" ? "t-sub" : "t-main", lh = m.size === "title" ? 34 : 22;
      const lines = wrap(m.text, m.size === "title" ? 30 : 34), anchor = m.align === "middle" ? "middle" : "start";
      lines.forEach((ln, i) => text(g, m.at[0], m.at[1] + i * lh, ln, cls, anchor));
      const w = Math.max(...lines.map((l) => l.length)) * (m.size === "title" ? 15 : 10);
      markBox(g, anchor === "middle" ? m.at[0] - w / 2 : m.at[0], m.at[1] - lh, w, lh * lines.length, "item");
      if (m.underline) path(g, roughLine(anchor === "middle" ? m.at[0] - w / 2 : m.at[0], m.at[1] + 10 + (lines.length - 1) * lh, (anchor === "middle" ? m.at[0] + w / 2 : m.at[0] + w), m.at[1] + 12 + (lines.length - 1) * lh, 0.01), "stroke accent");
      byId[m.id] = g;
    }
  }
  const pt = (ref, toward) => {
    if (Array.isArray(ref)) return ref;
    const g = byId[ref]; if (!g) return null;
    const cx = +g.dataset.cx, cy = +g.dataset.cy, w = +g.dataset.w / 2 + 12, h = +g.dataset.h / 2 + 12;
    if (!toward) return [cx, cy];
    const dx = toward[0] - cx, dy = toward[1] - cy, t = Math.min(w / Math.abs(dx || 1e-6), h / Math.abs(dy || 1e-6));
    return [cx + dx * t, cy + dy * t];
  };
  const tags = [];                     // arrow labels already placed: the next one dodges them
  for (const m of spec.marks) {
    if (m.kind !== "arrow") continue;
    const a0 = pt(m.from), b0 = pt(m.to); if (!a0 || !b0) continue;
    const a = pt(m.from, b0), b = pt(m.to, a0);
    const c = curveArrow(a[0], a[1], b[0], b[1], m.bend ?? 0.14);
    const g = el("g", { class: "el", "data-id": m.id, "data-kind": "edge" }, layers.edges);
    g.dataset.cx = (a[0] + b[0]) / 2; g.dataset.cy = (a[1] + b[1]) / 2; g.dataset.w = Math.abs(b[0] - a[0]) + 20; g.dataset.h = Math.abs(b[1] - a[1]) + 20;
    path(g, c.d); path(g, c.head);
    if (m.text) {
      const tw = m.text.length * 7 + 12; let ty = c.mid[1] - 10;
      const clash = (y) => tags.some(([x0, y0, x1, y1]) => c.mid[0] - tw / 2 < x1 && c.mid[0] + tw / 2 > x0 && y - 13 < y1 && y + 4 > y0);
      if (clash(ty)) ty = c.mid[1] + 22;
      if (clash(ty)) ty = c.mid[1] - 30;
      tags.push([c.mid[0] - tw / 2, ty - 13, c.mid[0] + tw / 2, ty + 4]);
      const t = text(g, c.mid[0], ty, m.text, "t-edge", "middle"); t.setAttribute("paint-order", "stroke"); t.setAttribute("stroke", "#fbfbfd"); t.setAttribute("stroke-width", "5"); }
  }
}

/* ── narration ── */
const N = { ctx: null, playing: null, gen: 0, level: 0, raf: 0, voice: "" };
function audioFor(text) {
  const a = new Audio(`${API}/api/voice/tts?text=${encodeURIComponent(text)}&voice=${encodeURIComponent(N.voice)}`);
  a.preload = "auto"; a.crossOrigin = "anonymous"; return a;
}
function play(a, text) {
  return new Promise((resolve) => {
    let settled = false;
    const done = () => { if (settled) return; settled = true; cancelAnimationFrame(N.raf); N.level = 0; resolve(); };
    const fallback = () => {
      if (settled) return;
      const u = new SpeechSynthesisUtterance(text); const vs = speechSynthesis.getVoices();
      u.voice = vs.find((v) => /natural/i.test(v.name) && /en-US/i.test(v.lang)) || null;
      u.onend = u.onerror = done; speechSynthesis.speak(u);
      setTimeout(done, 1200 + text.split(/\s+/).length * 420);   // onend doesn't always fire in WebView2
    };
    a.onerror = fallback;
    const go = () => {
      try {
        N.ctx = N.ctx || new AudioContext(); N.ctx.resume();
        const src = N.ctx.createMediaElementSource(a), an = N.ctx.createAnalyser(); an.fftSize = 512; src.connect(an); an.connect(N.ctx.destination);
        const buf = new Uint8Array(256); let last = 0;
        const tick = () => { an.getByteTimeDomainData(buf); let s = 0; for (const v of buf) s += ((v - 128) / 128) ** 2; N.level += (Math.min(1, Math.sqrt(s / buf.length) * 3.2) - N.level) * 0.3;
          const now = performance.now(); if (now - last > 90) { last = now; api()?.action("level", N.level.toFixed(3)); } N.raf = requestAnimationFrame(tick); };
        tick();
      } catch {}
      a.onended = done;
      a.play().catch(fallback);
    };
    if (a.readyState >= 2) go(); else { a.addEventListener("canplay", go, { once: true }); setTimeout(() => { if (a.readyState < 2) fallback(); }, 6000); }
  });
}
function caption(t) { const c = $("#caption"); c.querySelector("span").textContent = t; c.classList.toggle("on", !!t); }
async function narrate(spec) {
  const gen = ++N.gen;
  const beats = spec.beats;
  let nextAudio = beats[0] ? audioFor(beats[0].say) : null;
  api()?.action("speaking");
  for (let i = 0; i < beats.length; i++) {
    if (gen !== N.gen) return;
    const b = beats[i], a = nextAudio;
    nextAudio = beats[i + 1] ? audioFor(beats[i + 1].say) : null;
    caption(b.say);
    const est = Math.max(1.6, b.say.split(/\s+/).length / 2.6);
    if (!T.on) {     // the pen keeps pace with the voice: faster when there's a lot to draw
      const need = b.show.reduce((s, id) => { const n = layers.main.querySelector(`[data-id="${id}"]`) || layers.edges.querySelector(`[data-id="${id}"]`); return s + (n ? estimate(n) : 0); }, 0) * 1.25;
      PEN.speed = Math.max(1, Math.min(3.2, need / Math.max(1.2, est * 0.9)));
    }
    b.show.forEach((id, k) => (T.on ? setTimeout(() => gen === N.gen && reveal(id), k * 380) : reveal(id)));
    if (b.focus) {
      if (T.on) setTimeout(() => gen === N.gen && focusOn(b.focus), Math.min(est * 650, 2200));
      else penIdle().then(() => gen === N.gen && focusOn(b.focus));
    }
    const voice = play(a, b.say);
    await Promise.race([Promise.all([voice, penIdle()]), voice.then(() => new Promise((r) => setTimeout(r, 7000)))]);
    if (gen !== N.gen) return;
    await new Promise((r) => setTimeout(r, 280));
  }
  await penIdle();
  caption("");
  parkPen();
  api()?.action("said");
  $("#b-replay").disabled = false;
}
function parkPen() {           // the pen steps aside once the board is finished
  const n = penNode(); if (!n) return;
  n.classList.remove("down");
  glide(Math.min(960, PEN.x + 60), Math.min(590, PEN.y + 40), PEN.gen).then(() => { n.style.transition = "opacity .6s"; n.style.opacity = 0.0; });
}

/* ── load / replay ── */
let SPEC = null, BID = "";
function build(spec) {
  seed = 7; shown.clear(); T.on = false; cancelAnimationFrame(T.raf); penReset(); stopThinking();
  $("#three").classList.remove("on"); $("#three").innerHTML = ""; $("#labels").innerHTML = "";
  resetSvg();
  $("#title").textContent = spec.title; $("#subtitle").textContent = spec.subtitle || "";
  document.title = "CantoWork Whiteboard";
  if (spec.layout === "3d") { svg.style.display = "none"; setup3d(spec); return; }
  svg.style.display = "";
  ({ sketch: layoutSketch, flow: layoutFlow, steps: layoutSteps, cycle: layoutCycle, tree: layoutTree, timeline: layoutTimeline, compare: layoutCompare }[spec.layout] || layoutFlow)(spec);
}
async function loadBoard(id) {
  BID = id; stopNarration();
  try {
    const st = await (await fetch(API + "/api/pet/state")).json(); N.voice = st.voice || "";
  } catch {}
  // the window opens straight away, blank, while Canto plans the board
  let first = true;
  for (;;) {
    if (BID !== id) return;
    const r = await fetch(`${API}/api/companion/board/${encodeURIComponent(id)}`).catch(() => null);
    if (!r || !r.ok) { stopThinking(); caption("This board is no longer available."); return; }
    const d = await r.json();
    if (d.error) { stopThinking(); caption(d.error); $("#title").textContent = "Couldn't draw that"; return; }
    if (!d.pending) { SPEC = d; break; }
    if (first) { first = false; startThinking(d); }
    await new Promise((res) => setTimeout(res, 350));
  }
  try { N.ctx?.close(); } catch {} N.ctx = null;
  build(SPEC);
  $("#b-replay").disabled = true;
  narrate(SPEC);
}
window.loadBoard = loadBoard;
/* blank board while the plan is made: the pen waits on the board, doodling a little */
const TH = { on: false, raf: 0, t0: 0 };
function startThinking(d) {
  seed = 7; shown.clear(); T.on = false; cancelAnimationFrame(T.raf); penReset();
  $("#three").classList.remove("on"); $("#three").innerHTML = ""; $("#labels").innerHTML = "";
  svg.style.display = ""; resetSvg();
  $("#title").textContent = d.title || "Whiteboard"; $("#subtitle").textContent = "Planning the board…";
  caption("");
  TH.on = true; TH.t0 = performance.now(); penAt(500, 300);
  const tick = () => {
    if (!TH.on) return;
    const t = (performance.now() - TH.t0) / 1000;
    penAt(500 + Math.sin(t * 1.3) * 26 + Math.sin(t * 3.1) * 6, 300 + Math.cos(t * 1.1) * 14 + Math.sin(t * 2.3) * 5);
    TH.raf = requestAnimationFrame(tick);
  };
  tick();
}
function stopThinking() { TH.on = false; cancelAnimationFrame(TH.raf); }
function stopNarration() { penReset(); N.gen++; cancelAnimationFrame(N.raf); document.querySelectorAll("audio").forEach((a) => a.pause()); try { speechSynthesis.cancel(); } catch {} caption(""); }
$("#b-replay").onclick = () => { if (!SPEC) return; stopNarration(); build(SPEC); $("#b-replay").disabled = true; narrate(SPEC); };
$("#b-close").onclick = () => { stopNarration(); api()?.action("said"); api()?.close_board(); };
$("#b-min").onclick = () => api()?.minimize_board();

/* ── picture: export the board as PNG ── */
const EXPORT_CSS = `.stroke{fill:none;stroke:#1d1d22;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}.stroke.thin{stroke-width:1.4;opacity:.55}.stroke.accent{stroke:#6d5dfc}
.t-main{font:600 19px Inter,"Segoe UI",sans-serif;fill:#1d1d22}.t-sub{font:400 13.5px Inter,"Segoe UI",sans-serif;fill:#6b6c76}.t-when{font:600 15px Inter,"Segoe UI",sans-serif;fill:#6b6c76}
.t-edge{font:500 12.5px Inter,"Segoe UI",sans-serif;fill:#6b6c76}.t-col{font:600 18px Inter,"Segoe UI",sans-serif;fill:#1d1d22}.t-pt{font:400 14.5px Inter,"Segoe UI",sans-serif;fill:#1d1d22}
.t-num{font:700 15px Inter,"Segoe UI",sans-serif;fill:#fff}.t-title{font:700 28px Inter,"Segoe UI",sans-serif;fill:#1d1d22}.fill-soft{stroke:none}.focus-mark{fill:none;stroke:#6d5dfc;stroke-width:3;stroke-linecap:round}.el{opacity:1}`;
async function picture() {
  const scale = 2, out = document.createElement("canvas");
  const host = $("#stage"), w = host.clientWidth, h = host.clientHeight;
  out.width = w * scale; out.height = h * scale;
  const g = out.getContext("2d");
  g.fillStyle = "#fbfbfd"; g.fillRect(0, 0, out.width, out.height);
  g.fillStyle = "rgba(29,29,34,.13)";
  for (let y = 11; y < h; y += 22) for (let x = 11; x < w; x += 22) { g.beginPath(); g.arc(x * scale, y * scale, 1.1 * scale, 0, Math.PI * 2); g.fill(); }
  if (T.on) {
    g.drawImage(T.renderer.domElement, 0, 0, out.width, out.height);
    g.drawImage($("#lead"), 0, 0, out.width, out.height);
    g.font = `500 ${15 * scale}px Inter, "Segoe UI", sans-serif`; g.textBaseline = "middle"; g.textAlign = "center";
    g.textAlign = "left";
    for (const d of document.querySelectorAll(".lbl3.on")) { g.fillStyle = d.classList.contains("focus") ? "#6d5dfc" : "#1d1d22"; g.fillText(d.textContent, parseFloat(d.style.left) * scale, parseFloat(d.style.top) * scale); }
  } else {
    const clone = svg.cloneNode(true);
    clone.querySelectorAll("*").forEach((n) => { n.style.strokeDasharray = ""; n.style.strokeDashoffset = ""; n.style.transition = ""; n.style.opacity = ""; });
    clone.querySelectorAll(".el").forEach((n) => { if (!n.classList.contains("on")) n.remove(); });
    clone.querySelectorAll(".pen").forEach((n) => n.remove());
    clone.querySelectorAll("text").forEach((n) => { if (n.dataset.full) n.textContent = n.dataset.full; });
    const st = document.createElementNS(NS, "style"); st.textContent = EXPORT_CSS; clone.insertBefore(st, clone.firstChild);
    clone.setAttribute("width", w * scale); clone.setAttribute("height", h * scale);
    const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml" }));
    await new Promise((res) => { const im = new Image(); im.onload = () => { g.drawImage(im, 0, 0); URL.revokeObjectURL(url); res(); }; im.onerror = res; im.src = url; });
  }
  return await new Promise((res) => out.toBlob(res, "image/png"));
}
function toast(t) { const el = $("#toast"); el.textContent = t; el.classList.add("on"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("on"), 2200); }
$("#b-copy").onclick = async () => {
  try { const b = await picture(); await navigator.clipboard.write([new ClipboardItem({ "image/png": b })]); toast("Picture copied"); }
  catch { toast("Couldn't copy the picture"); }
};
$("#b-save").onclick = async () => {
  const btn = $("#b-save"); btn.disabled = true;
  try {
    const b = await picture();
    const r = await fetch(`${API}/api/companion/board/${encodeURIComponent(BID)}/save`, { method: "POST", body: b, headers: { "Content-Type": "image/png" } });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "failed");
    toast("Saved to a chat in CantoWork");
  } catch (e) { toast(`Couldn't save: ${e.message}`); }
  btn.disabled = false;
};
window.__wb = { picture, T, get spec() { return SPEC; } };

const id = new URLSearchParams(location.search).get("id");
if (id) loadBoard(id);
