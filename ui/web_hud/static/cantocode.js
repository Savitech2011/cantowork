/* ═══════════════════════════════════════════════════════════════════════
   CantoCode — UI logic
   Talks to the CantoWork backend (/api/cantocode/*, /ws/cantocode), which
   runs the CantoCode agent and the live browser (core/cantocode/).
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";

// Served by the backend itself (/hud/…) → same origin; otherwise the usual port
const HOST = location.pathname.startsWith("/hud/") ? location.host : `${location.hostname}:${location.port || 5000}`;
const API = `${location.protocol}//${HOST}`;
const WS_URL = `ws://${HOST}/ws/cantocode`;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const prefs = {
  get(k, d) { try { const v = localStorage.getItem("cc:" + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("cc:" + k, JSON.stringify(v)); } catch { /* storage blocked */ } },
};

/* ═══ ICONS ══════════════════════════════════════════════════════════════ */
const ICONS = {
  chevDown: '<path d="m6 9 6 6 6-6"/>', chevRight: '<path d="m9 18 6-6-6-6"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  sidebar: '<rect x="3" y="3" width="18" height="18" rx="2.5"/><path d="M9 3v18"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  folder: '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/>',
  folderPlus: '<path d="M12 10v6M9 13h6"/><path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', up: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  stop: '<rect x="7" y="7" width="10" height="10" rx="2"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/>', sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  diff: '<path d="M12 3v14M5 10h14M5 21h14"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  power: '<path d="M18.36 6.64A9 9 0 1 1 5.64 6.64M12 2v10"/>',
  terminal: '<path d="m4 17 6-6-6-6M12 19h8"/>', file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
  pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  bulb: '<path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/>',
  check: '<path d="M20 6 9 17l-5-5"/>', alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01"/>',
  copy: '<rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-4"/>',
  cursor: '<path d="m4 4 7.07 17 2.51-7.39L21 11.07z"/>', camera: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3z"/><circle cx="12" cy="13" r="3"/>',
  server: '<rect x="2" y="3" width="20" height="8" rx="2"/><rect x="2" y="13" width="20" height="8" rx="2"/><path d="M6 7h.01M6 17h.01"/>',
  plug: '<path d="M12 22v-5M9 8V2M15 8V2M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  more: '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>',
  trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  sparkle: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z"/>',
  bug: '<path d="m8 2 1.88 1.88M14.12 3.88 16 2M9 7.13v-1a3.003 3.003 0 1 1 6 0v1"/><path d="M12 20c-3.3 0-6-2.7-6-6v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3c0 3.3-2.7 6-6 6M12 20v-9M6.53 9C4.6 8.8 3 7.1 3 5M6 13H2M3 21c0-2.1 1.7-3.9 3.8-4M20.97 5c0 2.1-1.6 3.8-3.5 4M22 13h-4M17.2 17c2.1.1 3.8 1.9 3.8 4"/>',
  rocket: '<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09zM12 15l-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/><path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"/>',
  phone: '<rect x="6" y="2" width="12" height="20" rx="2.5"/><path d="M11 18h2"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/>',
  box: '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/>',
  task: '<path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
  slash: '<path d="M16 3 8 21"/>',
  wave: '<path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4"/>',
  micOff: '<path d="M2 2l20 20M18.9 13.4A7 7 0 0 0 19 11v-1M5 10v1a7 7 0 0 0 11.3 5.5M15 9.3V5a3 3 0 0 0-5.7-1.3M9 9v2a3 3 0 0 0 5.1 2.1M12 18v4"/>',
  volume: '<path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/>',
  volumeOff: '<path d="M11 5 6 9H2v6h4l5 4z"/><path d="m22 9-6 6M16 9l6 6"/>',
  gauge: '<path d="M12 14 15.5 9.5"/><path d="M3.3 16a9 9 0 1 1 17.4 0"/>',
  zap: '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
  briefcase: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
  palette: '<circle cx="13.5" cy="6.5" r="1"/><circle cx="17.5" cy="10.5" r="1"/><circle cx="8.5" cy="7.5" r="1"/><circle cx="6.5" cy="12.5" r="1"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.84-.44-1.13-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.56-2.5 5.56-5.55C21.97 6.01 17.46 2 12 2z"/>',
  sparkle: '<path d="M12 3l1.9 5.6L19.5 10.5l-5.6 1.9L12 18l-1.9-5.6L4.5 10.5l5.6-1.9z"/><path d="M19 3v4M21 5h-4"/>',
  code: '<path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/>',
  film: '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="M7 3v18M17 3v18M2 9h5M2 15h5M17 9h5M17 15h5"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
  fork: '<circle cx="6" cy="5" r="2.5"/><circle cx="18" cy="5" r="2.5"/><circle cx="12" cy="19" r="2.5"/><path d="M6 7.5v1A3.5 3.5 0 0 0 9.5 12h5A3.5 3.5 0 0 0 18 8.5v-1M12 12v4.5"/>',
  paw: '<circle cx="11" cy="4" r="2"/><circle cx="18" cy="8" r="2"/><circle cx="20" cy="16" r="2"/><path d="M9 10a5 5 0 0 1 5 5v3.5a3.5 3.5 0 0 1-6.84 1.045Q6.52 17.48 4.46 16.84A3.5 3.5 0 0 1 5.5 10Z"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
};
const icon = (n, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;
function hydrate(root = document) {
  root.querySelectorAll("[data-i]").forEach((n) => { n.innerHTML = icon(n.dataset.i, n.classList.contains("sm") ? "sm" : ""); n.removeAttribute("data-i"); });
}
function mascot(kind, pose = "idle", cls = "") {
  const d = document.createElement("div");
  d.className = "mascot " + cls; d.dataset.mascot = kind; d.dataset.pose = pose;
  window.CantoCrew?.render(d);
  return d;
}
function setPose(el, pose) {
  if (!el || el.dataset.pose === pose) return;
  el.dataset.pose = pose; window.CantoCrew?.render(el);
}

/* ═══ STATE ══════════════════════════════════════════════════════════════ */
const S = {
  st: null,                 // engine/public state from the backend
  threads: [], projects: [],
  cur: null,                // open thread id
  th: null,                 // {info, msgs: Map(id -> {info, parts: Map}), turns: []}
  project: prefs.get("project", ""),
  busy: new Set(),
  perms: new Map(),         // threadID -> [approval requests]
  errors: new Map(),
  openSteps: new Set(), openWork: new Set(),
  side: { open: false, tab: "web", summary: null },
  frame: null, browserOpen: false, servers: [],
  turnStart: new Map(),
  questions: new Map(),     // threadID -> [ask_user requests waiting for an answer]
  waiting: new Map(),       // threadID -> {reason, until, attempt} while rate limits are waited out
  notice: new Map(),        // threadID -> short live note ("Summarising…")
  modes: new Map(),         // threadID -> mode of the running turn (plan / goal)
  commands: [],             // "/" commands from the backend
  btw: null,                // the open side question {id, question, text, steps, done, error}
};
let PK = null;              // PromptKit controller for the composer

async function api(path, opts = {}) {
  const r = await fetch(API + path, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `Request failed (${r.status})`);
  return j;
}
const post = (p, b = {}) => api(p, { method: "POST", body: JSON.stringify(b) });

/* ═══ HELPERS ════════════════════════════════════════════════════════════ */
const normPath = (p) => String(p || "").replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase();
const baseName = (p) => String(p || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;
function rel(path) {
  const d = S.th?.info?.directory || "";
  const p = String(path || "");
  if (d && normPath(p).startsWith(normPath(d) + "\\")) return p.slice(d.replace(/[\\/]+$/, "").length + 1).replace(/\\/g, "/");
  return p.replace(/\\/g, "/");
}
function ago(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "now"; if (s < 3600) return Math.floor(s / 60) + "m";
  if (s < 86400) return Math.floor(s / 3600) + "h"; if (s < 604800) return Math.floor(s / 86400) + "d";
  return new Date(ts * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
}
function dur(sec) {
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60), s = sec % 60;
  return m < 60 ? `${m}m ${s}s` : `${Math.floor(m / 60)}h ${m % 60}m`;
}
function toast(msg, bad = false) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : ""); t.textContent = msg;
  $("toasts").appendChild(t);
  setTimeout(() => { t.style.transition = "opacity .3s"; t.style.opacity = "0"; setTimeout(() => t.remove(), 300); }, 3400);
}
/* a heads-up when the window is in the background (long tasks need the user) */
function notifyUser(title, body) {
  if (!document.hidden) return;
  try {
    if (window.Notification && Notification.permission === "granted") new Notification(title, { body: String(body).slice(0, 180), icon: "cantocode-mark.svg" });
    else if (window.Notification && Notification.permission === "default") Notification.requestPermission();
  } catch { /* notifications unavailable */ }
  const old = document.title;
  document.title = "• " + title;
  const back = () => { document.title = old; document.removeEventListener("visibilitychange", back); };
  document.addEventListener("visibilitychange", back);
}
function copy(text, btn) {
  navigator.clipboard?.writeText(text).then(() => { if (btn) { const o = btn.innerHTML; btn.innerHTML = icon("check", "sm"); setTimeout(() => btn.innerHTML = o, 1300); } });
}
let menuEl = null;
function closeMenu() { menuEl?.remove(); menuEl = null; }
function openMenu(anchor, items, dir = "down") {
  closeMenu();
  const m = document.createElement("div"); m.className = "menu";
  for (const it of items) {
    if (it.sep) { m.insertAdjacentHTML("beforeend", '<div class="sep"></div>'); continue; }
    if (it.label && it.header) { m.insertAdjacentHTML("beforeend", `<div class="lbl">${esc(it.label)}</div>`); continue; }
    const b = document.createElement("button");
    b.className = "mi" + (it.danger ? " danger" : "");
    b.innerHTML = `${it.icon ? icon(it.icon) : ""}<div><b>${esc(it.label)}</b>${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</div>${it.checked ? icon("check", "sm ck") : ""}`;
    b.onclick = (e) => { e.stopPropagation(); closeMenu(); it.run?.(); };
    m.appendChild(b);
  }
  document.body.appendChild(m);
  const r = anchor.getBoundingClientRect();
  const left = Math.min(Math.max(8, r.left), innerWidth - m.offsetWidth - 8);
  const top = dir === "up" ? r.top - m.offsetHeight - 6 : r.bottom + 6;
  m.style.left = left + "px";
  m.style.top = Math.max(8, Math.min(top, innerHeight - m.offsetHeight - 8)) + "px";
  menuEl = m;
}
document.addEventListener("mousedown", (e) => { if (menuEl && !menuEl.contains(e.target)) closeMenu(); });
function modal(html) {
  const s = document.createElement("div"); s.className = "scrim";
  s.innerHTML = `<div class="modal">${html}</div>`;
  document.body.appendChild(s);
  const close = () => s.remove();
  s.addEventListener("mousedown", (e) => { if (e.target === s) close(); });
  s.querySelectorAll("[data-x]").forEach((b) => b.onclick = close);
  return { el: s.querySelector(".modal"), close };
}
function lightbox(src) {
  const l = document.createElement("div"); l.className = "lightbox";
  l.innerHTML = `<img alt="">`; l.querySelector("img").src = src;
  l.onclick = () => l.remove(); document.body.appendChild(l);
}
const shotUrl = (p) => `${API}/api/cantocode/shot?path=${encodeURIComponent(p)}`;

