/* ═══════════════════════════════════════════════════════════════════════
   CantoWork desktop app — logic
   Sidebar + router, saved chats (/api/chats), the live agent socket
   (/ws/chat), embedded tools, settings and system telemetry.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";

const PORT = location.protocol.startsWith("http") && location.port ? location.port : "5000";
const API = `${location.protocol.startsWith("http") ? location.protocol : "http:"}//${location.hostname || "127.0.0.1"}:${PORT}`;
const WS = `ws://${location.hostname || "127.0.0.1"}:${PORT}/ws/chat?client=app`;
const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/* ── preferences (per-viewer conveniences) ── */
const prefs = {
  get(k, d) { try { const v = localStorage.getItem("cw:" + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("cw:" + k, JSON.stringify(v)); } catch { /* storage blocked */ } },
};

/* ═══ ICONS (lucide-style strokes) ═══════════════════════════════════════ */
const ICONS = {
  book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h4v-6h4v6h4a1 1 0 0 0 1-1V9.5"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  sidebar: '<rect x="3" y="3" width="18" height="18" rx="2.5"/><path d="M9 3v18"/>',
  code: '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>',
  briefcase: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  film: '<rect x="2" y="2" width="20" height="20" rx="2.5"/><path d="M7 2v20M17 2v20M2 12h20M2 7h5M2 17h5M17 17h5M17 7h5"/>',
  box: '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>',
  map: '<path d="M14.1 6.3 9.9 3.7a2 2 0 0 0-1.8-.1L3.6 5.6A1 1 0 0 0 3 6.5v13.1a1 1 0 0 0 1.4.9l4.2-1.9a2 2 0 0 1 1.8.1l4.2 2.6a2 2 0 0 0 1.8.1l4.5-2a1 1 0 0 0 .6-.9V5.4a1 1 0 0 0-1.4-.9l-4.2 1.9a2 2 0 0 1-1.8-.1zM9 3.6v15M15 5.4v15"/>',
  camera: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3z"/><circle cx="12" cy="13" r="3"/>',
  scan: '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M7 12h10"/>',
  portal: '<circle cx="12" cy="12" r="9" stroke-dasharray="2.6 2.6"/><circle cx="12" cy="12" r="4.5"/>',
  face: '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M8.5 14.5s1.3 1.5 3.5 1.5 3.5-1.5 3.5-1.5M9 9h.01M15 9h.01"/>',
  plug: '<path d="M12 22v-5M9 8V2M15 8V2M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
  swap: '<path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/>',
  shield: '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
  puzzle: '<path d="M19.44 7.85c-.49.49-1.27.32-1.86-.05a2.5 2.5 0 1 0 0 4.4c.59-.37 1.37-.54 1.86-.05L21 13.7a1 1 0 0 1 0 1.41l-2.04 2.04c-.49.49-.32 1.27.05 1.86a2.5 2.5 0 1 1-4.4 0c.37-.59.54-1.37.05-1.86L12.7 15.2a1 1 0 0 0-1.41 0L9.25 17.24c-.49.49-1.27.32-1.86-.05a2.5 2.5 0 1 0 0 4.4"/><path d="M4.56 16.15c.49-.49 1.27-.32 1.86.05a2.5 2.5 0 1 0 0-4.4c-.59.37-1.37.54-1.86.05L3 10.3a1 1 0 0 1 0-1.41l2.04-2.04c.49-.49.32-1.27-.05-1.86a2.5 2.5 0 1 1 4.4 0c-.37.59-.54 1.37-.05 1.86l1.96 1.96a1 1 0 0 0 1.41 0l2.04-2.04c.49-.49 1.27-.32 1.86.05a2.5 2.5 0 1 0 0-4.4"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  zap: '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
  chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4"/>',
  micOff: '<path d="M2 2l20 20M18.9 13.4A7 7 0 0 0 19 11v-1M5 10v1a7 7 0 0 0 11.3 5.5M15 9.3V5a3 3 0 0 0-5.7-1.3M9 9v2a3 3 0 0 0 5.1 2.1M12 18v4"/>',
  up: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
  more: '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>',
  pin: '<path d="M12 17v5M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
  trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  copy: '<rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  bulb: '<path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/>',
  chevDown: '<path d="m6 9 6 6 6-6"/>',
  chevRight: '<path d="m9 18 6-6-6-6"/>',
  arrowRight: '<path d="M5 12h14M13 5l7 7-7 7"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  cursor: '<path d="m4 4 7.07 17 2.51-7.39L21 11.07z"/>',
  palette: '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.84-.44-1.13-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.56-2.5 5.56-5.55C21.97 6.01 17.46 2 12 2z"/>',
  wand: '<path d="m15 4 5 5L9 20H4v-5z"/><path d="m13 6 5 5"/><path d="M19 2v3M17.5 3.5h3M5 3v2M4 4h2"/>',
  sparkle: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/>',
  monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  key: '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6M15.5 7.5l3 3L22 7l-3-3"/>',
  layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
  volume: '<path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  mail: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 7-10 6L2 7"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  video: '<path d="m22 8-6 4 6 4V8z"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
  terminal: '<path d="m4 17 6-6-6-6M12 19h8"/>',
  app: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M3 9h18"/>',
  memory: '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/><path d="M12 5v13"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  wave: '<path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4"/>',
  paperclip: '<path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/>',
  quote: '<path d="M3 21c3 0 7-1 7-8V5c0-1.25-.76-2.02-2-2H4c-1.25 0-2 .75-2 1.97V11c0 1.25.75 2 2 2 1 0 1 0 1 1v1c0 1-1 2-2 2s-1 .01-1 1.03V20c0 1 0 1 1 1z"/><path d="M15 21c3 0 7-1 7-8V5c0-1.25-.76-2.02-2-2h-4c-1.25 0-2 .75-2 1.97V11c0 1.25.75 2 2 2h.75c0 2.25.25 4-2.75 4v3c0 1 0 1 1 1z"/>',
  reply: '<path d="m9 17-5-5 5-5"/><path d="M20 18v-2a4 4 0 0 0-4-4H4"/>',
  sidechat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h7"/><path d="M16 3h5v5M14 10l7-7"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
  inbox: '<path d="M12 3v11"/><path d="m7.5 9.5 4.5 4.5 4.5-4.5"/><path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
  paw: '<circle cx="11" cy="4" r="2"/><circle cx="18" cy="8" r="2"/><circle cx="20" cy="16" r="2"/><path d="M9 10a5 5 0 0 1 5 5v3.5a3.5 3.5 0 0 1-6.84 1.045Q6.52 17.48 4.46 16.84A3.5 3.5 0 0 1 5.5 10Z"/>',
};
function icon(name, cls = "") {
  return `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`;
}
function hydrateIcons(root = document) {
  root.querySelectorAll("[data-icon]").forEach((n) => {
    n.innerHTML = icon(n.dataset.icon, n.classList.contains("sm") ? "sm" : "");
    n.removeAttribute("data-icon");
  });
  root.querySelectorAll("[data-icon-pre]").forEach((n) => {
    n.insertAdjacentHTML("afterbegin", icon(n.dataset.iconPre));
    n.removeAttribute("data-icon-pre");
  });
}

/* ── companions ── */
function mascot(kind, pose = "idle", cls = "") {
  const d = document.createElement("div");
  d.className = "mascot " + cls;
  d.dataset.mascot = kind;
  d.dataset.pose = pose;
  if (window.CantoCrew) window.CantoCrew.render(d);
  return d;
}

/* ═══ MODULES (the existing tool pages, embedded) ════════════════════════ */
const MODULES = {
  agents:      { title: "Agents", desc: "Your AI teammates — they work together 24/7", icon: "users", group: "workspace", c: "#7a5cff" },
  automations: { title: "Automations", desc: "Tasks CantoWork runs on a schedule", icon: "zap", group: "workspace", c: "#6b5cff" },
  reminders:   { title: "Reminders", desc: "Timed nudges and alerts", icon: "bell", group: "workspace", c: "#f5a524" },
  plugins:     { title: "Plugins", desc: "Connect Gmail, GitHub, Notion & 500+ apps", icon: "puzzle", group: "workspace", c: "#6b5cff" },
  connectors:  { title: "Connectors", desc: "Chat from WhatsApp, Discord & Telegram", icon: "plug", group: "workspace", c: "#22b8d6" },
  tools:       { title: "Custom tools", desc: "Tools CantoWork built for you in Creator mode", icon: "wand", group: "workspace", c: "#ff7a45" },
  skills:      { title: "Skills", desc: "Playbooks CantoWork follows — save, share and install them", icon: "layers", group: "workspace", c: "#6b5cff" },
  notebook:    { title: "Canto Notebook", desc: "Study from your sources — chat, audio overviews, flashcards, exams", icon: "book", mark: "notebook-mark.svg", group: "studio", c: "#14b8a6" },
  meetings:    { title: "Canto Meetings", desc: "Listens to your calls — live transcript, notes, and answers across meetings", icon: "mic", mark: "meetings-mark.svg", group: "studio", c: "#fb7185" },
  design:      { title: "Canto Design", desc: "Ads, posts, websites and videos — made by a design agent", icon: "palette", group: "studio", c: "#c25cff" },
};
// separate products, reached from the switcher at the top of the sidebar
const PRODUCTS = {
  work:   { title: "CantoWork", desc: "Your AI coworker", mark: "logo.svg" },
  code:   { title: "CantoCode", desc: "Build, debug and ship with a coding agent", mark: "cantocode-mark.svg", icon: "code", c: "#0ea5e9" },
  business: { title: "Business Builder", desc: "Canto, your AI employee, builds and runs your business", icon: "briefcase", c: "#f5a524" },
};
// pages CantoWork can open that live outside the sidebar
const EXTRA_PAGES = {
  providers:   { title: "Providers", desc: "AI providers & keys", icon: "key", c: "#6b5cff" },
};
const pageInfo = (p) => MODULES[p] || EXTRA_PAGES[p];

/* ═══ STATE ══════════════════════════════════════════════════════════════ */
const S = {
  view: "home",
  chats: [],
  chatId: null,
  chat: null,                 // loaded chat {id,title,messages}
  pending: new Map(),         // chatId -> live turn {id, started, steps:[], draft}
  sendingIds: new Set(),      // sent, not yet confirmed by the core
  endedTurns: new Set(),      // turn ids that finished or were stopped: late events from them are ignored
  unread: new Set(),
  models: [], modelMeta: {}, activeModel: null,
  voice: { enabled: false, muted: true },
  user: null, version: "",
  online: false,
  module: null,
  frames: new Map(),          // page -> iframe
  stats: { cpu: [], mem: [], disk: [] },
};
const composers = [];

/* ═══ API helpers ════════════════════════════════════════════════════════ */
async function api(path, opts = {}) {
  const r = await fetch(API + path, {
    ...opts,
    headers: opts.body ? { "Content-Type": "application/json" } : undefined,
    signal: opts.signal || AbortSignal.timeout(opts.timeout || 8000),
  });
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json();
}

/* ═══ ROUTER ═════════════════════════════════════════════════════════════ */
function go(hash) { if (location.hash !== hash) location.hash = hash; else route(); }
function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  const [kind, arg] = parts;
  closeMenus();
  if (window.innerWidth <= 980) $("app").classList.remove("sb-open");
  if (kind === "chat" && arg) return showChat(arg);
  if (kind === "m" && arg === "history") return go("#/settings/history");      // Run history lives in Settings
  if (kind === "m" && pageInfo(arg)) return showModule(arg, parts.slice(2).join("/"));
  if (kind === "settings") return showSettings(arg || "general");
  if (kind === "import") {             // app.html#/import[/codex|claude_code|chatgpt|memory] — e.g. from CantoCode
    history.replaceState(null, "", location.pathname + "#/");
    showHome();
    return setTimeout(() => window.ChatImport?.open(arg || ""), 50);
  }
  showHome();
}
function setView(v) {
  S.view = v;
  document.querySelectorAll(".view").forEach((n) => n.classList.toggle("on", n.id === "view-" + v));
  document.querySelectorAll("[data-nav]").forEach((n) => n.classList.toggle("on", n.dataset.nav === v));
  $("topbar").classList.toggle("lined", v === "chat" || v === "settings");
  if (v !== "chat") { S.chatId = null; S.chat = null; }
  if (v !== "module") releaseLiveFrames(null);
  renderChatList();
  renderNavState();
  pollStatsIfVisible();
}

/* ═══ SIDEBAR ════════════════════════════════════════════════════════════ */
function openProduct(id) {
  if (id === "code") { location.href = "cantocode.html"; return; }   // CantoCode is its own page
  if (id === "business") { location.href = "business.html"; return; }   // Business Builder is its own page
  go("#/");
}
function buildNav() {
  for (const [id, p] of Object.entries(PRODUCTS)) {
    const b = document.createElement("button");
    b.className = "product";
    b.dataset.product = id;
    b.setAttribute("role", "tab");
    b.setAttribute("aria-label", p.title);
    b.title = `${p.title} — ${p.desc}`;
    b.innerHTML = (p.mark ? `<img src="${p.mark}" alt="">` : `<span class="glyph" style="--c:${p.c}">${icon(p.icon, "sm")}</span>`) + `<span class="name">${esc(p.title)}</span>`;
    b.onclick = () => openProduct(id);
    $("products").appendChild(b);
  }
  for (const [id, m] of Object.entries(MODULES)) {
    const b = document.createElement("button");
    b.className = "nav-item";
    b.dataset.module = id;
    b.innerHTML = `${icon(m.icon)}<span>${esc(m.title)}</span>`;
    b.title = m.desc;
    b.onclick = () => openModule(id);
    $("nav-" + m.group).appendChild(b);
  }
  // collapsible groups, remembered
  const closed = prefs.get("closedGroups", []);
  document.querySelectorAll(".sb-group").forEach((g) => {
    if (closed.includes(g.dataset.group)) g.classList.add("closed");
    g.querySelector(".sb-label").onclick = () => {
      g.classList.toggle("closed");
      prefs.set("closedGroups", [...document.querySelectorAll(".sb-group.closed")].map((x) => x.dataset.group));
    };
  });
}
function renderNavState() {
  const product = "work";
  document.querySelectorAll("[data-product]").forEach((n) => {
    n.classList.toggle("on", n.dataset.product === product);
    n.setAttribute("aria-selected", n.dataset.product === product);
  });
  document.querySelectorAll("[data-module]").forEach((n) => {
    n.classList.toggle("on", S.view === "module" && S.module === n.dataset.module);
    const live = S.frames.has(n.dataset.module) && !MODULES[n.dataset.module]?.live;
    let dot = n.querySelector(".live-dot");
    if (live && !dot) n.insertAdjacentHTML("beforeend", '<span class="live-dot" title="Open in background"></span>');
    if (!live && dot) dot.remove();
  });
}

function bucket(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = (day(now) - day(d)) / 86400000;
  if (diff < 1) return "Today";
  if (diff < 2) return "Yesterday";
  if (diff < 7) return "Previous 7 days";
  if (diff < 30) return "Previous 30 days";
  return "Older";
}
function renderChatList() {
  const list = $("chat-list");
  list.innerHTML = "";
  if (!S.chats.length) {
    const b = spaceBiz();
    list.innerHTML = `<div class="sb-empty">${b ? `Chats about ${esc(b.name)} will show up here.` : "Your conversations will show up here."}</div>`;
    return;
  }
  // Chats that came in through a connector (WhatsApp, Slack, Discord, Telegram)
  // are filed under "Connectors › <name>", after pinned chats.
  const conn = (c) => !c.pinned && c.source && c.source.connector;
  const groups = {};
  for (const c of S.chats) if (conn(c)) (groups[c.source.name || c.source.connector] ||= []).push(c);
  const ordered = [
    ...S.chats.filter((c) => c.pinned),
    ...Object.keys(groups).sort().flatMap((k) => groups[k]),
    ...S.chats.filter((c) => !c.pinned && !conn(c)),
  ];
  let last = null;
  for (const c of ordered) {
    const b = c.pinned ? "Pinned" : conn(c) ? `Connectors › ${c.source.name || c.source.connector}` : bucket(c.updated);
    if (b !== last) {
      const logo = conn(c) ? `<img class="sb-conn-logo" src="logos/${esc(c.source.connector)}.svg" alt="">` : "";
      list.insertAdjacentHTML("beforeend", `<div class="sb-bucket${logo ? " conn" : ""}">${logo}${esc(b)}</div>`);
      last = b;
    }
    const row = document.createElement("div");
    row.className = "chat-item";
    if (c.id === S.chatId) row.classList.add("on");
    if (S.pending.has(c.id)) row.classList.add("busy");
    row.dataset.chat = c.id;
    row.title = (c.imported ? `Imported from ${c.imported.name || "another app"} · ` : "") + (c.preview || c.title);
    row.innerHTML = `${c.pinned ? `<span class="pin">${icon("pin", "sm")}</span>` : ""}<span class="t">${esc(c.title)}</span>
      ${S.unread.has(c.id) ? '<span class="unread"></span>' : ""}
      <button class="icon-btn del" title="Delete chat" aria-label="Delete chat">${icon("trash", "sm")}</button>
      <button class="icon-btn more" title="Options">${icon("more", "sm")}</button>`;
    row.onclick = (e) => { if (!e.target.closest(".more, .del") && !e.target.closest("input")) go("#/chat/" + c.id); };
    row.querySelector(".del").onclick = (e) => { e.stopPropagation(); confirmDelete(c); };
    row.querySelector(".more").onclick = (e) => { e.stopPropagation(); chatMenu(c, e.currentTarget, row); };
    list.appendChild(row);
  }
}
async function refreshChats() {
  try {
    const r = await api("/api/chats");
    // a chat nobody has written in yet isn't history
    S.allChats = (r.chats || []).filter((c) => c.count > 0 || c.id === S.chatId || S.pending.has(c.id));
    S.chats = S.allChats.filter(inSpace);
  } catch { /* offline — keep what we have */ }
  renderChatList();
  renderHomeRecent();
  if (S.chat) {
    const meta = S.chats.find((c) => c.id === S.chatId);
    if (meta && meta.title !== S.chat.title) { S.chat.title = meta.title; renderCrumb(); }
  }
}

function chatMenu(c, anchor, row) {
  row?.classList.add("menu-open");
  openMenu(anchor, [
    { icon: "pin", label: c.pinned ? "Unpin" : "Pin to top", run: () => patchChat(c.id, { pinned: !c.pinned }) },
    { icon: "edit", label: "Rename", run: () => startRename(c) },
    ...(!c.source?.connector && (S.biz.businesses || []).length ? [{ icon: "briefcase", label: "Move to…", sub: "Another business or Personal", run: () => moveMenu(c, anchor) }] : []),
    { sep: true },
    { icon: "trash", label: "Delete", danger: true, run: () => confirmDelete(c) },
  ], () => row?.classList.remove("menu-open"));
}
/* Chat spaces: every business (and Personal) keeps its own chats. A chat belongs to the
   business that was active when it started (core/chat_store.py "space"); older chats and
   chats of a deleted business count as Personal. Connector chats show in every space. */
