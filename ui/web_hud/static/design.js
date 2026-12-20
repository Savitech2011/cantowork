/* ═══════════════════════════════════════════════════════════════════════
   Canto Design — landing, chat with the design agent, infinite canvas
   Backend: core/design (REST /api/design/*, live events /ws/design)
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
const API = location.port === "8090" ? "http://127.0.0.1:5000" : "";
const WS_URL = (API ? API.replace(/^http/, "ws") : `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`) + "/ws/design";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

const ICONS = {
  sparkle: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>', minus: '<path d="M5 12h14"/>',
  clip: '<path d="m21.4 11.1-9.2 9.2a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5"/>',
  plug: '<path d="M12 22v-5M9 8V2M15 8V2M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/>',
  hash: '<path d="M4 9h16M4 15h16M10 3 8 21M16 3l-2 18"/>',
  sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  chev: '<path d="m6 9 6 6 6-6"/>', chevr: '<path d="m9 18 6-6-6-6"/>',
  up: '<path d="M12 19V5M5 12l7-7 7 7"/>', stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21"/>',
  video: '<path d="m16 13 5.2 3.5a.5.5 0 0 0 .8-.4V7.9a.5.5 0 0 0-.8-.4L16 11"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 17v5"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
  layout: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M9 21V9"/>',
  rec: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4" fill="currentColor"/>',
  back: '<path d="m15 18-6-6 6-6"/>', clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  folder: '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/>',
  collapse: '<rect x="3" y="3" width="18" height="18" rx="2.5"/><path d="M9 3v18M16 15l-3-3 3-3"/>',
  expand: '<rect x="3" y="3" width="18" height="18" rx="2.5"/><path d="M9 3v18M14 9l3 3-3 3"/>',
  cursor: '<path d="m4 4 7.07 17 2.51-7.39L21 11.07z"/>',
  hand: '<path d="M18 11V6a2 2 0 0 0-4 0v5M14 10V4a2 2 0 0 0-4 0v6M10 10.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
  fit: '<path d="M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  briefcase: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
  palette: '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.84-.44-1.13-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.56-2.5 5.56-5.55C21.97 6.01 17.46 2 12 2z"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  resize: '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
  trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  at: '<circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8"/>',
  open: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  play: '<path d="M7 4v16l13-8z"/>', pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
  wand: '<path d="m15 4-1 1M21 10l-1 1M18 3v2M21 6h-2M14 9 3 20l1 1 11-11M17 7l-1 1"/>',
  film: '<rect x="2" y="2" width="20" height="20" rx="2.18"/><path d="M7 2v20M17 2v20M2 12h20M2 7h5M2 17h5M17 17h5M17 7h5"/>',
  check: '<path d="M20 6 9 17l-5-5"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>', monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  terminal: '<path d="m4 17 6-6-6-6M12 19h8"/>', brain: '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/>',
  eye: '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
};
const icon = (n, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;
const hydrate = (root = document) => root.querySelectorAll("[data-i]").forEach((n) => { if (!n.querySelector("svg")) n.innerHTML = icon(n.dataset.i) + n.innerHTML; });

function toast(text, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = text;
  $("toasts").appendChild(t);
  setTimeout(() => t.remove(), 3600);
}
async function api(path, opts = {}) {
  const r = await fetch(API + path, {
    ...opts,
    headers: opts.body && typeof opts.body === "string" ? { "Content-Type": "application/json" } : opts.headers,
    signal: opts.signal || AbortSignal.timeout(opts.timeout || 15000),
  });
  let data = {};
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok || data.error) throw new Error(data.error || `${r.status}`);
  return data;
}
const post = (path, body, opts = {}) => api(path, { method: "POST", body: JSON.stringify(body || {}), ...opts });
const media = (u) => (u && u.startsWith("/") ? API + u : u || "");
function ago(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  if (s < 604800) return `${Math.floor(s / 86400)}d ago`;
  return new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function secs(s) { s = Math.round(s || 0); return s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `0:${String(s).padStart(2, "0")}`; }

/* ═══ STATE ══════════════════════════════════════════════════════════ */
const S = {
  projects: [], pid: null, project: null, items: new Map(), messages: [],
  cam: { x: 80, y: 80, z: 0.6 }, sel: new Set(), tool: "select", follow: true, lastInteract: 0,
  providers: { image: [], voice: [] },
  models: [], defaultModel: "",   // chat models from every connected provider
};
const composers = {};

/* ═══ FORMAT ═════════════════════════════════════════════════════════ */
const RATIOS = [
  { id: "auto", label: "Auto" }, { id: "1:1", w: 1080, h: 1080 }, { id: "4:5", w: 1080, h: 1350 }, { id: "9:16", w: 1080, h: 1920 },
  { id: "16:9", w: 1920, h: 1080 }, { id: "2:3", w: 1080, h: 1620 }, { id: "3:2", w: 1620, h: 1080 }, { id: "3:4", w: 1080, h: 1440 },
  { id: "4:3", w: 1440, h: 1080 }, { id: "21:9", w: 2520, h: 1080 },
];
const PRESETS = {
  image: [
    { label: "Instagram post", w: 1080, h: 1350, ab: "IG" }, { label: "Instagram / TikTok story", w: 1080, h: 1920, ab: "ST" },
    { label: "YouTube thumbnail", w: 1280, h: 720, ab: "YT" }, { label: "LinkedIn post", w: 1200, h: 627, ab: "in" },
    { label: "Facebook ad", w: 1080, h: 1080, ab: "FB" }, { label: "Amazon main image", w: 2000, h: 2000, ab: "AZ" },
    { label: "Website hero", w: 1440, h: 900, ab: "WEB" }, { label: "Poster A3", w: 2480, h: 3508, ab: "A3" },
  ],
  video: [
    { label: "Reel / TikTok / Short", w: 1080, h: 1920, ab: "9:16" }, { label: "YouTube / landscape", w: 1920, h: 1080, ab: "16:9" },
    { label: "Square feed", w: 1080, h: 1080, ab: "1:1" }, { label: "Feed portrait", w: 1080, h: 1350, ab: "4:5" },
  ],
};
const DURATIONS = [6, 15, 30, 60];
const defaultFmt = () => ({ kind: "auto" });
function ratioOf(w, h) {
  const g = (a, b) => (b ? g(b, a % b) : a);
  const d = g(w, h);
  const r = `${w / d}:${h / d}`;
  return RATIOS.find((x) => x.id === r) ? r : "";
}
function fmtLabel(f) {
  if (!f || f.kind === "auto") return "Auto";
  const k = f.kind === "video" ? "Video" : "Image";
  if (!f.width) return k;
  const r = f.ratio || ratioOf(f.width, f.height) || `${f.width}×${f.height}`;
  return `${k} · ${r}${f.kind === "video" && f.duration ? ` · ${f.duration}s` : ""}`;
}

function openFormat(anchor, comp) {
  closePops();
  let f = { ...comp.fmt };
  let tab = f.kind === "video" ? "video" : "image";
  let lock = true;
  const el = document.createElement("div");
  el.className = "pop";
  document.body.appendChild(el);
  const apply = (nf) => { f = nf; comp.setFmt(f); paint(); };
  function paint() {
    const isV = tab === "video";
    const cur = f.kind === tab ? f : null;
    const ratioTiles = RATIOS.map((r) => {
      const on = r.id === "auto" ? !cur || !cur.width : cur && cur.width && (cur.ratio === r.id || (!cur.ratio && ratioOf(cur.width, cur.height) === r.id));
      let box = "";
      if (r.id === "auto") box = `<i style="width:16px;height:16px"></i>`;
      else { const s = 20 / Math.max(r.w, r.h); box = `<i style="width:${Math.round(r.w * s)}px;height:${Math.round(r.h * s)}px"></i>`; }
      return `<button class="ratio ${r.id === "auto" ? "auto" : ""} ${on ? "on" : ""}" data-r="${r.id}">${box}${r.id === "auto" ? "Auto" : r.id}</button>`;
    }).join("");
    const presets = PRESETS[tab].map((p, i) => `<button class="preset ${cur && cur.width === p.w && cur.height === p.h ? "on" : ""}" data-p="${i}">
      <span class="pi">${esc(p.ab)}</span>${esc(p.label)}<small>${p.w}×${p.h}</small></button>`).join("");
    el.innerHTML = `
      <div class="pop-tabs"><button data-t="image" class="${!isV ? "on" : ""}">${icon("image", "sm")}Image</button><button data-t="video" class="${isV ? "on" : ""}">${icon("video", "sm")}Video</button></div>
      <div class="pop-sec"><h4>Dimensions <small>pixels</small></h4>
        <div class="dims"><label><b>W</b><input type="number" min="64" max="4096" id="fw" value="${cur?.width || ""}" placeholder="Auto"></label>
        <button class="lock ${lock ? "on" : ""}" title="Keep ratio">${icon("link", "sm")}</button>
        <label><b>H</b><input type="number" min="64" max="4096" id="fh" value="${cur?.height || ""}" placeholder="Auto"></label></div></div>
      <div class="pop-sec"><h4>Ratio</h4><div class="ratios">${ratioTiles}</div></div>
      ${isV ? `<div class="pop-sec"><h4>Length</h4><div class="durs">${DURATIONS.map((d) => `<button class="dur ${(cur?.duration || 15) === d ? "on" : ""}" data-d="${d}">${d}s</button>`).join("")}</div></div>` : ""}
      <div class="pop-sec"><h4>Presets</h4><div class="presets">${presets}</div></div>
      <div class="pop-foot"><span>${isV ? "Videos are made with HyperFrames" : "Text is laid out sharp, never AI-garbled"}</span><button data-reset>Reset to Auto</button></div>`;
    el.querySelectorAll("[data-t]").forEach((b) => b.onclick = () => { tab = b.dataset.t; if (f.kind !== "auto" && f.kind !== tab) apply({ kind: tab, ...(tab === "video" ? { duration: 15 } : {}) }); else paint(); });
    el.querySelectorAll("[data-r]").forEach((b) => b.onclick = () => {
      const r = RATIOS.find((x) => x.id === b.dataset.r);
      if (r.id === "auto") apply({ kind: tab, ...(tab === "video" ? { duration: f.duration || 15 } : {}) });
      else apply({ kind: tab, width: r.w, height: r.h, ratio: r.id, ...(tab === "video" ? { duration: f.duration || 15 } : {}) });
    });
    el.querySelectorAll("[data-p]").forEach((b) => b.onclick = () => {
      const p = PRESETS[tab][+b.dataset.p];
      apply({ kind: tab, width: p.w, height: p.h, ratio: ratioOf(p.w, p.h), preset: p.label, ...(tab === "video" ? { duration: f.duration || 15 } : {}) });
    });
    el.querySelectorAll("[data-d]").forEach((b) => b.onclick = () => apply({ ...(f.kind === "video" ? f : { kind: "video" }), duration: +b.dataset.d }));
    el.querySelector(".lock").onclick = () => { lock = !lock; paint(); };
    el.querySelector("[data-reset]").onclick = () => { apply(defaultFmt()); };
    const fw = el.querySelector("#fw"), fh = el.querySelector("#fh");
    const onDim = (which) => {
      let w = +fw.value || 0, h = +fh.value || 0;
      if (lock && cur && cur.width && cur.height) {
        if (which === "w" && w) h = Math.round(w * cur.height / cur.width);
        if (which === "h" && h) w = Math.round(h * cur.width / cur.height);
      }
      if (w >= 64 && h >= 64) { f = { kind: tab, width: clamp(w, 64, 4096), height: clamp(h, 64, 4096), ratio: ratioOf(w, h), ...(tab === "video" ? { duration: f.duration || 15 } : {}) }; comp.setFmt(f); }
    };
    fw.onchange = () => { onDim("w"); paint(); };
    fh.onchange = () => { onDim("h"); paint(); };
  }
  paint();
  placePop(el, anchor);
  setTimeout(() => document.addEventListener("pointerdown", outside, true), 0);
  function outside(e) { if (!el.contains(e.target) && !anchor.contains(e.target)) { closePops(); document.removeEventListener("pointerdown", outside, true); } }
}
function placePop(el, anchor, align = "left") {
  const r = anchor.getBoundingClientRect();
  const w = el.offsetWidth, h = el.offsetHeight;
  let x = align === "right" ? r.right - w : r.left;
  x = clamp(x, 10, innerWidth - w - 10);
  let y = r.bottom + 8;
  if (y + h > innerHeight - 10) y = Math.max(10, r.top - h - 8);
  el.style.left = x + "px"; el.style.top = y + "px";
}
function closePops() { document.querySelectorAll(".pop, .menu").forEach((p) => p.remove()); }
function menu(anchor, items, align = "left") {
  closePops();
  const el = document.createElement("div");
  el.className = "menu";
  el.innerHTML = items.map((it, i) => it === "-" ? "<hr>" : it.head ? `<div class="mh">${esc(it.head)}</div>`
    : `<button data-k="${i}">${it.checked !== undefined ? `<span class="ck">${it.checked ? icon("check", "sm") : ""}</span>` : ""}${it.icon ? icon(it.icon, "sm") : ""}<span>${esc(it.label)}</span>${it.hint ? `<small>${esc(it.hint)}</small>` : ""}</button>`).join("");
  document.body.appendChild(el);
  el.querySelectorAll("[data-k]").forEach((b) => b.onclick = () => { closePops(); items[+b.dataset.k].run(); });
  placePop(el, anchor, align);
  setTimeout(() => document.addEventListener("pointerdown", function out(e) {
    if (!el.contains(e.target)) { el.remove(); document.removeEventListener("pointerdown", out, true); }
  }, true), 0);
  return el;
}