/* ═══ MARKDOWN (escaped first; small and safe) ═══════════════════════════ */
function inlineMd(s) {
  const codes = [];
  s = esc(s).replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return `\u0001${codes.length - 1}\u0001`; });
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>");
  return s.replace(/\u0001(\d+)\u0001/g, (_, i) => `<code>${codes[+i]}</code>`);
}
/* free reasoning models leak <think> blocks (sometimes cut off mid-thought) */
function stripThink(s) {
  return String(s || "").replace(/<(think|thinking|thought|reasoning)>[\s\S]*?<\/\1>/gi, "")
    .replace(/<(think|thinking|thought|reasoning)>[\s\S]*$/i, "").replace(/^\s+/, "");
}
function md(src) {
  const blocks = [];
  src = stripThink(src).replace(/\r\n/g, "\n").replace(/```([\w+#.-]*)[^\n]*\n([\s\S]*?)(```|$)/g, (_, l, c) => { blocks.push(c.replace(/\n$/, "")); return `\n\u0000${blocks.length - 1}\u0000\n`; });
  const out = []; let para = [], list = null;
  const fp = () => { if (para.length) { out.push(`<p>${para.map(inlineMd).join("<br>")}</p>`); para = []; } };
  const fl = () => { if (list) { out.push(`<${list.t}>${list.i.map((x) => `<li>${inlineMd(x)}</li>`).join("")}</${list.t}>`); list = null; } };
  for (const line of src.split("\n")) {
    let m;
    if ((m = line.match(/^\u0000(\d+)\u0000$/))) { fp(); fl(); out.push(`<pre><code>${esc(blocks[+m[1]])}</code></pre>`); continue; }
    if (!line.trim()) { fp(); fl(); continue; }
    if ((m = line.match(/^(#{1,4})\s+(.*)$/))) { fp(); fl(); out.push(`<h${m[1].length}>${inlineMd(m[2])}</h${m[1].length}>`); continue; }
    if ((m = line.match(/^>\s?(.*)$/))) { fp(); fl(); out.push(`<blockquote>${inlineMd(m[1])}</blockquote>`); continue; }
    if ((m = line.match(/^\s*[-*+]\s+(.*)$/)) || (m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
      const t = /^\s*\d/.test(line) ? "ol" : "ul"; fp();
      if (list && list.t !== t) fl(); if (!list) list = { t, i: [] }; list.i.push(m[1]); continue;
    }
    fl(); para.push(line);
  }
  fp(); fl();
  return out.join("");
}

/* ═══ ENGINE STATE & SIDEBAR ═════════════════════════════════════════════ */
function applyState(st) {
  S.st = st;
  S.busy = new Set(st.busy || []);
  if (st.servers) S.servers = st.servers;
  S.browserOpen = !!st.browser?.open;
  const e = st.engine || {};
  $("eng-dot").className = "dot " + e.status;
  const label = { ready: "Agent ready", nomodel: "No model set up" }[e.status] || e.status;
  $("eng-text").textContent = label;
  $("eng-text").title = e.detail || "";
  $("btn-approve").classList.toggle("on", !!st.approve);
  const m = (st.models || []).find((x) => x.id === st.model);
  $("model-name").textContent = m ? m.label : "Choose a model";
  if (!S.project && st.projects?.length) S.project = st.projects[0].path;
  renderServers();
  if (!S.cur) renderHome();
  renderCtx();
}

async function loadThreads() {
  try {
    const d = await api("/api/cantocode/threads");
    S.threads = d.threads || []; S.projects = d.projects || [];
  } catch (e) { /* engine still starting */ }
  renderSidebar();
}

function groups() {
  const map = new Map();
  for (const p of S.projects) map.set(normPath(p.path), { path: p.path, name: p.name || baseName(p.path), threads: [], used: p.used || 0 });
  for (const t of S.threads) {
    const k = normPath(t.directory);
    if (!map.has(k)) map.set(k, { path: t.directory, name: baseName(t.directory), threads: [], used: 0 });
    map.get(k).threads.push(t);
  }
  return [...map.values()].sort((a, b) => Math.max(b.used, b.threads[0]?.updated || 0) - Math.max(a.used, a.threads[0]?.updated || 0));
}

function renderSidebar() {
  const box = $("projects");
  const collapsed = new Set(prefs.get("collapsed", []));
  const gs = groups();
  box.innerHTML = gs.length ? "" : `<div class="sb-empty">Add a project folder to start a thread.</div>`;
  for (const g of gs) {
    const k = normPath(g.path);
    const el = document.createElement("div");
    el.className = "proj" + (collapsed.has(k) ? " collapsed" : "");
    el.innerHTML = `<button class="proj-row" title="${esc(g.path)}">${icon("folder", "sm")}<b>${esc(g.name)}</b><span class="count">${g.threads.length || ""}</span></button><div class="th-list"></div>`;
    el.querySelector(".proj-row").onclick = () => {
      el.classList.toggle("collapsed");
      const c = new Set(prefs.get("collapsed", []));
      el.classList.contains("collapsed") ? c.add(k) : c.delete(k);
      prefs.set("collapsed", [...c]);
    };
    el.querySelector(".proj-row").oncontextmenu = (e) => { e.preventDefault(); newThread(g.path); };
    const list = el.querySelector(".th-list");
    for (const t of g.threads) {
      const row = document.createElement("button");
      row.className = "th-row" + (t.id === S.cur ? " sel" : "");
      row.innerHTML = `<span class="t">${esc(t.title)}</span>${S.busy.has(t.id) ? '<span class="spin"></span>' : `<time>${ago(t.updated)}</time>`}<span class="ib more" title="More">${icon("more", "sm")}</span>`;
      row.onclick = (e) => {
        if (e.target.closest(".more")) return threadMenu(t, e.target.closest(".more"));
        go("#/t/" + t.id);
      };
      list.appendChild(row);
    }
    const nb = document.createElement("button");
    nb.className = "th-row"; nb.style.color = "var(--faint)";
    nb.innerHTML = `${icon("plus", "sm")}<span class="t">New thread</span>`;
    nb.onclick = () => newThread(g.path);
    list.appendChild(nb);
    box.appendChild(el);
  }
}

function threadMenu(t, anchor) {
  openMenu(anchor, [
    { icon: "edit", label: "Rename", run: () => renameThread(t) },
    { icon: "folder", label: "Show project folder", run: () => post("/api/cantocode/reveal", { path: t.directory, folder: true }).catch((e) => toast(e.message, true)) },
    { sep: true },
    { icon: "trash", label: "Delete thread", danger: true, run: () => deleteThread(t) },
  ]);
}
/* Switching model. A model from another provider shares nothing with the one
   that answered so far: it reads the whole thread from the start, so warn. */
async function pickModel(m) {
  const use = async () => { S.st.model = m.id; applyState(S.st); await post("/api/cantocode/settings", { model: m.id }).catch((err) => toast(err.message, true)); };
  if (!S.cur || m.id === S.st?.model) return use();
  let ctx = null;
  try { ctx = await api(`/api/cantocode/threads/${S.cur}/context`); } catch { /* no warning without facts */ }
  if (!ctx || !ctx.tokens) return use();
  const models = S.st?.models || [];
  const prev = models.find((x) => x.id === (ctx.last_model || S.st.model));
  if (prev && prev.provider_id === m.provider_id) return use();
  const choice = await switchWarning(m, prev, ctx.tokens);
  if (choice === "switch") return use();
  if (choice === "new") { await use(); newThread(S.th?.info?.directory); }
}
function switchWarning(m, prev, tokens) {
  const k = tokens >= 1000 ? `${Math.round(tokens / 1000)}k` : String(tokens);
  const from = prev ? `${esc(prev.label)}${prev.provider ? ` (${esc(prev.provider)})` : ""}` : "another model";
  const to = `${esc(m.label)}${m.provider ? ` (${esc(m.provider)})` : ""}`;
  return new Promise((resolve) => {
    const d = modal(`<h3>Switch provider mid-chat?</h3>
      <p>This chat was answered by ${from}. ${to} is from a different provider and doesn't share its memory: it reads the <b>whole conversation from the beginning</b>, about <b>${k} tokens</b>, before it replies.</p>
      <ul class="switch-notes">
        <li>The first reply is slower and uses more of ${esc(m.provider || "the provider")}'s free quota.</li>
        ${tokens > 24000 ? "<li>A chat this long can go over a free tier's per-minute limit. CantoCode then uses a backup model.</li>" : ""}
        <li>Starting a new chat with it is quicker and cheaper if you don't need this history.</li>
      </ul>
      <div class="row"><button class="btn ghost" data-x>Cancel</button><button class="btn" data-new>New chat with it</button><button class="btn primary" data-ok>Switch anyway</button></div>`);
    let done = false;
    const finish = (v) => { if (!done) { done = true; d.close(); resolve(v); } };
    d.el.querySelector("[data-ok]").onclick = () => finish("switch");
    d.el.querySelector("[data-new]").onclick = () => finish("new");
    d.el.querySelectorAll("[data-x]").forEach((b) => b.addEventListener("click", () => finish("")));
    d.el.parentElement.addEventListener("mousedown", (e) => { if (e.target === d.el.parentElement) finish(""); });
  });
}
function renameThread(t) {
  const m = modal(`<h3>Rename thread</h3><input value="${esc(t.title)}"><div class="row"><button class="btn ghost" data-x>Cancel</button><button class="btn primary" data-ok>Rename</button></div>`);
  const inp = m.el.querySelector("input"); inp.select();
  const ok = async () => { const v = inp.value.trim(); if (!v) return; m.close(); await api(`/api/cantocode/threads/${t.id}`, { method: "PATCH", body: JSON.stringify({ title: v }) }).catch((e) => toast(e.message, true)); loadThreads(); };
  m.el.querySelector("[data-ok]").onclick = ok; inp.onkeydown = (e) => { if (e.key === "Enter") ok(); };
}
function deleteThread(t) {
  const m = modal(`<h3>Delete this thread?</h3><p>“${esc(t.title)}” and its history will be removed. Files in your project stay as they are.</p><div class="row"><button class="btn ghost" data-x>Cancel</button><button class="btn primary" data-ok style="background:var(--del);color:#fff">Delete</button></div>`);
  m.el.querySelector("[data-ok]").onclick = async () => {
    m.close();
    await api(`/api/cantocode/threads/${t.id}`, { method: "DELETE" }).catch((e) => toast(e.message, true));
    if (S.cur === t.id) go("#/new");
    loadThreads();
  };
}

/* ═══ ROUTING ════════════════════════════════════════════════════════════ */
function go(h) { if (location.hash !== h) location.hash = h; else route(); }
function route() {
  const m = location.hash.match(/^#\/t\/(.+)$/);
  if (m) openThread(m[1]); else { S.cur = null; S.th = null; renderHome(); renderSidebar(); renderAsk(); renderBtw(); refreshCtx(); }
}
function newThread(path) {
  if (path) { S.project = path; prefs.set("project", path); }
  go("#/new");
  setTimeout(() => $("input").focus(), 50);
}

/* ═══ HOME / SETUP ═══════════════════════════════════════════════════════ */
const STARTERS = [
  ["rocket", "Build a landing page and check it in the browser"],
  ["bug", "Find and fix the bug in…"],
  ["eye", "Explain how this project is structured"],
  ["task", "Write tests for the most important code"],
];
let crewTimer = null;
function renderHome() {
  loadCommands();
  if (S.mobileDir !== phoneDir()) { S.mobileDir = phoneDir(); refreshMobile(true); }
  if (S.cur) return;
  const e = S.st?.engine?.status;
  $("topbar").classList.remove("lined");
  $("title").innerHTML = "";
  $("top-actions").innerHTML = "";
  const v = $("view");
  if (e === "nomodel") { renderSetup(); return; }
  $("dock").classList.remove("hidden");
  const name = S.project ? baseName(S.project) : "";
  v.innerHTML = `<div class="hero">
      <div class="crew" id="crew"></div>
      <h1>${name ? `What should we build in <button id="hero-proj">${esc(name)}</button>?` : "What should we build?"}</h1>
      <p>${name ? "CantoCode reads your code, makes the change, runs it and checks it in a live browser." : "Pick a project folder to get started."}</p>
      ${name ? "" : `<button class="btn primary" id="hero-add">${icon("folderPlus", "sm")}Choose a project folder</button>`}
      <div class="starters" id="starters"></div>
    </div>`;
  const crew = $("crew");
  [["pixel", "idle"], ["echo", "wave"], ["tempo", "idle"]].forEach(([k, p], i) => {
    const m = mascot(k, p, i === 1 ? "lead" : "");
    m.title = { pixel: "Pixel checks your app in the browser", echo: "Echo talks things through", tempo: "Tempo writes the code" }[k];
    m.onclick = () => { m.classList.remove("hop"); void m.offsetWidth; m.classList.add("hop"); setPose(m, "wave"); setTimeout(() => setPose(m, "idle"), 1600); };
    crew.appendChild(m);
  });
  clearInterval(crewTimer);
  crewTimer = setInterval(() => {
    const ms = [...document.querySelectorAll("#crew .mascot")];
    if (!ms.length) return clearInterval(crewTimer);
    const m = ms[Math.floor(Math.random() * ms.length)];
    const pose = ["wave", "peek", "think", "type"][Math.floor(Math.random() * 4)];
    setPose(m, pose); setTimeout(() => setPose(m, m.classList.contains("lead") ? "wave" : "idle"), 2400);
  }, 3800);
  $("hero-proj")?.addEventListener("click", (e) => projectMenu(e.currentTarget));
  $("hero-add")?.addEventListener("click", pickProject);
  const st = $("starters");
  if (name) for (const [ic, t] of STARTERS) {
    const b = document.createElement("button"); b.className = "starter";
    b.innerHTML = `${icon(ic, "sm")}${esc(t)}`;
    b.onclick = () => { $("input").value = t.endsWith("…") ? t.slice(0, -1) + " " : t; fit(); $("input").focus(); };
    st.appendChild(b);
  }
  renderCtx(); syncSend();
}
function renderSetup() {
  const e = S.st.engine;
  $("dock").classList.add("hidden");
  $("view").innerHTML = `<div class="setup"><div class="setup-card">
      <div class="crew" style="justify-content:center"></div>
      <h2>CantoCode needs a model</h2>
      <p>${esc(e.detail || "Add a model provider key in CantoWork settings.")}</p>
      <button class="btn primary" id="setup-go">Open provider settings</button>
    </div></div>`;
  $("view").querySelector(".crew").appendChild(mascot("tempo", "wave", "lead"));
  $("setup-go").addEventListener("click", () => { location.href = "app.html#/settings/providers"; });
}

function renderCtx() {
  const c = $("ctx");
  const dir = S.cur ? S.th?.info?.directory : S.project;
  c.innerHTML = `<button id="ctx-proj" title="${esc(dir || "")}">${icon("folder", "sm")}<span>${esc(dir ? baseName(dir) : "Choose project")}</span>${S.cur ? "" : icon("chevDown", "sm")}</button>
    <button title="CantoCode works directly on this computer">${icon("monitor", "sm")}<span>This computer</span></button><span class="spacer"></span>`;
  $("ctx-proj").onclick = (e) => S.cur ? post("/api/cantocode/reveal", { path: dir, folder: true }).catch(() => {}) : projectMenu(e.currentTarget);
}
function projectMenu(anchor) {
  const items = [{ label: "Projects", header: true }];
  for (const g of groups()) items.push({ icon: "folder", label: g.name, sub: g.path, checked: normPath(g.path) === normPath(S.project), run: () => { S.project = g.path; prefs.set("project", g.path); renderHome(); } });
  items.push({ sep: true }, { icon: "folderPlus", label: "Add a project folder…", run: pickProject });
  openMenu(anchor, items);
}
async function pickProject() {
  try {
    const r = await post("/api/cantocode/projects/pick");
    if (r.cancelled) return;
    S.project = r.path; prefs.set("project", r.path);
    await loadThreads();
    if (!S.cur) renderHome();
    toast(`Added ${r.name}`);
  } catch (e) { toast(e.message, true); }
}

/* ═══ THREAD VIEW ════════════════════════════════════════════════════════ */
async function openThread(id) {
  S.cur = id;
  renderSidebar();
  $("dock").classList.remove("hidden");
  $("view").innerHTML = `<div class="stage-inner"><div class="now"><span class="spin"></span><span class="txt">Opening thread…</span></div></div>`;
  try {
    const d = await api(`/api/cantocode/threads/${id}`);
    if (S.cur !== id) return;
    S.th = { info: d.info, msgs: new Map(), turns: d.turns || [] };
    for (const m of d.messages || []) S.th.msgs.set(m.id, toMsg(m));
    S.perms.set(id, d.approvals || []);
    S.questions.set(id, d.questions || []);
    if (d.busy) S.busy.add(id); else S.busy.delete(id);
    if (d.live?.started) S.turnStart.set(id, d.live.started * 1000);
    if (d.live?.waiting) S.waiting.set(id, d.live.waiting); else S.waiting.delete(id);
    if (d.live?.persistent && d.live.persistent.state !== "ended") S.persist.set(id, d.live.persistent); else S.persist.delete(id);
    if (d.live?.notice) S.notice.set(id, d.live.notice); else S.notice.delete(id);
    if (d.live?.mode) S.modes.set(id, d.live.mode);
  } catch (e) {
    $("view").innerHTML = `<div class="stage-inner"><div class="errbox">${esc(e.message)}</div></div>`;
    return;
  }
  renderTop(); renderCtx(); renderThread(true); syncSend(); renderAsk(); renderBtw(); refreshCtx();
}
function renderTop() {
  loadCommands();
  if (S.mobileDir !== phoneDir()) { S.mobileDir = phoneDir(); refreshMobile(true); }
  const t = S.th?.info || {};
  $("topbar").classList.add("lined");
  $("title").innerHTML = `<b></b><small>${icon("folder", "sm")}<span></span></small>`;
  $("title").querySelector("b").textContent = t.title || "Thread";
  $("title").querySelector("small span").textContent = baseName(t.directory || "");
  const a = $("top-actions");
  a.innerHTML = "";
  const files = S.th.turns.filter((x) => x.files?.length && !x.reverted).reduce((n, x) => n + x.files.length, 0);
  if (files) {
    const b = document.createElement("button"); b.className = "pill";
    b.innerHTML = `${icon("diff", "sm")}${files} file change${files > 1 ? "s" : ""}`;
    b.onclick = () => openSide("diff", null);
    a.appendChild(b);
  }
  const live = S.servers.filter((s) => s.alive);
  if (live.length) {
    const b = document.createElement("button"); b.className = "pill";
    b.innerHTML = `<i class="live"></i>${live.length === 1 ? esc(live[0].url || "Server running") : `${live.length} servers`}`;
    b.onclick = () => openSide("web");
    a.appendChild(b);
  }
  const wb = document.createElement("button"); wb.className = "ib" + (S.side.open ? " on" : ""); wb.title = "Web preview";
  wb.innerHTML = icon("globe"); wb.onclick = () => S.side.open ? closeSide() : openSide("web");
  a.appendChild(wb);
  const mb = document.createElement("button"); mb.className = "ib"; mb.title = "More"; mb.innerHTML = icon("more");
  mb.onclick = () => { const t2 = S.threads.find((x) => x.id === S.cur) || { id: S.cur, title: t.title, directory: t.directory }; threadMenu(t2, mb); };
  a.appendChild(mb);
}

/* a message from the backend → {info, parts: Map} (times in ms) */
function toMsg(m) {
  return { info: { id: m.id, role: m.role, modelID: m.model || "", error: m.error || "", mode: m.mode || "",
    time: { created: (m.created || 0) * 1000, completed: m.completed ? m.completed * 1000 : null } },
    parts: new Map((m.parts || []).map((p) => [p.id, p])) };
}

/* turn grouping: a user message, then every assistant message until the next user message */
function turnGroups() {
  const msgs = [...S.th.msgs.values()].sort((a, b) => (a.info.time?.created || 0) - (b.info.time?.created || 0));
  const out = [];
  for (const m of msgs) {
    if (m.info.role === "user") out.push({ user: m, asst: [] });
    else if (out.length) out[out.length - 1].asst.push(m);
    else out.push({ user: null, asst: [m] });
  }
  return out;
}
function partsOf(msgs) {
  const ps = [];
  for (const m of msgs) for (const p of m.parts.values()) ps.push(p);
  return ps;
}

// Streaming sends a delta per token; repainting the live turn that often made
// the whole app flicker and stall. At most ~8 paints a second is plenty.
let renderQueued = false, lastPaint = 0;
const PAINT_GAP = 120;
function queueRender() {
  if (renderQueued) return;
  renderQueued = true;
  const run = () => requestAnimationFrame(() => { renderQueued = false; lastPaint = Date.now(); renderThread(false); });
  const wait = PAINT_GAP - (Date.now() - lastPaint);
  if (wait > 0) setTimeout(run, wait); else run();
}

/* Update `a` in place to look like `b`, keeping every node that didn't change.
   Replacing the live turn wholesale restarted spinners and the mascot,
   collapsed open steps and flashed the page on every streamed token. */
function morph(a, b) {
  if (a.nodeType !== b.nodeType || a.nodeName !== b.nodeName) { a.replaceWith(b); return; }
  if (a.nodeType === 3) { if (a.nodeValue !== b.nodeValue) a.nodeValue = b.nodeValue; return; }
  if (a.nodeType !== 1) return;
  if ((a.dataset.k || b.dataset.k) && a.dataset.k !== b.dataset.k) { a.replaceWith(b); return; }
  if ((a.className.split?.(" ")[0] || "") !== (b.className.split?.(" ")[0] || "")) { a.replaceWith(b); return; }
  if (a.dataset.sig && a.dataset.sig === b.dataset.sig) return;      // a step that hasn't changed
  if (a.isEqualNode(b)) return;
  for (const at of [...a.attributes]) if (!b.hasAttribute(at.name)) a.removeAttribute(at.name);
  for (const at of [...b.attributes]) if (a.getAttribute(at.name) !== at.value) a.setAttribute(at.name, at.value);
  if (b.onclick && !a.onclick) a.onclick = b.onclick;
  const ak = [...a.childNodes], bk = [...b.childNodes];
  for (let i = 0; i < bk.length; i++) {
    if (i < ak.length) morph(ak[i], bk[i]); else a.appendChild(bk[i]);
  }
  for (let i = bk.length; i < ak.length; i++) ak[i].remove();
}
function renderThread(force) {
  if (!S.th) return;
  const stage = $("stage");
  const nearBottom = stage.scrollHeight - stage.scrollTop - stage.clientHeight < 140;
  const gs = turnGroups();
  let inner = $("view").querySelector(".stage-inner");
  if (!inner || force) { $("view").innerHTML = `<div class="stage-inner"></div>`; inner = $("view").querySelector(".stage-inner"); }
  const busy = S.busy.has(S.cur);
  if (gs.length) inner.querySelector(":scope > .hero")?.remove();
  const imp = S.th.info.imported;
  inner.querySelector(":scope > .imp-banner")?.remove();
  if (imp) {
    // a session brought over from Codex / Claude Code (core/importers/threads.py)
    const b = document.createElement("div");
    b.className = "imp-banner";
    const when = imp.imported_at ? new Date(imp.imported_at * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "";
    b.innerHTML = `<div><b>Imported from ${esc(imp.name || "another agent")}</b><small>${when ? `Brought over on ${when}` : ""}${imp.branch ? ` · branch ${esc(imp.branch)}` : ""}${imp.files ? ` · ${imp.files} file${imp.files > 1 ? "s" : ""} changed` : ""}. ${imp.briefed
      ? "CantoCode has read the session and carries on from here."
      : `Send a message to carry on — CantoCode first reads the whole session and checks the project files, since they may have changed.`}</small></div>`;
    inner.prepend(b);
  }
  // re-render only what changed: groups are keyed by their user message id
  const keep = new Set();
  gs.forEach((g, i) => {
    const key = g.user?.info.id || "g" + i;
    keep.add(key);
    const last = i === gs.length - 1;
    const sig = groupSig(g, last && busy);
    let el = inner.querySelector(`[data-key="${CSS.escape(key)}"]`);
    if (el && el.dataset.sig === sig && !last) return;
    const fresh = renderGroup(g, last, last && busy);
    fresh.dataset.key = key; fresh.dataset.sig = sig;
    if (el) morph(el, fresh); else inner.appendChild(fresh);
  });
  inner.querySelectorAll("[data-key]").forEach((el) => { if (!keep.has(el.dataset.key)) el.remove(); });
  if (!gs.length) inner.innerHTML = `<div class="hero" style="min-height:50vh"><p>Send a message to start.</p></div>`;
  if (force || nearBottom) requestAnimationFrame(() => { stage.scrollTop = stage.scrollHeight; });
}
function groupSig(g, live) {
  let n = 0;
  for (const p of partsOf(g.asst)) n += (p.text?.length || 0) + (p.status || "").length + (p.output?.length || 0);
  const t = S.th.turns.find((x) => g.asst.some((m) => m.info.id === x.messageID));
  const w = S.waiting.get(S.cur);
  const ps = S.persist.get(S.cur);
  return `${g.asst.length}:${n}:${live}:${t ? (t.reverted ? "r" : "s") : ""}:${(S.perms.get(S.cur) || []).length}:${w ? w.until + ":" + w.attempt : ""}:${S.notice.get(S.cur) || ""}:${ps ? ps.state + ps.until : ""}`;
}

function renderGroup(g, last, live) {
  const wrap = document.createElement("div");
  if (g.user) {
    const text = [...g.user.parts.values()].filter((p) => p.type === "text").map((p) => p.text).join("\n");
    const u = document.createElement("div"); u.className = "u-msg";
    u.innerHTML = `<div class="bubble"></div>`; u.querySelector(".bubble").textContent = text;
    wrap.appendChild(u);
  }
  if (!g.asst.length && !live) return wrap;
  const parts = partsOf(g.asst);
  const asstIds = g.asst.map((m) => m.info.id);
  const summary = S.th.turns.find((t) => asstIds.includes(t.messageID));
  const texts = parts.filter((p) => p.type === "text" && (p.text || "").trim());
  const finalText = texts.length ? texts[texts.length - 1] : null;
  const steps = parts.filter((p) => p.type === "reasoning" || p.type === "tool" || (p.type === "text" && p !== finalText && (p.text || "").trim()));
  const t0 = (g.user?.info.time?.created) || (g.asst[0]?.info.time?.created) || Date.now();
  const t1 = live ? Date.now() : Math.max(...g.asst.map((m) => m.info.time?.completed || m.info.time?.created || t0), t0);

  const a = document.createElement("div"); a.className = "a-turn";
  const head = document.createElement("div"); head.className = "a-head";
  const lastTool = [...parts].reverse().find((p) => p.type === "tool" || p.type === "reasoning");
  const pose = !live ? "idle" : lastTool?.type === "reasoning" ? "think" : "type";
  head.append(mascot(live ? "pixel" : "echo", pose));
  const model = g.asst[0]?.info.modelID || "";
  const mode = g.asst.map((m) => m.info.mode).find((x) => x && x !== "build") || (live ? S.modes.get(S.cur) : "");
  const modeChip = mode === "plan" ? `<span class="mode-chip plan">Plan mode</span>` : mode === "goal" ? `<span class="mode-chip goal">Long-running goal</span>` : "";
  const modelName = (S.st?.models || []).find((x) => x.id === model)?.label || model.split("/").pop().replace(/[:\-_.]free$/i, "");
  head.insertAdjacentHTML("beforeend", `<b>CantoCode</b><small>${esc(modelName)}</small>${modeChip}`);
  a.appendChild(head);

  // work log (live: open + "now" line; done: collapsed "Worked for …")
  const key = g.user?.info.id || "x";
  if (steps.length || live) {
    const work = document.createElement("div");
    const open = live || S.openWork.has(key);
    work.className = "work" + (open ? " open" : "");
    const n = steps.filter((p) => p.type === "tool").length;
    work.innerHTML = `<button class="work-head">${icon("chevRight", "sm chev")}<span class="${live ? "shimmer" : ""}">${live ? `Working for <span data-timer="${t0}">${dur((Date.now() - t0) / 1000)}</span>` : `Worked for ${dur((t1 - t0) / 1000)}`}</span>${n ? `<span style="color:var(--faint)">· ${n} step${n > 1 ? "s" : ""}</span>` : ""}</button><div class="work-body"></div>`;
    work.querySelector(".work-head").onclick = () => { work.classList.toggle("open"); work.classList.contains("open") ? S.openWork.add(key) : S.openWork.delete(key); };
    const body = work.querySelector(".work-body");
    for (const p of steps) body.appendChild(renderStep(p, live));
    a.appendChild(work);
    if (live) {
      const plan = [...parts].reverse().find((p) => p.type === "tool" && p.tool === "todo" && p.meta?.todos?.length);
      if (plan) {
        const done = plan.meta.todos.filter((t) => t.status === "completed").length;
        const pin = document.createElement("div"); pin.className = "plan-pin"; pin.dataset.k = "plan";
        pin.innerHTML = `<div class="plan-pin-head">${icon("task", "sm")}<b>Plan</b><small>${done} of ${plan.meta.todos.length} done</small></div><ul class="todo"></ul>`;
        const ul = pin.querySelector("ul");
        for (const t of plan.meta.todos) ul.insertAdjacentHTML("beforeend", `<li class="${t.status === "completed" ? "done" : t.status === "in_progress" ? "active" : t.status === "cancelled" ? "cancelled" : ""}"><span class="box"></span>${esc(t.content || "")}</li>`);
        a.appendChild(pin);
      }
      const ps = S.persist.get(S.cur);
      if (ps) a.appendChild(persistBar(ps, S.cur));
      const w = S.waiting.get(S.cur);
      if (w) a.appendChild(waitBanner(w, S.cur));
      else a.appendChild(nowLine(parts, finalText));
    }
  }
  // approvals waiting on the user
  if (last) for (const pr of S.perms.get(S.cur) || []) a.appendChild(approvalCard(pr));
  const err = (last ? S.errors.get(S.cur) : null) || g.asst.map((m) => m.info.error).find(Boolean);
  if (err) a.insertAdjacentHTML("beforeend", `<div class="errbox">${esc(err)}</div>`);

  if (finalText) {
    const body = document.createElement("div");
    body.className = "md" + (live && finalText === parts[parts.length - 1] ? " caret" : "");
    body.innerHTML = md(finalText.text);
    a.appendChild(body);
  }
  // evidence
  if (!live) {
    const cards = document.createElement("div"); cards.className = "cards";
    if (summary?.files?.length) cards.appendChild(filesCard(summary, last));
    const usedBrowser = parts.some((p) => p.type === "tool" && /^browser_/.test(p.tool));
    if (usedBrowser || summary?.shots?.length) cards.appendChild(webCard(parts, summary));
    const cmds = parts.filter((p) => p.type === "tool" && (p.tool === "run_command" || p.tool === "run_python") && p.status === "completed");
    if (cards.children.length) a.appendChild(cards);
    const foot = document.createElement("div"); foot.className = "turn-foot";
    foot.innerHTML = `<button class="ib" title="Copy reply">${icon("copy", "sm")}</button><span>${new Date(t1).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}${summary?.tokens ? ` · ${(summary.tokens / 1000).toFixed(1)}k tokens` : ""}${cmds.length ? ` · ${cmds.length} command${cmds.length > 1 ? "s" : ""}` : ""}</span>`;
    foot.querySelector("button").onclick = (e) => copy(finalText?.text || "", e.currentTarget);
    a.appendChild(foot);
  }
  wrap.appendChild(a);
  return wrap;
}

/* one step of the work log */
function describe(p) {
  if (p.type === "reasoning") return { kind: "think", text: p.text || "" };
  if (p.type === "text") return { kind: "note", text: p.text || "" };
  const inp = p.input || {}, meta = p.meta || {};
  const done = p.status === "completed", err = p.status === "error";
  const ing = (a, b) => (done || err ? a : b);
  const tool = p.tool || "";
  const out = p.output || "";
  const path = inp.path || "";
  const delta = (a, d) => (a !== undefined ? `<span class="adds">+${a}</span><span class="dels">−${d || 0}</span>` : "");
  const asked = () => {
    const req = meta.question || { questions: meta.questions || [] };
    const q = (req.questions || [])[0];
    return { q: q ? q.question + ((req.questions || []).length > 1 ? ` (+${req.questions.length - 1} more)` : "") : "", a: meta.answer ? window.PromptKit?.answerSummary(req, meta.answer) : "" };
  };
  switch (tool) {
    case "run_command": return { icon: "terminal", lbl: ing(meta.background ? "Started" : "Ran", "Running"), val: `<code>${esc(inp.command || "")}</code>`, out,
      tail: meta.background ? `<span class="bg-tag">running in background · ${esc(meta.background)}</span>` : meta.exit ? `<span class="dels">exit ${esc(meta.exit)}</span>` : "" };
    case "wait": {
      const what = inp.process_id ? `${esc(inp.process_id)}${inp.until ? ` to print <code>${esc(inp.until)}</code>` : " to finish"}` : inp.url ? esc(inp.url) : `${esc(inp.seconds || 30)}s`;
      return { icon: "clock", lbl: ing({ exited: "Waited for", matched: "Waited for", url: "Waited for", time: "Waited", timeout: "Stopped waiting for" }[meta.waited] || "Waited for", "Waiting for"), val: what, out };
    }
    case "ask_user": { const x = asked(); return { icon: "help", lbl: p.status === "waiting" || p.status === "running" ? "Waiting for your answer" : "Asked you", val: esc(x.q), tail: x.a ? `<span class="answer">${esc(x.a)}</span>` : "" }; }
    case "exit_plan_mode": return { icon: "list", lbl: meta.approved ? "Plan approved" : p.status === "completed" ? "Plan sent back for changes" : "Waiting for plan approval", val: "", out: inp.plan || "" };
    case "goal_done": return { icon: "check", lbl: "Goal complete", val: esc(String(inp.summary || "").slice(0, 120)) };
    case "run_python": return { icon: "terminal", lbl: ing("Ran Python", "Running Python"), val: `<code>${esc(String(inp.code || "").split("\n")[0].slice(0, 80))}</code>`, out };
    case "manage_process": return { icon: "server", lbl: { list: "Listed processes", output: "Read process output", write: "Sent input to", wait: "Waited for", stop: "Stopped" }[inp.action] || "Managed process", val: esc(inp.id || ""), out };
    case "read_file": return { icon: "eye", lbl: ing("Read", "Reading"), val: esc(rel(path)) };
    case "write_file": {
      const existed = !!meta.existed;
      if (err) return { icon: "file", lbl: "Couldn't write", val: path ? esc(rel(path)) : "a file", out };
      return { icon: "file", lbl: ing(existed ? "Rewrote" : "Created", existed ? "Rewriting" : "Creating"), val: esc(rel(path)), tail: delta(meta.additions, meta.deletions), out: meta.diff || "" };
    }
    case "edit_file": return { icon: "pen", lbl: err ? "Couldn't edit" : ing("Edited", "Editing"), val: path ? esc(rel(path)) : "a file", tail: delta(meta.additions, meta.deletions), out: meta.diff || (err ? out : "") };
    case "search_files": return { icon: "search", lbl: ing("Searched for", "Searching for"), val: `<code>${esc(inp.pattern || inp.query || inp.glob || "")}</code>`, out };
    case "todo": return { icon: "task", lbl: meta.carried ? "Picked up the plan from earlier" : "Updated the plan", val: "", todos: meta.todos || [] };
    case "spawn_subagent": return { icon: "users", lbl: ing("Helpers finished", "Helpers working on"), val: esc(inp.goal || (inp.tasks || []).map((t) => t.goal).join(" · ")), out };
    case "start_server": return { icon: "server", lbl: ing("Started server", "Starting server"), val: `<code>${esc(inp.command || "")}</code>`, tail: meta.url ? esc(meta.url) : "", out };
    case "stop_server": return { icon: "server", lbl: "Stopped server", val: "" };
    case "server_logs": return { icon: "server", lbl: "Read server logs", val: "", out };
    case "browser_open": return { icon: "globe", lbl: ing("Opened", "Opening"), val: esc(inp.url || ""), out, browser: true };
    case "browser_click": return { icon: "cursor", lbl: ing("Clicked", "Clicking"), val: `“${esc(inp.target || "")}”`, out, browser: true };
    case "browser_type": return { icon: "cursor", lbl: ing("Typed into", "Typing into"), val: esc(inp.target || ""), out, browser: true };
    case "browser_scroll": return { icon: "cursor", lbl: "Scrolled", val: esc(inp.direction || "down"), browser: true };
    case "browser_console": return { icon: "bug", lbl: ing("Checked the console", "Checking the console"), val: "", out, browser: true };
    case "browser_close": return { icon: "globe", lbl: "Closed the browser", val: "" };
    case "browser_screenshot": return { icon: "camera", lbl: ing("Took a screenshot", "Taking a screenshot"), val: "", out, thumb: meta.shot ? shotUrl(meta.shot) : "", browser: true };
    case "web_search": return { icon: "search", lbl: ing("Searched the web for", "Searching the web for"), val: esc(inp.query || ""), out };
    case "use_plugin": return { icon: "plug", lbl: "Used a connected app", val: esc(inp.tool || inp.app || inp.action || ""), out };
    case "generate_image": return { icon: "image", lbl: ing("Generated an image", "Generating an image"), val: esc(inp.prompt || ""), out };
    case "describe_image": return { icon: "image", lbl: "Looked at", val: esc(rel(inp.path || "")), out };
    case "web_fetch": return { icon: "globe", lbl: ing("Read", "Reading"), val: esc(inp.url || ""), out };
    case "find_packages": return { icon: "box", lbl: ing("Searched packages for", "Searching packages for"), val: esc(inp.query || ""), out };
    case "phone_preview": return { icon: "phone", lbl: ing("Opened the phone preview", "Starting the phone preview"), val: esc(meta.expo_url || meta.url || ""), out };
    case "browser_device": return { icon: "monitor", lbl: ing("Switched the preview to", "Switching the preview to"), val: esc(inp.device || ""), out, browser: true };
    case "skill": {
      const a = inp.action || "list";
      const lbl = { list: "Checked the skills", use: ing("Used the skill", "Loading the skill"), search: ing("Searched skills for", "Searching skills for"),
        install: ing("Installed a skill", "Installing a skill"), create: ing("Saved a new skill", "Saving a new skill"), remove: "Removed the skill" }[a] || "Used skills";
      const val = a === "search" ? (inp.query || inp.name) : a === "install" ? (inp.source || inp.name) : (inp.name || "");
      return { icon: "sparkle", lbl, val: esc(val || ""), tail: meta.installed?.length ? esc(meta.installed.join(", ")) : "", out };
    }
    case "change_directory": return { icon: "folder", lbl: ing(inp.path === "-" ? "Went back to" : "Switched to", "Switching to"), val: esc(meta.directory || inp.path || ""), out };
    case "remember": return { icon: "bulb", lbl: "Remembered", val: esc(String(inp.note || "").slice(0, 120)) };
    case "mcp": {
      const a = inp.action || "list";
      const lbl = { list: "Checked MCP servers", tools: "Looked at MCP tools of", call: ing("Used", "Using"), search: ing("Searched MCP servers for", "Searching MCP servers for"),
        add: ing("Added the MCP server", "Adding the MCP server"), set_key: "Asked you for a key for", remove: "Removed the MCP server", enable: "Turned on", disable: "Turned off",
        restart: "Restarted", resources: "Listed resources of", read: "Read", prompts: "Listed prompts of", get_prompt: "Used a prompt from", logs: "Read the log of" }[a] || "Used MCP";
      const val = a === "call" ? `${inp.server || ""} › ${inp.tool || ""}` : a === "search" ? (inp.query || "") : a === "add" ? (inp.name || inp.registry_id || "") : a === "read" ? (inp.uri || "") : (inp.server || inp.key || "");
      return { icon: "plug", lbl, val: esc(val), out };
    }
    case "hook": return { icon: "shield", lbl: meta.blocked ? "Project check failed — continuing" : "Ran project checks", val: esc(inp.event || ""), out };
    default: {
      const m = /^mcp__(.+?)__(.+)$/.exec(tool);       // an MCP server's tool, called directly
      if (m) return { icon: "plug", lbl: ing("Used", "Using"), val: esc(`${m[1]} › ${m[2].replace(/_/g, " ")}`), out };
      return { icon: "box", lbl: ing("Used", "Using"), val: esc(tool.replace(/_/g, " ")), out };
    }
  }
}
function renderStep(p, live) {
  const d = describe(p);
  const el = document.createElement("div");
  const id = p.id;
  el.dataset.k = id;
  el.dataset.sig = `${p.status}|${(p.text || "").length}|${(p.output || "").length}|${JSON.stringify(p.meta || {}).length}|${S.openSteps.has(id)}|${live}`;
  if (d.kind === "think" || d.kind === "note") {
    if (!d.text.trim()) { el.className = "hidden"; return el; }
    el.className = "step think" + (S.openSteps.has(id) ? " open" : "");
    if (d.kind === "note") el.style.fontStyle = "normal";
    el.innerHTML = `<div class="tx"></div>`;
    el.querySelector(".tx").textContent = d.text.trim();
    el.onclick = () => { el.classList.toggle("open"); el.classList.contains("open") ? S.openSteps.add(id) : S.openSteps.delete(id); };
    return el;
  }
  const st = p.status;
  el.className = "step" + (st === "error" ? " err" : "") + (st === "running" || st === "pending" || st === "waiting" ? " run" : "") + (S.openSteps.has(id) ? " open" : "");
  const running = st === "running" || st === "pending" || (st === "waiting" && live);
  el.innerHTML = `<div class="step-line">${running ? '<span class="spin"></span>' : icon(st === "error" ? "alert" : d.icon, "sm")}<span class="lbl">${esc(d.lbl)}</span><span class="val">${d.val || ""}</span><span class="tail">${d.tail || ""}${d.out ? `<button class="step-toggle" title="Show output">${icon("chevDown", "sm")}</button>` : ""}</span></div>`;
  if (d.out) {
    const o = document.createElement("div"); o.className = "step-out"; o.textContent = String(d.out).slice(0, 20000);
    el.appendChild(o);
    el.querySelector(".step-line").onclick = () => { el.classList.toggle("open"); el.classList.contains("open") ? S.openSteps.add(id) : S.openSteps.delete(id); };
    el.querySelector(".step-line").style.cursor = "pointer";
  }
  if (d.todos?.length) {
    const ul = document.createElement("ul"); ul.className = "todo";
    for (const t of d.todos) ul.insertAdjacentHTML("beforeend", `<li class="${t.status === "completed" ? "done" : t.status === "in_progress" ? "active" : ""}"><span class="box"></span>${esc(t.content || "")}</li>`);
    el.appendChild(ul);
  }
  if (d.thumb) {
    const img = document.createElement("img"); img.className = "thumb"; img.src = d.thumb; img.alt = "Screenshot";
    img.onclick = () => lightbox(d.thumb); el.appendChild(img);
  }
  return el;
}
function nowLine(parts, finalText) {
  const running = [...parts].reverse().find((p) => p.type === "tool" && p.status === "running");
  const real = parts.filter((p) => p.type === "tool" || p.type === "reasoning" || p.type === "text");
  const lastP = real[real.length - 1];
  let txt = "Getting started";
  const waitingQ = [...parts].reverse().find((p) => p.type === "tool" && p.status === "waiting");
  const note = S.notice.get(S.cur);
  if (note) txt = esc(note);
  else if (waitingQ) txt = "Waiting for your answer below";
  else if (running) { const d = describe(running); txt = `${d.lbl} ${d.val || ""}`; }
  else if (lastP?.type === "reasoning") txt = "Thinking it through";
  else if (lastP?.type === "text" && lastP === finalText) txt = "Writing the summary";
  else if (lastP?.type === "tool") txt = "Deciding the next step";
  const el = document.createElement("div"); el.className = "now";
  el.innerHTML = `<span class="spin"></span><span class="txt shimmer">${txt}</span>`;
  return el;
}
setInterval(() => document.querySelectorAll("[data-timer]").forEach((n) => { n.textContent = dur((Date.now() - +n.dataset.timer) / 1000); }), 1000);

function filesCard(sm, last) {
  const adds = sm.files.reduce((n, f) => n + f.additions, 0), dels = sm.files.reduce((n, f) => n + f.deletions, 0);
  const c = document.createElement("div"); c.className = "ecard" + (sm.reverted ? " reverted" : "");
  const canUndo = sm.undo && !sm.reverted && !S.busy.has(S.cur) && S.th.turns.filter((t) => t.files?.length && !t.reverted).slice(-1)[0] === sm;
  c.innerHTML = `<div class="ecard-head"><span class="ecard-ico">${icon("diff")}</span>
      <div class="ecard-title"><b>Edited ${sm.files.length} file${sm.files.length > 1 ? "s" : ""}</b><small><span class="adds">+${adds}</span> <span class="dels">−${dels}</span></small></div>
      ${canUndo ? `<button class="btn ghost" data-undo>${icon("undo", "sm")}Undo</button>` : ""}<button class="btn" data-view>View changes</button></div>
    <div class="file-rows"></div>`;
  const rows = c.querySelector(".file-rows");
  for (const f of sm.files) {
    const b = document.createElement("button"); b.className = "file-row";
    const parts = f.path.split("/"); const name = parts.pop();
    b.innerHTML = `<span class="p">${esc(parts.length ? parts.join("/") + "/" : "")}<b>${esc(name)}</b></span>${f.status !== "modified" ? `<span class="st ${f.status}">${f.status}</span>` : ""}<span class="adds">+${f.additions}</span><span class="dels">−${f.deletions}</span>`;
    b.onclick = () => openSide("diff", sm, f.path);
    rows.appendChild(b);
  }
  c.querySelector("[data-view]").onclick = () => openSide("diff", sm);
  c.querySelector("[data-undo]")?.addEventListener("click", async (e) => {
    e.currentTarget.disabled = true;
    try { const r = await post(`/api/cantocode/threads/${S.cur}/undo`, { messageID: sm.messageID }); sm.reverted = true; toast(`Restored ${r.restored} file${r.restored === 1 ? "" : "s"}`); renderThread(true); renderTop(); }
    catch (err) { toast(err.message, true); e.currentTarget.disabled = false; }
  });
  return c;
}
function webCard(parts, sm) {
  const opened = parts.filter((p) => p.type === "tool" && p.tool === "browser_open").map((p) => p.input?.url).filter(Boolean);
  const c = document.createElement("div"); c.className = "ecard";
  c.innerHTML = `<div class="ecard-head"><span class="ecard-ico web">${icon("globe")}</span>
      <div class="ecard-title"><b>Web preview</b><small>${esc(opened[opened.length - 1] || "Checked in the live browser")}</small></div>
      <button class="btn" data-open>${icon("external", "sm")}Open</button></div>`;
  if (sm?.shots?.length) {
    const strip = document.createElement("div"); strip.className = "shot-strip";
    for (const s of sm.shots) { const img = document.createElement("img"); img.src = shotUrl(s.path); img.alt = "Screenshot"; img.onclick = () => lightbox(img.src); strip.appendChild(img); }
    c.appendChild(strip);
  }
  c.querySelector("[data-open]").onclick = () => openSide("web");
  return c;
}
function approvalCard(pr) {
  const el = document.createElement("div"); el.className = "approval"; el.dataset.k = "ap-" + pr.id;
  el.innerHTML = `<b>CantoCode wants to ${esc(pr.title || "continue")}</b>${pr.risky ? `<small class="dels">This ${esc(pr.risky)}.</small>` : ""}<code></code><div class="row"><button class="btn ghost" data-r="reject">Deny</button>${pr.risky ? "" : `<button class="btn" data-r="always">Always allow</button>`}<button class="btn primary" data-r="once">Allow</button></div>`;
  el.querySelector("code").textContent = rel(pr.detail || "");
  el.querySelectorAll("[data-r]").forEach((b) => b.onclick = async () => {
    el.querySelectorAll("button").forEach((x) => x.disabled = true);
    try { await post(`/api/cantocode/permissions/${pr.id}`, { reply: b.dataset.r, threadID: pr.threadID }); }
    catch (e) { toast(e.message, true); }
    S.perms.set(pr.threadID, (S.perms.get(pr.threadID) || []).filter((x) => x.id !== pr.id));
    renderThread(false);
  });
  return el;
}

/* ═══ RIGHT PANEL ════════════════════════════════════════════════════════ */
function openSide(tab, summary = undefined, file = null) {
  S.side.open = true; S.side.tab = tab;
  if (summary !== undefined) S.side.summary = summary;
  $("side").classList.add("open");
  document.querySelectorAll(".side-tab").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  $("pane-web").classList.toggle("hidden", tab !== "web");
  $("pane-diff").classList.toggle("hidden", tab !== "diff");
  $("pane-phone").classList.toggle("hidden", tab !== "phone");
  $("side").classList.toggle("wide", tab === "phone");
  if (tab === "diff") renderDiffs(file); else if (tab === "phone") { renderPhone(); refreshMobile(); } else renderWeb();
  $("peek").classList.add("hidden");
  if (S.cur) renderTop();
}
function closeSide() {
  S.side.open = false; $("side").classList.remove("open");
  if (S.cur) renderTop();
  updatePeek();
}
function renderWeb() {
  const vp = $("viewport");
  if (S.frame && S.browserOpen) {
    $("web-url").textContent = S.frame.url || "";
    let img = vp.querySelector("img");
    if (!img) { vp.innerHTML = `<img alt="Live browser"><span class="rec"><i></i>Live</span>`; img = vp.querySelector("img"); }
    img.src = "data:image/jpeg;base64," + S.frame.image;
  } else {
    $("web-url").textContent = S.frame?.url || "No page open";
    vp.innerHTML = `<div class="idle"></div>`;
    const idle = vp.querySelector(".idle");
    idle.append(mascot("pixel", "peek"));
    idle.insertAdjacentHTML("beforeend", S.frame?.image ? `<img src="data:image/jpeg;base64,${S.frame.image}" alt="" style="width:100%;border-radius:10px;opacity:.55"><span>The browser is closed. This was the last view.</span>` : "<span>When CantoCode checks your app, you'll watch it here live.</span>");
  }
  renderServers();
}
function renderServers() {
  const box = $("servers");
  if (!box) return;
  box.innerHTML = "";
  for (const s of S.servers) {
    const el = document.createElement("span"); el.className = "srv" + (s.alive ? "" : " dead");
    el.innerHTML = `<i></i>${esc(s.url || s.command)}<button title="Stop server">${icon("x", "sm")}</button>`;
    el.querySelector("button").onclick = () => post(`/api/cantocode/servers/${s.id}/stop`).catch((e) => toast(e.message, true));
    el.title = `${s.command}\n${s.cwd}`;
    box.appendChild(el);
  }
}
/* ═══ PHONE: mobile app simulator + Expo Go QR (core/cantocode/mobile.py) ═ */
const DEVICES = {
  iphone: { label: "iPhone 15 Pro", w: 393, h: 852, r: 55, bezel: 12, top: 54, bottom: 34, notch: "island", os: "ios" },
  pixel: { label: "Pixel 8", w: 412, h: 915, r: 38, bezel: 11, top: 40, bottom: 24, notch: "punch", os: "android" },
  se: { label: "iPhone SE", w: 375, h: 667, r: 0, bezel: 14, top: 20, bottom: 0, notch: "classic", os: "ios" },
};
const phoneDir = () => (S.cur ? S.th?.info?.directory : S.project) || "";
let phoneTimer = null;
async function refreshMobile(force = false) {
  const dir = phoneDir();
  if (!dir) { S.mobile = null; updatePhoneTab(); return; }
  try {
    const st = await api(`/api/cantocode/mobile?directory=${encodeURIComponent(dir)}`);
    if (dir !== phoneDir()) return;
    const changed = force || JSON.stringify([st.app?.dir, st.stage, st.error, st.web_url, st.expo_url, st.tunnel, st.phone_errors]) !==
      JSON.stringify([S.mobile?.app?.dir, S.mobile?.stage, S.mobile?.error, S.mobile?.web_url, S.mobile?.expo_url, S.mobile?.tunnel, S.mobile?.phone_errors]);
    S.mobile = st;
    updatePhoneTab();
    if (changed && S.side.open && S.side.tab === "phone") renderPhone();
  } catch { /* backend busy */ }
  clearTimeout(phoneTimer);
  if (S.mobile?.stage) phoneTimer = setTimeout(refreshMobile, 2500);       // installing / starting
}
function updatePhoneTab() {
  const has = !!S.mobile?.app;
  $("tab-phone").classList.toggle("hidden", !has);
  if (!has && S.side.tab === "phone" && S.side.open) openSide("web");
}
function renderPhone() {
  const st = S.mobile || {}, app = st.app;
  const bar = $("ph-bar"), stage = $("ph-stage");
  if (!app) { bar.innerHTML = ""; stage.innerHTML = `<div class="empty-pane">No mobile app in this project yet. Ask CantoCode to build one.</div>`; return; }
  const devKey = prefs.get("phoneDevice", "iphone");
  const dev = DEVICES[devKey] || DEVICES.iphone;
  const running = !!st.web_url;
  bar.innerHTML = `<div class="ph-devices">${Object.entries(DEVICES).map(([k, d]) => `<button data-dev="${k}" class="${k === devKey ? "on" : ""}">${esc(d.label)}</button>`).join("")}</div>
    <span class="spacer"></span>
    ${running ? `<button class="ib" data-act="reload" title="Reload the app">${icon("refresh", "sm")}</button><button class="ib" data-act="open" title="Open in your browser">${icon("external", "sm")}</button><button class="ib" data-act="stop" title="Stop the dev server">${icon("power", "sm")}</button>` : ""}`;
  bar.querySelectorAll("[data-dev]").forEach((b) => b.onclick = () => { prefs.set("phoneDevice", b.dataset.dev); renderPhone(); });
  bar.querySelector('[data-act="reload"]')?.addEventListener("click", () => { const f = stage.querySelector("iframe"); if (f) f.src = f.src; });
  bar.querySelector('[data-act="open"]')?.addEventListener("click", () => window.open(st.web_url, "_blank"));
  bar.querySelector('[data-act="stop"]')?.addEventListener("click", () => post("/api/cantocode/mobile/stop", { directory: phoneDir() }).then(() => refreshMobile(true)).catch((e) => toast(e.message, true)));

  const bg = app.background || "#ffffff";
  const darkBg = (() => { const m = /^#?([0-9a-f]{6})$/i.exec(bg); if (!m) return false; const n = parseInt(m[1], 16); return (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) < 140; })();
  let screen;
  if (running) screen = `<iframe src="${esc(st.web_url)}" title="${esc(app.name)} on ${esc(dev.label)}" allow="clipboard-read; clipboard-write; geolocation; camera; microphone"></iframe>`;
  else if (st.stage) screen = `<div class="ph-msg"><span class="spin"></span><span>${st.stage === "installing" ? "Getting the app ready…" : st.stage === "tunnel" ? "Opening a tunnel…" : "Building your app…"}</span></div>`;
  else if (st.error) screen = `<div class="ph-msg err"><b>The app didn't start</b><small></small><button class="btn" data-act="start">Try again</button></div>`;
  else screen = `<div class="ph-msg"><b>${esc(app.name)}</b><small>${app.kind === "expo" ? "Expo app" : app.kind === "flutter" ? "Flutter app" : "React Native app"} · not running</small><button class="btn primary" data-act="start">Run on phone</button></div>`;
  const time = "9:41";
  const status = `<span class="t">${time}</span><span class="ic">${PH_ICONS}</span>`;
  stage.innerHTML = `<div class="ph-wrap"><div class="ph-scale"><div class="phone ${dev.notch} ${dev.os}${darkBg ? " dark" : ""}" style="--w:${dev.w}px;--h:${dev.h}px;--r:${dev.r}px;--bz:${dev.bezel}px;--top:${dev.top}px;--bottom:${dev.bottom}px;--appbg:${esc(bg)}">
      <div class="ph-screen"><div class="ph-status">${status}</div><div class="ph-app">${screen}</div>${dev.bottom ? `<div class="ph-home"><i></i></div>` : ""}</div>
      ${dev.notch === "island" ? `<div class="ph-island"></div>` : dev.notch === "punch" ? `<div class="ph-punch"></div>` : `<div class="ph-speaker"></div><div class="ph-button"></div>`}
    </div></div></div>${phoneQrCard(st)}`;
  const err = stage.querySelector(".ph-msg.err small"); if (err) err.textContent = String(st.error).split("\n").slice(0, 6).join("\n");
  stage.querySelectorAll('[data-act="start"]').forEach((b) => b.onclick = () => startPhone(false));
  stage.querySelectorAll("[data-net]").forEach((b) => b.onclick = () => { if ((b.dataset.net === "tunnel") !== !!st.tunnel) startPhone(b.dataset.net === "tunnel", true); });
  stage.querySelector("[data-copy]")?.addEventListener("click", () => { navigator.clipboard?.writeText(st.expo_url); toast("Link copied"); });
  fitPhone();
}
const PH_ICONS = `<svg viewBox="0 0 18 12" width="17" height="11"><rect x="0" y="8" width="3" height="4" rx="1"/><rect x="5" y="5.5" width="3" height="6.5" rx="1"/><rect x="10" y="3" width="3" height="9" rx="1"/><rect x="15" y="0" width="3" height="12" rx="1"/></svg>
  <svg viewBox="0 0 16 12" width="15" height="11"><path d="M8 11.5 5.6 9a3.4 3.4 0 0 1 4.8 0zM3.4 6.8a6.6 6.6 0 0 1 9.2 0l-1.4 1.4a4.6 4.6 0 0 0-6.4 0zM1.2 4.6a9.7 9.7 0 0 1 13.6 0l-1.4 1.4a7.7 7.7 0 0 0-10.8 0z"/></svg>
  <svg viewBox="0 0 27 12" width="25" height="11"><rect x=".5" y=".5" width="22" height="11" rx="3" fill="none" stroke="currentColor" opacity=".45"/><rect x="2" y="2" width="19" height="8" rx="1.8"/><rect x="24" y="4" width="2" height="4" rx="1" opacity=".45"/></svg>`;
function phoneQrCard(st) {
  const app = st.app;
  if (app.kind !== "expo") return `<div class="ph-card"><h4>Test on your phone</h4><p>${app.kind === "flutter"
    ? "Connect your phone with USB and run <code>flutter run</code> in the project to install it on the device."
    : "Run it on a device or emulator with <code>npx react-native run-android</code>."} QR codes work for Expo apps.</p></div>`;
  const nets = `<div class="ph-seg"><button data-net="lan" class="${st.tunnel ? "" : "on"}">Same Wi-Fi</button><button data-net="tunnel" class="${st.tunnel ? "on" : ""}">Any network</button></div>`;
  const broken = (st.phone_errors || []).length && st.expo_url;
  const qr = st.qr ? `<div class="ph-qr">${st.qr}</div><button class="ph-link" data-copy title="Copy link">${esc(st.expo_url)}${icon("copy", "sm")}</button>`
    : broken ? `<div class="ph-qr empty broken">${icon("alert")}<small>The app doesn't build for phones yet, so there's no QR code — Expo Go would only show an error. CantoCode is fixing it; the code appears once it builds.</small><pre>${esc(String(st.phone_errors[0]).slice(0, 400))}</pre></div>`
    : `<div class="ph-qr empty">${st.stage ? '<span class="spin"></span>' : icon("phone")}<small>${st.stage ? "The QR code appears when the app is running" : "Run the app to get its QR code"}</small></div>`;
  return `<div class="ph-card">
    <h4>Test on your phone</h4>
    <p>Scan with your phone to open <b>${esc(app.name)}</b> in Expo Go. It reloads as CantoCode edits the code.</p>
    ${qr}${nets}
    <ol class="ph-steps">
      <li>Install <b>Expo Go</b> — <a href="https://apps.apple.com/app/expo-go/id982107779" target="_blank" rel="noopener">App Store</a> · <a href="https://play.google.com/store/apps/details?id=host.exp.exponent" target="_blank" rel="noopener">Google Play</a></li>
      <li>iPhone: scan with the Camera app. Android: scan from inside Expo Go.</li>
    </ol>
    <details class="ph-help"><summary>Can't connect?</summary>
      <p>${st.tunnel ? "The tunnel works from any network; if it stalls, switch back to Same Wi-Fi." : `Your phone must be on the same Wi-Fi as this computer (${esc(st.lan_ip)}). If Windows asks, allow Node.js on private networks — or switch to <b>Any network</b>.`}
      Expo Go only opens apps made for its current SDK (this app uses SDK ${esc(app.sdk || "?")}).</p></details>
  </div>`;
}
async function startPhone(tunnel = false, restart = false) {
  S.mobile = { ...(S.mobile || {}), stage: "starting", error: "" };
  renderPhone();
  try { S.mobile = await post("/api/cantocode/mobile/start", { directory: phoneDir(), tunnel, restart }); }
  catch (e) { toast(e.message, true); }
  refreshMobile(true);
}
function fitPhone() {
  const stage = $("ph-stage"), wrap = stage?.querySelector(".ph-wrap"), phone = wrap?.querySelector(".phone");
  if (!phone) return;
  const card = stage.querySelector(".ph-card");
  const side = card && stage.clientWidth > 640;                      // QR card beside the phone when there's room
  stage.classList.toggle("beside", !!side);
  const fw = phone.offsetWidth, fh = phone.offsetHeight;
  const availW = (side ? stage.clientWidth - card.offsetWidth - 56 : stage.clientWidth - 32);
  const availH = side ? stage.clientHeight - 32 : Math.max(380, stage.clientHeight * 0.78);
  if (availW < 120 || availH < 120) return;           // the panel is still opening; the observer refits
  const s = Math.min(1, availW / fw, availH / fh);
  wrap.style.width = fw * s + "px"; wrap.style.height = fh * s + "px";
  wrap.querySelector(".ph-scale").style.transform = `scale(${s})`;
}
new ResizeObserver(() => { if (S.side.open && S.side.tab === "phone") fitPhone(); }).observe($("ph-stage"));

function renderDiffs(focus) {
  const box = $("diffs");
  const turns = S.side.summary ? [S.side.summary] : (S.th?.turns || []).filter((t) => t.files?.length && !t.reverted).slice().reverse();
  if (!turns.length) { box.innerHTML = `<div class="empty-pane">No file changes in this thread yet.</div>`; return; }
  box.innerHTML = "";
  for (const t of turns) for (const f of t.files) {
    const d = document.createElement("div"); d.className = "dfile"; d.dataset.path = f.path;
    d.innerHTML = `<div class="dfile-head"><span class="p"></span><span class="adds">+${f.additions}</span><span class="dels">−${f.deletions}</span><button class="ib" title="Open file">${icon("external", "sm")}</button></div><div class="dlines"></div>`;
    d.querySelector(".p").textContent = f.path;
    d.querySelector(".ib").onclick = () => post("/api/cantocode/reveal", { path: f.abs }).catch((e) => toast(e.message, true));
    d.querySelector(".dlines").innerHTML = diffHtml(f.patch);
    box.appendChild(d);
  }
  if (focus) box.querySelector(`[data-path="${CSS.escape(focus)}"]`)?.scrollIntoView({ block: "start" });
}
function diffHtml(patch) {
  const out = []; let o = 0, n = 0;
  for (const line of String(patch || "").split("\n")) {
    if (line.startsWith("---") || line.startsWith("+++")) continue;
    const h = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)/);
    if (h) { o = +h[1]; n = +h[2]; out.push(`<div class="dl hunk">${esc(line)}</div>`); continue; }
    if (line.startsWith("+")) out.push(`<div class="dl add"><span class="n">${n++}</span><span class="c">${esc(line.slice(1))}</span></div>`);
    else if (line.startsWith("-")) out.push(`<div class="dl del"><span class="n">${o++}</span><span class="c">${esc(line.slice(1))}</span></div>`);
    else if (line.startsWith(" ")) { out.push(`<div class="dl ctx"><span class="n">${n}</span><span class="c">${esc(line.slice(1))}</span></div>`); o++; n++; }
  }
  return out.join("") || `<div class="empty-pane">No text changes (binary file).</div>`;
}
function updatePeek() {
  const show = S.browserOpen && S.frame && !S.side.open && S.cur && S.busy.has(S.cur) && S.frame.threadID === S.cur;
  $("peek").classList.toggle("hidden", !show);
  if (show) { $("peek-img").src = "data:image/jpeg;base64," + S.frame.image; $("peek-url").textContent = (S.frame.url || "").replace(/^https?:\/\//, "").slice(0, 34); }
}

/* ═══ WAITING OUT RATE LIMITS ═══════════════════════════════════════════ */
/* Persistent mode status: ∞ working / sleeping / idle + Put to sleep */
function persistBar(ps, tid) {
  const el = document.createElement("div");
  el.className = "persist-bar " + (ps.state || "working");
  el.dataset.k = `persist-${tid}-${ps.state}-${ps.until || 0}`;
  const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const text = ps.state === "sleeping" && ps.until ? `Sleeping until ${clock(ps.until)}`
    : ps.state === "idle" ? "Idle, will pick up when something changes" : "Working";
  el.innerHTML = `<span class="pb-inf" aria-hidden="true">∞</span><b>Persistent</b><span class="pb-state"></span><span class="pb-left"></span><button class="pb-sleep" title="Finish the step in hand, wrap up and stop">Put to sleep</button>`;
  el.querySelector(".pb-state").textContent = text;
  if (ps.deadline) el.querySelector(".pb-left").textContent = ps.renews ? "until you stop it" : `until ${clock(ps.deadline)}`;
  el.querySelector(".pb-sleep").onclick = (e) => {
    e.currentTarget.disabled = true; e.currentTarget.textContent = "Wrapping up…";
    post(`/api/cantocode/threads/${tid}/sleep`).catch((err) => toast(err.message, true));
  };
  return el;
}
function waitBanner(w, tid) {
  const el = document.createElement("div"); el.className = "pk-wait"; el.dataset.k = `wait-${tid}-${w.until}-${w.attempt}`;
  el.innerHTML = `<span class="pk-hour"></span><div class="pk-wait-t"><b></b><small>CantoCode keeps the task and tries again in <span data-until="${w.until * 1000}">${dur(w.until - Date.now() / 1000)}</span>${w.attempt > 1 ? ` · attempt ${w.attempt}` : ""}. You can leave it running.</small></div><button>Retry now</button>`;
  el.querySelector("b").textContent = `${w.reason || "The models are busy"} — waiting it out`;
  el.title = w.detail || "";
  el.querySelector("button").onclick = (e) => { e.currentTarget.disabled = true; post(`/api/cantocode/threads/${tid}/retry`).catch((err) => toast(err.message, true)); };
  return el;
}
setInterval(() => document.querySelectorAll("[data-until]").forEach((n) => { n.textContent = dur(Math.max(0, (+n.dataset.until - Date.now()) / 1000)); }), 1000);

/* ═══ QUESTIONS FROM THE AGENT (ask_user / plan approval) ═══════════════ */
let askShown = "";
function renderAsk() {
  const slot = $("ask-slot");
  const list = S.cur ? (S.questions.get(S.cur) || []) : [];
  const req = list[0];
  if (!req) { slot.innerHTML = ""; askShown = ""; return; }
  if (askShown === req.id) return;
  askShown = req.id;
  slot.innerHTML = "";
  const card = PromptKit.askCard(req, {
    who: "CantoCode", md,
    onSubmit: (answer) => answerQuestion(req, answer),
    onSkip: () => answerQuestion(req, { skipped: true }),
  });
  slot.appendChild(card);
  requestAnimationFrame(() => { const st = $("stage"); st.scrollTop = st.scrollHeight; });
}
async function answerQuestion(req, answer) {
  try { await post(`/api/cantocode/questions/${req.id}`, answer); }
  catch (e) { toast(e.message, true); askShown = ""; renderAsk(); return; }
  S.questions.set(req.threadID, (S.questions.get(req.threadID) || []).filter((x) => x.id !== req.id));
  askShown = ""; renderAsk();
}

/* ═══ /btw — a side question that doesn't touch the thread ══════════════ */
function renderBtw() {
  const slot = $("btw-slot");
  const b = S.btw;
  if (!b || b.threadID !== S.cur) { slot.innerHTML = ""; return; }
  const running = !b.done;
  const step = [...(b.steps || [])].reverse().find((p) => p.type === "tool");
  slot.innerHTML = `<div class="btw"><div class="btw-head">${icon("help", "sm")}<b>Side question</b><span class="btw-q"></span><span class="spacer"></span>
      ${b.text ? `<button class="ib" data-copy title="Copy answer">${icon("copy", "sm")}</button>` : ""}<button class="ib" data-x title="${running ? "Stop and close" : "Close"}">${icon("x", "sm")}</button></div>
    <div class="btw-body md${running && b.text ? " caret" : ""}"></div>
    ${running && !b.text ? `<div class="now"><span class="spin"></span><span class="txt shimmer"></span></div>` : ""}
    ${b.waiting ? `<div class="btw-note">${esc(b.waiting.reason || "Models are busy")} — retrying shortly…</div>` : ""}
    ${b.error ? `<div class="errbox">${esc(friendlyError(b.error))}</div>` : ""}</div>`;
  slot.querySelector(".btw-q").textContent = b.question;
  slot.querySelector(".btw-body").innerHTML = md(b.text || "");
  const now = slot.querySelector(".now .txt");
  if (now) now.innerHTML = step && step.status === "running" ? `${describe(step).lbl} ${describe(step).val || ""}` : b.thinking ? "Thinking it through" : "Looking into it";
  slot.querySelector("[data-x]").onclick = () => { if (running) post(`/api/cantocode/btw/${b.id}/cancel`).catch(() => {}); S.btw = null; renderBtw(); };
  slot.querySelector("[data-copy]")?.addEventListener("click", (e) => copy(b.text, e.currentTarget));
}
async function startBtw(question) {
  if (!S.cur) { toast("Open a thread first — /btw asks about the work in it.", true); return; }
  if (!question.trim()) { toast("Type your question after /btw", true); $("input").value = "/btw "; fit(); return; }
  try {
    const r = await post(`/api/cantocode/threads/${S.cur}/btw`, { question });
    S.btw = { id: r.id, threadID: S.cur, question, text: "", steps: [], done: false };
    renderBtw();
  } catch (e) { toast(e.message, true); }
}
function onBtw(d) {
  if (d.op === "start") { if (!S.btw || S.btw.id !== d.id) S.btw = { id: d.id, threadID: d.threadID, question: d.question, text: "", steps: [], done: false }; }
  const b = S.btw;
  if (!b || b.id !== d.id) return;
  if (d.op === "delta") b.text += d.text;
  else if (d.op === "part" && d.part.type === "tool") { const i = b.steps.findIndex((x) => x.id === d.part.id); if (i >= 0) b.steps[i] = d.part; else b.steps.push(d.part); }
  else if (d.op === "part" && d.part.type === "text") b.text = d.part.text || b.text;
  else if (d.op === "part" && d.part.type === "reasoning") b.thinking = true;
  else if (d.op === "waiting") b.waiting = d.waiting;
  else if (d.op === "done") { b.done = true; b.text = d.text || b.text; b.error = d.error || ""; b.waiting = null; }
  renderBtw();
}

/* ═══ SLASH COMMANDS ═════════════════════════════════════════════════════ */
async function loadCommands() {
  // Projects can add their own commands (.cantocode/commands/*.md), so the list follows the open project.
  const dir = (S.cur ? S.th?.info?.directory : S.project) || "";
  if (S.commandsDir === dir && S.commands?.length) return;
  try { S.commands = (await api(`/api/cantocode/commands?directory=${encodeURIComponent(dir)}`)).commands || []; S.commandsDir = dir; } catch { /* backend starting */ }
}
function helpModal() {
  const rows = S.commands.map((c) => `<div class="cmd-row"><code>/${esc(c.name)}</code><span>${esc(c.description)}${c.hint ? ` <small>· ${esc(c.hint)}</small>` : ""}</span></div>`).join("");
  modal(`<h3>Commands</h3><p>Type <code>/</code> in the prompt box to use them. <code>@</code> mentions a project file or a connected app; Shift+Enter continues a numbered list.</p><div class="cmd-list">${rows}</div><div class="row"><button class="btn primary" data-x>Got it</button></div>`);
}
function usageModal() {
  const turns = S.th?.turns || [];
  const tokens = turns.reduce((n, t) => n + (t.tokens || 0), 0);
  const secs = turns.reduce((n, t) => n + Math.max(0, (t.ended || 0) - (t.started || 0)), 0);
  const files = new Set(turns.flatMap((t) => (t.files || []).map((f) => f.path)));
  modal(`<h3>This thread</h3><div class="cmd-list">
    <div class="cmd-row"><b>${(tokens / 1000).toFixed(1)}k</b><span>tokens used</span></div>
    <div class="cmd-row"><b>${dur(secs)}</b><span>working time over ${turns.length} turn${turns.length === 1 ? "" : "s"}</span></div>
    <div class="cmd-row"><b>${files.size}</b><span>file${files.size === 1 ? "" : "s"} changed</span></div></div><div class="row"><button class="btn primary" data-x>Close</button></div>`);
}
function statusModal() {
  const st = S.st || {};
  const m = (st.models || []).find((x) => x.id === st.model);
  const srv = (S.servers || []).map((s) => `<div class="cmd-row"><b>${s.alive ? "Running" : "Stopped"}</b><span><code>${esc(s.command)}</code> ${esc(s.url || "")}</span></div>`).join("");
  modal(`<h3>Status</h3><div class="cmd-list">
    <div class="cmd-row"><b>Model</b><span>${esc(m?.label || st.model || "none")}</span></div>
    <div class="cmd-row"><b>Approvals</b><span>${st.approve ? "Approve for me is on — edits and commands run without asking" : "CantoCode asks before edits and commands"}</span></div>
    <div class="cmd-row"><b>Project</b><span>${esc(S.th?.info?.directory || S.project || "none")}</span></div>
    ${srv || `<div class="cmd-row"><b>Servers</b><span>none running</span></div>`}</div><div class="row"><button class="btn primary" data-x>Close</button></div>`);
}
/* MCP servers: shared with the CantoWork assistant (core/engine/mcp_hub.py) */
function mcpModal() {
  const dir = (S.cur ? S.th?.info?.directory : S.project) || "";
  const q = `directory=${encodeURIComponent(dir)}`;
  const m = modal(`<h3>MCP servers</h3><p>Extra tools for what Plugins can't reach: databases and services on this computer, live docs, private servers. CantoCode and CantoWork share them. Apps like GitHub or Slack work best through Plugins.</p>
    <div class="mcp-list cmd-list"><div class="mcp-empty">Loading…</div></div>
    <details class="mcp-add"><summary>Add a server</summary>
      <div class="mcp-search"><input data-q placeholder="Search the MCP registry, e.g. postgres, docs, docker"><button class="btn" data-search>Search</button></div>
      <div class="mcp-results"></div>
      <textarea data-json rows="5" spellcheck="false" placeholder='Or paste the "mcpServers" snippet from a README'></textarea>
      <div class="row"><button class="btn" data-paste>Add pasted server</button></div>
    </details>
    <div class="row"><button class="btn primary" data-x>Done</button></div>`);
  m.el.classList.add("wide");
  const list = m.el.querySelector(".mcp-list");
  const run = async (fn) => { try { await fn(); } catch (e) { toast(e.message, true); } await load(); };
  async function load() {
    const d = await api(`/api/mcp/servers?${q}`).catch((e) => ({ error: e.message, servers: [] }));
    list.innerHTML = d.servers?.length ? "" : `<div class="mcp-empty">${esc(d.error || "No MCP servers yet. Ask CantoCode to find one, or add one below.")}</div>`;
    for (const s of d.servers || []) {
      const row = document.createElement("div");
      row.className = "mcp-row";
      const dot = s.status === "ready" ? "ok" : s.status === "error" ? "bad" : s.status === "off" ? "off" : "idle";
      row.innerHTML = `<div class="mcp-main"><span class="mcp-dot ${dot}"></span><b></b><small></small></div>
        <div class="mcp-meta"></div>
        ${s.missing_keys?.length ? `<div class="mcp-key"><input type="password" autocomplete="off" placeholder="${esc(s.missing_keys[0])}"><button class="btn" data-key>Save key</button></div>` : ""}
        <div class="mcp-acts"><button class="btn" data-test>${s.status === "ready" ? "Restart" : "Test"}</button><button class="btn" data-toggle>${s.status === "off" ? "Turn on" : "Turn off"}</button><button class="btn" data-rm>Remove</button></div>`;
      row.querySelector("b").textContent = s.name;
      row.querySelector("small").textContent = `${s.scope === "project" ? "this project" : "all projects"} · ${s.status}`;
      row.querySelector(".mcp-meta").textContent = (s.error ? s.error + " · " : "") + (s.tools.length ? `${s.tools.length} tools: ${s.tools.slice(0, 8).map((t) => t.name).join(", ")}${s.tools.length > 8 ? "…" : ""}` : s.target);
      const enc = encodeURIComponent(s.name);
      row.querySelector("[data-test]").onclick = (e) => { e.target.disabled = true; e.target.textContent = "Starting…"; run(async () => { const r = await post(`/api/mcp/servers/${enc}/test`, { directory: dir }); if (!r.ok) throw new Error(r.error); toast(`${s.name}: ${r.tools.length} tools ready`); }); };
      row.querySelector("[data-toggle]").onclick = () => run(() => post(`/api/mcp/servers/${enc}/enabled`, { on: s.status === "off", directory: dir }));
      row.querySelector("[data-rm]").onclick = () => run(() => api(`/api/mcp/servers/${enc}?${q}`, { method: "DELETE" }));
      const k = row.querySelector(".mcp-key input");
      if (k) row.querySelector("[data-key]").onclick = () => run(async () => { if (!k.value.trim()) throw new Error("Paste the key first."); await post("/api/mcp/keys", { name: s.missing_keys[0], value: k.value }); k.value = ""; toast("Key saved securely"); });
      list.appendChild(row);
    }
  }
  const results = m.el.querySelector(".mcp-results");
  const search = async () => {
    const term = m.el.querySelector("[data-q]").value.trim(); if (!term) return;
    results.innerHTML = `<div class="mcp-empty">Searching…</div>`;
    const d = await api(`/api/mcp/search?q=${encodeURIComponent(term)}`).catch((e) => ({ results: [], error: e.message }));
    results.innerHTML = d.results?.length ? "" : `<div class="mcp-empty">${esc(d.error || "Nothing found.")}</div>`;
    for (const h of d.results || []) {
      const r = document.createElement("div"); r.className = "mcp-hit";
      r.innerHTML = `<div><b></b><small></small></div><button class="btn">Add</button>`;
      r.querySelector("b").textContent = h.title; r.querySelector("small").textContent = `${h.description} · ${h.kinds[0] || ""}`;
      r.querySelector("button").onclick = () => run(async () => { const x = await post("/api/mcp/servers", { registry_id: h.id, directory: dir }); toast(x.missing_keys?.length ? `Added ${x.name} — it needs ${x.missing_keys.join(", ")}` : `Added ${x.name}`); });
      results.appendChild(r);
    }
  };
  m.el.querySelector("[data-search]").onclick = search;
  m.el.querySelector("[data-q]").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); search(); } };
  m.el.querySelector("[data-paste]").onclick = () => run(async () => {
    const raw = m.el.querySelector("[data-json]").value.trim(); if (!raw) throw new Error("Paste a snippet first.");
    let cfg; try { cfg = JSON.parse(raw.startsWith("{") ? raw : `{${raw}}`); } catch { throw new Error("That isn't valid JSON."); }
    const x = await post("/api/mcp/servers", { config: cfg, directory: dir });
    m.el.querySelector("[data-json]").value = "";
    toast(x.missing_keys?.length ? `Added ${x.name} — it needs ${x.missing_keys.join(", ")}` : `Added ${x.name}`);
  });
  load();
}

/* ═══ EFFORT (same selector as CantoWork's prompt box) ═══════════════════ */
const EFFORTS = [
  { id: "low", label: "Low", hint: "Quick fixes, fewer steps" },
  { id: "medium", label: "Medium", hint: "Balanced speed and depth" },
  { id: "high", label: "High", hint: "Thinks it through and checks its work" },
  { id: "xhigh", label: "Extra High", hint: "Plans, verifies and reviews every change" },
  { id: "ultra", label: "Ultra", hint: "Best possible result, takes longer" },
  { id: "persistent", label: "Persistent", hint: "∞ Keeps following up (builds, tests, deploys) until you put it to sleep" },
];
/* Persistent mode (core/persistent.py): time limit and cost cap */
const P_BUDGETS = [["30m", "30 min"], ["2h", "2 h"], ["8h", "8 h"], ["24h", "24 h"], ["until_stopped", "Until I stop it"]];
const P_CAPS = [[1, "$1"], [2, "$2"], [5, "$5"], [10, "$10"], [0, "No cap"]];
const persistentOpts = () => ({ budget: prefs.get("pBudget", "2h"), cap: prefs.get("pCap", 2) });
S.persist = new Map();       // threadID -> persistent status
const EFFORT_AUTO = { id: "auto", label: "Auto", hint: "The model decides how hard to think. Move the slider to choose yourself." };
// "auto" until the user moves the slider: with the Auto model its router decides the effort
S.effort = EFFORTS.some((x) => x.id === prefs.get("effort", "auto")) ? prefs.get("effort", "auto") : "auto";
const effortInfo = (id) => (id === "auto" ? EFFORT_AUTO : EFFORTS.find((x) => x.id === id) || EFFORTS[1]);
function renderEffort() {
  const b = $("btn-effort"); if (!b) return;
  const e = effortInfo(S.effort);
  b.querySelector("span").textContent = e.label;
  b.dataset.level = e.id;
}
function setEffort(id) { S.effort = effortInfo(id).id; prefs.set("effort", S.effort); renderEffort(); }
function effortPopover(anchor) {
  if (menuEl?.classList.contains("effort-pop")) { closeMenu(); return; }
  closeMenu();
  const pop = document.createElement("div");
  pop.className = "menu effort-pop";
  pop.innerHTML = `
    <div class="ef-head">
      <span class="ef-zap" title="Effort">${icon("zap")}</span>
      <div class="ef-mid"><b class="ef-name"></b><button class="ef-model" title="Change model"><span></span>${icon("chevRight", "sm")}</button></div>
      <button class="ef-reset" title="Reset to Auto">${icon("refresh", "sm")}</button>
    </div>
    <div class="ef-track" role="slider" tabindex="0" aria-label="Effort" aria-valuemin="0" aria-valuemax="${EFFORTS.length - 1}">
      <div class="ef-fill"></div>
      ${EFFORTS.map((_, i) => `<i class="ef-dot" style="left:${(i / (EFFORTS.length - 1)) * 100}%;--p:${i / (EFFORTS.length - 1)}"></i>`).join("")}
      <div class="ef-thumb"></div>
    </div>
    <div class="ef-hint"></div>
    <div class="ef-persist">
      <div class="ef-prow"><span>Time limit</span><div class="ef-chips" data-k="pBudget">${P_BUDGETS.map(([v, l]) => `<button data-v="${v}">${l}</button>`).join("")}</div></div>
      <div class="ef-prow"><span>Cost cap</span><div class="ef-chips" data-k="pCap">${P_CAPS.map(([v, l]) => `<button data-v="${v}">${l}</button>`).join("")}</div></div>
      <p class="ef-pnote">Messages you send while it works wake it up. It never gets extra permissions: risky commands still ask.</p>
    </div>`;
  document.body.appendChild(pop);
  const paintPersist = () => {
    pop.querySelector(".ef-persist").classList.toggle("on", S.effort === "persistent");
    const o = persistentOpts();
    pop.querySelectorAll('.ef-chips[data-k="pBudget"] button').forEach((b) => b.classList.toggle("on", b.dataset.v === o.budget));
    pop.querySelectorAll('.ef-chips[data-k="pCap"] button').forEach((b) => b.classList.toggle("on", Number(b.dataset.v) === Number(o.cap)));
  };
  pop.querySelectorAll(".ef-chips button").forEach((b) => b.onclick = () => {
    const k = b.parentNode.dataset.k;
    prefs.set(k, k === "pCap" ? Number(b.dataset.v) : b.dataset.v);
    paintPersist();
  });
  const track = pop.querySelector(".ef-track");
  pop.querySelector(".ef-model span").textContent = $("model-name").textContent || "Model";
  const paint = () => {
    const i = S.effort === "auto" ? 1 : EFFORTS.findIndex((x) => x.id === S.effort), p = i / (EFFORTS.length - 1);
    const e = S.effort === "auto" ? EFFORT_AUTO : EFFORTS[i];
    pop.dataset.level = e.id;
    pop.classList.toggle("ef-auto", S.effort === "auto");
    pop.querySelector(".ef-name").textContent = e.label;
    pop.querySelector(".ef-hint").textContent = e.hint;
    pop.querySelector(".ef-thumb").style.left = p * 100 + "%";
    pop.querySelector(".ef-fill").style.width = `calc(${p * 100}% + ${32 - 32 * p}px)`;
    pop.querySelectorAll(".ef-dot").forEach((d, k) => d.classList.toggle("past", k <= i));
    track.setAttribute("aria-valuenow", i); track.setAttribute("aria-valuetext", e.label);
    paintPersist();
  };
  const pick = (x) => {
    const r = track.getBoundingClientRect();
    const t = Math.max(0, Math.min(1, (x - r.left - 16) / (r.width - 32)));
    setEffort(EFFORTS[Math.round(t * (EFFORTS.length - 1))].id); paint();
  };
  track.addEventListener("pointerdown", (e) => {
    track.setPointerCapture(e.pointerId); pick(e.clientX); track.classList.add("drag");
    const move = (ev) => pick(ev.clientX);
    track.addEventListener("pointermove", move);
    track.addEventListener("pointerup", () => { track.removeEventListener("pointermove", move); track.classList.remove("drag"); }, { once: true });
  });
  track.addEventListener("keydown", (e) => {
    const i = S.effort === "auto" ? 1 : EFFORTS.findIndex((x) => x.id === S.effort);
    if (e.key === "ArrowRight" || e.key === "ArrowUp") { setEffort(EFFORTS[Math.min(EFFORTS.length - 1, i + 1)].id); paint(); e.preventDefault(); }
    if (e.key === "ArrowLeft" || e.key === "ArrowDown") { setEffort(EFFORTS[Math.max(0, i - 1)].id); paint(); e.preventDefault(); }
    if (e.key === "Enter" || e.key === "Escape") { e.stopPropagation(); closeMenu(); $("input").focus(); }
  });
  pop.querySelector(".ef-reset").onclick = () => { setEffort("auto"); paint(); };
  pop.querySelector(".ef-model").onclick = () => { closeMenu(); $("btn-model").click(); };
  paint();
  const r = anchor.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
  pop.style.left = Math.max(8, Math.min(r.left - 20, innerWidth - w - 10)) + "px";
  // above the button: pin the bottom edge so the Persistent chips grow upward
  if (r.top - h - 10 > 8 || S.effort === "persistent") pop.style.bottom = (innerHeight - r.top + 10) + "px";
  else pop.style.top = (r.bottom + 8) + "px";
  pop.style.maxHeight = (r.top - 18) + "px"; pop.style.overflowY = "auto";
  menuEl = pop;
  setTimeout(() => track.focus(), 30);
}

/* ═══ CONTEXT RING: context window + usage, next to the send button ═════ */
const kfmt = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1000 ? (n / 1000).toFixed(1) + "K" : String(Math.round(n || 0)));
async function refreshCtx() {
  const id = S.cur;
  if (!id) { S.ctxInfo = null; paintCtx(); return; }
  try { const d = await api(`/api/cantocode/threads/${id}/context`); if (S.cur === id) { S.ctxInfo = d; paintCtx(); } } catch { /* backend busy */ }
}
function paintCtx() {
  const b = $("btn-ctx"); if (!b) return;
  const i = S.ctxInfo, p = i && i.window ? Math.min(1, i.tokens / i.window) : 0;
  const c = 2 * Math.PI * 7.5;
  const val = b.querySelector(".val");
  val.style.strokeDasharray = `${c}`;
  val.style.strokeDashoffset = `${c * (1 - Math.max(p, p > 0 ? 0.03 : 0))}`;
  $("ctx-pct").textContent = Math.round(p * 100) + "%";
  b.classList.toggle("warn", p >= 0.7 && p < 0.9);
  b.classList.toggle("full", p >= 0.9);
  b.classList.toggle("busy", !!(S.cur && S.busy.has(S.cur)));
  if (menuEl?.classList.contains("ctx-pop")) fillCtxPop(menuEl);
}
function fillCtxPop(pop) {
  const i = S.ctxInfo || { tokens: 0, window: 46000, instructions: 6000, conversation: 0 };
  const win = i.window || 46000, used = S.cur ? i.tokens : 0;
  const inst = S.cur && i.tokens ? i.instructions : 0, conv = S.cur ? i.conversation || 0 : 0, free = Math.max(0, win - used);
  const p = Math.min(1, used / win);
  const turns = S.th?.turns || [];
  const processed = turns.reduce((n, t) => n + (t.tokens || 0), 0);
  const secs = turns.reduce((n, t) => n + Math.max(0, (t.ended || 0) - (t.started || 0)), 0);
  const files = new Set(turns.flatMap((t) => (t.files || []).map((f) => f.path))).size;
  const m = (S.st?.models || []).find((x) => x.id === S.st?.model);
  const wait = S.cur && S.waiting.get(S.cur);
  const left = wait?.until ? Math.max(0, Math.round(wait.until - Date.now() / 1000)) : 0;
  const status = !S.st || S.st.engine?.status !== "ready" ? ["bad", S.st?.engine?.detail || "Not ready"]
    : wait ? ["warn", `Rate limited${left ? ` · retrying in ${left}s` : ""}`] : ["ok", "Ready"];
  const pct = (x) => `${Math.round(Math.min(1, x / win) * 1000) / 10}%`;
  pop.innerHTML = `
    <div class="cx-head"><b>Context window</b><span>${Math.round(p * 100)}%</span></div>
    <div class="cx-sub">${kfmt(used)} of ${kfmt(win)} tokens used</div>
    <div class="cx-bar"><i class="a" style="width:${pct(inst)}"></i><i class="b" style="width:${pct(conv)}"></i></div>
    <div class="cx-row"><span class="dot a"></span>Instructions and tools<b>${kfmt(inst)}</b></div>
    <div class="cx-row"><span class="dot b"></span>Conversation<b>${kfmt(conv)}</b></div>
    <div class="cx-row"><span class="dot c"></span>Free<b>${kfmt(free)}</b></div>
    <p class="cx-note">${S.cur ? "When it fills up, older tool output is trimmed to make room. <code>/compact</code> summarises the conversation." : "Start a thread to see how much of the window it uses."}</p>
    <div class="cx-sep"></div>
    <div class="cx-h">Usage</div>
    <div class="cx-kv"><span>This thread</span><b>${kfmt(processed)} tokens</b></div>
    <div class="cx-kv"><span>Working time</span><b>${dur(secs)}${turns.length ? ` · ${turns.length} turn${turns.length === 1 ? "" : "s"}` : ""}</b></div>
    <div class="cx-kv"><span>Files changed</span><b>${files}</b></div>
    <div class="cx-sep"></div>
    <div class="cx-h">Model</div>
    <div class="cx-kv"><span>${esc(m?.label || S.st?.model || "None chosen")}</span><b class="cx-st ${status[0]}">${esc(status[1])}<i></i></b></div>
    <div class="cx-kv"><span>Effort</span><b>${esc(effortInfo(S.effort).label)}</b></div>`;
}
function ctxPopover(anchor) {
  if (menuEl?.classList.contains("ctx-pop")) { closeMenu(); return; }
  closeMenu();
  const pop = document.createElement("div");
  pop.className = "menu ctx-pop";
  document.body.appendChild(pop);
  fillCtxPop(pop);
  const r = anchor.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
  pop.style.left = Math.max(8, Math.min(r.right - w + 30, innerWidth - w - 10)) + "px";
  pop.style.top = Math.max(8, r.top - h - 10) + "px";
  pop.style.transformOrigin = `${r.left + r.width / 2 - parseFloat(pop.style.left)}px 100%`;
  menuEl = pop;
  refreshCtx();
}

/* ═══ THEMES: animated backgrounds (/custom-theme) ═══════════════════════ */
const THEME_IDEAS = ["Rainy neon Tokyo street at night", "Calm lo-fi bedroom at dusk with a cat", "Deep ocean with glowing jellyfish",
  "Aurora over snowy mountains", "Cozy autumn forest cabin, falling leaves", "Retro CRT terminal with scanlines", "Starship bridge looking out at a nebula"];
async function loadThemes() {
  try { S.themes = await api("/api/cantocode/themes"); applyBackdrop(); } catch { /* backend starting */ }
}
function themeById(id) {
  const c = S.themes; if (!c || !id) return null;
  return c.builtin.find((t) => t.id === id) || c.custom.find((t) => t.id === id) || null;
}
function applyBackdrop() {
  const a = S.themes?.active || {}, t = themeById(a.id);
  try { localStorage.setItem("cc:bg", JSON.stringify(t ? { theme: t, prefs: a, api: API } : null)); } catch { /* storage blocked */ }
  window.CCBackdrop?.apply(t, a, API);
  // an animated theme sets its own light/dark text colors; without one the user's choice returns
  document.documentElement.setAttribute("data-theme", t ? t.tone : (prefs.get("theme", "dark") === "light" ? "light" : "dark"));
  const b = $("btn-theme");
  if (b) {
    b.innerHTML = icon(t ? "palette" : (document.documentElement.getAttribute("data-theme") === "dark" ? "sun" : "moon"));
    b.title = t ? `Theme: ${t.name}` : (document.documentElement.getAttribute("data-theme") === "dark" ? "Switch to light mode" : "Switch to dark mode");
  }
  S.themeView?.refresh();
}
async function setBackdrop(changes) {
  try {
    const active = await post("/api/cantocode/themes/active", changes);
    if (S.themes) { S.themes.active = active; applyBackdrop(); }
  } catch (e) { toast(e.message, true); }
}
async function designTheme(desc, way) {
  desc = String(desc || "").trim();
  if (!desc) { toast("Describe the background you'd like first.", true); return false; }
  if (S.st?.engine?.status !== "ready") { toast(S.st?.engine?.detail || "CantoCode isn't ready yet.", true); return false; }
  const note = { ai: "Approach: AI visuals + animated layers (already chosen, don't ask).",
    video: "Approach: AI video loop (already chosen, don't ask).",
    code: "Approach: code only — no AI image or video (already chosen, don't ask)." }[way] || "";
  const args = note ? `${desc}\n\n${note}` : desc;
  try {
    const ws = await post("/api/cantocode/themes/workspace");
    const t = await post("/api/cantocode/threads", { directory: ws.directory });
    S.threads.unshift({ id: t.id, title: "Theme: " + desc.slice(0, 50), directory: ws.directory, updated: Date.now() / 1000, busy: true });
    S.busy.add(t.id); S.turnStart.set(t.id, Date.now());
    location.hash = "#/t/" + t.id;
    await post(`/api/cantocode/threads/${t.id}/prompt`, { text: `/custom-theme ${desc}`, command: "design-theme", args });
    renderSidebar();
    return true;
  } catch (e) { toast(e.message, true); return false; }
}
function themeModal() {
  if (!S.themes) { toast("Loading themes…"); loadThemes().then(() => S.themes && themeModal()); return; }
  const m = modal(`<div class="th-head"><div><h3>Theme &amp; background</h3><p>An animated scene behind your workspace. Pick one, or describe your own and CantoCode designs it.</p></div><button class="ib" data-x title="Close">${icon("x")}</button></div>
    <div class="th-sec">Built in <small>All animated</small></div><div class="th-grid" data-builtin></div>
    <div class="th-sec">Yours</div><div class="th-grid" data-custom></div>
    <div class="th-sec">Design your own</div>
    <div class="th-design">
      <textarea data-desc placeholder="Describe it: a rainy neon city at night, a cozy cabin in falling snow, a calm ocean at dawn…"></textarea>
      <div class="th-ways">
        <button class="th-way on" data-way="ai"><b>${icon("sparkle", "sm")}AI art + animation <em>Recommended</em></b><small>An AI image brought to life with animated code layers</small></button>
        <button class="th-way" data-way="video"><b>${icon("film", "sm")}AI video loop</b><small>Real generated footage that loops. Slower to make</small></button>
        <button class="th-way" data-way="code"><b>${icon("code", "sm")}Code only</b><small>Drawn entirely in code. Crisp, light and smooth</small></button>
      </div>
      <div class="row"><small>CantoCode opens a new thread in your Themes project and turns it on when it's ready.</small><button class="btn primary" data-design>${icon("sparkle", "sm")}Design it</button></div>
      <div class="th-ideas" data-ideas></div>
    </div>
    <div class="th-sec">Adjust</div>
    <div class="th-adjust">
      <label><span>Dim behind chat</span><input type="range" min="0" max="80" step="1" data-dim></label>
      <label><span>Glass blur</span><input type="range" min="0" max="40" step="1" data-blur></label>
      <label><input type="checkbox" data-motion><span>Animate the background</span></label>
      <label><input type="checkbox" data-effects><span>Celebrate finished tasks</span></label>
    </div>
    <div class="th-foot"><small>Tip: type <code>/custom-theme winter</code> to switch, or <code>/custom-theme off</code>.</small><button class="btn" data-fx>Preview the finish effect</button><button class="btn primary" data-x>Done</button></div>`);
  m.el.classList.add("themes");
  const runners = [];
  let way = "ai";
  const card = (t) => {
    const b = document.createElement("button");
    b.className = "th-card"; b.dataset.id = t ? t.id : "";
    b.innerHTML = `<div class="th-art"></div><div class="th-meta"><b></b><small></small></div><span class="th-check">${icon("check", "sm")}</span>`;
    b.querySelector("b").textContent = t ? t.name : "None";
    b.querySelector("small").textContent = t ? t.description || (t.media ? (t.video ? "AI video" : "AI image") + (t.scene ? " + animation" : "") : "Code scene") : "The plain CantoCode workspace";
    const art = b.querySelector(".th-art");
    if (!t) art.innerHTML = `<div class="none">No background</div>`;
    else if (!t.custom) {
      const c = document.createElement("canvas"); art.appendChild(c);
      requestAnimationFrame(() => { const r = window.CCScenes?.run(c, t.id, { thumb: true }); if (r) runners.push(r); });
    } else {
      const base = `${API}/api/cantocode/themes/${encodeURIComponent(t.id)}/file/`;
      if (t.preview || (t.media && !t.video)) { const i = document.createElement("img"); i.alt = ""; i.src = base + encodeURIComponent(t.preview || t.media) + `?v=${t.created || 0}`; art.appendChild(i); }
      else if (t.media) { const v = document.createElement("video"); Object.assign(v, { muted: true, loop: true, autoplay: true, playsInline: true }); v.src = base + encodeURIComponent(t.media); art.appendChild(v); }
      else { art.innerHTML = `<div class="none">${icon("code")} Code scene</div>`; }
      const badge = document.createElement("span"); badge.className = "th-badge"; badge.textContent = t.media ? (t.video ? "AI video" : "AI art") : "Code"; art.appendChild(badge);
      const del = document.createElement("button"); del.className = "th-del"; del.title = "Delete this theme"; del.innerHTML = icon("trash", "sm");
      del.onclick = async (e) => {
        e.stopPropagation();
        if (!confirm(`Delete the theme "${t.name}"? This removes its files.`)) return;
        try { await api(`/api/cantocode/themes/${encodeURIComponent(t.id)}`, { method: "DELETE" }); await loadThemes(); draw(); } catch (err) { toast(err.message, true); }
      };
      b.appendChild(del);
    }
    b.onclick = () => setBackdrop({ id: t ? t.id : "" });
    return b;
  };
  function draw() {
    runners.splice(0).forEach((r) => r.stop());
    const bi = m.el.querySelector("[data-builtin]"), cu = m.el.querySelector("[data-custom]");
    bi.innerHTML = ""; cu.innerHTML = "";
    bi.appendChild(card(null));
    S.themes.builtin.forEach((t) => bi.appendChild(card(t)));
    if (S.themes.custom.length) S.themes.custom.forEach((t) => cu.appendChild(card(t)));
    else cu.innerHTML = `<div class="th-empty">Themes CantoCode designs for you show up here.</div>`;
    sync();
  }
  function sync() {
    const a = S.themes.active || {}, t = themeById(a.id);
    m.el.querySelectorAll(".th-card").forEach((c) => c.classList.toggle("on", c.dataset.id === (a.id || "")));
    const def = (t && (window.CCBackdrop?.defaults(t.id) || { dim: t.dim, blur: t.blur })) || { dim: 0.3, blur: 14 };
    const dim = m.el.querySelector("[data-dim]"), blur = m.el.querySelector("[data-blur]");
    dim.value = Math.round((a.dim ?? def.dim) * 100); blur.value = a.blur ?? def.blur;
    dim.disabled = blur.disabled = !t;
    m.el.querySelector("[data-motion]").checked = a.motion !== false;
    m.el.querySelector("[data-effects]").checked = a.effects !== false;
    m.el.querySelector("[data-fx]").disabled = !t;
  }
  // live slider preview, saved when let go
  const dimEl = m.el.querySelector("[data-dim]"), blurEl = m.el.querySelector("[data-blur]");
  dimEl.oninput = () => document.documentElement.style.setProperty("--bg-dim", String(dimEl.value / 100));
  blurEl.oninput = () => document.documentElement.style.setProperty("--glass-blur", blurEl.value + "px");
  dimEl.onchange = () => setBackdrop({ dim: dimEl.value / 100 });
  blurEl.onchange = () => setBackdrop({ blur: +blurEl.value });
  m.el.querySelector("[data-motion]").onchange = (e) => setBackdrop({ motion: e.target.checked });
  m.el.querySelector("[data-effects]").onchange = (e) => setBackdrop({ effects: e.target.checked });
  m.el.querySelector("[data-fx]").onclick = () => { const id = S.themes.active?.id; window.CCBackdrop?.event(id === "winter-night" ? "fireworks" : "turn_end", { ok: true }); };
  m.el.querySelectorAll(".th-way").forEach((w) => w.onclick = () => { way = w.dataset.way; m.el.querySelectorAll(".th-way").forEach((x) => x.classList.toggle("on", x === w)); });
  const desc = m.el.querySelector("[data-desc]");
  const ideas = m.el.querySelector("[data-ideas]");
  THEME_IDEAS.forEach((idea) => { const b = document.createElement("button"); b.textContent = idea; b.onclick = () => { desc.value = idea; desc.focus(); }; ideas.appendChild(b); });
  m.el.querySelector("[data-design]").onclick = async () => { if (await designTheme(desc.value, way)) close(); };
  desc.onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) m.el.querySelector("[data-design]").click(); };
  // stop the preview animations when the window closes, however it closes
  const close = () => { runners.splice(0).forEach((r) => r.stop()); S.themeView = null; m.close(); };
  m.el.parentElement.addEventListener("mousedown", (e) => { if (e.target === m.el.parentElement) close(); }, true);
  m.el.querySelectorAll("[data-x]").forEach((b) => b.onclick = close);
  const onEsc = (e) => { if (e.key === "Escape" && S.themeView) { close(); document.removeEventListener("keydown", onEsc); } };
  document.addEventListener("keydown", onEsc);
  S.themeView = { refresh: () => { const n = S.themes.builtin.length + S.themes.custom.length + 1; if (m.el.querySelectorAll(".th-card").length !== n) draw(); else sync(); } };
  draw();
}
async function customThemeCommand(args) {
  const a = String(args || "").trim();
  if (!a) { themeModal(); return; }
  if (!S.themes) await loadThemes();
  if (/^(off|none|remove|clear|plain)$/i.test(a)) { await setBackdrop({ id: "" }); toast("Background off"); return; }
  if (/^(list|pick|choose|settings)$/i.test(a)) { themeModal(); return; }
  const q = a.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  const all = [...(S.themes?.builtin || []), ...(S.themes?.custom || [])];
  const hit = all.find((t) => t.id === q || t.name.toLowerCase().replace(/[^a-z0-9]+/g, "-") === q)
    || (a.split(/\s+/).length <= 2 && all.find((t) => t.id.includes(q) || t.name.toLowerCase().includes(a.toLowerCase())));
  if (hit) { await setBackdrop({ id: hit.id }); toast(`Background: ${hit.name}`); return; }
  // anything else is a description: CantoCode designs it (asking how, unless the words say "code only")
  await designTheme(a, /\b(code[- ]only|only code|pure (css|code)|no ai)\b/i.test(a) ? "code" : "");
}

/* /business: which Business Builder business this project folder is for (core/business_context.py) */
async function businessCommand(args) {
  const dir = (S.cur ? S.th?.info?.directory : S.project) || "";
  if (!dir) { toast("Open a project folder first."); return; }
  let st;
  try { st = await api(`/api/business-context/project?directory=${encodeURIComponent(dir)}`); } catch (e) { toast(e.message, true); return; }
  const link = async (id, msg) => {
    try { st = await post("/api/business-context/project", { directory: dir, id }); toast(msg || (st.name ? `This project is for ${st.name}` : "No business for this project")); }
    catch (e) { toast(e.message, true); }
  };
  const a = String(args || "").trim();
  if (a) {
    if (/^(off|none|no|personal)$/i.test(a)) return link("none", "CantoCode won't use a business in this project");
    if (/^(auto|active|default|reset)$/i.test(a)) return link("", "This project follows your active business");
    const q = a.toLowerCase();
    const hit = st.businesses.find((b) => b.id === a || b.name.toLowerCase() === q) || st.businesses.find((b) => b.name.toLowerCase().includes(q));
    if (hit) return link(hit.id);
    toast(`No business called "${a}"`, true); return;
  }
  const row = (b) => `<button class="biz-row${st.linked === b.id ? " on" : ""}" data-id="${esc(b.id)}">${b.logo ? `<img src="${esc(b.logo)}" alt="">` : `<span class="biz-ini">${esc((b.name || "?")[0])}</span>`}<span><b>${esc(b.name)}</b><small>${esc(b.tagline || b.stage || "")}</small></span></button>`;
  const using = st.using ? (st.businesses.find((b) => b.id === st.using) || {}).name : "";
  const m = modal(`<h3>Business for this project</h3>
    <p>CantoCode uses the business's offer, prices, contact details and brand (colours, fonts, logo from its website) when it builds for it. Never invented numbers.</p>
    <p class="biz-now">${icon("briefcase", "sm")}${using ? `Using <b>${esc(using)}</b>${st.linked ? "" : " — your active business"}` : "No business in this project"}</p>
    <div class="biz-list">${st.businesses.map(row).join("") || `<p>No businesses yet. Start one in Business Builder.</p>`}</div>
    <div class="row"><button class="btn" data-mode="">Follow active business</button><button class="btn" data-mode="none">No business here</button><button class="btn primary" data-x>Done</button></div>`);
  m.el.querySelectorAll(".biz-row").forEach((b) => b.onclick = async () => { await link(b.dataset.id); m.close(); });
  m.el.querySelectorAll("[data-mode]").forEach((b) => b.onclick = async () => {
    await link(b.dataset.mode, b.dataset.mode ? "CantoCode won't use a business in this project" : "This project follows your active business"); m.close();
  });
}

/* app-side commands; returns true when handled */
async function runAppCommand(name, args) {
  switch (name) {
    case "custom-theme": await customThemeCommand(args); return true;
    case "btw": await startBtw(args); return true;
    case "mcp": mcpModal(); return true;
    case "business": await businessCommand(args); return true;
    case "new": newThread(); return true;
    case "help": helpModal(); return true;
    case "usage": if (!S.cur) toast("Open a thread to see its usage."); else usageModal(); return true;
    case "status": statusModal(); return true;
    case "model": $("btn-model").click(); return true;
    case "approve": $("btn-approve").click(); return true;
    case "undo": {
      if (!S.cur) return true;
      const last = (S.th?.turns || []).filter((t) => t.files?.length && !t.reverted).slice(-1)[0];
      if (!last) { toast("There are no file changes to undo in this thread."); return true; }
      try { const r = await post(`/api/cantocode/threads/${S.cur}/undo`, { messageID: last.messageID }); last.reverted = true; toast(`Restored ${r.restored} file${r.restored === 1 ? "" : "s"}`); renderThread(true); renderTop(); }
      catch (e) { toast(e.message, true); }
      return true;
    }
    case "fork": {
      if (!S.cur) { toast("Open a thread to fork it."); return true; }
      try { const t = await post(`/api/cantocode/threads/${S.cur}/fork`); toast("Forked — you're in the copy now"); go("#/t/" + t.id); }
      catch (e) { toast(e.message, true); }
      return true;
    }
    case "compact": {
      if (!S.cur) return true;
      toast("Summarising the conversation…");
      try { const r = await post(`/api/cantocode/threads/${S.cur}/compact`); toast(r.compacted ? `Compacted: ${Math.round(r.before / 1000)}k → ${Math.round(r.after / 1000)}k characters` : "Nothing to compact yet"); openThread(S.cur); }
      catch (e) { toast(e.message, true); }
      return true;
    }
  }
  return false;
}

/* @ mentions: connected apps (with logos) and project files */
async function appMentions() {
  const d = await api("/api/plugins");
  const conn = d.connected || {};
  return (d.plugins || []).map((p) => ({ slug: p.slug, token: String(p.name || p.slug).replace(/[^\w]/g, ""), label: p.name || p.slug,
    logo: p.logo, sub: conn[p.slug] ? "Connected app" : catLabel((p.categories || [])[0]), connected: !!conn[p.slug] }));
}
function catLabel(c) {
  const s = String(c || "App").replace(/\bai\b/gi, "AI").replace(/\bcrm\b/gi, "CRM").replace(/\bseo\b/gi, "SEO");
  return s.charAt(0).toUpperCase() + s.slice(1);
}
async function fileMentions(q) {
  const dir = S.cur ? S.th?.info?.directory : S.project;
  if (!dir) return [];
  return (await api(`/api/cantocode/files?directory=${encodeURIComponent(dir)}&q=${encodeURIComponent(q)}`)).files || [];
}

/* ═══ COMPOSER ═══════════════════════════════════════════════════════════ */
function fit() {
  const t = $("input");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 260) + "px";
  t.style.overflowY = t.scrollHeight > 260 ? "auto" : "hidden";
  syncSend();
}
function syncSend() {
  const b = $("btn-send");
  const busy = S.cur && S.busy.has(S.cur);
  b.classList.toggle("stop", !!busy);
  b.innerHTML = icon(busy ? "stop" : "up");
  b.title = busy ? "Stop" : "Send (Enter)";
  b.disabled = !busy && !$("input").value.trim();
  $("input").placeholder = S.cur ? (busy ? "Working — send a follow-up, or /btw to ask on the side" : "Ask for follow-up changes · / for commands · @ to mention") : "Ask CantoCode to build, fix or explain anything · / for commands";
}
async function send() {
  const text = $("input").value.trim();
  if (S.cur && S.busy.has(S.cur) && !text) { post(`/api/cantocode/threads/${S.cur}/abort`).catch((e) => toast(e.message, true)); return; }
  if (!text) return;
  // "/name args" — a command from the list
  const cm = text.match(/^\/([\w-]+)(?:\s+([\s\S]*))?$/);
  const cmd = cm && S.commands.find((c) => c.name === cm[1].toLowerCase());
  if (cm && !cmd && S.commands.length) { toast(`There's no /${cm[1]} command — type / to see them all.`, true); return; }
  if (cmd && cmd.kind === "app") {
    $("input").value = ""; fit(); PK?.refresh();
    await runAppCommand(cmd.name, (cm[2] || "").trim());
    return;
  }
  if (S.st?.engine?.status !== "ready") { toast(S.st?.engine?.detail || "CantoCode isn't ready yet.", true); return; }
  const body = cmd ? { text, command: cmd.name, args: (cm[2] || "").trim() } : { text };
  body.effort = S.effort;
  if (S.effort === "persistent") body.persistent = persistentOpts();
  if (S.voiceNext) { body.voice = true; S.voiceNext = false; }
  let id = S.cur;
  try {
    if (!id) {
      if (!S.project) { toast("Choose a project folder first.", true); pickProject(); return; }
      const t = await post("/api/cantocode/threads", { directory: S.project });
      id = t.id;
      S.threads.unshift({ id, title: text.slice(0, 60), directory: S.project, updated: Date.now() / 1000, busy: true });
      location.hash = "#/t/" + id;
    }
    $("input").value = ""; fit(); PK?.refresh();
    S.errors.delete(id);
    S.busy.add(id); S.turnStart.set(id, Date.now());
    await post(`/api/cantocode/threads/${id}/prompt`, body);
    syncSend(); renderSidebar();
  } catch (e) { toast(e.message, true); S.busy.delete(id); syncSend(); }
}

/* ═══ LIVE EVENTS ════════════════════════════════════════════════════════ */
let ws = null, wsDelay = 1200;
function connect() {
  try { ws = new WebSocket(WS_URL); } catch { return setTimeout(connect, wsDelay); }
  ws.onopen = () => { wsDelay = 1200; loadThreads(); if (S.cur) openThread(S.cur); };
  ws.onclose = () => { $("eng-dot").className = "dot starting"; $("eng-text").textContent = "Reconnecting to CantoWork…"; setTimeout(connect, wsDelay); wsDelay = Math.min(wsDelay * 1.6, 12000); };
  ws.onmessage = (m) => { let d; try { d = JSON.parse(m.data); } catch { return; } onMsg(d); };
}
let threadsTimer = null;
function refreshThreadsSoon() { clearTimeout(threadsTimer); threadsTimer = setTimeout(loadThreads, 600); }
function upsertThread(t) {
  const i = S.threads.findIndex((x) => x.id === t.id);
  if (i < 0) { S.threads.unshift(t); refreshThreadsSoon(); }
  else S.threads[i] = { ...S.threads[i], ...t };
  if (S.th && t.id === S.cur) { S.th.info = { ...S.th.info, ...t }; renderTop(); }
  renderSidebar();
}
function onMsg(d) {
  const tid = d.threadID;
  const here = S.th && tid === S.cur;
  switch (d.type) {
    case "state": applyState(d.state); refreshThreadsSoon(); break;
    case "servers": S.servers = d.servers || []; renderServers(); if (S.cur) renderTop(); refreshMobile(); break;
    case "mobile": if (normPath(d.directory) === normPath(phoneDir())) { S.mobile = d.status; updatePhoneTab(); if (S.side.open && S.side.tab === "phone") renderPhone(); } break;
    case "mobile_open": if (!tid || here) { S.mobile = d.status; updatePhoneTab(); openSide("phone"); } break;
    case "browser_frame":
      S.frame = d; S.browserOpen = true;
      if (S.side.open && S.side.tab === "web") renderWeb(); else updatePeek();
      break;
    case "browser":
      if (d.event === "closed") { S.browserOpen = false; if (S.side.open && S.side.tab === "web") renderWeb(); updatePeek(); }
      if (d.event === "opened") S.browserOpen = true;
      break;
    case "thread": upsertThread(d.thread); break;
    case "thread_removed":
      S.threads = S.threads.filter((x) => x.id !== tid); renderSidebar();
      if (tid === S.cur) go("#/new");
      break;
    case "status":
      if (d.busy) S.busy.add(tid); else S.busy.delete(tid);
      renderSidebar(); if (tid === S.cur) { syncSend(); queueRender(); }
      break;
    case "error":
      S.errors.set(tid, friendlyError(d.message)); S.busy.delete(tid);
      if (tid === S.cur) { queueRender(); syncSend(); }
      break;
    case "approval": {
      const pr = d.request, list = S.perms.get(pr.threadID) || [];
      list.push(pr); S.perms.set(pr.threadID, list);
      if (pr.threadID === S.cur) queueRender(); else toast("CantoCode needs your approval in another thread");
      break;
    }
    case "approval_done":
      S.perms.set(tid, (S.perms.get(tid) || []).filter((x) => x.id !== d.id));
      if (tid === S.cur) queueRender();
      break;
    case "question": {
      const q = d.request, list = S.questions.get(q.threadID) || [];
      if (!list.some((x) => x.id === q.id)) list.push(q);
      S.questions.set(q.threadID, list);
      if (q.threadID === S.cur) renderAsk();
      else toast("CantoCode has a question for you in another thread");
      notifyUser("CantoCode has a question", q.questions?.[0]?.question || q.title || "");
      break;
    }
    case "question_done":
      S.questions.set(tid, (S.questions.get(tid) || []).filter((x) => x.id !== d.id));
      if (tid === S.cur) renderAsk();
      break;
    case "waiting":
      if (d.waiting) S.waiting.set(tid, d.waiting); else S.waiting.delete(tid);
      if (tid === S.cur) queueRender();
      break;
    case "persistent":
      if (d.state && d.state !== "ended") S.persist.set(tid, d); else S.persist.delete(tid);
      if (tid === S.cur) queueRender();
      break;
    case "notice":
      if (d.text) S.notice.set(tid, d.text); else S.notice.delete(tid);
      if (tid === S.cur) queueRender();
      break;
    case "btw": onBtw(d); break;
    case "turn_start": S.busy.add(tid); S.errors.delete(tid); S.turnStart.set(tid, d.started * 1000); if (d.mode) S.modes.set(tid, d.mode); if (tid === S.cur) { syncSend(); paintCtx(); } window.CCVoice?.onTurnStart(tid); break;
    case "theme": if (d.catalog) { S.themes = d.catalog; applyBackdrop(); } break;
    case "turn_end":
      window.CCBackdrop?.event("turn_end", { ok: !S.errors.has(tid) });
      setTimeout(() => { window.CCVoice?.onTurnEnd(tid); if (tid === S.cur) refreshCtx(); }, 50);
      S.waiting.delete(tid); S.notice.delete(tid); S.modes.delete(tid); S.persist.delete(tid);
      if (S.questions.get(tid)?.length) { S.questions.set(tid, []); if (tid === S.cur) renderAsk(); }
      if (here) {
        S.th.turns.push(d.summary); S.busy.delete(tid);
        renderThread(false); renderTop(); syncSend(); updatePeek();
        const head = document.querySelector(".a-turn:last-of-type .a-head .mascot");
        if (head) { setPose(head, "wave"); setTimeout(() => setPose(head, "idle"), 2200); }
      }
      refreshThreadsSoon();
      break;
    case "turn_reverted": if (here) { const t = S.th.turns.find((x) => x.messageID === d.messageID); if (t) t.reverted = true; renderThread(true); } break;
    case "message":
      if (here) {
        const prev = S.th.msgs.get(d.message.id), m = toMsg(d.message);
        if (prev) for (const [k, p] of prev.parts) if (!m.parts.has(k)) m.parts.set(k, p);
        S.th.msgs.set(m.info.id, m); queueRender();
      }
      break;
    case "part":
      if (here) {
        const m = S.th.msgs.get(d.messageID); if (!m) break;
        const prev = m.parts.get(d.part.id);
        if (prev && (d.part.type === "text" || d.part.type === "reasoning") && (prev.text || "").length > (d.part.text || "").length) d.part.text = prev.text;
        m.parts.set(d.part.id, d.part); queueRender();
      }
      break;
    case "delta":
      if (here) {
        const part = S.th.msgs.get(d.messageID)?.parts.get(d.partID);
        if (part) { part.text = (part.text || "") + d.text; queueRender(); }
      }
      break;
  }
}
function friendlyError(msg) {
  const m = String(msg);
  if (/rate|429|quota|per-day|credits/i.test(m)) return "The model is out of free quota or rate-limited right now. Pick another model below, or try again later.";
  if (/api key|401|unauthor/i.test(m)) return "The model provider rejected the API key. Check your keys in CantoWork → Settings → Providers.";
  return m.length > 400 ? m.slice(0, 400) + "…" : m;
}

/* ═══ WIRING ═════════════════════════════════════════════════════════════ */
function setTheme(t) {
  t = t === "light" ? "light" : "dark";
  prefs.set("theme", t);
  if (window.CCBackdrop?.active()) { applyBackdrop(); return; }   // the animated theme decides the colors
  document.documentElement.setAttribute("data-theme", t);
  $("btn-theme").innerHTML = icon(t === "dark" ? "sun" : "moon");
  $("btn-theme").title = t === "dark" ? "Switch to light mode" : "Switch to dark mode";
}
function searchThreads() {
  const m = modal(`<h3>Search threads</h3><input placeholder="Type to search…"><div class="srch" style="max-height:50vh;overflow:auto;margin:-6px -6px 0"></div>`);
  const inp = m.el.querySelector("input"), box = m.el.querySelector(".srch");
  const draw = () => {
    const q = inp.value.trim().toLowerCase();
    box.innerHTML = "";
    for (const t of S.threads.filter((x) => !q || (x.title + " " + x.directory).toLowerCase().includes(q)).slice(0, 30)) {
      const b = document.createElement("button"); b.className = "mi";
      b.innerHTML = `${icon("edit", "sm")}<div><b></b><small></small></div>`;
      b.querySelector("b").textContent = t.title; b.querySelector("small").textContent = `${baseName(t.directory)} · ${ago(t.updated)}`;
      b.onclick = () => { m.close(); go("#/t/" + t.id); };
      box.appendChild(b);
    }
    if (!box.children.length) box.innerHTML = `<div class="sb-empty">No threads match.</div>`;
  };
  inp.oninput = draw; draw(); inp.focus();
}

window.addEventListener("DOMContentLoaded", () => {
  hydrate();
  setTheme(document.documentElement.getAttribute("data-theme") || "dark");
  $("btn-theme").onclick = () => { if (window.CCBackdrop?.active()) themeModal(); else setTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"); };
  $("btn-theme").oncontextmenu = (e) => { e.preventDefault(); themeModal(); };
  loadThemes().then(() => {
    // opened from CantoWork Settings → "Choose theme"
    if (new URLSearchParams(location.search).has("themes")) { history.replaceState(null, "", location.pathname + location.hash); themeModal(); }
  });
  const toggleSb = () => {
    const narrow = innerWidth <= 900;
    $("cc").classList.toggle(narrow ? "sb-open" : "sb-hidden");
    const hidden = narrow ? !$("cc").classList.contains("sb-open") : $("cc").classList.contains("sb-hidden");
    $("btn-show").classList.toggle("hidden", !hidden);
    prefs.set("sbHidden", !narrow && hidden);
  };
  $("btn-hide").onclick = toggleSb; $("btn-show").onclick = toggleSb;
  if (prefs.get("sbHidden", false) || innerWidth <= 900) { if (innerWidth > 900) $("cc").classList.add("sb-hidden"); $("btn-show").classList.remove("hidden"); }
  $("btn-new").onclick = () => newThread();
  {
    const card = $("sb-import");
    let hidden = false;
    try { hidden = localStorage.getItem("cc:importHidden") === "1"; } catch { /* storage blocked */ }
    if (card) {
      card.classList.toggle("hidden", hidden);
      $("sb-import-x").onclick = (e) => { e.preventDefault(); e.stopPropagation(); card.classList.add("hidden"); try { localStorage.setItem("cc:importHidden", "1"); } catch { /* */ } };
    }
  }
  $("btn-me").onclick = (e) => openMenu(e.currentTarget, [
    { label: "CantoCode", header: true },
    { icon: "paw", label: window.CantoPet?.state().visible ? "Hide pet" : "Show pet", run: () => window.CantoPet?.toggle().catch((err) => toast(err.message, true)) },
    { icon: "paw", label: "Change pet", run: async () => { const c = await window.CantoPet?.choose({ title: "Change your pet", confirm: "Use this pet" }); if (c) await window.CantoPet.show(c).catch((err) => toast(err.message, true)); } },
    { sep: true },
    { icon: "briefcase", label: "Business for this project", sub: "Uses its offer and brand · /business", run: () => businessCommand("") },
    { icon: "palette", label: "Theme & background", sub: window.CCBackdrop?.active()?.name || "Animated backgrounds · /custom-theme", run: themeModal },
    { icon: "settings", label: "Settings", sub: "Opens CantoWork settings", run: () => { location.href = "app.html#/settings/general"; } },
  ], "up");
  $("btn-search").onclick = searchThreads;
  $("btn-add-proj").onclick = pickProject;
  $("input").addEventListener("input", fit);
  $("input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } });
  PK = window.PromptKit?.attach($("input"), {
    commands: () => S.commands,
    runCommand: (name) => { fit(); const c = S.commands.find((x) => x.name === name); if (c?.kind === "app") runAppCommand(name, ""); else { $("input").value = "/" + name; send(); } },
    apps: appMentions, files: fileMentions,
  });
  loadCommands();
  $("btn-send").onclick = send;
  renderEffort(); paintCtx();
  $("btn-effort").onclick = (e) => effortPopover(e.currentTarget);
  $("btn-ctx").onclick = (e) => ctxPopover(e.currentTarget);
  $("btn-approve").onclick = async () => {
    const on = !$("btn-approve").classList.contains("on");
    $("btn-approve").classList.toggle("on", on);
    await post("/api/cantocode/settings", { approve: on }).catch((e) => toast(e.message, true));
    toast(on ? "CantoCode will edit files and run commands without asking" : "CantoCode will ask before editing files or running commands");
  };
  $("btn-model").onclick = (e) => openMenu(e.currentTarget, [
    { label: "Model", header: true },
    ...(S.st?.models || []).map((m) => ({ label: m.label, sub: m.provider || "", checked: m.id === S.st.model,
      run: () => pickModel(m) })),
  ], "up");
  $("btn-plus").onclick = (e) => openMenu(e.currentTarget, [
    { icon: "folderPlus", label: "Add a project folder…", run: pickProject },
    { icon: "folder", label: "Show project folder", run: () => { const d = S.cur ? S.th?.info?.directory : S.project; if (d) post("/api/cantocode/reveal", { path: d, folder: true }).catch((err) => toast(err.message, true)); } },
    { icon: "globe", label: "Open web preview", run: () => openSide("web") },
  ], "up");
  document.querySelectorAll(".side-tab").forEach((b) => b.onclick = () => openSide(b.dataset.tab, b.dataset.tab === "diff" ? null : undefined));
  $("side-close").onclick = closeSide;
  $("web-stop").onclick = () => post("/api/cantocode/browser/close").catch(() => {});
  $("peek").onclick = () => openSide("web");
  document.addEventListener("keydown", (e) => {
    const k = e.key.toLowerCase();
    if (e.ctrlKey && k === "n") { e.preventDefault(); newThread(); }
    else if (e.ctrlKey && k === "k") { e.preventDefault(); searchThreads(); }
    else if (e.ctrlKey && k === "b") { e.preventDefault(); $("btn-hide").click(); }
    else if (e.key === "Escape") { closeMenu(); document.querySelector(".lightbox")?.remove(); }
  });
  window.addEventListener("hashchange", route);
  api("/api/cantocode/state").then(applyState).catch(() => {});
  route();
  connect();
});

/* reopen here on the next launch (app.js reads it) */
try { localStorage.setItem("cw:lastPage", JSON.stringify("cantocode.html")); sessionStorage.setItem("cw:booted", "1"); } catch { /* storage blocked */ }
