/* ═══════════════════════════════════════════════════════════════════════
   Canto Notebook — page script (part 1: shell, home, sources, chat)
   Part 2 (notebook-studio.js) holds the Studio tiles, dialogs and viewers.
   Backend: core/notebook/ · REST /api/notebooks/* · WS /ws/notebook
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
const API = location.protocol.startsWith("http") ? "" : "http://127.0.0.1:5000";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const ICONS = {
  briefcase: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
  book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>', check: '<path d="M20 6 9 17l-5-5"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>', more: '<circle cx="12" cy="5" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="12" cy="19" r="1.2"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>', sort: '<path d="M3 6h18M7 12h10M10 18h4"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  share: '<path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8M16 6l-4-4-4 4M12 2v13"/>',
  panel: '<rect x="3" y="3" width="18" height="18" rx="2.5"/><path d="M9 3v18"/>', panelR: '<rect x="3" y="3" width="18" height="18" rx="2.5"/><path d="M15 3v18"/>',
  back: '<path d="m12 19-7-7 7-7M19 12H5"/>', up: '<path d="M12 19V5M5 12l7-7 7 7"/>', arrowRight: '<path d="M5 12h14M13 5l7 7-7 7"/>',
  chevDown: '<path d="m6 9 6 6 6-6"/>', chevRight: '<path d="m9 18 6-6-6-6"/>', chevLeft: '<path d="m15 18-6-6 6-6"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  sparkle: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  youtube: '<path d="M2.5 17a24.12 24.12 0 0 1 0-10 2 2 0 0 1 1.4-1.4 49.56 49.56 0 0 1 16.2 0A2 2 0 0 1 21.5 7a24.12 24.12 0 0 1 0 10 2 2 0 0 1-1.4 1.4 49.55 49.55 0 0 1-16.2 0A2 2 0 0 1 2.5 17"/><path d="m10 15 5-3-5-3z"/>',
  clipboard: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4"/>',
  audio: '<path d="M2 10v3M6 6v11M10 3v18M14 8v7M18 5v13M22 10v3"/>', video: '<path d="m22 8-6 4 6 4V8z"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
  slides: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>', mindmap: '<circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="5" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="M7.5 12H12m0 0V6.5a1.5 1.5 0 0 1 1.5-1.5h3M12 12v5.5a1.5 1.5 0 0 0 1.5 1.5h3"/>',
  report: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M9 13h6M9 17h3"/><path d="m17 3 4 4" opacity="0"/>',
  flashcards: '<rect x="2" y="6" width="15" height="14" rx="2"/><path d="M7 3h13a2 2 0 0 1 2 2v11"/>', quiz: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
  infographic: '<path d="M3 3v18h18"/><path d="M7 16v-5M12 16V8M17 16v-3"/>', table: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>', trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  copy: '<rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  pin: '<path d="M12 17v5M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
  note: '<path d="M15.5 3H5a2 2 0 0 0-2 2v14c0 1.1.9 2 2 2h14a2 2 0 0 0 2-2V8.5L15.5 3Z"/><path d="M15 3v6h6"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>', play: '<path d="M6 4l14 8-14 8z"/>', pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>', refresh: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
  thumbUp: '<path d="M7 10v12M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/>',
  thumbDown: '<path d="M17 14V2M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/>',
  sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  wand: '<path d="m15 4 5 5L9 20H4v-5z"/><path d="m13 6 5 5"/><path d="M19 2v3M17.5 3.5h3M5 3v2M4 4h2"/>',
  zoomIn: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M11 8v6M8 11h6"/>', zoomOut: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M8 11h6"/>',
  expand: '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>', shuffle: '<path d="M2 18h1.4c1.3 0 2.5-.6 3.3-1.7l6.1-8.6c.7-1.1 2-1.7 3.3-1.7H22M18 2l4 4-4 4M2 6h1.9c1.5 0 2.9.9 3.6 2.2M22 18h-5.9c-1.3 0-2.6-.7-3.3-1.8l-.5-.8M18 14l4 4-4 4"/>',
  bulb: '<path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/>', target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  phone: '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21"/>',
  exam: '<path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18M8 15h2M14 15h2"/>',
  plan: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18M8 15h2M14 15h2"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>', bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  trend: '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>', package: '<path d="m7.5 4.27 9 5.15M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  sheet: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>', present: '<path d="M2 3h20M21 3v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3M7 21l5-5 5 5"/>',
};
const icon = (n, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;
const KIND_ICON = { pdf: "file", doc: "file", book: "book", slides: "slides", sheet: "sheet", text: "note", note: "note", report: "report",
  web: "globe", youtube: "youtube", audio: "audio", video: "video", image: "image", business: "briefcase" };

const S = {
  view: "home", list: [], tab: "all", layout: "grid", sort: "recent", query: "",
  nb: null, meta: null, turn: null, pane: "chat",
  srcView: null, studioView: null, ws: null, cites: new Map(),
};
const prefs = {
  get(k, d) { try { const v = localStorage.getItem("nb:" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("nb:" + k, JSON.stringify(v)); } catch { /* blocked */ } },
};