/* ═══ COMPOSER ═══════════════════════════════════════════════════════ */
const PLACEHOLDERS = [
  "Make a 15-second TikTok ad for my handmade candles from these photos, warm voiceover, “20% off this week”…",
  "Turn my product photos into a bold 9:16 promo video with captions and a ‘Shop now’ end card…",
  "Create an Amazon listing image set for wireless headphones…",
  "Design 3 Instagram posts launching our summer menu…",
  "Clone the look of linear.app for my task app “Tasklane”…",
  "Make a 15-second product teaser for a smart water bottle…",
  "Design a YouTube thumbnail for “I tried 30 days of cold showers”…",
];
function makeComposer(host, { compact = false, onSend }) {
  host.innerHTML = `
    <div class="dz-top">
      <button class="dz-attach-tile" title="Add images, videos or a logo">${icon("clip")}</button>
      <div class="dz-field"><div class="dz-atts"></div><div class="pk-field"><textarea rows="${compact ? 1 : 2}"></textarea></div></div>
    </div>
    <div class="dz-bar">
      <button class="chip round" data-a="add" title="Add files">${icon("plus")}</button>
      <button class="chip" data-a="plugins" title="Use connected apps (Drive, Notion, Shopify…)">${icon("plug")}<span class="lbl">Use plugins</span></button>
      <button class="chip design" data-a="design" title="Canto Design agent">${icon("hash")}<span class="lbl">Design</span></button>
      <button class="chip fmt" data-a="fmt" title="Format: image or video size">${icon("sliders")}<span class="lbl">Auto</span>${icon("chev", "chev")}</button>
      <button class="chip model" data-a="model" title="Model: Auto follows CantoWork's chosen model">${icon("brain")}<span class="lbl">Auto</span>${icon("chev", "chev")}</button>
      <span class="sp"></span>
      <span class="dz-hint">Shift + Enter for a new line</span>
      <button class="send" data-a="send" title="Send">${icon("up")}</button>
    </div>`;
  const ta = host.querySelector("textarea");
  if (!host.querySelector(".pk-field").contains(ta)) host.querySelector(".pk-field").appendChild(ta);
  const c = { host, ta, fmt: defaultFmt(), model: "", atts: [], busy: false, compact };
  let ph = 0;
  ta.placeholder = compact ? "Ask for a change — “faster”, “add the price”, “square version”…  @ to tag" : PLACEHOLDERS[0];
  if (!compact) setInterval(() => { if (!ta.value && document.activeElement !== ta) { ph = (ph + 1) % PLACEHOLDERS.length; ta.placeholder = PLACEHOLDERS[ph]; } }, 4200);
  c.fit = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, compact ? 200 : 260) + "px"; c.sync(); };
  c.sync = () => {
    const btn = host.querySelector("[data-a=send]");
    const running = compact && S.project && S.project.status !== "idle";
    btn.classList.toggle("stop", !!running);
    btn.innerHTML = running ? icon("stop") : icon("up");
    btn.title = running ? "Stop" : "Send";
    btn.disabled = !running && (!ta.value.trim() || c.atts.some((a) => a.busy));
  };
  c.setFmt = (f) => {
    c.fmt = f || defaultFmt();
    const chip = host.querySelector("[data-a=fmt]");
    chip.querySelector(".lbl").textContent = fmtLabel(c.fmt);
    chip.classList.toggle("set", c.fmt.kind !== "auto");
  };
  c.setModel = (id) => {
    c.model = id || "";
    const chip = host.querySelector("[data-a=model]");
    const m = S.models.find((x) => x.id === c.model);
    chip.querySelector(".lbl").textContent = m ? m.label : "Auto";
    chip.title = m ? `Model: ${m.label}${m.provider ? " · " + m.provider : ""}` : "Model: Auto follows CantoWork's chosen model";
    chip.classList.toggle("set", !!m);
  };
  c.renderAtts = () => {
    const box = host.querySelector(".dz-atts");
    box.innerHTML = c.atts.map((a, i) => `<div class="dz-att ${a.busy ? "busy" : ""}">${a.thumb ? `<img src="${esc(a.thumb)}" alt="">` : `<span class="ph">${icon(a.kind === "video" ? "video" : a.kind === "audio" ? "music" : "file", "sm")}</span>`}
      <span>${esc(a.title)}</span><button class="x" data-x="${i}" title="Remove">${icon("x")}</button></div>`).join("");
    box.querySelectorAll("[data-x]").forEach((b) => b.onclick = () => { c.atts.splice(+b.dataset.x, 1); c.renderAtts(); c.sync(); });
    c.sync();
  };
  c.addFiles = async (files) => {
    for (const file of files) {
      const a = { title: file.name.replace(/\.[^.]+$/, ""), kind: file.type.startsWith("video") ? "video" : file.type.startsWith("audio") ? "audio" : file.type.startsWith("image") ? "image" : "file",
        busy: !!S.pid && compact, file };
      if (a.kind === "image") a.thumb = URL.createObjectURL(file);
      c.atts.push(a);
      c.renderAtts();
      if (S.pid && compact) {
        try { const it = await uploadFile(S.pid, file); Object.assign(a, { id: it.id, tag: it.tag, busy: false }); }
        catch (e) { c.atts.splice(c.atts.indexOf(a), 1); toast(`Couldn't add ${file.name}: ${e.message}`, true); }
        c.renderAtts();
      }
    }
  };
  c.clear = () => { ta.value = ""; c.atts = []; c.renderAtts(); c.fit(); };
  c.pk = window.PromptKit?.attach(ta, { apps: appMentions, files: async (q) => canvasMentions(q) });
  const send = () => {
    const running = compact && S.project && S.project.status !== "idle";
    if (running) { stopRun(); return; }
    const text = ta.value.trim();
    if (!text || c.atts.some((a) => a.busy)) return;
    onSend(c, text);
  };
  host.querySelector("[data-a=send]").onclick = send;
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !document.querySelector(".pk-menu.on")) { e.preventDefault(); send(); }
  });
  ta.addEventListener("input", c.fit);
  ta.addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) { e.preventDefault(); c.addFiles(files); }
  });
  const pick = () => { const fi = $("file-input"); fi.onchange = () => { c.addFiles([...fi.files]); fi.value = ""; }; fi.click(); };
  host.querySelector(".dz-attach-tile").onclick = pick;
  host.querySelector("[data-a=add]").onclick = pick;
  host.querySelector("[data-a=fmt]").onclick = (e) => openFormat(e.currentTarget, c);
  host.querySelector("[data-a=model]").onclick = (e) => openModelMenu(e.currentTarget, c);
  host.querySelector("[data-a=plugins]").onclick = (e) => pluginsMenu(e.currentTarget, c);
  host.querySelector("[data-a=design]").onclick = (e) => menu(e.currentTarget, [
    { head: "Promo video" },
    { icon: "film", label: "Try a different style", run: () => insertText(c, "Make another version in a different style: ") },
    { icon: "resize", label: "Make another size", run: () => insertText(c, "Also make a version for ") },
    { icon: "mic", label: "Change the voiceover", run: () => insertText(c, "Change the voiceover: ") },
    { icon: "edit", label: "Change the words or offer", run: () => insertText(c, "Change the on-screen text: ") },
    "-", { head: "Canto Design can also" },
    { icon: "image", label: "Generate images & product shots", run: () => insertText(c, "Generate ") },
    { icon: "layout", label: "Design ads, posts & posters", run: () => insertText(c, "Design ") },
    { icon: "globe", label: "Build or clone a website", run: () => insertText(c, "Build a website for ") },
    { icon: "film", label: "Make a motion video", run: () => insertText(c, "Make a 15-second video about ") },
    { icon: "rec", label: "Record an app for a launch video", run: () => insertText(c, "Open my app ") },
    { icon: "mic", label: "Write & record a voiceover", run: () => insertText(c, "Record a voiceover: ") },
  ]);
  // drag & drop
  ["dragenter", "dragover"].forEach((ev) => host.addEventListener(ev, (e) => { if (e.dataTransfer?.types?.includes("Files")) { e.preventDefault(); host.classList.add("dropping"); } }));
  ["dragleave", "drop"].forEach((ev) => host.addEventListener(ev, () => host.classList.remove("dropping")));
  host.addEventListener("drop", (e) => { if (e.dataTransfer?.files?.length) { e.preventDefault(); c.addFiles([...e.dataTransfer.files]); } });
  c.fit();
  return c;
}
async function openModelMenu(anchor, c) {
  if (!S.models.length) await loadProviders();
  const auto = S.models.find((x) => x.id === S.defaultModel);
  const items = [{ head: "Model" },
    { label: "Auto", hint: auto ? `Follows CantoWork · ${auto.label}` : "Follows CantoWork's model", checked: !c.model, run: () => pickModel(c, "") }];
  let group = null;
  for (const m of S.models) {  // grouped under each provider's name
    if (m.provider !== group) { group = m.provider; items.push("-", { head: group || "Other" }); }
    items.push({ label: m.label, checked: m.id === c.model, run: () => pickModel(c, m.id) });
  }
  if (!S.models.length) items.push({ head: "No models connected — add a key in Settings → Providers" });
  menu(anchor, items).classList.add("models");
}
async function pickModel(c, id) {
  const prev = c.model;
  c.setModel(id);
  if (!c.compact || !S.pid) return;  // a new project takes it when it's created
  try {
    const p = await api(`/api/design/projects/${S.pid}`, { method: "PATCH", body: JSON.stringify({ model: id }) });
    if (S.project) S.project.model = p.model;
  } catch (e) { c.setModel(prev); toast(e.message, true); }
}
function insertText(c, text) { c.ta.value = text + c.ta.value; c.ta.focus(); c.ta.setSelectionRange(text.length, text.length); c.fit(); }
let _apps = null;
function appMentions() {
  _apps = _apps || api("/api/plugins").then((d) => {
    const conn = d.connected || {};
    return (d.plugins || []).map((p) => ({ slug: p.slug, token: String(p.name || p.slug).replace(/[^\w]/g, ""), label: p.name || p.slug,
      logo: p.logo, connected: !!conn[p.slug], sub: conn[p.slug] ? "Connected" : "Not connected" }));
  }).catch((e) => { _apps = null; throw e; });
  return _apps;
}
function canvasMentions(q) {
  q = (q || "").toLowerCase();
  return [...S.items.values()].filter((it) => it.status === "ready" && it.tag && (!q || it.tag.startsWith(q) || (it.title || "").toLowerCase().includes(q)))
    .slice(-8).reverse().map((it) => ({ path: it.tag, dir: false }));
}
async function pluginsMenu(anchor, c) {
  let apps = [];
  try { apps = (await appMentions()).filter((a) => a.connected); } catch { /* offline */ }
  menu(anchor, [
    { head: apps.length ? "Connected apps — tag one to use it" : "No apps connected yet" },
    ...apps.slice(0, 8).map((a) => ({ icon: "plug", label: a.label, run: () => { insertText(c, `@${a.token} `); } })),
    ...(apps.length ? ["-"] : []),
    { icon: "open", label: "Connect apps in Plugins", run: () => parent !== window ? parent.postMessage({ type: "cw:open", page: "plugins" }, "*") : window.open("plugins.html") },
  ]);
}

