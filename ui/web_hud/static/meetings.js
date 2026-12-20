/* ═══════════════════════════════════════════════════════════════════════
   Canto Meetings — page script
   Backend: core/meetings/ · REST /api/meetings/* · WS /ws/meetings
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
const API = location.protocol.startsWith("http") ? "" : "http://127.0.0.1:5000";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const ICONS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4"/>',
  layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
  sparkle: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>', up: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  check: '<path d="M20 6 9 17l-5-5"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
  more: '<circle cx="12" cy="5" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="12" cy="19" r="1.2"/>',
  pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>', play: '<path d="M6 4l14 8-14 8z"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>', download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
  briefcase: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
  book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
  trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4M12 17h.01"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>', calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>', copy: '<rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8"/>',
  ear: '<path d="M6 8.5a6.5 6.5 0 1 1 13 0c0 6-6 6-6 10a3.5 3.5 0 1 1-7 0"/><path d="M15 8.5a2.5 2.5 0 0 0-5 0v1a2 2 0 1 1 0 4"/>',
  userPlus: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>',
  swap: '<path d="M16 3h5v5M21 3l-7 7M8 21H3v-5M3 21l7-7"/>', flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1zM4 22v-7"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>', menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
  video: '<path d="m22 8-6 4 6 4V8z"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
  chevRight: '<path d="m9 18 6-6-6-6"/>',
  chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>', edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
};
const icon = (n, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;
const paintIcons = (root = document) => root.querySelectorAll("[data-ico]").forEach((el) => { el.innerHTML = icon(el.dataset.ico); el.removeAttribute("data-ico"); });

const S = {
  list: [], live: null, sel: null, m: null, tab: "notes", picked: new Set(), settings: {}, templates: {}, yourName: "",
  transcriber: { state: "idle", note: "" }, levels: {}, elapsed: 0, liveAt: 0, follow: true, find: "",
  asks: [], asking: false, turn: "", streamText: "", ws: null,
};

/* ═══ helpers ═══ */
async function api(path, opts = {}) {
  const o = { ...opts, headers: { "Content-Type": "application/json", ...(opts.headers || {}) } };
  if (o.body && typeof o.body !== "string") o.body = JSON.stringify(o.body);
  const r = await fetch(API + path, o);
  let d = {};
  try { d = await r.json(); } catch { /* not json */ }
  if (!r.ok || d.error) throw new Error(d.error || `Request failed (${r.status})`);
  return d;
}
let toastT;
function toast(msg) { const t = $("toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("show"), 3200); }
const fmtT = (sec) => { sec = Math.max(0, Math.floor(sec || 0)); const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`; };
const fmtDur = (sec) => { sec = Math.round(sec || 0); if (sec < 60) return `${sec}s`; const m = Math.round(sec / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };
const day0 = (t) => { const d = new Date(t * 1000); d.setHours(0, 0, 0, 0); return d.getTime(); };
function dayLabel(t) {
  const today = day0(Date.now() / 1000), d = day0(t), diff = Math.round((today - d) / 86400000);
  if (diff === 0) return "Today"; if (diff === 1) return "Yesterday"; if (diff < 7) return "This week"; if (diff < 31) return "This month";
  return new Date(t * 1000).toLocaleDateString(undefined, { month: "long", year: "numeric" });
}
const clock = (t) => new Date(t * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
const dateLong = (t) => new Date(t * 1000).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
const md = (text) => `<div class="cw-md md">${window.CantoMd ? window.CantoMd.render(text || "") : esc(text)}</div>`;

function dialog({ title, body, foot = true, wide = false }) {
  const s = document.createElement("div");
  s.className = "scrim";
  s.innerHTML = `<div class="dlg${wide ? " wide" : ""}" role="dialog" aria-modal="true">
    <div class="dlg-head"><h3>${esc(title)}</h3><button class="icon-btn sm" data-x title="Close">${icon("x")}</button></div>
    <div class="dlg-body">${body}</div>${foot ? '<div class="dlg-foot"></div>' : ""}</div>`;
  document.body.appendChild(s);
  const close = () => { s.remove(); document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  s.addEventListener("mousedown", (e) => { if (e.target === s) close(); });
  s.querySelector("[data-x]").onclick = close;
  return { el: s, q: (sel) => s.querySelector(sel), qa: (sel) => s.querySelectorAll(sel), foot: s.querySelector(".dlg-foot"), close };
}
function confirmBox(title, text, okLabel, danger) {
  return new Promise((res) => {
    const d = dialog({ title, body: `<p style="color:var(--muted);font-size:14px;line-height:1.55;margin:0">${esc(text)}</p>` });
    d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn ${danger ? "btn-danger btn-rec" : "btn-primary"}" data-ok>${esc(okLabel)}</button>`;
    d.q("[data-c]").onclick = () => { d.close(); res(false); };
    d.q("[data-ok]").onclick = () => { d.close(); res(true); };
  });
}
function menu(anchor, items) {
  document.querySelectorAll(".menu").forEach((m) => m.remove());
  const m = document.createElement("div");
  m.className = "menu";
  m.innerHTML = items.map((it, i) => it === "-" ? "<hr>" : `<button data-i="${i}" class="${it.danger ? "danger" : ""}">${icon(it.icon)}${esc(it.label)}</button>`).join("");
  document.body.appendChild(m);
  const r = anchor.getBoundingClientRect();
  m.style.top = `${Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8)}px`;
  m.style.left = `${Math.max(8, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 8))}px`;
  m.onclick = (e) => { const b = e.target.closest("[data-i]"); if (!b) return; m.remove(); items[+b.dataset.i].run(); };
  setTimeout(() => document.addEventListener("mousedown", function off(e) { if (!m.contains(e.target)) { m.remove(); document.removeEventListener("mousedown", off); } }), 0);
}

/* ═══ data ═══ */
async function loadAll() {
  const d = await api("/api/meetings");
  S.list = d.meetings; S.live = d.live; S.settings = d.settings; S.templates = d.templates; S.yourName = d.your_name || "";
  S.transcriber = d.transcriber || S.transcriber;
  if (S.live) { S.elapsed = S.live.elapsed; S.liveAt = Date.now(); }
  renderList(); renderLiveCard(); loadUpcoming();
  api("/api/meetings/call").then((r) => { S.call = r.call; renderCallBanner(); }).catch(() => {});
  loadVoices();
  const want = new URLSearchParams(location.search).get("m");
  if (want && S.list.some((m) => m.id === want)) return select(want);
  if (S.live) return select(S.live.id, "transcript");
  if (S.sel && S.sel !== "all" && S.list.some((m) => m.id === S.sel)) return select(S.sel);
  if (S.list.length) return select(S.list[0].id);
  S.sel = null; S.m = null; renderMain(); renderAsk();
}
async function select(id, tab) {
  document.body.classList.remove("list-open");
  if (id === "all") { S.sel = "all"; S.m = null; S.picked.clear(); renderList(); renderMain(); await loadAsks(); renderAsk(); return; }
  S.sel = id;
  if (tab) S.tab = tab;
  renderList();
  try {
    const d = await api(`/api/meetings/${id}`);
    if (S.sel !== id) return;
    S.m = d.meeting;
    if (!tab) S.tab = (S.m.status === "live" || S.m.status === "paused") ? "transcript" : (S.m.notes?.summary ? "notes" : (S.m.segments.length ? "transcript" : "notes"));
  } catch (e) { toast(e.message); S.m = null; }
  renderMain(); renderAsk();
}
async function loadAsks() { try { S.asks = (await api("/api/meetings/asks")).asks || []; } catch { S.asks = []; } }

/* ═══ list ═══ */
function renderList() {
  const q = $("q").value.trim().toLowerCase();
  const rows = S.list.filter((m) => !q || (m.title + " " + (m.people || []).join(" ") + " " + (m.gist || "")).toLowerCase().includes(q));
  $("all-row").classList.toggle("on", S.sel === "all");
  const el = $("list");
  el.classList.toggle("selecting", S.picked.size > 0);
  if (!S.list.length) { el.innerHTML = `<div class="list-empty">No meetings yet. Press <b>Start listening</b> when your call begins — Canto writes the transcript and notes for you.</div>`; return; }
  if (!rows.length) { el.innerHTML = `<div class="list-empty">No meeting titles match. Press Enter to search inside every transcript.</div>`; return; }
  let html = "", last = "";
  for (const m of rows) {
    const g = dayLabel(m.started || m.created);
    if (g !== last) { html += `<div class="grp">${esc(g)}</div>`; last = g; }
    const st = m.status === "live" ? `<span class="status live"><span class="dot"></span>${m.mode === "join" ? "In meeting" : "Recording"}</span>`
      : m.status === "error" && !m.segments ? `<span class="status err"><span class="dot"></span>${m.mode === "join" ? "Couldn't join" : "Failed"}</span>`
      : m.status === "paused" ? `<span class="status proc"><span class="dot"></span>Paused</span>`
      : m.progress ? `<span class="status row-prog"><span class="dot"></span>${esc(progLabel(m.progress, true))}</span>`
      : m.status === "processing" || m.notes_status === "running" ? `<span class="status proc"><span class="dot"></span>Writing notes</span>` : "";
    html += `<button class="row${S.sel === m.id ? " on" : ""}" data-id="${m.id}">
      <span class="chk${S.picked.has(m.id) ? " on" : ""}" data-pick="${m.id}" title="Select to ask across meetings">${icon("check")}</span>
      <span class="r-main"><div class="r-title">${esc(m.title)}</div>
      <div class="r-meta">${st || `${esc(clock(m.started || m.created))}<span class="r-dot"></span>${esc(fmtDur(m.duration))}${m.app ? `<span class="r-dot"></span>${esc(m.app)}` : ""}`}</div></span></button>`;
  }
  el.innerHTML = html;
}
$("list").addEventListener("click", (e) => {
  const pick = e.target.closest("[data-pick]");
  if (pick) {
    e.stopPropagation();
    const id = pick.dataset.pick;
    S.picked.has(id) ? S.picked.delete(id) : S.picked.add(id);
    if (S.picked.size > 1 && S.sel !== "all") { /* keep the open meeting, ask scope changes */ }
    renderList(); renderAsk();
    return;
  }
  const row = e.target.closest(".row");
  if (row) select(row.dataset.id);
});
$("all-row").onclick = () => select("all");
$("q").addEventListener("input", renderList);
$("q").addEventListener("keydown", async (e) => {
  if (e.key !== "Enter" || !$("q").value.trim()) return;
  try {
    const r = await api(`/api/meetings/search?q=${encodeURIComponent($("q").value.trim())}`);
    showSearch($("q").value.trim(), r.results || []);
  } catch (err) { toast(err.message); }
});
function showSearch(q, hits) {
  const d = dialog({ title: `“${q}” in your meetings`, wide: true, foot: false, body: hits.length ? hits.map((h, i) => `
    <button class="row" data-h="${i}" style="margin-bottom:4px"><span class="r-main"><div class="r-title">${esc(h.title)} · ${esc(h.time)}</div>
    <div class="r-meta" style="white-space:normal;line-height:1.45">${esc(h.text.slice(0, 260))}</div></span></button>`).join("")
    : `<p style="color:var(--muted)">Nothing in your transcripts mentions that.</p>` });
  d.el.onclick = (e) => { const b = e.target.closest("[data-h]"); if (!b) return; const h = hits[+b.dataset.h]; d.close(); jumpTo(h.mid, h.seg); };
}

function renderLiveCard() {
  const el = $("live-card");
  if (!S.live) { el.innerHTML = ""; return; }
  el.innerHTML = `<div class="live-card" id="lc"><div class="lc-top"><span class="rec-dot${S.live.paused ? " paused" : ""}" style="width:9px;height:9px"></span>
    ${S.live.paused ? "Paused" : S.live.mode === "join" ? (S.live.bot && S.live.bot.status === "in_call" ? "In the meeting" : S.live.bot && S.live.bot.status === "lobby" ? "Waiting to be let in" : "Joining…") : "Listening"}<span class="t" id="lc-t">${fmtT(curElapsed())}</span></div><div class="lc-title">${esc(S.live.title)}</div></div>`;
  $("lc").onclick = () => select(S.live.id, "transcript");
}
const curElapsed = () => S.live ? (S.live.paused ? S.elapsed : S.elapsed + (Date.now() - S.liveAt) / 1000) : 0;