/* ═══ helpers ═══ */
async function api(path, opts = {}) {
  const init = { method: opts.method || (opts.body !== undefined ? "POST" : "GET"), headers: {} };
  if (opts.body !== undefined) {
    if (opts.raw) init.body = opts.body;
    else { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  }
  const r = await fetch(API + path, init);
  let data = null;
  try { data = await r.json(); } catch { /* not json */ }
  if (!r.ok || (data && data.error && r.status >= 400)) throw new Error((data && data.error) || `Request failed (${r.status})`);
  return data;
}
function toast(text, bad = false) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : "");
  t.innerHTML = `${bad ? "" : '<span class="t-dot"></span>'}<span>${esc(text)}</span>`;
  $("toasts").appendChild(t);
  setTimeout(() => { t.style.transition = "opacity .3s"; t.style.opacity = "0"; setTimeout(() => t.remove(), 300); }, bad ? 5200 : 2600);
}
function ago(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return new Date(ts * 1000).toLocaleDateString([], { month: "short", day: "numeric", year: new Date(ts * 1000).getFullYear() !== new Date().getFullYear() ? "numeric" : undefined });
}
const dateOf = (ts) => new Date(ts * 1000).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
const timeOf = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function fmtDur(s) { s = Math.max(1, Math.round(s || 0)); if (s < 60) return `${s}s`; const m = Math.floor(s / 60), r = s % 60; return r ? `${m}m ${r}s` : `${m}m`; }
function clock(s) { s = Math.max(0, Math.floor(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }
function copy(text, btn) {
  navigator.clipboard?.writeText(text).then(() => {
    if (btn) { const old = btn.innerHTML; btn.innerHTML = icon("check", "sm"); setTimeout(() => (btn.innerHTML = old), 1300); }
    else toast("Copied");
  }).catch(() => toast("Couldn't copy to the clipboard.", true));
}
function md(text) { return window.CantoMd ? CantoMd.render(text || "") : esc(text || "").replace(/\n/g, "<br>"); }
function closeMenus() { document.querySelectorAll(".menu, .cite-pop").forEach((m) => m.remove()); }
function menu(anchor, items, opts = {}) {
  closeMenus();
  const m = document.createElement("div");
  m.className = "menu";
  for (const it of items) {
    if (it === "-") { m.insertAdjacentHTML("beforeend", '<div class="menu-sep"></div>'); continue; }
    const b = document.createElement("button");
    b.className = "menu-item" + (it.danger ? " danger" : "");
    b.innerHTML = `${it.icon ? icon(it.icon) : ""}<div>${esc(it.label)}${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</div>${it.on ? `<span class="check">${icon("check", "sm")}</span>` : ""}`;
    b.onclick = (e) => { e.stopPropagation(); m.remove(); it.run && it.run(); };
    m.appendChild(b);
  }
  if (opts.html) m.innerHTML = opts.html;
  document.body.appendChild(m);
  const r = anchor.getBoundingClientRect(), mw = m.offsetWidth, mh = m.offsetHeight;
  let x = opts.alignRight === false ? r.left : r.right - mw, y = r.bottom + 6;
  if (x < 8) x = 8; if (x + mw > innerWidth - 8) x = innerWidth - mw - 8;
  if (y + mh > innerHeight - 8) y = Math.max(8, r.top - mh - 6);
  m.style.left = x + "px"; m.style.top = y + "px";
  setTimeout(() => document.addEventListener("mousedown", function off(e) { if (!m.contains(e.target)) { m.remove(); document.removeEventListener("mousedown", off); } }), 0);
  return m;
}
function dialog({ title, icon: ic, color, body, foot, wide, onClose }) {
  const s = document.createElement("div");
  s.className = "scrim";
  s.innerHTML = `<div class="dlg${wide ? " wide" : ""}" role="dialog" aria-modal="true" style="${color ? `--tc:${color}` : ""}">
    <div class="dlg-head">${ic ? `<span class="h-ico">${icon(ic)}</span>` : ""}<h3>${esc(title)}</h3><button class="icon-btn" data-x title="Close">${icon("x")}</button></div>
    <div class="dlg-body"></div>${foot !== false ? '<div class="dlg-foot"></div>' : ""}</div>`;
  const el = s.querySelector(".dlg");
  if (typeof body === "string") el.querySelector(".dlg-body").innerHTML = body; else if (body) el.querySelector(".dlg-body").appendChild(body);
  if (foot && el.querySelector(".dlg-foot")) el.querySelector(".dlg-foot").innerHTML = foot;
  const close = () => { s.remove(); document.removeEventListener("keydown", key); onClose && onClose(); };
  const key = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", key);
  s.addEventListener("mousedown", (e) => { if (e.target === s) close(); });
  el.querySelector("[data-x]").onclick = close;
  document.body.appendChild(s);
  return { el, close, q: (sel) => el.querySelector(sel), qa: (sel) => el.querySelectorAll(sel) };
}
function confirmBox(title, text, okLabel, run) {
  const d = dialog({ title, body: `<p style="color:var(--muted);font-size:14px;line-height:1.55">${esc(text)}</p>`,
    foot: `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-danger" data-ok>${esc(okLabel)}</button>` });
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = () => { d.close(); run(); };
}
function promptBox(title, value, okLabel, run) {
  const d = dialog({ title, body: `<input class="inp" value="${esc(value)}">`,
    foot: `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>${esc(okLabel)}</button>` });
  const inp = d.q("input");
  setTimeout(() => { inp.focus(); inp.select(); }, 30);
  const ok = () => { const v = inp.value.trim(); if (v) { d.close(); run(v); } };
  inp.onkeydown = (e) => { if (e.key === "Enter") ok(); };
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = ok;
}

/* ═══ websocket ═══ */
let wsDelay = 1000;
function connect() {
  const url = (API ? API.replace(/^http/, "ws") : `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`) + "/ws/notebook";
  let ws;
  try { ws = new WebSocket(url); } catch { return setTimeout(connect, wsDelay); }
  S.ws = ws;
  ws.onopen = () => { wsDelay = 1000; if (S.nb) refreshNotebook(true); };
  ws.onmessage = (e) => { try { onEvent(JSON.parse(e.data)); } catch (err) { console.warn(err); } };
  ws.onclose = () => { setTimeout(connect, wsDelay); wsDelay = Math.min(wsDelay * 1.6, 12000); };
}
function onEvent(d) {
  if (d.type === "notebook") {
    const row = S.list.find((x) => x.id === d.nb);
    if (row && d.summary) Object.assign(row, d.summary);
    if (S.nb && S.nb.id === d.nb) {
      if (d.summary) { S.nb.title = d.summary.title; S.nb.emoji = d.summary.emoji; renderTop(); }
      if (d.chat_cfg) S.nb.chat_cfg = d.chat_cfg;
    }
    if (S.view === "home") renderHome();
    return;
  }
  if (!S.nb || d.nb !== S.nb.id) return;
  const nb = S.nb;
  switch (d.type) {
    case "source": {
      const i = nb.sources.findIndex((s) => s.id === d.source.id);
      if (i >= 0) nb.sources[i] = d.source; else nb.sources.push(d.source);
      renderSources(); renderComposerState(); renderStudioTiles();
      if (S.srcView && S.srcView.id === d.source.id && d.source.status === "ready" && !S.srcView.text) openSource(d.source.id);
      break;
    }
    case "guide": nb.guide = d.guide; renderChat(); break;
    case "progress": nb.progress = d.progress; renderOutputs(); break;
    case "notes": nb.notes = d.notes; renderSources(); break;
    case "research": nb.research = d.research; renderResearch(); break;
    case "message": {
      if (!nb.messages.some((m) => m.id === d.message.id)) nb.messages.push(d.message);
      if (d.message.role === "assistant") S.turn = null;
      renderChat(true);
      break;
    }
    case "turn": S.turn = d.turn; renderTurn(); renderComposerState(); break;
    case "draft": if (S.turn && S.turn.id === d.turn) { S.turn.draft = d.draft; renderDraft(); } break;
    case "studio": {
      const i = nb.studio.findIndex((x) => x.id === d.item.id);
      const was = i >= 0 ? nb.studio[i].status : null;
      if (i >= 0) nb.studio[i] = d.item; else nb.studio.unshift(d.item);
      if (was && was !== "ready" && d.item.status === "ready") toast(`${d.item.title} is ready`);
      if (was && was !== "error" && d.item.status === "error") toast(`${d.item.title}: ${d.item.error || "failed"}`, true);
      renderOutputs();
      if (S.studioView && S.studioView.kind === "item" && S.studioView.id === d.item.id && (was !== d.item.status || d.item.type === "slides")) window.openItem && openItem(d.item.id, true);
      break;
    }
  }
}

/* ═══ router ═══ */
function route() {
  const m = location.hash.match(/^#\/n\/([\w]+)/);
  if (m) openNotebook(m[1]); else showHome();
}
addEventListener("hashchange", route);

/* ═══ HOME ═══ */
const STARTERS = [
  { id: "business", ico: "briefcase", kick: "Business review", title: "Review your business", sub: "Bring in your plan, marketing and revenue → a business map, debrief podcast, SWOT", c1: "#f5a524", c2: "#ef4444", action: "business" },
  { id: "exam", ico: "cap", kick: "Exam revision", title: "Revise for an exam", sub: "Upload notes and past papers → flashcards, quizzes, a study guide", c1: "#6b5cff", c2: "#22b8d6", action: "add" },
  { id: "paper", ico: "flask", kick: "Research", title: "Understand a research paper", sub: "Add a PDF and get a briefing, key terms and a mind map", c1: "#0ea5c4", c2: "#10b981", action: "add" },
  { id: "youtube", ico: "play", kick: "Lectures", title: "Learn from YouTube lectures", sub: "Paste lecture links — chat with the transcript, make notes", c1: "#ef4444", c2: "#f97316", action: "youtube" },
  { id: "web", ico: "globe", kick: "Discover", title: "Research a topic from the web", sub: "Type a topic and let Deep Research find and read sources", c1: "#8b5cf6", c2: "#ec4899", action: "discover" },
  { id: "present", ico: "mic", kick: "Presentations", title: "Prepare a presentation", sub: "Turn your material into slides, speaker notes and a video", c1: "#f59e0b", c2: "#ef4444", action: "add" },
];
function buildHome() {
  $("brand-mark").innerHTML = '<img src="notebook-mark.svg" alt="">';
  document.querySelectorAll(".n-logo .brand-mark").forEach((n) => (n.innerHTML = '<img src="notebook-mark.svg" alt="">'));
  $("h-search-ico").innerHTML = icon("search", "sm");
  $("sort-btn").innerHTML = icon("sort");
  $("new-nb").innerHTML = `${icon("plus", "sm")}New notebook`;
  const [g, l] = $("h-layout").children;
  g.innerHTML = icon("grid", "sm"); l.innerHTML = icon("list", "sm");
  S.layout = prefs.get("layout", "grid");
  S.sort = prefs.get("sort", "recent");
  $("h-layout").querySelectorAll("button").forEach((b) => {
    b.classList.toggle("on", b.dataset.layout === S.layout);
    b.onclick = () => { S.layout = b.dataset.layout; prefs.set("layout", S.layout); $("h-layout").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); renderHome(); };
  });
  $("home-tabs").querySelectorAll(".tab").forEach((t) => t.onclick = () => {
    S.tab = t.dataset.tab; $("home-tabs").querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t)); renderHome();
  });
  $("h-search").oninput = (e) => { S.query = e.target.value.trim().toLowerCase(); renderHome(); };
  $("sort-btn").onclick = (e) => menu(e.currentTarget, [
    { label: "Most recent", on: S.sort === "recent", run: () => setSort("recent") },
    { label: "Title", on: S.sort === "title", run: () => setSort("title") },
    { label: "Date created", on: S.sort === "created", run: () => setSort("created") },
  ], { alignRight: false });
  $("new-nb").onclick = () => newNotebook();
  $("import-nb").innerHTML = `${icon("upload", "sm")}Import`;
  $("import-nb").onclick = importNotebook;
  const st = $("starters");
  st.innerHTML = STARTERS.map((s) => `<button class="starter" data-s="${s.id}">
      <span class="st-ico cw-tile">${CantoIcon(s.ico)}</span><span class="kick">${esc(s.kick)}</span><b>${esc(s.title)}</b><small>${esc(s.sub)}</small></button>`).join("");
  st.querySelectorAll(".starter").forEach((b) => b.onclick = () => {
    const s = STARTERS.find((x) => x.id === b.dataset.s);
    newNotebook(s);
  });
}
function setSort(v) { S.sort = v; prefs.set("sort", v); renderHome(); }
async function loadList() {
  try { S.list = (await api("/api/notebooks")).notebooks; } catch (e) { S.list = []; toast("Couldn't reach CantoWork: " + e.message, true); }
  renderHome();
}
function showHome() {
  S.view = "home"; S.nb = null; S.turn = null; S.srcView = null; S.studioView = null;
  $("home").classList.remove("hidden"); $("nb").classList.add("hidden");
  document.title = "Canto Notebook";
  loadList();
}
function renderHome() {
  if (S.view !== "home") return;
  let rows = S.list.slice();
  if (S.tab === "pinned") rows = rows.filter((r) => r.pinned);
  if (S.query) rows = rows.filter((r) => r.title.toLowerCase().includes(S.query));
  rows.sort((a, b) => S.sort === "title" ? a.title.localeCompare(b.title) : S.sort === "created" ? b.created - a.created : (b.pinned - a.pinned) || b.updated - a.updated);
  $("starter-sec").classList.toggle("hidden", S.tab !== "all" || !!S.query);
  $("recent-title").textContent = S.tab === "pinned" ? "Pinned notebooks" : S.tab === "mine" ? "My notebooks" : "Recent notebooks";
  const g = $("nb-grid");
  if (S.layout === "list") {
    g.className = "nb-list";
    g.innerHTML = `<div class="nb-row head"><span></span><span>Title</span><span class="c-hide">Sources</span><span class="c-hide">Created</span><span></span></div>` +
      (rows.length ? rows.map((r) => `<div class="nb-row" data-id="${r.id}" role="button" tabindex="0"><span class="em">${esc(r.emoji)}</span><b>${esc(r.title)}</b>
        <span class="c-hide">${r.sources} source${r.sources === 1 ? "" : "s"}</span><span class="c-hide">${dateOf(r.created)}</span>
        <button class="icon-btn sm menu-btn" data-menu="${r.id}" title="More">${icon("more", "sm")}</button></div>`).join("")
        : `<div class="h-empty">${S.query ? "No notebooks match your search." : "No notebooks yet."}</div>`);
  } else {
    g.className = "nb-grid";
    const newCard = S.query || S.tab === "pinned" ? "" : `<button class="nb-card new" id="nb-new-card"><span class="plus">${icon("plus", "lg")}</span><b>Create new notebook</b></button>`;
    g.innerHTML = newCard + rows.map((r, k) => `<div class="nb-card" data-id="${r.id}" role="button" tabindex="0" style="--c:${r.color || "#6b5cff"};animation-delay:${Math.min(k, 12) * 25}ms">
        <span class="tile">${esc(r.emoji)}</span>${r.pinned ? `<span class="pin">${icon("pin", "sm")}</span>` : ""}
        <button class="icon-btn sm menu-btn" data-menu="${r.id}" title="More">${icon("more", "sm")}</button>
        <b>${esc(r.title)}</b><small>${dateOf(r.updated)} · ${r.sources} source${r.sources === 1 ? "" : "s"}${r.studio ? ` · ${r.studio} made` : ""}</small></div>`).join("")
      + (!rows.length && (S.query || S.tab === "pinned") ? `<div class="h-empty">${S.query ? "No notebooks match your search." : "Pin a notebook from its ⋮ menu to keep it here."}</div>` : "");
    const nc = $("nb-new-card");
    if (nc) nc.onclick = () => newNotebook();
  }
  g.querySelectorAll("[data-id]").forEach((c) => {
    c.onclick = (e) => { if (!e.target.closest("[data-menu]")) location.hash = "#/n/" + c.dataset.id; };
    c.onkeydown = (e) => { if (e.key === "Enter") location.hash = "#/n/" + c.dataset.id; };
  });
  g.querySelectorAll("[data-menu]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); nbMenu(b, S.list.find((x) => x.id === b.dataset.menu)); });
}
function nbMenu(anchor, r) {
  menu(anchor, [
    { icon: "edit", label: "Rename", run: () => promptBox("Rename notebook", r.title, "Rename", async (v) => { await api(`/api/notebooks/${r.id}`, { method: "PATCH", body: { title: v } }); r.title = v; renderHome(); }) },
    { icon: "pin", label: r.pinned ? "Unpin" : "Pin to top", run: async () => { await api(`/api/notebooks/${r.id}`, { method: "PATCH", body: { pinned: !r.pinned } }); r.pinned = !r.pinned; renderHome(); } },
    { icon: "download", label: "Export as Markdown", run: () => (location.href = `${API}/api/notebooks/${r.id}/export`) },
    "-",
    { icon: "trash", label: "Delete", danger: true, run: () => confirmBox("Delete this notebook?", `“${r.title}” and everything in it — sources, notes, chat and Studio items — will be deleted. This can't be undone.`, "Delete",
      async () => { await api(`/api/notebooks/${r.id}`, { method: "DELETE" }); S.list = S.list.filter((x) => x.id !== r.id); renderHome(); toast("Notebook deleted"); }) },
  ]);
}
async function newNotebook(starter) {
  try {
    const nb = await api("/api/notebooks", { body: {} });
    S.pendingStarter = starter || { action: "add" };
    location.hash = "#/n/" + nb.id;
  } catch (e) { toast("Couldn't create the notebook: " + e.message, true); }
}

/* ═══ NOTEBOOK ═══ */
async function openNotebook(id) {
  S.view = "nb";
  $("home").classList.add("hidden"); $("nb").classList.remove("hidden");
  if (!S.nb || S.nb.id !== id) { S.srcView = null; S.studioView = null; S.turn = null; }
  try {
    const nb = await api(`/api/notebooks/${id}`);
    S.nb = nb; S.turn = nb.turn || null;
  } catch (e) { toast(e.message, true); location.hash = ""; return; }
  if (!S.meta) { try { S.meta = await api("/api/notebooks/meta"); } catch { S.meta = { languages: ["English"], accept: [] }; } }
  buildNotebook();
  const st = S.pendingStarter; S.pendingStarter = null;
  if (st) setTimeout(() => {
    if (st.action === "business") businessDialog();
    else if (st.action === "discover") { setPane("src"); const t = $("disc-q"); if (t) { t.focus(); S.discMode = "deep"; renderDiscoverMode(); } }
    else addSourcesDialog(st.action === "youtube" ? "link" : "");
  }, 200);
}
async function refreshNotebook(quiet) {
  if (!S.nb) return;
  try { const nb = await api(`/api/notebooks/${S.nb.id}`); S.nb = nb; S.turn = nb.turn || null; buildNotebook(); }
  catch (e) { if (!quiet) toast(e.message, true); }
}
function buildNotebook() {
  renderTop();
  const panes = $("panes");
  panes.classList.toggle("src-closed", prefs.get("srcClosed", false) && !S.srcView);
  panes.classList.toggle("studio-closed", prefs.get("studioClosed", false) && !S.studioView);
  renderSrcPane(); renderChatPane(); renderStudioPane();
  setPane(S.pane);
  $("m-tabs").querySelectorAll("button").forEach((b) => b.onclick = () => setPane(b.dataset.pane));
}
function setPane(p) {
  S.pane = p;
  $("m-tabs").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.pane === p));
  $("p-src").classList.toggle("m-on", p === "src"); $("p-chat").classList.toggle("m-on", p === "chat"); $("p-studio").classList.toggle("m-on", p === "studio");
}
function renderTop() {
  const nb = S.nb;
  document.title = `${nb.title} — Canto Notebook`;
  $("n-emoji").textContent = nb.emoji || "📘";
  const t = $("n-title");
  if (document.activeElement !== t) t.value = nb.title;
  t.style.width = Math.min(Math.max(nb.title.length, 8) * 11 + 30, innerWidth * 0.46) + "px";
  t.onkeydown = (e) => { if (e.key === "Enter") t.blur(); if (e.key === "Escape") { t.value = nb.title; t.blur(); } };
  t.onblur = async () => {
    const v = t.value.trim();
    if (v && v !== nb.title) { nb.title = v; renderTop(); try { await api(`/api/notebooks/${nb.id}`, { method: "PATCH", body: { title: v } }); } catch (e) { toast(e.message, true); } }
    else t.value = nb.title;
  };
  $("n-home").onclick = () => (location.hash = "");
  $("n-emoji").onclick = (e) => {
    const EM = ["📘","📗","📙","📕","🧠","🔬","🧪","🌍","📐","🧬","💡","🎓","📊","🏛️","🎨","⚙️","🩺","📜","🌱","🚀","⚖️","💻","🎵","🧮","🗺️","🐾","☀️","🌊","🔭","📝","🧩","🏆"];
    const m = menu(e.currentTarget, [], { alignRight: false, html: `<div class="emoji-grid">${EM.map((x) => `<button>${x}</button>`).join("")}</div>` });
    m.querySelectorAll("button").forEach((b) => b.onclick = async () => { m.remove(); nb.emoji = b.textContent; renderTop(); await api(`/api/notebooks/${nb.id}`, { method: "PATCH", body: { emoji: nb.emoji } }).catch(() => {}); });
  };
  $("n-new").innerHTML = `${icon("plus", "sm")}<span>Create notebook</span>`;
  $("n-new").onclick = () => newNotebook();
  $("n-share").innerHTML = `${icon("share", "sm")}<span>Share</span>`;
  $("n-share").onclick = (e) => menu(e.currentTarget, [
    { icon: "users", label: "Share with classmates", sub: "Study pack or notebook file", run: shareDialog },
    { icon: "download", label: "Export notebook", sub: "Overview, sources and notes as Markdown", run: () => (location.href = `${API}/api/notebooks/${nb.id}/export`) },
    { icon: "copy", label: "Copy notebook overview", run: () => copy(`${nb.title}\n\n${(nb.guide && nb.guide.summary) || ""}`) },
  ]);
  $("n-settings").innerHTML = icon("sliders");
  $("n-settings").onclick = chatSettings;
  $("n-more").innerHTML = icon("more");
  $("n-more").onclick = (e) => menu(e.currentTarget, [
    { icon: "pin", label: nb.pinned ? "Unpin notebook" : "Pin notebook", run: async () => { nb.pinned = !nb.pinned; await api(`/api/notebooks/${nb.id}`, { method: "PATCH", body: { pinned: nb.pinned } }); } },
    { icon: "refresh", label: "Clear chat history", run: () => confirmBox("Clear the chat?", "Every message in this notebook's chat will be deleted. Your sources, notes and Studio items stay.", "Clear chat", async () => { await api(`/api/notebooks/${nb.id}/chat`, { method: "DELETE" }); nb.messages = []; renderChat(); }) },
    "-",
    { icon: "trash", label: "Delete notebook", danger: true, run: () => confirmBox("Delete this notebook?", "Everything in it will be deleted. This can't be undone.", "Delete", async () => { await api(`/api/notebooks/${nb.id}`, { method: "DELETE" }); location.hash = ""; }) },
  ]);
}