/* ═══ LANDING ════════════════════════════════════════════════════════ */
const IDEAS = {
  "Promo videos": [
    { t: "TikTok product ad", d: "15s · 9:16 · voiceover", p: "Make a 15-second TikTok / Reels ad for my product from the photos I attached: a scroll-stopping hook, 3 benefits, the price, and a ‘Shop now’ end card. Bold, punchy style, warm voiceover, big captions, upbeat music. Also give me a post caption with hashtags.",
      f: { kind: "video", width: 1080, height: 1920, ratio: "9:16", duration: 15 }, a: { l: "video", bg: "#0b0b0f", fg: "#ffffff", ac: "#d7ff3a", hl: "Ice cold.<br>24 hours." } },
    { t: "Every size at once", d: "9:16 + 4:5 + 1:1", p: "Make a 15-second promo video for my product (photos attached) in three sizes: 9:16 for TikTok/Reels/Shorts, 4:5 for the Instagram feed and 1:1 square. Same script and voiceover, re-composed for each shape. Clean, premium style.",
      f: { kind: "video", width: 1080, height: 1920, ratio: "9:16", duration: 15 }, a: { l: "video", bg: "linear-gradient(180deg,#f7f7f5,#e9e7e1)", fg: "#1d1d22", ac: "#1d1d22", hl: "Made to last." } },
    { t: "Creator-style review", d: "30s · UGC look", p: "Make a 30-second creator-style (UGC) video reviewing my product from the attached photos: a casual hook like ‘ok this changed my mornings’, lowercase captions, quick zooms, friendly voiceover, honest tone, ‘link in bio’ ending.",
      f: { kind: "video", width: 1080, height: 1920, ratio: "9:16", duration: 30 }, a: { l: "video", bg: "linear-gradient(160deg,#3b2b22,#8a6a52)", fg: "#ffffff", ac: "#ffffff", hl: "ok this changed my mornings" } },
    { t: "Sale announcement", d: "6s · bumper", p: "Make a 6-second bumper video announcing our weekend sale: 30% off everything, product photo attached, huge kinetic ‘30% OFF’, ends with ‘Shop now’. No voiceover, punchy music.",
      f: { kind: "video", width: 1080, height: 1920, ratio: "9:16", duration: 6 }, a: { l: "stat", bg: "#c81d25", fg: "#fff3e6", ac: "#ffffff", big: "30%", hl: "Weekend sale", sub: "Every product", cta: "Shop now" } },
  ],
  "Social posts": [
    { t: "Product launch post", d: "Instagram · 4:5", p: "Design an Instagram post launching our new oat-milk cold brew “Midnight Oat”. Playful, bold, warm colours, with a price badge ($4.50) and a ‘Try it today’ CTA.",
      f: { kind: "image", width: 1080, height: 1350, ratio: "4:5" }, a: { l: "poster", bg: "#ffb23f", fg: "#2a160a", ac: "#2a160a", tag: "NEW", hl: "Midnight<br>Oat", sub: "Cold brew, reimagined", cta: "Try it today", orb: "#ff6b3d" } },
    { t: "Carousel cover", d: "Instagram · 1:1", p: "Design the cover slide of an Instagram carousel: “5 money habits that changed my 20s”. Clean editorial look, serif headline, cream and forest green.",
      f: { kind: "image", width: 1080, height: 1080, ratio: "1:1" }, a: { l: "poster", bg: "#f3eadb", fg: "#1f3b2d", ac: "#1f3b2d", tag: "SWIPE →", hl: "5 money habits that changed my 20s", serif: 1, sub: "A thread for the curious" } },
    { t: "Story giveaway", d: "Story · 9:16", p: "Design an Instagram story for a skincare giveaway: win our full glow kit. Soft gradients, product hero image, countdown ‘ends Sunday’.",
      f: { kind: "image", width: 1080, height: 1920, ratio: "9:16" }, a: { l: "poster", bg: "linear-gradient(160deg,#ffd6e0,#c9b6ff)", fg: "#3b1d4a", ac: "#3b1d4a", tag: "GIVEAWAY", hl: "Win the glow kit", sub: "Ends Sunday · tap to enter", orb: "#ffffff" } },
    { t: "Quote card", d: "LinkedIn · 1.91:1", p: "Design a LinkedIn quote card with this quote from our CEO: “Ship small, learn fast, never stop.” Minimal, confident, our brand purple.",
      f: { kind: "image", width: 1200, height: 627 }, a: { l: "poster", bg: "#16161b", fg: "#ffffff", ac: "#8b7fff", hl: "“Ship small, learn fast, never stop.”", serif: 1, sub: "— Maya Chen, CEO" } },
  ],
  "Ads": [
    { t: "Black Friday ad set", d: "1:1 + story + banner", p: "Create a Black Friday ad set for our sneaker store: 40% off everything. Make a 1080x1080 feed ad, then a 1080x1920 story and a 728x90 banner version.",
      f: { kind: "image", width: 1080, height: 1080, ratio: "1:1" }, a: { l: "stat", bg: "#0b0b0f", fg: "#ffffff", ac: "#d7ff3a", big: "40%", hl: "Black Friday", sub: "Every pair. This weekend.", cta: "Shop now" } },
    { t: "SaaS LinkedIn ad", d: "LinkedIn · 1200×627", p: "Design a LinkedIn ad for a B2B invoicing app: ‘Get paid 2x faster’. Show a clean product UI card, trustworthy blue, logos strip.",
      f: { kind: "image", width: 1200, height: 627 }, a: { l: "ui", bg: "#eaf1ff", fg: "#0d2a6b", ac: "#2f6bff", hl: "Get paid 2× faster" } },
    { t: "App install ad", d: "Story · 9:16", p: "Design a vertical app install ad for a meditation app ‘Still’: calm night sky, phone mockup, ‘Sleep better tonight’, App Store badge.",
      f: { kind: "image", width: 1080, height: 1920, ratio: "9:16" }, a: { l: "ui", bg: "linear-gradient(180deg,#0f1638,#2b2f6e)", fg: "#ffffff", ac: "#9fb1ff", hl: "Sleep better tonight", card: "rgba(255,255,255,0.12)" } },
    { t: "Restaurant promo", d: "Facebook · 1:1", p: "Design a Facebook ad for a ramen shop’s new spicy miso bowl. Mouth-watering food photo, bold red and black, ‘Only $12 this week’.",
      f: { kind: "image", width: 1080, height: 1080, ratio: "1:1" }, a: { l: "poster", bg: "#c81d25", fg: "#fff3e6", ac: "#111", tag: "THIS WEEK", hl: "Spicy miso. $12.", sub: "Kōji Ramen · Downtown", orb: "#ff8a3d" } },
  ],
  "Product images": [
    { t: "Amazon listing set", d: "2000×2000 · 5 images", p: "Create an Amazon listing image set for wireless noise-cancelling headphones: a pure-white main image, a lifestyle shot, a features infographic, a size/specs image and a ‘what’s in the box’ image.",
      f: { kind: "image", width: 2000, height: 2000, ratio: "1:1" }, a: { l: "product", bg: "#ffffff", fg: "#16161b", ac: "#1d1d22", hl: "Main image", sub: "Pure white · 85% fill" } },
    { t: "Lifestyle scene", d: "4:5 · photoreal", p: "Generate a photoreal lifestyle scene for a ceramic pour-over coffee set on a sunlit kitchen counter, morning light, linen and plants.",
      f: { kind: "image", width: 1080, height: 1350, ratio: "4:5" }, a: { l: "product", bg: "linear-gradient(160deg,#f7e8d4,#e8d2b8)", fg: "#4a2f1d", ac: "#c08a5b", hl: "Sunlit kitchen", sub: "Photoreal scene" } },
    { t: "Feature infographic", d: "1:1 · callouts", p: "Design a product infographic for a smart water bottle with 4 feature callouts (tracks intake, glows to remind you, 24h cold, app sync).",
      f: { kind: "image", width: 1080, height: 1080, ratio: "1:1" }, a: { l: "stat", bg: "#e8f7f2", fg: "#08392b", ac: "#13a36f", big: "24h", hl: "Ice cold", sub: "4 smart features" } },
    { t: "Packaging mockup", d: "Studio · 3:2", p: "Generate a premium packaging mockup for a tea brand ‘Kumo’: matte box, embossed logo, soft studio shadows, sage and gold.",
      f: { kind: "image", width: 1620, height: 1080, ratio: "3:2" }, a: { l: "product", bg: "#dfe6d8", fg: "#2e3a28", ac: "#b8924a", hl: "Kumo tea", sub: "Packaging mockup" } },
  ],
  "Posters": [
    { t: "Event poster", d: "A3 · print", p: "Design an A3 poster for a jazz night ‘Blue Hour’ on Friday 14 Nov at The Loft, 8pm. Retro Blue Note style typography, deep blue and cream.",
      f: { kind: "image", width: 2480, height: 3508 }, a: { l: "poster", bg: "#163a7a", fg: "#f4ead5", ac: "#f4ead5", tag: "FRI 14 NOV", hl: "Blue Hour", serif: 1, sub: "Jazz at The Loft · 8pm", orb: "#2c5fbf" } },
    { t: "Conference speaker", d: "4:5 · series", p: "Design a speaker announcement card for ‘Build Summit 2026’: speaker photo area, name, talk title, date. Futuristic, gradient mesh.",
      f: { kind: "image", width: 1080, height: 1350, ratio: "4:5" }, a: { l: "poster", bg: "linear-gradient(140deg,#14002e,#4b16ff 60%,#00d4ff)", fg: "#ffffff", ac: "#ffffff", tag: "SPEAKER", hl: "Build Summit ’26", sub: "Nov 21 · Lisbon" } },
    { t: "Sale flyer", d: "A4 · print", p: "Design a printable A4 flyer for a bakery’s grand opening: free croissant for the first 50 customers, address and hours, warm and charming.",
      f: { kind: "image", width: 2480, height: 3508 }, a: { l: "poster", bg: "#fff1db", fg: "#5a2e14", ac: "#d9652b", tag: "GRAND OPENING", hl: "Free croissant", serif: 1, sub: "First 50 guests · Sat 9am" } },
    { t: "Movie-style poster", d: "2:3 · cinematic", p: "Design a cinematic movie-style poster for my short film ‘Last Light’: lone figure on a cliff at dusk, dramatic type, credits block.",
      f: { kind: "image", width: 1080, height: 1620, ratio: "2:3" }, a: { l: "poster", bg: "linear-gradient(180deg,#1b0f2e,#e2563b 85%)", fg: "#fff", ac: "#fff", hl: "LAST LIGHT", sub: "A short film", orb: "#ffb15c" } },
  ],
  "Websites": [
    { t: "Clone a website’s look", d: "Capture → rebuild", p: "Clone the design of linear.app for my project-management app “Tasklane” — same layout and feel, my own name and copy.",
      f: { kind: "auto" }, a: { l: "ui", bg: "#08090a", fg: "#f7f8f8", ac: "#5e6ad2", hl: "Clone a look", card: "#16171a" } },
    { t: "Landing page", d: "Responsive · 1 page", p: "Design and build a landing page for an AI note-taking app ‘Muse’: hero with product shot, features, testimonials, pricing, FAQ. Light, premium, Apple-like.",
      f: { kind: "auto" }, a: { l: "ui", bg: "#f5f5f7", fg: "#1d1d1f", ac: "#0071e3", hl: "Landing page" } },
    { t: "Restaurant site", d: "Menu · booking", p: "Build a website for an Italian trattoria ‘Nonna Rosa’: hero food photography, menu section, story, gallery, reservation CTA, map & hours.",
      f: { kind: "auto" }, a: { l: "ui", bg: "#2b1a12", fg: "#f6e7d4", ac: "#c2410c", hl: "Nonna Rosa", card: "#f6e7d4" } },
    { t: "Portfolio", d: "Creative · bold", p: "Build a bold portfolio site for a motion designer: big kinetic headline, project grid, about, contact. Black and acid green.",
      f: { kind: "auto" }, a: { l: "ui", bg: "#0a0a0a", fg: "#fff", ac: "#c6ff3d", hl: "Portfolio", card: "#151515" } },
  ],
  "Videos": [
    { t: "Product teaser", d: "15s · 9:16", p: "Make a 15-second vertical product teaser for a smart water bottle: punchy kinetic type, 3 features, glowing product shots, end card with CTA.",
      f: { kind: "video", width: 1080, height: 1920, ratio: "9:16", duration: 15 }, a: { l: "video", bg: "linear-gradient(160deg,#00141f,#0aa3c2)", fg: "#fff", ac: "#7ff3ff", hl: "Stay ahead" } },
    { t: "App launch video", d: "Real screen footage", p: "Open my app and record yourself using its main features, then make a 45-second launch video using only that real footage, with motion graphics, captions and a voiceover.",
      f: { kind: "video", width: 1920, height: 1080, ratio: "16:9", duration: 45 }, a: { l: "video", bg: "#16161b", fg: "#fff", ac: "#8b7fff", hl: "Launch day", ui: 1 } },
    { t: "Explainer with voiceover", d: "30s · 16:9", p: "Make a 30-second explainer video about how solar panels work, with a friendly voiceover, animated diagrams and captions.",
      f: { kind: "video", width: 1920, height: 1080, ratio: "16:9", duration: 30 }, a: { l: "video", bg: "linear-gradient(140deg,#fff3c4,#ffb347)", fg: "#3a2200", ac: "#3a2200", hl: "How solar works" } },
    { t: "Event countdown", d: "6s · 1:1", p: "Make a 6-second looping countdown animation for our webinar ‘Design Systems 101’ starting Thursday.",
      f: { kind: "video", width: 1080, height: 1080, ratio: "1:1", duration: 6 }, a: { l: "stat", bg: "#1b1035", fg: "#fff", ac: "#ff7ad9", big: "3", hl: "days to go", sub: "Design Systems 101" } },
  ],
};
function isLight(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
  if (!m) return false;
  const n = parseInt(m[1], 16);
  return (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) > 160;
}
function artHTML(a) {
  const st = `--bg:${a.bg};--fg:${a.fg};--accent:${a.ac};--on-accent:${isLight(a.ac) ? "#16161b" : "#ffffff"};--on-fg:${isLight(a.fg) ? "#16161b" : "#ffffff"};${a.card ? `--card-bg:${a.card};` : ""}`;
  const orb = a.orb ? `<span class="orb" style="width:62%;height:50%;right:-12%;top:-8%;background:${a.orb};opacity:.55"></span><span class="orb" style="width:30%;height:24%;left:-6%;top:30%;background:${a.orb};opacity:.3"></span>` : "";
  const hl = `<div class="hl ${a.serif ? "serif" : ""}">${a.hl}</div>`;
  if (a.l === "stat") return `<div class="art" style="${st}"><div class="big">${a.big}</div>${hl}${a.sub ? `<div class="sub">${a.sub}</div>` : ""}${a.cta ? `<div class="cta">${a.cta}</div>` : ""}</div>`;
  if (a.l === "ui") return `<div class="art" style="${st}"><div class="hl" style="margin-top:0;font-size:20px">${a.hl}</div><div class="ui"><i></i><i></i><i></i><i></i><i style="width:40%"></i></div></div>`;
  if (a.l === "video") return `<div class="art" style="${st}">${a.ui ? `<div class="ui" style="top:14%;bottom:30%"><i></i><i></i><i></i></div>` : `<span class="orb" style="width:70%;height:40%;left:15%;top:20%;background:${a.ac};opacity:.35;filter:blur(18px)"></span>`}<div class="play"></div>${hl}<div class="bar"></div></div>`;
  if (a.l === "product") return `<div class="art" style="${st}"><span class="obj" style="left:24%;top:16%;width:52%;height:46%;border-radius:46% 46% 40% 40%;background:radial-gradient(circle at 35% 30%,#ffffff,${a.ac} 72%);box-shadow:0 26px 30px -18px rgba(0,0,0,.45)"></span>${hl}<div class="sub">${a.sub}</div></div>`;
  return `<div class="art" style="${st}">${orb}${a.tag ? `<span class="tag">${a.tag}</span>` : ""}${hl}${a.sub ? `<div class="sub">${a.sub}</div>` : ""}${a.cta ? `<div class="cta">${a.cta}</div>` : ""}</div>`;
}
let ideaTab = "Promo videos";
function renderIdeas() {
  $("idea-tabs").innerHTML = Object.keys(IDEAS).map((k) => `<button class="idea-tab ${k === ideaTab ? "on" : ""}" role="tab" data-k="${esc(k)}">${esc(k)}</button>`).join("");
  $("idea-tabs").querySelectorAll("[data-k]").forEach((b) => b.onclick = () => { ideaTab = b.dataset.k; renderIdeas(); });
  $("idea-grid").innerHTML = IDEAS[ideaTab].map((x, i) => `<button class="idea" data-i="${i}" style="animation-delay:${i * 40}ms">
    <div class="idea-art">${artHTML(x.a)}<span class="idea-use">${icon("wand", "sm")}Use this</span></div>
    <div class="idea-meta"><b>${esc(x.t)}</b><small>${esc(x.d)}</small></div></button>`).join("");
  $("idea-grid").querySelectorAll(".idea").forEach((b) => b.onclick = () => {
    const x = IDEAS[ideaTab][+b.dataset.i];
    const c = composers.land;
    c.ta.value = x.p; c.setFmt(x.f); c.fit(); c.ta.focus();
    $("landing").scrollTo({ top: 0, behavior: "smooth" });
  });
}
async function loadProjects() {
  try { S.projects = (await api("/api/design/projects")).projects || []; } catch { S.projects = []; }
  renderRecent();
}
function renderRecent() {
  const list = S.projects;
  $("recent-wrap").classList.toggle("hidden", !list.length);
  $("recent-count").textContent = list.length ? `${list.length}` : "";
  $("recent-grid").innerHTML = list.slice(0, 12).map((p) => `<button class="proj" data-id="${p.id}">
    <div class="proj-cover">${p.cover ? `<img src="${esc(media(p.cover))}" alt="" loading="lazy">` : `<span class="none">${icon("layout")}</span>`}</div>
    <div class="proj-meta"><div><b>${esc(p.title)}</b><small>${p.items} item${p.items === 1 ? "" : "s"} · ${ago(p.updated)}</small></div>
    ${p.status !== "idle" ? `<span class="live-dot" title="Working"></span>` : `<span class="icon-btn proj-del" data-del="${p.id}" title="Delete project">${icon("trash", "sm")}</span>`}</div></button>`).join("");
  $("recent-grid").querySelectorAll(".proj").forEach((b) => b.onclick = (e) => {
    const del = e.target.closest("[data-del]");
    if (del) { e.stopPropagation(); deleteProject(del.dataset.del); return; }
    go(`#/p/${b.dataset.id}`);
  });
}
async function deleteProject(pid) {
  const p = S.projects.find((x) => x.id === pid);
  if (!confirm(`Delete “${p?.title || "this project"}” and everything on its canvas?`)) return;
  try { await api(`/api/design/projects/${pid}`, { method: "DELETE" }); S.projects = S.projects.filter((x) => x.id !== pid); renderRecent(); }
  catch (e) { toast(e.message, true); }
}
async function loadProviders() {
  try {
    const meta = await api("/api/design/meta");
    S.providers = meta.providers;
    S.models = meta.models || [];
    S.defaultModel = meta.default_model || "";
  } catch { return; }
  const img = S.providers.image || [], voice = S.providers.voice || [];
  const name = { nvidia: "NVIDIA FLUX", pollinations: "Pollinations", fish: "Fish Audio S2.1", gemini: "Gemini voice", edge: "Edge voice" };
  $("land-providers").innerHTML = [
    `<span><i class="${img.length ? "" : "off"}"></i>Images · ${img.length ? esc(name[img[0]]) : "add an NVIDIA key in Providers"}</span>`,
    `<span><i></i>Videos · HyperFrames</span>`,
    `<span><i></i>Voice · ${esc(name[voice[0]] || "Edge voice")}</span>`,
  ].join("");
}