S.allChats = [];
const curSpace = () => S.biz.active || "personal";
function spaceOf(c) {
  const sp = (c && c.space) || "personal";
  return sp === "personal" || (S.biz.businesses || []).some((b) => b.id === sp) ? sp : "personal";
}
function inSpace(c) { return !!(c.source && c.source.connector) || spaceOf(c) === curSpace(); }
function spaceBiz() { return (S.biz.businesses || []).find((b) => b.id === S.biz.active) || null; }
function applySpace() {
  S.chats = (S.allChats.length ? S.allChats : S.chats).filter(inSpace);
  renderChatList();
  renderHomeRecent();
}
function moveMenu(c, anchor) {
  const here = spaceOf(c);
  openMenu(anchor, [
    { label: "Move chat to", header: true },
    ...(S.biz.businesses || []).map((b) => ({ icon: "briefcase", label: b.name, checked: here === b.id, run: () => moveChat(c, b.id) })),
    { icon: "face", label: "Personal", checked: here === "personal", run: () => moveChat(c, "personal") },
  ]);
}
async function moveChat(c, space) {
  if (spaceOf(c) === space) return;
  try { await api(`/api/chats/${c.id}`, { method: "PATCH", body: JSON.stringify({ space }) }); }
  catch { toast("Couldn't move that chat.", true); return; }
  if (S.chat && S.chat.id === c.id) S.chat.space = space;
  const b = (S.biz.businesses || []).find((x) => x.id === space);
  toast(`Moved to ${b ? b.name : "Personal"}`);
  if (S.chatId === c.id && space !== curSpace()) go("#/");
  await refreshChats();
}
async function patchChat(id, body) {
  try { await api(`/api/chats/${id}`, { method: "PATCH", body: JSON.stringify(body) }); } catch { toast("Couldn't update that chat.", true); }
  if (S.chat && S.chat.id === id && body.title) S.chat.title = body.title;
  await refreshChats();
  renderCrumb();
}
function startRename(c) {
  const row = document.querySelector(`.chat-item[data-chat="${c.id}"]`);
  if (!row || S.view === "chat" && S.chatId === c.id && !row.offsetParent) return renameDialog(c);
  const t = row.querySelector(".t");
  const input = document.createElement("input");
  input.value = c.title;
  t.replaceWith(input);
  input.focus(); input.select();
  let done = false;
  const finish = (save) => {
    if (done) return; done = true;
    const v = input.value.trim();
    if (save && v && v !== c.title) patchChat(c.id, { title: v }); else renderChatList();
  };
  input.onkeydown = (e) => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); };
  input.onblur = () => finish(true);
}
function renameDialog(c) {
  const m = modal(`<h4>Rename chat</h4><input class="text" value="${esc(c.title)}"><div class="actions"><button class="btn btn-ghost" data-x>Cancel</button><button class="btn btn-primary" data-ok>Save</button></div>`);
  const input = m.el.querySelector("input");
  input.focus(); input.select();
  const save = () => { const v = input.value.trim(); m.close(); if (v) patchChat(c.id, { title: v }); };
  m.el.querySelector("[data-ok]").onclick = save;
  input.onkeydown = (e) => { if (e.key === "Enter") save(); };
}
function confirmDelete(c) {
  const m = modal(`<h4>Delete this chat?</h4><p>“${esc(c.title)}” will be permanently removed from this computer.</p>
    <div class="actions"><button class="btn btn-ghost" data-x>Cancel</button><button class="btn btn-danger" data-ok>Delete</button></div>`);
  m.el.querySelector("[data-ok]").onclick = async () => {
    m.close();
    try { await api(`/api/chats/${c.id}`, { method: "DELETE" }); } catch { toast("Couldn't delete that chat.", true); return; }
    S.unread.delete(c.id);
    if (S.chatId === c.id) go("#/home");
    await refreshChats();
    toast("Chat deleted");
  };
}

/* ═══ TOP BAR ════════════════════════════════════════════════════════════ */
function renderCrumb() {
  const crumb = $("crumb"), actions = $("topbar-actions");
  crumb.innerHTML = ""; actions.innerHTML = "";
  if (S.view === "chat" && S.chat) {
    const t = document.createElement("button");
    t.className = "title-edit"; t.title = "Rename";
    t.textContent = S.chat.title || "New chat";
    t.onclick = () => renameDialog({ id: S.chat.id, title: S.chat.title || "" });
    crumb.appendChild(t);
    const more = document.createElement("button");
    more.className = "icon-btn"; more.title = "Chat options"; more.innerHTML = icon("more");
    more.onclick = (e) => {
      const meta = S.chats.find((x) => x.id === S.chat.id) || { id: S.chat.id, title: S.chat.title, pinned: false };
      chatMenu(meta, e.currentTarget);
    };
    actions.appendChild(more);
  } else if (S.view === "module") {
    const m = pageInfo(S.module);
    crumb.innerHTML = `${m.mark ? `<img src="${m.mark}" alt="" style="width:26px;height:26px;border-radius:7px;flex:none">` : `<span class="mod-ico" style="--c:${m.c}">${icon(m.icon)}</span>`}<b>${esc(m.title)}</b><small>· ${esc(m.desc)}</small>`;
    actions.innerHTML = `<button class="icon-btn" id="mod-reload" title="Reload">${icon("refresh")}</button>
      <button class="btn btn-secondary btn-sm" id="mod-pop">${icon("external", "sm")}Open in window</button>
      <button class="icon-btn" id="mod-close" title="Close ${esc(m.title)}">${icon("x")}</button>`;
    $("mod-reload").onclick = () => reloadModule(S.module);
    $("mod-pop").onclick = () => popOut(S.module);
    $("mod-close").onclick = () => closeModule(S.module);
  } else if (S.view === "settings") {
    crumb.innerHTML = `<b>Settings</b>`;
  } else {
    crumb.innerHTML = "";
    actions.innerHTML = `<span class="pill" id="home-status"><span class="status-dot ${S.online ? "on" : "pend"}"></span>${S.online ? "Ready" : "Connecting"}</span>`;
  }
}

/* ═══ COMPOSER ═══════════════════════════════════════════════════════════ */
function createComposer(host, { placeholder, autofocus, chat }) {
  host.innerHTML = `
    <div class="quote-chip hidden"><span class="qi">${icon("reply", "sm")}</span><span class="qt"></span><button class="icon-btn" data-act="unquote" title="Remove">${icon("x", "sm")}</button></div>
    <div class="att-tray hidden"></div>
    <textarea rows="1" placeholder="${esc(placeholder)}" aria-label="Message CantoWork"></textarea>
    <div class="composer-bar">
      <button class="icon-btn" data-act="plus" title="Add files, agent collaboration &amp; quick actions">${icon("plus")}</button>
      <button class="team-chip hidden" data-act="team" title="Agent collaboration"></button>
      <button class="team-chip creator-chip hidden" data-act="creator" title="Creator mode — CantoWork builds new tools into itself">${icon("wand", "sm")}<span>Creator</span>${icon("chevDown", "sm")}</button>
      <div class="spacer"></div>
      <button class="effort-chip" data-act="effort" title="Effort — how hard CantoWork works on this"><span>Medium</span>${icon("chevDown", "sm")}</button>
      <button class="model-chip" data-act="model" title="Model"><span>Model</span>${icon("chevDown", "sm")}</button>
      <button class="icon-btn mic-btn" data-act="mic" title="Dictate — speak and it's typed for you">${icon("mic")}</button>
      <button class="send-btn voice" data-act="send" title="Voice chat">${icon("wave")}</button>
    </div>
    <input type="file" multiple hidden>
    <div class="drop-hint">${icon("paperclip")}<span>Drop files to add them</span></div>`;
  const ta = host.querySelector("textarea");
  const send = host.querySelector('[data-act="send"]');
  const input = host.querySelector('input[type="file"]');
  const c = { host, ta, files: [], quote: "", focus: () => ta.focus(), isChat: !!chat };
  let sendState = "";
  const fit = () => {
    ta.style.height = "auto";
    ta.style.height = Math.min(ta.scrollHeight, 240) + "px";
    ta.style.overflowY = ta.scrollHeight > 240 ? "auto" : "hidden";
    const has = !!ta.value.trim() || c.files.length > 0;
    // while CantoWork works on this chat, an empty box turns the button into Stop
    const busy = c.isChat && S.view === "chat" && S.pending.has(S.chatId);
    const state = has ? "send" : busy ? "stop" : "voice";
    if (state === sendState) return;
    sendState = state;
    send.classList.toggle("voice", state === "voice");
    send.classList.toggle("stop", state === "stop");
    send.innerHTML = icon({ send: "up", stop: "stop", voice: "wave" }[state]);
    send.title = { send: "Send (Enter)", stop: "Stop", voice: "Voice chat" }[state];
  };
  c.fit = fit;
  ta.addEventListener("input", fit);
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
  });
  ta.addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) { e.preventDefault(); addFiles(c, files); }
  });
  const submit = () => {
    const text = ta.value.trim();
    if (!text && !c.files.length) {
      if (sendState === "stop") { stopChat(S.chatId); return; }
      if (window.VoiceMode) VoiceMode.start();
      return;
    }
    if (c.files.some((f) => f.status === "uploading")) { toast("Hang on — still uploading your files."); return; }
    const atts = c.files.filter((f) => f.status === "ready").map((f) => f.meta);
    const quote = c.quote;
    ta.value = ""; c.files = []; setQuote(c, ""); renderTray(c); fit(); c.pk?.refresh();
    sendMessage(text || (atts.length ? "Take a look at the attached file" + (atts.length > 1 ? "s." : ".") : ""), { attachments: atts, quote });
  };
  c.submit = submit;
  send.onclick = submit;
  input.onchange = () => { addFiles(c, [...input.files]); input.value = ""; };
  c.pick = () => input.click();
  host.querySelector('[data-act="plus"]').onclick = (e) => quickActions(e.currentTarget, ta, fit, c);
  host.querySelector('[data-act="team"]').onclick = (e) => teamChipMenu(e.currentTarget);
  host.querySelector('[data-act="creator"]').onclick = (e) => creatorChipMenu(e.currentTarget);
  host.querySelector('[data-act="model"]').onclick = (e) => modelMenu(e.currentTarget);
  host.querySelector('[data-act="effort"]').onclick = (e) => effortPopover(e.currentTarget);
  host.querySelector('[data-act="mic"]').onclick = (e) => window.Dictation?.toggle(c, e.currentTarget);
  host.querySelector('[data-act="unquote"]').onclick = () => setQuote(c, "");
  // drag and drop anywhere on the composer
  let depth = 0;
  host.addEventListener("dragenter", (e) => { if (e.dataTransfer?.types?.includes("Files")) { depth++; host.classList.add("dropping"); e.preventDefault(); } });
  host.addEventListener("dragover", (e) => { if (e.dataTransfer?.types?.includes("Files")) e.preventDefault(); });
  host.addEventListener("dragleave", () => { depth = Math.max(0, depth - 1); if (!depth) host.classList.remove("dropping"); });
  host.addEventListener("drop", (e) => {
    depth = 0; host.classList.remove("dropping");
    const files = [...(e.dataTransfer?.files || [])];
    if (files.length) { e.preventDefault(); addFiles(c, files); }
  });
  // numbered lists on Shift+Enter, @app mentions with logos (prompt-kit.js)
  c.pk = window.PromptKit?.attach(ta, { apps: appMentions, commands: appCommands,
    runCommand: (name) => { if (name === "persistent") togglePersistent(); } });
  composers.push(c);
  if (autofocus) setTimeout(() => ta.focus(), 50);
  return c;
}
/* "/" commands in the app composer */
function appCommands() {
  return [
    { name: "persistent", hint: "", description: S.effort === "persistent" ? "Switch Persistent mode off" : "∞ Keep following up after answering, until you put it to sleep" },
    { name: "goal", hint: "objective", description: "Work until a judge confirms the goal is done" },
  ];
}
let _appMentions = null;
function appMentions() {
  // one fetch shared by both composers
  _appMentions = _appMentions || api("/api/plugins").then((d) => {
    const conn = d.connected || {};
    return (d.plugins || []).map((p) => ({ slug: p.slug, token: String(p.name || p.slug).replace(/[^\w]/g, ""), label: p.name || p.slug,
      logo: p.logo, connected: !!conn[p.slug], sub: conn[p.slug] ? "Connected" : catLabel((p.categories || [])[0]) }));
  }).catch((e) => { _appMentions = null; throw e; });
  return _appMentions;
}
function catLabel(c) {
  const s = String(c || "App").replace(/\bai\b/gi, "AI").replace(/\bcrm\b/gi, "CRM").replace(/\bseo\b/gi, "SEO");
  return s.charAt(0).toUpperCase() + s.slice(1);
}
// keep the chat composer's Stop button in step with running turns
setInterval(() => { composers[1]?.fit(); renderAsk(); }, 700);
function activeComposer() { return S.view === "chat" ? composers[1] : composers[0]; }
function setQuote(c, text) {
  c.quote = (text || "").trim().slice(0, 1200);
  const chip = c.host.querySelector(".quote-chip");
  chip.classList.toggle("hidden", !c.quote);
  chip.querySelector(".qt").textContent = c.quote;
}
const KIND_ICON = { image: "image", video: "video", audio: "music", document: "file" };
function fmtSize(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB"; }
function kindOf(name) {
  const ext = (name.split(".").pop() || "").toLowerCase();
  if (["png", "jpg", "jpeg", "webp", "gif", "bmp"].includes(ext)) return "image";
  if (["mp4", "mov", "webm", "mkv", "avi", "m4v"].includes(ext)) return "video";
  if (["mp3", "wav", "m4a", "ogg", "flac", "aac", "opus"].includes(ext)) return "audio";
  return "document";
}
function addFiles(c, files) {
  for (const file of files.slice(0, 12)) {
    if (file.size > 200 * 1048576) { toast(`${file.name} is over 200 MB.`, true); continue; }
    const f = { name: file.name, size: file.size, kind: kindOf(file.name), status: "uploading", local: null };
    if (f.kind === "image") f.local = URL.createObjectURL(file);
    c.files.push(f);
    fetch(`${API}/api/uploads?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file })
      .then((r) => r.json().then((j) => { if (!r.ok) throw new Error(j.error || r.status); return j; }))
      .then((meta) => { f.meta = meta; f.status = "ready"; })
      .catch((e) => { f.status = "error"; toast(`Couldn't upload ${file.name}${e.message ? ": " + e.message : ""}`, true); })
      .finally(() => renderTray(c));
  }
  renderTray(c); c.fit(); c.focus();
}
function renderTray(c) {
  const tray = c.host.querySelector(".att-tray");
  tray.classList.toggle("hidden", !c.files.length);
  tray.innerHTML = "";
  c.files.forEach((f, i) => {
    const el = document.createElement("div");
    el.className = `att ${f.kind} ${f.status}`;
    el.title = f.name;
    el.innerHTML = (f.kind === "image" && f.local ? `<img src="${f.local}" alt="">` : `<span class="att-ico">${icon(KIND_ICON[f.kind])}</span>`) +
      (f.kind === "image" ? "" : `<div class="att-meta"><b>${esc(f.name)}</b><small>${f.status === "error" ? "Upload failed" : f.status === "uploading" ? "Uploading…" : fmtSize(f.size)}</small></div>`) +
      (f.status === "uploading" ? `<span class="att-spin"></span>` : "") +
      `<button class="att-x" title="Remove">${icon("x", "sm")}</button>`;
    el.querySelector(".att-x").onclick = () => { c.files.splice(i, 1); renderTray(c); c.fit(); };
    tray.appendChild(el);
  });
  c.fit();
}
function renderComposerState() {
  const meta = S.modelMeta[S.activeModel] || {};
  const name = meta.short || meta.label || (S.activeModel ? S.activeModel.split("/").pop() : "Auto");
  document.querySelectorAll('.model-chip span').forEach((n) => { n.textContent = name; });
  renderEffortChips();
  renderCreatorChip();
  // the mic is dictation now: it's only on while you hold a recording (see chat-extras.js)
}

/* effort: how hard the agent works (reasoning budget, length, tool rounds) */
const EFFORTS = [
  { id: "low", label: "Low", hint: "Quick answers, minimal tool use" },
  { id: "medium", label: "Medium", hint: "Balanced speed and depth" },
  { id: "high", label: "High", hint: "Thinks it through and checks facts" },
  { id: "xhigh", label: "Extra High", hint: "Plans, verifies and reviews its work" },
  { id: "ultra", label: "Ultra", hint: "Best possible result, takes longer" },
  { id: "persistent", label: "Persistent", hint: "∞ Keeps following up on the work until you put it to sleep" },
];
/* Persistent mode (core/persistent.py): time limit and cost cap, picked in the effort popover */
const P_BUDGETS = [["30m", "30 min"], ["2h", "2 h"], ["8h", "8 h"], ["24h", "24 h"], ["until_stopped", "Until I stop it"]];
const P_CAPS = [[1, "$1"], [2, "$2"], [5, "$5"], [10, "$10"], [0, "No cap"]];
function persistentOpts() {
  return { budget: prefs.get("pBudget", "2h"), cap: prefs.get("pCap", 2) };
}
function effortFields() {
  return S.effort === "persistent" ? { effort: S.effort, persistent: persistentOpts() } : { effort: S.effort };
}
/* /persistent: switch Persistent on, or back to the effort used before */
function togglePersistent() {
  if (S.effort === "persistent") {
    setEffort(prefs.get("prePersistent", "medium"));
    toast("Persistent mode off");
  } else {
    prefs.set("prePersistent", S.effort);
    setEffort("persistent");
    const b = P_BUDGETS.find((x) => x[0] === persistentOpts().budget);
    toast(`∞ Persistent mode on: Canto keeps following up after it answers (limit ${b ? b[1] : "2 h"}). Put it to sleep any time.`);
  }
}
const EFFORT_AUTO = { id: "auto", label: "Auto", hint: "The model decides how hard to think. Move the slider to choose yourself." };
// "auto" until the user moves the slider: with the Auto model its router decides the effort
S.effort = EFFORTS.some((x) => x.id === prefs.get("effort", "auto")) ? prefs.get("effort", "auto") : "auto";
const effortInfo = (id) => (id === "auto" ? EFFORT_AUTO : EFFORTS.find((x) => x.id === id) || EFFORTS[1]);
function renderEffortChips() {
  const e = effortInfo(S.effort);
  document.querySelectorAll(".effort-chip").forEach((b) => {
    b.querySelector("span").textContent = e.label;
    b.dataset.level = e.id;
  });
}
function setEffort(id) {
  S.effort = effortInfo(id).id;
  prefs.set("effort", S.effort);
  renderEffortChips();
}
function effortPopover(anchor) {
  if (document.querySelector(".effort-pop")) { closeMenus(); return; }
  closeMenus();
  const pop = document.createElement("div");
  pop.className = "menu effort-pop";
  const zap = '<svg class="i" viewBox="0 0 24 24"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/></svg>';
  pop.innerHTML = `
    <div class="ef-head">
      <span class="ef-zap" title="Effort">${zap}</span>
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
      <p class="ef-pnote"></p>
    </div>`;
  document.body.appendChild(pop);
  const paintPersist = () => {
    const on = S.effort === "persistent";
    pop.querySelector(".ef-persist").classList.toggle("on", on);
    const o = persistentOpts();
    pop.querySelectorAll('.ef-chips[data-k="pBudget"] button').forEach((b) => b.classList.toggle("on", b.dataset.v === o.budget));
    pop.querySelectorAll('.ef-chips[data-k="pCap"] button').forEach((b) => b.classList.toggle("on", Number(b.dataset.v) === Number(o.cap)));
    const m = S.modelMeta[S.activeModel] || {};
    const free = m.persistent === false;
    pop.querySelector(".ef-pnote").textContent = free
      ? "Needs a stronger model: free models run this at Ultra instead. Pick a model above."
      : "Messages you send while it works steer it. Persistence never adds permissions: it still asks before sending, buying or deleting.";
    pop.querySelector(".ef-pnote").classList.toggle("warn", free);
  };
  pop.querySelectorAll(".ef-chips button").forEach((b) => b.onclick = () => {
    const k = b.parentNode.dataset.k;
    prefs.set(k, k === "pCap" ? Number(b.dataset.v) : b.dataset.v);
    paintPersist();
  });
  const track = pop.querySelector(".ef-track");
  const meta = S.modelMeta[S.activeModel] || {};
  pop.querySelector(".ef-model span").textContent = meta.short || meta.label || (S.activeModel ? S.activeModel.split("/").pop() : "Auto");
  const paint = () => {
    const i = S.effort === "auto" ? 1 : EFFORTS.findIndex((x) => x.id === S.effort);
    const e = S.effort === "auto" ? EFFORT_AUTO : EFFORTS[i];
    const pct = (i / (EFFORTS.length - 1)) * 100;
    pop.dataset.level = e.id;
    pop.classList.toggle("ef-auto", S.effort === "auto");
    pop.querySelector(".ef-name").textContent = e.label;
    pop.querySelector(".ef-hint").textContent = e.hint;
    const p = i / (EFFORTS.length - 1);
    pop.querySelector(".ef-thumb").style.left = pct + "%";
    pop.querySelector(".ef-thumb").style.setProperty("--tp", p);
    pop.querySelector(".ef-fill").style.width = `calc(${pct}% + ${32 - 32 * p}px)`;
    pop.querySelectorAll(".ef-dot").forEach((d, k) => d.classList.toggle("past", k <= i));
    track.setAttribute("aria-valuenow", i);
    track.setAttribute("aria-valuetext", e.label);
    paintPersist();
  };
  const pick = (clientX) => {
    const r = track.getBoundingClientRect();
    const inner = r.width - 32;     // the thumb travels between the 16px end caps
    const t = Math.max(0, Math.min(1, (clientX - r.left - 16) / inner));
    setEffort(EFFORTS[Math.round(t * (EFFORTS.length - 1))].id);
    paint();
  };
  track.addEventListener("pointerdown", (e) => {
    track.setPointerCapture(e.pointerId);
    pick(e.clientX);
    track.classList.add("drag");
    const move = (ev) => pick(ev.clientX);
    track.addEventListener("pointermove", move);
    track.addEventListener("pointerup", () => { track.removeEventListener("pointermove", move); track.classList.remove("drag"); }, { once: true });
  });
  track.addEventListener("keydown", (e) => {
    const i = S.effort === "auto" ? 1 : EFFORTS.findIndex((x) => x.id === S.effort);
    if (e.key === "ArrowRight" || e.key === "ArrowUp") { setEffort(EFFORTS[Math.min(EFFORTS.length - 1, i + 1)].id); paint(); e.preventDefault(); }
    if (e.key === "ArrowLeft" || e.key === "ArrowDown") { setEffort(EFFORTS[Math.max(0, i - 1)].id); paint(); e.preventDefault(); }
    if (e.key === "Enter" || e.key === "Escape") { e.stopPropagation(); closeMenus(); }
  });
  pop.querySelector(".ef-reset").onclick = () => { setEffort("auto"); paint(); };
  pop.querySelector(".ef-model").onclick = () => { closeMenus(); modelMenu(anchor); };
  paint();
  // place above the chip, right-aligned with it
  const r = anchor.getBoundingClientRect();
  const w = pop.offsetWidth, h = pop.offsetHeight;
  pop.style.left = Math.max(8, Math.min(r.right - w + 40, innerWidth - w - 10)) + "px";
  // above the chip: pin the bottom edge so the Persistent chips grow upward
  if (r.top - h - 8 > 8 || S.effort === "persistent") pop.style.bottom = (innerHeight - r.top + 8) + "px";
  else pop.style.top = (r.bottom + 8) + "px";
  openMenuEl = pop; openMenuDone = null;
  setTimeout(() => track.focus(), 30);
}

const QUICK = [
  { icon: "image", label: "Create an image", text: "Create an image of " },
  { icon: "video", label: "Make a short video", text: "Make a short video about " },
  { icon: "film", label: "Edit a video", text: "Edit my video: " },
  { icon: "globe", label: "Research the web", text: "Research and summarize " },
  { icon: "cursor", label: "Do it on my computer", text: "On my computer, " },
  { icon: "bell", label: "Set a reminder", text: "Remind me to " },
];
function quickActions(anchor, ta, fit, c) {
  openMenu(anchor, [
    { icon: "paperclip", label: "Add photos & files", run: () => c?.pick() },
    { sep: true },
    { label: "Mode", header: true },
    ...teamMenuItems(),
    { icon: "wand", label: S.creator ? "Turn off Creator mode" : "Creator mode",
      sub: S.creator ? "Back to normal chat" : "Describe a tool — CantoWork builds it into itself",
      checked: S.creator, run: () => setCreatorMode(!S.creator) },
    { sep: true },
    { label: "Start with…", header: true },
    ...QUICK.map((q) => ({ icon: q.icon, label: q.label, run: () => { ta.value = q.text; fit(); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); } })),
  ], null, "up");
}

/* Creator mode: the agent builds custom tools (and mini-app panels) into CantoWork */
S.creator = false;
function setCreatorMode(on) {
  S.creator = !!on;
  renderCreatorChip();
  if (S.view === "home") renderHome();
  if (on) composers[S.view === "chat" ? 1 : 0]?.focus();
}
const CREATOR_PLACEHOLDER = "Describe the tool you want CantoWork to build…";
function renderCreatorChip() {
  document.querySelectorAll(".creator-chip").forEach((b) => b.classList.toggle("hidden", !S.creator));
  document.querySelectorAll(".composer").forEach((c) => {
    c.classList.toggle("creator-mode", !!S.creator);
    const ta = c.querySelector("textarea");
    if (ta) {
      if (!ta.dataset.ph) ta.dataset.ph = ta.placeholder;
      ta.placeholder = S.creator ? CREATOR_PLACEHOLDER : ta.dataset.ph;
    }
    // the mode bar sits on top of the prompt box while Creator mode is on
    let bar = c.previousElementSibling?.classList.contains("creator-bar") ? c.previousElementSibling : null;
    if (S.creator && !bar) {
      bar = document.createElement("div");
      bar.className = "creator-bar";
      bar.innerHTML = `<span class="cb-ico">${icon("wand", "sm")}</span><b>Creator mode</b><span class="cb-sub">Describe a tool and CantoWork builds, tests and adds it to itself.</span>
        <span class="spacer"></span><button data-cb="tpl">Templates</button><button data-cb="tools">Your tools</button><button class="cb-x" data-cb="off" title="Turn off Creator mode">${icon("x", "sm")}</button>`;
      bar.querySelector('[data-cb="tpl"]').onclick = () => openModule("tools");
      bar.querySelector('[data-cb="tools"]').onclick = () => openModule("tools");
      bar.querySelector('[data-cb="off"]').onclick = () => setCreatorMode(false);
      c.parentNode.insertBefore(bar, c);
    } else if (!S.creator && bar) bar.remove();
  });
}
function creatorChipMenu(anchor) {
  openMenu(anchor, [
    { label: "Creator mode", header: true },
    { icon: "wand", label: "Your custom tools", sub: "See, test, switch on or off", run: () => openModule("tools") },
    { sep: true },
    { icon: "x", label: "Turn off Creator mode", run: () => setCreatorMode(false) },
  ], null, "up");
}

/* ═══ HOME ═══════════════════════════════════════════════════════════════ */
const SUGGESTIONS = [
  { icon: "mail", text: "Summarize what's new in my inbox and draft replies" },
  { icon: "globe", text: "Research the best laptops under $1,000 and compare them" },
  { icon: "calendar", text: "Create a weekly personal briefing every Monday at 8am" },
  { icon: "film", text: "Trim my latest screen recording and add a title at the start" },
];
const CAPABILITIES = [
  { icon: "cursor", t: "Operate your computer", d: "Clicks, types and navigates apps for you", p: "Open Notepad and write a packing list for a weekend trip" },
  { icon: "globe", t: "Research the web", d: "Searches, reads and summarizes sources", p: "Find the three most-cited papers on retrieval-augmented generation" },
  { icon: "zap", t: "Automate routines", d: "Runs tasks on a schedule", p: "Every weekday at 9am, send me the top tech headlines" },
  { icon: "image", t: "Make images", d: "Generate visuals from a description", p: "Create an image of a cozy reading nook at dusk" },
  { icon: "video", t: "Make videos", d: "Script, narrate and render clips", p: "Make a 30-second explainer video about how solar panels work" },
  { icon: "film", t: "Edit videos", d: "Trim, join, caption and convert", p: "Trim my latest screen recording to the first 30 seconds and add a title" },
  { icon: "file", t: "Write documents", d: "Reports, slides and spreadsheets", p: "Write a one-page project update as a Word document" },
  { icon: "bell", t: "Remind you", d: "Timed nudges, spoken aloud", p: "Remind me to stretch in 45 minutes" },
];
function renderHome() {
  const h = new Date().getHours();
  const part = h < 5 ? "Working late" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  const name = S.user ? S.user.charAt(0).toUpperCase() + S.user.slice(1) : "";
  $("greet").innerHTML = name ? `${part}, <span class="serif signal-text">${esc(name)}</span>` : part;

  const sg = $("suggestions");
  sg.innerHTML = "";
  if (S.creator) {        // Creator mode: start from a template or one of these tool ideas
    for (const [ic, label, run] of [
      ["users", "Add the Client CRM template, with your Prospector leads", () => openModule("tools")],
      ["file", "Add the Invoice tracker template", () => openModule("tools")],
      ["activity", "Add the Sales dashboard template", () => openModule("tools")],
      ["wand", "Build me a tool that tracks my monthly subscriptions", () => sendMessage("Build me a tool that tracks my monthly subscriptions and warns me before they renew")],
      ["wand", "Build me a quote calculator for my services", () => sendMessage("Build me a quote calculator for my services with a page where I pick items and it totals them")],
    ]) {
      const b = document.createElement("button");
      b.className = "sugg";
      b.innerHTML = `${icon(ic)}<span>${esc(label)}</span>${icon("arrowRight", "sm arrow")}`;
      b.onclick = run;
      sg.appendChild(b);
    }
  }
  for (const s of S.creator ? [] : SUGGESTIONS) {
    const b = document.createElement("button");
    b.className = "sugg";
    b.innerHTML = `${icon("bulb")}<span>${esc(s.text)}</span>${icon("arrowRight", "sm arrow")}`;
    b.onclick = () => sendMessage(s.text);
    sg.appendChild(b);
  }
  const more = document.createElement("button");
  more.className = "sugg more";
  more.innerHTML = S.creator ? `${icon("wand")}<span>See your custom tools</span>` : `${icon("sparkle")}<span>See everything CantoWork can do</span>`;
  more.onclick = S.creator ? () => openModule("tools") : showCapabilities;
  sg.appendChild(more);

  const grid = $("home-studios");
  grid.innerHTML = "";
  const studios = [["business", PRODUCTS.business, () => openProduct("business")], ["code", PRODUCTS.code, () => openProduct("code")],
    ...Object.entries(MODULES).filter(([, m]) => m.group === "studio").map(([id, m]) => [id, m, () => openModule(id)])];
  for (const [, m, run] of studios) {
    const b = document.createElement("button");
    b.className = "studio-card";
    b.innerHTML = `${m.group === "studio" && m.mark ? `<img src="${m.mark}" alt="" style="width:40px;height:40px;border-radius:11px;flex:none">` : `<span class="ico" style="--c:${m.c}">${icon(m.icon)}</span>`}<div><b>${esc(m.title)}</b><small>${esc(m.desc)}</small></div>`;
    b.onclick = run;
    grid.appendChild(b);
  }
  renderHomeRecent();
}
function renderImportCard() {
  const sb = $("sb-import");
  if (sb && !sb.dataset.bound) {
    sb.dataset.bound = "1";
    sb.classList.toggle("hidden", prefs.get("sbImportHidden", false));
    sb.onclick = (e) => { if (!e.target.closest(".sb-import-x")) window.ChatImport?.open(); };
    sb.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); window.ChatImport?.open(); } };
    $("sb-import-x").onclick = (e) => { e.stopPropagation(); prefs.set("sbImportHidden", true); sb.classList.add("hidden"); };
  }
  const card = $("import-card");
  if (!card) return;
  card.classList.toggle("hidden", prefs.get("importCardHidden", false) || S.chats.some((c) => c.imported));
  $("import-card-go").onclick = () => window.ChatImport?.open();
  $("import-card-x").onclick = () => { prefs.set("importCardHidden", true); card.classList.add("hidden"); };
}
function renderHomeRecent() {
  renderImportCard();
  const wrap = $("home-recent-wrap"), list = $("home-recent");
  const recent = S.chats.slice().sort((a, b) => b.updated - a.updated).slice(0, 3);
  wrap.classList.toggle("hidden", !recent.length);
  list.innerHTML = "";
  for (const c of recent) {
    const b = document.createElement("button");
    b.className = "recent-card";
    b.innerHTML = `${icon("chat")}<div><b>${esc(c.title)}</b><small>${esc(c.preview || "No messages yet")}</small></div><time>${relTime(c.updated)}</time>`;
    b.onclick = () => go("#/chat/" + c.id);
    list.appendChild(b);
  }
}
function showCapabilities() {
  const m = modal(`<h4>What CantoWork can do</h4><p style="margin-bottom:12px;color:var(--muted)">Pick one to start — you can edit the prompt before sending.</p>
    <div class="cap-grid">${CAPABILITIES.map((c, i) => `<button class="cap" data-i="${i}">${icon(c.icon)}<div><b>${esc(c.t)}</b><small>${esc(c.d)}</small></div></button>`).join("")}</div>
    <div class="actions"><button class="btn btn-ghost" data-x>Close</button></div>`, { wide: true, mascot: ["echo", "think"] });
  m.el.querySelectorAll(".cap").forEach((b) => b.onclick = () => {
    m.close();
    const c = composers[0];
    c.ta.value = CAPABILITIES[+b.dataset.i].p; c.fit(); c.focus();
  });
}
function showHome() {
  setView("home");
  renderTeamChip();
  renderHome();
  renderCrumb();
  setTimeout(() => composers[0]?.focus(), 60);
}