/* ═══ SOURCES PANE ═══ */
const ready = () => S.nb.sources.filter((s) => s.status === "ready");
const selected = () => S.nb.sources.filter((s) => s.status === "ready" && s.enabled);
function paneHead(title, side, extra = "") {
  const closed = $("panes").classList.contains(side === "src" ? "src-closed" : "studio-closed");
  return `<div class="pane-head">${side === "studio" ? "" : ""}<h3>${title}</h3>${extra}
    <button class="icon-btn sm collapse-btn" data-collapse="${side}" title="${closed ? "Expand" : "Collapse"}">${icon(side === "src" ? "panel" : "panelR", "sm")}</button></div>`;
}
function wireCollapse(root) {
  root.querySelectorAll("[data-collapse]").forEach((b) => b.onclick = () => {
    const side = b.dataset.collapse, cls = side === "src" ? "src-closed" : "studio-closed";
    const on = !$("panes").classList.contains(cls);
    $("panes").classList.toggle(cls, on);
    if (on) $("panes").classList.remove(side === "src" ? "src-wide" : "studio-wide");
    prefs.set(side === "src" ? "srcClosed" : "studioClosed", on);
    if (side === "src") { S.srcView = null; renderSrcPane(); } else { S.studioView = null; renderStudioPane(); }
  });
}
function renderSrcPane() {
  const p = $("p-src");
  const closed = $("panes").classList.contains("src-closed");
  p.classList.toggle("closed", closed);
  $("panes").classList.toggle("src-wide", !!S.srcView && !closed);
  if (S.srcView && !closed) return renderSourceViewer();
  p.innerHTML = paneHead("Sources", "src") + `
    <div class="rail"><button class="icon-btn" data-rail="add" title="Add sources">${icon("plus")}</button><button class="icon-btn" data-rail="note" title="Create note">${icon("note")}</button></div>
    <div class="pane-body" id="src-body">
      <div class="src-actions"><button class="btn btn-secondary" id="add-src">${icon("plus", "sm")}Add sources</button><button class="btn btn-secondary" id="add-note">${icon("note", "sm")}Create note</button></div>
      <div class="discover"><textarea id="disc-q" rows="1" placeholder="Search the web for new sources"></textarea>
        <div class="disc-bar"><button class="chip-btn" id="disc-web">${icon("globe")}<span class="lbl lbl-web">Web</span>${icon("chevDown")}</button><button class="chip-btn" id="disc-mode"></button><button class="go-btn" id="disc-go" disabled title="Search">${icon("arrowRight", "sm")}</button></div></div>
      <div id="research"></div>
      <div id="src-list-wrap"></div>
    </div><div class="drop-veil">Drop files to add them as sources</div>`;
  wireCollapse(p);
  p.querySelectorAll("[data-rail]").forEach((b) => b.onclick = () => { $("panes").classList.remove("src-closed"); prefs.set("srcClosed", false); renderSrcPane(); b.dataset.rail === "add" ? addSourcesDialog() : newNote(); });
  $("add-src").onclick = () => addSourcesDialog();
  $("add-note").onclick = () => newNote();
  const q = $("disc-q");
  q.oninput = () => { q.style.height = "auto"; q.style.height = Math.min(q.scrollHeight, 120) + "px"; $("disc-go").disabled = !q.value.trim(); };
  q.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); startResearch(); } };
  $("disc-go").onclick = startResearch;
  $("disc-web").onclick = (e) => menu(e.currentTarget, [
    { icon: "globe", label: "Web", sub: "Articles, papers and sites", on: (S.discSrc || "web") === "web", run: () => { S.discSrc = "web"; } },
    { icon: "youtube", label: "YouTube", sub: "Find lecture videos with captions", on: S.discSrc === "youtube", run: () => { S.discSrc = "youtube"; } },
  ], { alignRight: false });
  renderDiscoverMode();
  // drag & drop files anywhere on the pane
  p.ondragover = (e) => { if ([...(e.dataTransfer?.types || [])].includes("Files")) { e.preventDefault(); p.classList.add("dropping"); } };
  p.ondragleave = (e) => { if (!p.contains(e.relatedTarget)) p.classList.remove("dropping"); };
  p.ondrop = (e) => { e.preventDefault(); p.classList.remove("dropping"); uploadFiles(e.dataTransfer.files); };
  renderResearch();
  renderSources();
}
function renderDiscoverMode() {
  const b = $("disc-mode");
  if (!b) return;
  const deep = S.discMode === "deep";
  b.innerHTML = `${icon(deep ? "target" : "sparkle")}<span class="lbl"><span class="full">${deep ? "Deep Research" : "Fast Research"}</span><span class="short">${deep ? "Deep" : "Fast"}</span></span>${icon("chevDown")}`;
  b.onclick = (e) => menu(e.currentTarget, [
    { icon: "sparkle", label: "Fast Research", sub: "Great for quick results", on: !deep, run: () => { S.discMode = "fast"; renderDiscoverMode(); } },
    { icon: "target", label: "Deep Research", sub: "In-depth report and results", on: deep, run: () => { S.discMode = "deep"; renderDiscoverMode(); } },
  ], { alignRight: false });
}
function renderSources() {
  const w = $("src-list-wrap");
  if (!w || !S.nb) return;
  const nb = S.nb, list = nb.sources;
  const notes = nb.notes || [];
  if (!list.length && !notes.length) {
    w.innerHTML = `<div class="src-empty"><div class="ico">${icon("file", "lg")}</div><b>Saved sources will appear here</b>
      Add PDFs, websites, YouTube videos, audio files, documents or pasted text — then ask questions or create things based on them.<br>Drop files here or <a id="src-empty-add">add a source</a>.<br><a id="src-empty-biz">${icon("briefcase", "sm")} Add your business</a> to study its plan, marketing and numbers.</div>`;
    $("src-empty-add").onclick = () => addSourcesDialog();
    $("src-empty-biz").onclick = () => businessDialog();
    return;
  }
  const rdy = ready(), sel = selected();
  const allOn = rdy.length && sel.length === rdy.length;
  let h = "";
  const bizSrc = list.filter((s) => s.kind === "business");
  if (bizSrc.length) h += `<div class="biz-sync"><span>${icon("briefcase", "sm")}${bizSrc.length} from your business</span><button class="chip-btn" id="biz-sync">${icon("refresh", "sm")}Sync latest</button></div>`;
  if (list.length) {
    h += `<div class="sel-all"><label for="sel-all">Select all sources</label><input type="checkbox" class="cb" id="sel-all" ${allOn ? "checked" : ""}></div><div class="src-list">`;
    for (const s of list) {
      const fav = (s.kind === "web" && s.url) ? `<img src="https://www.google.com/s2/favicons?domain=${encodeURIComponent(new URL(s.url).hostname)}&sz=32" alt="">` : icon(KIND_ICON[s.kind] || "file");
      const sub = s.status === "processing" ? "Reading…" : s.status === "error" ? (s.error || "Couldn't read this source") :
        s.kind === "business" ? `From Business Builder · updated ${ago(s.synced || s.added)}` : (s.words ? `${s.words.toLocaleString()} words` : "");
      h += `<div class="src-row ${s.status === "error" ? "err" : ""} ${s.status === "processing" ? "processing" : ""}" data-sid="${s.id}">
        <span class="src-ico k-${esc(s.kind)}">${fav}</span><div class="src-name"><b title="${esc(s.title)}">${esc(s.title)}</b><small>${esc(sub)}</small></div>
        <button class="icon-btn sm menu-btn" data-smenu="${s.id}" title="More">${icon("more", "sm")}</button>
        ${s.status === "processing" ? '<span class="spin"></span>' : s.status === "ready" ? `<input type="checkbox" class="cb" data-cb="${s.id}" ${s.enabled ? "checked" : ""} title="Use in chat and Studio">` : ""}</div>`;
    }
    h += "</div>";
  }
  if (notes.length) {
    h += `<div class="sub-head"><span>Notes</span></div>`;
    for (const n of notes) h += `<div class="note-row" data-note="${n.id}"><span class="src-ico">${icon(n.kind === "saved" ? "pin" : "note")}</span><div class="src-name"><b>${esc(n.title)}</b><p>${esc((n.body || "").replace(/[#*>`_\[\]]/g, "").slice(0, 140))}</p></div></div>`;
  }
  w.innerHTML = h;
  if ($("biz-sync")) $("biz-sync").onclick = () => syncSources(bizSrc);
  const sa = $("sel-all");
  if (sa) {
    sa.indeterminate = sel.length > 0 && sel.length < rdy.length;
    sa.onchange = async () => { const on = sa.checked; nb.sources.forEach((s) => (s.enabled = on)); renderSources(); renderComposerState(); await api(`/api/notebooks/${nb.id}/sources/select`, { body: { enabled: on } }).catch(() => {}); };
  }
  w.querySelectorAll("[data-cb]").forEach((c) => {
    c.onclick = (e) => e.stopPropagation();
    c.onchange = async () => { const s = nb.sources.find((x) => x.id === c.dataset.cb); s.enabled = c.checked; renderSources(); renderComposerState(); await api(`/api/notebooks/${nb.id}/sources/${s.id}`, { method: "PATCH", body: { enabled: s.enabled } }).catch(() => {}); };
  });
  w.querySelectorAll("[data-sid]").forEach((r) => r.onclick = (e) => { if (!e.target.closest("button,input")) openSource(r.dataset.sid); });
  w.querySelectorAll("[data-smenu]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); srcMenu(b, nb.sources.find((x) => x.id === b.dataset.smenu)); });
  w.querySelectorAll("[data-note]").forEach((r) => r.onclick = () => openNote(r.dataset.note));
}
function srcMenu(anchor, s) {
  const items = [];
  if (s.status === "ready") items.push({ icon: "file", label: "Open source", run: () => openSource(s.id) });
  items.push({ icon: "edit", label: "Rename source", run: () => promptBox("Rename source", s.title, "Rename", async (v) => { s.title = v; renderSources(); await api(`/api/notebooks/${S.nb.id}/sources/${s.id}`, { method: "PATCH", body: { title: v } }); }) });
  if (s.url) items.push({ icon: "link", label: "Open original", run: () => window.open(s.url, "_blank") });
  if (s.kind === "business") items.push({ icon: "refresh", label: "Sync latest", sub: "Rebuild from Business Builder's records", run: () => syncSources([s]) });
  items.push("-", { icon: "trash", label: "Remove source", danger: true, run: () => confirmBox("Remove this source?", `“${s.title}” will be removed from the notebook.`, "Remove", async () => {
    S.nb.sources = S.nb.sources.filter((x) => x.id !== s.id); if (S.srcView && S.srcView.id === s.id) S.srcView = null; renderSrcPane(); renderComposerState(); renderStudioTiles();
    await api(`/api/notebooks/${S.nb.id}/sources/${s.id}`, { method: "DELETE" }).catch((e) => toast(e.message, true));
  }) });
  menu(anchor, items);
}

/* add sources */
function addSourcesDialog(focus = "") {
  const n = S.nb.sources.length, max = (S.meta && S.meta.max_sources) || 50;
  const d = dialog({ title: "Add sources", icon: "upload", wide: true, foot: false, body: `
    <p style="color:var(--muted);font-size:13.5px;margin:-2px 0 14px;line-height:1.55">Sources let Canto Notebook base its answers on the information that matters most to you. Examples: lecture notes, textbook chapters, research papers, YouTube lectures, meeting recordings.</p>
    <div class="add-zone" id="az"><span class="up">${icon("upload", "lg")}</span><b>Upload sources</b><span>Drag and drop or <a id="az-pick">choose files</a> to upload</span>
      <small style="color:var(--faint)">PDF, Word, PowerPoint, EPUB, text, Markdown, CSV / Excel, audio (MP3, WAV, M4A), video, images</small></div>
    <div class="add-kinds">
      <div class="add-kind"><h5>${icon("link", "sm")}Link</h5><button class="btn" data-k="web">${icon("globe", "sm")}Website</button><button class="btn" data-k="yt">${icon("youtube", "sm")}YouTube</button></div>
      <div class="add-kind"><h5>${icon("clipboard", "sm")}Paste text</h5><button class="btn" data-k="text">${icon("clipboard", "sm")}Copied text</button></div>
      <div class="add-kind"><h5>${icon("globe", "sm")}Discover</h5><button class="btn" data-k="disc">${icon("sparkle", "sm")}Find sources on the web</button></div>
      <div class="add-kind"><h5>${icon("briefcase", "sm")}Your business</h5><button class="btn" data-k="biz">${icon("briefcase", "sm")}Add your business</button></div>
    </div>
    <div class="limit"><span>Source limit</span><div class="bar"><i style="width:${Math.min(100, n / max * 100)}%"></i></div><span>${n} / ${max}</span></div>` });
  const az = d.q("#az");
  d.q("#az-pick").onclick = () => pickFiles(d.close);
  az.ondragover = (e) => { e.preventDefault(); az.classList.add("over"); };
  az.ondragleave = () => az.classList.remove("over");
  az.ondrop = (e) => { e.preventDefault(); d.close(); uploadFiles(e.dataTransfer.files); };
  d.qa("[data-k]").forEach((b) => b.onclick = () => {
    const k = b.dataset.k; d.close();
    if (k === "web" || k === "yt") linkDialog(k);
    else if (k === "text") textDialog();
    else if (k === "biz") businessDialog();
    else { setPane("src"); setTimeout(() => $("disc-q")?.focus(), 50); }
  });
  if (focus === "link") { d.close(); linkDialog("yt"); }
}
/* Add your business (core/notebook/business.py): Business Builder records as sources */
async function businessDialog() {
  let st;
  try { st = await api("/api/business-context"); } catch (e) { return toast(e.message, true); }
  const list = (st.businesses || []).filter((b) => b.ready);
  if (!list.length) {
    const d = dialog({ title: "Add your business", icon: "briefcase", body: `<p style="color:var(--muted);font-size:13.5px;line-height:1.55">You don't have a business in Business Builder yet. Start one there, and its plan, marketing and numbers can come into any notebook.</p>`,
      foot: `<button class="btn btn-ghost" data-c>Close</button><a class="btn btn-primary" href="business.html">Open Business Builder</a>` });
    d.q("[data-c]").onclick = d.close;
    return;
  }
  if (list.length === 1) return businessPacks(list[0]);
  const d = dialog({ title: "Which business?", icon: "briefcase", wide: true, foot: false, body: `
    <p style="color:var(--muted);font-size:13.5px;margin:-2px 0 14px;line-height:1.55">Pick a business from Business Builder. Its records become sources you can question, map and turn into podcasts, videos and reports.</p>
    <div class="opts two">${list.map((b) => `<button class="opt biz-opt ${b.id === st.active ? "on" : ""}" data-b="${b.id}">${b.logo ? `<img src="${esc(b.logo)}" alt="">` : ""}<b>${esc(b.name)}</b><small>${esc(b.tagline || b.stage || "")}</small></button>`).join("")}</div>` });
  d.qa("[data-b]").forEach((x) => x.onclick = () => { d.close(); businessPacks(list.find((b) => b.id === x.dataset.b)); });
}
async function businessPacks(biz) {
  let packs;
  try { packs = (await api(`/api/notebook-business/${biz.id}/packs`)).packs; } catch (e) { return toast(e.message, true); }
  const on = new Set(packs.filter((p) => p.default && p.count).map((p) => p.key));
  const d = dialog({ title: `Add ${biz.name}`, icon: "briefcase", wide: true, body: `
    <p style="color:var(--muted);font-size:13.5px;margin:-2px 0 14px;line-height:1.55">Choose what to bring in. Each one becomes a source with the business's real records, and <b>Sync latest</b> refreshes it later.</p>
    <div class="opts two" id="bp">${packs.map((p) => `<button class="opt ${on.has(p.key) ? "on" : ""}" data-p="${p.key}"><b>${esc(p.title)}</b><small>${esc(p.description)}</small>
      <small class="bp-count">${p.count ? esc(p.detail || "Ready") : p.key === "revenue" ? "Nothing recorded yet. Add sales in Business Builder › Settings › Revenue" : "Nothing yet"}</small></button>`).join("")}</div>`,
    foot: `<span class="note" id="bp-n"></span><button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>Add sources</button>` });
  const count = () => { d.q("#bp-n").textContent = `${on.size} selected`; d.q("[data-ok]").disabled = !on.size; };
  d.qa("[data-p]").forEach((x) => x.onclick = () => { const k = x.dataset.p; on.has(k) ? on.delete(k) : on.add(k); x.classList.toggle("on", on.has(k)); count(); });
  count();
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = async () => {
    d.close();
    try {
      const r = await api(`/api/notebooks/${S.nb.id}/sources/business`, { body: { biz: biz.id, packs: [...on] } });
      toast(`Adding ${r.sources.length} source${r.sources.length === 1 ? "" : "s"} from ${biz.name}…`);
    } catch (e) { toast(e.message, true); }
  };
}
async function syncSources(list) {
  let n = 0;
  for (const s of list) {
    try { await api(`/api/notebooks/${S.nb.id}/sources/${s.id}/sync`, { body: {} }); n++; }
    catch (e) { toast(`${s.title}: ${e.message}`, true); }
  }
  if (n) toast(`Updating ${n} source${n === 1 ? "" : "s"} from Business Builder…`);
}
function pickFiles(after) {
  const f = $("file-in");
  f.accept = (S.meta?.accept || []).join(",");
  f.value = "";
  f.onchange = () => { after && after(); uploadFiles(f.files); };
  f.click();
}
async function uploadFiles(files) {
  const list = [...(files || [])];
  if (!list.length) return;
  for (const file of list) {
    try {
      await api(`/api/notebooks/${S.nb.id}/sources/upload?name=${encodeURIComponent(file.name)}`, { body: file, raw: true });
    } catch (e) { toast(`${file.name}: ${e.message}`, true); }
  }
  toast(list.length === 1 ? `Reading ${list[0].name}…` : `Reading ${list.length} files…`);
}
function linkDialog(kind) {
  const yt = kind === "yt";
  const d = dialog({ title: yt ? "YouTube URL" : "Website URLs", icon: yt ? "youtube" : "globe", color: yt ? "#ff0033" : "#0ea5c4",
    body: `<p style="color:var(--muted);font-size:13.5px;margin-bottom:12px;line-height:1.55">${yt ? "Paste a YouTube link. Only the captions are imported, so the video needs subtitles or auto-captions." : "Paste one or more web addresses (separate them with spaces or new lines). Only the visible text is imported; paywalled pages may not work."}</p>
      <textarea class="ta" id="lk" placeholder="${yt ? "https://www.youtube.com/watch?v=…" : "https://…"}" style="min-height:${yt ? 60 : 110}px"></textarea>`,
    foot: `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>Insert</button>` });
  const ta = d.q("#lk"); setTimeout(() => ta.focus(), 30);
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = async () => {
    const v = ta.value.trim(); if (!v) return;
    d.close();
    try { const r = await api(`/api/notebooks/${S.nb.id}/sources/url`, { body: { url: v } }); toast(`Adding ${r.sources.length} source${r.sources.length === 1 ? "" : "s"}…`); }
    catch (e) { toast(e.message, true); }
  };
}
function textDialog() {
  const d = dialog({ title: "Paste copied text", icon: "clipboard", wide: true,
    body: `<input class="inp" id="tx-t" placeholder="Title (optional)" style="margin-bottom:10px"><textarea class="ta" id="tx" placeholder="Paste text here" style="min-height:260px"></textarea>`,
    foot: `<span class="note" id="tx-n">0 words</span><button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>Insert</button>` });
  const ta = d.q("#tx"); setTimeout(() => ta.focus(), 30);
  ta.oninput = () => { d.q("#tx-n").textContent = `${(ta.value.trim().match(/\S+/g) || []).length.toLocaleString()} words`; };
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = async () => {
    if (!ta.value.trim()) return;
    d.close();
    try { await api(`/api/notebooks/${S.nb.id}/sources/text`, { body: { text: ta.value, title: d.q("#tx-t").value } }); } catch (e) { toast(e.message, true); }
  };
}