/* ═══ ROUTER ═════════════════════════════════════════════════════════ */
function go(hash) { if (location.hash !== hash) location.hash = hash; else route(); }
function route() {
  const m = location.hash.match(/^#\/p\/([\w-]+)/);
  closePops(); closeLightbox();
  if (m) return openProject(m[1]);
  S.pid = null; S.project = null;
  $("work").classList.add("hidden");
  $("landing").classList.remove("hidden");
  loadProjects();
  setTimeout(() => (window.pvFocus ? pvFocus() : composers.land.ta.focus()), 60);
}
window.addEventListener("hashchange", route);

async function sendFromLanding(c, text) {
  const btn = c.host.querySelector("[data-a=send]");
  btn.disabled = true;
  try {
    const p = await post("/api/design/projects", { fmt: c.fmt, model: c.model });
    const atts = [];
    for (const a of c.atts) {
      try { const it = await uploadFile(p.id, a.file); atts.push({ id: it.id, tag: it.tag, kind: it.kind, title: it.title, thumb: it.kind === "image" ? it.src : it.thumb }); }
      catch (e) { toast(`Couldn't add ${a.title}: ${e.message}`, true); }
    }
    await post(`/api/design/projects/${p.id}/messages`, { text, fmt: c.fmt, atts });
    c.clear();
    composers.work.setFmt(c.fmt);
    composers.work.setModel(c.model);
    go(`#/p/${p.id}`);
  } catch (e) { toast(`Couldn't start: ${e.message}`, true); }
  btn.disabled = false; c.sync();
}
async function uploadFile(pid, file) {
  const r = await fetch(`${API}/api/design/projects/${pid}/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.error) throw new Error(d.error || `${r.status}`);
  upsertItem(d);
  return d;
}

/* ═══ WORKSPACE ══════════════════════════════════════════════════════ */
async function openProject(pid) {
  $("landing").classList.add("hidden");
  $("work").classList.remove("hidden");
  if (S.pid !== pid) {
    S.pid = pid; S.items.clear(); S.sel.clear(); S.messages = [];
    $("world").innerHTML = ""; $("thread-inner").innerHTML = "";
    S.follow = true;
  }
  let v;
  try { v = await api(`/api/design/projects/${pid}`); }
  catch (e) { toast("That project couldn't be opened.", true); go("#/"); return; }
  if (S.pid !== pid) return;
  S.project = v;
  $("cp-title").value = v.title;
  composers.work.setFmt(v.fmt && v.fmt.kind ? v.fmt : defaultFmt());
  composers.work.setModel(v.model || "");
  S.messages = v.messages || [];
  renderThread();
  for (const it of v.items || []) upsertItem(it, false);
  renderStatus();
  updateEmpty();
  fitAll(false);
  composers.work.sync();
  setTimeout(() => composers.work.ta.focus(), 80);
}
function renderStatus() {
  const st = S.project?.status || "idle";
  const el = $("cp-status");
  el.className = "cp-status" + (st !== "idle" ? " on" : "") + (st === "waiting" ? " wait" : "");
  el.innerHTML = st === "waiting" ? "<i></i>Needs you" : st === "working" ? "<i></i>Working" : "";
  composers.work.sync();
}
async function sendFromWork(c, text) {
  const refs = [...new Set([...(text.match(/@([\w-]+)/g) || []).map((t) => t.slice(1).toLowerCase())
    .map((tag) => [...S.items.values()].find((i) => (i.tag || "").toLowerCase() === tag)?.id).filter(Boolean)])];
  const atts = c.atts.filter((a) => a.id).map((a) => ({ id: a.id, tag: a.tag, kind: a.kind, title: a.title, thumb: a.thumb && !a.thumb.startsWith("blob:") ? a.thumb : "" }));
  const prevText = text;
  c.clear();
  try {
    await post(`/api/design/projects/${S.pid}/messages`, { text, fmt: c.fmt, refs, atts });
    S.follow = true;
  } catch (e) { c.ta.value = prevText; c.fit(); toast(e.message, true); }
}
async function stopRun() {
  try { await post(`/api/design/projects/${S.pid}/stop`); } catch (e) { toast(e.message, true); }
}

/* ── thread ── */
const STEP_ICON = { generate_image: "image", design_graphic: "layout", design_website: "globe", capture_website: "eye", create_video: "film", edit_item: "edit",
  resize_design: "resize", make_voiceover: "mic", record_screen: "rec", review_design: "eye", default_web_search: "search", browser_use: "globe", browser_control: "globe",
  control_computer: "monitor", open_app: "monitor", run_command: "terminal", run_python: "terminal", use_plugin: "plug", stock_media: "film", image_helper: "eye",
  ask_user: "at", set_brand: "palette", remember: "brain", add_to_canvas: "upload" };
function renderThread() {
  const box = $("thread-inner");
  box.innerHTML = "";
  if (!S.messages.length) {
    box.innerHTML = `<div class="m agent"><div class="m-av">${icon("sparkle")}</div><div class="m-body"><div class="m-name">Canto Design</div>
      <div class="md"><p>Tell me what you'd like to make — an ad, a post, a website, a video. I'll put everything on the canvas.</p></div></div></div>`;
  }
  for (const m of S.messages) box.appendChild(msgEl(m));
  scrollThread(true);
}
function upsertMsg(m) {
  const i = S.messages.findIndex((x) => x.id === m.id);
  if (i >= 0) S.messages[i] = m; else S.messages.push(m);
  const box = $("thread-inner");
  if (S.messages.length === 1 && box.querySelector(".m.agent:not([data-id])")) box.innerHTML = "";
  const old = box.querySelector(`[data-id="${m.id}"]`);
  const el = msgEl(m, old);
  if (old) { if (old !== el) old.replaceWith(el); }
  else { const near = isNearBottom(); box.appendChild(el); if (near || m.from === "user") scrollThread(); }
  if (m.kind === "text" && m.from === "agent") refreshResults();
}
function isNearBottom() { const t = $("thread"); return t.scrollHeight - t.scrollTop - t.clientHeight < 140; }
function scrollThread(instant) { const t = $("thread"); requestAnimationFrame(() => t.scrollTo({ top: t.scrollHeight, behavior: instant ? "auto" : "smooth" })); }
function highlightTags(text) {
  return esc(text).replace(/(^|\s)@([\w-]+)/g, (all, sp, tag) => `${sp}<span class="at">@${tag}</span>`);
}
function msgEl(m, old) {
  if (m.kind === "work") return workEl(m, old);
  if (m.kind === "question" || m.kind === "approval") return cardEl(m, old);
  const el = document.createElement("div");
  el.dataset.id = m.id;
  if (m.from === "user") {
    el.className = "m user";
    const atts = (m.atts || []).filter((a) => a.thumb).map((a) => `<img src="${esc(media(a.thumb))}" alt="${esc(a.title)}" data-focus="${esc(a.id)}">`).join("");
    el.innerHTML = `${m.fmt && m.fmt.kind && m.fmt.kind !== "auto" ? `<div class="m-fmt">${icon(m.fmt.kind === "video" ? "video" : "image")}${esc(fmtLabel(m.fmt))}</div>` : ""}
      ${atts ? `<div class="m-atts">${atts}</div>` : ""}<div class="bubble">${highlightTags(m.text)}</div>`;
  } else {
    el.className = "m agent";
    el.innerHTML = `<div class="m-av">${icon("sparkle")}</div><div class="m-body"><div class="m-name">Canto Design<time>${clock(m.ts)}</time></div>
      <div class="md">${window.CantoMd ? CantoMd.render(m.text || "") : esc(m.text)}</div><div class="results"></div></div>`;
    fillResults(el, m);
  }
  el.querySelectorAll("[data-focus]").forEach((x) => x.onclick = () => focusItem(x.dataset.focus));
  return el;
}
function runFor(m) {
  const i = S.messages.findIndex((x) => x.id === m.id);
  for (let j = i - 1; j >= 0; j--) {
    if (S.messages[j].kind === "work") return S.messages[j].id;
    if (S.messages[j].from === "user") break;
  }
  return null;
}
function fillResults(el, m) {
  const box = el.querySelector(".results");
  if (!box) return;
  const run = runFor(m);
  const its = run ? [...S.items.values()].filter((it) => it.run === run && it.status === "ready") : [];
  box.innerHTML = its.slice(0, 12).map((it) => {
    const th = it.thumb || (["image", "design", "reference"].includes(it.kind) ? it.src : "");
    const k = { video: "film", recording: "rec", audio: "music", website: "globe" }[it.kind];
    return `<button class="res" data-focus="${it.id}" title="${esc(it.title)}">${th ? `<img src="${esc(media(th))}" alt="">` : ""}${k ? `<span class="k ${th ? "on-media" : ""}">${icon(k, "sm")}</span>` : ""}</button>`;
  }).join("");
  box.querySelectorAll("[data-focus]").forEach((x) => x.onclick = () => focusItem(x.dataset.focus));
}
function refreshResults() {
  $("thread-inner").querySelectorAll(".m.agent[data-id]").forEach((el) => {
    const m = S.messages.find((x) => x.id === el.dataset.id);
    if (m) fillResults(el, m);
  });
}
function workEl(m, old) {
  const el = old && old.classList.contains("act") ? old : document.createElement("div");
  const wasOpen = el.classList.contains("open");
  el.className = "act" + (m.status !== "running" ? " done" : "") + (wasOpen ? " open" : "");
  el.dataset.id = m.id;
  const n = (m.steps || []).length;
  const dur = m.ended && m.started ? Math.max(1, Math.round(m.ended - m.started)) : 0;
  const head = m.status === "running"
    ? `<span class="shimmer">${esc(m.steps?.length ? m.steps[m.steps.length - 1].label.split(" · ")[0] + "…" : "Thinking…")}</span>`
    : `${m.status === "stopped" ? "Stopped" : m.status === "error" ? "Hit a problem" : "Worked"}${dur ? ` for ${dur >= 60 ? `${Math.floor(dur / 60)}m ${dur % 60}s` : `${dur}s`}` : ""}${n ? ` · ${n} step${n === 1 ? "" : "s"}` : ""}${icon("chevr", "chev")}`;
  const steps = (m.steps || []).map((s) => `<div class="step ${s.status}"><span class="step-ico">${icon(STEP_ICON[s.tool] || "sparkle")}</span>
    <div><div class="step-label">${esc(s.label)}</div>${s.detail ? `<div class="step-detail">${esc(s.detail)}</div>` : ""}</div></div>`).join("");
  const wait = m.waiting ? `<div class="act-wait">Waiting for the AI models — ${esc(m.waiting.reason || "busy")}. I'll continue automatically.</div>` : "";
  el.innerHTML = `<button class="act-head">${head}</button><div class="act-steps">${steps}</div>${wait}`;
  el.querySelector(".act-head").onclick = () => { if (m.status !== "running") el.classList.toggle("open"); };
  return el;
}
function cardEl(m, old) {
  const el = document.createElement("div");
  el.className = "m-card";
  el.dataset.id = m.id;
  const c = m.card || {};
  if (m.kind === "question") {
    if (m.status === "waiting" && window.PromptKit) {
      if (old && old.querySelector(".pk-ask") && !old.querySelector(".sent")) return old;
      el.appendChild(PromptKit.askCard({ title: c.title, questions: c.questions || [] }, {
        who: "Canto Design", md: (t) => (window.CantoMd ? CantoMd.render(t) : esc(t)),
        onSubmit: (val) => answerCard(c.id, val), onSkip: () => answerCard(c.id, { skipped: true }),
      }));
    } else {
      const ans = summarizeAnswer(c, m.answer);
      el.innerHTML = `<div class="approve done"><div class="approve-head">${icon("at")}${esc(c.title || c.questions?.[0]?.question || "Question")}</div>
        <div class="verdict">${m.status === "expired" ? "This question expired." : esc(ans || "Answered")}</div></div>`;
    }
    return el;
  }
  const done = m.status !== "waiting";
  const choice = m.answer?.choice;
  el.innerHTML = `<div class="approve ${done ? "done" : ""}"><div class="approve-head">${icon("shield")}${esc(c.title || "Allow this?")}</div>
    ${c.detail ? `<pre>${esc(c.detail)}</pre>` : ""}
    <div class="approve-btns"><button class="cw-btn sm" data-c="allow">Allow</button><button class="cw-btn sm secondary" data-c="always">Always allow here</button><button class="cw-btn sm ghost" data-c="deny">Don't allow</button></div>
    ${done ? `<div class="verdict">${m.status === "expired" ? "Expired" : choice === "deny" ? "You didn't allow this." : "Allowed."}</div>` : ""}</div>`;
  el.querySelectorAll("[data-c]").forEach((b) => b.onclick = () => answerCard(c.id, { choice: b.dataset.c }));
  return el;
}
function summarizeAnswer(c, a) {
  if (!a) return "";
  if (a.skipped) return "Skipped";
  try { return window.PromptKit?.answerSummary ? PromptKit.answerSummary(c, a) : ""; } catch { return ""; }
}
async function answerCard(cid, value) {
  try { await post(`/api/design/cards/${cid}`, value); } catch (e) { toast(e.message, true); }
}

/* ═══ CANVAS ═════════════════════════════════════════════════════════ */
const world = () => $("world");
function applyCam(anim) {
  const w = world();
  w.classList.toggle("anim", !!anim);
  w.style.transform = `translate(${S.cam.x}px, ${S.cam.y}px) scale(${S.cam.z})`;
  w.style.setProperty("--iz", String(1 / S.cam.z));
  w.classList.toggle("tiny", S.cam.z < 0.12);
  w.classList.toggle("small", S.cam.z >= 0.12 && S.cam.z < 0.3);
  const cv = $("canvas");
  let g = 22 * S.cam.z;
  while (g < 14) g *= 2;
  cv.style.backgroundSize = `${g}px ${g}px`;
  cv.style.backgroundPosition = `${S.cam.x}px ${S.cam.y}px`;
  $("zoom-val").textContent = Math.round(S.cam.z * 100) + "%";
  if (anim) setTimeout(() => w.classList.remove("anim"), 600);
  positionSelbar();
  saveView();
}
function setCam(c, anim = true) { S.cam = { x: c.x, y: c.y, z: clamp(c.z, 0.04, 4) }; applyCam(anim); }
let _viewT = 0;
function saveView() {
  clearTimeout(_viewT);
  if (!S.pid) return;
  _viewT = setTimeout(() => api(`/api/design/projects/${S.pid}`, { method: "PATCH", body: JSON.stringify({ view: S.cam }) }).catch(() => {}), 900);
}
function zoomAt(f, sx, sy, anim = false) {
  const z = clamp(S.cam.z * f, 0.04, 4);
  const wx = (sx - S.cam.x) / S.cam.z, wy = (sy - S.cam.y) / S.cam.z;
  setCam({ x: sx - wx * z, y: sy - wy * z, z }, anim);
}
function bounds(items) {
  if (!items.length) return null;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const it of items) { x0 = Math.min(x0, it.x); y0 = Math.min(y0, it.y - 30); x1 = Math.max(x1, it.x + it.w); y1 = Math.max(y1, it.y + it.h); }
  return { x0, y0, x1, y1 };
}
function fitTo(items, anim = true, maxZ = 1) {
  const b = bounds(items);
  const cv = $("canvas").getBoundingClientRect();
  if (!b) { setCam({ x: cv.width / 2 - 200, y: 120, z: 0.6 }, anim); return; }
  const padL = 90, pad = 60;
  const z = clamp(Math.min((cv.width - padL - pad) / (b.x1 - b.x0), (cv.height - pad * 2 - 40) / (b.y1 - b.y0)), 0.05, maxZ);
  const cx = (b.x0 + b.x1) / 2, cy = (b.y0 + b.y1) / 2;
  setCam({ x: padL + (cv.width - padL - pad) / 2 - cx * z, y: cv.height / 2 - cy * z + 10, z }, anim);
}
const fitAll = (anim = true) => fitTo([...S.items.values()], anim);
function fitLatest(anim = true) {
  const items = [...S.items.values()];
  if (!items.length) return;
  const run = items[items.length - 1].run;
  const group = run ? items.filter((i) => i.run === run) : items.slice(-4);
  fitTo(group, anim, 1);
}
function focusItem(id) {
  const it = S.items.get(id);
  if (!it) return;
  S.follow = false;
  fitTo([it], true, 1.2);
  select([id]);
}
function updateEmpty() { $("canvas-empty").classList.toggle("gone", S.items.size > 0); }

/* items */
const KIND_ICON = { image: "image", design: "layout", website: "globe", video: "film", recording: "rec", audio: "music", reference: "eye", file: "file" };
function upsertItem(it, live = true) {
  if (S.pid && it.pid && it.pid !== S.pid) return;
  const prev = S.items.get(it.id);
  S.items.set(it.id, it);
  let el = world().querySelector(`[data-item="${it.id}"]`);
  const fresh = !el;
  if (!el) {
    el = document.createElement("div");
    el.dataset.item = it.id;
    world().appendChild(el);
  }
  el.className = `item k-${it.kind}` + (S.sel.has(it.id) ? " sel" : "") + (live && (fresh || prev?.status !== it.status) && it.status === "ready" ? " fresh" : "");
  Object.assign(el.style, { left: it.x + "px", top: it.y + "px", width: it.w + "px", height: it.h + "px" });
  const sig = `${it.status}|${it.src}|${it.thumb}|${it.title}|${it.error || ""}|${it.w}x${it.h}`;
  if (el.dataset.sig !== sig) { el.dataset.sig = sig; el.innerHTML = itemHTML(it); wireItem(el, it); }
  else if (it.status === "pending") {
    const bar = el.querySelector(".pbar i");
    if (bar) bar.style.width = (it.progress || 0) + "%";
    const lbl = el.querySelector(".item-pending span");
    if (lbl) lbl.textContent = pendingLabel(it);
  }
  updateEmpty();
  if (live && fresh && S.follow && Date.now() - S.lastInteract > 4000) setTimeout(() => fitLatest(true), 60);
  if (live && it.status === "ready" && prev?.status !== "ready") refreshResults();
  if (S.sel.has(it.id)) positionSelbar();
}
function pendingLabel(it) {
  if (it.stage) return it.stage + (it.progress ? ` · ${Math.round(it.progress)}%` : "");
  return { image: "Generating image", design: "Designing layout", website: "Building the site", video: "Producing video", reference: "Capturing the site", audio: "Recording voice" }[it.kind] || "Working";
}
function itemHTML(it) {
  const size = it.width ? `${it.width}×${it.height}` : "";
  const dur = it.meta?.duration ? secs(it.meta.duration) : "";
  const label = `<div class="item-label"><span class="tag">@${esc(it.tag || "")}</span><b>${esc(it.title)}</b><small>${esc(it.kind === "audio" ? dur : size)}</small></div>`;
  let body;
  if (it.status === "pending") {
    body = `<div class="item-pending"><span class="ring"></span><span>${esc(pendingLabel(it))}</span>${it.kind === "video" ? `<div class="pbar"><i style="width:${it.progress || 0}%"></i></div>` : ""}</div>`;
  } else if (it.status === "recording") {
    body = `<div class="item-pending rec"><span class="dot"></span><span>Recording your screen…</span></div>`;
  } else if (it.status === "error") {
    body = `<div class="item-error">${icon("x")}<b>Didn't work</b><p>${esc(it.error || "")}</p></div>`;
  } else if (it.kind === "video" || it.kind === "recording") {
    body = `<video src="${esc(media(it.src))}" ${it.thumb ? `poster="${esc(media(it.thumb))}"` : ""} preload="metadata" playsinline></video>
      <button class="play" title="Play">${icon("play")}</button>${dur ? `<span class="dur-badge">${dur}</span>` : ""}`;
  } else if (it.kind === "website") {
    const host = (it.title || "site").toLowerCase().replace(/[^a-z0-9]+/g, "") + ".com";
    body = `<div class="browser-bar"><i></i><i></i><i></i><span>${esc(host)}</span></div><div class="site-shot"><img src="${esc(media(it.thumb))}" alt="" loading="lazy"></div>
      <button class="cw-btn sm open-live" data-live>${icon("open", "sm")}Open live</button>`;
  } else if (it.kind === "audio") {
    const bars = waveBars(it.id);
    body = `<button class="aplay" title="Play">${icon("play")}</button><div class="wave">${bars}</div>
      <div class="a-meta">${esc((it.meta?.text || "").slice(0, 120))}</div><audio src="${esc(media(it.src))}" preload="none"></audio>`;
  } else if (it.kind === "file") {
    body = `${icon("file")}<span>${esc(it.title)}</span>`;
  } else {
    body = `<img src="${esc(media(it.src))}" alt="${esc(it.title)}" draggable="false">${it.kind === "reference" ? `<span class="ref-badge">${icon("eye", "sm")}Reference</span>` : ""}`;
  }
  return `${label}<div class="item-body">${body}</div>`;
}
function waveBars(seed) {
  let h = 0;
  for (const ch of seed) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  const out = [];
  for (let i = 0; i < 48; i++) { h = (h * 1103515245 + 12345) >>> 0; const v = 0.25 + ((h >>> 16) % 100) / 100 * 0.75; out.push(`<i style="height:${Math.round(v * 100)}%"></i>`); }
  return out.join("");
}
function wireItem(el, it) {
  const play = el.querySelector(".play");
  if (play) play.onclick = (e) => { e.stopPropagation(); const v = el.querySelector("video"); el.classList.add("playing"); v.controls = true; v.play(); };
  const live = el.querySelector("[data-live]");
  if (live) live.onclick = (e) => { e.stopPropagation(); openLightbox(it.id); };
  const ap = el.querySelector(".aplay");
  if (ap) {
    const audio = el.querySelector("audio");
    const bars = [...el.querySelectorAll(".wave i")];
    ap.onclick = (e) => {
      e.stopPropagation();
      if (audio.paused) { document.querySelectorAll(".k-audio audio").forEach((a) => a !== audio && a.pause()); audio.play(); } else audio.pause();
    };
    audio.onplay = () => { el.classList.add("playing"); ap.innerHTML = icon("pause"); };
    audio.onpause = audio.onended = () => { el.classList.remove("playing"); ap.innerHTML = icon("play"); };
    audio.ontimeupdate = () => { const p = audio.currentTime / (audio.duration || 1); bars.forEach((b, i) => b.classList.toggle("on", i / bars.length < p)); };
  }
  if (it.kind === "website") {
    const img = el.querySelector(".site-shot img");
    if (img) img.onload = () => {
      const shown = img.getBoundingClientRect().height / S.cam.z;
      const frame = el.querySelector(".site-shot").getBoundingClientRect().height / S.cam.z;
      el.style.setProperty("--scroll", Math.max(0, shown - frame) + "px");
    };
  }
}
function removeItem(id) {
  S.items.delete(id);
  S.sel.delete(id);
  world().querySelector(`[data-item="${id}"]`)?.remove();
  updateEmpty(); renderSelbar();
}

/* selection */
function select(ids, add = false) {
  if (!add) S.sel.clear();
  for (const id of ids) S.sel.add(id);
  world().querySelectorAll(".item").forEach((el) => el.classList.toggle("sel", S.sel.has(el.dataset.item)));
  renderSelbar();
}
function renderSelbar() {
  const bar = $("selbar");
  const ids = [...S.sel].filter((id) => S.items.has(id));
  if (!ids.length) { bar.classList.add("hidden"); return; }
  const one = ids.length === 1 ? S.items.get(ids[0]) : null;
  const ready = one && one.status === "ready";
  let html = "";
  if (one) {
    const canResize = ready && ["image", "design"].includes(one.kind);
    const canAnimate = ready && ["image", "design"].includes(one.kind);
    html += ready && one.kind !== "audio" && one.kind !== "file" ? `<button class="primary" data-s="edit">${icon("edit", "sm")}Edit</button>` : "";
    html += ready && ["image", "design", "video"].includes(one.kind) ? `<button data-s="vary">${icon("copy", "sm")}Variations</button>` : "";
    html += canResize ? `<button data-s="resize">${icon("resize", "sm")}Resize${icon("chev", "sm")}</button>` : "";
    html += canAnimate ? `<button data-s="animate">${icon("film", "sm")}Animate</button>` : "";
    html += one.kind === "reference" && ready ? `<button class="primary" data-s="clone">${icon("globe", "sm")}Rebuild this design</button>` : "";
    html += `<i class="sep"></i><button class="icon" data-s="tag" title="Tag in chat">${icon("at", "sm")}</button>`;
    html += ready ? `<button class="icon" data-s="open" title="Open">${icon("open", "sm")}</button><button class="icon" data-s="download" title="Download">${icon("download", "sm")}</button>
      <button class="icon" data-s="reveal" title="Show in folder">${icon("folder", "sm")}</button>` : "";
    html += ready && bizTarget() ? `<button class="icon" data-s="business" title="Save to ${esc(bizTarget().name)}">${icon("briefcase", "sm")}</button>` : "";
  } else {
    html += `<span class="count">${ids.length} selected</span><button data-s="tag">${icon("at", "sm")}Tag in chat</button><button data-s="download">${icon("download", "sm")}Download</button><i class="sep"></i>`;
  }
  html += `<button class="icon danger" data-s="delete" title="Delete (Del)">${icon("trash", "sm")}</button>`;
  bar.innerHTML = html;
  bar.classList.remove("hidden");
  bar.querySelectorAll("[data-s]").forEach((b) => b.onclick = (e) => selAction(b.dataset.s, ids, e.currentTarget));
  positionSelbar();
}
function positionSelbar() {
  const bar = $("selbar");
  if (bar.classList.contains("hidden")) return;
  const ids = [...S.sel].filter((id) => S.items.has(id));
  const b = bounds(ids.map((id) => S.items.get(id)));
  if (!b) return;
  const cv = $("canvas").getBoundingClientRect();
  let x = S.cam.x + ((b.x0 + b.x1) / 2) * S.cam.z;
  let y = S.cam.y + (b.y0 + 30) * S.cam.z - 34;     // above the item labels
  x = clamp(x, bar.offsetWidth / 2 + 10, cv.width - bar.offsetWidth / 2 - 10);
  y = clamp(y, bar.offsetHeight + 10, cv.height - 10);
  bar.style.left = x + "px"; bar.style.top = y + "px";
}
function tagIn(ids) {
  const c = composers.work;
  const tags = ids.map((id) => "@" + S.items.get(id)?.tag).filter((t) => t !== "@undefined").join(" ");
  c.ta.value = (c.ta.value.trim() ? c.ta.value.trimEnd() + " " : "") + tags + " ";
  c.fit(); c.ta.focus();
  c.ta.dispatchEvent(new Event("input"));
}
function quickSend(text) {
  if (S.project?.status !== "idle") { toast("Canto Design is still working — wait or press Stop."); return; }
  const c = composers.work;
  c.ta.value = text; c.fit();
  sendFromWork(c, text);
}
function selAction(a, ids, anchor) {
  const one = S.items.get(ids[0]);
  if (a === "edit") { const c = composers.work; c.ta.value = `@${one.tag} `; c.fit(); c.ta.focus(); c.ta.setSelectionRange(c.ta.value.length, c.ta.value.length); toast("Describe the change and press Enter"); }
  if (a === "vary") quickSend(`Make 3 new variations of @${one.tag} — keep the idea, explore different looks.`);
  if (a === "animate") quickSend(`Turn @${one.tag} into a 6-second animated video with smooth motion graphics, same size.`);
  if (a === "clone") quickSend(`Rebuild the design of @${one.tag} as a website for my brand. Ask me for the name and what it's for if you need to.`);
  if (a === "resize") {
    menu(anchor, [{ head: "Make another size" }, ...PRESETS.image.map((p) => ({ label: p.label, hint: `${p.w}×${p.h}`,
      run: () => quickSend(`Resize @${one.tag} to ${p.label} (${p.w}x${p.h}) — recompose it for that shape.`) }))]);
  }
  if (a === "tag") tagIn(ids);
  if (a === "open") openLightbox(one.id);
  if (a === "download") ids.forEach((id, i) => setTimeout(() => download(S.items.get(id)), i * 300));
  if (a === "reveal") { const rel = (one.src || "").split(`/api/design/files/${S.pid}/`)[1]; post(`/api/design/projects/${S.pid}/reveal`, { rel: rel ? decodeURIComponent(rel) : "" }).catch((e) => toast(e.message, true)); }
  if (a === "business") saveToBusiness(one);
  if (a === "delete") deleteSelected();
}
function download(it) {
  if (!it || !it.src) return;
  const url = media(it.kind === "website" ? it.thumb : it.src) + "?download=1";
  const a = document.createElement("a");
  a.href = url; a.download = ""; document.body.appendChild(a); a.click(); a.remove();
}
async function deleteSelected() {
  const ids = [...S.sel];
  if (!ids.length) return;
  if (!confirm(ids.length === 1 ? "Delete this item from the canvas?" : `Delete ${ids.length} items from the canvas?`)) return;
  for (const id of ids) {
    try { await api(`/api/design/projects/${S.pid}/items/${id}`, { method: "DELETE" }); removeItem(id); } catch (e) { toast(e.message, true); }
  }
}

/* pointer interactions */
function initCanvas() {
  const cv = $("canvas");
  let mode = null, start = null, moved = false, dragIds = [], origin = new Map(), spaceDown = false;
  const pt = (e) => { const r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  cv.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button, video[controls], audio, .selbar")) return;
    closePops();
    S.lastInteract = Date.now(); S.follow = false;
    cv.focus({ preventScroll: true });
    const p = pt(e);
    const itemEl = e.target.closest(".item");
    start = { ...p, cam: { ...S.cam } }; moved = false;
    if (e.button === 1 || spaceDown || S.tool === "hand" || (!itemEl && !e.shiftKey)) {
      mode = "pan"; cv.classList.add("panning", "dragging");
    } else if (itemEl) {
      const id = itemEl.dataset.item;
      if (e.shiftKey) { S.sel.has(id) ? S.sel.delete(id) : S.sel.add(id); select([...S.sel]); }
      else if (!S.sel.has(id)) select([id]);
      mode = "drag"; dragIds = [...S.sel];
      origin = new Map(dragIds.map((i) => [i, { x: S.items.get(i).x, y: S.items.get(i).y }]));
    } else {
      mode = "marquee";
    }
    cv.setPointerCapture(e.pointerId);
  });
  cv.addEventListener("pointermove", (e) => {
    if (!mode) return;
    const p = pt(e);
    const dx = p.x - start.x, dy = p.y - start.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
    if (mode === "pan") setCam({ x: start.cam.x + dx, y: start.cam.y + dy, z: S.cam.z }, false);
    if (mode === "drag" && moved) {
      for (const id of dragIds) {
        const it = S.items.get(id), o = origin.get(id);
        it.x = o.x + dx / S.cam.z; it.y = o.y + dy / S.cam.z;
        const el = world().querySelector(`[data-item="${id}"]`);
        el.style.left = it.x + "px"; el.style.top = it.y + "px"; el.classList.add("dragging");
      }
      positionSelbar();
    }
    if (mode === "marquee") {
      const m = $("marquee");
      const x = Math.min(p.x, start.x), y = Math.min(p.y, start.y), w = Math.abs(dx), h = Math.abs(dy);
      Object.assign(m.style, { left: x + "px", top: y + "px", width: w + "px", height: h + "px" });
      m.classList.remove("hidden");
      const wx0 = (x - S.cam.x) / S.cam.z, wy0 = (y - S.cam.y) / S.cam.z, wx1 = (x + w - S.cam.x) / S.cam.z, wy1 = (y + h - S.cam.y) / S.cam.z;
      select([...S.items.values()].filter((it) => it.x < wx1 && it.x + it.w > wx0 && it.y < wy1 && it.y + it.h > wy0).map((it) => it.id));
    }
  });
  const end = () => {
    if (mode === "pan" && !moved && !spaceDown && S.tool !== "hand") select([]);
    if (mode === "drag" && moved) {
      world().querySelectorAll(".item.dragging").forEach((el) => el.classList.remove("dragging"));
      post(`/api/design/projects/${S.pid}/items/move`, { moves: dragIds.map((id) => ({ id, x: S.items.get(id).x, y: S.items.get(id).y })) }).catch(() => {});
    }
    $("marquee").classList.add("hidden");
    cv.classList.remove("dragging");
    if (!spaceDown && S.tool !== "hand") cv.classList.remove("panning");
    mode = null;
  };
  cv.addEventListener("pointerup", end);
  cv.addEventListener("pointercancel", end);
  cv.addEventListener("dblclick", (e) => {
    // pointer capture retargets events to the canvas, so hit-test the point
    const hit = document.elementsFromPoint(e.clientX, e.clientY);
    if (hit.some((n) => n.closest?.("button"))) return;
    const el = hit.map((n) => n.closest?.(".item")).find(Boolean);
    if (el) openLightbox(el.dataset.item);
  });
  cv.addEventListener("wheel", (e) => {
    e.preventDefault();
    S.lastInteract = Date.now(); S.follow = false;
    const p = pt(e);
    if (e.ctrlKey || e.metaKey) zoomAt(Math.exp(-e.deltaY * 0.0022), p.x, p.y);
    else setCam({ x: S.cam.x - (e.shiftKey ? e.deltaY : e.deltaX), y: S.cam.y - (e.shiftKey ? 0 : e.deltaY), z: S.cam.z }, false);
  }, { passive: false });
  document.addEventListener("keydown", (e) => {
    if ($("work").classList.contains("hidden")) return;
    if (e.key === "Escape") { if (!$("lightbox").classList.contains("hidden")) closeLightbox(); else select([]); closePops(); return; }
    if (e.target.closest("input, textarea, [contenteditable]")) return;
    if (e.code === "Space" && !spaceDown) { spaceDown = true; cv.classList.add("panning"); e.preventDefault(); }
    const r = cv.getBoundingClientRect();
    if (e.key === "+" || e.key === "=") zoomAt(1.2, r.width / 2, r.height / 2, true);
    if (e.key === "-") zoomAt(1 / 1.2, r.width / 2, r.height / 2, true);
    if (e.key === "0") zoomAt(1 / S.cam.z, r.width / 2, r.height / 2, true);
    if (e.key === "!" || (e.shiftKey && e.key === "1")) fitAll();
    if (e.key === "f" || e.key === "F") S.sel.size ? fitTo([...S.sel].map((id) => S.items.get(id))) : fitAll();
    if (e.key === "v" || e.key === "V") setTool("select");
    if (e.key === "h" || e.key === "H") setTool("hand");
    if ((e.key === "Delete" || e.key === "Backspace") && S.sel.size) { e.preventDefault(); deleteSelected(); }
    if ((e.ctrlKey || e.metaKey) && e.key === "a") { e.preventDefault(); select([...S.items.keys()]); }
  });
  document.addEventListener("keyup", (e) => { if (e.code === "Space") { spaceDown = false; if (S.tool !== "hand") cv.classList.remove("panning"); } });
  // drop files straight onto the canvas
  const stage = $("stage");
  stage.addEventListener("dragover", (e) => { if (e.dataTransfer?.types?.includes("Files")) e.preventDefault(); });
  stage.addEventListener("drop", async (e) => {
    if (!e.dataTransfer?.files?.length || !S.pid) return;
    e.preventDefault();
    for (const f of e.dataTransfer.files) { try { await uploadFile(S.pid, f); } catch (err) { toast(`Couldn't add ${f.name}: ${err.message}`, true); } }
  });
  window.addEventListener("resize", positionSelbar);
}
function setTool(t) {
  S.tool = t;
  document.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("on", b.dataset.tool === t));
  $("canvas").classList.toggle("hand", t === "hand");
}

