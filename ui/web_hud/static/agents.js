/* ═══════════════════════════════════════════════════════════════════════
   CantoWork — Agents
   Workspaces of custom AI teammates (core/agent_teams.py). Three panes:
   the rail lists the team chat and one chat per agent; the main pane is the
   chat (rendered with the same parts as the main CantoWork chat: activity
   timeline, "Thinking" shimmer, request cards); the details pane shows who
   the agent is, its routines and setup. "New agent" opens the six-step
   wizard: template → identity & model → tools → apps → skills → about you.
   Live updates arrive on /ws/agents.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
const API = location.protocol.startsWith("http") ? location.origin : "http://127.0.0.1:5000";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const AV = window.AgentAvatars;

const ICONS = {
  plus: '<path d="M12 5v14M5 12h14"/>', search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  chevDown: '<path d="m6 9 6 6 6-6"/>', chevRight: '<path d="m9 6 6 6-6 6"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
  up: '<path d="M12 19V5M5 12l7-7 7 7"/>', check: '<path d="M20 6 9 17l-5-5"/>', more: '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>',
  folder: '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10Z"/>',
  terminal: '<path d="m4 17 6-6-6-6M12 19h8"/>', image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  brain: '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/><path d="M12 5v13"/>',
  monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>', pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
  play: '<path d="m6 3 14 9-14 9Z"/>', stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>', trash: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/>',
  crown: '<path d="m2 18 2-11 5 5 3-7 3 7 5-5 2 11Z"/>', sparkle: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2Z"/>',
  bolt: '<path d="M13 2 3 14h9l-1 8 10-12h-9Z"/>', shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>', puzzle: '<path d="M19.4 14.9c-.5.5-1.3.6-1.9.2l-.3-.2a1.5 1.5 0 1 0-2 2.3l.2.3c.4.6.3 1.4-.2 1.9l-1.6 1.6a1 1 0 0 1-1.4 0L4 12a1 1 0 0 1 0-1.4l1.6-1.6c.5-.5 1.3-.6 1.9-.2l.3.2a1.5 1.5 0 1 0 2-2.3l-.2-.3c-.4-.6-.3-1.4.2-1.9L11.4 3a1 1 0 0 1 1.4 0L21 11.2a1 1 0 0 1 0 1.4Z"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5v14Z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>', clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>', chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Z"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  at: '<circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-3.92 7.94"/>',
  panel: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M15 3v18"/>', info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
  repeat: '<path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14M7 22l-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/>',
  external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  userPlus: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2Z"/><circle cx="12" cy="12" r="3"/>',
};
const icon = (n, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;

/* which icon a step in the activity timeline gets, by tool */
const TOOL_ICON = {
  read_file: "file", write_file: "file", edit_file: "edit", search_files: "search", generate_document: "file", document_skills: "file",
  default_web_search: "globe", browser_use: "globe", browser_control: "globe", run_command: "terminal", manage_process: "terminal",
  run_python: "terminal", generate_image: "image", image_helper: "image", create_video: "image", edit_video: "image", edit_media: "image",
  stock_media: "image", prospector: "target", todo: "check", set_reminder: "clock", schedule_task: "clock", schedule_followup: "clock",
  search_past_chats: "search", open_app: "monitor", system_control: "monitor", control_computer: "monitor", clipboard: "copy",
  media_control: "monitor", spawn_subagent: "users", consult_models: "users", message_agent: "chat", ask_user: "help",
  post_update: "chat", remember: "brain", use_plugin: "puzzle", load_skill: "book", list_skills: "book",
};

const sideDefault = () => innerWidth > 1180 ? "1" : "0";
const store = {
  get: (k, d = "") => { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* storage blocked */ } },
};
const S = {
  meta: null, workspaces: [], wsId: store.get("ag:ws"), conv: "", thread: null,
  plugins: null, filter: "", openWork: new Set(), sending: false, connecting: new Set(),
  seen: new Set(), seenSteps: new Set(), side: store.get("ag:side", sideDefault()) === "1",
};
let PK = null;

/* ═══ API ════════════════════════════════════════════════════════════════ */
async function api(path, opts = {}) {
  const r = await fetch(API + path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.error) throw new Error(d.error || `Request failed (${r.status})`);
  return d;
}
function toast(text, err = false) {
  document.querySelectorAll(".toast").forEach((t) => t.remove());
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = text;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3200);
}
const cur = () => S.workspaces.find((w) => w.id === S.wsId) || null;
const agentOf = (id, ws = cur()) => ws?.agents.find((a) => a.id === id) || null;
const wsColor = (w) => S.meta?.colors[(w?.color ?? 5) % 10] || "#6b5cff";
function wsBadge(w) {
  const c = wsColor(w);
  return `<span class="ws-badge" style="--ws-c:${AV.shade(c, -0.25)};--ws-bg:${AV.shade(c, 0.84)}">${esc((w?.name || "?").trim()[0]?.toUpperCase() || "W")}</span>`;
}
const openFolder = (w = cur()) => w && api(`/api/agents/workspaces/${w.id}/open-folder`, { method: "POST" }).catch((e) => toast(e.message, true));
function when(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const diff = (now - d) / 86400000;
  if (diff < 6) return d.toLocaleDateString([], { weekday: "short" });
  return d.toLocaleDateString([], { day: "numeric", month: "short" });
}
const timeOf = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function dur(s) {
  s = Math.max(1, Math.round(s || 0));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return m < 60 ? (s % 60 ? `${m}m ${s % 60}s` : `${m}m`) : `${Math.floor(m / 60)}h ${m % 60}m`;
}
const STATUS_LABEL = { working: "Working", idle: "Available", waiting: "Waiting for you", paused: "Paused" };
const statusOf = (a) => a.paused ? "paused" : a.status || "idle";