/* ═══ CHAT ═══════════════════════════════════════════════════════════════ */
async function showChat(id) {
  setView("chat");
  S.chatId = id;
  S.unread.delete(id);
  renderChatList();
  const inner = $("thread-inner");
  if (!S.chat || S.chat.id !== id) {
    inner.innerHTML = "";
    try {
      S.chat = await api(`/api/chats/${id}`);
      if (!(S.chat.source && S.chat.source.connector) && spaceOf(S.chat) !== curSpace()) setBiz(spaceOf(S.chat), true);
    } catch {
      S.chat = null;
      // just opened and the core is still starting: try again for a little while
      S.chatRetry = (S.chatRetry || 0) + 1;
      if (S.chatRetry <= 20 && location.hash === `#/chat/${id}`) {
        setTimeout(() => { if (location.hash === `#/chat/${id}`) showChat(id); }, 1500);
      }
      inner.innerHTML = "";
      const empty = document.createElement("div");
      empty.className = "thread-empty";
      empty.append(mascot("pixel", "think"));
      empty.insertAdjacentHTML("beforeend", `<b>We couldn't open that chat</b><span>It may have been deleted, or the core is still starting.</span>`);
      inner.appendChild(empty);
      renderCrumb();
      return;
    }
    S.chatRetry = 0;
    if (S.chatId !== id) return; // user moved on while loading
  }
  renderThread();
  const rs = S.restoreScroll;
  if (rs && rs.id === id) {
    S.restoreScroll = null;
    if (!rs.bottom) requestAnimationFrame(() => requestAnimationFrame(() => { $("thread").scrollTop = rs.top; }));
  }
  renderCrumb();
  renderTeamChip();
  wsSend({ type: "activate_chat", chat_id: id });
  setTimeout(() => composers[1]?.focus(), 60);
}
function renderThread() {
  window.FilePanel?.onThread(S.chatId);
  const inner = $("thread-inner");
  inner.innerHTML = "";
  const msgs = S.chat?.messages || [];
  if (!msgs.length && !S.pending.has(S.chatId)) {
    const empty = document.createElement("div");
    empty.className = "thread-empty";
    empty.append(mascot("echo", "wave"));
    empty.insertAdjacentHTML("beforeend", `<b>Fresh start</b><span>Ask anything — CantoWork remembers this chat.</span>`);
    inner.appendChild(empty);
  }
  if (S.chat?.imported) inner.appendChild(importBanner(S.chat));
  // long chats (imports can have thousands of messages): draw the recent part first
  const SHOW = 200;
  let from = msgs.length > 300 && !S.showAll?.has(S.chatId) ? msgs.length - SHOW : 0;
  if (from) {
    const more = document.createElement("button");
    more.className = "thread-more";
    more.textContent = `Show ${from.toLocaleString()} earlier message${from === 1 ? "" : "s"}`;
    more.onclick = () => { (S.showAll ||= new Set()).add(S.chatId); renderThread(); $("thread").scrollTop = 0; };
    inner.appendChild(more);
  }
  for (const m of msgs.slice(from)) inner.appendChild(renderMessage(m));
  if (S.pending.has(S.chatId)) inner.appendChild(renderPending(S.chatId));
  scrollThread(true);
}
function importBanner(chat) {
  const imp = chat.imported, name = imp.name || "another app";
  const el = document.createElement("div");
  el.className = "import-banner";
  const when = new Date((imp.imported_at || chat.created) * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
  const ready = !!imp.handoff?.text;
  el.innerHTML = `<div><b>Imported from ${esc(name)}</b><small>Brought over on ${when}. ${imp.continued ? "You've continued it in CantoWork." : `Continue it here — CantoWork reads the whole chat first so it knows where ${esc(name)} left off.`}</small></div>
    ${imp.continued ? "" : `<button class="btn btn-primary btn-sm">${ready ? icon("check", "sm") + "Ready to continue" : "Continue this chat"}</button>`}`;
  const b = el.querySelector("button");
  if (b) b.onclick = () => window.ChatImport?.continueChat(chat.id, b);
  return el;
}
function scrollThread(force) {
  const t = $("thread");
  const near = t.scrollHeight - t.scrollTop - t.clientHeight < 160;
  if (force || near) requestAnimationFrame(() => { t.scrollTop = t.scrollHeight; });
}
function timeOf(ts) {
  return new Date((ts || Date.now() / 1000) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
function relTime(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "now";
  if (s < 3600) return Math.floor(s / 60) + "m";
  if (s < 86400) return Math.floor(s / 3600) + "h";
  if (s < 604800) return Math.floor(s / 86400) + "d";
  return new Date(ts * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
}
function assistantShell(ts, from = null) {
  const div = document.createElement("div");
  div.className = "msg assistant";
  const av = document.createElement("div");
  av.className = "msg-av";
  if (prefs.get("crew", true)) av.append(mascot("echo", "idle"));
  else av.innerHTML = `<img src="logo.svg" alt="" style="width:28px;height:28px;border-radius:8px">`;
  const content = document.createElement("div");
  content.className = "content";
  const day = from ? new Date((ts || 0) * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) + " · " : "";
  const tag = from ? `<span class="imp-mark">Imported from ${esc(from.name || "another app")}</span>` : "";
  content.innerHTML = `<div class="msg-name">CantoWork ${tag}<time>${day}${timeOf(ts)}</time></div>`;
  div.append(av, content);
  return { div, content };
}
function importedExtras(m) {
  // file names the other app's export only listed, and pictures it didn't include
  const bits = (m.meta?.files || []).map((f) => `<span class="imp-file">${icon("paperclip", "sm")}${esc(f)}</span>`);
  if (m.meta?.missing_images) bits.push(`<span class="imp-file">${icon("image", "sm")}${m.meta.missing_images} image${m.meta.missing_images > 1 ? "s" : ""} not in the export</span>`);
  if (!bits.length) return null;
  const d = document.createElement("div");
  d.className = "imp-files";
  d.innerHTML = bits.join("");
  return d;
}
function renderMessage(m) {
  if (m.kind === "collab") return teamCard(m);
  const from = m.meta?.imp && S.chat?.imported ? S.chat.imported : null;
  if (m.kind === "tool") {
    const t = m.meta?.tool || {};
    const d = document.createElement("details");
    d.className = "imp-tool";
    d.innerHTML = `<summary>${icon("zap", "sm")}<span></span></summary>`;
    d.querySelector("summary span").textContent = m.content || "Used a tool";
    for (const [k, v] of [["Input", t.input], ["Output", t.output]]) {
      if (!v) continue;
      const pre = document.createElement("pre");
      pre.dataset.k = k;
      pre.textContent = v;
      d.appendChild(pre);
    }
    return d;
  }
  if (m.role === "user") {
    const div = document.createElement("div");
    div.className = "msg user";
    if (m.meta?.voice) div.innerHTML = `<span class="voice-tag">${icon("mic")}Said aloud</span>`;
    if (m.meta?.collab) div.innerHTML = `<span class="voice-tag">${icon("users")}Goal for the agent team</span>`;
    if (m.meta?.quote) {
      const q = document.createElement("div");
      q.className = "bubble-quote";
      q.innerHTML = `${icon("reply", "sm")}<span></span>`;
      q.lastChild.textContent = m.meta.quote;
      div.appendChild(q);
    }
    const atts = m.meta?.attachments || [];
    if (atts.length) {
      const g = document.createElement("div");
      g.className = "msg-atts";
      for (const a of atts) {
        const url = API + (a.url || `/api/uploads/${a.id}`);
        if (a.kind === "image") g.insertAdjacentHTML("beforeend", `<a class="matt img" href="${esc(url)}" target="_blank" rel="noopener" title="${esc(a.name)}"><img src="${esc(url)}" alt="${esc(a.name)}" loading="lazy"></a>`);
        else g.insertAdjacentHTML("beforeend", `<a class="matt" href="${esc(url)}" target="_blank" rel="noopener" title="${esc(a.name)}"><span class="att-ico">${icon(KIND_ICON[a.kind] || "file")}</span><div class="att-meta"><b>${esc(a.name)}</b><small>${esc((a.name.split(".").pop() || "").toUpperCase())}${a.size ? " · " + fmtSize(a.size) : ""}</small></div></a>`);
      }
      div.appendChild(g);
    }
    if (m.content && !(atts.length && /^Take a look at the attached files?\.$/.test(m.content))) {
      const b = document.createElement("div");
      b.className = "bubble";
      b.textContent = m.content;
      div.appendChild(b);
    }
    const ex = from && importedExtras(m);
    if (ex) div.appendChild(ex);
    return div;
  }
  const { div, content } = assistantShell(m.ts, from);
  if (from) {
    for (const a of m.meta?.attachments || []) {
      if (a.kind !== "image") continue;
      const url = API + (a.url || `/api/uploads/${a.id}`);
      content.insertAdjacentHTML("beforeend", `<a class="matt img imp-img" href="${esc(url)}" target="_blank" rel="noopener"><img src="${esc(url)}" alt="${esc(a.name)}" loading="lazy"></a>`);
    }
    const ex = importedExtras(m);
    if (ex) content.appendChild(ex);
    if (!m.content) return div;
  }
  if (m.meta?.voice) content.querySelector(".msg-name").insertAdjacentHTML("beforeend", `<span class="voice-tag" style="margin:0">${icon("volume")}Spoken</span>`);
  if (m.kind === "image") content.appendChild(imageCard(m.content));
  else if (m.kind === "video") content.appendChild(videoCard(m.meta || {}));
  else if (m.kind === "audio") content.appendChild(audioCard(m.meta || {}));
  else {
    const act = m.meta?.activity;
    if (act && (act.steps || []).length) content.appendChild(activityBlock(S.chatId, act, false));
    const files = m.meta?.files || [];
    const body = document.createElement("div");
    body.className = "md";
    body.dataset.cuiKey = S.chatId || "chat";      // interactive parts remember their state per chat
    body.innerHTML = renderMarkdown(files.length && window.FilePanel ? FilePanel.stripPaths(m.content) : m.content);
    content.appendChild(body);
    if (files.length && window.FilePanel) content.appendChild(FilePanel.cards(files));
    if (act?.changes?.length) content.appendChild(changesCard(act));
    const srcs = allSources(act?.steps);
    if (srcs.length) content.insertAdjacentHTML("beforeend", `<div class="answer-sources">${sourcesHtml(srcs, 5)}</div>`);
    content.appendChild(msgTools(m.content));
  }
  return div;
}
/* what a run changed, with undo (core/changes.py) */
const CHANGE_ICON = { file: "file", skill: "layers", reminder: "bell", task: "zap", tool: "wand", app: "puzzle",
  message: "chat", command: "terminal", computer: "cursor", outreach: "mail" };
function changesCard(act) {
  const box = document.createElement("div");
  box.className = "chg";
  let items = act.changes.map((c) => ({ ...c }));
  let open = items.length <= 4;
  const paint = () => {
    const can = items.filter((c) => c.undoable).length;
    const shown = open ? items : items.slice(0, 3);
    box.innerHTML = `<div class="chg-head"><span class="chg-ico">${icon("history", "sm")}</span>
        <b>Changed ${items.length} thing${items.length === 1 ? "" : "s"}</b><span class="chg-sub">${can ? `${can} can be undone` : items.some((c) => c.undone) ? "Undone" : "Nothing here can be undone"}</span>
        <span class="spacer"></span>${can > 1 ? `<button class="chg-btn" data-all>Undo all</button>` : ""}<button class="chg-btn ghost" data-hist title="See everything CantoWork changed">History</button></div>
      <div class="chg-list">${shown.map((c) => `<div class="chg-row${c.undone ? " undone" : ""}" data-id="${esc(c.id)}">
          <span class="chg-k">${icon(CHANGE_ICON[c.kind] || "sparkle", "sm")}</span>
          <div class="chg-t"><span>${esc(c.title)}</span>${c.detail ? `<small title="${esc(c.detail)}">${esc(c.detail)}</small>` : ""}</div>
          ${c.undone ? `<span class="chg-state">${icon("check", "sm")}Undone</span>`
            : c.undoable ? `<button class="chg-btn" data-undo="${esc(c.id)}">Undo</button>`
            : `<span class="chg-state muted" title="${esc(c.reason || "This can't be undone from CantoWork.")}">Can't undo</span>`}</div>`).join("")}
        ${!open ? `<button class="chg-more" data-more>Show all ${items.length}</button>` : ""}</div>`;
    box.querySelectorAll("[data-undo]").forEach((b) => b.onclick = () => undoOne(b.dataset.undo, b));
    const all = box.querySelector("[data-all]"); if (all) all.onclick = () => undoAll(all);
    box.querySelector("[data-hist]").onclick = () => go("#/settings/history");
    const more = box.querySelector("[data-more]"); if (more) more.onclick = () => { open = true; paint(); };
  };
  const mark = (id, patch) => { items = items.map((c) => c.id === id ? { ...c, ...patch } : c); const src = act.changes.find((c) => c.id === id); if (src) Object.assign(src, patch); };
  async function undoOne(id, btn, force = false) {
    btn.disabled = true; btn.textContent = "Undoing…";
    try {
      const r = await fetch(`${API}/api/changes/${encodeURIComponent(id)}/undo`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ force }) });
      const j = await r.json().catch(() => ({}));
      if (r.status === 409 && j.conflict) {
        if (await confirmChange(j.error)) return undoOne(id, btn, true);
        btn.disabled = false; btn.textContent = "Undo"; return;
      }
      if (!r.ok || !j.ok) throw new Error(j.error || "Couldn't undo that");
      mark(id, { undone: true, undoable: false });
      toast(j.note || "Undone");
    } catch (e) {
      toast(String(e.message || e), true);
      if (/already undone/i.test(String(e.message))) mark(id, { undone: true, undoable: false });
    }
    paint();
  }
  async function undoAll(btn) {
    btn.disabled = true; btn.textContent = "Undoing…";
    try {
      const r = await fetch(`${API}/api/changes/run/${encodeURIComponent(act.run_id)}/undo`, { method: "POST" });
      const j = await r.json();
      (j.undone || []).forEach((u) => mark(u.id, { undone: true, undoable: false }));
      if ((j.failed || []).length) toast(`Undid ${(j.undone || []).length}. ${j.failed.length} need a look: ${j.failed[0].error}`, true);
      else toast(`Undid ${(j.undone || []).length} change${(j.undone || []).length === 1 ? "" : "s"}`);
    } catch (e) { toast(String(e.message || e), true); }
    paint();
  }
  paint();
  if (act.run_id) {     // refresh: something may have been undone from History since this reply was saved
    fetch(`${API}/api/changes/run/${encodeURIComponent(act.run_id)}`).then((r) => r.json()).then((j) => {
      const by = Object.fromEntries((j.entries || []).map((e) => [e.id, e]));
      let changed = false;
      items.forEach((c) => { const e = by[c.id]; if (e && (e.undone !== c.undone)) { mark(c.id, { undone: e.undone, undoable: e.undoable }); changed = true; } });
      if (changed) paint();
    }).catch(() => {});
  }
  return box;
}
function confirmChange(text) {
  return new Promise((resolve) => {
    const m = modal(`<span class="eyebrow">Undo</span><h4>This was changed again</h4><p></p>
      <div class="actions"><button class="btn btn-ghost" data-no>Keep it</button><button class="btn btn-primary" data-yes>Undo anyway</button></div>`, { mascot: ["pixel", "peek"] });
    m.el.querySelector("p").textContent = text;
    m.el.querySelector("[data-no]").onclick = () => { m.close(); resolve(false); };
    m.el.querySelector("[data-yes]").onclick = () => { m.close(); resolve(true); };
  });
}
function msgTools(text) {
  const tools = document.createElement("div");
  tools.className = "msg-tools";
  tools.innerHTML = `<button class="icon-btn" title="Copy">${icon("copy", "sm")}</button>`;
  tools.firstChild.onclick = (e) => copyText(window.CantoBlocks ? CantoBlocks.toText(text) : text, e.currentTarget);
  return tools;
}
function copyText(text, btn) {
  navigator.clipboard?.writeText(text).then(() => {
    if (!btn) return;
    const old = btn.innerHTML;
    btn.innerHTML = icon("check", "sm");
    setTimeout(() => { btn.innerHTML = old; }, 1400);
  }).catch(() => toast("Couldn't copy to the clipboard.", true));
}

/* ═══ AGENT ACTIVITY ═════════════════════════════════════════════════════
   The server keeps each running turn (core/activity.py) and streams it here:
   "turn" start/end, "activity" step add/update, "draft" text. A turn is not
   tied to this page, so after a reload or a trip to CantoCode we ask for
   "sync" and pick every turn back up where it is. */
const cardUi = new Map();     // step id -> local card state ("connecting")

function fmtDuration(secs) {
  const s = Math.max(1, Math.round(secs || 0));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60), r = s % 60;
  return r ? `${m}m ${r}s` : `${m}m`;
}
function faviconUrl(domain) { return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=32`; }
function stepIcon(st) {
  if (st.kind === "note") return "";
  if (st.app && st.app.logo) return `<img src="${esc(st.app.logo)}" alt="${esc(st.app.name || "")}" onerror="this.style.visibility='hidden'">`;
  if (st.kind === "error") return icon("info");
  return icon(st.icon && ICONS[st.icon] ? st.icon : "sparkle");
}
function sourcesHtml(list, max = 4) {
  if (!list || !list.length) return "";
  const chips = list.slice(0, max).map((s) =>
    `<a class="src" href="${esc(s.url)}" target="_blank" rel="noopener" title="${esc(s.title || s.url)}"><img src="${faviconUrl(s.domain || "")}" alt=""><span>${esc(s.title || s.domain)}</span></a>`).join("");
  const more = list.length > max ? `<span class="src more">+${list.length - max}</span>` : "";
  return `<div class="sources">${chips}${more}</div>`;
}
function stepHtml(st, live) {
  if (st.kind === "note") {
    return `<div class="step note done"><div class="step-ico"></div><div class="step-body"><div class="step-note">${esc(st.text)}</div></div></div>`;
  }
  const running = live && (st.status === "running");
  const cls = st.status === "error" ? "error" : running ? "running" : "done";
  const label = `<div class="step-label${running ? " shimmer-text" : ""}">${esc(st.label || "Working")}</div>`;
  const retry = running && st.wait_until ? `<button class="retry-now" data-retry>Retry now</button>` : "";
  const detail = st.detail || retry ? `<div class="step-detail${st.mono ? " mono" : ""}" title="${esc(st.detail || "")}">${esc(st.detail || "")}${retry}</div>` : "";
  return `<div class="step ${cls}" data-step="${esc(st.id)}"><div class="step-ico">${stepIcon(st)}</div><div class="step-body">${label}${detail}${sourcesHtml(st.sources)}</div></div>`;
}

/* a question the agent asked (ask_user): a line in the trail; the card itself
   sits over the composer while it waits (renderAsk) */
function questionStepHtml(st, live) {
  const waiting = live && st.status === "waiting";
  const q = (st.questions || [])[0]?.question || st.label || "A question";
  const ans = st.answer ? window.PromptKit?.answerSummary(st, st.answer) : "";
  return `<div class="step ${waiting ? "running" : "done"}" data-step="${esc(st.id)}"><div class="step-ico">${icon("help")}</div><div class="step-body">
    <div class="step-label${waiting ? " shimmer-text" : ""}">${waiting ? "Waiting for your answer" : "Asked you"}</div>
    <div class="step-detail" title="${esc(q)}">${esc(q)}${ans ? ` · <span class="step-answer">${esc(ans)}</span>` : ""}</div></div></div>`;
}
let askShownId = "";
function renderAsk() {
  const slot = $("chat-ask");
  if (!slot) return;
  const p = S.view === "chat" ? S.pending.get(S.chatId) : null;
  const st = p && (p.steps || []).find((x) => x.kind === "question" && x.status === "waiting");
  if (!st) { if (askShownId) { slot.innerHTML = ""; askShownId = ""; } return; }
  if (askShownId === st.id) return;
  askShownId = st.id;
  const chatId = S.chatId;
  const reply = (value) => { wsSend({ type: "step_response", chat_id: chatId, step_id: st.id, value }); slot.innerHTML = ""; askShownId = ""; };
  slot.innerHTML = "";
  slot.appendChild(PromptKit.askCard({ title: st.title, questions: st.questions || [] }, {
    who: "CantoWork", md: renderMarkdown,
    onSubmit: (answer) => reply(answer), onSkip: () => reply({ skipped: true }),
  }));
  scrollThread(true);
}

/* connect-an-app and approve-a-paid-action cards */
function requestCard(chatId, st, live) {
  const d = document.createElement("div");
  const app = st.app || {};
  const local = cardUi.get(st.id);
  // a parked approval (core/approvals.py) stays answerable after its turn ended
  const waiting = (live || st.parked) && st.status === "waiting";
  const isConnect = st.kind === "connect";
  d.className = "req-card" + (waiting ? "" : " resolved");
  d.dataset.step = st.id;
  d._st = st;
  const logo = app.logo ? `<img src="${esc(app.logo)}" alt="">` : icon(st.icon === "shield" ? "shield" : "puzzle");
  const eyebrow = isConnect ? (st.optional ? "Suggestion" : "Needed for this task") : "Needs your approval";
  if (!waiting) {
    const o = st.outcome || (st.status === "error" ? "failed" : "done");
    const text = isConnect
      ? { connected: `${app.name} connected`, dismissed: `Skipped connecting ${app.name}`, failed: `${app.name} wasn't connected` }[o] || `Connect ${app.name}`
      : { allowed: `Approved · ${st.label}`, denied: `Declined · ${st.label}`, expired: `Not answered · ${st.label}` }[o] || st.label;
    d.innerHTML = `<div class="req-head"><span class="req-logo">${logo}</span><div class="req-title"><b>${esc(text)}</b>${st.detail && o === "failed" ? `<small>${esc(st.detail)}</small>` : ""}</div></div>`;
    return d;
  }
  if (isConnect) {
    d.innerHTML = `<div class="req-head"><span class="req-logo">${logo}</span><div class="req-title"><b>Connect ${esc(app.name)}</b><small>${eyebrow}</small></div></div>
      <p class="req-text">${esc(st.reason || "")}</p>
      ${local === "connecting"
        ? `<div class="req-state"><span class="spin"></span><span>Finish signing in to ${esc(app.name)} in your browser…</span><button class="link" data-act="cancel">Cancel</button></div>`
        : `<div class="req-actions"><button class="btn btn-ghost" data-act="dismiss">Not now</button><button class="btn btn-primary" data-act="connect">${icon("external", "sm")}Connect ${esc(app.name)}</button></div>`}`;
  } else {
    d.innerHTML = `<div class="req-head"><span class="req-logo">${logo}</span><div class="req-title"><b>${esc(st.label)}</b><small>${st.parked && !live ? "Waiting for your OK · the task carries on when you answer" : eyebrow}</small></div></div>
      <p class="req-text">${esc(st.reason || "This action may cost money or use paid credits.")}</p>
      ${st.detail ? `<div class="req-detail">${esc(st.detail)}</div>` : ""}
      <div class="req-actions"><button class="btn btn-ghost" data-act="deny">Deny</button>${st.offer_full ? `<button class="btn btn-secondary" data-act="allow_all" title="Turns on Full access: CantoWork stops asking before sensitive actions. Change it any time in Settings › General.">Always allow</button>` : ""}<button class="btn btn-primary" data-act="allow">Allow</button></div>
      ${st.offer_full ? `<p class="req-foot">“Always allow” turns on Full access, so long tasks never stop to ask. You can turn it off in Settings › General.</p>` : ""}`;
  }
  d.querySelectorAll("[data-act]").forEach((b) => b.onclick = () => onCardAction(chatId, st, b.dataset.act));
  return d;
}
async function onCardAction(chatId, st, act) {
  const reply = (value) => wsSend({ type: "step_response", chat_id: chatId, step_id: st.id, value });
  const slug = st.app?.slug;
  if (act === "connect") {
    cardUi.set(st.id, "connecting");
    renderTurn(chatId);
    reply("connect");
    try {
      const r = await api(`/api/plugins/${encodeURIComponent(slug)}/connect`, { method: "POST", body: "{}", timeout: 30000 });
      if (r.error) throw new Error(r.error);
    } catch (e) {
      cardUi.delete(st.id);
      renderTurn(chatId);
      toast(`Couldn't start connecting ${st.app?.name || "the app"}${e.message && !/^\d+$/.test(e.message) ? ": " + e.message : ""}`, true);
    }
  } else if (act === "cancel") {
    cardUi.delete(st.id);
    api(`/api/plugins/${encodeURIComponent(slug)}/cancel`, { method: "POST", body: "{}" }).catch(() => {});
  } else {
    reply(act);           // dismiss · allow · allow_all · deny
    if (act === "allow_all") toast("Full access is on — CantoWork won't stop to ask. Turn it off in Settings › General.");
  }
}