/* lightbox */
function openLightbox(id) {
  const it = S.items.get(id);
  if (!it || it.status !== "ready") return;
  const lb = $("lightbox");
  const meta = `${it.width ? `${it.width}×${it.height}` : ""}${it.meta?.duration ? ` · ${secs(it.meta.duration)}` : ""}`;
  let body = "", extra = "";
  if (it.kind === "website") {
    extra = `<button class="lb-btn on" data-dev="desktop">${icon("monitor", "sm")}Desktop</button><button class="lb-btn" data-dev="mobile">Mobile</button>
      <button class="lb-btn" data-newtab>${icon("open", "sm")}Open in browser</button>`;
    body = `<iframe class="lb-frame" src="${esc(media(it.src))}" title="${esc(it.title)}"></iframe>`;
  } else if (it.kind === "video" || it.kind === "recording") {
    body = `<video src="${esc(media(it.src))}" controls autoplay playsinline></video>`;
  } else if (it.kind === "audio") {
    body = `<div class="lb-audio"><b>${esc(it.title)}</b><p style="color:var(--muted);margin-top:6px;font-size:13.5px">${esc(it.meta?.text || "")}</p><audio src="${esc(media(it.src))}" controls autoplay></audio></div>`;
  } else if (it.kind === "reference") {
    extra = `<button class="lb-btn" data-url>${icon("open", "sm")}Visit site</button>`;
    body = `<img src="${esc(media(it.meta?.shots?.full || it.src))}" alt="">`;
  } else {
    body = `<img src="${esc(media(it.src))}" alt="${esc(it.title)}">`;
  }
  lb.innerHTML = `<div class="lb-head"><b>${esc(it.title)}</b><small>@${esc(it.tag)} · ${esc(meta)}</small><span class="sp"></span>${extra}
    <button class="lb-btn" data-dl>${icon("download", "sm")}Download</button><button class="lb-btn icon" data-x title="Close (Esc)">${icon("x")}</button></div>
    <div class="lb-body ${it.kind === "reference" ? "scroll" : ""}">${body}</div>`;
  lb.classList.remove("hidden");
  lb.querySelector("[data-x]").onclick = closeLightbox;
  lb.querySelector("[data-dl]").onclick = () => download(it);
  lb.querySelector(".lb-body").onclick = (e) => { if (e.target === e.currentTarget) closeLightbox(); };
  lb.querySelectorAll("[data-dev]").forEach((b) => b.onclick = () => {
    lb.querySelectorAll("[data-dev]").forEach((x) => x.classList.toggle("on", x === b));
    lb.querySelector(".lb-frame").classList.toggle("mobile", b.dataset.dev === "mobile");
  });
  lb.querySelector("[data-newtab]")?.addEventListener("click", () => window.open(media(it.src), "_blank"));
  lb.querySelector("[data-url]")?.addEventListener("click", () => window.open(it.meta?.url, "_blank"));
}
function closeLightbox() { const lb = $("lightbox"); lb.classList.add("hidden"); lb.innerHTML = ""; }