/* discover: fast / deep research */
async function startResearch() {
  const q = $("disc-q"); const v = q.value.trim(); if (!v) return;
  const query = S.discSrc === "youtube" ? `${v} site:youtube.com lecture` : v;
  try { S.nb.research = await api(`/api/notebooks/${S.nb.id}/research`, { body: { query, mode: S.discMode || "fast" } }); q.value = ""; q.style.height = ""; $("disc-go").disabled = true; renderResearch(); }
  catch (e) { toast(e.message, true); }
}
function renderResearch() {
  const w = $("research");
  if (!w) return;
  const r = S.nb.research;
  if (!r) { w.innerHTML = ""; return; }
  const deep = r.mode === "deep";
  let h = `<div class="research"><div class="research-head">${icon(deep ? "target" : "sparkle", "sm")}<b title="${esc(r.query)}">${esc(r.query)}</b><button class="icon-btn sm" id="r-x" title="Dismiss">${icon("x", "sm")}</button></div>`;
  if (r.status === "running") h += `<div class="research-live"><span class="spin" style="width:14px;height:14px;border-radius:50%;border:2px solid var(--line-2);border-top-color:var(--iris);animation:spin .8s linear infinite"></span><span class="shimmer-text">${esc(r.label || "Searching")}</span></div>`;
  else if (r.status === "error") h += `<div class="research-live" style="color:var(--danger)">${esc(r.error || "Research failed")}</div>`;
  else if (r.status === "done") {
    if (r.report) h += `<div class="r-report">${icon("report", "sm")}<span><b>Research report ready.</b> It will be added as a source with the pages you pick.</span></div>`;
    h += `<div class="research-list">` + r.results.map((x, k) => `<label class="r-item"><input type="checkbox" class="cb" data-r="${k}" checked>
      <img src="https://www.google.com/s2/favicons?domain=${encodeURIComponent(x.domain)}&sz=32" alt=""><span class="r-txt"><b>${esc(x.title)}</b><small><span class="dom">${esc(x.domain)}</span>${x.why ? " · " + esc(x.why) : ""}</small></span></label>`).join("") + `</div>
      <div class="r-foot"><span class="v-note" id="r-n"></span><span class="flex"></span><button class="btn btn-ghost" id="r-cancel">Dismiss</button><button class="btn btn-primary" id="r-import">${icon("plus", "sm")}Import</button></div>`;
  }
  w.innerHTML = h + "</div>";
  $("r-x").onclick = async () => { S.nb.research = null; renderResearch(); await api(`/api/notebooks/${S.nb.id}/research`, { method: "DELETE" }).catch(() => {}); };
  if (r.status === "done") {
    const count = () => { const n = w.querySelectorAll("[data-r]:checked").length; $("r-n").textContent = `${n} selected`; $("r-import").disabled = !n && !r.report; };
    w.querySelectorAll("[data-r]").forEach((c) => c.onchange = count); count();
    $("r-cancel").onclick = () => $("r-x").click();
    $("r-import").onclick = async () => {
      const urls = [...w.querySelectorAll("[data-r]:checked")].map((c) => r.results[+c.dataset.r].url);
      try { const res = await api(`/api/notebooks/${S.nb.id}/research/import`, { body: { urls, report: true } }); S.nb.research = null; renderResearch(); toast(`Importing ${res.sources.length} source${res.sources.length === 1 ? "" : "s"}…`); }
      catch (e) { toast(e.message, true); }
    };
  }
}