/* a suggestion that never holds up the task (e.g. turn on notifications) */
function suggestCard(st) {
  if (st.topic !== "notify") return null;
  const needApp = st.need === "app" || st.need === "both";
  const needWin = st.need === "windows" || st.need === "both";
  const appOn = prefs.get("notify", true);
  if (cardUi.get(st.id) === "dismissed" || (appOn && !needWin)) return null;
  const d = document.createElement("div");
  d.className = "req-card suggest";
  const btns = [];
  if (needApp && !appOn) btns.push(`<button class="btn btn-primary" data-act="app">${icon("bell", "sm")}Turn on notifications</button>`);
  if (needWin) btns.push(`<button class="btn ${needApp && !appOn ? "btn-secondary" : "btn-primary"}" data-act="win">${icon("external", "sm")}Open Windows settings</button>`);
  d.innerHTML = `<div class="req-head"><span class="req-logo">${icon("bell")}</span><div class="req-title"><b>${esc(st.label)}</b><small>Suggestion · CantoWork keeps working either way</small></div></div>
    <p class="req-text">${esc(st.reason || "")}${needWin ? " Windows is blocking CantoWork's notifications right now: switch CantoWork on under Notifications." : ""}</p>
    <div class="req-actions"><button class="btn btn-ghost" data-act="dismiss">Not now</button>${btns.join("")}</div>`;
  d.querySelectorAll("[data-act]").forEach((b) => b.onclick = () => {
    const act = b.dataset.act;
    if (act === "app") {
      prefs.set("notify", true);
      wsSend({ type: "notify_pref", enabled: true });
      toast("Desktop notifications are on");
      if (!needWin) cardUi.set(st.id, "dismissed");
    } else if (act === "win") {
      wsSend({ type: "notify_windows_settings" });
      cardUi.set(st.id, "dismissed");
    } else cardUi.set(st.id, "dismissed");
    const next = suggestCard(st);       // e.g. app switch done, Windows still to fix
    if (next) d.replaceWith(next); else d.remove();
  });
  return d;
}