/* Business Builder link (core/business_context.py) */
async function loadBusinesses() {
  try { const st = await api("/api/business-context"); S.bizList = st.businesses || []; S.bizActive = st.active?.id || ""; }
  catch { S.bizList = []; }
}
function bizTarget() {
  const id = S.project?.brand?.business || S.bizActive;
  return (S.bizList || []).find((x) => x.id === id) || null;
}
async function saveToBusiness(it) {
  const biz = bizTarget();
  if (!biz || !it) return;
  try { await post(`/api/design/projects/${S.pid}/items/${it.id}/business`, { biz: biz.id }); toast(`Saved to ${biz.name}'s Library`); }
  catch (e) { toast(e.message, true); }
}

/* brand kit */
function toggleBrand() {
  const pop = $("brand-pop");
  if (!pop.classList.contains("hidden")) { pop.classList.add("hidden"); return; }
  const b = S.project?.brand || {};
  const has = b.colors?.length || b.fonts?.length || b.logo_src || b.name;
  pop.innerHTML = `<h4>Brand kit</h4><p>${has ? "Applied to every design, site and video in this project." : "No brand kit yet. Upload your logo and tell Canto Design your colours and fonts — it will save them here."}</p>
    ${b.colors?.length ? `<div class="swatches">${b.colors.map((c) => `<i style="background:${esc(c)}" title="${esc(c)}"></i>`).join("")}</div>` : ""}
    ${b.name ? `<div class="brand-row"><span>Name</span><b>${esc(b.name)}</b></div>` : ""}
    ${b.fonts?.length ? `<div class="brand-row"><span>Fonts</span><b>${esc(b.fonts.join(", "))}</b></div>` : ""}
    ${b.logo_src ? `<div class="brand-row"><span>Logo</span><img src="${esc(media(b.logo_src))}" alt=""></div>` : ""}
    ${b.voice ? `<div class="brand-row"><span>Tone</span><b>${esc(b.voice)}</b></div>` : ""}
    ${b.business ? `<div class="brand-row"><span>From</span><b>${esc((S.bizList || []).find((x) => x.id === b.business)?.name || "Business Builder")}</b></div>` : ""}
    <div class="brand-acts"><button class="cw-btn sm secondary" id="brand-set">${icon("palette", "sm")}${has ? "Update brand kit" : "Set up brand kit"}</button></div>
    ${(S.bizList || []).some((x) => x.ready) ? `<div class="brand-biz"><span class="bb-h">${icon("briefcase", "sm")}Use a business's brand</span>
      ${(S.bizList || []).filter((x) => x.ready).slice(0, 6).map((x) => `<button class="bb-row${b.business === x.id ? " on" : ""}" data-biz="${esc(x.id)}" title="${esc(x.name)}">${x.logo ? `<img src="${esc(x.logo)}" alt="">` : `<i>${esc(x.name[0])}</i>`}<span>${esc(x.name)}</span>${b.business === x.id ? icon("check", "sm") : ""}</button>`).join("")}
      <p class="brand-hint">Logo, colours and fonts come from the business's own website. Canto Design also uses its offer and audience, never made-up claims.</p></div>` : ""}`;
  pop.classList.remove("hidden");
  pop.querySelectorAll("[data-biz]").forEach((btn) => btn.onclick = async () => {
    btn.disabled = true;
    try {
      const r = await post(`/api/design/projects/${S.pid}/brand/business`, { biz: btn.dataset.biz });
      if (S.project) S.project.brand = r.brand;
      pop.classList.add("hidden"); toggleBrand();
      toast(`Brand kit set from ${r.brand.name}`);
    } catch (e) { toast(e.message, true); btn.disabled = false; }
  });
  $("brand-set").onclick = () => {
    pop.classList.add("hidden");
    const c = composers.work;
    c.ta.value = "Save our brand kit: name …, colours …, fonts …, tone …. Use the logo I attached.";
    c.fit(); c.ta.focus();
  };
}