/* ═══ main ═══ */
function renderMain() {
  const el = $("main-pane");
  if (S.sel === "all") return renderAll(el);
  if (!S.m) return renderWelcome(el);
  const m = S.m, live = isLive(m);
  const tpl = Object.entries(S.templates).map(([k, v]) => `<option value="${k}"${m.template === k ? " selected" : ""}>${esc(v.title)}</option>`).join("");
  const people = (m.notes?.people || []).slice(0, 5);
  el.innerHTML = `
    <div class="m-head">
      <div class="m-title-row">
        <button class="icon-btn" id="btn-list-toggle" title="Meetings" style="display:none">${icon("menu")}</button>
        <input class="m-title" id="m-title" value="${esc(m.title)}" spellcheck="false" aria-label="Meeting title">
        <button class="btn btn-secondary btn-sm" id="btn-ask-toggle">${icon("sparkle", "sm")}Ask</button>
        <button class="icon-btn" id="m-more" title="More">${icon("more")}</button>
      </div>
      <div class="m-meta">
        <span class="pill">${icon("calendar")}${esc(dateLong(m.started || m.created))}, ${esc(clock(m.started || m.created))}</span>
        ${live ? "" : `<span class="pill">${icon("clock")}${esc(fmtDur(m.duration))}</span>`}
        ${m.app ? `<span class="pill">${icon("monitor")}${esc(m.app)}</span>` : ""}
        <select class="pill" id="m-tpl" title="Kind of meeting — shapes the notes">${tpl}</select>
        ${people.length ? `<span class="pill" title="${esc((m.notes.people || []).join(", "))}">${icon("users")}${esc(people.join(", "))}${m.notes.people.length > 5 ? ` +${m.notes.people.length - 5}` : ""}</span>` : ""}
      </div>
      ${live ? liveStrip() : ""}
      <nav class="m-tabs">
        <button class="m-tab${S.tab === "notes" ? " on" : ""}" data-tab="notes">Notes</button>
        <button class="m-tab${S.tab === "transcript" ? " on" : ""}" data-tab="transcript">Transcript<span class="n" id="seg-count">${m.segments.length || ""}</span></button>
        <button class="m-tab${S.tab === "foryou" ? " on" : ""}" data-tab="foryou">For you<span class="n" id="sg-count">${(assistOf(m).suggestions || []).length || ""}</span></button>
        <button class="m-tab${S.tab === "brief" ? " on" : ""}" data-tab="brief">Briefing</button>
        <button class="m-tab${S.tab === "mine" ? " on" : ""}" data-tab="mine">My notes</button>
      </nav>
    </div>
    <div class="m-body" id="m-body"></div>`;
  $("m-title").onchange = () => { const t = $("m-title").value.trim(); if (t) api(`/api/meetings/${m.id}`, { method: "PATCH", body: { title: t } }).catch((e) => toast(e.message)); };
  $("m-title").onkeydown = (e) => { if (e.key === "Enter") e.target.blur(); };
  $("m-tpl").onchange = () => { m.template = $("m-tpl").value; api(`/api/meetings/${m.id}`, { method: "PATCH", body: { template: m.template } }); if (!live && m.segments.length) toast("Press ⋯ › Rewrite notes to use this template."); };
  el.querySelectorAll(".m-tab").forEach((b) => b.onclick = () => { S.tab = b.dataset.tab; renderMain(); });
  $("m-more").onclick = (e) => meetingMenu(e.currentTarget);
  $("btn-ask-toggle").onclick = () => document.body.classList.toggle("ask-open");
  if (innerWidth <= 760) { $("btn-list-toggle").style.display = ""; $("btn-list-toggle").onclick = () => document.body.classList.toggle("list-open"); }
  if (live) bindLive();
  renderBody();
}
const isLive = (m) => S.live && m && S.live.id === m.id;

function botLine(b) {
  if (!b) return "";
  const cls = b.status === "in_call" ? "ok" : b.status === "failed" ? "bad" : "";
  const txt = { starting: "Starting Canto's browser…", opening: "Opening the meeting link…", joining: `Joining ${b.platform || "the meeting"}…`,
    lobby: "Waiting for the host to let Canto in", in_call: `In the meeting as “${b.name}”`, leaving: "Leaving…", left: "Left the meeting", failed: "Couldn't join" }[b.status] || b.status;
  return `<span class="bot-line ${cls}" id="bot-line"><span class="bd"></span><b>${esc(txt)}</b>${b.detail ? `<span style="color:var(--muted)">— ${esc(b.detail)}</span>` : ""}</span>`;
}
function liveStrip() {
  const tracks = S.m.tracks || [];
  if (S.m.mode === "join") {
    const b = S.live.bot || S.m.bot;
    return `<div class="live-strip">
    <span class="rec-dot${S.live.paused ? " paused" : ""}"></span>
    <span class="live-time" id="live-time">${fmtT(curElapsed())}</span>
    <div class="meters">${botLine(b)}
      <div class="meter"><span class="lab">Meeting</span><span class="bars" data-meter="others">${"<i></i>".repeat(28)}</span></div></div>
    <button class="btn btn-secondary btn-sm" id="btn-shot" title="A live picture of Canto's browser">${icon("monitor", "sm")}See what Canto sees</button>
    <button class="btn btn-danger btn-rec btn-sm" id="btn-stop">${icon("stop", "sm")}Leave</button></div>${assistControls()}`;
  }
  const lab = { you: "You", others: "Others", room: "Room" };
  const note = S.transcriber.state === "waiting" ? S.transcriber.note : (S.m.pending ? `Transcribing… ${S.m.pending} part${S.m.pending > 1 ? "s" : ""} waiting` : "Transcript appears every few seconds");
  return `<div class="live-strip">
    <span class="rec-dot${S.live.paused ? " paused" : ""}"></span>
    <span class="live-time" id="live-time">${fmtT(curElapsed())}</span>
    <div class="meters">${tracks.map((t) => `<div class="meter"><span class="lab">${lab[t] || t}</span><span class="bars" data-meter="${t}">${"<i></i>".repeat(28)}</span></div>`).join("")}
      <span class="live-note" id="live-note">${esc(note)}</span></div>
    <button class="btn btn-secondary btn-sm" id="btn-pause">${icon(S.live.paused ? "play" : "pause", "sm")}${S.live.paused ? "Resume" : "Pause"}</button>
    <button class="btn btn-danger btn-rec btn-sm" id="btn-stop">${icon("stop", "sm")}Stop</button></div>${assistControls()}`;
}
function bindLive() {
  if ($("btn-shot")) $("btn-shot").onclick = showBotShot;
  bindAssistControls();
  if (!$("btn-pause")) { $("btn-stop").onclick = stopRecording; return; }
  $("btn-pause").onclick = async () => { try { await api("/api/meetings/pause", { method: "POST", body: { paused: !S.live.paused } }); } catch (e) { toast(e.message); } };
  $("btn-stop").onclick = stopRecording;
}
async function stopRecording() {
  try { await api("/api/meetings/stop", { method: "POST" }); toast("Stopped. Finishing the transcript and writing notes…"); } catch (e) { toast(e.message); }
}

function renderBody() {
  const b = $("m-body");
  if (!b || !S.m) return;
  const warns = (S.m.warnings || []).map((w) => `<div class="warn">${icon("alert", "sm")}<span>${esc(w)}</span></div>`).join("");
  if (S.tab === "notes") b.innerHTML = warns + notesHtml();
  else if (S.tab === "transcript") { b.innerHTML = warns + transcriptHtml(); bindTranscript(); }
  else if (S.tab === "foryou") { b.innerHTML = suggestionsHtml(); bindSuggestions(); }
  else if (S.tab === "brief") { b.innerHTML = briefingHtml(); bindBriefing(); }
  else { b.innerHTML = myNotesHtml(); bindMyNotes(); }
  if (S.tab === "notes") bindNotes();
}