/* the whole activity block for a turn (live) or a saved reply (done) */
function activityBlock(chatId, turn, live) {
  const wrap = document.createElement("div");
  wrap.className = "act" + (live ? "" : " done") + (turn.open ? " open" : "");
  const steps = turn.steps || [];
  if (!live) {
    const secs = turn.duration ?? 0;
    const n = steps.filter((s) => s.kind !== "note").length;
    wrap.innerHTML = `<button class="act-sum" title="${n} step${n === 1 ? "" : "s"}">Worked for ${fmtDuration(secs)}${icon("chevRight", "sm chev")}</button>`;
    wrap.firstChild.onclick = () => { turn.open = !turn.open; wrap.classList.toggle("open", !!turn.open); };
  }
  const list = document.createElement("div");
  list.className = "act-steps";
  for (const st of steps) {
    if (!live && st.kind === "approval" && st.parked && st.status === "waiting") continue;   // shown below
    if (st.kind === "connect" || st.kind === "approval") list.appendChild(requestCard(chatId, st, live));
    else if (st.kind === "suggest") { const c = suggestCard(st); if (c) list.appendChild(c); }
    else if (st.kind === "question") list.insertAdjacentHTML("beforeend", questionStepHtml(st, live));
    else list.insertAdjacentHTML("beforeend", stepHtml(st, live));
  }
  list.querySelectorAll("[data-retry]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); b.disabled = true; wsSend({ type: "retry_now", chat_id: chatId }); });
  wrap.appendChild(list);
  // a parked approval (core/approvals.py) stays in view below the folded trail, ready to answer
  if (!live) for (const st of steps) {
    if (st.kind === "approval" && st.parked && st.status === "waiting") wrap.appendChild(requestCard(chatId, st, false));
  }
  if (live) {
    const busy = steps.some((s) => s.status === "running" || s.status === "waiting");
    if (!busy && !turn.draft) {
      wrap.insertAdjacentHTML("beforeend", `<div class="act-thinking"><span class="shimmer-text">Thinking</span></div>`);
    }
  }
  return wrap;
}
function allSources(steps) {
  const seen = new Set(), out = [];
  for (const s of steps || []) for (const src of s.sources || []) if (!seen.has(src.url)) { seen.add(src.url); out.push(src); }
  return out;
}

function renderPending(chatId) {
  const p = S.pending.get(chatId);
  const { div, content } = assistantShell(p.started);
  div.id = "pending-msg";
  if (p.persistent) content.appendChild(persistentBar(chatId, p.persistent));
  content.appendChild(activityBlock(chatId, p, true));
  const draft = document.createElement("div");
  draft.className = "md caret";
  draft.id = "pending-draft";
  draft.innerHTML = p.draft ? renderMarkdown(p.draft) : "";
  if (!p.draft) draft.classList.add("hidden");
  content.appendChild(draft);
  return div;
}
function renderTurn(chatId) {
  renderAsk();
  if (S.view !== "chat" || S.chatId !== chatId || !S.pending.has(chatId)) return;
  const old = $("pending-msg");
  const fresh = renderPending(chatId);
  fresh.style.animation = "none";
  if (old) old.replaceWith(fresh); else $("thread-inner").appendChild(fresh);
  scrollThread();
}
let renderQueued = new Set();
function queueRender(chatId) {
  if (renderQueued.has(chatId)) return;
  renderQueued.add(chatId);
  requestAnimationFrame(() => { renderQueued.delete(chatId); renderTurn(chatId); });
}
function ensurePending(chatId, started) {
  if (!S.pending.has(chatId)) {
    S.pending.set(chatId, { steps: [], draft: "", started: started || Date.now() / 1000, open: false });
    renderChatList();
  }
  return S.pending.get(chatId);
}
/* Persistent mode status above the running turn: ∞ working / sleeping / idle + Put to sleep */
function persistentBar(chatId, ps) {
  const bar = document.createElement("div");
  bar.className = "persist-bar " + (ps.state || "working");
  const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const text = ps.state === "sleeping" && ps.until ? `Sleeping until ${clock(ps.until)}`
    : ps.state === "idle" ? "Idle, will pick up when something changes"
    : ps.state === "ended" ? "Wrapping up" : "Working";
  bar.innerHTML = `<span class="pb-inf" aria-hidden="true">∞</span><b>Persistent</b><span class="pb-state"></span>
    <span class="pb-left"></span><button class="pb-sleep" title="Finish the step in hand, wrap up and stop">Put to sleep</button>`;
  bar.querySelector(".pb-state").textContent = text;
  if (ps.deadline) bar.querySelector(".pb-left").textContent = ps.renews ? "until you stop it" : `until ${clock(ps.deadline)}`;
  bar.querySelector(".pb-sleep").onclick = (e) => {
    e.stopPropagation();
    e.currentTarget.disabled = true;
    e.currentTarget.textContent = "Wrapping up…";
    wsSend({ type: "persistent_stop", chat_id: chatId });
  };
  return bar;
}
function onPersistent(msg) {
  const id = msg.chat_id;
  if (!id || staleTurnEvent(msg)) return;
  const p = ensurePending(id);
  p.persistent = { state: msg.state, until: msg.until, deadline: msg.deadline, renews: msg.renews, budget: msg.budget };
  queueRender(id);
}
function onTurnEvent(msg) {
  const id = msg.chat_id;
  if (!id) return;
  if (msg.op === "start") {
    const t = msg.turn || {};
    const p = ensurePending(id, t.started);
    Object.assign(p, { id: t.id, started: t.started || p.started, steps: t.steps || [], draft: t.draft || "" });
    if (t.persistent) p.persistent = t.persistent;
    if (S.view === "chat" && S.chatId === id && !$("pending-msg")) {
      $("thread-inner").querySelector(".thread-empty")?.remove();
    }
    queueRender(id);
  } else if (msg.op === "end") {
    endTurn(msg.id);
    // the reply normally arrives first; if it didn't (error), reload the chat
    if (S.pending.has(id)) setTimeout(() => { if (S.pending.has(id)) finishFromServer(id); }, 1200);
  }
}
function endTurn(turnId) {
  if (!turnId) return;
  S.endedTurns.add(turnId);
  if (S.endedTurns.size > 200) S.endedTurns.delete(S.endedTurns.values().next().value);
}
/* an event from a turn that already ended (e.g. the "Declined" update of an
   approval card that Stop cancelled) must not bring back a "Thinking" bubble */
function staleTurnEvent(msg) {
  return !!(msg.turn_id && S.endedTurns.has(msg.turn_id));
}
/* Stop: cancel the chat's turn now. If the core doesn't confirm quickly,
   end the turn on screen anyway so the chat is usable again. */
function stopChat(chatId) {
  if (!chatId) return;
  wsSend({ type: "stop", chat_id: chatId });
  toast("Stopping…");
  const turnId = S.pending.get(chatId)?.id;
  setTimeout(() => {
    const p = S.pending.get(chatId);
    if (p && (!turnId || p.id === turnId)) { endTurn(p.id); finishFromServer(chatId); }
  }, 4000);
}
function onActivity(msg) {
  const id = msg.chat_id, st = msg.step;
  if (!id || !st) return;
  if (staleTurnEvent(msg)) return;
  window.SideChat?.onEvent(msg);
  const p = ensurePending(id);
  const i = p.steps.findIndex((x) => x.id === st.id);
  if (i >= 0) p.steps[i] = st; else p.steps.push(st);
  if (st.status !== "waiting") cardUi.delete(st.id);
  if ((st.kind === "connect" || st.kind === "approval" || st.kind === "question") && st.status === "waiting" && !(S.view === "chat" && S.chatId === id)) {
    const title = (S.allChats.length ? S.allChats : S.chats).find((c) => c.id === id)?.title || "a chat";
    toast(st.kind === "connect" ? `CantoWork needs ${st.app?.name || "an app"} connected in “${title}”`
      : st.kind === "question" ? `CantoWork has a question for you in “${title}”` : `CantoWork needs your approval in “${title}”`, false, () => go("#/chat/" + id));
  }
  queueRender(id);
}
function onDraft(msg) {
  const id = msg.chat_id;
  if (!id) return;
  if (staleTurnEvent(msg)) return;
  window.SideChat?.onEvent(msg);
  window.VoiceMode?.onDraft(msg);
  const p = ensurePending(id);
  if (msg.reset) { p.draft = ""; queueRender(id); return; }
  const first = !p.draft;
  p.draft += String(msg.delta || "");
  if (S.view !== "chat" || S.chatId !== id) return;
  const d = $("pending-draft");
  if (!d || first) { queueRender(id); return; }
  d.classList.remove("hidden");
  d.innerHTML = renderMarkdown(p.draft);
  scrollThread();
}
function onTurns(msg) {
  const live = new Map((msg.turns || []).map((t) => [t.chat_id, t]));
  for (const [id, t] of live) {
    const p = ensurePending(id, t.started);
    Object.assign(p, { id: t.id, started: t.started, steps: t.steps || [], draft: t.draft || "" });
    if (t.persistent) p.persistent = t.persistent;
    queueRender(id);
  }
  // anything we thought was running but the core no longer has finished meanwhile
  for (const id of [...S.pending.keys()]) if (!live.has(id) && !S.sendingIds.has(id)) finishFromServer(id);
  renderChatList();
}
async function finishFromServer(id) {
  S.pending.delete(id);
  renderChatList();
  if (S.view === "chat" && S.chatId === id) {
    try {
      const c = await api(`/api/chats/${id}`);
      if (S.chatId === c.id) { S.chat = c; renderThread(); }
    } catch { $("pending-msg")?.remove(); }
  }
  refreshChats();
}

async function sendMessage(text, opts = {}) {
  if (!S.online) { toast("The CantoWork core isn't connected yet — hang on a moment.", true); return; }
  const atts = opts.attachments || [];
  // /persistent [task]: switch Persistent mode (∞) on or off; with a task, send it in Persistent mode
  const pm = !opts.chatId && String(text).match(/^\s*\/persistent\b\s*([\s\S]*)$/i);
  if (pm) {
    if (!pm[1].trim()) { togglePersistent(); return; }
    if (S.effort !== "persistent") togglePersistent();
    text = pm[1].trim();
  }
  if (!atts.length && !opts.quote && !opts.voice && !opts.chatId && await teamSend(text)) return;   // agent collaboration (collab.js)
  if (opts.chatId) return sendTo(opts.chatId, text, opts);    // a side chat
  let id = S.view === "chat" ? S.chatId : null;
  if (id && S.pending.has(id)) {
    // mid-turn steering: plain text goes to the running task, read at its next step
    if (!atts.length && !opts.quote && !opts.voice) return steerSend(id, text);
    // a Persistent task holds the chat for hours: files and quotes go to it too
    if (S.pending.get(id)?.persistent && !opts.voice) return steerSend(id, text, { attachments: atts, quote: opts.quote });
    toast("CantoWork is still working on your last message."); return;
  }
  if (!id) {
    try {
      const chat = await api("/api/chats", { method: "POST", body: "{}" });
      id = chat.id;
      S.chat = chat;
      S.chats.unshift({ id, title: "New chat", updated: chat.created, created: chat.created, pinned: false, count: 0, preview: "", space: chat.space || curSpace() });
      location.hash = "#/chat/" + id;   // route() → showChat (already loaded)
    } catch {
      toast("Couldn't start a new chat — is the core running?", true);
      return;
    }
  }
  const msg = { role: "user", kind: "text", content: text, ts: Date.now() / 1000 };
  const meta = {};
  if (atts.length) meta.attachments = atts;
  if (opts.quote) meta.quote = opts.quote;
  if (opts.voice) meta.voice = true;
  if (Object.keys(meta).length) msg.meta = meta;
  if (S.chat && S.chat.id === id) {
    S.chat.messages.push(msg);
    if (!S.chat.title) S.chat.title = text.slice(0, 56);
  }
  S.pending.set(id, { steps: [], draft: "", started: Date.now() / 1000, open: false });
  S.activeSend = id;
  // until the core confirms the turn, a sync must not treat it as finished
  S.sendingIds.add(id);
  setTimeout(() => S.sendingIds.delete(id), 15000);
  if (S.view === "chat" && S.chatId === id) {
    $("thread-inner").querySelector(".thread-empty")?.remove();
    $("thread-inner").appendChild(renderMessage(msg));
    $("thread-inner").appendChild(renderPending(id));
    scrollThread(true);
  }
  wsSend({ type: "user", content: text, chat_id: id, attachments: atts, quote: opts.quote || "", voice: !!opts.voice, ...effortFields(), mode: S.creator ? "creator" : "", ui: prefs.get("interactive", true) });
  setTimeout(refreshChats, 400);
  renderCrumb();
  return id;
}
/* a message for a chat whose task is running (core/sessions.py steering) */
function steerSend(id, text, opts = {}) {
  const msg = { role: "user", kind: "text", content: text, ts: Date.now() / 1000, meta: { steered: true } };
  if (opts.attachments?.length) msg.meta.attachments = opts.attachments;
  if (opts.quote) msg.meta.quote = opts.quote;
  if (S.chat && S.chat.id === id) S.chat.messages.push(msg);
  if (S.view === "chat" && S.chatId === id) {
    const inner = $("thread-inner");
    const pend = inner.querySelector("#pending-msg");
    const el = renderMessage(msg);
    if (pend && pend.parentNode === inner) inner.insertBefore(el, pend); else inner.appendChild(el);
    scrollThread(true);
  }
  wsSend({ type: "user", content: text, chat_id: id, attachments: opts.attachments || [], quote: opts.quote || "", voice: false, ...effortFields(), mode: "", ui: prefs.get("interactive", true) });
  return id;
}
/* send into a chat that isn't the open one (side chats) */
function sendTo(id, text, opts = {}) {
  S.pending.set(id, { steps: [], draft: "", started: Date.now() / 1000, open: false });
  S.sendingIds.add(id);
  setTimeout(() => S.sendingIds.delete(id), 15000);
  wsSend({ type: "user", content: text, chat_id: id, attachments: opts.attachments || [], quote: opts.quote || "", voice: !!opts.voice, ...effortFields(), mode: S.creator ? "creator" : "", ui: prefs.get("interactive", true) });
  window.SideChat?.onLocal(id, { role: "user", kind: "text", content: text, ts: Date.now() / 1000, meta: opts.quote ? { quote: opts.quote } : undefined });
  return id;
}

function onReply(msg) {
  const id = msg.chat_id || S.activeSend || null;
  endTurn(msg.turn_id);
  window.SideChat?.onEvent(msg);
  window.VoiceMode?.onReply(msg);
  if (window.SideChat?.owns(id)) { S.pending.delete(id); S.sendingIds.delete(id); renderChatList(); return; }
  if (id) { S.pending.delete(id); S.sendingIds.delete(id); }
  if (S.activeSend === id) S.activeSend = null;
  const m = { role: "assistant", kind: "text", content: String(msg.content || ""), ts: Date.now() / 1000 };
  if (msg.activity && (msg.activity.steps || []).length) m.meta = { activity: msg.activity };
  if (msg.files?.length) m.meta = { ...(m.meta || {}), files: msg.files };
  if (!id) {
    // proactive message (no chat): keep it in the open chat, else surface it
    if (S.view === "chat" && S.chat) { appendLocal(S.chat.id, m, true); }
    else toast(m.content.slice(0, 140));
    return;
  }
  if (S.view === "chat" && S.chatId === id && S.chat) {
    if (!S.chat.messages.some((x) => x.role === "assistant" && x.content === m.content && Math.abs((x.ts || 0) - m.ts) < 30)) {
      S.chat.messages.push(m);
    }
    const node = renderMessage(m);
    const pend = $("pending-msg");
    if (pend) pend.replaceWith(node); else $("thread-inner").appendChild(node);
    scrollThread();
    window.FilePanel?.onFreshReply(msg.files);
  } else {
    S.unread.add(id);
    const title = (S.allChats.length ? S.allChats : S.chats).find((c) => c.id === id)?.title || "your chat";
    toast(`Reply ready in “${title}”`, false, () => go("#/chat/" + id));
  }
  renderChatList();
  refreshChats();
}

/* add a message locally + persist it (media cards, voice, proactive notes) */
function appendLocal(chatId, m, persist) {
  if (S.chat && S.chat.id === chatId) {
    S.chat.messages.push(m);
    if (S.view === "chat" && S.chatId === chatId) {
      $("thread-inner").querySelector(".thread-empty")?.remove();
      const pend = $("pending-msg");
      const node = renderMessage(m);
      if (pend) pend.before(node); else $("thread-inner").appendChild(node);
      scrollThread();
    }
  }
  if (persist) {
    api(`/api/chats/${chatId}/messages`, { method: "POST", body: JSON.stringify({ role: m.role, kind: m.kind, content: m.content, meta: m.meta }) })
      .then(() => setTimeout(refreshChats, 200)).catch(() => {});
  }
}
/* where should an unprompted media/voice event land? */
async function targetChat(titleHint) {
  if (S.activeSend) return S.activeSend;
  if (S.view === "chat" && S.chatId) return S.chatId;
  try {
    const chat = await api("/api/chats", { method: "POST", body: JSON.stringify({ title: titleHint || "" }) });
    S.chats.unshift({ id: chat.id, title: chat.title || "New chat", updated: chat.created, created: chat.created, pinned: false, space: chat.space || curSpace() });
    if (S.view === "home") { S.chat = chat; location.hash = "#/chat/" + chat.id; }
    return chat.id;
  } catch { return null; }
}

/* media cards */
function imageCard(b64) {
  const d = document.createElement("div");
  d.className = "media-card";
  const src = b64.startsWith("data:") || b64.startsWith("http") || b64.startsWith("/") ? b64 : `data:image/png;base64,${b64}`;
  d.innerHTML = `<img alt="Screenshot from CantoWork">`;
  d.querySelector("img").src = src.startsWith("/") ? API + src : src;
  return d;
}
function videoCard(meta) {
  const d = document.createElement("div");
  d.className = "media-card";
  d.innerHTML = `<video controls preload="metadata" playsinline></video>
    <div class="mc-foot"><span class="mc-kind">${icon("video", "sm")}</span><b></b><small></small></div>`;
  d.querySelector("video").src = API + (meta.url || "");
  d.querySelector("b").textContent = meta.title || meta.filename || "Your video";
  d.querySelector("small").textContent = (meta.engine || "video").toUpperCase();
  const file = meta.filename || (meta.url || "").split("/api/videos/")[1];
  if (file) {
    const b = document.createElement("button");
    b.className = "btn btn-ghost btn-sm mc-export";
    b.textContent = "Open in editor";
    b.title = "Export as a DaVinci Resolve, Final Cut Pro or Premiere Pro project, with the clips, audio and graphics on separate tracks";
    b.onclick = async () => {
      b.disabled = true; b.textContent = "Exporting…";
      try {
        const r = await fetch(`${API}/api/videos/${encodeURIComponent(decodeURIComponent(file))}/export`, { method: "POST" });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.error || `Export failed (${r.status})`);
        toast(`Exported "${j.name}". The folder is open: import the .fcpxml in Resolve or Final Cut, or the .xml in Premiere.`);
        b.textContent = "Exported";
      } catch (e) {
        toast(String(e.message || e), true);
        b.textContent = "Open in editor";
      }
      b.disabled = false;
    };
    d.querySelector(".mc-foot small").remove();   // the button takes the engine label's place
    d.querySelector(".mc-foot").append(b);
  }
  return d;
}
function audioCard(meta) {
  const d = document.createElement("div");
  d.className = "media-card audio-card";
  d.innerHTML = `<div class="ac-top"><span class="ac-art">${icon("music")}</span><div><b></b><small></small></div></div><audio controls preload="metadata"></audio>`;
  d.querySelector("b").textContent = meta.title || meta.filename || "Your track";
  d.querySelector("small").textContent = "Audio";
  d.querySelector("audio").src = API + (meta.url || "");
  if (meta.lyrics) {
    const det = document.createElement("details");
    det.innerHTML = "<summary>Lyrics</summary><pre></pre>";
    det.querySelector("pre").textContent = meta.lyrics;
    d.appendChild(det);
  }
  return d;
}