/* ═══ LIVE EVENTS ════════════════════════════════════════════════════ */
let ws = null, wsTries = 0;
function connect() {
  try { ws = new WebSocket(WS_URL); } catch { return setTimeout(connect, 3000); }
  ws.onopen = () => { wsTries = 0; if (S.pid) openProject(S.pid); };
  ws.onmessage = (ev) => {
    let d; try { d = JSON.parse(ev.data); } catch { return; }
    if (d.type === "project") {
      const i = S.projects.findIndex((p) => p.id === d.project.id);
      if (i >= 0) S.projects[i] = d.project; else S.projects.unshift(d.project);
      if (!S.pid) renderRecent();
      if (S.pid === d.project.id && S.project) {
        S.project.status = d.project.status; S.project.title = d.project.title;
        if (document.activeElement !== $("cp-title")) $("cp-title").value = d.project.title;
        renderStatus();
      }
    }
    if (d.type === "project_deleted") { S.projects = S.projects.filter((p) => p.id !== d.id); if (!S.pid) renderRecent(); if (S.pid === d.id) go("#/"); }
    if (d.pid && d.pid !== S.pid) return;
    if (d.type === "msg") upsertMsg(d.msg);
    if (d.type === "item") upsertItem(d.item);
    if (d.type === "item_deleted") removeItem(d.id);
    if (d.type === "brand" && S.project) S.project.brand = d.brand;
  };
  ws.onclose = () => { wsTries++; setTimeout(connect, Math.min(8000, 800 * wsTries)); };
}