/* source viewer (opens wide in the Sources pane) */
async function openSource(sid, passage = null) {
  const nb = S.nb;
  setPane("src");
  $("panes").classList.remove("src-closed");
  try {
    const s = await api(`/api/notebooks/${nb.id}/sources/${sid}`);
    S.srcView = { ...s, passage };
  } catch (e) { return toast(e.message, true); }
  renderSrcPane();
}
function renderSourceViewer() {
  const s = S.srcView, p = $("p-src");
  p.classList.remove("closed");
  $("panes").classList.add("src-wide");
  const guideOpen = prefs.get("guideOpen", true);
  p.innerHTML = `<div class="pane-head"><button class="icon-btn sm" id="sv-back" title="Back to sources">${icon("back", "sm")}</button><h3><span class="crumb">Sources › </span>${esc(s.title)}</h3>
      <button class="icon-btn sm" id="sv-menu" title="More">${icon("more", "sm")}</button></div>
    <div class="pane-body"><div class="sv">
      ${s.video_id ? `<div class="yt"><iframe src="https://www.youtube-nocookie.com/embed/${esc(s.video_id)}" allow="encrypted-media; picture-in-picture" allowfullscreen></iframe></div>` : ""}
      <div class="guide-card ${guideOpen ? "" : "closed"}" id="gc"><h4>${icon("sparkle", "sm")}Source guide${icon("chevDown", "sm chev")}</h4><div class="gc-body">
        ${s.summary ? `<div class="cw-md">${md(s.summary)}</div>` : `<div class="guide-skel"><i></i><i></i><i></i></div>`}
        ${(s.topics || []).length ? `<div class="topics">${s.topics.map((t) => `<button class="topic">${esc(t)}</button>`).join("")}</div>` : ""}</div></div>
      <div class="sv-meta"><span>${esc((s.kind || "").replace(/^\w/, (c) => c.toUpperCase()))}</span>${s.words ? `<span>${s.words.toLocaleString()} words</span>` : ""}<span>Added ${ago(s.added)}</span>${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">Open original ↗</a>` : ""}${s.file ? `<a href="${API + esc(s.file)}" target="_blank" rel="noopener">Open file ↗</a>` : ""}</div>
      <div class="sv-text" id="sv-text"></div></div></div>`;
  $("sv-back").onclick = () => { S.srcView = null; renderSrcPane(); };
  $("sv-menu").onclick = (e) => srcMenu(e.currentTarget, S.nb.sources.find((x) => x.id === s.id) || s);
  $("gc").querySelector("h4").onclick = () => { const c = $("gc").classList.toggle("closed"); prefs.set("guideOpen", !c); };
  p.querySelectorAll(".topic").forEach((b) => b.onclick = () => ask(`Discuss what the sources say about “${b.textContent}”.`));
  const box = $("sv-text");
  const text = s.text || "";
  const pass = s.passage;
  if (pass && pass.text) {
    const body = pass.text.replace(/^.*? … /s, "").trim();
    const probe = body.slice(0, 120);
    let at = probe ? text.indexOf(probe) : -1;
    if (at < 0 && probe.length > 40) at = text.indexOf(probe.slice(0, 40));
    if (at >= 0) {
      const len = Math.min(body.length, text.length - at);
      box.innerHTML = esc(text.slice(0, at)) + `<span class="pass hl" id="hl">${esc(text.slice(at, at + len))}</span>` + esc(text.slice(at + len));
      requestAnimationFrame(() => setTimeout(() => $("hl")?.scrollIntoView({ block: "center", behavior: "smooth" }), 60));
      return;
    }
  }
  box.textContent = text;
}

/* notes */
async function newNote(body = "", title = "") {
  try {
    const n = await api(`/api/notebooks/${S.nb.id}/notes`, { body: { title: title || "New note", body } });
    if (!S.nb.notes.some((x) => x.id === n.id)) S.nb.notes.unshift(n);
    renderSources();
    openNote(n.id, !body);
  } catch (e) { toast(e.message, true); }
}
function openNote(id, edit) { window.showNoteEditor && showNoteEditor(id, edit); }

/* ═══ CHAT PANE ═══ */
function renderChatPane() {
  const p = $("p-chat");
  p.innerHTML = `<div class="pane-head"><h3>Chat</h3><button class="icon-btn sm" id="chat-cfg-top" title="Configure chat">${icon("sliders", "sm")}</button>
      <button class="icon-btn sm" id="chat-more" title="More">${icon("more", "sm")}</button></div>
    <div class="chat-scroll" id="chat-scroll"><div class="chat-inner" id="chat-inner"></div></div>
    <div class="chat-foot"><div class="chat-foot-in">
      <div class="composer" id="composer"><textarea id="chat-in" rows="1"></textarea><span class="src-count" id="src-count"></span>
        <button class="send-btn" id="send" title="Send">${icon("up")}</button></div>
      <div class="composer-hint">Canto Notebook can be wrong, so double-check its answers against the sources.</div></div></div>`;
  $("chat-cfg-top").onclick = chatSettings;
  $("chat-more").onclick = (e) => menu(e.currentTarget, [
    { icon: "sliders", label: "Configure chat", run: chatSettings },
    { icon: "refresh", label: "Clear chat history", run: () => $("n-more").click() },
  ]);
  const ta = $("chat-in");
  const fit = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 200) + "px"; renderComposerState(); };
  ta.oninput = fit;
  ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!S.turn) sendChat(); } };
  $("send").onclick = () => S.turn ? api(`/api/notebooks/${S.nb.id}/chat/stop`, { body: {} }).catch(() => {}) : sendChat();
  $("chat-scroll").addEventListener("click", onChatClick);
  $("chat-scroll").addEventListener("mouseover", onCiteHover);
  renderChat(true);
  renderComposerState();
}
function renderComposerState() {
  const ta = $("chat-in"), send = $("send");
  if (!ta || !S.nb) return;
  const n = selected().length, total = ready().length;
  const busy = !!S.turn;
  ta.placeholder = total ? "Start typing…" : (S.nb.sources.some((s) => s.status === "processing") ? "Reading your sources…" : "Upload a source to get started, or ask anything");
  $("src-count").textContent = total ? `${n} source${n === 1 ? "" : "s"}` : "0 sources";
  send.classList.toggle("stop", busy);
  send.innerHTML = busy ? icon("stop") : icon("up");
  send.title = busy ? "Stop" : "Send";
  send.disabled = !busy && !ta.value.trim();
}
async function sendChat(text) {
  const ta = $("chat-in");
  const v = (text ?? ta.value).trim();
  if (!v || S.turn) return;
  if (text === undefined) { ta.value = ""; ta.style.height = "auto"; }
  setPane("chat");
  try {
    S.turn = { id: "local", started: Date.now() / 1000, steps: [], draft: "" };
    const um = await api(`/api/notebooks/${S.nb.id}/chat`, { body: { text: v } });
    if (!S.nb.messages.some((m) => m.id === um.id)) S.nb.messages.push(um);
    renderChat(true);
  } catch (e) { S.turn = null; toast(e.message, true); if (text === undefined) ta.value = v; }
  renderComposerState();
}
const ask = (q) => sendChat(q);

function renderChat(scroll) {
  const box = $("chat-inner");
  if (!box || !S.nb) return;
  const nb = S.nb;
  let h = "";
  const hasSrc = ready().length > 0;
  if (!hasSrc && !nb.messages.length) {
    h = `<div class="welcome"><h1>Let's start your notebook…</h1>
      <p>This is your blank canvas to understand, create, or make progress on something new. Add your own sources — or tell me what you want to learn and I'll help you find some.</p>
      <h5>What would you like this notebook to help you do?</h5>
      <div class="chips">
        <button class="chip" data-start="learn">${icon("bulb")}Learn about a new topic</button>
        <button class="chip" data-start="create">${icon("wand")}Create something new</button>
        <button class="chip" data-start="project">${icon("target")}Make progress on a project</button>
        <button class="chip" data-start="exam">${icon("flashcards")}Study for an exam</button></div></div>`;
  } else if (hasSrc || nb.guide) {
    const g = nb.guide;
    h += `<div class="guide"><div class="g-emoji">${esc(nb.emoji)}</div><h1>${esc(nb.title)}</h1><div class="g-meta">${ready().length} source${ready().length === 1 ? "" : "s"}</div>`;
    if (g && g.summary) {
      h += `<div class="md">${md(g.summary)}</div><div class="guide-tools"><button class="btn btn-ghost" id="g-save">${icon("pin", "sm")}Save to note</button><button class="icon-btn" id="g-copy" title="Copy">${icon("copy", "sm")}</button></div>`;
      if (!nb.messages.length && (g.questions || []).length) h += `<div class="g-qs chips">${g.questions.map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>`;
    } else h += `<div class="guide-skel"><i></i><i></i><i></i></div>`;
    h += `</div>`;
    if (nb.messages.length) h += `<div class="thread-sep">Today</div>`;
  }
  for (const m of nb.messages) h += messageHtml(m);
  box.innerHTML = h;
  box.querySelectorAll("[data-start]").forEach((b) => b.onclick = () => starterAction(b.dataset.start));
  box.querySelectorAll("[data-q]").forEach((b) => b.onclick = () => ask(b.dataset.q));
  const gs = $("g-save"); if (gs) gs.onclick = () => newNote(nb.guide.summary, `Overview: ${nb.title}`);
  const gc = $("g-copy"); if (gc) gc.onclick = (e) => copy(nb.guide.summary, e.currentTarget);
  renderTurn();
  if (scroll) scrollChat(true);
}
function starterAction(k) {
  const t = $("chat-in");
  if (k === "learn") { setPane("src"); S.discMode = "deep"; renderDiscoverMode(); $("disc-q")?.focus(); toast("Type a topic in “Search the web for new sources”"); }
  else if (k === "exam") addSourcesDialog();
  else { t.value = k === "create" ? "Help me create " : "I'm working on a project about "; t.focus(); renderComposerState(); }
}
function citeHtml(html, msgId) {
  // a run of markers plus the punctuation after it stays on one line
  return html.replace(/((?:\s*\[\d{1,3}\])+)([.,;:!?)]*)/g, (_, run, punct) =>
    `<span class="cite-run">${run.trim().replace(/\[(\d{1,3})\]/g, (__, n) => `<button class="cite" data-cite="${n}" data-m="${msgId}">${n}</button>`)}${punct}</span>`);
}
function messageHtml(m) {
  if (m.role === "user") return `<div class="msg user" data-mid="${m.id}"><div class="bubble">${esc(m.content)}</div></div>`;
  S.cites.set(m.id, m.citations || []);
  const act = m.activity && (m.activity.steps || []).length ? activityHtml(m.activity, false, m.id) : "";
  let body = m.content ? `<div class="md">${citeHtml(md(m.content), m.id)}</div>` : "";
  if (m.error) body += `<div class="msg-err">${icon("x", "sm")}<span>${esc(m.error)}</span><button class="btn btn-secondary" data-retry="${m.id}">Try again</button></div>`;
  if (m.stopped) body += `<div class="stopped-tag">Stopped</div>`;
  const fu = (m.followups || []).length ? `<div class="followups">${m.followups.map((q) => `<button class="chip" data-q="${esc(q)}">${icon("arrowRight", "sm")}${esc(q)}</button>`).join("")}</div>` : "";
  const tools = m.content ? `<div class="msg-tools"><button class="btn btn-ghost" data-savenote="${m.id}">${icon("pin", "sm")}Save to note</button>
      <button class="icon-btn" data-copy="${m.id}" title="Copy">${icon("copy", "sm")}</button>
      <button class="icon-btn ${m._fb === 1 ? "on" : ""}" data-fb="1" data-fbm="${m.id}" title="Good response">${icon("thumbUp", "sm")}</button>
      <button class="icon-btn ${m._fb === -1 ? "on" : ""}" data-fb="-1" data-fbm="${m.id}" title="Bad response">${icon("thumbDown", "sm")}</button></div>` : "";
  return `<div class="msg assistant" data-mid="${m.id}"><div class="msg-av"><img src="notebook-mark.svg" alt=""></div><div class="content">
    <div class="msg-name">Canto Notebook <time>${timeOf(m.ts)}</time></div>${act}${body}${tools}${fu}</div></div>`;
}
function stepHtml(st, live) {
  const running = live && st.status === "running";
  return `<div class="step ${running ? "running" : "done"}"><div class="step-ico">${icon(st.icon === "book" ? "book" : st.icon === "search" ? "search" : "sparkle")}</div>
    <div class="step-body"><div class="step-label${running ? " shimmer-text" : ""}">${esc(st.label)}</div>${st.detail ? `<div class="step-detail">${esc(st.detail)}</div>` : ""}</div></div>`;
}
function activityHtml(a, live, id = "") {
  const steps = a.steps || [];
  if (!live) return `<div class="act done" data-act="${id}"><button class="act-sum">Worked for ${fmtDur(a.duration)}${icon("chevRight", "sm chev")}</button><div class="act-steps">${steps.map((s) => stepHtml(s, false)).join("")}</div></div>`;
  const busy = steps.some((s) => s.status === "running");
  return `<div class="act"><div class="act-steps">${steps.map((s) => stepHtml(s, true)).join("")}</div>${!busy && !a.draft ? `<div class="act-thinking"><span class="shimmer-text">Thinking</span></div>` : ""}</div>`;
}
function renderTurn() {
  const box = $("chat-inner");
  if (!box) return;
  let el = $("pending-msg");
  if (!S.turn) { if (el) el.remove(); return; }
  if (!el) {
    el = document.createElement("div");
    el.className = "msg assistant"; el.id = "pending-msg";
    el.innerHTML = `<div class="msg-av"><img src="notebook-mark.svg" alt=""></div><div class="content"><div class="msg-name">Canto Notebook <time>${timeOf(S.turn.started || Date.now() / 1000)}</time></div><div id="pend-act"></div><div class="md caret" id="pend-draft"></div></div>`;
    box.appendChild(el);
  }
  $("pend-act").innerHTML = activityHtml(S.turn, true);
  renderDraft();
  scrollChat();
}
function renderDraft() {
  const d = $("pend-draft");
  if (!d || !S.turn) return;
  d.innerHTML = S.turn.draft ? md(S.turn.draft) : "";
  d.classList.toggle("hidden", !S.turn.draft);
  if (S.turn.draft) { const th = document.querySelector("#pend-act .act-thinking"); if (th) th.remove(); }
  scrollChat();
}
function scrollChat(force) {
  const sc = $("chat-scroll");
  if (!sc) return;
  const near = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 160;
  if (force || near) sc.scrollTop = sc.scrollHeight;
}
function onChatClick(e) {
  const t = e.target.closest("button");
  if (!t) return;
  const nb = S.nb;
  if (t.classList.contains("act-sum")) { t.parentElement.classList.toggle("open"); return; }
  if (t.dataset.cite) {
    const c = (S.cites.get(t.dataset.m) || []).find((x) => String(x.n) === t.dataset.cite);
    if (c) { closeMenus(); openSource(c.sid, c); }
    return;
  }
  if (t.dataset.q) return ask(t.dataset.q);
  if (t.dataset.copy) { const m = nb.messages.find((x) => x.id === t.dataset.copy); return copy(m.content.replace(/\[\d+\]/g, ""), t); }
  if (t.dataset.savenote) {
    const m = nb.messages.find((x) => x.id === t.dataset.savenote);
    const q = nb.messages[nb.messages.indexOf(m) - 1];
    api(`/api/notebooks/${nb.id}/notes`, { body: { title: (q && q.content || "Saved response").slice(0, 80), body: m.content, kind: "saved", citations: m.citations, from_message: m.id } })
      .then((n) => { if (!nb.notes.some((x) => x.id === n.id)) nb.notes.unshift(n); renderSources(); toast("Saved to notes"); }).catch((er) => toast(er.message, true));
    return;
  }
  if (t.dataset.fbm) { const m = nb.messages.find((x) => x.id === t.dataset.fbm); m._fb = m._fb === +t.dataset.fb ? 0 : +t.dataset.fb; renderChat(); if (m._fb) toast("Thanks for the feedback"); return; }
  if (t.dataset.retry) {
    const i = nb.messages.findIndex((x) => x.id === t.dataset.retry);
    const q = nb.messages.slice(0, i).reverse().find((x) => x.role === "user");
    if (q) ask(q.content);
  }
}
let citeTimer = null;
function onCiteHover(e) {
  const b = e.target.closest(".cite");
  if (!b) return;
  clearTimeout(citeTimer);
  citeTimer = setTimeout(() => showCitePop(b), 180);
  b.addEventListener("mouseleave", () => { clearTimeout(citeTimer); setTimeout(() => { const p = document.querySelector(".cite-pop"); if (p && !p.matches(":hover")) p.remove(); b.classList.remove("on"); }, 160); }, { once: true });
}
function showCitePop(b) {
  const c = (S.cites.get(b.dataset.m) || []).find((x) => String(x.n) === b.dataset.cite);
  if (!c) return;
  document.querySelectorAll(".cite-pop").forEach((x) => x.remove());
  const s = S.nb.sources.find((x) => x.id === c.sid) || { kind: "text", title: c.title };
  const p = document.createElement("div");
  p.className = "cite-pop";
  p.innerHTML = `<div class="cp-head"><span class="src-ico k-${esc(s.kind)}">${icon(KIND_ICON[s.kind] || "file", "sm")}</span><b>${esc(c.title)}</b></div><div class="cp-text">${esc(c.text.replace(/^.*? … /s, ""))}</div><div class="cp-foot">Click the number to open this passage</div>`;
  document.body.appendChild(p);
  b.classList.add("on");
  const r = b.getBoundingClientRect();
  let x = Math.min(innerWidth - p.offsetWidth - 12, Math.max(12, r.left - 40)), y = r.bottom + 8;
  if (y + p.offsetHeight > innerHeight - 12) y = r.top - p.offsetHeight - 8;
  p.style.left = x + "px"; p.style.top = y + "px";
  p.onmouseleave = () => { p.remove(); b.classList.remove("on"); };
}
function chatSettings() {
  const c = S.nb.chat_cfg || { style: "default", length: "default", custom: "" };
  const st = { ...c };
  const d = dialog({ title: "Configure chat", icon: "sliders", body: `
    <p style="color:var(--muted);font-size:13.5px;line-height:1.55;margin-bottom:6px">Notebooks can be customised to help you study, research, or think in a different way.</p>
    <div class="field"><span class="lab">Conversational style</span><div class="opts" id="cs-style">
      <button class="opt" data-v="default"><b>Default</b><small>Best for general research and brainstorming</small></button>
      <button class="opt" data-v="guide"><b>Learning guide</b><small>Explains step by step and checks your understanding</small></button>
      <button class="opt" data-v="analyst"><b>Analyst</b><small>Structured, compares sources, notes gaps</small></button>
      <button class="opt" data-v="custom"><b>Custom</b><small>Write your own instructions</small></button></div></div>
    <div class="field" id="cs-custom-f"><label for="cs-custom">Custom instructions</label><textarea class="ta" id="cs-custom" placeholder="e.g. Act as my biology tutor. Answer at A-level standard and quiz me after each answer.">${esc(st.custom || "")}</textarea></div>
    <div class="field"><span class="lab">Response length</span><div class="pills" id="cs-len"><button data-v="default">Default</button><button data-v="longer">Longer</button><button data-v="shorter">Shorter</button></div></div>`,
    foot: `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>Save</button>` });
  const paint = () => {
    d.qa("#cs-style .opt").forEach((b) => b.classList.toggle("on", b.dataset.v === st.style));
    d.qa("#cs-len button").forEach((b) => b.classList.toggle("on", b.dataset.v === st.length));
    d.q("#cs-custom-f").classList.toggle("hidden", st.style !== "custom");
  };
  d.qa("#cs-style .opt").forEach((b) => b.onclick = () => { st.style = b.dataset.v; paint(); });
  d.qa("#cs-len button").forEach((b) => b.onclick = () => { st.length = b.dataset.v; paint(); });
  paint();
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = async () => {
    st.custom = d.q("#cs-custom").value;
    S.nb.chat_cfg = st; d.close();
    try { await api(`/api/notebooks/${S.nb.id}`, { method: "PATCH", body: { chat_cfg: st } }); toast("Chat settings saved"); } catch (e) { toast(e.message, true); }
  };
}

/* ═══ boot ═══ */
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenus(); });
buildHome();
connect();
route();