/* ═══ MARKDOWN (small, safe: everything is escaped first) ════════════════ */
function inlineMd(s) {
  const codes = [];
  s = esc(s).replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return `\u0001${codes.length - 1}\u0001`; });
  s = s.replace(/\[([^\]]+)\]\((#\/chat\/[a-f0-9]{12})\)/g, '<a class="chat-ref" href="$2">$1</a>');   // a past chat (search_chats)
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:!?'"])/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_]+)__/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>").replace(/(^|[^_\w])_([^_\n]+)_(?!\w)/g, "$1<em>$2</em>");
  s = s.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  return s.replace(/\u0001(\d+)\u0001/g, (_, i) => `<code>${codes[+i]}</code>`);
}
/* free reasoning models leak <think> blocks (sometimes cut off mid-thought) */
function stripThink(s) {
  return String(s || "").replace(/<(think|thinking|thought|reasoning)>[\s\S]*?<\/\1>/gi, "")
    .replace(/<(think|thinking|thought|reasoning)>[\s\S]*$/i, "").replace(/^\s+/, "");
}
function renderMarkdown(src) {
  const blocks = [];
  src = stripThink(src).replace(/\r\n/g, "\n").replace(/```([\w+#.-]*)[^\n]*\n([\s\S]*?)(```|$)/g, (_, lang, code, end) => {
    blocks.push({ lang, code: code.replace(/\n$/, ""), closed: !!end });
    return `\n\u0000${blocks.length - 1}\u0000\n`;
  });
  const lines = src.split("\n");
  const out = [];
  let para = [], list = null, quote = [];
  const flushPara = () => { if (para.length) { out.push(`<p>${para.map(inlineMd).join("<br>")}</p>`); para = []; } };
  const flushList = () => { if (list) { out.push(`<${list.type}>${list.items.map((i) => `<li>${inlineMd(i)}</li>`).join("")}</${list.type}>`); list = null; } };
  const flushQuote = () => { if (quote.length) { out.push(`<blockquote>${quote.map(inlineMd).join("<br>")}</blockquote>`); quote = []; } };
  const flushAll = () => { flushPara(); flushList(); flushQuote(); };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    let m;
    if ((m = line.match(/^\u0000(\d+)\u0000$/))) {
      flushAll();
      const b = blocks[+m[1]];
      // interactive answers (canto-blocks.js); off in Settings → shown as plain text
      if (window.CantoBlocks?.isLang(b.lang)) {
        if (prefs.get("interactive", true)) out.push(CantoBlocks.slot(b.code, b.closed));
        else { const t = CantoBlocks.toText("```canto-ui\n" + b.code + "\n```"); if (t) out.push(`<p>${esc(t).replace(/\n/g, "<br>")}</p>`); }
        continue;
      }
      out.push(`<div class="codeblock"><div class="codeblock-head">${esc(b.lang || "code")}<button data-copy="${+m[1]}">${icon("copy", "sm")}Copy</button></div><pre><code>${esc(b.code)}</code></pre></div>`);
      continue;
    }
    if (!line.trim()) { flushAll(); continue; }
    if ((m = line.match(/^(#{1,4})\s+(.*)$/))) { flushAll(); out.push(`<h${m[1].length}>${inlineMd(m[2])}</h${m[1].length}>`); continue; }
    if (/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(line)) { flushAll(); out.push("<hr>"); continue; }
    if ((m = line.match(/^>\s?(.*)$/))) { flushPara(); flushList(); quote.push(m[1]); continue; }
    if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1] || "")) {
      flushAll();
      const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const head = cells(line);
      i++;
      const rows = [];
      while (i + 1 < lines.length && /^\s*\|.*\|\s*$/.test(lines[i + 1])) rows.push(cells(lines[++i]));
      out.push(`<table><thead><tr>${head.map((c) => `<th>${inlineMd(c)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${inlineMd(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      continue;
    }
    if ((m = line.match(/^\s*[-*+•]\s+(.*)$/)) || (m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
      const type = /^\s*\d/.test(line) ? "ol" : "ul";
      flushPara(); flushQuote();
      if (list && list.type !== type) flushList();
      if (!list) list = { type, items: [] };
      list.items.push(m[1]);
      continue;
    }
    if (list && /^\s{2,}\S/.test(line)) { list.items[list.items.length - 1] += " " + line.trim(); continue; }
    flushList(); flushQuote();
    para.push(line);
  }
  flushAll();
  const html = out.join("");
  return html.replace(/data-copy="(\d+)"/g, (_, i) => `data-copy-text="${esc(blocks[+i].code)}"`);
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-copy-text]");
  if (b) copyText(b.getAttribute("data-copy-text"), b);
});

/* ═══ MODULES ════════════════════════════════════════════════════════════ */
function openModule(page, query = "") {
  if (prefs.get("popout", false) && (MODULES[page] || PRODUCTS[page])) { popOut(page, query); return; }
  go(`#/m/${page}${query ? "/" + query : ""}`);
}
function moduleUrl(page, query) {
  const q = new URLSearchParams(query || "");
  q.set("embed", "1");
  return `${API}/hud/${page}.html?${q.toString()}`;
}
function showModule(page, query = "") {
  S.module = page;
  setView("module");
  const m = pageInfo(page);
  const host = $("frame-host");
  host.classList.remove("dark");  // every tool page is light now
  releaseLiveFrames(page);
  let f = S.frames.get(page);
  if (f && query && f.dataset.query !== query) { f.remove(); S.frames.delete(page); f = null; }
  if (!f) {
    f = document.createElement("iframe");
    f.title = m.title;
    f.dataset.query = query;
    f.allow = "camera; microphone; autoplay; clipboard-read; clipboard-write; fullscreen";
    const loading = $("frame-loading");
    loading.querySelector(".mascot").dataset.mascot = m.group === "vision" ? "pixel" : m.group === "studio" ? "tempo" : "echo";
    window.CantoCrew?.render(loading.querySelector(".mascot"));
    $("frame-loading-text").textContent = `Opening ${m.title}…`;
    loading.classList.remove("gone");
    f.onload = () => loading.classList.add("gone");
    f.src = moduleUrl(page, query);
    host.appendChild(f);
    S.frames.set(page, f);
  } else {
    $("frame-loading").classList.add("gone");
  }
  host.querySelectorAll("iframe").forEach((x) => x.classList.toggle("on", x === f));
  renderCrumb();
  renderNavState();
}
/* camera-based tools hold the webcam; drop them when they're not on screen */
function releaseLiveFrames(keep) {
  for (const [p, f] of S.frames) {
    if (p !== keep && pageInfo(p)?.live) { f.remove(); S.frames.delete(p); }
  }
}
function closeModule(page) {
  const f = S.frames.get(page);
  if (f) { f.remove(); S.frames.delete(page); }
  if (S.view === "module" && S.module === page) go("#/home");
  renderNavState();
}
function reloadModule(page) {
  const f = S.frames.get(page);
  if (!f) return;
  $("frame-loading").classList.remove("gone");
  f.src = moduleUrl(page, f.dataset.query);
}
async function popOut(page, query = "") {
  if (window.pywebview?.api?.open_page) {
    try {
      const ok = await window.pywebview.api.open_page(page, query || "");
      if (ok !== false) {
        const f = S.frames.get(page);
        if (f && S.view === "module" && S.module === page) { f.remove(); S.frames.delete(page); go("#/home"); }
        return;
      }
    } catch { /* fall through */ }
  }
  window.open(`${API}/hud/${page}.html${query ? "?" + query : ""}`, "_blank", "width=1200,height=800");
}

/* ═══ SETTINGS ═══════════════════════════════════════════════════════════ */
const SET_TABS = [
  ["general", "General", "settings"], ["models", "Model", "layers"], ["providers", "Providers & keys", "key"], ["setup", "Set up", "settings"], ["wallet", "Wallet", "key"],
  ["inbox", "Canto's inbox", "mail"], ["memory", "Memory", "memory"], ["history", "Run history", "history"], ["voice", "Voice", "volume"], ["pet", "Pet", "paw"], ["system", "System", "activity"],
  ["troubleshoot", "Troubleshoot", "help"], ["developer", "Developer", "terminal"], ["about", "About", "info"],
];
function buildSettings() {
  const nav = $("set-nav");
  for (const [id, label, ic] of SET_TABS) {
    const b = document.createElement("button");
    b.className = "nav-item";
    b.dataset.tab = id;
    b.innerHTML = `${icon(ic)}<span>${label}</span>`;
    b.onclick = () => go("#/settings/" + id);
    nav.appendChild(b);
  }
  document.querySelectorAll("[data-theme-opt]").forEach((b) => b.onclick = () => setTheme(b.dataset.themeOpt));
  $("sw-crew").onclick = () => { prefs.set("crew", !prefs.get("crew", true)); applyCrewPref(); };
  $("sw-pet").onclick = () => window.CantoPet?.toggle().then(renderSettingsState).catch((err) => toast(err.message, true));
  $("sw-pet-speak").onclick = () => window.CantoPet?.setSpeak(!(window.CantoPet.state().speak !== false)).then(renderSettingsState);
  window.CantoPet?.onChange(() => { if (S.view === "settings") renderSettingsState(); });
  $("sw-popout").onclick = () => { prefs.set("popout", !prefs.get("popout", false)); renderSettingsState(); };
  $("sw-interactive").onclick = () => {
    prefs.set("interactive", !prefs.get("interactive", true));
    renderSettingsState();
  };
  // Start with Windows (desktop app only — cantowork.py / utils/autostart.py)
  const nat = () => window.pywebview && window.pywebview.api;
  const paintAutostart = async () => {
    const row = $("row-autostart");
    if (!row || !nat()?.autostart_get) return;
    row.classList.remove("hidden");
    try { $("sw-autostart").classList.toggle("on", !!(await nat().autostart_get())); } catch { /* ignore */ }
  };
  $("sw-autostart").onclick = async () => {
    const want = !$("sw-autostart").classList.contains("on");
    try {
      const on = await nat().autostart_set(want);
      $("sw-autostart").classList.toggle("on", !!on);
      toast(on ? "CantoWork will start in the background when you sign in to Windows." : "CantoWork won't start with Windows.");
    } catch { toast("Couldn't change that setting.", true); }
  };
  if (nat()) paintAutostart(); else window.addEventListener("pywebviewready", paintAutostart, { once: true });
  $("sw-notify").onclick = () => {
    prefs.set("notify", !prefs.get("notify", true));
    wsSend({ type: "notify_pref", enabled: prefs.get("notify", true) });
    renderSettingsState();
  };
  $("sw-full").onclick = async () => {
    const want = !S.fullAccess;
    if (want && !(await askFullAccess())) return;
    try {
      const r = await api("/api/permissions", { method: "POST", body: JSON.stringify({ full_access: want }) });
      S.fullAccess = !!r.full_access;
      toast(S.fullAccess ? "Full access is on" : "Full access is off — CantoWork will ask first");
    } catch (err) { toast(err.message, true); }
    renderSettingsState();
  };
  $("sw-smart").onclick = async () => {
    try {
      const r = await api("/api/permissions", { method: "POST", body: JSON.stringify({ smart_approvals: !S.smartApprovals }) });
      S.smartApprovals = !!r.smart_approvals;
      toast(S.smartApprovals ? "Canto now decides low-risk actions itself" : "Canto will ask before every sensitive action");
    } catch (err) { toast(err.message, true); }
    renderSettingsState();
  };
  $("notify-test").onclick = (e) => {
    e.preventDefault();
    if (!prefs.get("notify", true)) { toast("Turn desktop notifications on first."); return; }
    wsSend({ type: "notify_test" });
  };
  $("sw-mic").onclick = toggleMic;
  // Phone (WhatsApp): approvals, questions and finished tasks (core/phone_relay.py)
  document.querySelectorAll("[data-phone-mode]").forEach((b) => b.onclick = () => savePhone({ mode: b.dataset.phoneMode }));
  $("sw-phone-done").onclick = () => savePhone({ done_updates: !S.phone?.done_updates });
  $("phone-test").onclick = async (e) => {
    e.preventDefault();
    try {
      const r = await fetch(`${API}/api/phone-relay/test`, { method: "POST" });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) throw new Error(j.error || "Couldn't send the test");
      toast("Sent a test to your WhatsApp \"Message yourself\" chat.");
    } catch (err) { toast(err.message, true); }
  };
}
async function loadPhone() {
  try { S.phone = await api("/api/phone-relay"); } catch { S.phone = null; }
  renderPhone();
}
async function savePhone(change) {
  try { S.phone = await api("/api/phone-relay", { method: "POST", body: JSON.stringify(change) }); }
  catch (err) { toast(err.message, true); }
  renderPhone();
}
function renderPhone() {
  const p = S.phone || { mode: "away", done_updates: true, whatsapp: false };
  document.querySelectorAll("[data-phone-mode]").forEach((b) => b.classList.toggle("on", b.dataset.phoneMode === p.mode));
  $("sw-phone-done").classList.toggle("on", !!p.done_updates && p.mode !== "off");
  $("sw-phone-done").disabled = p.mode === "off";
  $("phone-done-row").classList.toggle("dim", p.mode === "off");
  const base = 'Approvals and questions go to your WhatsApp "Message yourself" chat, and you answer there: <i>YES 482</i>, <i>NO 482</i>, or a number. Reply <i>STATUS</i> any time to see what CantoWork is doing.';
  $("phone-detail").innerHTML = p.whatsapp ? base
    : base + ' <span style="color:var(--amber)">WhatsApp isn\'t connected yet.</span> <a href="#" id="phone-connect">Connect it</a>';
  const c = $("phone-connect"); if (c) c.onclick = (e) => { e.preventDefault(); openModule("connectors"); };
}
let petPickerMounted = false;
function showSettings(tab) {
  if (tab === "pet" && !petPickerMounted && window.CantoPet) { petPickerMounted = true; window.CantoPet.mountPicker($("pet-picker")); }
  if (tab === "pet") cpLoad();
  setView("settings");
  if (!SET_TABS.some((t) => t[0] === tab)) tab = "general";
  document.querySelectorAll("#set-nav .nav-item").forEach((n) => n.classList.toggle("on", n.dataset.tab === tab));
  document.querySelectorAll(".set-panel").forEach((p) => p.classList.toggle("on", p.dataset.panel === tab));
  if (tab === "providers" && !$("providers-frame").src) $("providers-frame").src = `${API}/hud/providers.html?embed=1`;
  if (tab === "history") {      // what CantoWork changed, with undo (reloads so it's current)
    const f = $("history-frame");
    if (!f.src) f.src = `${API}/hud/history.html?embed=1&in=settings`;
    else try { f.contentWindow?.postMessage({ type: "cw:refresh" }, "*"); } catch { /* ignore */ }
  }
  for (const [t, page] of [["setup", "setup.html"], ["wallet", "wallet.html"]]) {   // core/setup_catalog.py, core/wallet.py
    if (tab !== t) continue;
    const f = $(`${t}-frame`);
    if (!f.src) f.src = `${API}/hud/${page}?embed=1&in=settings`;
    else try { f.contentWindow?.postMessage({ type: "cw:refresh" }, "*"); } catch { /* ignore */ }
  }
  if (tab === "inbox") {        // Canto's own email address (core/canto_inbox.py)
    const f = $("inbox-frame");
    if (!f.src) f.src = `${API}/hud/inbox.html?embed=1&in=settings`;
    else try { f.contentWindow?.postMessage({ type: "cw:refresh" }, "*"); } catch { /* ignore */ }
  }
  if (tab === "memory") {       // one memory across everything (core/knowledge.py)
    const f = $("memory-frame");
    if (!f.src) f.src = `${API}/hud/memory.html?embed=1&in=settings`;
    else try { f.contentWindow?.postMessage({ type: "cw:refresh" }, "*"); } catch { /* ignore */ }
  }
  if (tab === "models") loadModels();
  if (tab === "voice") loadVoice();
  if (tab === "general") {
    loadPhone();
    $("import-open").onclick = () => window.ChatImport?.open();
    $("export-go").onclick = (e) => window.ChatImport?.exportAll(e.currentTarget);
    window.ChatImport?.renderHistory($("import-history"));
  }
  window.CantoSupport?.onTab(tab);
  renderSettingsState();
  renderCrumb();
  pollStatsIfVisible();
}
function renderSettingsState() {
  const pref = themePref();
  document.querySelectorAll("[data-theme-opt]").forEach((b) => b.classList.toggle("on", b.dataset.themeOpt === pref));
  $("sw-crew").classList.toggle("on", prefs.get("crew", true));
  $("sw-popout").classList.toggle("on", prefs.get("popout", false));
  $("sw-notify").classList.toggle("on", prefs.get("notify", true));
  $("sw-interactive").classList.toggle("on", prefs.get("interactive", true));
  $("sw-full").classList.toggle("on", !!S.fullAccess);
  $("sw-smart").classList.toggle("on", !!S.smartApprovals);
  $("sw-smart").disabled = !!S.fullAccess;
  $("sw-mic").classList.toggle("on", S.voice.enabled && !S.voice.muted);
  $("sw-mic").disabled = !S.voice.enabled;
  $("voice-detail").textContent = !S.voice.enabled
    ? "Voice isn't running in this session. Start CantoWork without --no-voice to talk to it."
    : S.voice.muted ? "Muted — CantoWork isn't listening." : "Listening — just start talking.";
  const ps = window.CantoPet?.state() || {};
  $("sw-pet").classList.toggle("on", !!ps.visible);
  $("sw-pet-speak").classList.toggle("on", ps.speak !== false);
  $("about-version").textContent = S.version ? `Version ${S.version}` : "Version —";
  $("about-user").textContent = S.user || "Not signed in";
  renderModelList();
}
/* stored raw (not JSON) — tool pages and the pre-paint script read it too */
function themePref() {
  try { return localStorage.getItem("cw:theme") || "light"; } catch { return "light"; }
}
function setTheme(pref) {
  try { localStorage.setItem("cw:theme", pref); } catch { /* storage blocked */ }
  applyTheme();
  renderSettingsState();
}
function applyTheme() {
  const pref = themePref();
  const dark = pref === "dark" || (pref === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  // tell embedded workspace pages so they can follow
  for (const f of [...S.frames.values(), $("providers-frame"), $("history-frame"), $("inbox-frame"), $("memory-frame")]) {
    try { f.contentWindow?.postMessage({ type: "cw:theme", dark }, "*"); } catch { /* ignore */ }
  }
}
function applyCrewPref() {
  const on = prefs.get("crew", true);
  $("home-crew").classList.toggle("hidden", !on);
  $("crew-name").classList.toggle("hidden", !on);
  renderSettingsState();
  if (S.view === "chat") renderThread();
}

/* first run: nobody can chat until a provider key exists */
async function checkSetup() {
  let needs = false;
  try {
    const r = await api("/api/providers", { timeout: 4000 });
    needs = !(r.providers || []).some((p) => p.has_key || !p.is_default);
  } catch { return; }
  $("setup-callout").classList.toggle("hidden", !needs);
}

/* models */
async function loadModels() {
  try {
    const r = await api("/api/models");
    S.models = r.chat || [];
    S.modelMeta = r.chatMetadata || {};
    S.activeModel = r.active || S.activeModel || S.models[0] || null;
  } catch { /* offline */ }
  renderComposerState();
  renderModelList();
}
function modelLabel(id) { const m = S.modelMeta[id] || {}; return m.label || id; }
function renderModelList() {
  const box = $("model-list");
  if (!box) return;
  if (!S.models.length) { box.innerHTML = `<div class="set-row"><div class="lbl"><b>No models yet</b><small>Add a provider key under Providers &amp; keys.</small></div></div>`; return; }
  box.innerHTML = "";
  for (const id of S.models) {
    const meta = S.modelMeta[id] || {};
    const b = document.createElement("button");
    b.className = "model-opt" + (id === S.activeModel ? " on" : "");
    b.innerHTML = `<span class="radio"></span><div style="min-width:0"><b>${esc(meta.label || id)}</b><small>${esc(id)}</small></div>${meta.provider ? `<span class="prov">${esc(meta.provider)}</span>` : ""}`;
    b.onclick = () => selectModel(id);
    box.appendChild(b);
  }
}
function modelMenu(anchor) {
  if (!S.models.length) { go("#/settings/providers"); return; }
  openMenu(anchor, [
    { label: "Model", header: true },
    ...S.models.map((id) => ({ label: modelLabel(id), sub: (S.modelMeta[id] || {}).provider || "", checked: id === S.activeModel, run: () => selectModel(id) })),
    { sep: true },
    { icon: "key", label: "Manage providers…", run: () => go("#/settings/providers") },
  ], null, "up");
}
async function selectModel(id) {
  const prev = S.activeModel;
  S.activeModel = id;
  renderComposerState(); renderModelList();
  try {
    await api("/api/models/select", { method: "POST", body: JSON.stringify({ model: id }) });
    toast(`Now thinking with ${modelLabel(id)}`);
  } catch {
    S.activeModel = prev;
    renderComposerState(); renderModelList();
    toast("Couldn't switch models.", true);
  }
}
window.addEventListener("message", (e) => {
  if (e.data?.type === "canto:models-updated") { loadModels(); checkSetup(); }
  if (e.data?.type === "cw:open") openModule(String(e.data.page || ""), String(e.data.query || ""));
  if (e.data?.type === "cw:close") closeModule(String(e.data.page || ""));
  if (e.data?.type === "cw:prompt") {
    // "Try it in chat" from a tool page: start a fresh chat with the prompt ready
    go("#/home");
    if (e.data.creator) setCreatorMode(true);
    setTimeout(() => { const c = composers[0]; if (!c) return; c.ta.value = String(e.data.text || ""); c.fit(); c.focus(); }, 80);
  }
});
window.addEventListener("storage", (e) => { if (e.key === "canto:models-updated") { loadModels(); checkSetup(); } });

/* Connected Business: which business every product works for (core/business_context.py) */
S.biz = { choice: "auto", active: null, businesses: [] };
async function loadBizContext() {
  const before = S.biz.active;
  try { S.biz = await api("/api/business-context", { timeout: 5000 }); } catch { /* offline */ }
  renderBizPill();
  if (S.biz.active !== before || !S.allChats.length) applySpace();
}
window.cwActiveBusiness = () => (S.biz.businesses || []).find((x) => x.id === S.biz.active) || null;
function renderBizPill() {
  const pill = $("biz-pill");
  if (!pill) return;
  const list = S.biz.businesses || [];
  pill.classList.toggle("hidden", !list.length);
  if (!list.length) return;
  const b = list.find((x) => x.id === S.biz.active);
  const logo = b?.logo ? `<img src="${esc(b.logo)}" alt="">` : icon(b ? "briefcase" : "face", "sm");
  pill.innerHTML = `${logo}<span class="nm">${esc(b ? b.name : "Personal")}</span>${icon("chevDown", "sm")}`;
  pill.classList.toggle("personal", !b);
  pill.title = b ? `Working for ${b.name}. CantoWork already knows this business. Click to switch.`
                 : "Personal mode: CantoWork isn't working for any business. Click to pick one.";
}
function bizMenu(anchor) {
  const list = S.biz.businesses || [];
  openMenu(anchor, [
    { label: "Working on", header: true },
    ...list.map((b) => ({ label: b.name, sub: b.ready ? (b.tagline || b.stage) : "Still being set up",
                          checked: S.biz.choice !== "auto" && b.id === S.biz.active, run: () => setBiz(b.id) })),
    { icon: "face", label: "Personal", sub: "No business: everyday tasks only", checked: S.biz.choice === "personal", run: () => setBiz("personal") },
    { icon: "refresh", label: "Most recent business", sub: "Follow the business you worked on last", checked: S.biz.choice === "auto", run: () => setBiz("auto") },
    { sep: true },
    { icon: "briefcase", label: "Open Business Builder", run: () => openProduct("business") },
  ]);
}
async function setBiz(id, followChat = false) {
  try {
    S.biz = await api("/api/business-context/active", { method: "POST", body: JSON.stringify({ id }) });
    renderBizPill();
    const b = (S.biz.businesses || []).find((x) => x.id === S.biz.active);
    toast(followChat ? `Switched to ${b ? b.name : "Personal"}, where this chat lives`
                     : b ? `Now working for ${b.name}` : "Personal mode: no business");
    if (!followChat && S.view === "chat" && S.chat && !(S.chat.source && S.chat.source.connector) && spaceOf(S.chat) !== curSpace()) go("#/");
    applySpace();
  } catch { toast("Couldn't switch business.", true); }
}
document.addEventListener("DOMContentLoaded", () => {
  const pill = $("biz-pill");
  if (pill) pill.onclick = (e) => { e.stopPropagation(); bizMenu(pill); };
});
window.addEventListener("focus", () => { if (S.online) loadBizContext(); });   // a business made in another window

/* voice */
async function loadVoice() {
  try {
    const s = await api("/api/voice/status", { timeout: 3000 });
    S.voice = { enabled: !!s.enabled, muted: !!s.muted };
  } catch { /* offline */ }
  renderComposerState(); renderSettingsState();
}
async function toggleMic() {
  if (!S.voice.enabled) { toast("Voice isn't running in this session."); return; }
  S.voice.muted = !S.voice.muted;
  renderComposerState(); renderSettingsState();
  try {
    await api("/api/voice/mute", { method: "POST", body: JSON.stringify({ muted: S.voice.muted }) });
    toast(S.voice.muted ? "Microphone muted" : "Listening — go ahead and talk");
  } catch { toast("Couldn't change the microphone.", true); }
}

/* system stats */
let statsTimer = null;
function pollStatsIfVisible() {
  const visible = S.view === "settings" && document.querySelector('.set-panel.on')?.dataset.panel === "system";
  if (visible && !statsTimer) { pollStats(); statsTimer = setInterval(pollStats, 2000); }
  if (!visible && statsTimer) { clearInterval(statsTimer); statsTimer = null; }
}
function fmtUptime(s) {
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d > 0 ? `${d}d ${h}h ${m}m` : `${h}h ${m}m`;
}
async function pollStats() {
  let s;
  try { s = await api("/api/system/stats", { timeout: 1800 }); } catch { return; }
  const set = (key, pct) => {
    const card = document.querySelector(`.stat[data-stat="${key}"]`);
    card.querySelector(".v").innerHTML = `${Math.round(pct)}<small>%</small>`;
    const bar = card.querySelector(".bar i");
    bar.style.width = pct + "%";
    bar.className = pct >= 90 ? "crit" : pct >= 75 ? "warn" : "";
    const hist = S.stats[key];
    hist.push(pct); if (hist.length > 40) hist.shift();
    const pts = hist.map((v, i) => `${100 - (hist.length - 1 - i) * (100 / 39)},${32 - (v / 100) * 30}`).join(" ");  // newest on the right
    card.querySelector("svg").innerHTML =
      `<polyline points="${pts}" fill="none" stroke="var(--iris)" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>`;
  };
  set("cpu", s.cpu); set("mem", s.mem_percent); set("disk", s.disk_percent);
  $("st-up").textContent = s.net_up_kbps.toFixed(1) + " KB/s";
  $("st-down").textContent = s.net_down_kbps.toFixed(1) + " KB/s";
  $("st-ram").textContent = `${s.mem_used_gb.toFixed(1)} / ${s.mem_total_gb.toFixed(1)} GB`;
  $("st-uptime").textContent = fmtUptime(s.uptime_sec);
  $("st-power").textContent = s.battery_percent != null ? `${s.battery_percent}% · ${s.on_ac ? "plugged in" : "on battery"}` : "AC power";
  $("st-core").textContent = S.online ? "Connected" : "Offline";
}

/* ═══ MENUS · MODALS · TOASTS · PALETTE ══════════════════════════════════ */
let openMenuEl = null, openMenuDone = null;
function closeMenus() {
  if (openMenuEl) { openMenuEl.remove(); openMenuEl = null; openMenuDone?.(); openMenuDone = null; }
}
function openMenu(anchor, items, onClose, dir = "down") {
  closeMenus();
  const m = document.createElement("div");
  m.className = "menu";
  for (const it of items) {
    if (it.sep) { m.insertAdjacentHTML("beforeend", '<div class="menu-sep"></div>'); continue; }
    if (it.header) { m.insertAdjacentHTML("beforeend", `<div class="menu-label">${esc(it.label)}</div>`); continue; }
    const b = document.createElement("button");
    b.className = "menu-item" + (it.danger ? " danger" : "");
    b.innerHTML = `${it.icon ? icon(it.icon) : ""}${it.sub ? `<div><b>${esc(it.label)}</b><small>${esc(it.sub)}</small></div>` : `<span>${esc(it.label)}</span>`}${it.checked ? icon("check", "sm check") : ""}`;
    b.onclick = (e) => { e.stopPropagation(); closeMenus(); it.run?.(); };
    m.appendChild(b);
  }
  document.body.appendChild(m);
  const r = anchor.getBoundingClientRect();
  const mw = m.offsetWidth, mh = m.offsetHeight;
  let left = Math.min(r.left, innerWidth - mw - 10);
  let top = dir === "up" && r.top - mh - 6 > 8 ? r.top - mh - 6 : r.bottom + 6;
  if (top + mh > innerHeight - 8) top = Math.max(8, r.top - mh - 6);
  m.style.left = Math.max(8, left) + "px";
  m.style.top = top + "px";
  openMenuEl = m; openMenuDone = onClose;
}
document.addEventListener("mousedown", (e) => { if (openMenuEl && !openMenuEl.contains(e.target)) closeMenus(); });

function modal(html, opts = {}) {
  const scrim = document.createElement("div");
  scrim.className = "scrim";
  const box = document.createElement("div");
  box.className = "modal" + (opts.wide ? " wide" : "") + (opts.mascot && prefs.get("crew", true) ? " has-mascot" : "");
  box.innerHTML = html;
  hydrateIcons(box);
  if (opts.mascot && prefs.get("crew", true)) box.prepend(mascot(opts.mascot[0], opts.mascot[1], "m-mascot"));
  scrim.appendChild(box);
  document.body.appendChild(scrim);
  let closed = false;
  const onKey = (e) => { if (e.key === "Escape" && !opts.sticky) close(); };
  const close = () => {
    if (closed) return;
    closed = true;
    scrim.remove();
    document.removeEventListener("keydown", onKey);
    opts.onClose?.();
  };
  if (!opts.sticky) scrim.addEventListener("mousedown", (e) => { if (e.target === scrim) close(); });
  box.querySelectorAll("[data-x]").forEach((b) => b.onclick = close);
  document.addEventListener("keydown", onKey);
  return { el: box, scrim, close };
}

function toast(text, bad = false, onClick = null) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : "");
  t.innerHTML = `${bad ? "" : '<span class="t-dot"></span>'}<span></span>`;
  t.lastChild.textContent = text;
  t.onclick = () => { onClick?.(); t.remove(); };
  $("floaters").appendChild(t);
  setTimeout(() => { t.style.transition = "opacity .3s"; t.style.opacity = "0"; setTimeout(() => t.remove(), 300); }, onClick ? 7000 : 3600);
}

function palette() {
  closeMenus();
  if (document.querySelector(".palette")) return;
  const scrim = document.createElement("div");
  scrim.className = "scrim top";
  scrim.innerHTML = `<div class="palette"><div class="palette-input">${icon("search")}<input placeholder="Search chats, tools and settings…"></div><div class="palette-list"></div>
    <div class="palette-foot"><span><span class="kbd">↑↓</span> navigate</span><span><span class="kbd">Enter</span> open</span><span><span class="kbd">Esc</span> close</span></div></div>`;
  document.body.appendChild(scrim);
  const input = scrim.querySelector("input"), list = scrim.querySelector(".palette-list");
  const close = () => scrim.remove();
  scrim.addEventListener("mousedown", (e) => { if (e.target === scrim) close(); });
  const base = [
    { icon: "edit", label: "New chat", sub: "Ctrl N", run: () => newChat() },
    { icon: "home", label: "Home", run: () => go("#/home") },
    ...["business", "code"].map((id) => ({ icon: PRODUCTS[id].icon, label: PRODUCTS[id].title, sub: PRODUCTS[id].desc, run: () => openProduct(id) })),
    ...Object.entries(MODULES).map(([id, m]) => ({ icon: m.icon, label: m.title, sub: m.desc, run: () => openModule(id) })),
    ...SET_TABS.map(([id, l, ic]) => ({ icon: ic, label: "Settings · " + l, run: () => go("#/settings/" + id) })),
  ];
  let items = [], sel = 0;
  const draw = () => {
    const q = input.value.trim().toLowerCase();
    const chats = S.chats.map((c) => ({ icon: "chat", label: c.title, sub: c.preview, run: () => go("#/chat/" + c.id), chat: true }));
    items = (q ? [...chats, ...base].filter((i) => (i.label + " " + (i.chat ? i.sub : "")).toLowerCase().includes(q)) : [...base.slice(0, 2), ...chats.slice(0, 6), ...base.slice(2)]).slice(0, 40);
    sel = Math.min(sel, Math.max(0, items.length - 1));
    list.innerHTML = items.length ? "" : `<div class="palette-empty">No matches for “${esc(input.value)}”</div>`;
    items.forEach((it, i) => {
      const b = document.createElement("button");
      b.className = "menu-item" + (i === sel ? " sel" : "");
      b.innerHTML = `${icon(it.icon)}<div><b>${esc(it.label)}</b>${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</div>`;
      b.onmouseenter = () => { sel = i; list.querySelectorAll(".menu-item").forEach((x, j) => x.classList.toggle("sel", j === sel)); };
      b.onclick = () => { close(); it.run(); };
      list.appendChild(b);
    });
  };
  input.oninput = () => { sel = 0; draw(); };
  input.onkeydown = (e) => {
    if (e.key === "ArrowDown") { sel = Math.min(items.length - 1, sel + 1); draw(); e.preventDefault(); list.querySelector(".sel")?.scrollIntoView({ block: "nearest" }); }
    if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); draw(); e.preventDefault(); list.querySelector(".sel")?.scrollIntoView({ block: "nearest" }); }
    if (e.key === "Enter" && items[sel]) { close(); items[sel].run(); }
    if (e.key === "Escape") close();
  };
  draw();
  input.focus();
}