/* ═══ LOAD ═══════════════════════════════════════════════════════════════ */
async function boot() {
  $("agent-new").innerHTML = icon("plus");
  $("search-ico").innerHTML = icon("search", "sm");
  $("foot-new").innerHTML = `${icon("userPlus", "sm")}New agent`;
  $("foot-files").innerHTML = `${icon("folder", "sm")}Shared files`;
  $("agent-new").onclick = $("foot-new").onclick = () => openWizard();
  $("foot-files").onclick = () => openFolder();
  $("ws-switch").onclick = (e) => wsMenu(e.currentTarget);
  $("search").oninput = (e) => { S.filter = e.target.value.trim().toLowerCase(); renderRail(); };
  try {
    S.meta = await api("/api/agents/meta");
  } catch (e) {
    $("main").innerHTML = `<div class="hero"><div class="hero-in"><h1>Agents aren't available</h1><p class="lede">${esc(e.message)}. Is the CantoWork core running?</p></div></div>`;
    return;
  }
  await loadWorkspaces();
  connect();
  const want = location.hash.match(/^#\/(ws\w+)(?:\/(\w+))?/);
  if (want) { S.wsId = want[1]; S.conv = want[2] || ""; }
  if (!cur() && S.workspaces.length) S.wsId = S.workspaces[0].id;
  selectWorkspace(S.wsId, S.conv);
}
async function loadWorkspaces() {
  S.workspaces = (await api("/api/agents/workspaces")).workspaces || [];
}
function selectWorkspace(id, conv = "") {
  S.wsId = id || "";
  if (id) store.set("ag:ws", id);
  const w = cur();
  S.conv = conv && w && (conv === "team" || agentOf(conv, w)) ? conv : (w?.agents.length ? store.get("ag:conv:" + id, "team") : "");
  if (S.conv && S.conv !== "team" && !agentOf(S.conv, w)) S.conv = "team";
  renderRail();
  openConv(S.conv);
}
async function openConv(tid) {
  S.conv = tid;
  if (tid) store.set("ag:conv:" + S.wsId, tid);
  history.replaceState(null, "", S.wsId ? `#/${S.wsId}${tid ? "/" + tid : ""}` : "#/");
  renderRail();
  const w = cur();
  if (!w) { setSide(false, true); return renderNoWorkspace(); }
  if (!w.agents.length) { setSide(false, true); return renderNoAgents(); }
  S.thread = null;
  S.seen = new Set(); S.seenSteps = new Set();
  renderChat();
  setSide(S.side, true);
  try {
    const th = await api(`/api/agents/workspaces/${w.id}/threads/${tid}`);
    if (S.conv !== tid || S.wsId !== w.id) return;       // switched away meanwhile
    S.thread = th;
    for (const m of th.messages) { S.seen.add(m.id); (m.steps || []).forEach((_, i) => S.seenSteps.add(`${m.id}:${i}`)); }
    const c = w.conversations.find((x) => x.id === tid);
    if (c) c.unread = 0;
    renderRail();
    renderThread(true);
  } catch (e) {
    // the core may still be starting: try again rather than leave an empty chat
    $("thread-in").innerHTML = `<div class="notice" style="margin-top:40px">Couldn't load this chat. Retrying…</div>`;
    setTimeout(() => { if (S.conv === tid && S.wsId === w.id && !S.thread) openConv(tid); }, 2500);
  }
}

/* ═══ LIVE ═══════════════════════════════════════════════════════════════ */
let sock = null;
function connect() {
  sock = new WebSocket(API.replace(/^http/, "ws") + "/ws/agents");
  let opened = false;
  sock.onopen = () => { opened = true; };
  sock.onmessage = (e) => { try { onEvent(JSON.parse(e.data)); } catch (err) { console.warn(err); } };
  sock.onclose = () => setTimeout(async () => {
    // catch up on whatever happened while we were disconnected
    await loadWorkspaces().catch(() => {});
    renderRail();
    if (opened && cur()?.agents.length && S.conv) openConv(S.conv);
    connect();
  }, 2000);
}
setInterval(() => { try { sock?.readyState === 1 && sock.send("ping"); } catch { /* closed */ } }, 25000);

let railQueued = false;
function queueRail() { if (railQueued) return; railQueued = true; requestAnimationFrame(() => { railQueued = false; renderRail(); }); }
let readTimer = 0;
function markRead() {
  clearTimeout(readTimer);
  readTimer = setTimeout(() => S.wsId && S.conv && api(`/api/agents/workspaces/${S.wsId}/threads/${S.conv}/read`, { method: "POST" }).catch(() => {}), 600);
}
function onEvent(d) {
  if (d.type === "workspaces") { loadWorkspaces().then(() => { if (!cur()) selectWorkspace(S.workspaces[0]?.id || ""); else renderRail(); }); return; }
  if (d.type === "workspace") {
    const i = S.workspaces.findIndex((w) => w.id === d.workspace.id);
    if (i >= 0) S.workspaces[i] = d.workspace; else S.workspaces.push(d.workspace);
    if (d.workspace.id === S.wsId) {
      const c = d.workspace.conversations.find((x) => x.id === S.conv);
      if (c) c.unread = 0;
      queueRail(); renderHead(); renderSide();
    }
    return;
  }
  const w = S.workspaces.find((x) => x.id === d.ws);
  if (!w) return;
  if (d.type === "agent") {
    const i = w.agents.findIndex((a) => a.id === d.agent.id);
    if (i >= 0) w.agents[i] = d.agent;
    w.working = w.agents.filter((a) => a.status === "working").length;
    if (w.id === S.wsId) { queueRail(); renderHead(); renderSide(); renderStop(); }
    return;
  }
  if (d.type === "message" || d.type === "message_update") {
    const m = d.message;
    const here = w.id === S.wsId && d.thread === S.conv;
    if (d.type === "message" && ["text", "question", "approval", "connect", "notice"].includes(m.kind)) {
      const c = w.conversations.find((x) => x.id === d.thread);
      if (c) {
        c.last = { from: m.from, text: preview(m), ts: m.ts };
        if (!(here && !document.hidden) && m.from !== "user" && m.from !== "system") c.unread = (c.unread || 0) + 1;
      }
      if (here && !document.hidden && m.from !== "user") markRead();
      if (w.id === S.wsId) queueRail();
    }
    if (here && S.thread) {
      const list = S.thread.messages;
      const i = list.findIndex((x) => x.id === m.id);
      if (i >= 0) list[i] = m; else list.push(m);
      if (m.status !== "waiting" && m.card) S.connecting.delete(m.card.id);
      renderThread(false);
    }
  }
}
function preview(m) {
  if (m.kind === "question") return "Has a question for you";
  if (m.kind === "approval") return "Needs your approval";
  if (m.kind === "connect") return `Needs ${m.card?.app?.name || "an app"} connected`;
  return String(m.text || "").replace(/[*_`#>]/g, "").replace(/\s+/g, " ").slice(0, 120);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && S.thread) markRead(); });

/* ═══ RAIL ═══════════════════════════════════════════════════════════════ */
function groupAvatar(agents) {
  if (agents.length === 1) return AV.svg(agents[0].avatar, 36);
  return `<span class="group-av">${agents.slice(0, 2).map((a) => AV.svg(a.avatar, 25)).join("")}</span>`;
}
function renderRail() {
  const w = cur();
  $("ws-switch").innerHTML = w
    ? `${wsBadge(w)}<span class="ws-name"><b>${esc(w.name)}</b><small>${w.agents.length} agent${w.agents.length === 1 ? "" : "s"}${w.working ? ` · ${w.working} working` : ""}</small></span>${icon("chevDown", "sm")}`
    : `<span class="ws-badge">+</span><span class="ws-name"><b>No workspace yet</b><small>Create one to start</small></span>`;
  $("agent-new").disabled = $("foot-new").disabled = $("foot-files").disabled = !w;
  const box = $("convs");
  const working = S.workspaces.reduce((n, x) => n + (x.working || 0), 0);
  $("alive").classList.toggle("busy", working > 0);
  $("alive").querySelector("span").textContent = working ? `${working} agent${working === 1 ? " is" : "s are"} working` : "Agents keep working while CantoWork is open";
  if (!w) { box.innerHTML = ""; return; }
  const rows = [];
  const conv = (id) => w.conversations.find((c) => c.id === id) || {};
  const nameOf = (from) => from === "user" ? "You" : agentOf(from, w)?.name || "";
  const f = S.filter;
  if (w.agents.length && (!f || "team chat".includes(f) || w.name.toLowerCase().includes(f))) {
    const c = conv("team");
    const who = c.last && nameOf(c.last.from);
    rows.push(`<button class="conv${S.conv === "team" ? " on" : ""}" data-conv="team">
      <span class="c-av">${groupAvatar(w.agents)}</span>
      <span class="c-body"><span class="c-top"><b>Team chat</b><time>${when(c.last?.ts)}</time></span>
      <span class="c-sub">${c.last ? esc((who ? who + ": " : "") + c.last.text) : "Everyone in " + esc(w.name)}</span></span>
      ${c.unread ? `<span class="unread" title="${c.unread} new"></span>` : ""}</button>`);
  }
  for (const a of w.agents) {
    if (f && !(a.name + " " + (a.role || "")).toLowerCase().includes(f)) continue;
    const c = conv(a.id);
    const st = statusOf(a);
    const sub = st === "working" && a.doing ? `<span class="c-sub working">${esc(a.doing)}</span>`
      : st === "waiting" ? `<span class="c-sub needs">Waiting for you</span>`
      : `<span class="c-sub">${esc(c.last?.text || a.role || "Ready to work")}</span>`;
    rows.push(`<button class="conv${S.conv === a.id ? " on" : ""}" data-conv="${a.id}">
      <span class="c-av">${AV.svg(a.avatar, 36)}<span class="dot ${st}"></span></span>
      <span class="c-body"><span class="c-top"><b>${esc(a.name)}</b>${a.lead ? `<span class="lead-tag">Lead</span>` : ""}<time>${when(c.last?.ts)}</time></span>${sub}</span>
      ${c.unread ? `<span class="unread" title="${c.unread} new"></span>` : ""}</button>`);
  }
  box.innerHTML = rows.join("") || (w.agents.length ? `<div class="empty-small" style="margin:8px">No agents match “${esc(S.filter)}”</div>` : "");
  box.querySelectorAll("[data-conv]").forEach((b) => b.onclick = () => openConv(b.dataset.conv));
}

function wsMenu(anchor) {
  const items = S.workspaces.map((w) => `<button class="mi" data-ws="${w.id}">${wsBadge(w)}<span>${esc(w.name)}</span>${w.id === S.wsId ? `<span class="tick">${icon("check", "sm")}</span>` : ""}</button>`).join("");
  const w = cur();
  menu(anchor, `${items ? `<div class="mh">Workspaces</div>${items}` : ""}<button class="mi" data-act="new">${icon("plus", "sm")}<span>New workspace</span></button>
    ${w ? `<div class="sep"></div><button class="mi" data-act="folder">${icon("folder", "sm")}<span>Open shared folder</span></button><button class="mi" data-act="edit">${icon("settings", "sm")}<span>Workspace settings</span></button><button class="mi danger" data-act="del">${icon("trash", "sm")}<span>Delete workspace</span></button>` : ""}`,
  (el) => {
    if (el.dataset.ws) return selectWorkspace(el.dataset.ws);
    const act = el.dataset.act;
    if (act === "new") newWorkspace();
    if (act === "edit") newWorkspace(w);
    if (act === "folder") openFolder(w);
    if (act === "del") deleteWorkspace(w);
  });
}
function deleteWorkspace(w) {
  confirmBox(`Delete “${w.name}”?`, "Its agents, chats and routines are deleted. Files in the shared folder stay on your computer.", "Delete", async () => {
    await api(`/api/agents/workspaces/${w.id}`, { method: "DELETE" });
    await loadWorkspaces();
    selectWorkspace(S.workspaces[0]?.id || "");
  });
}
function menu(anchor, html, onPick) {
  document.querySelectorAll(".menu").forEach((m) => m.remove());
  const m = document.createElement("div");
  m.className = "menu";
  m.innerHTML = html;
  document.body.appendChild(m);
  const r = anchor.getBoundingClientRect();
  m.style.left = Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8)) + "px";
  m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8) + "px";
  m.querySelectorAll(".mi").forEach((b) => b.onclick = () => { m.remove(); onPick(b); });
  setTimeout(() => document.addEventListener("mousedown", function off(e) { if (!m.contains(e.target)) { m.remove(); document.removeEventListener("mousedown", off); } }), 0);
}

/* ═══ MODALS ═════════════════════════════════════════════════════════════ */
function modal(html, wide = false) {
  const s = document.createElement("div");
  s.className = "scrim";
  s.innerHTML = wide ? html : `<div class="modal">${html}</div>`;
  document.body.appendChild(s);
  const close = () => { s.remove(); document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  s.addEventListener("mousedown", (e) => { if (e.target === s && !wide) close(); });
  s.querySelectorAll("[data-x]").forEach((b) => b.onclick = close);
  return { el: s, close };
}
function confirmBox(title, text, ok, run) {
  const m = modal(`<h3>${esc(title)}</h3><p class="sub">${esc(text)}</p><div class="row-end"><button class="btn ghost" data-x>Cancel</button><button class="btn danger" id="cf-ok">${esc(ok)}</button></div>`);
  m.el.querySelector("#cf-ok").onclick = async (e) => {
    e.currentTarget.disabled = true;
    try { await run(); m.close(); } catch (err) { toast(err.message, true); e.currentTarget.disabled = false; }
  };
}
function newWorkspace(edit = null) {
  let color = edit ? edit.color : Math.floor(Math.random() * 10), folder = "";
  const m = modal(`<h3>${edit ? "Workspace settings" : "New workspace"}</h3>
    <p class="sub">${edit ? "Rename it or give it a new colour." : "A workspace is a team: its agents share a folder, see each other and work together in a team chat."}</p>
    <div class="field"><label>Name <span class="req">*</span></label><input class="inp" id="nw-name" maxlength="60" placeholder="e.g. Marketing, Product launch, My company" value="${esc(edit?.name || "")}"></div>
    <div class="field"><label>What's it for? <small>Optional</small></label><input class="inp" id="nw-desc" maxlength="300" placeholder="e.g. Run the Q4 launch" value="${esc(edit?.description || "")}"></div>
    <div class="field"><label>Colour</label><div class="swatches" id="nw-sw"></div></div>
    ${edit ? "" : `<div class="field"><label>Shared folder <small>Optional</small></label><div class="folder-pick"><input class="inp" id="nw-folder" readonly placeholder="CantoWork makes one for you"><button class="btn" id="nw-pick">${icon("folder", "sm")}Choose</button></div></div>`}
    <div class="row-end"><button class="btn ghost" data-x>Cancel</button><button class="btn primary" id="nw-ok">${edit ? "Save" : "Create workspace"}</button></div>`);
  const sw = m.el.querySelector("#nw-sw");
  const paint = () => {
    sw.innerHTML = S.meta.colors.map((c, i) => `<button class="sw${i === color ? " on" : ""}" style="background:${c}" data-i="${i}" title="Colour"></button>`).join("");
    sw.querySelectorAll(".sw").forEach((b) => b.onclick = () => { color = +b.dataset.i; paint(); });
  };
  paint();
  const name = m.el.querySelector("#nw-name");
  setTimeout(() => name.focus(), 30);
  m.el.querySelector("#nw-pick")?.addEventListener("click", async () => {
    try { const r = await api("/api/agents/pick-folder", { method: "POST" }); if (r.path) { folder = r.path; m.el.querySelector("#nw-folder").value = r.path; } }
    catch (e) { toast(e.message, true); }
  });
  const go = async () => {
    if (!name.value.trim()) { name.focus(); return; }
    const desc = m.el.querySelector("#nw-desc").value;
    try {
      if (edit) {
        await api(`/api/agents/workspaces/${edit.id}`, { method: "PATCH", body: { name: name.value, description: desc, color } });
        await loadWorkspaces(); renderRail(); renderHead(); renderSide();
      } else {
        const w = await api("/api/agents/workspaces", { method: "POST", body: { name: name.value, description: desc, color, folder } });
        await loadWorkspaces();
        selectWorkspace(w.id);
      }
      m.close();
    } catch (e) { toast(e.message, true); }
  };
  m.el.querySelector("#nw-ok").onclick = go;
  name.onkeydown = (e) => { if (e.key === "Enter") go(); };
}

/* ═══ EMPTY STATES ═══════════════════════════════════════════════════════ */
function heroArt() {
  const set = [{ style: "buddy", variant: 0, color: 6 }, { style: "bot", variant: 1, color: 5 }, { style: "buddy", variant: 3, color: 2 }, { style: "mark", variant: 8, color: 0 }, { style: "buddy", variant: 7, color: 8 }];
  return set.map((a) => AV.svg(a, 44)).join("");
}
function renderNoWorkspace() {
  $("main").innerHTML = `<div class="hero"><div class="hero-in">
    <div class="hero-art">${heroArt()}</div>
    <h1>Build your team of agents</h1>
    <p class="lede">Agents work like teammates who never get tired. Give each one a role, tools and apps, and they work together on what you ask until it's done.</p>
    <div class="cta"><button class="btn primary lg" id="h-new">${icon("plus", "sm")}Create a workspace</button></div>
    <div class="feat">
      <div><span class="f-ico">${icon("users", "sm")}</span><b>A real team</b><span>Agents in a workspace see each other, hand work off and report back in a shared team chat.</span></div>
      <div><span class="f-ico">${icon("repeat", "sm")}</span><b>Routines</b><span>Schedule recurring work, like a morning briefing, and agents run it on time.</span></div>
      <div><span class="f-ico">${icon("shield", "sm")}</span><b>You stay in charge</b><span>Sending, posting, deleting and paying always wait for your approval.</span></div>
    </div></div></div>`;
  $("h-new").onclick = () => newWorkspace();
}
function renderNoAgents() {
  const w = cur();
  $("main").innerHTML = `<div class="hero"><div class="hero-in">
    <h1>Add the first agent to ${esc(w.name)}</h1>
    <p class="lede">Start from a template or build one from scratch. The first agent leads the team; add more and they work together.</p>
    <div class="tpl-grid" id="h-tpls"></div></div></div>`;
  const box = $("h-tpls");
  box.innerHTML = S.meta.templates.map((t) => tplCard(t)).join("");
  box.querySelectorAll(".tpl").forEach((b) => b.onclick = () => openWizard(null, b.dataset.tpl));
}
function tplCard(t, on = false) {
  const art = t.id === "blank" ? `<span class="t-plus">${icon("plus")}</span>` : `<span class="t-art">${AV.svg(t.agent.avatar, 40)}</span>`;
  return `<button class="tpl${on ? " on" : ""}" data-tpl="${t.id}">${art}<b>${esc(t.name)}</b><span>${esc(t.desc)}</span><span class="t-check">${icon("check", "xs")}</span></button>`;
}

/* ═══ CHAT ═══════════════════════════════════════════════════════════════ */
function renderChat() {
  $("main").innerHTML = `<header class="chat-head" id="chat-head"></header>
    <div class="thread" id="thread"><div class="thread-in" id="thread-in"></div></div>
    <div class="dock"><div class="dock-in"><div id="ask-slot"></div><div class="composer">
      <textarea id="input" rows="1" placeholder=""></textarea>
      <div class="composer-bar"><button class="icon-btn" id="mention" title="Mention an agent">${icon("at")}</button><span class="spacer"></span><span id="stop-slot"></span><button class="send-btn" id="send" disabled title="Send (Enter)">${icon("up")}</button></div>
    </div></div></div>`;
  renderHead();
  const ta = $("input");
  const fit = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 220) + "px"; ta.style.overflowY = ta.scrollHeight > 220 ? "auto" : "hidden"; $("send").disabled = !ta.value.trim(); };
  ta.addEventListener("input", fit);
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !PK?.menuOpen) { e.preventDefault(); send(); } });
  $("send").onclick = send;
  $("mention").onclick = () => {
    const at = ta.selectionStart ?? ta.value.length;
    const pre = ta.value.slice(0, at), sp = pre && !/\s$/.test(pre) ? " " : "";
    ta.value = pre + sp + "@" + ta.value.slice(at);
    ta.focus(); ta.selectionStart = ta.selectionEnd = at + sp.length + 1;
    ta.dispatchEvent(new Event("input"));
  };
  const w = cur();
  const a = agentOf(S.conv);
  ta.placeholder = a ? `Message ${a.name}` : `Message the team · @mention an agent, or ${w.agents.find((x) => x.lead)?.name || "the lead"} picks it up`;
  PK = window.PromptKit?.attach(ta, { apps: async () => cur().agents.map((x) => ({ slug: x.id, token: x.name.replace(/[^\w]/g, ""), label: x.name, logo: AV.dataUrl(x.avatar), sub: x.role || "Agent", connected: false })) });
  renderStop();
  ta.focus();
}
function renderStop() {
  const slot = $("stop-slot");
  if (!slot) return;
  const a = agentOf(S.conv);
  const busy = a ? ["working", "waiting"].includes(a.status) : false;
  slot.innerHTML = busy ? `<button class="stop-btn" id="stop" title="Stop what ${esc(a.name)} is doing">${icon("stop")}Stop</button>` : "";
  if (busy) $("stop").onclick = () => stopAgent(a);
}
function stopAgent(a) {
  api(`/api/agents/workspaces/${S.wsId}/agents/${a.id}/stop`, { method: "POST" }).then(() => toast(`${a.name} stopped`)).catch((e) => toast(e.message, true));
}
function renderHead() {
  const h = $("chat-head");
  const w = cur();
  if (!h || !w) return;
  const a = agentOf(S.conv);
  const panelBtn = `<button class="icon-btn${S.side ? " on" : ""}" id="h-side" title="${S.side ? "Hide" : "Show"} details">${icon("panel")}</button>`;
  if (!a) {
    h.innerHTML = `<span class="h-av"><span class="stack">${w.agents.slice(0, 3).map((x) => AV.svg(x.avatar, 24)).join("")}</span></span>
      <span class="h-t"><b>Team chat</b><small><span>${esc(w.name)} · ${w.agents.length} agent${w.agents.length === 1 ? "" : "s"}${w.working ? ` · ${w.working} working` : ""}</span></small></span>
      <div class="h-actions"><button class="icon-btn" id="h-add" title="Add an agent">${icon("userPlus")}</button>${panelBtn}</div>`;
    $("h-add").onclick = () => openWizard();
  } else {
    const st = statusOf(a);
    h.innerHTML = `<span class="h-av">${AV.svg(a.avatar, 26)}</span>
      <span class="h-t"><b>${esc(a.name)}</b><small><span class="st ${st}"><i></i>${STATUS_LABEL[st]}</span>${st === "working" && a.doing ? `<span>· ${esc(a.doing)}</span>` : ""}</small></span>
      <div class="h-actions">
        <button class="icon-btn" id="h-pause" title="${a.paused ? "Resume" : "Pause"} ${esc(a.name)}">${icon(a.paused ? "play" : "pause")}</button>
        <button class="icon-btn" id="h-edit" title="Edit ${esc(a.name)}">${icon("edit")}</button>
        ${panelBtn}
        <button class="icon-btn" id="h-more" title="More">${icon("more")}</button></div>`;
    $("h-pause").onclick = () => api(`/api/agents/workspaces/${w.id}/agents/${a.id}`, { method: "PATCH", body: { paused: !a.paused } }).catch((e) => toast(e.message, true));
    $("h-edit").onclick = () => openWizard(a);
    $("h-more").onclick = (e) => agentMenu(e.currentTarget, a);
  }
  $("h-side").onclick = () => setSide(!S.side);
}
function agentMenu(anchor, a) {
  const w = cur();
  menu(anchor, `
    ${a.lead ? "" : `<button class="mi" data-act="lead">${icon("crown", "sm")}<span>Make team lead</span></button>`}
    <button class="mi" data-act="routine">${icon("repeat", "sm")}<span>Add a routine</span></button>
    <button class="mi" data-act="memory">${icon("brain", "sm")}<span>What ${esc(a.name)} remembers</span></button>
    ${(a.always_allow || []).length ? `<button class="mi" data-act="perm">${icon("shield", "sm")}<span>Reset “Always allow”</span></button>` : ""}
    <div class="sep"></div><button class="mi danger" data-act="del">${icon("trash", "sm")}<span>Delete agent</span></button>`, (el) => {
    const act = el.dataset.act;
    const patch = (body) => api(`/api/agents/workspaces/${w.id}/agents/${a.id}`, { method: "PATCH", body }).catch((e) => toast(e.message, true));
    if (act === "lead") patch({ lead: true }).then(() => loadWorkspaces().then(() => { renderRail(); renderHead(); renderSide(); }));
    if (act === "perm") patch({ always_allow: [] }).then(() => toast("Actions will ask again"));
    if (act === "memory") memoryModal(a);
    if (act === "routine") routineModal(a);
    if (act === "del") confirmBox(`Delete ${a.name}?`, "Its chat, memory and routines are deleted. Files it made stay in the shared folder.", "Delete", async () => {
      await api(`/api/agents/workspaces/${w.id}/agents/${a.id}`, { method: "DELETE" });
      await loadWorkspaces(); selectWorkspace(w.id, "team");
    });
  });
}
function memoryModal(a) {
  const mem = a.memory || [];
  const m = modal(`<h3>What ${esc(a.name)} remembers</h3><p class="sub">Facts it saved while working. Remove anything that's wrong.</p>
    <div class="skill-list">${mem.length ? mem.map((x, i) => `<div class="mem-row"><span>${esc(x)}</span><button class="icon-btn" data-i="${i}" title="Forget">${icon("x", "sm")}</button></div>`).join("") : `<div class="empty-small">Nothing yet. It saves facts as it learns about you and your work.</div>`}</div>
    <div class="row-end" style="margin-top:14px"><button class="btn primary" data-x>Done</button></div>`);
  m.el.querySelectorAll("[data-i]").forEach((b) => b.onclick = async () => {
    const next = mem.filter((_, i) => i !== +b.dataset.i);
    try { await api(`/api/agents/workspaces/${cur().id}/agents/${a.id}`, { method: "PATCH", body: { memory: next } }); a.memory = next; m.close(); memoryModal(a); renderSide(); }
    catch (e) { toast(e.message, true); }
  });
}

async function send() {
  const ta = $("input");
  const text = ta.value.trim();
  if (!text || S.sending) return;
  S.sending = true;
  ta.value = ""; ta.dispatchEvent(new Event("input")); PK?.refresh();
  try { await api(`/api/agents/workspaces/${S.wsId}/threads/${S.conv}`, { method: "POST", body: { text } }); }
  catch (e) { toast(e.message, true); ta.value = text; ta.dispatchEvent(new Event("input")); }
  finally { S.sending = false; }
}

/* ── messages ── */
function mentionChips(html) {
  const w = cur();
  if (!w || !html.includes("@")) return html;
  const names = [...w.agents].sort((a, b) => b.name.length - a.name.length);
  let inCode = 0;
  return html.split(/(<[^>]+>)/).map((part) => {
    if (part.startsWith("<")) {
      if (/^<(code|pre|a)\b/i.test(part)) inCode++;
      else if (/^<\/(code|pre|a)>/i.test(part)) inCode = Math.max(0, inCode - 1);
      return part;
    }
    if (inCode) return part;
    return part.replace(/(^|[\s(])@([\w][\w .&;-]{0,48})/g, (all, pre, rest) => {
      const r = rest.toLowerCase();
      for (const a of names) {
        const full = esc(a.name).toLowerCase(), compact = a.name.replace(/[^\w]/g, "").toLowerCase();
        const used = r.startsWith(full) ? full.length : compact && r.startsWith(compact) ? compact.length : 0;
        if (used) return `${pre}<span class="mention">${AV.svg(a.avatar, 16)}${esc(a.name)}</span>${rest.slice(used)}`;
      }
      return all;
    });
  }).join("");
}
function md(text) {
  const html = window.CantoMd ? CantoMd.render(CantoMd.clean(text)) : `<p>${esc(text)}</p>`;
  return mentionChips(html);
}

let renderQueued = false, scrollWanted = false;
function renderThread(scroll) {
  scrollWanted = scrollWanted || scroll;
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => { renderQueued = false; const s = scrollWanted; scrollWanted = false; doRenderThread(s); });
}
/* Messages are grouped like the main chat: consecutive messages from one
   sender share one avatar + name, and an agent's work (its activity
   timeline) sits above its reply. */
function doRenderThread(forceScroll) {
  const box = $("thread-in"), th = $("thread");
  if (!box || !S.thread) return;
  const nearBottom = th.scrollHeight - th.scrollTop - th.clientHeight < 160;
  const w = cur();
  const html = [];
  let g = null, prevTs = 0;
  const flush = () => { if (g) html.push(groupHtml(g, w)); g = null; };
  for (const m of S.thread.messages) {
    if (m.kind === "work" && !(m.steps || []).length && m.status === "done" && !m.trigger) continue;
    if (!prevTs || m.ts - prevTs > 1800) {
      flush();
      html.push(`<div class="tsep">${new Date(m.ts * 1000).toLocaleString([], prevTs ? { weekday: "short", hour: "numeric", minute: "2-digit" } : { weekday: "long", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</div>`);
    }
    prevTs = m.ts;
    if (m.kind === "notice") { flush(); html.push(`<div class="notice${m.error ? " err" : ""}">${esc(m.text)}</div>`); continue; }
    // a new job (its work line) starts a new group once the agent has already replied
    if (!g || g.from !== m.from || (m.kind === "work" && g.msgs.some((x) => x.kind === "text"))) { flush(); g = { from: m.from, msgs: [] }; }
    g.msgs.push(m);
  }
  flush();
  if (!S.thread.messages.length) html.push(`<div class="notice" style="margin-top:40px">No messages yet</div>`);
  box.innerHTML = html.join("");
  for (const m of S.thread.messages) { S.seen.add(m.id); (m.steps || []).forEach((_, i) => S.seenSteps.add(`${m.id}:${i}`)); }
  wireThread(box);
  renderAsk();
  if (forceScroll || nearBottom) th.scrollTop = th.scrollHeight;
}
function groupHtml(g, w) {
  const isNew = g.msgs.some((m) => !S.seen.has(m.id)) ? " new" : "";
  if (g.from === "user") {
    return `<div class="msg user${isNew}">${g.msgs.map((m) => `<div class="bubble">${mentionChips(esc(m.text))}</div>`).join("")}</div>`;
  }
  const a = agentOf(g.from, w);
  const lastText = g.msgs.map((m) => m.kind).lastIndexOf("text");
  return `<div class="msg assistant${isNew}"><div class="msg-av">${a ? AV.svg(a.avatar, 28) : ""}</div><div class="content">
    <div class="msg-name">${esc(a?.name || "Agent")}<time>${timeOf(g.msgs[0].ts)}</time></div>
    ${g.msgs.map((m, i) => partHtml(m, a, i === lastText)).join("")}</div></div>`;
}
function partHtml(m, a, tools = false) {
  if (m.kind === "work") return `<div class="part">${activityHtml(m, a)}</div>`;
  if (m.kind === "question") return `<div class="part">${questionHtml(m)}</div>`;
  if (m.kind === "approval") return `<div class="part">${approvalHtml(m, a)}</div>`;
  if (m.kind === "connect") return `<div class="part">${connectHtml(m, a)}</div>`;
  return `<div class="part"><div class="md">${md(m.text)}</div>${tools ? `<div class="msg-tools"><button class="icon-btn" data-copy="${m.id}" title="Copy">${icon("copy", "sm")}</button></div>` : ""}</div>`;
}
function stepHtml(m, s, i, live) {
  const running = live && s.status === "running";
  const cls = s.status === "error" ? "error" : running ? "running" : "done";
  const fresh = S.seenSteps.has(`${m.id}:${i}`) ? "" : " new";
  return `<div class="step ${cls}${fresh}"><div class="step-ico">${icon(s.status === "error" ? "info" : TOOL_ICON[s.tool] || "sparkle")}</div><div class="step-body">
    <div class="step-label${running ? " shimmer-text" : ""}" title="${esc(s.label)}">${esc(s.label)}</div>${s.detail ? `<div class="step-detail">${esc(s.detail)}</div>` : ""}</div></div>`;
}
function activityHtml(m, a) {
  const trig = m.trigger ? `<div class="trigger">${icon(/^Routine|^Follow-up/.test(m.trigger) ? "repeat" : "chat", "xs")}<span>${esc(m.trigger)}</span></div>` : "";
  return trig + activityBody(m, a);
}
function activityBody(m, a) {
  const steps = m.steps || [];
  const live = m.status === "running";
  const list = steps.map((s, i) => stepHtml(m, s, i, live)).join("");
  if (live) {
    let tail = "";
    if (m.waiting) {
      const left = Math.max(0, m.waiting.until - Date.now() / 1000);
      tail = `<div class="step running"><div class="step-ico">${icon("clock")}</div><div class="step-body"><div class="step-label shimmer-text">Waiting for a model to be free</div>
        <div class="step-detail">${esc(m.waiting.reason)} · retrying in <span data-until="${m.waiting.until}">${dur(left)}</span><button data-retry="${esc(a?.id || "")}">Retry now</button></div></div></div>`;
    } else if (!steps.some((s) => s.status === "running")) {
      tail = `<div class="act-thinking"><span class="shimmer-text">Thinking</span></div>`;
    }
    return `<div class="act live"><div class="act-steps">${list}${tail}</div></div>`;
  }
  const secs = (m.ended || m.ts) - (m.started || m.ts);
  const label = m.interrupted ? "Interrupted when CantoWork restarted" : m.status === "stopped" ? `Stopped after ${dur(secs)}`
    : m.status === "error" ? `Ran into a problem after ${dur(secs)}` : `Worked for ${dur(secs)}`;
  if (!steps.length && m.status === "done") return "";
  const open = S.openWork.has(m.id);
  return `<div class="act done${open ? " open" : ""}" data-work="${m.id}"><button class="act-sum${m.status === "error" ? " err" : ""}" title="${steps.length} step${steps.length === 1 ? "" : "s"}">${label}${steps.length ? icon("chevRight", "sm chev") : ""}</button><div class="act-steps">${list}</div></div>`;
}
function questionHtml(m) {
  const q = m.card?.questions?.[0]?.question || m.card?.title || "A question";
  const waiting = m.status === "waiting";
  const label = waiting ? "Waiting for your answer" : m.status === "expired" ? "Asked you (no longer waiting)" : "Asked you";
  const ans = m.answer ? window.PromptKit?.answerSummary(m.card, m.answer) : "";
  return `<div class="act"><div class="step ${waiting ? "running" : "done"}"><div class="step-ico">${icon("help")}</div><div class="step-body">
    <div class="step-label${waiting ? " shimmer-text" : ""}">${label}</div><div class="step-detail" title="${esc(q)}">${esc(q)}${ans ? ` · ${esc(ans)}` : ""}</div></div></div></div>`;
}
function approvalHtml(m, a) {
  const c = m.card || {};
  if (m.status !== "waiting") {
    const ch = m.answer?.choice;
    const ok = ch === "allow" || ch === "always";
    const text = m.status === "expired" ? `Not answered · ${c.title}` : ch === "always" ? `Always allowed · ${c.title}` : ok ? `Approved · ${c.title}` : `Declined · ${c.title}`;
    return `<div class="req-card resolved${ok ? "" : " no"}"><div class="req-head"><span class="req-logo">${icon(ok ? "check" : "x")}</span><div class="req-title"><b title="${esc(text)}">${esc(text)}</b></div></div></div>`;
  }
  return `<div class="req-card" data-card="${c.id}">
    <div class="req-head"><span class="req-logo">${icon("shield")}</span><div class="req-title"><b title="${esc(c.title)}">${esc(c.title)}</b><small>${esc(a?.name || "An agent")} needs your approval</small></div></div>
    ${c.detail ? `<div class="req-detail">${esc(c.detail)}</div>` : ""}
    <div class="req-actions"><button class="btn ghost" data-choice="deny">Deny</button>${c.no_always ? "" : `<button class="btn" data-choice="always">Always allow</button>`}<button class="btn primary" data-choice="allow">Allow</button></div></div>`;
}
function connectHtml(m, a) {
  const c = m.card || {}, app = c.app || {};
  const logo = app.logo ? `<img src="${esc(app.logo)}" alt="" onerror="this.style.visibility='hidden'">` : icon("puzzle");
  if (m.status !== "waiting") {
    const ch = m.answer?.choice;
    const skipped = ch === "skip" || m.status === "expired";
    const text = m.status === "expired" ? `${app.name} wasn't connected` : skipped ? `Skipped connecting ${app.name}` : `${app.name} connected`;
    return `<div class="req-card resolved${skipped ? " no" : ""}"><div class="req-head"><span class="req-logo">${logo}</span><div class="req-title"><b>${esc(text)}</b></div></div></div>`;
  }
  const busy = S.connecting.has(c.id);
  return `<div class="req-card" data-card="${c.id}">
    <div class="req-head"><span class="req-logo">${logo}</span><div class="req-title"><b>Connect ${esc(app.name)}</b><small>${esc(a?.name || "An agent")} needs it for this task</small></div></div>
    ${c.detail ? `<p class="req-text">${esc(c.detail)}</p>` : ""}
    ${busy ? `<div class="req-state"><span class="spin"></span><span>Finish signing in to ${esc(app.name)} in your browser…</span></div>`
      : `<div class="req-actions"><button class="btn ghost" data-choice="skip">Not now</button><button class="btn primary" data-connect="${esc(app.slug)}">${icon("external", "sm")}Connect ${esc(app.name)}</button></div>`}</div>`;
}
function wireThread(box) {
  box.querySelectorAll("[data-work] .act-sum").forEach((b) => b.onclick = () => {
    const id = b.parentElement.dataset.work;
    S.openWork.has(id) ? S.openWork.delete(id) : S.openWork.add(id);
    b.parentElement.classList.toggle("open");
  });
  box.querySelectorAll("[data-copy]").forEach((b) => b.onclick = () => {
    const m = S.thread?.messages.find((x) => x.id === b.dataset.copy);
    navigator.clipboard?.writeText(m?.text || "").then(() => { b.innerHTML = icon("check", "sm"); setTimeout(() => { b.innerHTML = icon("copy", "sm"); }, 1400); })
      .catch(() => toast("Couldn't copy to the clipboard", true));
  });
  box.querySelectorAll("[data-retry]").forEach((b) => b.onclick = () => { b.disabled = true; api(`/api/agents/agents/${b.dataset.retry}/retry`, { method: "POST" }).catch(() => {}); });
  box.querySelectorAll("[data-card]").forEach((card) => {
    const cid = card.dataset.card;
    card.querySelectorAll("[data-choice]").forEach((b) => b.onclick = () => answerCard(cid, { choice: b.dataset.choice }, card));
    card.querySelectorAll("[data-connect]").forEach((b) => b.onclick = async () => {
      S.connecting.add(cid);
      renderThread(false);
      try { await api(`/api/plugins/${encodeURIComponent(b.dataset.connect)}/connect`, { method: "POST", body: "{}" }); }
      catch (e) { S.connecting.delete(cid); renderThread(false); toast(e.message, true); }
    });
  });
}
async function answerCard(cid, value, el) {
  el?.querySelectorAll("button").forEach((b) => b.disabled = true);
  try { await api(`/api/agents/cards/${cid}`, { method: "POST", body: value }); }
  catch (e) { toast(e.message, true); el?.querySelectorAll("button").forEach((b) => b.disabled = false); }
}
/* the newest open question docks above the composer */
let askShown = "";
function renderAsk() {
  const slot = $("ask-slot");
  if (!slot || !S.thread) return;
  const q = [...S.thread.messages].reverse().find((m) => m.kind === "question" && m.status === "waiting");
  if (!q) { slot.innerHTML = ""; askShown = ""; return; }
  if (askShown === q.card.id) return;
  askShown = q.card.id;
  const a = agentOf(q.from);
  slot.innerHTML = "";
  slot.appendChild(PromptKit.askCard(q.card, {
    who: a?.name || "Your agent", md,
    onSubmit: (v) => answerCard(q.card.id, v), onSkip: () => answerCard(q.card.id, { skipped: true }),
  }));
}
setInterval(() => document.querySelectorAll("[data-until]").forEach((n) => { n.textContent = dur(Math.max(0, +n.dataset.until - Date.now() / 1000)); }), 1000);

/* ═══ DETAILS PANE ═══════════════════════════════════════════════════════ */
function setSide(open, quiet = false) {
  const can = !!cur()?.agents.length;
  if (!quiet) { S.side = open; store.set("ag:side", open ? "1" : "0"); }
  $("app").classList.toggle("side-open", can && open);
  if (can && open) renderSide();
  if (!quiet) renderHead();
}
function everyText(r) {
  const e = r.every, at = new Date(r.wake_at * 1000);
  const t = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (!e) return `Once · ${when(r.wake_at) === t ? "today" : at.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })} at ${t}`;
  if (e === 1440) return `Every day at ${t}`;
  if (e === 10080) return `Every ${at.toLocaleDateString([], { weekday: "long" })} at ${t}`;
  if (e % 1440 === 0) return `Every ${e / 1440} days at ${t}`;
  if (e % 60 === 0) return `Every ${e / 60 === 1 ? "hour" : e / 60 + " hours"} · next ${t}`;
  return `Every ${e} min · next ${t}`;
}
function routineRows(list, w, showWho) {
  if (!list.length) return "";
  return list.map((r) => {
    const who = showWho ? agentOf(r.agent, w)?.name : "";
    return `<div class="rt" title="${esc(r.text)}">${icon(r.every ? "repeat" : "clock", "sm")}<span class="rt-t"><b>${esc(r.title || r.text)}</b><small>${who ? esc(who) + " · " : ""}${esc(everyText(r))}</small></span><button class="icon-btn danger" data-unroutine="${r.id}" title="Remove">${icon("x", "sm")}</button></div>`;
  }).join("");
}
async function ensurePlugins() {
  if (S.plugins || S.pluginsLoading) return;
  S.pluginsLoading = true;
  try { S.plugins = await api("/api/plugins"); } catch (e) { S.plugins = { plugins: [], connected: {}, error: e.message }; }
  S.pluginsLoading = false;
  renderSide();
}
function appLogos(slugs) {
  if (!slugs.length) return "None";
  if (!S.plugins) { ensurePlugins(); return esc(slugs.join(", ")); }
  return `<span class="logos">${slugs.slice(0, 6).map((p) => { const x = (S.plugins.plugins || []).find((y) => y.slug === p); return x?.logo ? `<img src="${esc(x.logo)}" alt="" title="${esc(x.name)}">` : `<span title="${esc(p)}">${esc(p)}</span>`; }).join("")}${slugs.length > 6 ? ` +${slugs.length - 6}` : ""}</span>`;
}
function renderSide() {
  const box = $("side-in");
  const w = cur();
  if (!box || !w || !S.side || !w.agents.length) return;
  const a = agentOf(S.conv, w);
  const routines = (w.routines || []).filter((r) => !a || r.agent === a.id);
  const head = `<div class="side-head"><span>${a ? "Agent details" : "Team details"}</span><button class="icon-btn" data-close title="Hide details">${icon("x", "sm")}</button></div>`;
  if (a) {
    const st = statusOf(a);
    const model = a.model === "auto" ? "Auto" : (S.meta.models.find((x) => x.id === a.model)?.label || a.model);
    const tools = (a.groups || []).map((g) => S.meta.groups.find((x) => x.id === g)?.name.split(" ")[0]).filter(Boolean).join(", ") || "Chat only";
    box.innerHTML = `${head}
      <div class="who">${AV.svg(a.avatar, 64)}<h4 title="${esc(a.name)}">${esc(a.name)}</h4><p title="${esc(a.role || "")}">${esc(a.role || "Teammate")}${a.lead ? " · Team lead" : ""}</p>
        <span class="st ${st}" title="${esc(a.doing || "")}"><i></i><span>${st === "working" && a.doing ? esc(a.doing) : STATUS_LABEL[st]}</span></span></div>
      <div class="sec"><div class="sec-h">Routines<button data-routine>${icon("plus", "xs")}Add</button></div>
        ${routineRows(routines, w, false) || `<div class="empty-line">No routines yet. Add one, or ask ${esc(a.name)} to check back on something.</div>`}</div>
      <div class="sec"><div class="sec-h">Setup<button data-edit>${icon("edit", "xs")}Edit</button></div>
        <dl class="kv"><dt>Model</dt><dd title="${esc(model)}">${esc(model)}</dd><dt>Vibe</dt><dd>${esc((a.vibe || "professional").replace(/^\w/, (x) => x.toUpperCase()))}</dd>
        <dt>Tools</dt><dd title="${esc(tools)}">${esc(tools)}</dd><dt>Apps</dt><dd>${appLogos(a.plugins || [])}</dd><dt>Skills</dt><dd>${(a.skills || []).length || "None"}</dd></dl></div>
      <div class="sec">
        <button class="side-link" data-mem>${icon("brain", "sm")}Memory<small>${(a.memory || []).length} fact${(a.memory || []).length === 1 ? "" : "s"}</small></button>
        <button class="side-link" data-folder>${icon("folder", "sm")}Shared folder</button>
        ${(a.always_allow || []).length ? `<button class="side-link" data-perm>${icon("shield", "sm")}Always allowed<small>${a.always_allow.length} action${a.always_allow.length === 1 ? "" : "s"} · reset</small></button>` : ""}</div>`;
  } else {
    box.innerHTML = `${head}
      <div class="who"><span class="stack" style="justify-content:center">${w.agents.slice(0, 4).map((x) => AV.svg(x.avatar, 40)).join("")}</span><h4>${esc(w.name)}</h4><p title="${esc(w.description || "")}">${esc(w.description || `${w.agents.length} agent${w.agents.length === 1 ? "" : "s"}`)}</p></div>
      <div class="sec"><div class="sec-h">Members<button data-add>${icon("plus", "xs")}Add</button></div>
        ${w.agents.map((x) => { const st = statusOf(x); return `<button class="member" data-open="${x.id}"><span class="c-av">${AV.svg(x.avatar, 30)}<span class="dot ${st}"></span></span><span class="m-t"><b><span>${esc(x.name)}</span>${x.lead ? `<span class="lead-tag">Lead</span>` : ""}</b><small>${esc(st === "working" && x.doing ? x.doing : st === "waiting" ? "Waiting for you" : x.role || STATUS_LABEL[st])}</small></span></button>`; }).join("")}</div>
      <div class="sec"><div class="sec-h">Routines</div>${routineRows(routines, w, true) || `<div class="empty-line">No routines yet. Open an agent and add one.</div>`}</div>
      <div class="sec"><button class="side-link" data-folder>${icon("folder", "sm")}Shared folder</button><button class="side-link" data-wsedit>${icon("settings", "sm")}Workspace settings</button></div>`;
  }
  box.querySelector("[data-close]").onclick = () => setSide(false);
  box.querySelector("[data-routine]")?.addEventListener("click", () => routineModal(a));
  box.querySelector("[data-edit]")?.addEventListener("click", () => openWizard(a));
  box.querySelector("[data-mem]")?.addEventListener("click", () => memoryModal(a));
  box.querySelector("[data-folder]")?.addEventListener("click", () => openFolder(w));
  box.querySelector("[data-wsedit]")?.addEventListener("click", () => newWorkspace(w));
  box.querySelector("[data-add]")?.addEventListener("click", () => openWizard());
  box.querySelector("[data-perm]")?.addEventListener("click", () => api(`/api/agents/workspaces/${w.id}/agents/${a.id}`, { method: "PATCH", body: { always_allow: [] } }).then(() => toast("Actions will ask again")).catch((e) => toast(e.message, true)));
  box.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => openConv(b.dataset.open));
  box.querySelectorAll("[data-unroutine]").forEach((b) => b.onclick = () => {
    b.disabled = true;
    api(`/api/agents/workspaces/${w.id}/jobs/${b.dataset.unroutine}`, { method: "DELETE" }).catch((e) => { toast(e.message, true); b.disabled = false; });
  });
}

/* a routine: the agent gets this task on a schedule (core/agent_teams.add_routine) */
function routineModal(a) {
  if (!a) return;
  const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  let kind = "daily";
  const m = modal(`<h3>New routine for ${esc(a.name)}</h3><p class="sub">${esc(a.name)} gets this task on the schedule you pick and works on it like any other message.</p>
    <div class="field"><label>Name <small>Optional</small></label><input class="inp" id="r-title" maxlength="80" placeholder="e.g. Morning briefing"></div>
    <div class="field"><label>What should ${esc(a.name)} do? <span class="req">*</span></label><textarea class="inp" id="r-text" maxlength="4000" placeholder="e.g. Check my inbox and calendar, then post a short summary of what needs me today"></textarea></div>
    <div class="field"><label>When</label><div class="seg" id="r-kind"><button data-k="daily" class="on">Daily</button><button data-k="weekly">Weekly</button><button data-k="hours">Every few hours</button><button data-k="once">Once</button></div></div>
    <div class="two" id="r-when"></div>
    <div class="row-end"><button class="btn ghost" data-x>Cancel</button><button class="btn primary" id="r-ok">Add routine</button></div>`);
  const el = (s) => m.el.querySelector(s);
  const pad = (n) => String(n).padStart(2, "0");
  const paintWhen = () => {
    m.el.querySelectorAll("#r-kind button").forEach((b) => b.classList.toggle("on", b.dataset.k === kind));
    const soon = new Date(Date.now() + 3600e3);
    el("#r-when").innerHTML = kind === "daily" ? `<div class="field"><label>Time</label><input class="inp" type="time" id="r-time" value="08:00"></div>`
      : kind === "weekly" ? `<div class="field"><label>Day</label><select class="inp" id="r-day">${DAYS.map((d, i) => `<option value="${i}" ${i === 1 ? "selected" : ""}>${d}</option>`).join("")}</select></div><div class="field"><label>Time</label><input class="inp" type="time" id="r-time" value="09:00"></div>`
      : kind === "hours" ? `<div class="field"><label>Every</label><select class="inp" id="r-hours">${[1, 2, 3, 4, 6, 8, 12].map((h) => `<option value="${h}" ${h === 4 ? "selected" : ""}>${h} hour${h === 1 ? "" : "s"}</option>`).join("")}</select></div>`
      : `<div class="field"><label>Date and time</label><input class="inp" type="datetime-local" id="r-at" value="${soon.getFullYear()}-${pad(soon.getMonth() + 1)}-${pad(soon.getDate())}T${pad(soon.getHours())}:00"></div>`;
  };
  m.el.querySelectorAll("#r-kind button").forEach((b) => b.onclick = () => { kind = b.dataset.k; paintWhen(); });
  paintWhen();
  setTimeout(() => el("#r-text").focus(), 30);
  el("#r-ok").onclick = async (e) => {
    const text = el("#r-text").value.trim();
    if (!text) { el("#r-text").focus(); return; }
    let first = 0, every = 0;
    const now = new Date();
    if (kind === "daily" || kind === "weekly") {
      const [hh, mm] = (el("#r-time").value || "08:00").split(":").map(Number);
      const d = new Date(now); d.setHours(hh, mm, 0, 0);
      if (kind === "weekly") { d.setDate(d.getDate() + ((+el("#r-day").value - d.getDay() + 7) % 7)); if (d <= now) d.setDate(d.getDate() + 7); every = 10080; }
      else { if (d <= now) d.setDate(d.getDate() + 1); every = 1440; }
      first = d.getTime() / 1000;
    } else if (kind === "hours") {
      every = +el("#r-hours").value * 60;
      first = Date.now() / 1000 + every * 60;
    } else {
      const d = new Date(el("#r-at").value);
      if (isNaN(d) || d <= now) { toast("Pick a time in the future", true); return; }
      first = d.getTime() / 1000;
    }
    e.currentTarget.disabled = true;
    try {
      await api(`/api/agents/workspaces/${S.wsId}/agents/${a.id}/routines`, { method: "POST", body: { title: el("#r-title").value, text, first_at: first, every } });
      m.close();
      if (!S.side) setSide(true);
      toast("Routine added");
    } catch (err) { toast(err.message, true); e.currentTarget.disabled = false; }
  };
}

/* ═══ THE WIZARD ═════════════════════════════════════════════════════════ */
const STEPS = ["Template", "Identity", "Tools", "Apps", "Skills", "About you"];
const GROUP_ICON = { files: "folder", web: "globe", code: "terminal", media: "image", sales: "target", planning: "brain", computer: "monitor", helpers: "users" };
const VIBE_LINE = {
  professional: (n) => `I'm ${n}. Tell me what you need and I'll handle it end to end — clearly and on time.`,
  friendly: (n) => `Hi there! I'm ${n}. Happy to take things off your plate — what should we tackle first?`,
  concise: (n) => `${n}. Ready. Send a task.`,
  creative: (n) => `${n} here — let's make something people remember. What are we dreaming up?`,
  casual: (n) => `hey, ${n.toLowerCase()} here. throw me something and i'll keep at it till it's done`,
  expert: (n) => `I'm ${n}. Give me the problem and the constraints; I'll work through it properly and show my reasoning.`,
};
const LANGS = ["English", "Sinhala", "Tamil", "Spanish", "French", "German", "Portuguese", "Italian", "Dutch", "Hindi", "Arabic", "Japanese", "Chinese", "Korean", "Russian", "Turkish", "Indonesian"];

function openWizard(edit = null, template = "") {
  const w = cur();
  if (!w) { newWorkspace(); return; }
  const meta = S.meta;
  const base = { name: "", role: "", description: "", vibe: "professional", model: "auto", avatar: { style: "buddy", variant: Math.floor(Math.random() * 12), color: Math.floor(Math.random() * 10) },
    groups: [...meta.default_groups], plugins: [], skills: [], instructions: "", lead: !w.agents.length, profile: { call_me: "", language: "English", notes: "", background: "" } };
  const st = { step: edit ? 1 : 0, tpl: template || "blank", a: edit ? JSON.parse(JSON.stringify({ ...base, ...edit })) : base, avTab: "buddy", appQ: "", skillQ: "", skillCat: "" };
  if (st.a.avatar.style) st.avTab = st.a.avatar.style === "pixel" ? "mark" : st.a.avatar.style;
  if (st.a.avatar.image) st.avTab = "upload";
  // carry the user's details over from the last agent they made
  if (!edit) {
    const prev = S.workspaces.flatMap((x) => x.agents).filter((x) => x.profile && (x.profile.call_me || x.profile.notes)).pop();
    if (prev) st.a.profile = { ...prev.profile };
  }
  const applyTemplate = (id) => {
    st.tpl = id;
    const t = meta.templates.find((x) => x.id === id);
    const keep = { profile: st.a.profile, lead: st.a.lead || !!t?.agent?.lead };
    st.a = JSON.parse(JSON.stringify({ ...base, ...(t?.agent || {}), ...keep, template: id }));
    if (id === "blank") st.a.avatar = base.avatar;
    st.avTab = st.a.avatar.style === "pixel" ? "mark" : st.a.avatar.style || "buddy";
  };
  if (template && !edit) { applyTemplate(template); st.step = 1; }

  const m = modal(`<div class="wiz" id="wiz"><div class="wiz-head"><div><h2>${edit ? `Edit ${esc(edit.name)}` : "Create an agent"}</h2><small>in ${esc(w.name)}</small></div><span class="spacer"></span><div class="stepper" id="wz-steps"></div><span class="spacer"></span><button class="icon-btn" data-x title="Close">${icon("x")}</button></div>
    <div class="wiz-body" id="wz-body"><div class="wiz-main" id="wz-main"></div><aside class="wiz-side" id="wz-side"></aside></div>
    <div class="wiz-foot"><button class="btn ghost" id="wz-back">Back</button><span class="hint" id="wz-hint"></span><span class="spacer"></span><button class="btn primary lg" id="wz-next"></button></div></div>`, true);
  const el = (id) => m.el.querySelector("#" + id);

  const firstStep = edit ? 1 : 0;
  const paintSteps = () => {
    el("wz-steps").innerHTML = STEPS.map((s, i) => i < firstStep ? "" : `${i > firstStep ? '<span class="stp-line"></span>' : ""}<button class="stp${i === st.step ? " on" : i < st.step ? " done" : ""}" data-s="${i}" ${i > st.step && !valid() ? "disabled" : ""}><span class="n">${i < st.step ? icon("check", "xs") : i + (edit ? 0 : 1)}</span><span class="l">${s}</span></button>`).join("");
    el("wz-steps").querySelectorAll(".stp").forEach((b) => b.onclick = () => { if (+b.dataset.s <= st.step || valid()) { st.step = +b.dataset.s; paint(); } });
  };
  const valid = () => st.step !== 1 || !!st.a.name.trim();
  const paintSide = () => {
    const a = st.a;
    const side = el("wz-side");
    if (st.step === 0) { el("wz-body").classList.add("full"); side.innerHTML = ""; return; }
    el("wz-body").classList.remove("full");
    const appsHtml = a.plugins.length ? `<span class="logos">${a.plugins.slice(0, 6).map((p) => { const x = (S.plugins?.plugins || []).find((y) => y.slug === p); return x?.logo ? `<img src="${esc(x.logo)}" alt="" title="${esc(x.name)}">` : ""; }).join("")}${a.plugins.length > 6 ? `+${a.plugins.length - 6}` : ""}</span>` : "None";
    const model = a.model === "auto" ? "Auto" : (meta.models.find((x) => x.id === a.model)?.label || a.model);
    side.innerHTML = `<div class="ws-k">Live preview</div>
      <div class="pv"><div class="pv-av">${AV.svg(a.avatar, 72)}</div>
      <h4>${esc(a.name.trim() || "New agent")}</h4><div class="pv-role">${esc(a.role || "Your new teammate")}</div>
      <blockquote>${esc((VIBE_LINE[a.vibe] || VIBE_LINE.professional)(a.name.trim() || "your new agent"))}</blockquote>
      <dl><dt>Vibe</dt><dd>${esc(a.vibe[0].toUpperCase() + a.vibe.slice(1))}</dd><dt>Model</dt><dd>${esc(model)}</dd>
      <dt>Tools</dt><dd>${a.groups.length ? a.groups.map((g) => meta.groups.find((x) => x.id === g)?.name.split(" ")[0]).join(", ") : "Chat only"}</dd>
      <dt>Apps</dt><dd>${appsHtml}</dd><dt>Skills</dt><dd>${a.skills.length || "None"}</dd>
      <dt>Team</dt><dd>${a.lead ? "Lead of " : "Member of "}${esc(w.name)}</dd></dl></div>`;
  };
  const paint = () => {
    paintSteps(); paintSide();
    const main = el("wz-main");
    const head = (t, sub) => `<h3>${t}</h3><p class="sub">${sub}</p>`;
    el("wz-back").style.visibility = st.step > firstStep ? "visible" : "hidden";
    const last = st.step === STEPS.length - 1;
    el("wz-next").innerHTML = last ? (edit ? "Save changes" : "Create agent") : `Next: ${STEPS[st.step + 1]}${icon("chevRight", "sm")}`;
    el("wz-hint").textContent = edit ? "Changes apply to the next task" : "";
    if (st.step === 0) {
      main.innerHTML = head("Choose a starting point", "Pick a template to get going quickly, or build your agent from scratch. You can change everything later.")
        + `<div class="tpl-grid" style="margin-top:0">${meta.templates.map((t) => tplCard(t, t.id === st.tpl)).join("")}</div>`;
      main.querySelectorAll(".tpl").forEach((b) => { b.onclick = () => { applyTemplate(b.dataset.tpl); paint(); }; b.ondblclick = () => { applyTemplate(b.dataset.tpl); next(); }; });
    } else if (st.step === 1) identityStep(main, head);
    else if (st.step === 2) toolsStep(main, head);
    else if (st.step === 3) appsStep(main, head);
    else if (st.step === 4) skillsStep(main, head);
    else profileStep(main, head);
  };

  function identityStep(main, head) {
    const a = st.a;
    main.innerHTML = head("Identity & model", "Give your agent a name, a face and a personality.") + `
      <div class="two"><div class="field"><label>Name <span class="req">*</span></label><input class="inp" id="f-name" maxlength="40" placeholder="e.g. Chief, Inbox Manager, Nova" value="${esc(a.name)}"></div>
      <div class="field"><label>Role <small>Optional</small></label><input class="inp" id="f-role" maxlength="80" placeholder="e.g. Outbound sales" value="${esc(a.role)}"></div></div>
      <div class="field"><label>Avatar</label>
        <div class="av-row"><div class="seg" id="f-avtabs">${AV.STYLES.map((s) => `<button class="${st.avTab === s.id ? "on" : ""}" data-t="${s.id}">${s.name}</button>`).join("")}</div>
        <button class="upl" id="f-upl">${icon("upload", "sm")}Upload image</button><input type="file" id="f-file" accept="image/*" class="hidden"></div>
        <div class="av-grid" id="f-avs"></div>
        <div class="swatches" id="f-colors" style="margin-top:12px"></div></div>
      <div class="field"><label>What does it do? <small>Optional</small></label><textarea class="inp" id="f-desc" maxlength="600" placeholder="e.g. Keeps my inbox at zero and drafts replies in my voice">${esc(a.description)}</textarea></div>
      <div class="field"><label>Vibe</label><div class="chips" id="f-vibe">${meta.vibes.map((v) => `<button class="chip${a.vibe === v ? " on" : ""}" data-v="${v}">${v[0].toUpperCase() + v.slice(1)}</button>`).join("")}</div></div>
      <div class="field"><label>Model</label><div class="chips" id="f-model"><button class="chip${a.model === "auto" ? " on" : ""}" data-m="auto">Auto <small>picks the best free model, switches on limits</small></button></div>
        <select class="inp" id="f-model-sel" style="margin-top:8px"><option value="">Or choose a specific model…</option>${meta.models.map((x) => `<option value="${esc(x.id)}" ${a.model === x.id ? "selected" : ""}>${esc(x.label)} · ${esc(x.provider)}</option>`).join("")}</select></div>`;
    const name = main.querySelector("#f-name");
    name.oninput = () => { a.name = name.value; paintSide(); paintSteps(); };
    main.querySelector("#f-role").oninput = (e) => { a.role = e.target.value; paintSide(); };
    main.querySelector("#f-desc").oninput = (e) => { a.description = e.target.value; };
    main.querySelectorAll("#f-vibe .chip").forEach((b) => b.onclick = () => { a.vibe = b.dataset.v; main.querySelectorAll("#f-vibe .chip").forEach((x) => x.classList.toggle("on", x === b)); paintSide(); });
    main.querySelector("#f-model .chip").onclick = (e) => { a.model = "auto"; e.currentTarget.classList.add("on"); main.querySelector("#f-model-sel").value = ""; paintSide(); };
    main.querySelector("#f-model-sel").onchange = (e) => { a.model = e.target.value || "auto"; main.querySelector("#f-model .chip").classList.toggle("on", a.model === "auto"); paintSide(); };
    const paintAvs = () => {
      const grid = main.querySelector("#f-avs"), colors = main.querySelector("#f-colors");
      main.querySelectorAll("#f-avtabs button").forEach((t) => t.classList.toggle("on", t.dataset.t === st.avTab));
      const style = st.avTab;
      const color = a.avatar.image ? 5 : a.avatar.color;
      grid.innerHTML = Array.from({ length: 12 }, (_, i) => `<button class="av-opt${!a.avatar.image && a.avatar.style === style && a.avatar.variant === i ? " on" : ""}" data-i="${i}">${AV.svg({ style, variant: i, color }, 44)}</button>`).join("");
      grid.querySelectorAll(".av-opt").forEach((b) => b.onclick = () => { a.avatar = { style, variant: +b.dataset.i, color }; paintAvs(); paintSide(); });
      colors.innerHTML = meta.colors.map((c, i) => `<button class="sw${!a.avatar.image && a.avatar.color === i ? " on" : ""}" style="background:${c}" data-i="${i}" title="Colour"></button>`).join("");
      colors.querySelectorAll(".sw").forEach((b) => b.onclick = () => { a.avatar = { style: a.avatar.image ? style : a.avatar.style, variant: a.avatar.variant || 0, color: +b.dataset.i }; paintAvs(); paintSide(); });
    };
    main.querySelectorAll("#f-avtabs button").forEach((t) => t.onclick = () => { st.avTab = t.dataset.t; paintAvs(); });
    main.querySelector("#f-upl").onclick = () => main.querySelector("#f-file").click();
    main.querySelector("#f-file").onchange = (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const img = new Image();
      img.onload = () => {
        const c = document.createElement("canvas"); c.width = c.height = 160;
        const s = Math.min(img.width, img.height), ctx = c.getContext("2d");
        ctx.drawImage(img, (img.width - s) / 2, (img.height - s) / 2, s, s, 0, 0, 160, 160);
        a.avatar = { image: c.toDataURL("image/jpeg", 0.86) };
        paintAvs(); paintSide();
      };
      img.src = URL.createObjectURL(f);
    };
    paintAvs();
    if (!edit) setTimeout(() => name.focus(), 40);
  }

  function toolsStep(main, head) {
    const a = st.a;
    main.innerHTML = head("Tools", "Choose what your agent is allowed to do. Actions with real consequences still ask you first.") + `
      <div class="tool-grid">${meta.groups.map((g) => `<button class="tcard${a.groups.includes(g.id) ? " on" : ""}" data-g="${g.id}"><span class="t-ico">${icon(GROUP_ICON[g.id] || "bolt")}</span><span class="t-txt"><b>${esc(g.name)}</b><span>${esc(g.desc)}</span></span><span class="switch"></span></button>`).join("")}</div>
      <div class="callout"><span class="c-ico">${icon("folder")}</span><span style="min-width:0"><b>Shared workspace folder</b><small title="${esc(w.folder)}">${esc(w.folder)}</small></span><span class="spacer"></span><button class="btn" id="f-open">Open</button></div>
      <button class="toggle-row${a.lead ? " on" : ""}" id="f-lead"><span class="t-txt"><b>Team lead</b><span>Team-chat messages that don't @mention anyone go to the lead, who hands work to the others.</span></span><span class="switch${a.lead ? " on" : ""}"></span></button>`;
    main.querySelectorAll(".tcard").forEach((b) => b.onclick = () => {
      const g = b.dataset.g;
      a.groups = a.groups.includes(g) ? a.groups.filter((x) => x !== g) : [...a.groups, g];
      b.classList.toggle("on", a.groups.includes(g));
      paintSide();
    });
    main.querySelector("#f-open").onclick = () => api(`/api/agents/workspaces/${w.id}/open-folder`, { method: "POST" }).catch((e) => toast(e.message, true));
    main.querySelector("#f-lead").onclick = (e) => { a.lead = !a.lead; e.currentTarget.classList.toggle("on", a.lead); e.currentTarget.querySelector(".switch").classList.toggle("on", a.lead); paintSide(); };
  }

  async function appsStep(main, head) {
    const a = st.a;
    main.innerHTML = head("Apps", "Connect the apps this agent works in — it signs in through your connected accounts, like a teammate would.")
      + `<div class="searchbar"><input class="inp" id="f-appq" placeholder="Search 500+ apps — Gmail, Slack, Notion, GitHub…" value="${esc(st.appQ)}"><span class="count" id="f-appn"></span></div><div class="app-grid" id="f-apps"><div class="empty-small" style="grid-column:1/-1"><span class="spin" style="margin-right:8px"></span>Loading apps…</div></div>`;
    if (!S.plugins) { try { S.plugins = await api("/api/plugins"); } catch (e) { S.plugins = { plugins: [], connected: {}, error: e.message }; } }
    if (st.step !== 3) return;
    const conn = S.plugins.connected || {};
    const paintApps = () => {
      const q = st.appQ.toLowerCase();
      let list = (S.plugins.plugins || []).filter((p) => !q || (p.name + " " + p.slug + " " + (p.categories || []).join(" ")).toLowerCase().includes(q));
      list.sort((x, y) => (a.plugins.includes(y.slug) - a.plugins.includes(x.slug)) || ((!!conn[y.slug]) - (!!conn[x.slug])));
      list = list.slice(0, 60);
      main.querySelector("#f-appn").textContent = `${a.plugins.length} selected`;
      main.querySelector("#f-apps").innerHTML = list.length ? list.map((p) => `<button class="app${a.plugins.includes(p.slug) ? " on" : ""}" data-p="${esc(p.slug)}"><span class="a-logo">${p.logo ? `<img src="${esc(p.logo)}" alt="" onerror="this.style.visibility='hidden'">` : icon("puzzle", "sm")}</span><span class="a-txt"><b>${esc(p.name)}</b><small class="${conn[p.slug] ? "ok" : ""}">${conn[p.slug] ? "Connected" : "Connects when first needed"}</small></span><span class="cbox">${icon("check")}</span></button>`).join("")
        : `<div class="empty-small" style="grid-column:1/-1">${S.plugins.error ? esc(S.plugins.error) : "No apps match that search."}</div>`;
      main.querySelectorAll(".app").forEach((b) => b.onclick = () => {
        const p = b.dataset.p;
        a.plugins = a.plugins.includes(p) ? a.plugins.filter((x) => x !== p) : [...a.plugins, p];
        b.classList.toggle("on"); main.querySelector("#f-appn").textContent = `${a.plugins.length} selected`; paintSide();
      });
    };
    main.querySelector("#f-appq").oninput = (e) => { st.appQ = e.target.value; paintApps(); };
    paintApps(); paintSide();
  }

  function skillsStep(main, head) {
    const a = st.a;
    const cats = [...new Set(meta.skills.map((s) => s.category))];
    main.innerHTML = head("Skills", "Give your agent playbooks from the skill library. It follows them whenever they apply.")
      + `<div class="searchbar"><input class="inp" id="f-sq" placeholder="Search skills" value="${esc(st.skillQ)}"><span class="count" id="f-sn"></span></div>
      <div class="chips" id="f-scat" style="margin-bottom:12px"><button class="chip${!st.skillCat ? " on" : ""}" data-c="">All</button>${cats.map((c) => `<button class="chip${st.skillCat === c ? " on" : ""}" data-c="${esc(c)}">${esc(c.replace(/-/g, " ").replace(/^\w/, (x) => x.toUpperCase()))}</button>`).join("")}</div>
      <div class="skill-list" id="f-skills"></div>`;
    const paintSkills = () => {
      const q = st.skillQ.toLowerCase();
      const list = meta.skills.filter((s) => (!st.skillCat || s.category === st.skillCat) && (!q || (s.name + " " + s.description).toLowerCase().includes(q)));
      main.querySelector("#f-sn").textContent = `${a.skills.length} selected`;
      main.querySelector("#f-skills").innerHTML = list.map((s) => `<button class="skill${a.skills.includes(s.name) ? " on" : ""}" data-s="${esc(s.name)}"><span class="cbox">${icon("check")}</span><span class="s-txt"><b>${esc(s.name.replace(/-/g, " ").replace(/^\w/, (x) => x.toUpperCase()))}<small>${esc(s.category)}</small></b><span>${esc(s.description)}</span></span></button>`).join("") || `<div class="empty-small">No skills match.</div>`;
      main.querySelectorAll(".skill").forEach((b) => b.onclick = () => {
        const n = b.dataset.s;
        a.skills = a.skills.includes(n) ? a.skills.filter((x) => x !== n) : [...a.skills, n];
        b.classList.toggle("on"); main.querySelector("#f-sn").textContent = `${a.skills.length} selected`; paintSide();
      });
    };
    main.querySelector("#f-sq").oninput = (e) => { st.skillQ = e.target.value; paintSkills(); };
    main.querySelectorAll("#f-scat .chip").forEach((b) => b.onclick = () => { st.skillCat = b.dataset.c; main.querySelectorAll("#f-scat .chip").forEach((x) => x.classList.toggle("on", x === b)); paintSkills(); });
    paintSkills();
  }

  function profileStep(main, head) {
    const a = st.a, p = a.profile;
    main.innerHTML = head("About you", "Tell your agent who it works for, and anything it should always keep in mind.") + `
      <div class="two"><div class="field"><label>What to call you</label><input class="inp" id="p-call" maxlength="60" placeholder="e.g. Ryan, or a nickname" value="${esc(p.call_me)}"></div>
      <div class="field"><label>Preferred language</label><select class="inp" id="p-lang">${LANGS.map((l) => `<option ${p.language === l ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>
      <div class="field"><label>Quick notes <small>Optional</small></label><input class="inp" id="p-notes" maxlength="300" placeholder="e.g. Based in Colombo, run a design studio, prefer short updates" value="${esc(p.notes)}"></div>
      <div class="field"><label>Background <small>Optional</small></label><textarea class="inp" id="p-bg" maxlength="1500" placeholder="Your work, projects, clients, tools you use, how you like things done…">${esc(p.background)}</textarea></div>
      <div class="field"><label>Standing instructions <small>Optional</small></label><textarea class="inp" id="p-ins" maxlength="6000" style="min-height:110px" placeholder="Rules it always follows, e.g. “Never email clients before 9am. Copy me on anything over $500. Keep a weekly summary in reports/.”">${esc(a.instructions)}</textarea></div>`;
    const bind = (id, fn) => main.querySelector(id).addEventListener("input", (e) => fn(e.target.value));
    bind("#p-call", (v) => (p.call_me = v)); bind("#p-notes", (v) => (p.notes = v)); bind("#p-bg", (v) => (p.background = v)); bind("#p-ins", (v) => (a.instructions = v));
    main.querySelector("#p-lang").onchange = (e) => (p.language = e.target.value);
  }

  async function next() {
    if (!valid()) { el("wz-main").querySelector("#f-name")?.focus(); toast("Give your agent a name first", true); return; }
    if (st.step < STEPS.length - 1) { st.step++; paint(); el("wz-main").scrollTop = 0; return; }
    const btn = el("wz-next");
    btn.disabled = true;
    try {
      const body = { ...st.a };
      let saved;
      if (edit) saved = await api(`/api/agents/workspaces/${w.id}/agents/${edit.id}`, { method: "PATCH", body });
      else saved = await api(`/api/agents/workspaces/${w.id}/agents`, { method: "POST", body });
      await loadWorkspaces();
      if (edit) { m.close(); renderRail(); renderHead(); renderSide(); toast("Saved"); return; }
      const wiz = el("wiz");
      wiz.style.position = "relative";
      const l = document.createElement("div");
      l.className = "launch";
      l.innerHTML = `<div class="l-in"><div class="l-av">${AV.svg(saved.avatar, 96)}</div><h3>${esc(saved.name)} joined ${esc(w.name)}</h3><p>Send a first task to get started</p></div>`;
      wiz.appendChild(l);
      setTimeout(() => { m.close(); selectWorkspace(w.id, saved.id); }, 1100);
    } catch (e) { toast(e.message, true); btn.disabled = false; }
  }
  el("wz-next").onclick = next;
  el("wz-back").onclick = () => { if (st.step > firstStep) { st.step--; paint(); } };
  m.el.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.tagName === "INPUT" && !e.target.closest(".searchbar")) next(); });
  paint();
}

window.addEventListener("hashchange", () => {
  const m = location.hash.match(/^#\/(ws\w+)(?:\/(\w+))?/);
  if (m && (m[1] !== S.wsId || (m[2] || "") !== S.conv)) selectWorkspace(m[1], m[2] || "");
});
boot();