/* ═══ BOOT ═══════════════════════════════════════════════════════════ */
function boot() {
  hydrate();
  // gradient used by the kicker's sparkle
  document.body.insertAdjacentHTML("afterbegin", `<svg width="0" height="0" style="position:absolute"><defs><linearGradient id="cd-grad" x1="0" x2="1"><stop offset="0" stop-color="#ff6b5e"/><stop offset=".5" stop-color="#c25cff"/><stop offset="1" stop-color="#6b5cff"/></linearGradient></defs></svg>`);
  composers.land = makeComposer($("land-composer"), { onSend: sendFromLanding });
  composers.work = makeComposer($("work-composer"), { compact: true, onSend: sendFromWork });
  renderIdeas();
  loadProviders();
  initCanvas();
  window.CantoCrew?.render?.(document.querySelector(".land-crew .mascot"));
  window.CantoCrew?.render?.(document.querySelector(".canvas-empty .mascot"));
  $("btn-home").onclick = () => go("#/");
  $("btn-new").onclick = () => go("#/");
  $("btn-folder").onclick = () => post(`/api/design/projects/${S.pid}/reveal`, {}).catch((e) => toast(e.message, true));
  $("btn-collapse").onclick = () => { $("work").classList.add("collapsed"); $("btn-expand").classList.remove("hidden"); };
  $("btn-expand").onclick = () => { $("work").classList.remove("collapsed"); $("btn-expand").classList.add("hidden"); };
  $("btn-history").onclick = async (e) => {
    const anchor = e.currentTarget;
    await loadProjects();
    menu(anchor, [{ head: "Projects" }, ...S.projects.slice(0, 12).map((p) => ({ icon: p.id === S.pid ? "check" : "layout", label: p.title, hint: ago(p.updated), run: () => go(`#/p/${p.id}`) })),
      "-", { icon: "plus", label: "New project", run: () => go("#/") }], "right");
  };
  $("cp-title").addEventListener("change", (e) => {
    const t = e.target.value.trim();
    if (t && S.pid) api(`/api/design/projects/${S.pid}`, { method: "PATCH", body: JSON.stringify({ title: t }) }).catch((err) => toast(err.message, true));
  });
  $("cp-title").addEventListener("keydown", (e) => { if (e.key === "Enter") e.target.blur(); });
  document.querySelectorAll("[data-tool]").forEach((b) => b.onclick = () => setTool(b.dataset.tool));
  $("rail-upload").onclick = () => { const fi = $("file-input"); fi.onchange = async () => { for (const f of fi.files) { try { await uploadFile(S.pid, f); } catch (e) { toast(e.message, true); } } fi.value = ""; }; fi.click(); };
  $("rail-fit").onclick = () => fitAll();
  $("rail-latest").onclick = () => { S.follow = true; fitLatest(); };
  $("rail-brand").onclick = toggleBrand;
  $("zoom-in").onclick = () => { const r = $("canvas").getBoundingClientRect(); zoomAt(1.25, r.width / 2, r.height / 2, true); };
  $("zoom-out").onclick = () => { const r = $("canvas").getBoundingClientRect(); zoomAt(0.8, r.width / 2, r.height / 2, true); };
  $("zoom-val").onclick = () => { const r = $("canvas").getBoundingClientRect(); zoomAt(1 / S.cam.z, r.width / 2, r.height / 2, true); };
  $("zoom-fit").onclick = () => fitAll();
  connect();
  loadBusinesses();
  addEventListener("focus", loadBusinesses);
  route();
}
document.addEventListener("DOMContentLoaded", boot);