/* ═══ LIVE EVENTS (/ws/chat) ═════════════════════════════════════════════ */
let ws = null, wsDelay = 1500;
function wsSend(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) { ws.send(JSON.stringify(obj)); return true; }
  return false;
}
function setOnline(on) {
  S.online = on;
  $("core-dot").className = "status-dot " + (on ? "on" : "pend");
  $("core-text").textContent = on ? "Online" : "Connecting…";
  $("offline").classList.toggle("hidden", on || !S.everOnline);
  const hs = $("home-status");
  if (hs) hs.innerHTML = `<span class="status-dot ${on ? "on" : "pend"}"></span>${on ? "Ready" : "Connecting"}`;
}
function connect() {
  try { ws = new WebSocket(WS); } catch { return retry(); }
  ws.onopen = () => {
    wsDelay = 1500;
    S.everOnline = true;
    setOnline(true);
    loadInfo(); loadModels(); loadVoice(); refreshChats(); checkSetup(); loadPermissions(); loadBizContext();
    wsSend({ type: "sync" });   // pick up work that kept running while this page was away
    wsSend({ type: "notify_pref", enabled: prefs.get("notify", true) });
    if (S.view === "chat" && S.chatId) wsSend({ type: "activate_chat", chat_id: S.chatId });
  };
  ws.onclose = () => {
    setOnline(false);
    // turns run in the core, not on this socket: keep showing them and
    // re-sync when the connection comes back
    retry();
  };
  ws.onerror = () => ws.close();
  ws.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    handleEvent(msg);
  };
}
function askFullAccess() {
  return new Promise((resolve) => {
    let answered = false;
    const m = modal(`<span class="eyebrow">Permissions</span><h4>Turn on Full access?</h4>
      <p>CantoWork will send messages and emails, post, run commands, delete files and set up automations without asking you first. Commands that could wipe a disk or change Windows itself still need your OK.</p>
      <div class="actions"><button class="btn btn-ghost" data-x>Cancel</button><button class="btn btn-primary" data-ok>Turn on</button></div>`,
      { onClose: () => { if (!answered) resolve(false); } });
    m.el.querySelector("[data-ok]").onclick = () => { answered = true; m.close(); resolve(true); };
  });
}
async function loadPermissions() {
  try { const p = await api("/api/permissions"); S.fullAccess = !!p.full_access; S.smartApprovals = !!p.smart_approvals; } catch { /* core still starting */ }
  if (S.view === "settings") renderSettingsState();
}
function retry() { setTimeout(connect, wsDelay); wsDelay = Math.min(wsDelay * 1.6, 15000); }

/* interactive answers: a button, form or widget in a reply answers back */
if (window.CantoBlocks) {
  CantoBlocks.keyBase = () => S.chatId || "chat";
  CantoBlocks.onSend = (text, el) => {
    if (el?.closest?.("[data-cui-side]") && window.SideChat) {   // a part inside the side chat answers there
      if (SideChat.busy) { toast("Still working on your last message."); return false; }
      SideChat.send(text);
      return true;
    }
    if (!S.online) { toast("The CantoWork core isn't connected yet — hang on a moment.", true); return false; }
    sendMessage(text);     // a chat that's working takes it as a mid-turn message
    return true;
  };
}

async function handleEvent(msg) {
  switch (msg.type) {
    case "reply": onReply(msg); break;
    case "think": break;              // legacy HUD stream; the app uses turn/activity/draft
    case "files": break;              // files made mid-turn; the reply carries the final list
    case "turn": onTurnEvent(msg); break;
    case "persistent": onPersistent(msg); break;
    case "activity": onActivity(msg); break;
    case "draft": onDraft(msg); break;
    case "turns": onTurns(msg); break;
    case "status": break;
    case "image": {
      const id = await targetChat("Screenshot");
      if (id) appendLocal(id, { role: "assistant", kind: "image", content: msg.content, ts: Date.now() / 1000 }, false);
      break;
    }
    case "transcript": {
      const text = String(msg.content || "").trim();
      if (!text) break;
      const role = msg.role === "user" ? "user" : "assistant";
      const id = await targetChat(role === "user" ? text.slice(0, 56) : "Voice conversation");
      if (id) appendLocal(id, { role, kind: "text", content: text, ts: Date.now() / 1000, meta: { voice: true } }, true);
      break;
    }
    case "speaking": setSpeaking(!!msg.content); break;
    case "open_chat": if (msg.chat_id) go("#/chat/" + msg.chat_id); break;   // a desktop notification was clicked
    case "open_page": {
      const [page, query] = String(msg.content || "").split("?");
      if (page === "dashboard") break;
      if (page === "code" || page === "cantocode") { openProduct("code"); break; }
      if (pageInfo(page)) { openModule(page, query || ""); toast(`Opened ${pageInfo(page).title}`); }
      else popOut(page, query || "");
      break;
    }
    case "confirm": showConfirm(msg.id, msg.content); break;
    case "steer_queued":
      if (msg.chat_id === S.chatId) toast("Canto will read this at its next step. Press Stop if you'd rather it stopped first.");
      break;
    case "approval_resolved":
      document.querySelectorAll(`.req-card[data-step="${CSS.escape(msg.step_id || "")}"]`).forEach((el) => {
        if (el._st) el.replaceWith(requestCard(msg.chat_id, { ...el._st, parked: false, status: msg.outcome === "allowed" ? "done" : "error", outcome: msg.outcome }, false));
      });
      break;
    case "permissions": S.fullAccess = !!msg.full_access; if (S.view === "settings") renderSettingsState(); break;
    case "choice": if (msg.kind === "collab") showCollabOffer(msg); else showChoice(msg); break;
    case "collab": onCollabEvent(msg); break;
    case "pet_state": window.CantoPet?._apply(msg.state || {}); break;
    case "chats_changed":
      // a conversation with the desktop pet — keep the list (and an open chat) in sync
      refreshChats();
      if (S.view === "chat" && S.chatId === msg.chat_id && !S.pending.has(msg.chat_id) && !S.sendingIds.has(msg.chat_id)) {
        api(`/api/chats/${msg.chat_id}`).then((c) => { if (S.chatId === c.id) { S.chat = c; renderThread(); } }).catch(() => {});
      }
      break;
    case "plugins":
      // browser sign-in finished: bring the user back to Plugins showing it connected
      if (window.FilePanel?.onPluginEvent(msg)) { toast(`${msg.name || "Google Drive"} connected`); break; }
      if (msg.event === "connected") {
        toast(`${msg.name || "App"} connected — CantoWork can use it now`);
        // connected from a card in a chat: stay in the chat, the agent carries on
        const fromChat = [...S.pending.values()].some((p) => (p.steps || []).some((st) => st.kind === "connect" && st.app?.slug === msg.slug));
        if (!fromChat && !(S.view === "module" && S.module === "plugins")) openModule("plugins");
      } else if (msg.event === "cancelled") {
        for (const [cid, p] of S.pending) for (const st of p.steps || []) if (st.kind === "connect" && st.app?.slug === msg.slug && cardUi.get(st.id)) { cardUi.delete(st.id); queueRender(cid); }
      } else if (msg.event === "failed") toast(`${msg.name || "App"} wasn't connected${msg.reason ? ": " + msg.reason : ""}`, true);
      break;
    case "choice_close": closeChoice(); break;
    case "agent_needs_you":
      if (!(S.view === "module" && S.module === "agents")) toast(`${msg.name} ${msg.kind === "approval" ? "needs your approval" : msg.kind === "connect" ? "needs an app connected" : "has a question for you"}`, false, () => openModule("agents"));
      break;
    case "video_progress": progress("video", msg); break;
    case "video_ready": {
      progress("video", { percent: 100, label: "Ready" });
      const id = await targetChat(msg.title || "Video");
      if (id) appendLocal(id, { role: "assistant", kind: "video", content: "", ts: Date.now() / 1000, meta: { url: msg.url, title: msg.title, filename: msg.filename, engine: msg.engine } }, true);
      break;
    }
  }
}