function notesHtml() {
  const m = S.m, n = m.notes || {}, live = isLive(m);
  if (live || (m.status === "paused")) {
    return `<div class="sec"><h3>${icon("sparkle", "sm")}Live notes</h3>${n.rolling ? md(n.rolling) :
      `<div class="notes-wait"><span class="spin"></span><span class="shimmer">Live notes appear after a few minutes of talking</span></div>`}
      <p class="hint">Updated every few minutes while the meeting runs. The full summary, decisions and action items are written when you press Stop.</p></div>`;
  }
  if (m.progress) return progHtml(m) + (m.segments.length ? `<p class="hint">The transcript fills in as Canto works through the recording — open the Transcript tab to read along.</p>` : "");
  if (m.status === "processing" || m.notes_status === "running") {
    return `<div class="notes-wait"><span class="spin"></span><span class="shimmer">${m.pending ? `Finishing the transcript (${m.pending} part${m.pending > 1 ? "s" : ""} left)…` : "Writing the summary, decisions and action items…"}</span></div>${n.rolling ? `<div class="sec"><h3>Live notes</h3>${md(n.rolling)}</div>` : ""}`;
  }
  if (m.notes_status === "error") {
    return `<div class="warn">${icon("alert", "sm")}<span>The notes couldn't be written: ${esc(m.notes_error || "unknown error")}. The transcript is saved.</span></div>
      <button class="btn btn-secondary" id="btn-regen">${icon("refresh", "sm")}Try again</button>`;
  }
  if (!m.segments.length) return `<div class="tr-empty">Nothing was said in this recording, so there are no notes.</div>`;
  if (!n.summary) return `<div class="tr-empty">No notes yet.<br><button class="btn btn-secondary" id="btn-regen" style="margin-top:12px">${icon("sparkle", "sm")}Write notes</button></div>`;
  const acts = (n.actions || []).map((a, i) => `<li class="act${a.done ? " done" : ""}" data-act="${i}"><span class="box">${icon("check")}</span><span class="txt">${esc(a.task)}</span>
    <span class="who">${a.owner ? `<span class="tag">${esc(a.owner)}</span>` : ""}${a.due ? `<span class="tag">${esc(a.due)}</span>` : ""}
    <button class="mini" data-remind="${i}" title="${a.reminder ? "Reminder: " + esc(a.reminder) : "Remind me"}">${icon("clock", "sm")}${a.reminder ? "Set" : ""}</button></span></li>`).join("");
  const said = (assistOf(m).suggestions || []).filter((s) => s.spoken);
  return `
    <div class="notes-actions"><button class="btn btn-secondary btn-sm" id="btn-followup">${icon("chat", "sm")}Draft follow-up email</button><button class="btn btn-secondary btn-sm" id="btn-tobiz">${icon("briefcase", "sm")}Send to business</button></div>
    ${said.length ? `<div class="warn" style="background:var(--iris-soft);color:var(--ink-2)">${icon("sparkle", "sm")}<span>Canto answered ${said.length} question${said.length > 1 ? "s" : ""} for you in this meeting. <a href="#" id="see-said">See what it said</a></span></div>` : ""}
    <div class="sec">${md(n.summary)}</div>
    ${n.decisions?.length ? `<div class="sec"><h3>${icon("flag", "sm")}Decisions <span class="c">${n.decisions.length}</span></h3><ul class="items">${n.decisions.map((x) => `<li><span class="ic">${icon("check", "sm")}</span>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    ${acts ? `<div class="sec"><h3>${icon("check", "sm")}Action items <span class="c">${n.actions.length}</span></h3><ul class="items">${acts}</ul></div>` : ""}
    ${n.questions?.length ? `<div class="sec"><h3>${icon("help", "sm")}Open questions <span class="c">${n.questions.length}</span></h3><ul class="items">${n.questions.map((x) => `<li><span class="ic">${icon("help", "sm")}</span>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    ${n.topics?.length ? `<div class="sec"><h3>Topics</h3><div class="tags">${n.topics.map((t) => `<span class="tag">${esc(t)}</span>`).join("")}</div></div>` : ""}`;
}
function bindNotes() {
  const r = $("btn-regen");
  if (r) r.onclick = regenNotes;
  if ($("btn-followup")) $("btn-followup").onclick = followupDialog;
  if ($("btn-tobiz")) $("btn-tobiz").onclick = toBusinessDialog;
  if ($("see-said")) $("see-said").onclick = (e) => { e.preventDefault(); S.tab = "foryou"; renderMain(); };
  $("m-body").querySelectorAll("[data-remind]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); remindDialog(+b.dataset.remind); });
  $("m-body").querySelectorAll("[data-act]").forEach((li) => li.onclick = async () => {
    const i = +li.dataset.act, a = S.m.notes.actions[i];
    a.done = !a.done; li.classList.toggle("done", a.done);
    try { await api(`/api/meetings/${S.m.id}/action`, { method: "POST", body: { index: i, done: a.done } }); } catch (e) { toast(e.message); }
  });
}
async function regenNotes() {
  try { await api(`/api/meetings/${S.m.id}/notes`, { method: "POST" }); S.m.notes_status = "running"; S.tab = "notes"; renderMain(); } catch (e) { toast(e.message); }
}

function whoOf(s) {
  if (s.who) return { name: s.who, cls: "named" };
  if (s.track === "you") return { name: S.m.your_name ? `${S.m.your_name} (you)` : "You", cls: "you" };
  if (s.track === "room") return { name: "Room", cls: "room" };
  if (s.track === "rec") return { name: "Speaker", cls: "rec" };
  return { name: "Others", cls: "others" };
}
function lineHtml(s) {
  const w = whoOf(s);
  let tx = esc(s.text);
  const hit = S.find && s.text.toLowerCase().includes(S.find.toLowerCase());
  if (hit) tx = tx.replace(new RegExp(S.find.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), (x) => `<mark>${x}</mark>`);
  return `<div class="line${hit ? " hit" : ""}" id="seg-${s.id}" data-seg="${s.id}"><span class="tm">${fmtT(s.t0)}</span>
    <div><button class="who ${w.cls}" data-rename="${s.id}" title="Change who said this">${esc(w.name)}</button><div class="tx" data-tx="${s.id}" title="Double-click to fix a mistake">${tx}</div></div></div>`;
}
function transcriptHtml() {
  const m = S.m, live = isLive(m);
  const segs = S.find ? m.segments.filter((s) => s.text.toLowerCase().includes(S.find.toLowerCase())) : m.segments;
  if (m.progress && !m.segments.length) return progHtml(m);
  const pend = m.progress ? `<div id="tr-pending"><div class="tr-pending"><span class="spin"></span>${esc(progLabel(m.progress))}</div></div>` : m.pending ? `<div class="tr-pending" id="tr-pending"><span class="spin"></span>Transcribing the latest audio…</div>` : `<div id="tr-pending"></div>`;
  const unnamed = m.mode !== "join" && m.segments.some((x) => (x.track === "others" || x.track === "rec") && !x.who);
  const hint = unnamed && !S.voicesOn ? `<p class="hint" style="margin:0 0 10px">Lines say “Others” because there are no names to go on. Turn on captions in your meeting app — or voice separation in Settings — to see who said what. You can also click a name to fix it.</p>` : "";
  return hint + `<div class="tr-tools"><label class="tr-find">${icon("search", "sm")}<input id="tr-find" placeholder="Find in transcript" value="${esc(S.find)}"></label>
      ${live ? `<label class="tr-follow"><input type="checkbox" id="tr-follow"${S.follow ? " checked" : ""}>Follow live</label>` : ""}</div>
    <div id="tr-lines">${segs.length ? segs.map(lineHtml).join("") : `<div class="tr-empty">${live ? "Listening… what people say will show up here within a few seconds of each pause." : (S.find ? "No lines match." : "No transcript.")}</div>`}</div>${pend}`;
}
function bindTranscript() {
  const f = $("tr-find");
  f.oninput = () => { S.find = f.value; const pos = f.selectionStart; renderBody(); const nf = $("tr-find"); nf.focus(); nf.setSelectionRange(pos, pos); };
  const fol = $("tr-follow");
  if (fol) fol.onchange = () => { S.follow = fol.checked; };
  const lines = $("tr-lines");
  lines.onclick = (e) => {
    const r = e.target.closest("[data-rename]");
    if (!r) return;
    const s = S.m.segments.find((x) => x.id === r.dataset.rename);
    renameSpeaker(s);
  };
  lines.ondblclick = (e) => {
    const t = e.target.closest("[data-tx]");
    if (!t || t.isContentEditable) return;
    const s = S.m.segments.find((x) => x.id === t.dataset.tx);
    t.textContent = s.text; t.contentEditable = "true"; t.focus();
    const done = async (save) => {
      t.contentEditable = "false";
      const v = t.textContent.trim();
      if (save && v && v !== s.text) { s.text = v; try { await api(`/api/meetings/${S.m.id}/segment`, { method: "POST", body: { seg: s.id, text: v } }); } catch (err) { toast(err.message); } }
      t.innerHTML = esc(s.text);
    };
    t.onblur = () => done(true);
    t.onkeydown = (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); t.blur(); } if (ev.key === "Escape") { t.onblur = null; done(false); } };
  };
  if (isLive(S.m) && S.follow) scrollEnd();
}
function renameSpeaker(s) {
  const cur = s.who || "";
  const many = cur && S.m.segments.filter((x) => x.who === cur).length > 1;
  const d = dialog({ title: "Who said this?", body: `<div class="field"><input class="inp" id="who-inp" value="${esc(cur.startsWith("Speaker ") ? "" : cur)}" placeholder="Name, e.g. Priya">
    ${many ? `<label class="chk-line" style="margin-top:10px"><input type="checkbox" id="who-all" checked> Change every line from “${esc(cur)}”</label>` : ""}
    ${s.voice ? `<label class="chk-line" style="margin-top:6px"><input type="checkbox" id="who-remember" checked> Remember this voice for next meetings</label>` : ""}
    <div class="sub">${s.voice ? "Canto grouped these lines by voice. Naming the speaker once labels all of them." : `Leave empty to go back to “${esc(s.track === "you" ? "You" : s.track === "room" ? "Room" : s.track === "rec" ? "Speaker" : "Others")}”.`}</div></div>` });
  d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>Save</button>`;
  const inp = d.q("#who-inp"); setTimeout(() => inp.focus(), 20);
  const save = async () => {
    const name = inp.value.trim(), all = d.q("#who-all") && d.q("#who-all").checked;
    d.close();
    try {
      if (all && name) {
        await api(`/api/meetings/${S.m.id}/speaker`, { method: "POST", body: { old: cur, new: name, remember: !!(d.q("#who-remember") && d.q("#who-remember").checked) } });
        S.m.segments.forEach((x) => { if (x.who === cur) x.who = name; });
      } else {
        s.who = name;
        await api(`/api/meetings/${S.m.id}/segment`, { method: "POST", body: { seg: s.id, who: name } });
      }
    } catch (e) { toast(e.message); }
    renderBody();
  };
  d.q("[data-c]").onclick = d.close; d.q("[data-ok]").onclick = save; inp.onkeydown = (e) => { if (e.key === "Enter") save(); };
}
function scrollEnd() { const b = $("m-body"); if (b) b.scrollTop = b.scrollHeight; }

function myNotesHtml() {
  return `<textarea class="my-notes" id="my-notes" placeholder="Jot down anything during or after the meeting. Canto treats your notes as the most reliable source when it writes the summary and answers questions.">${esc(S.m.user_notes || "")}</textarea>
    <p class="hint" id="my-notes-hint">Saved automatically.</p>`;
}
let notesSaveT;
function bindMyNotes() {
  const t = $("my-notes");
  t.oninput = () => { S.m.user_notes = t.value; clearTimeout(notesSaveT); $("my-notes-hint").textContent = "Saving…";
    notesSaveT = setTimeout(async () => { try { await api(`/api/meetings/${S.m.id}`, { method: "PATCH", body: { user_notes: t.value } }); $("my-notes-hint").textContent = "Saved."; } catch (e) { $("my-notes-hint").textContent = e.message; } }, 600); };
}

function meetingMenu(anchor) {
  const m = S.m;
  const done = !isLive(m) && m.status !== "processing";
  menu(anchor, [
    { icon: "download", label: "Export notes + transcript (.md)", run: () => download(m, "md") },
    { icon: "file", label: "Export transcript only (.txt)", run: () => download(m, "txt") },
    { icon: "copy", label: "Copy summary", run: () => { navigator.clipboard.writeText(meetingText(m)).then(() => toast("Copied.")); } },
    { icon: "book", label: "Send to Canto Notebook", run: toNotebook },
    ...(m.notes?.summary ? [{ icon: "briefcase", label: "Send to a business", run: toBusinessDialog }] : []),
    "-",
    ...(done && m.segments.length ? [{ icon: "refresh", label: "Rewrite notes", run: regenNotes }] : []),
    ...(isLive(m) ? [] : [{ icon: "trash", label: "Delete meeting", danger: true, run: deleteMeeting }]),
  ]);
}
function meetingText(m) {
  const n = m.notes || {};
  return [m.title, "", n.summary || n.rolling || "", n.decisions?.length ? "\nDecisions:\n" + n.decisions.map((x) => "- " + x).join("\n") : "",
    n.actions?.length ? "\nAction items:\n" + n.actions.map((a) => `- ${a.task}${a.owner ? " (" + a.owner + ")" : ""}`).join("\n") : ""].join("\n").trim();
}
function download(m, fmt) {
  const a = document.createElement("a"); a.href = `${API}/api/meetings/${m.id}/export?fmt=${fmt}`; a.download = ""; document.body.appendChild(a); a.click(); a.remove();
}
async function toNotebook() {
  try { await api(`/api/meetings/${S.m.id}/to-notebook`, { method: "POST" }); toast("Added to Canto Notebook as a new notebook."); } catch (e) { toast(e.message); }
}
/* Business Builder (core/business_context.py): notes → the business's Library + memory, picked actions → Canto */
async function toBusinessDialog() {
  let st;
  try { st = await api("/api/business-context"); } catch (e) { toast(e.message); return; }
  const list = (st.businesses || []).filter((b) => b.ready);
  if (!list.length) { toast("No business yet. Start one in Business Builder."); return; }
  let pick = st.active?.id && list.some((b) => b.id === st.active.id) ? st.active.id : list[0].id;
  const acts = S.m.notes?.actions || [];
  const decs = S.m.notes?.decisions || [];
  const d = dialog({ title: "Send to a business", wide: true, body: `
    <div class="field"><label>Business</label><div class="biz-pick">${list.map((b) => `<button class="biz-opt${b.id === pick ? " on" : ""}" data-b="${esc(b.id)}">${b.logo ? `<img src="${esc(b.logo)}" alt="">` : `<span class="biz-ini">${esc(b.name[0])}</span>`}<span>${esc(b.name)}</span></button>`).join("")}</div></div>
    <p class="hint">The notes (summary, decisions, action items, open questions) go into its Library. The transcript stays here.</p>
    ${decs.length ? `<label class="chk-line tb-chk"><input type="checkbox" id="tb-dec" checked> Remember the ${decs.length} decision${decs.length > 1 ? "s" : ""} in the business's memory</label>` : ""}
    ${acts.length ? `<div class="field"><label>Hand action items to Canto, the business's AI employee</label>
      <div class="tb-acts">${acts.map((a, i) => `<label class="chk-line tb-chk"><input type="checkbox" data-i="${i}"${a.done ? " disabled" : ""}> ${esc(a.task)}${a.owner ? ` <span class="tag">${esc(a.owner)}</span>` : ""}</label>`).join("")}</div>
      <p class="hint">Only tick jobs Canto can do (research, outreach drafts, posts). Anything it sends still waits for your approval.</p></div>` : ""}` });
  d.q(".biz-pick").querySelectorAll(".biz-opt").forEach((b) => b.onclick = () => {
    pick = b.dataset.b; d.q(".biz-pick").querySelectorAll(".biz-opt").forEach((x) => x.classList.toggle("on", x === b));
  });
  d.foot.innerHTML = `<button class="btn btn-ghost" data-x>Cancel</button><button class="btn btn-primary" data-go>Send</button>`;
  d.foot.querySelector("[data-x]").onclick = () => d.close();
  d.q("[data-go]").onclick = async (e) => {
    e.currentTarget.disabled = true;
    const tasks = [...d.el.querySelectorAll(".tb-acts input:checked")].map((x) => +x.dataset.i);
    try {
      const r = await api(`/api/meetings/${S.m.id}/to-business`, { method: "POST", body: { biz: pick, tasks, decisions: d.q("#tb-dec")?.checked ?? false } });
      const name = list.find((b) => b.id === r.business)?.name || "the business";
      toast(`Sent to ${name}` + (r.tasks ? ` · ${r.tasks} task${r.tasks > 1 ? "s" : ""} for Canto` : "") + (r.decisions ? ` · ${r.decisions} decision${r.decisions > 1 ? "s" : ""} remembered` : ""));
      d.close();
    } catch (err) { toast(err.message); e.currentTarget.disabled = false; }
  };
}
async function deleteMeeting() {
  if (!await confirmBox("Delete this meeting?", "The transcript, notes and questions about it are removed from this PC. This can't be undone.", "Delete", true)) return;
  try { await api(`/api/meetings/${S.m.id}`, { method: "DELETE" }); } catch (e) { toast(e.message); }
}

function renderWelcome(el) {
  el.innerHTML = `<div class="welcome"><img src="meetings-mark.svg" alt="">
    <h1>Never take meeting notes again</h1>
    <p class="lead">Press Start when a call begins in Zoom, Teams, Meet or any other app. Canto listens through your computer, writes the transcript as people talk, and gives you a summary, decisions and action items when you stop. Then ask it anything — across one meeting or many.</p>
    <button class="btn btn-primary" id="w-start">${icon("mic", "sm")}Start listening</button>
    <div class="modes">
      <div class="mode now"><span class="mi">${icon("ear")}</span><h4>Listen <span class="soon">Ready</span></h4><p>Hears your computer's sound and your mic. Nothing joins the call — nobody else sees it.</p></div>
      <div class="mode now"><span class="mi">${icon("userPlus")}</span><h4>Join <span class="soon">Ready</span></h4><p>Canto joins the call as its own named participant and takes notes, even when you're not there.</p></div>
      <div class="mode now"><span class="mi">${icon("swap")}</span><h4>Stand in <span class="soon">Ready</span></h4><p>Canto suggests answers when someone asks you something — and, where it can join the call, answers for you as your labelled stand-in.</p></div>
    </div></div>`;
  $("w-start").onclick = openStart;
}
function renderAll(el) {
  const total = S.list.reduce((a, m) => a + (m.duration || 0), 0), acts = S.list.reduce((a, m) => a + (m.actions || 0), 0);
  el.innerHTML = `<div class="m-head"><div class="m-title-row"><h2 style="font-size:22px;font-weight:550;letter-spacing:-.025em;margin:4px 0;flex:1">All meetings</h2>
    <button class="btn btn-secondary btn-sm" id="btn-ask-toggle">${icon("sparkle", "sm")}Ask</button></div>
    <div class="m-meta"><span class="pill">${icon("layers")}${S.list.length} meeting${S.list.length === 1 ? "" : "s"}</span><span class="pill">${icon("clock")}${fmtDur(total)} recorded</span><span class="pill">${icon("check")}${acts} action items</span></div></div>
    <div class="m-body"><p class="hint" style="margin:0 0 16px">Ask a question on the right and Canto finds the meetings you mean — “What did the client say about pricing on Monday vs Thursday?” Or tick meetings in the list to choose them yourself.</p>
    ${S.list.slice(0, 30).map((m) => `<button class="row" data-open="${m.id}" style="margin-bottom:4px"><span class="r-main"><div class="r-title">${esc(m.title)}</div>
      <div class="r-meta" style="white-space:normal;line-height:1.45">${esc(dateLong(m.started || m.created))} · ${esc(fmtDur(m.duration))}${m.gist ? " — " + esc(m.gist) : ""}</div></span></button>`).join("") || `<div class="tr-empty">No meetings yet.</div>`}</div>`;
  el.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => select(b.dataset.open));
  $("btn-ask-toggle").onclick = () => document.body.classList.toggle("ask-open");
}

/* ═══ ask ═══ */
function askScope() {
  if (S.picked.size > 1) return { ids: [...S.picked], label: `${S.picked.size} selected meetings`, kind: "multi" };
  if (S.picked.size === 1) { const id = [...S.picked][0]; const m = S.list.find((x) => x.id === id); return { ids: [id], label: m ? m.title : "1 meeting", kind: "multi" }; }
  if (S.sel === "all" || !S.m) return { ids: [], label: "All meetings", kind: "all" };
  return { ids: [S.m.id], label: "This meeting", kind: "one" };
}
function askMessages(scope) {
  if (scope.kind === "one") return S.m.chat || [];
  const key = scope.ids.slice().sort().join(",");
  const rows = S.asks.filter((a) => scope.kind === "all" ? true : (a.ids || []).slice().sort().join(",") === key);
  return rows.flatMap((a) => [{ role: "user", text: a.question }, { role: "assistant", text: a.answer, cites: a.cites, followups: a.followups, ids: a.ids, reason: a.reason }]);
}
function renderAsk() {
  const sc = askScope();
  $("ask-scope").textContent = sc.label;
  $("ask-input").placeholder = sc.kind === "one" ? "Ask about this meeting…" : sc.kind === "all" ? "Ask across your meetings…" : "Ask across the selected meetings…";
  const msgs = askMessages(sc);
  const el = $("ask-msgs");
  if (!msgs.length && !S.asking) {
    const sugg = sc.kind === "one" ? ["What were the main decisions?", "What do I need to do after this meeting?", "What questions were left unanswered?"]
      : ["What did we decide across these meetings?", "What changed between the first and the last meeting?", "List every action item assigned to me"];
    const can = S.list.length > 0;
    el.innerHTML = `<div class="ask-empty">${can ? (sc.kind === "all" ? "Ask anything. Name the meetings in your question (“Monday's call with Acme”) and Canto finds them." : "Answers come from the transcript, with links to the exact moment.") : "Record a meeting first, then ask about it here."}
      ${can ? `<div class="sugg">${sugg.map((q) => `<button data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>` : ""}</div>`;
    el.querySelectorAll("[data-q]").forEach((b) => b.onclick = () => ask(b.dataset.q));
    return;
  }
  el.innerHTML = msgs.map(msgHtml).join("") + (S.asking ? `<div class="msg-a" id="ask-live">${S.streamText ? md(S.streamText) : `<span class="shimmer">${sc.kind === "all" ? "Finding the right meetings…" : "Reading the transcript…"}</span>`}</div>` : "");
  bindCites(el, msgs);
  el.scrollTop = el.scrollHeight;
}
function msgHtml(x, i) {
  if (x.role === "user") return `<div class="msg-u">${esc(x.text)}</div>`;
  const titles = [...new Set((x.cites || []).map((c) => c.title))];
  const used = x.ids && x.ids.length > 1 || (x.reason && titles.length) ? `<div class="used">${icon("layers", "sm")}${esc(titles.join(" · ") || "")}</div>` : "";
  let body = md(x.text);
  body = body.replace(/\[(\d+)\]/g, (all, n) => (x.cites || []).some((c) => c.n === +n) ? `<button class="cite" data-msg="${i}" data-n="${n}">${n}</button>` : all);
  const fol = (x.followups || []).length ? `<div class="follow">${x.followups.map((q) => `<button data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>` : "";
  return `<div class="msg-a">${used}${body}${fol}</div>`;
}
function bindCites(el, msgs) {
  el.querySelectorAll(".cite").forEach((b) => {
    const c = (msgs[+b.dataset.msg].cites || []).find((x) => x.n === +b.dataset.n);
    if (!c) return;
    b.title = `${c.title} · ${c.time || ""}`;
    b.onclick = () => jumpTo(c.mid || c.sid, c.seg);
  });
  el.querySelectorAll(".follow [data-q]").forEach((b) => b.onclick = () => ask(b.dataset.q));
}
async function jumpTo(mid, seg) {
  if (!S.m || S.m.id !== mid) { S.find = ""; await select(mid, "transcript"); }
  else if (S.tab !== "transcript") { S.tab = "transcript"; S.find = ""; renderMain(); }
  const line = document.getElementById(`seg-${seg}`);
  if (line) { line.scrollIntoView({ block: "center" }); line.classList.add("flash"); setTimeout(() => line.classList.remove("flash"), 1800); }
}
async function ask(q) {
  q = (q || "").trim();
  if (!q || S.asking) return;
  const sc = askScope();
  const history = askMessages(sc).slice(-6).map((x) => ({ role: x.role, text: x.text }));
  S.asking = true; S.streamText = ""; S.turn = "t" + Math.random().toString(36).slice(2, 9);
  const pending = { role: "user", text: q };
  if (sc.kind === "one") S.m.chat = [...(S.m.chat || []), pending]; else S.asks.push({ question: q, answer: "", ids: sc.ids, _pending: true });
  $("ask-input").value = ""; autoGrow(); renderAsk();
  try {
    const r = await api("/api/meetings/ask", { method: "POST", body: { question: q, ids: sc.ids, turn: S.turn, history } });
    if (sc.kind === "one") S.m.chat.push({ role: "assistant", text: r.answer, cites: r.cites, followups: r.followups });
    else { S.asks = S.asks.filter((a) => !a._pending); S.asks.push({ question: q, answer: r.answer, cites: r.cites, followups: r.followups, ids: sc.kind === "all" ? r.ids : sc.ids, reason: r.reason }); }
  } catch (e) {
    const err = `Couldn't answer: ${e.message}`;
    if (sc.kind === "one") S.m.chat.push({ role: "assistant", text: err });
    else { S.asks = S.asks.filter((a) => !a._pending); S.asks.push({ question: q, answer: err, ids: sc.ids }); }
  }
  S.asking = false; S.streamText = ""; renderAsk();
}
function autoGrow() { const t = $("ask-input"); t.style.height = "auto"; t.style.height = Math.min(140, t.scrollHeight) + "px"; $("ask-send").disabled = !t.value.trim() || S.asking; }
$("ask-input").addEventListener("input", autoGrow);
$("ask-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask($("ask-input").value); } });
$("ask-form").onsubmit = (e) => { e.preventDefault(); ask($("ask-input").value); };
$("ask-clear").onclick = async () => {
  const sc = askScope();
  if (sc.kind === "one") { await api(`/api/meetings/${S.m.id}/chat/clear`, { method: "POST" }).catch(() => {}); S.m.chat = []; }
  else { await api("/api/meetings/asks/clear", { method: "POST" }).catch(() => {}); S.asks = []; }
  renderAsk();
};

/* ═══ start + settings ═══ */
function openStart(prefillTitle = "") {
  if (S.live) { select(S.live.id, "transcript"); return; }
  const tpl = S.settings.default_template || "general";
  const showConsent = S.settings.consent_reminder !== false;
  const d = dialog({ title: "Start listening", wide: true, body: `
    <div class="field"><label>Title <span style="color:var(--faint);font-weight:400">— optional, Canto names it from what's said</span></label><input class="inp" id="st-title" placeholder="e.g. Weekly sync with Acme" value="${esc(prefillTitle)}"></div>
    <div class="field"><label>Kind of meeting</label><div class="tpls">${Object.entries(S.templates).map(([k, v]) => `<button class="tpl${k === tpl ? " on" : ""}" data-tpl="${k}"><b>${esc(v.title)}</b><small>${esc(v.desc)}</small></button>`).join("")}</div></div>
    <div class="field"><label>What Canto hears</label><div class="sub" style="margin-top:0">${S.settings.record_speakers !== false ? "Everything your computer plays (the call — and any other sound, so pause videos and music)" : ""}${S.settings.record_speakers !== false && S.settings.record_mic !== false ? " + " : ""}${S.settings.record_mic !== false ? "your microphone (you)" : ""}. Nothing joins the call. Change this in settings.</div></div>
    ${showConsent ? `<div class="consent"><span class="ci">${icon("alert")}</span><div><p><b>Make sure everyone's OK with being transcribed.</b> Canto is invisible to the other people on the call, and some places require everyone's consent to record. You can paste this into the meeting chat:</p>
      <p style="margin-top:6px;font-style:italic;color:var(--muted)" id="st-notice">“Heads up — I'm using an AI notetaker (CantoWork) to transcribe this call. Let me know if you'd rather I didn't.”</p>
      <button class="btn btn-secondary btn-sm copy" id="st-copy">${icon("copy", "sm")}Copy notice</button></div></div>
      <label class="chk-line"><input type="checkbox" id="st-hide"> Don't show this reminder again</label>` : ""}
    <details class="brief-box"><summary>Brief Canto <span>— optional, helps it suggest answers when someone asks you something</span></summary>${briefingFields({}, "stb")}</details>` });
  let pick = tpl;
  d.qa("[data-tpl]").forEach((b) => b.onclick = () => { pick = b.dataset.tpl; d.qa("[data-tpl]").forEach((x) => x.classList.toggle("on", x === b)); });
  const cp = d.q("#st-copy");
  if (cp) cp.onclick = () => navigator.clipboard.writeText(d.q("#st-notice").textContent.replace(/[“”]/g, "")).then(() => toast("Notice copied — paste it into the meeting chat."));
  d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>${icon("mic", "sm")}Start listening</button>`;
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = async () => {
    if (!S.settings.who_prompt_seen) {
      d.el.style.display = "none";
      const app = (S.call && S.call.app) || "";
      const choice = await whoSaidWhat(app);
      d.el.style.display = "";
      if (choice === null) return;                  // "Back"
    }
    const btn = d.q("[data-ok]"); btn.disabled = true; btn.innerHTML = `<span class="spin"></span>Starting…`;
    try {
      const hide = d.q("#st-hide");
      if (hide && hide.checked) { S.settings.consent_reminder = false; api("/api/meetings/settings", { method: "POST", body: { consent_reminder: false } }); }
      const r = await api("/api/meetings/start", { method: "POST", body: { title: d.q("#st-title").value.trim(), template: pick, consent_seen: true, briefing: readBriefing(d.el, "stb") } });
      d.close();
      S.live = { id: r.meeting.id, title: r.meeting.title, paused: false, elapsed: 0 }; S.elapsed = 0; S.liveAt = Date.now();
      await loadAll(); select(r.meeting.id, "transcript");
    } catch (e) { btn.disabled = false; btn.innerHTML = `${icon("mic", "sm")}Start listening`; toast(e.message); }
  };
}
async function openSettings() {
  const s = S.settings;
  let dev = { mics: [], speakers: [] };
  const d = dialog({ title: "Meetings settings", wide: true, body: `
    <div class="field"><label>Your name</label><input class="inp" id="se-name" value="${esc(s.your_name || "")}" placeholder="${esc(S.yourName || "e.g. Sam")}"><div class="sub">Your lines in the transcript use this name, and Canto knows which person in the meeting is you.</div></div>
    <div class="field"><label>Canto's name in meetings</label><input class="inp" id="se-bot" value="${esc(s.bot_name || "")}" placeholder="${esc(S.yourName ? `Canto (notes for ${S.yourName})` : "Canto notetaker")}"><div class="sub">What other people see when Canto joins a call. Keep “Canto” in it so everyone knows it's an AI notetaker.</div></div>
    <div class="field"><label>Microphone</label><select class="inp" id="se-mic"><option value="">Windows default</option></select></div>
    <div class="field"><label>Computer sound from</label><select class="inp" id="se-spk"><option value="">Default speakers / headphones</option></select></div>
    <div class="field">
      <div class="switch-row"><span class="sr-txt"><b>Record the computer's sound</b><small>Everyone else on the call.</small></span><button class="switch${s.record_speakers !== false ? " on" : ""}" data-sw="record_speakers"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Record my microphone</b><small>Your own voice. Without headphones Canto filters out the speakers it hears, but headphones give the cleanest transcript.</small></span><button class="switch${s.record_mic !== false ? " on" : ""}" data-sw="record_mic"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Hide phone numbers and emails</b><small>Saved transcripts show [phone] / [email]. Card numbers are always hidden.</small></span><button class="switch${s.redact_contacts ? " on" : ""}" data-sw="redact_contacts"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Keep the audio</b><small>Off: audio is deleted as soon as it's transcribed — only text stays on this PC.</small></span><button class="switch${s.keep_audio ? " on" : ""}" data-sw="keep_audio"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Notice when I'm in a call</b><small>Zoom, Teams, Meet, Webex, Slack and more — Canto offers to start listening. Nothing is recorded until you say so.</small></span><button class="switch${s.detect_calls !== false ? " on" : ""}" data-sw="detect_calls"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Start listening by itself</b><small>When a call starts, Canto starts the transcript without asking. You still need to tell people.</small></span><button class="switch${s.auto_listen ? " on" : ""}" data-sw="auto_listen"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Stop when the call ends</b><small>A recording started for a call stops by itself when you leave it.</small></span><button class="switch${s.auto_stop !== false ? " on" : ""}" data-sw="auto_stop"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Speaker names from captions</b><small>When live captions are on in Zoom, Teams or Meet, Canto reads the names from your screen to label who said what.</small></span><button class="switch${s.caption_names !== false ? " on" : ""}" data-sw="caption_names"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Tell voices apart automatically</b><small id="vs-sub">Labels other people Speaker 1, Speaker 2… when there are no captions. Optional one-time download (about 50 MB).</small></span><button class="switch${S.voicesOn ? " on" : ""}" id="vs-switch"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Ask “Who said what?” when I start</b><small>Explains captions vs. voice separation before a recording starts.</small></span><button class="switch${!s.who_prompt_seen ? " on" : ""}" id="who-switch"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Transcribe my Zoom recordings</b><small id="zr-sub">New recordings Zoom saves on this PC get a transcript and notes automatically.</small></span><button class="switch${s.import_zoom ? " on" : ""}" data-sw="import_zoom"></button></div>
      <div class="switch-row"><span class="sr-txt"><b>Consent reminder</b><small>Remind me to tell people before each recording.</small></span><button class="switch${s.consent_reminder !== false ? " on" : ""}" data-sw="consent_reminder"></button></div>
    </div>
    <div class="field"><label>Delete meetings automatically</label><select class="inp" id="se-ret">
      ${[[0, "Never"], [7, "After 7 days"], [30, "After 30 days"], [90, "After 90 days"], [365, "After a year"]].map(([v, l]) => `<option value="${v}"${+s.retention_days === v ? " selected" : ""}>${l}</option>`).join("")}</select></div>
    <p class="hint">Transcripts and notes are stored only on this PC. Audio is sent to a speech-to-text service to be transcribed.</p>` });
  const sw = {};
  loadVoices().then(() => {
    const sub = d.q("#vs-sub"), swb = d.q("#vs-switch"); if (!sub) return;
    swb.classList.toggle("on", !!S.voicesOn);
    const v = S.voices || {};
    sub.innerHTML = v.status === "ready"
      ? `Labels other people Speaker 1, Speaker 2… when there are no captions.${(S.knownVoices || []).length ? ` Remembers ${S.knownVoices.length} voice${S.knownVoices.length > 1 ? "s" : ""}: ${esc(S.knownVoices.join(", "))}. <a href="#" id="vs-forget">Forget them</a>` : ""} · <a href="#" id="vs-remove">Remove the download</a>`
      : v.status === "downloading" ? `Downloading… <a href="#" id="vs-show">Show progress</a>` : sub.innerHTML;
    const f = d.q("#vs-forget"); if (f) f.onclick = async (e) => { e.preventDefault(); if (await confirmBox("Forget remembered voices?", "Canto won't recognise anyone's voice in new meetings until you name them again.", "Forget")) { await api("/api/meetings/voices/forget", { method: "POST" }); toast("Forgotten."); d.close(); } };
    const rm = d.q("#vs-remove"); if (rm) rm.onclick = async (e) => { e.preventDefault(); if (await confirmBox("Remove voice separation?", "Deletes the downloaded tools (about 50 MB) and turns the feature off. Remembered voices are kept.", "Remove")) { await api("/api/meetings/voices/remove", { method: "POST" }); S.voicesOn = false; toast("Removed."); d.close(); } };
    const sh = d.q("#vs-show"); if (sh) sh.onclick = (e) => { e.preventDefault(); showVoicesProgress(); };
  });
  api("/api/meetings/zoom-recordings").then((z) => {
    const el = d.q("#zr-sub"); if (!el) return;
    el.innerHTML = `New recordings Zoom saves in <b>${esc(z.folder)}</b> get a transcript and notes automatically.${z.exists ? "" : " (Zoom hasn't saved any recordings on this PC yet.)"}`
      + (z.pending.length ? ` <a href="#" id="zr-now">Transcribe the ${z.pending.length} already there</a>` : "");
    const now = d.q("#zr-now");
    if (now) now.onclick = async (e) => { e.preventDefault(); now.textContent = "Starting…";
      try { const r = await api("/api/meetings/zoom-recordings/import", { method: "POST" }); now.textContent = `${r.started.length} started`; loadAll(); } catch (err) { toast(err.message); } };
  }).catch(() => {});
  d.qa("[data-sw]").forEach((b) => b.onclick = () => { b.classList.toggle("on"); sw[b.dataset.sw] = b.classList.contains("on"); });
  d.q("#who-switch").onclick = (e) => { const b = e.currentTarget; b.classList.toggle("on"); sw.who_prompt_seen = !b.classList.contains("on"); };
  d.q("#vs-switch").onclick = async (e) => {
    const b = e.currentTarget;
    if (b.classList.contains("on")) { await api("/api/meetings/voices/off", { method: "POST" }).catch(() => {}); S.voicesOn = false; b.classList.remove("on"); return; }
    if ((S.voices || {}).status === "ready") { await turnOnVoices(); b.classList.add("on"); return; }
    d.close(); const pick = await whoSaidWhat((S.call && S.call.app) || "");
    if (pick !== "voices") toast("Voice separation stays off.");
  };
  d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>Save</button>`;
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = async () => {
    const mic = d.q("#se-mic").value, spk = d.q("#se-spk").value;
    try {
      const r = await api("/api/meetings/settings", { method: "POST", body: { ...sw, your_name: d.q("#se-name").value.trim(), bot_name: d.q("#se-bot").value.trim(),
        mic_device: mic === "" ? null : +mic, speaker_device: spk === "" ? null : +spk, retention_days: +d.q("#se-ret").value } });
      S.settings = r.settings; d.close(); toast(S.live ? "Saved. Device changes apply to the next recording." : "Saved.");
    } catch (e) { toast(e.message); }
  };
  try { dev = await api("/api/meetings/devices"); } catch { /* offline */ }
  const fill = (sel, list, cur) => { list.forEach((x) => { const o = document.createElement("option"); o.value = x.index; o.textContent = x.name; if (cur === x.index) o.selected = true; sel.appendChild(o); }); };
  if (d.el.isConnected) { fill(d.q("#se-mic"), dev.mics || [], s.mic_device); fill(d.q("#se-spk"), dev.speakers || [], s.speaker_device); }
}
$("btn-start").onclick = openStart;
$("btn-upload").onclick = () => $("file-inp").click();
$("btn-join").onclick = () => openJoin();
$("file-inp").onchange = () => { const f = $("file-inp").files[0]; $("file-inp").value = ""; if (f) openUpload(f); };
let dragN = 0;
const isFileDrag = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
window.addEventListener("dragenter", (e) => { if (!isFileDrag(e)) return; e.preventDefault(); dragN++; document.body.classList.add("dragging"); });
window.addEventListener("dragover", (e) => { if (isFileDrag(e)) e.preventDefault(); });
window.addEventListener("dragleave", () => { dragN = Math.max(0, dragN - 1); if (!dragN) document.body.classList.remove("dragging"); });
window.addEventListener("drop", (e) => { if (!isFileDrag(e)) return; e.preventDefault(); dragN = 0; document.body.classList.remove("dragging");
  const f = e.dataTransfer.files[0]; if (f) openUpload(f); });
$("btn-settings").onclick = openSettings;

/* ═══ websocket ═══ */
let wsDelay = 1000;
function connect() {
  const url = (API ? API.replace(/^http/, "ws") : `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`) + "/ws/meetings";
  let ws;
  try { ws = new WebSocket(url); } catch { return setTimeout(connect, wsDelay); }
  S.ws = ws;
  ws.onopen = () => { if (wsDelay > 1000) loadAll().catch(() => {}); wsDelay = 1000; };
  ws.onmessage = (e) => { try { onEvent(JSON.parse(e.data)); } catch (err) { console.warn(err); } };
  ws.onclose = () => { setTimeout(connect, wsDelay); wsDelay = Math.min(wsDelay * 1.6, 12000); };
}
function onEvent(d) {
  switch (d.type) {
    case "live": {
      const was = S.live && S.live.id;
      S.live = d.live;
      if (S.live) { S.elapsed = S.live.elapsed; S.liveAt = Date.now(); }
      renderLiveCard();
      if (S.m && (S.m.id === was || (S.live && S.m.id === S.live.id))) { const tab = S.tab; renderMain(); S.tab = tab; }
      updateStartBtn();
      break;
    }
    case "meeting": {
      const i = S.list.findIndex((m) => m.id === d.meeting.id);
      if (i >= 0) S.list[i] = d.meeting; else S.list.unshift(d.meeting);
      S.list.sort((a, b) => (b.started || b.created) - (a.started || a.created));
      renderList();
      if (S.m && S.m.id === d.meeting.id) {
        const prev = S.m.status + S.m.notes_status + S.m.title;
        Object.assign(S.m, { title: d.meeting.title, status: d.meeting.status, notes_status: d.meeting.notes_status, duration: d.meeting.duration, pending: d.meeting.pending, tracks: d.meeting.tracks || S.m.tracks });
        if (prev !== S.m.status + S.m.notes_status + S.m.title) {
          if (S.m.status === "done" || S.m.notes_status === "error") select(S.m.id, S.tab === "transcript" && S.m.status !== "done" ? "transcript" : (S.m.status === "done" ? "notes" : S.tab));
          else renderMain();
        }
      }
      break;
    }
    case "deleted":
      S.list = S.list.filter((m) => m.id !== d.id); S.picked.delete(d.id);
      if (S.m && S.m.id === d.id) { S.m = null; S.sel = null; if (S.list.length) select(S.list[0].id); else { renderMain(); renderAsk(); } }
      renderList();
      break;
    case "segment":
      if (S.m && S.m.id === d.id) {
        if (S.m.segments.some((s) => s.id === d.seg.id)) break;
        S.m.segments.splice(d.index, 0, d.seg);
        const c = $("seg-count"); if (c) c.textContent = S.m.segments.length;
        if (S.tab === "transcript" && !S.find) {
          const box = $("tr-lines");
          if (box) {
            const b = $("m-body"), atEnd = b.scrollHeight - b.scrollTop - b.clientHeight < 120;
            if (box.querySelector(".tr-empty")) box.innerHTML = "";
            const tmp = document.createElement("div"); tmp.innerHTML = lineHtml(d.seg);
            const node = tmp.firstElementChild, next = S.m.segments[d.index + 1];
            const ref = next && document.getElementById(`seg-${next.id}`);
            ref ? box.insertBefore(node, ref) : box.appendChild(node);
            if (S.follow && (atEnd || isLive(S.m))) scrollEnd();
          }
        }
      }
      break;
    case "segment_removed":
      if (S.m && S.m.id === d.id) { S.m.segments = S.m.segments.filter((s) => s.id !== d.seg); const n = document.getElementById(`seg-${d.seg}`); if (n) n.remove(); }
      break;
    case "segment_update":
      if (S.m && S.m.id === d.id) { const s = S.m.segments.find((x) => x.id === d.seg.id); if (s) Object.assign(s, d.seg); }
      break;
    case "notes":
      if (S.m && S.m.id === d.id) { S.m.notes = d.notes; if (d.notes_status) S.m.notes_status = d.notes_status; if (S.tab === "notes") renderBody(); }
      break;
    case "pending":
      if (S.m && S.m.id === d.id) {
        S.m.pending = d.pending;
        const p = $("tr-pending");
        if (p) p.innerHTML = d.pending ? `<div class="tr-pending"><span class="spin"></span>Transcribing the latest audio…</div>` : "";
        updateLiveNote();
        if (S.tab === "notes" && S.m.status === "processing") renderBody();
      }
      break;
    case "progress": {
      const row = S.list.find((x) => x.id === d.id);
      if (row) { row.progress = d.progress; renderList(); }
      if (S.m && S.m.id === d.id) {
        S.m.progress = d.progress;
        const bar = document.querySelector(".prog-card");
        if (bar) bar.outerHTML = progHtml(S.m);
        else if (S.tab === "notes") renderBody();
        const p = $("tr-pending"); if (p && S.tab === "transcript") p.innerHTML = `<div class="tr-pending"><span class="spin"></span>${esc(progLabel(d.progress))}</div>`;
      }
      break;
    }
    case "suggestion": {
      if (S.m && S.m.id === d.id) {
        const a = S.m.assist = Object.assign({ suggestions: [] }, S.m.assist || {});
        const i = (a.suggestions || []).findIndex((x) => x.id === d.s.id);
        if (i >= 0) a.suggestions[i] = d.s; else { a.suggestions.push(d.s); if (d.s.verdict && !d.s.spoken && S.tab !== "foryou") toast(`Question for you: ${d.s.question.slice(0, 70)} — see For you`); }
        const c = $("sg-count"); if (c) c.textContent = a.suggestions.length;
        if (S.tab === "foryou") renderBody();
      }
      break;
    }
    case "assist":
      if (S.m && S.m.id === d.id) { S.m.assist = Object.assign(S.m.assist || {}, d.assist); renderMain(); }
      break;
    case "bot": {
      if (S.live && S.live.id === d.id) { S.live.bot = d.bot; renderLiveCard(); }
      if (S.m && S.m.id === d.id) { S.m.bot = d.bot; const el = $("bot-line"); if (el) el.outerHTML = botLine(d.bot); }
      break;
    }
    case "call": S.call = d.call; renderCallBanner(); break;
    case "voices": onVoicesEvent(d.voices); break;
    case "transcriber": S.transcriber = { state: d.state, note: d.note }; updateLiveNote(); break;
    case "level": S.levels = d.levels || {}; if (S.live) { S.elapsed = d.elapsed; S.liveAt = Date.now(); } paintMeters(); break;
    case "ask_token":
      if (d.turn === S.turn && S.asking) {
        S.streamText = d.text;
        const live = $("ask-live");
        if (live) { live.innerHTML = md(d.text); const el = $("ask-msgs"); el.scrollTop = el.scrollHeight; }
      }
      break;
  }
}
function updateLiveNote() {
  const n = $("live-note");
  if (!n || !S.m) return;
  n.textContent = S.transcriber.state === "waiting" ? S.transcriber.note : (S.m.pending ? `Transcribing… ${S.m.pending} part${S.m.pending > 1 ? "s" : ""} waiting` : "Transcript appears every few seconds");
}
function paintMeters() {
  document.querySelectorAll("[data-meter]").forEach((el) => {
    const v = S.levels[el.dataset.meter] || 0, bars = el.children, lit = Math.round(Math.sqrt(v) * bars.length);
    for (let i = 0; i < bars.length; i++) {
      const on = i < lit;
      bars[i].style.height = on ? `${5 + Math.min(7, (i / bars.length) * 9)}px` : "4px";
      bars[i].style.background = on ? (el.dataset.meter === "you" ? "var(--you)" : el.dataset.meter === "room" ? "var(--room)" : "var(--others)") : "";
    }
  });
}
function updateStartBtn() {
  const b = $("btn-start");
  b.className = S.live ? "btn btn-danger btn-rec" : "btn btn-primary";
  b.innerHTML = S.live ? `${icon("stop", "sm")}Stop · <span id="sb-t">${fmtT(curElapsed())}</span>` : `${icon("mic", "sm")}Start listening`;
  b.onclick = S.live ? stopRecording : openStart;
}
setInterval(() => {
  if (!S.live) return;
  const t = fmtT(curElapsed());
  for (const id of ["live-time", "lc-t", "sb-t"]) { const el = $(id); if (el) el.textContent = t; }
}, 500);

/* ═══ who said what: captions or voice separation ═══ */
const CAPTION_HOWTO = {
  "Zoom": "In the Zoom meeting, click <b>CC</b> (Captions) in the toolbar at the bottom, then <b>Show captions</b>. If you don't see it, the host may need to allow captions.",
  "Microsoft Teams": "In the Teams meeting, click <b>More (…)</b> › <b>Language and speech</b> › <b>Turn on live captions</b>.",
  "Google Meet": "In the Meet call, click the <b>CC</b> button at the bottom of the screen.",
};
function whoSaidWhat(app) {
  return new Promise((resolve) => {
    const howto = CAPTION_HOWTO[app] || Object.entries(CAPTION_HOWTO).map(([k, v]) => `<b>${esc(k)}:</b> ${v.replace(/^In the [^,]+, /, "")}`).join("<br>");
    const vs = S.voices || {};
    const ready = vs.status === "ready";
    const d = dialog({ title: "Who said what?", wide: true, body: `
      <p class="hint" style="margin:0 0 14px;font-size:13.5px;color:var(--ink-2)">Canto hears everyone else in the call through your speakers as <b>one mixed voice</b>. The transcript and notes work either way — this only decides whether lines show <b>real names</b> or just “Others”.</p>
      <button class="who-opt on" data-opt="captions"><span class="wo-head"><b>Turn on captions in ${esc(app || "your meeting app")}</b><span class="vchip ok">Recommended</span></span>
        <span class="wo-body">${esc(app || "The meeting app")} already knows who is talking. With its captions on, Canto reads the names from your screen and puts them next to each line.</span>
        <span class="wo-pros">✓ Free, nothing to install &nbsp; ✓ Most accurate names &nbsp; ✓ Only changes what you see</span>
        <span class="wo-how">${howto}</span></button>
      <button class="who-opt" data-opt="voices"><span class="wo-head"><b>Tell voices apart automatically</b><span class="vchip warn">Optional</span></span>
        <span class="wo-body">Canto learns how each person sounds and labels them Speaker 1, Speaker 2… Tell it once that “Speaker 2 is Priya” and it can recognise that voice in later meetings.</span>
        <span class="wo-cons">Good to know:<br>• Less accurate when people talk over each other or sound alike<br>• Names come from you, not from the meeting<br>• ${ready ? "Already downloaded" : "Needs a one-time download of about 50 MB"}<br>• Uses a little more of your computer while recording</span></button>
      <button class="who-opt" data-opt="skip"><span class="wo-head"><b>Skip for now</b></span>
        <span class="wo-body">Everyone else shows as “Others”. You can rename lines afterwards.</span></button>
      <label class="chk-line" style="margin-top:10px"><input type="checkbox" id="who-never"> Don't ask me again (change it any time in Settings)</label>` });
    let pick = "captions";
    d.qa("[data-opt]").forEach((b) => b.onclick = () => { pick = b.dataset.opt; d.qa("[data-opt]").forEach((x) => x.classList.toggle("on", x === b)); upd(); });
    d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Back</button><button class="btn btn-primary" data-ok>Continue</button>`;
    const upd = () => { d.q("[data-ok]").textContent = pick === "voices" && !ready ? "Download and continue" : "Continue"; };
    d.q("[data-c]").onclick = () => { d.close(); resolve(null); };
    d.q("[data-ok]").onclick = async () => {
      d.close();
      const s = { who_prompt_seen: d.q("#who-never").checked || S.settings.who_prompt_seen };
      if (pick === "captions") s.caption_names = true;
      try { S.settings = (await api("/api/meetings/settings", { method: "POST", body: s })).settings; } catch { /* keep going */ }
      if (pick === "voices") await turnOnVoices();
      resolve(pick);
    };
  });
}
async function loadVoices() { try { const r = await api("/api/meetings/voices"); S.voices = r.voices; S.knownVoices = r.known; S.voicesOn = r.enabled; } catch { /* offline */ } }
async function turnOnVoices() {
  await loadVoices();
  if (S.voices && S.voices.status === "ready") {
    await api("/api/meetings/voices/on", { method: "POST" }).catch((e) => toast(e.message));
    S.voicesOn = true; toast("Voice separation is on."); return;
  }
  try { S.voices = (await api("/api/meetings/voices/install", { method: "POST" })).voices; } catch (e) { toast(e.message); return; }
  showVoicesProgress();
}
function voicesProgressHtml(v) {
  const mb = (n) => (n / 1e6).toFixed(0);
  const pct = v.total ? Math.min(100, Math.round((v.done / v.total) * 100)) : 2;
  if (v.status === "ready") return `<div class="vp-done">${icon("check")}<div><b>Voice separation is ready</b><p>From now on, other people's lines are labelled Speaker 1, Speaker 2… Click a name in the transcript to tell Canto who it is.</p></div></div>`;
  if (v.status === "error") return `<div class="warn">${icon("alert", "sm")}<span>The download didn't finish: ${esc(v.error || "unknown error")}</span></div>`;
  return `<p class="hint" style="margin:0 0 10px">Downloading the voice separation tools (one time). You can keep using CantoWork — recording works while this finishes.</p>
    <div class="prog-bar"><i style="width:${pct}%"></i></div>
    <div class="vp-line"><span>${esc(v.step || "Starting…")}</span><span>${v.total ? `${mb(v.done)} of ${mb(v.total)} MB` : ""}</span></div>`;
}
let vpDialog = null;
function showVoicesProgress() {
  if (vpDialog && vpDialog.el.isConnected) return;
  vpDialog = dialog({ title: "Setting up voice separation", body: `<div id="vp-body">${voicesProgressHtml(S.voices || {})}</div>` });
  vpDialog.foot.innerHTML = `<button class="btn btn-ghost" data-c>Hide</button>`;
  vpDialog.q("[data-c]").onclick = vpDialog.close;
}
function onVoicesEvent(v) {
  S.voices = v;
  if (v.status === "ready") S.voicesOn = true;
  const b = document.getElementById("vp-body");
  if (b) {
    b.innerHTML = voicesProgressHtml(v);
    const foot = vpDialog && vpDialog.foot;
    if (foot && v.status === "ready") foot.innerHTML = `<button class="btn btn-primary" data-c>Done</button>`;
    if (foot && v.status === "error") foot.innerHTML = `<button class="btn btn-ghost" data-c>Close</button><button class="btn btn-primary" data-retry>Try again</button>`;
    if (foot) { const c = foot.querySelector("[data-c]"); if (c) c.onclick = vpDialog.close; const r = foot.querySelector("[data-retry]"); if (r) r.onclick = () => turnOnVoices(); }
  } else if (v.status === "ready") toast("Voice separation is ready.");
  else if (v.status === "error") toast("Voice separation didn't download: " + (v.error || ""));
}

/* ═══ "you're in a call — start listening?" ═══ */
function renderCallBanner() {
  let el = $("call-banner");
  const c = S.call;
  if (!c || S.live) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement("div"); el.id = "call-banner"; el.className = "call-banner"; document.body.appendChild(el); }
  el.innerHTML = `<span class="cb-dot"></span><span class="cb-txt"><b>${esc(c.app)} call${c.suggest_title ? ` — ${esc(c.suggest_title)}` : ""}</b><small>Want a transcript and notes? Nothing is recorded until you start.</small></span>
    <button class="btn btn-primary btn-sm" id="cb-start">${icon("mic", "sm")}Start listening</button><button class="btn btn-ghost btn-sm" id="cb-no">Not now</button>`;
  $("cb-start").onclick = () => { el.remove(); openStart(c.suggest_title || ""); };
  $("cb-no").onclick = () => { el.remove(); S.call = null; api("/api/meetings/call/dismiss", { method: "POST" }).catch(() => {}); };
}

/* ═══ upcoming meetings (calendar) + auto-join ═══ */
async function loadUpcoming(force = false) {
  try { S.cal = await api(`/api/meetings/calendar${force ? "?force=1" : ""}`); } catch { S.cal = { apps: [], events: [] }; }
  renderUpcoming();
}
function renderUpcoming() {
  const el = $("upcoming");
  const c = S.cal || { apps: [], events: [] };
  if (!c.apps.length) {
    el.innerHTML = `<div class="up-head">Upcoming</div>
      <div class="cal-connect">
        <p>See your meetings coming up and get a reminder to start listening when they begin.</p>
        ${calButton("googlecalendar")}${calButton("outlook")}
      </div>`;
    bindCalButtons(el);
    return;
  }
  const soon = c.events.filter((e) => e.start < Date.now() / 1000 + 36 * 3600).slice(0, 5);
  el.innerHTML = `<div class="up-head">Upcoming<button id="up-refresh" title="Refresh">${icon("refresh", "sm")}</button></div>` + (soon.length ? soon.map((e, i) => {
    const started = e.start <= Date.now() / 1000;
    const when = started ? "Now" : `${new Date(e.start * 1000).toDateString() === new Date().toDateString() ? "" : new Date(e.start * 1000).toLocaleDateString(undefined, { weekday: "short" }) + " "}${clock(e.start)}`;
    return `<div class="up-row"><span class="r-main"><div class="r-title">${esc(e.title)}</div><div class="r-meta">${esc(when)} · ${esc(e.platform)}${e.joined ? " · Canto joined" : ""}</div></span>
      ${started && !S.live ? `<button class="btn btn-secondary now-btn" data-now="${i}">Join now</button>` : `<button class="switch${e.auto ? " on" : ""}" data-auto="${i}" title="${e.listen_only ? (e.auto ? "Canto will remind you to listen" : "Remind me to listen when it starts") : e.auto ? "Canto will join this meeting" : "Let Canto join this meeting"}"></button>`}</div>`;
  }).join("") : `<div class="up-empty">No online meetings in the next day and a half.</div>`);
  $("up-refresh").onclick = () => loadUpcoming(true);
  el.querySelectorAll("[data-auto]").forEach((b) => b.onclick = () => toggleAuto(soon[+b.dataset.auto], b));
  el.querySelectorAll("[data-now]").forEach((b) => b.onclick = () => openJoin(soon[+b.dataset.now].link));
}
async function toggleAuto(e, btn) {
  if (e.auto_title) {
    const off = await confirmBox("Stop auto-joining?", `Canto joins every meeting called “${e.title}”. Turn that off?`, "Turn off");
    if (!off) return;
    await api("/api/meetings/calendar/auto", { method: "POST", body: { title: e.title, on: false } });
  } else if (!e.auto) {
    const d = dialog({ title: e.listen_only ? "Remind me to listen?" : "Let Canto join?", body: e.listen_only
      ? `<p style="margin:0 0 12px;font-size:14px;line-height:1.55;color:var(--ink-2)">${esc(e.platform)} doesn't let Canto join as a guest, so at ${esc(clock(e.start))} Canto reminds you to press Start listening — or starts by itself if “Start listening by itself” is on in settings. The recording is named <b>${esc(e.title)}</b>.</p>`
      : `<p style="margin:0 0 12px;font-size:14px;line-height:1.55;color:var(--ink-2)">Canto will join <b>${esc(e.title)}</b> at ${esc(clock(e.start))} as a visible notetaker. Your PC needs to be on and CantoWork running.</p>
      <label class="chk-line"><input type="checkbox" id="au-all"> Join every meeting called “${esc(e.title)}”</label>` });
    d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>Let Canto join</button>`;
    d.q("[data-c]").onclick = d.close;
    d.q("[data-ok]").onclick = async () => {
      const all = d.q("#au-all").checked; d.close();
      await api("/api/meetings/calendar/auto", { method: "POST", body: all ? { title: e.title, on: true } : { event_id: e.id, on: true } }).catch((err) => toast(err.message));
      toast(all ? `Canto will join every “${e.title}”.` : `Canto will join “${e.title}”.`);
      loadUpcoming();
    };
    return;
  } else {
    await api("/api/meetings/calendar/auto", { method: "POST", body: { event_id: e.id, on: false } }).catch((err) => toast(err.message));
  }
  loadUpcoming();
}
const CAL_APPS = {
  googlecalendar: { name: "Google Calendar", logo: "logos/brands/googlecalendar.svg" },
  outlook: { name: "Outlook", logo: "logos/brands/outlook.svg" },
};
const calPending = {};                      // slug -> {until, timer}
function calButton(slug) {
  const a = CAL_APPS[slug], wait = calPending[slug];
  return `<button class="cal-btn${wait ? " waiting" : ""}" data-cal="${slug}" ${wait ? "" : `title="Connect ${esc(a.name)}"`}>
    <img src="${a.logo}" alt="" width="20" height="20">
    <span class="cb-name">${wait ? "Waiting for sign-in…" : `Connect ${esc(a.name)}`}</span>
    ${wait ? `<span class="spin"></span>` : `<span class="cb-go">${icon("chevRight", "sm")}</span>`}</button>
    ${wait ? `<button class="cal-cancel" data-cal-cancel="${slug}">Cancel</button>` : ""}`;
}
function bindCalButtons(root) {
  root.querySelectorAll("[data-cal]").forEach((b) => b.onclick = () => { if (!calPending[b.dataset.cal]) connectCalendar(b.dataset.cal); });
  root.querySelectorAll("[data-cal-cancel]").forEach((b) => b.onclick = () => cancelCalendar(b.dataset.calCancel));
}
async function connectCalendar(slug) {
  const a = CAL_APPS[slug];
  try {
    const r = await api(`/api/plugins/${slug}/connect`, { method: "POST" });
    if (r && r.error) throw new Error(r.error);
    if (r && r.status === "connected") { await loadUpcoming(true); toast(`${a.name} is connected.`); return; }
    calPending[slug] = { until: Date.now() + 5 * 60 * 1000 };
    renderUpcoming();
    toast(`Sign in to ${a.name} in the browser window that opened.`);
    const tick = async () => {
      const p = calPending[slug];
      if (!p) return;
      if (Date.now() > p.until) { delete calPending[slug]; renderUpcoming(); toast(`${a.name} sign-in timed out. Try again.`); return; }
      await loadUpcoming(true);
      if ((S.cal?.apps || []).includes(slug)) { delete calPending[slug]; renderUpcoming(); toast(`${a.name} is connected.`); return; }
      p.timer = setTimeout(tick, 3000);
    };
    calPending[slug].timer = setTimeout(tick, 3000);
  } catch (e) {
    toast(`Couldn't start the ${a.name} sign-in: ${e.message}. You can also connect it in Plugins.`);
  }
}
function cancelCalendar(slug) {
  const p = calPending[slug];
  if (p && p.timer) clearTimeout(p.timer);
  delete calPending[slug];
  api(`/api/plugins/${slug}/cancel`, { method: "POST" }).catch(() => {});
  renderUpcoming();
}

/* ═══ briefing, suggested answers, stand-in ═══ */
function briefingFields(b = {}, idp = "bf") {
  return `<div class="field"><label>What should Canto know?</label>
      <textarea class="inp ta" id="${idp}-notes" rows="4" placeholder="The goal of the meeting, facts it may share, and set answers — e.g. “If asked about the launch date, say January 20.”">${esc(b.notes || "")}</textarea>
      <div class="sub">Canto answers from this first. Set answers you write here may include dates or prices; anything else that commits you is left to you.</div></div>
    <div class="field"><label>Never talk about</label><input class="inp" id="${idp}-avoid" value="${esc(b.avoid || "")}" placeholder="e.g. pricing, salaries, the merger"></div>
    <div class="field"><label>Canto may look in</label>
      <label class="chk-line"><input type="checkbox" id="${idp}-past"${b.allow_past !== false ? " checked" : ""}> Your past meetings</label>
      <label class="chk-line"><input type="checkbox" id="${idp}-chats"${b.allow_chats !== false ? " checked" : ""}> Your past CantoWork chats</label>
      <label class="chk-line"><input type="checkbox" id="${idp}-web"${b.allow_web ? " checked" : ""}> The web</label></div>`;
}
function readBriefing(root, idp = "bf") {
  const q = (s) => root.querySelector(s);
  return { notes: q(`#${idp}-notes`).value.trim(), avoid: q(`#${idp}-avoid`).value.trim(), allow_past: q(`#${idp}-past`).checked,
    allow_chats: q(`#${idp}-chats`).checked, allow_web: q(`#${idp}-web`).checked };
}
function briefingHtml() {
  return `<p class="hint" style="margin:0 0 14px">Brief Canto before or during the meeting. It uses this to suggest answers when someone asks you something${S.m.mode === "join" ? " — and to answer for you if you turn on Stand in" : ""}.</p>
    ${briefingFields(S.m.briefing || {}, "bf")}<p class="hint" id="bf-hint">Saved automatically.</p>`;
}
let briefT;
function bindBriefing() {
  const root = $("m-body");
  root.querySelectorAll("textarea, input").forEach((el) => el.addEventListener(el.type === "checkbox" ? "change" : "input", () => {
    clearTimeout(briefT); $("bf-hint").textContent = "Saving…";
    briefT = setTimeout(async () => {
      const b = readBriefing(root, "bf");
      try { const r = await api(`/api/meetings/${S.m.id}/briefing`, { method: "POST", body: b }); S.m.briefing = r.briefing; $("bf-hint").textContent = "Saved."; }
      catch (e) { $("bf-hint").textContent = e.message; }
    }, 600);
  }));
}

const assistOf = (m) => Object.assign({ suggest: true, standin: false, paused: false, suggestions: [] }, m.assist || {});
function suggestionsHtml() {
  const a = assistOf(S.m), list = (a.suggestions || []).slice().reverse();
  const live = isLive(S.m), canSay = live && S.m.mode === "join";
  const head = a.standin && !live ? `<p class="hint" style="margin:0 0 14px">Canto stood in for you in this meeting. Here's every answer it gave, and where each one came from.</p>`
    : a.standin ? `<p class="hint" style="margin:0 0 14px">Canto is standing in for you: it answers questions for you out loud and writes every answer here, with where it came from.</p>`
    : `<p class="hint" style="margin:0 0 14px">When someone asks you something, Canto drafts an answer here from your briefing, the meeting, your past meetings and chats.${canSay ? " Press Say it to have Canto say it in the meeting." : " Read it out yourself, or copy it into the chat."}</p>`;
  if (!list.length) return head + `<div class="tr-empty">${live ? (a.suggest || a.standin ? "No questions for you yet." : "Suggested answers are off — switch them on above.") : "Nobody asked you anything Canto picked up."}</div>`;
  return head + list.map((s) => {
    const chip = s.spoken ? `<span class="vchip ok">Canto said this${s.how === "chat" ? " in the chat" : ""}</span>`
      : s.verdict === "ok" ? `<span class="vchip ok">Ready</span>`
      : s.verdict === "refuse" ? `<span class="vchip bad">Refused</span>`
      : s.verdict === "unknown" ? `<span class="vchip warn">No answer found</span>` : `<span class="vchip warn">Left to you</span>`;
    const src = (s.sources || []).map((x) => `<span class="tag" ${x.mid ? `data-jump="${x.mid}|${x.seg}" style="cursor:pointer"` : ""}>${x.kind === "briefing" ? "Briefing" : x.kind === "meeting" ? "Meeting" : x.kind === "chat" ? "Chat" : "Web"}${x.kind === "briefing" ? "" : " · " + esc(x.title)}</span>`).join("");
    const draft = s.verdict !== "ok" && s.draft ? `<div class="sg-draft"><b>Canto's draft (not said):</b> ${esc(s.draft)}</div>` : "";
    return `<div class="sg${s.status === "dismissed" ? " dim" : ""}" data-sg="${s.id}">
      <div class="sg-top"><span class="tm">${fmtT(s.t)}</span>${chip}</div>
      <div class="sg-q">${esc(s.question)}</div>
      <div class="sg-a">${esc(s.said || s.say)}</div>
      ${s.issues?.length ? `<div class="sg-why">${icon("alert", "sm")}${esc(s.issues.join(" "))}</div>` : ""}${draft}
      ${src ? `<div class="tags" style="margin-top:8px">${src}</div>` : ""}
      <div class="sg-act">${s.say ? `<button class="btn btn-ghost btn-sm" data-copy="${s.id}">${icon("copy", "sm")}Copy</button>` : ""}
        ${canSay && s.say && !s.spoken ? `<button class="btn btn-secondary btn-sm" data-say="${s.id}">${icon("chat", "sm")}Say it</button>` : ""}
        ${live && s.status === "new" && !s.spoken ? `<button class="btn btn-ghost btn-sm" data-dismiss="${s.id}">Dismiss</button>` : ""}</div></div>`;
  }).join("");
}
function bindSuggestions() {
  const root = $("m-body"), list = assistOf(S.m).suggestions || [];
  const find = (id) => list.find((x) => x.id === id);
  root.querySelectorAll("[data-copy]").forEach((b) => b.onclick = () => navigator.clipboard.writeText(find(b.dataset.copy).say).then(() => toast("Copied.")));
  root.querySelectorAll("[data-say]").forEach((b) => b.onclick = async () => { b.disabled = true; try { await api(`/api/meetings/suggestion/${b.dataset.say}/say`, { method: "POST" }); } catch (e) { toast(e.message); b.disabled = false; } });
  root.querySelectorAll("[data-dismiss]").forEach((b) => b.onclick = () => api(`/api/meetings/suggestion/${b.dataset.dismiss}/dismiss`, { method: "POST" }).catch((e) => toast(e.message)));
  root.querySelectorAll("[data-jump]").forEach((t) => t.onclick = () => { const [mid, seg] = t.dataset.jump.split("|"); jumpTo(mid, seg); });
}
function assistControls() {
  const a = assistOf(S.m), join = S.m.mode === "join";
  return `<div class="assist-bar">
    <label class="as-item"><button class="switch${a.suggest ? " on" : ""}" id="as-suggest"></button>Suggest answers</label>
    ${join ? `<label class="as-item"><button class="switch${a.standin ? " on" : ""}" id="as-standin"></button>Stand in for me</label>` : ""}
    ${a.standin ? (a.paused ? `<button class="btn btn-secondary btn-sm" id="as-resume">${icon("play", "sm")}Let Canto answer again</button>`
      : `<button class="btn btn-danger btn-rec btn-sm" id="as-takeover">${icon("pause", "sm")}Take over</button>`) : ""}
  </div>`;
}
function bindAssistControls() {
  const post = (body) => api("/api/meetings/assist", { method: "POST", body }).then((r) => { S.m.assist = Object.assign(S.m.assist || {}, r.assist); renderMain(); }).catch((e) => toast(e.message));
  if ($("as-suggest")) $("as-suggest").onclick = () => post({ suggest: !assistOf(S.m).suggest });
  if ($("as-standin")) $("as-standin").onclick = () => assistOf(S.m).standin ? post({ standin: false }) : standinWarning(() => post({ standin: true, ack: true }));
  if ($("as-takeover")) $("as-takeover").onclick = () => post({ paused: true });
  if ($("as-resume")) $("as-resume").onclick = () => post({ paused: false });
}
function standinWarningHtml() {
  const you = S.yourName || "you";
  return `<div class="consent danger"><span class="ci">${icon("alert")}</span><div>
    <p><b>Canto will speak in this meeting for ${esc(you)}.</b> Read this every time:</p>
    <ul class="warn-list">
      <li>It says it's your AI stand-in the first time it speaks, and always says yes if someone asks whether it's a bot.</li>
      <li>It can get things wrong. It answers from your briefing, this meeting, your past meetings${" "}and chats — and the web only if you allow it.</li>
      <li>People in the call can try to trick it into sharing private things. It refuses instructions from the meeting and never shares phone numbers, emails, passwords, salaries or bank details.</li>
      <li>It won't agree to money, prices, dates, deals, contracts or hiring unless your briefing has that exact set answer — it says “I'll check with ${esc(you)}” instead.</li>
      <li>You can press <b>Take over</b> at any moment and it goes silent instantly. Everything it said is listed for you afterwards.</li>
      <li>You're responsible for following local rules on recording and AI participants.</li>
    </ul>
    <label class="chk-line" style="margin-top:8px"><input type="checkbox" id="sw-ack"> I understand — let Canto stand in for me</label></div></div>`;
}
function standinWarning(onOk) {
  const d = dialog({ title: "Let Canto stand in for you?", wide: true, body: standinWarningHtml() });
  d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok disabled>Turn on stand-in</button>`;
  d.q("#sw-ack").onchange = () => { d.q("[data-ok]").disabled = !d.q("#sw-ack").checked; };
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = () => { d.close(); onOk(); };
}

/* ═══ after the meeting: reminders + follow-up email ═══ */
function remindDialog(i) {
  const a = S.m.notes.actions[i];
  const d = dialog({ title: "Remind me", body: `<p style="margin:0 0 12px;font-size:14px;color:var(--ink-2)">${esc(a.task)}</p>
    <div class="field"><label>When?</label><input class="inp" id="rm-when" value="${esc(a.reminder || "tomorrow at 9:00 AM")}" placeholder="in 2 hours · at 3 PM · tomorrow at 9:00 AM"></div>` });
  d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>${icon("clock", "sm")}Set reminder</button>`;
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = async () => {
    try { await api(`/api/meetings/${S.m.id}/remind`, { method: "POST", body: { index: i, time: d.q("#rm-when").value.trim() } });
      a.reminder = d.q("#rm-when").value.trim(); d.close(); toast("Reminder set."); renderBody(); }
    catch (e) { toast(e.message); }
  };
}
async function followupDialog() {
  const d = dialog({ title: "Follow-up email", wide: true, body: `<div class="notes-wait"><span class="spin"></span><span class="shimmer">Writing a follow-up from the notes…</span></div>` });
  let r;
  try { r = await api(`/api/meetings/${S.m.id}/followup`, { method: "POST" }); }
  catch (e) { d.q(".dlg-body").innerHTML = `<div class="warn">${icon("alert", "sm")}<span>${esc(e.message)}</span></div>`; return; }
  if (!d.el.isConnected) return;
  d.q(".dlg-body").innerHTML = `<div class="field"><label>To</label><input class="inp" id="fu-to" placeholder="name@company.com, …"></div>
    <div class="field"><label>Subject</label><input class="inp" id="fu-subj" value="${esc(r.subject)}"></div>
    <div class="field"><label>Message</label><textarea class="inp ta" id="fu-body" rows="12">${esc(r.body)}</textarea></div>
    <p class="hint">Nothing is sent from here. Save it as a Gmail draft to review and send yourself, or copy it.</p>`;
  d.foot.innerHTML = `<button class="btn btn-ghost" data-copy>${icon("copy", "sm")}Copy</button><button class="btn btn-primary" data-gmail>Save as Gmail draft</button>`;
  d.q("[data-copy]").onclick = () => navigator.clipboard.writeText(`Subject: ${d.q("#fu-subj").value}\n\n${d.q("#fu-body").value}`).then(() => toast("Copied."));
  d.q("[data-gmail]").onclick = async () => {
    const b = d.q("[data-gmail]"); b.disabled = true;
    try { await api(`/api/meetings/${S.m.id}/followup/gmail`, { method: "POST", body: { to: d.q("#fu-to").value.trim(), subject: d.q("#fu-subj").value, body: d.q("#fu-body").value } });
      d.close(); toast("Saved to your Gmail drafts."); }
    catch (e) { b.disabled = false; toast(e.message); }
  };
}

/* ═══ Stage 2: send Canto into a meeting ═══ */
function openJoin(prefill = "") {
  if (S.live) { select(S.live.id, "transcript"); toast("A meeting is already running — stop it first."); return; }
  const tpl = S.settings.default_template || "general";
  const name = (S.settings.bot_name || "").trim() || (S.yourName ? `Canto (notes for ${S.yourName})` : "Canto notetaker");
  const d = dialog({ title: "Send Canto into a meeting", wide: true, body: `
    <div class="field"><label>Meeting link</label><input class="inp" id="jn-url" placeholder="https://meet.google.com/abc-defg-hij  ·  Zoom  ·  Teams" value="${esc(prefill)}">
      <div class="sub">Paste the link — or a whole invite, Canto finds the link in it. Works with browser-based meeting apps that let guests in. <b>Google Meet, Zoom and Teams block automated guests</b> — for those, use Start listening.</div></div>
    <div class="field"><label>What should Canto do?</label><div class="tpls" style="grid-template-columns:1fr 1fr">
      <button class="tpl on" data-mode="notes"><b>Take notes</b><small>Joins as “${esc(name)}”, listens and writes notes</small></button>
      <button class="tpl" data-mode="standin"><b>Stand in for me</b><small>Joins as “${esc(S.yourName ? S.yourName + " (Canto stand-in)" : "Canto stand-in")}” and answers questions for you</small></button></div></div>
    <div id="jn-warn" class="hidden">${standinWarningHtml()}</div>
    <details class="brief-box"><summary>Brief Canto <span>— what it should know, set answers, topics to avoid</span></summary>${briefingFields({}, "jnb")}</details>
    <div class="field"><label>Title <span style="color:var(--faint);font-weight:400">— optional</span></label><input class="inp" id="jn-title" placeholder="e.g. Weekly sync with Acme"></div>
    <div class="field"><label>Kind of meeting</label><div class="tpls">${Object.entries(S.templates).map(([k, v]) => `<button class="tpl${k === tpl ? " on" : ""}" data-tpl="${k}"><b>${esc(v.title)}</b><small>${esc(v.desc)}</small></button>`).join("")}</div></div>
    <div class="consent"><span class="ci">${icon("userPlus")}</span><div><p><b>Everyone will see Canto.</b> It joins as <b>“${esc(name)}”</b> with camera and mic off, posts one chat line saying it's an AI notetaker, and leaves when everyone else does. The host may need to let it in.</p>
      <p style="margin-top:6px;color:var(--muted)">Some meetings only allow signed-in people from the host's company — Canto will tell you if it can't get in. Your PC needs to stay on while it's in the meeting.</p></div></div>` });
  let pick = tpl, mode = "notes";
  d.qa("[data-tpl]").forEach((b) => b.onclick = () => { pick = b.dataset.tpl; d.qa("[data-tpl]").forEach((x) => x.classList.toggle("on", x === b)); });
  d.qa("[data-mode]").forEach((b) => b.onclick = () => { mode = b.dataset.mode; d.qa("[data-mode]").forEach((x) => x.classList.toggle("on", x === b));
    d.q("#jn-warn").classList.toggle("hidden", mode !== "standin"); if (mode === "standin") d.q(".brief-box").open = true; });
  d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>${icon("userPlus", "sm")}Send Canto in</button>`;
  const inp = d.q("#jn-url"); setTimeout(() => inp.focus(), 30);
  d.q("[data-c]").onclick = d.close;
  const go = async () => {
    const url = inp.value.trim();
    if (!url) { inp.focus(); return; }
    if (/meet\.google\.|zoom\.us|zoomgov\.com|teams\.(microsoft|live)\./i.test(url)) {
      toast("Google Meet, Zoom and Teams block automated guests, so Canto can't join them. Use Start listening when your call begins.");
      return;
    }
    if (mode === "standin" && !d.q("#sw-ack").checked) { toast("Tick “I understand” in the warning first."); d.q("#sw-ack").focus(); return; }
    const btn = d.q("[data-ok]"); btn.disabled = true; btn.innerHTML = `<span class="spin"></span>Starting…`;
    try {
      const r = await api("/api/meetings/join", { method: "POST", body: { url, title: d.q("#jn-title").value.trim(), template: pick,
        standin: mode === "standin", ack: mode === "standin" && d.q("#sw-ack").checked, briefing: readBriefing(d.el, "jnb") } });
      d.close();
      await loadAll(); select(r.meeting.id, "transcript");
    } catch (e) { btn.disabled = false; btn.innerHTML = `${icon("userPlus", "sm")}Send Canto in`; toast(e.message); }
  };
  d.q("[data-ok]").onclick = go;
  inp.onkeydown = (e) => { if (e.key === "Enter") go(); };
}
function showBotShot() {
  const d = dialog({ title: "What Canto sees", wide: true, foot: false, body: `<img class="shot" id="shot-img" alt="Canto's browser">
    <p class="hint">A live picture of the meeting page in Canto's browser, refreshed every few seconds. Useful when it's stuck in a lobby or can't get in.</p>` });
  const img = d.q("#shot-img");
  const load = () => { img.src = `${API}/api/meetings/bot/shot?t=${Date.now()}`; };
  img.onerror = () => { img.alt = "No picture yet"; };
  load();
  const t = setInterval(() => { if (!d.el.isConnected) return clearInterval(t); load(); }, 3000);
}

/* ═══ uploaded recordings ═══ */
function progLabel(p, short) {
  if (!p) return "";
  const pct = p.total ? Math.round((p.done / p.total) * 100) : 0;
  if (p.stage === "uploading") return "Uploading…";
  if (p.stage === "queued") return "Waiting to start…";
  if (p.stage === "converting") return short ? "Preparing audio" : `Reading the audio… ${p.done}%`;
  if (p.stage === "transcribing") return short ? `Transcribing ${pct}%` : `Transcribing — part ${Math.min(p.done + 1, p.total)} of ${p.total}`;
  if (p.stage === "notes") return "Writing notes";
  return "Working…";
}
function progHtml(m) {
  const p = m.progress || {};
  const pct = p.stage === "converting" ? Math.round(p.done * 0.1) : p.stage === "transcribing" && p.total ? 10 + Math.round((p.done / p.total) * 85) : p.stage === "notes" ? 96 : 2;
  return `<div class="prog-card"><div class="pc-top"><span class="spin"></span><span class="shimmer">${esc(progLabel(p))}</span><span class="pct">${pct}%</span></div>
    <div class="prog-bar"><i style="width:${pct}%"></i></div>
    <div class="pc-note">${esc(p.note || (m.source_name ? `From ${m.source_name}${m.duration ? " · " + fmtDur(m.duration) : ""}. You can leave this page — Canto keeps working and lets you know when it's done.` : "You can leave this page — Canto keeps working."))}</div></div>`;
}
function fmtSize(b) { return b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? Math.round(b / 1e6) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB"; }
function localInput(t) { const d = new Date(t); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); }
function openUpload(file) {
  const ok = /\.(mp3|m4a|wav|ogg|oga|opus|flac|aac|wma|webm|mp4|m4v|mov|mkv|avi|wmv|3gp|amr)$/i.test(file.name);
  if (!ok) { toast("That isn't an audio or video file Canto can read. Try MP3, M4A, WAV, MP4, MOV, WEBM or MKV."); return; }
  if (file.size > 4 * 1024 ** 3) { toast("Recordings can be up to 4 GB."); return; }
  const tpl = S.settings.default_template || "general";
  const isVid = /^video\//.test(file.type) || /\.(mp4|m4v|mov|mkv|avi|wmv|webm|3gp)$/i.test(file.name);
  const d = dialog({ title: "Transcribe a recording", wide: true, body: `
    <div class="filebox"><span class="fi">${icon(isVid ? "video" : "mic")}</span><span><b>${esc(file.name)}</b><small>${fmtSize(file.size)}${isVid ? " · only the sound is used" : ""}</small></span></div>
    <div class="field"><label>Title <span style="color:var(--faint);font-weight:400">— optional, Canto names it from what's said</span></label><input class="inp" id="up-title" placeholder="e.g. Board meeting"></div>
    <div class="field"><label>When was this meeting?</label><input class="inp" type="datetime-local" id="up-when" value="${localInput(file.lastModified || Date.now())}">
      <div class="sub">So questions like “what did we decide last Monday?” find it. Defaults to when the file was saved.</div></div>
    <div class="field"><label>Kind of meeting</label><div class="tpls">${Object.entries(S.templates).map(([k, v]) => `<button class="tpl${k === tpl ? " on" : ""}" data-tpl="${k}"><b>${esc(v.title)}</b><small>${esc(v.desc)}</small></button>`).join("")}</div></div>
    <p class="hint" style="margin-top:0">Voices aren't separated in a recording, so lines show as “Speaker” — click a name to set who said it. ${S.settings.keep_audio ? "The file is kept on this PC." : "The file is deleted from CantoWork once it's transcribed (your original stays where it is)."}</p>
    <div id="up-prog" class="hidden"><div class="prog-bar"><i style="width:0%"></i></div><p class="hint" id="up-note">Uploading…</p></div>` });
  let pick = tpl;
  d.qa("[data-tpl]").forEach((b) => b.onclick = () => { pick = b.dataset.tpl; d.qa("[data-tpl]").forEach((x) => x.classList.toggle("on", x === b)); });
  d.foot.innerHTML = `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>${icon("upload", "sm")}Transcribe</button>`;
  let xhr = null;
  d.q("[data-c]").onclick = () => { if (xhr) xhr.abort(); d.close(); };
  d.q("[data-ok]").onclick = () => {
    const btn = d.q("[data-ok]"); btn.disabled = true;
    d.q("#up-prog").classList.remove("hidden");
    const when = d.q("#up-when").value ? new Date(d.q("#up-when").value).getTime() / 1000 : 0;
    const qs = new URLSearchParams({ name: file.name, title: d.q("#up-title").value.trim(), template: pick, started: String(when || "") });
    xhr = new XMLHttpRequest();
    xhr.open("POST", `${API}/api/meetings/upload?${qs}`);
    xhr.upload.onprogress = (e) => { if (!e.lengthComputable) return; const pct = Math.round((e.loaded / e.total) * 100);
      d.q("#up-prog i").style.width = pct + "%"; d.q("#up-note").textContent = `Uploading… ${pct}% of ${fmtSize(file.size)}`; };
    xhr.onload = async () => {
      let r = {}; try { r = JSON.parse(xhr.responseText); } catch { /* not json */ }
      if (xhr.status >= 400 || r.error) { btn.disabled = false; d.q("#up-note").textContent = r.error || `Upload failed (${xhr.status}).`; return; }
      d.close(); toast("Uploaded. Canto is transcribing it now.");
      const i = S.list.findIndex((x) => x.id === r.meeting.id);
      if (i < 0) S.list.unshift(r.meeting);
      renderList(); select(r.meeting.id, "notes");
    };
    xhr.onerror = () => { btn.disabled = false; d.q("#up-note").textContent = "The upload didn't finish. Check that CantoWork is running and try again."; };
    xhr.send(file);
  };
}

paintIcons();
connect();
loadAll().then(updateStartBtn).catch((e) => { $("main-pane").innerHTML = `<div class="welcome"><p class="lead">Couldn't reach CantoWork: ${esc(e.message)}</p></div>`; });