/* speaking: Echo talks from a pill at the bottom */
let voicePill = null;
function setSpeaking(on) {
  if (on && !voicePill) {
    voicePill = document.createElement("div");
    voicePill.className = "voice-pill";
    if (prefs.get("crew", true)) voicePill.append(mascot("echo", "idle"));
    const bars = document.createElement("div");
    bars.className = "bars";
    for (let i = 0; i < 9; i++) { const b = document.createElement("i"); b.style.animationDelay = (i * 0.09) + "s"; b.style.setProperty("--h", (8 + Math.random() * 14) + "px"); bars.appendChild(b); }
    voicePill.append(bars);
    voicePill.insertAdjacentHTML("beforeend", "<span>CantoWork is speaking</span>");
    document.body.appendChild(voicePill);
  } else if (!on && voicePill) {
    voicePill.remove(); voicePill = null;
  }
}

/* permission gate (computer control) */
let confirmState = null;
function showConfirm(id, text) {
  confirmState?.m.close();
  const total = 45000, start = performance.now();
  const m = modal(`<span class="eyebrow">Permission needed</span><h4>CantoWork wants to do this</h4><p></p>
    <div class="actions"><button class="btn btn-ghost" data-deny>Deny</button><button class="btn btn-primary" data-allow>Allow</button></div>
    <div class="timer"><i></i></div>`, { sticky: true, mascot: ["pixel", "peek"] });
  m.el.querySelector("p").textContent = text;
  const bar = m.el.querySelector(".timer i");
  const timer = setInterval(() => {
    const left = Math.max(0, 1 - (performance.now() - start) / total);
    bar.style.width = left * 100 + "%";
    if (left <= 0) respond(false);
  }, 100);
  const respond = (ok) => {
    clearInterval(timer); m.close(); confirmState = null;
    wsSend({ type: "confirm_response", id, approved: ok });
    toast(ok ? "Allowed" : "Denied");
  };
  m.el.querySelector("[data-allow]").onclick = () => respond(true);
  m.el.querySelector("[data-deny]").onclick = () => respond(false);
  confirmState = { m, timer };
}

/* engine / option chooser */
let choiceState = null;
function showChoice(msg) {
  closeChoice();
  const total = (msg.timeout || 60) * 1000, start = performance.now();
  const m = modal(`<span class="eyebrow">Quick choice</span><h4></h4><div class="choice-opts"></div><div class="timer"><i></i></div>`, { sticky: true, mascot: ["tempo", "idle"] });
  m.el.querySelector("h4").textContent = msg.content || "Pick an option";
  const box = m.el.querySelector(".choice-opts");
  for (const opt of msg.options || []) {
    const b = document.createElement("button");
    b.className = "choice-opt";
    b.innerHTML = "<b></b><small></small>";
    b.querySelector("b").textContent = opt.label || opt.value;
    b.querySelector("small").textContent = opt.desc || "";
    b.onclick = () => { wsSend({ type: "choice_response", id: msg.id, value: opt.value }); closeChoice(); };
    box.appendChild(b);
  }
  const bar = m.el.querySelector(".timer i");
  const timer = setInterval(() => {
    const left = Math.max(0, 1 - (performance.now() - start) / total);
    bar.style.width = left * 100 + "%";
    if (left <= 0) closeChoice();
  }, 100);
  choiceState = { m, timer };
}
function closeChoice() {
  if (!choiceState) return;
  clearInterval(choiceState.timer); choiceState.m.close(); choiceState = null;
}

/* render progress (video) */
const progressCards = {};
function progress(kind, msg) {
  let card = progressCards[kind];
  const pct = Math.max(0, Math.min(100, msg.percent || 0));
  if (!card) {
    card = document.createElement("div");
    card.className = "progress-card";
    if (prefs.get("crew", true)) card.append(mascot("tempo", "type"));
    card.insertAdjacentHTML("beforeend", `<div class="pc-body"><div class="pc-top"><b>Rendering your video</b><span>0%</span></div><div class="pc-label"></div><div class="pc-bar"><i></i></div></div>`);
    $("floaters").prepend(card);
    progressCards[kind] = card;
  }
  clearTimeout(card._hide);
  card.querySelector(".pc-top span").textContent = Math.round(pct) + "%";
  card.querySelector(".pc-bar i").style.width = pct + "%";
  const engine = msg.engine ? String(msg.engine).replace(/^\w/, (c) => c.toUpperCase()) + " · " : "";
  if (msg.label) card.querySelector(".pc-label").textContent = engine + msg.label;
  if (pct >= 100) {
    card.querySelector(".pc-top b").textContent = "Video ready";
    card._hide = setTimeout(() => { card.remove(); delete progressCards[kind]; }, 3500);
  }
}

/* ═══ INIT ═══════════════════════════════════════════════════════════════ */
async function loadInfo() {
  try {
    const r = await api("/api/app/info", { timeout: 3000 });
    S.user = r.user || null; S.version = r.version || ""; S.account = r.account || null;
  } catch { /* offline */ }
  const acctName = (S.account?.name || "").split(" ")[0];
  const name = acctName || (S.user ? S.user.charAt(0).toUpperCase() + S.user.slice(1) : "CantoWork");
  $("me-name").textContent = name;
  const av = $("me-avatar");
  if (S.account?.avatar_url && /^https:\/\//.test(S.account.avatar_url)) {
    av.textContent = ""; av.style.background = `center / cover url("${S.account.avatar_url.replace(/"/g, "")}")`;
  } else av.textContent = name.charAt(0).toUpperCase();
  $("acct-line").textContent = S.account?.email ? `Signed in as ${S.account.email}`
    : "Using CantoWork without an account. A free account helps us improve CantoWork and lets you share skills and run automations in the cloud.";
  $("acct-switch").textContent = S.account?.email ? "Switch account" : "Sign up or sign in";
  $("acct-signout").hidden = !S.account?.email;
  if (S.view === "home") renderHome();
  renderSettingsState();
}
/* sign out / switch account restart CantoWork into its sign-in window */
function accountAction(kind) {
  const pw = window.pywebview?.api;
  if (!pw?.sign_out) { toast("Open the CantoWork desktop app to change accounts.", true); return; }
  const switching = kind === "switch";
  if (switching && !S.account?.email) {      // no account yet: sign up, keeping this PC's chats and settings
    const m = modal(`<h4>Mind helping us improve?</h4>
      <p>CantoWork restarts and opens your browser so you can create a free account or sign in. Your chats, settings and keys stay as they are.</p>
      <div class="actions"><button class="btn btn-ghost" data-x>Not now</button><button class="btn btn-primary" data-ok>Sign up or sign in</button></div>`);
    m.el.querySelector("[data-ok]").onclick = () => { m.close(); pw.switch_account(); };
    return;
  }
  const who = S.account?.email || S.user || "this account";
  const m = modal(`<h4>${switching ? "Switch account?" : "Sign out of CantoWork?"}</h4>
    <p>${switching ? "CantoWork will restart and open your browser so you can sign in with another account."
                   : `CantoWork will restart and forget ${esc(who)} on this computer. Your chats and files stay on this PC.`}</p>
    <div class="actions"><button class="btn btn-ghost" data-x>Cancel</button><button class="btn btn-primary" data-ok>${switching ? "Switch account" : "Sign out"}</button></div>`);
  m.el.querySelector("[data-ok]").onclick = () => { m.close(); (switching ? pw.switch_account() : pw.sign_out()); };
}
function newChat() { go("#/home"); setTimeout(() => composers[0]?.focus(), 80); }
function toggleSidebar() {
  const app = $("app");
  if (window.innerWidth <= 980) { app.classList.toggle("sb-open"); return; }
  app.classList.toggle("sb-collapsed");
  prefs.set("sbCollapsed", app.classList.contains("sb-collapsed"));
  $("sb-expand").classList.toggle("hidden", !app.classList.contains("sb-collapsed"));
}

window.addEventListener("DOMContentLoaded", () => {
  hydrateIcons();
  buildNav();
  buildSettings();
  createComposer($("home-composer"), { placeholder: "Ask CantoWork to do anything…" });
  createComposer($("chat-composer"), { placeholder: "Reply to CantoWork…", chat: true });
  renderComposerState();

  if (prefs.get("sbCollapsed", false) && innerWidth > 980) { $("app").classList.add("sb-collapsed"); $("sb-expand").classList.remove("hidden"); }
  if (innerWidth <= 980) $("sb-expand").classList.remove("hidden");
  $("sb-collapse").onclick = toggleSidebar;
  $("sb-expand").onclick = toggleSidebar;
  $("new-chat").onclick = newChat;
  $("open-search").onclick = palette;
  $("home-all-chats").onclick = palette;
  $("me-btn").onclick = (e) => openMenu(e.currentTarget, [
    { label: S.account?.email || (S.user ? `Signed in as ${S.user}` : "CantoWork"), header: true },
    { icon: "paw", label: window.CantoPet?.state().visible ? "Hide pet" : "Show pet", run: () => window.CantoPet?.toggle().catch((err) => toast(err.message, true)) },
    { icon: "settings", label: "Settings", run: () => go("#/settings/general") },
    { icon: "layers", label: "Model", run: () => go("#/settings/models") },
    { icon: "activity", label: "System health", run: () => go("#/settings/system") },
    { sep: true },
    { icon: themePref() === "dark" ? "sun" : "moon", label: themePref() === "dark" ? "Light mode" : "Dark mode", run: () => setTheme(themePref() === "dark" ? "light" : "dark") },
    { sep: true },
    { icon: "swap", label: "Switch account", run: () => accountAction("switch") },
    { icon: "logout", label: "Sign out", run: () => accountAction("signout") },
  ], null, "up");
  $("crew-name").onclick = () => go("#/settings/general");
  $("setup-go").onclick = () => (window.CantoSetup ? window.CantoSetup.open(1) : go("#/settings/providers"));
  $("acct-switch").onclick = () => accountAction("switch");
  $("acct-signout").onclick = () => accountAction("signout");
  document.querySelectorAll("[data-nav]").forEach((b) => b.onclick = () => go("#/" + b.dataset.nav));
  document.querySelectorAll("#home-crew .mascot").forEach((m) => m.addEventListener("click", () => {
    m.dataset.pose = m.dataset.pose === "wave" ? "idle" : "wave";
    window.CantoCrew?.render(m);
  }));
  applyCrewPref();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (themePref() === "system") applyTheme(); });

  document.addEventListener("keydown", (e) => {
    const k = e.key.toLowerCase();
    if (e.ctrlKey && k === "k") { e.preventDefault(); palette(); }
    else if (e.ctrlKey && k === "n") { e.preventDefault(); newChat(); }
    else if (e.ctrlKey && k === "b") { e.preventDefault(); toggleSidebar(); }
    else if (e.ctrlKey && e.key === ",") { e.preventDefault(); go("#/settings/general"); }
    else if (e.key === "Escape") closeMenus();
  });

  // Reopen where the user left off (a fresh launch only, not a hop back from CantoCode):
  // the last page of the app — or CantoCode / Business Builder if that's where they were.
  const freshLaunch = !sessionStorage.getItem("cw:booted");
  sessionStorage.setItem("cw:booted", "1");
  if (freshLaunch && (!location.hash || location.hash === "#" || location.hash === "#/")) {
    const lastPage = prefs.get("lastPage", "app.html");
    if (lastPage && lastPage !== "app.html" && /^[a-z]+\.html$/.test(lastPage)) { location.replace(lastPage); return; }
    const last = prefs.get("lastHash", "");
    if (last && last.startsWith("#/") && !last.startsWith("#/import")) {
      history.replaceState(null, "", location.pathname + last);
      S.restoreScroll = prefs.get("chatScroll", null);
    }
  }
  prefs.set("lastPage", "app.html");
  window.addEventListener("hashchange", () => { if (!location.hash.startsWith("#/import")) prefs.set("lastHash", location.hash || "#/"); });
  let scrollSave = 0;
  $("thread").addEventListener("scroll", () => {
    clearTimeout(scrollSave);
    scrollSave = setTimeout(() => {
      const t = $("thread");
      if (S.chatId) prefs.set("chatScroll", { id: S.chatId, top: Math.round(t.scrollTop),
        bottom: t.scrollHeight - t.scrollTop - t.clientHeight < 40 });
    }, 300);
  }, { passive: true });
  window.addEventListener("hashchange", route);
  route();
  connect();
  loadInfo();
});


/* ═══ Canto Meetings: "Recording" pill in the top bar while a meeting is live ═══ */
(function meetingsPill() {
  const pill = document.getElementById("rec-pill");
  if (!pill) return;
  let live = null, at = 0, delay = 2000, call = null;
  const fmt = (s) => { s = Math.max(0, Math.floor(s)); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : String(m).padStart(2, "0")) + ":" + String(x).padStart(2, "0"); };
  const paint = () => {
    pill.classList.toggle("hidden", !live);
    if (!live) return;
    pill.classList.toggle("paused", !!live.paused);
    const el = live.paused ? live.elapsed : live.elapsed + (Date.now() - at) / 1000;
    document.getElementById("rec-pill-txt").textContent = (live.paused ? "Paused " : "Recording ") + fmt(el);
  };
  pill.onclick = () => { try { openModule("meetings"); } catch (e) { location.href = "meetings.html"; } };
  function connect() {
    let ws;
    try { ws = new WebSocket(`ws://${location.hostname || "127.0.0.1"}:${PORT}/ws/meetings`); } catch (e) { return setTimeout(connect, delay); }
    ws.onopen = () => { delay = 2000; };
    ws.onmessage = (e) => {
      let d; try { d = JSON.parse(e.data); } catch (err) { return; }
      if (d.type === "live") { live = d.live; at = Date.now(); paint(); }
      else if (d.type === "call") {
        call = d.call;
        if (!live) {
          pill.classList.toggle("hidden", !call);
          pill.classList.add("paused");
          if (call) document.getElementById("rec-pill-txt").textContent = `${call.app} call · Listen?`;
        }
      }
      else if (d.type === "level" && live) { live.elapsed = d.elapsed; at = Date.now(); }
    };
    ws.onclose = () => { live = null; paint(); setTimeout(connect, delay); delay = Math.min(delay * 1.6, 15000); };
  }
  connect();
  setInterval(() => { if (live) paint(); }, 1000);
})();


/* ═══ Settings → Pet → Screen helper (hold-to-ask, dictation; core/companion) ═══ */
const CP_COMBOS = ["Ctrl + Win", "Ctrl + Alt", "Ctrl + Shift", "Alt + Win", "Shift + Win", "Ctrl + Win + Alt", "Ctrl + Win + Shift", "Ctrl + Alt + Shift"];
const CP_ICON = {
  copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>',
  del: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg>',
};
let CP = null;
async function cpFetch(path, opts = {}) {
  const r = await fetch(API + path, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || d.detail || `Something went wrong (${r.status})`);
  return d;
}
async function cpLoad() {
  try { CP = await cpFetch("/api/companion/state"); cpRender(); }
  catch (e) { $("cp-status").textContent = "The screen helper isn't available right now."; }
}
function cpRender() {
  if (!CP) return;
  const card = $("cp-card");
  card.classList.toggle("off", !CP.enabled);
  card.querySelectorAll("[data-cp]").forEach((b) => b.classList.toggle("on", !!CP[b.dataset.cp]));
  card.querySelectorAll("[data-cp-key]").forEach((sel) => {
    const cur = CP[sel.dataset.cpKey];
    const opts = CP_COMBOS.includes(cur) ? CP_COMBOS : [cur, ...CP_COMBOS];
    sel.innerHTML = opts.map((c) => `<option${c === cur ? " selected" : ""}>${esc(c)}</option>`).join("");
  });
  $("cp-status").textContent = !CP.supported ? "Hold-to-talk keys aren't available on this computer yet."
    : !CP.enabled ? "Off. Turn it on to use the hold-to-talk keys." : `Hold ${CP.hotkey_ask} to ask, ${CP.hotkey_dictate} to dictate.`;
  const snips = CP.snippets || [];
  $("cp-snips").innerHTML = snips.map((sn) => `<div class="cp-item" data-id="${esc(sn.id)}"><div class="t"><b>${esc(sn.trigger)}</b><p>${esc(sn.text)}</p></div>
    <div class="acts"><button class="cp-icon" data-del-snip title="Delete">${CP_ICON.del}</button></div></div>`).join("");
  const hist = CP.history || [];
  $("cp-hist").innerHTML = hist.length ? hist.slice(0, 30).map((h) => `<div class="cp-item" data-id="${esc(h.id)}"><div class="t"><p style="color:var(--ink)">${esc(h.text)}</p>
      <small>${esc(cpApp(h.app))}${h.app ? " · " : ""}${esc(cpWhen(h.at))}</small></div>
    <div class="acts"><button class="cp-icon" data-copy title="Copy">${CP_ICON.copy}</button><button class="cp-icon" data-del-hist title="Delete">${CP_ICON.del}</button></div></div>`).join("")
    : '<div class="cp-empty">Nothing yet. Hold ' + esc(CP.hotkey_dictate) + " in any text box and speak.</div>";
  $("cp-hist-clear").disabled = !hist.length;
}
function cpApp(a) {   // "notepad.exe" → "Notepad"
  const n = String(a || "").replace(/\.exe$/i, "");
  return n ? n.charAt(0).toUpperCase() + n.slice(1) : "";
}
function cpWhen(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), mins = (Date.now() - d) / 60000;
  if (mins < 1) return "just now";
  if (mins < 60) return `${Math.floor(mins)} min ago`;
  if (mins < 60 * 24) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}
async function cpSave(changes) {
  try { CP = await cpFetch("/api/companion/settings", { method: "POST", body: JSON.stringify(changes) }); }
  catch (e) { toast(e.message, true); }
  cpRender();
}
$("cp-card").addEventListener("click", (e) => {
  const b = e.target.closest("[data-cp]"); if (!b || !CP) return;
  cpSave({ [b.dataset.cp]: !CP[b.dataset.cp] });
});
$("cp-card").addEventListener("change", (e) => {
  const sel = e.target.closest("[data-cp-key]"); if (sel) cpSave({ [sel.dataset.cpKey]: sel.value });
});
$("cp-snip-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, trigger = f.trigger.value.trim(), text = f.text.value.trim();
  if (!trigger || !text) { toast("Add a trigger and the text to type.", true); return; }
  try { await cpFetch("/api/companion/snippets", { method: "POST", body: JSON.stringify({ trigger, text }) }); f.reset(); cpLoad(); }
  catch (err) { toast(err.message, true); }
});
$("cp-snips").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-del-snip]"); if (!b) return;
  await cpFetch(`/api/companion/snippets/${encodeURIComponent(b.closest(".cp-item").dataset.id)}`, { method: "DELETE" }).catch((err) => toast(err.message, true));
  cpLoad();
});
$("cp-hist").addEventListener("click", async (e) => {
  const item = e.target.closest(".cp-item"); if (!item) return;
  if (e.target.closest("[data-copy]")) {
    const h = (CP.history || []).find((x) => x.id === item.dataset.id);
    if (h) navigator.clipboard.writeText(h.text).then(() => toast("Copied")).catch(() => toast("Couldn't copy", true));
  } else if (e.target.closest("[data-del-hist]")) {
    await cpFetch(`/api/companion/history/${encodeURIComponent(item.dataset.id)}`, { method: "DELETE" }).catch((err) => toast(err.message, true));
    cpLoad();
  }
});
$("cp-hist-clear").addEventListener("click", async () => {
  await cpFetch("/api/companion/history", { method: "DELETE" }).catch((err) => toast(err.message, true));
  cpLoad();
});
