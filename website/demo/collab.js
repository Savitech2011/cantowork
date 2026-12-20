/* ═══════════════════════════════════════════════════════════════════════
   CantoWork — agent collaboration (team room)
   A lead agent spawns a team that debates, splits the work and reports
   live in the chat. Loaded after app.js and uses its helpers (S, icon,
   esc, api, wsSend, renderMarkdown, modal, openMenu, toast…).
   Server: core/agent_collab.py · events arrive as {type:"collab", event}.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";

S.team = {
  on: false,            // composer "team mode" (next message starts a team)
  size: null,           // null = lead decides
  sessions: new Map(),  // session id -> {id, chat_id, goal, status, phase, agents[], messages[]}
};

const TEAM_SIZES = [null, 3, 5, 10, 25, 50, 100];
const PHASES = [
  ["assemble", "Assemble"], ["debate", "Debate"], ["execute", "Work"], ["review", "Review"], ["wrap", "Wrap up"],
];
const FEED_CAP = 400;   // rows rendered per room (older ones behind "show earlier")

ICONS.users = '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>';
ICONS.stop = '<rect x="6" y="6" width="12" height="12" rx="2"/>';
ICONS.tool = '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>';
ICONS.crown = '<path d="m2 4 3 12h14l3-12-6 7-4-7-4 7-6-7zm3 16h14"/>';

/* ── helpers ── */
const sizeLabel = (n) => (n ? `${n} agents` : "Auto size");
function teamFor(chatId) {
  for (const s of S.team.sessions.values()) if (s.chat_id === chatId && s.status === "running") return s;
  return null;
}
function initials(name) {
  const p = String(name || "?").trim().split(/\s+/);
  return (p[0][0] + (p[1] ? p[1][0] : "")).toUpperCase();
}
function agentAvatar(a, size = "") {
  const d = document.createElement("span");
  d.className = "ag-av " + size + (a.lead ? " lead" : "");
  d.style.setProperty("--ag", a.color || "var(--iris)");
  d.innerHTML = a.lead ? icon("crown", "sm") : esc(initials(a.name));
  return d;
}
function agentById(s, id) { return (s.agents || []).find((a) => a.id === id); }
function statusText(st) {
  return ({ idle: "Idle", thinking: "Thinking", working: "Working", waiting: "Waiting",
    reviewing: "Monitoring", done: "Done", error: "Stuck" })[st] || st;
}

/* ═══ COMPOSER: team mode toggle + chip ═══════════════════════════════════ */
function teamMenuItems() {
  return [
    { icon: "users", label: S.team.on ? "Turn off agent collaboration" : "Agent collaboration",
      sub: S.team.on ? "Back to a single agent" : "A lead agent spawns a team for your next message",
      checked: S.team.on, run: () => setTeamMode(!S.team.on) },
  ];
}
function setTeamMode(on) {
  S.team.on = !!on;
  renderTeamChip();
  if (on) {
    toast("Agent collaboration is on — your next message goes to a new team.");
    composers[S.view === "chat" ? 1 : 0]?.focus();
  }
}
function teamChipMenu(anchor) {
  const live = S.view === "chat" ? teamFor(S.chatId) : null;
  if (live) {
    openMenu(anchor, [
      { label: `Team of ${(live.agents || []).length - 1} working`, header: true },
      { icon: "stop", label: "Stop the team", danger: true, run: () => stopTeam(live.id) },
    ], null, "up");
    return;
  }
  openMenu(anchor, [
    { label: "Team size", header: true },
    ...TEAM_SIZES.map((n) => ({ icon: n ? "users" : "sparkle", label: n ? `${n} agents` : "Auto — the lead decides",
      checked: S.team.size === n, run: () => { S.team.size = n; renderTeamChip(); } })),
    { icon: "edit", label: "Custom size…", run: customTeamSize },
    { sep: true },
    { icon: "x", label: "Turn off agent collaboration", run: () => setTeamMode(false) },
  ], null, "up");
}
function customTeamSize() {
  const m = modal(`<span class="eyebrow">Team size</span><h4>How many agents?</h4>
    <input class="text" type="number" min="1" max="100" placeholder="1 – 100">
    <div class="actions"><button class="btn btn-ghost" data-x>Cancel</button><button class="btn btn-primary" data-ok>Set size</button></div>`);
  const inp = m.el.querySelector("input");
  inp.value = S.team.size || "";
  const ok = () => {
    const n = Math.round(Number(inp.value));
    if (!n || n < 1 || n > 100) { toast("Pick a number from 1 to 100.", true); return; }
    S.team.size = n; renderTeamChip(); m.close();
  };
  m.el.querySelector("[data-ok]").onclick = ok;
  inp.onkeydown = (e) => { if (e.key === "Enter") ok(); };
  setTimeout(() => inp.focus(), 30);
}
function renderTeamChip() {
  const live = S.view === "chat" ? teamFor(S.chatId) : null;
  composers.forEach((c, i) => {
    const chip = c.host.querySelector('[data-act="team"]');
    const onChat = i === 1;
    const showLive = onChat && live;
    const showMode = S.team.on && !(onChat && live);
    c.host.classList.toggle("team-mode", !!(showLive || showMode));
    if (chip) {
      chip.classList.toggle("hidden", !(showLive || showMode));
      chip.classList.toggle("live", !!showLive);
      chip.innerHTML = showLive
        ? `<span class="pulse"></span>Team live · ${(live.agents || []).length - 1 || "…"}${icon("chevDown", "sm")}`
        : `${icon("users", "sm")}Team · ${esc(S.team.size || "Auto")}${icon("chevDown", "sm")}`;
    }
    const base = i === 0 ? "Ask CantoWork to do anything…" : "Reply to CantoWork…";
    c.ta.placeholder = showLive ? "Message the team — use @name to talk to one agent"
      : showMode ? "Give the team a goal…" : base;
  });
}

/* sendMessage() hook: returns true when the text was handled here */
async function teamSend(text) {
  const live = S.view === "chat" ? teamFor(S.chatId) : null;
  if (live) {
    wsSend({ type: "collab_user", session_id: live.id, content: text });
    return true;
  }
  if (!S.team.on) return false;
  let id = S.view === "chat" ? S.chatId : null;
  if (id && S.pending.has(id)) { toast("CantoWork is still answering — try again in a moment."); return true; }
  if (!id) {
    try {
      const chat = await api("/api/chats", { method: "POST", body: "{}" });
      id = chat.id;
      S.chat = chat;
      S.chats.unshift({ id, title: "New chat", updated: chat.created, created: chat.created, pinned: false, count: 0, preview: "" });
      location.hash = "#/chat/" + id;
    } catch {
      toast("Couldn't start a new chat — is the core running?", true);
      return true;
    }
  }
  const msg = { role: "user", kind: "text", content: text, ts: Date.now() / 1000, meta: { collab: true } };
  appendLocal(id, msg, false);
  if (S.chat && S.chat.id === id && !S.chat.title) S.chat.title = text.slice(0, 56);
  wsSend({ type: "collab_start", content: text, chat_id: id, size: S.team.size });
  S.team.on = false;
  renderTeamChip();
  setTimeout(refreshChats, 400);
  return true;
}
function stopTeam(id) {
  wsSend({ type: "collab_stop", session_id: id });
}

/* ═══ TEAM ROOM CARD (chat message kind "collab") ════════════════════════ */
function teamCard(m) {
  const sid = m.meta?.session_id;
  const wrap = document.createElement("div");
  wrap.className = "msg team-msg";
  const room = document.createElement("div");
  room.className = "team-room";
  room.dataset.session = sid || "";
  room.innerHTML = `
    <div class="tr-head">
      <span class="tr-icon">${icon("users")}</span>
      <div class="tr-title"><span class="tr-eyebrow">Agent collaboration</span><b></b></div>
      <span class="tr-state"></span>
      <button class="icon-btn tr-stop hidden" title="Stop the team">${icon("stop", "sm")}</button>
    </div>
    <ol class="tr-phases">${PHASES.map(([k, l]) => `<li data-phase="${k}"><i></i>${l}</li>`).join("")}</ol>
    <div class="tr-roster"></div>
    <div class="tr-feed"><div class="tr-loading"><span class="spin"></span>Loading the team room…</div></div>
    <div class="tr-foot"><span class="tr-hint"></span><button class="tr-expand">Expand</button></div>`;
  room.querySelector(".tr-title b").textContent = m.meta?.goal || m.content || "Team task";
  room.querySelector(".tr-stop").onclick = () => stopTeam(sid);
  room.querySelector(".tr-expand").onclick = (e) => {
    room.classList.toggle("expanded");
    e.currentTarget.textContent = room.classList.contains("expanded") ? "Collapse" : "Expand";
  };
  const feed = room.querySelector(".tr-feed");
  feed.addEventListener("scroll", () => { feed._pinned = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 40; });
  feed._pinned = true;
  wrap.appendChild(room);

  const s = sid && S.team.sessions.get(sid);
  if (s) fillRoom(room, s);
  else if (sid) {
    api(`/api/collab/${sid}`).then((data) => {
      if (!S.team.sessions.has(sid)) S.team.sessions.set(sid, data);
      fillRoom(room, S.team.sessions.get(sid));
      renderTeamChip();
    }).catch(() => {
      feed.innerHTML = `<div class="tr-sys">This team's transcript isn't available any more.</div>`;
      room.querySelector(".tr-state").textContent = "Ended";
    });
  }
  return wrap;
}
function roomsFor(sid) { return document.querySelectorAll(`.team-room[data-session="${CSS.escape(sid)}"]`); }

function fillRoom(room, s) {
  room.querySelector(".tr-title b").textContent = s.goal || "Team task";
  renderRoomState(room, s);
  renderRoster(room, s);
  const feed = room.querySelector(".tr-feed");
  feed.innerHTML = "";
  const msgs = s.messages || [];
  const start = Math.max(0, msgs.length - FEED_CAP);
  if (start > 0) {
    const more = document.createElement("button");
    more.className = "tr-more";
    more.textContent = `Show ${start} earlier message${start > 1 ? "s" : ""}`;
    more.onclick = () => {
      more.remove();
      const frag = document.createDocumentFragment();
      msgs.slice(0, start).forEach((x) => frag.appendChild(feedRow(s, x)));
      feed.prepend(frag);
    };
    feed.appendChild(more);
  }
  msgs.slice(start).forEach((x) => feed.appendChild(feedRow(s, x)));
  if (!msgs.length) feed.innerHTML = `<div class="tr-loading"><span class="spin"></span>The lead is assembling the team…</div>`;
  requestAnimationFrame(() => { feed.scrollTop = feed.scrollHeight; });
}
function renderRoomState(room, s) {
  const st = room.querySelector(".tr-state");
  const running = s.status === "running";
  st.className = "tr-state " + s.status;
  st.innerHTML = running ? `<span class="pulse"></span>${esc(PHASES.find((p) => p[0] === s.phase)?.[1] || "Working")}`
    : ({ done: "Finished", stopped: "Stopped", error: "Ran into a problem" })[s.status] || s.status;
  room.querySelector(".tr-stop").classList.toggle("hidden", !running);
  room.classList.toggle("live", running);
  const idx = PHASES.findIndex((p) => p[0] === s.phase);
  room.querySelectorAll(".tr-phases li").forEach((li, i) => {
    li.classList.toggle("done", s.status === "done" || i < idx);
    li.classList.toggle("now", running && i === idx);
  });
  const n = Math.max(0, (s.agents || []).length - 1);
  room.querySelector(".tr-hint").textContent = running
    ? (n ? `${n} agent${n > 1 ? "s" : ""} on it — message the team in the box below, or @name one agent.` : "Assembling the team…")
    : s.status === "done" ? "The lead's final answer is posted below." : "";
}
function renderRoster(room, s) {
  const box = room.querySelector(".tr-roster");
  box.innerHTML = "";
  const agents = s.agents || [];
  const SHOW = 14;
  agents.slice(0, SHOW).forEach((a) => box.appendChild(rosterChip(s, a)));
  if (agents.length > SHOW) {
    const more = document.createElement("button");
    more.className = "ag-chip more";
    more.textContent = `+${agents.length - SHOW} more`;
    more.onclick = () => showAllAgents(s);
    box.appendChild(more);
  }
}
function rosterChip(s, a) {
  const b = document.createElement("button");
  b.className = "ag-chip st-" + a.status;
  b.dataset.agent = a.id;
  b.title = `${a.name} — ${a.role}\n${statusText(a.status)}${a.task ? "\nTask: " + a.task : ""}`;
  b.append(agentAvatar(a));
  b.insertAdjacentHTML("beforeend", `<span class="ag-meta"><b>${esc(a.name)}</b><small>${esc(a.role)}</small></span><i class="ag-dot"></i>`);
  b.onclick = () => agentCard(s, a.id);
  return b;
}
function updateAgent(sid, a) {
  roomsFor(sid).forEach((room) => {
    const old = room.querySelector(`.ag-chip[data-agent="${CSS.escape(a.id)}"]`);
    if (old) old.replaceWith(rosterChip(S.team.sessions.get(sid), a));
  });
}
function agentCard(s, id) {
  const a = agentById(s, id);
  if (!a) return;
  const m = modal(`<div class="ag-card-head"></div>
    <dl class="ag-facts"><dt>Status</dt><dd class="st"></dd><dt>Focus</dt><dd class="fo"></dd><dt>Task</dt><dd class="ta"></dd><dt>Brain</dt><dd class="mo"></dd></dl>
    <div class="actions"><button class="btn btn-ghost" data-x>Close</button>${s.status === "running" && !a.lead ? '<button class="btn btn-primary" data-dm>Message ' + esc(a.name) + "</button>" : ""}</div>`);
  const head = m.el.querySelector(".ag-card-head");
  head.append(agentAvatar(a, "lg"));
  head.insertAdjacentHTML("beforeend", `<div><h4>${esc(a.name)}</h4><span>${esc(a.role)}${a.lead ? " · leads the team" : ""}</span></div>`);
  m.el.querySelector(".st").textContent = statusText(a.status) + (a.summary ? ` — ${a.summary}` : "");
  m.el.querySelector(".fo").textContent = a.focus || "—";
  m.el.querySelector(".ta").textContent = a.task || "—";
  m.el.querySelector(".mo").textContent = a.model || "—";
  const dm = m.el.querySelector("[data-dm]");
  if (dm) dm.onclick = () => {
    m.close();
    const c = composers[1];
    if (!c) return;
    c.ta.value = `@${a.name.split(" ")[0]} `;
    c.fit(); c.focus();
  };
}
function showAllAgents(s) {
  const m = modal(`<span class="eyebrow">The team</span><h4>${(s.agents || []).length} agents</h4><div class="ag-all"></div>
    <div class="actions"><button class="btn btn-ghost" data-x>Close</button></div>`, { wide: true });
  const box = m.el.querySelector(".ag-all");
  (s.agents || []).forEach((a) => {
    const chip = rosterChip(s, a);
    chip.onclick = () => { m.close(); agentCard(s, a.id); };
    box.appendChild(chip);
  });
}

/* one line in the team feed */
function feedRow(s, x) {
  const row = document.createElement("div");
  row.className = `tr-row k-${x.kind}` + (x.lead ? " is-lead" : "");
  if (x.kind === "system") {
    row.className = "tr-sys";
    row.innerHTML = inlineMd(x.text);
    return row;
  }
  if (x.kind === "tool") {
    row.innerHTML = `<span class="tr-tool">${icon("tool", "sm")}<b></b><span></span></span>`;
    row.querySelector("b").textContent = x.name;
    row.querySelector("span span").textContent = x.text;
    row.querySelector("b").style.color = x.color || "";
    return row;
  }
  const a = x.agent_id ? agentById(s, x.agent_id) || { name: x.name, color: x.color, lead: x.lead } : null;
  const av = a ? agentAvatar(a) : (() => { const d = document.createElement("span"); d.className = "ag-av you"; d.textContent = "You"; return d; })();
  const body = document.createElement("div");
  body.className = "tr-body";
  let to = "";
  if (x.to) {
    const t = x.to === "user" ? "You" : x.to === "lead" ? (agentById(s, "lead")?.name || "Lead") : agentById(s, x.to)?.name;
    if (t) to = `<span class="tr-to">→ ${esc(t)}</span>`;
  }
  const badge = ({
    stance: x.stance === "object" ? '<span class="tr-badge bad">Objects</span>' : '<span class="tr-badge ok">Agrees</span>',
    decision: '<span class="tr-badge iris">Decision</span>',
    task: '<span class="tr-badge">Assignment</span>',
    result: '<span class="tr-badge ok">Submitted</span>',
    review: x.verdict === "revise" ? '<span class="tr-badge warn">Needs changes</span>' : '<span class="tr-badge ok">Approved</span>',
  })[x.kind] || "";
  body.innerHTML = `<div class="tr-who"><b></b><small></small>${to}${badge}<time>${timeOf(x.ts)}</time></div><div class="md"></div>`;
  body.querySelector("b").textContent = x.name;
  body.querySelector("small").textContent = x.kind === "user" ? "" : (x.role || "");
  body.querySelector(".md").innerHTML = renderMarkdown(x.text);
  if (x.detail && x.detail !== x.text) {
    const det = document.createElement("details");
    det.className = "tr-detail";
    det.innerHTML = `<summary>View work</summary><div class="md"></div>`;
    det.querySelector(".md").innerHTML = renderMarkdown(x.detail);
    body.appendChild(det);
  }
  row.append(av, body);
  return row;
}

/* ═══ LIVE EVENTS ════════════════════════════════════════════════════════ */
function onCollabEvent(msg) {
  const sid = msg.session_id;
  if (!sid) return;
  let s = S.team.sessions.get(sid);
  if (msg.event === "start") {
    s = { ...msg.session, messages: msg.session.messages || [] };
    S.team.sessions.set(sid, s);
    ensureRoomInChat(s);
    renderTeamChip();
    return;
  }
  if (!s) {
    // joined mid-session (app reload) — fetch the full state once
    api(`/api/collab/${sid}`).then((d) => { S.team.sessions.set(sid, d); roomsFor(sid).forEach((r) => fillRoom(r, d)); renderTeamChip(); }).catch(() => {});
    return;
  }
  switch (msg.event) {
    case "team":
      s.agents = msg.agents || [];
      roomsFor(sid).forEach((r) => { renderRoster(r, s); renderRoomState(r, s); });
      renderTeamChip();
      break;
    case "agent": {
      const i = (s.agents || []).findIndex((a) => a.id === msg.agent.id);
      if (i >= 0) s.agents[i] = msg.agent; else (s.agents = s.agents || []).push(msg.agent);
      updateAgent(sid, msg.agent);
      if (i < 0) roomsFor(sid).forEach((r) => renderRoster(r, s));
      break;
    }
    case "msg":
      (s.messages = s.messages || []).push(msg.msg);
      roomsFor(sid).forEach((room) => {
        const feed = room.querySelector(".tr-feed");
        feed.querySelector(".tr-loading")?.remove();
        feed.appendChild(feedRow(s, msg.msg));
        while (feed.children.length > FEED_CAP + 50) feed.firstElementChild.remove();
        if (feed._pinned) feed.scrollTop = feed.scrollHeight;
      });
      if (msg.chat_id && msg.chat_id === S.chatId && S.view === "chat") scrollThread();
      break;
    case "phase":
      s.phase = msg.phase;
      roomsFor(sid).forEach((r) => renderRoomState(r, s));
      break;
    case "end":
      Object.assign(s, msg.session || {}, { status: msg.status });
      roomsFor(sid).forEach((r) => { renderRoomState(r, s); renderRoster(r, s); });
      renderTeamChip();
      if (msg.status === "done" && !(S.view === "chat" && S.chatId === msg.chat_id)) {
        const title = S.chats.find((c) => c.id === msg.chat_id)?.title || "your chat";
        toast(`The agent team finished in “${title}”`, false, () => go("#/chat/" + msg.chat_id));
      }
      break;
  }
}
/* the server already saved the room into the chat — mirror it locally */
function ensureRoomInChat(s) {
  if (!S.chat || S.chat.id !== s.chat_id) {
    if (s.chat_id) S.unread.add(s.chat_id);
    return;
  }
  if ((S.chat.messages || []).some((m) => m.kind === "collab" && m.meta?.session_id === s.id)) return;
  appendLocal(s.chat_id, { role: "assistant", kind: "collab", content: s.goal, ts: Date.now() / 1000,
    meta: { session_id: s.id, goal: s.goal } }, false);
}

/* ═══ MID-CHAT OFFER POPUP ("switch on agent collaboration?") ════════════ */
function showCollabOffer(msg) {
  closeChoice();
  const total = (msg.timeout || 60) * 1000, start = performance.now();
  const m = modal(`<span class="eyebrow">Agent collaboration</span>
    <h4>This looks like a job for a team</h4>
    <p class="co-reason"></p>
    <blockquote class="co-goal"></blockquote>
    <div class="co-how">
      <span>${icon("users", "sm")}A lead agent spawns ${msg.size ? esc(msg.size) + " agents" : "as many agents as the job needs"}, each with its own brain and every skill</span>
      <span>${icon("chat", "sm")}They debate the approach until they agree, then split the work</span>
      <span>${icon("activity", "sm")}You watch it live here and can message the team any time</span>
    </div>
    <div class="actions"><button class="btn btn-ghost" data-off>Keep it to one agent</button><button class="btn btn-primary" data-on>${icon("users", "sm")}Switch on collaboration</button></div>
    <div class="timer"><i></i></div>`, { sticky: true, mascot: ["echo", "wave"] });
  m.el.querySelector(".co-reason").textContent = msg.reason || "This task has several parts a team could handle in parallel.";
  m.el.querySelector(".co-goal").textContent = msg.goal || msg.content || "";
  const bar = m.el.querySelector(".timer i");
  const answer = (v) => { wsSend({ type: "choice_response", id: msg.id, value: v }); closeChoice(); };
  m.el.querySelector("[data-on]").onclick = () => answer("on");
  m.el.querySelector("[data-off]").onclick = () => answer("off");
  const timer = setInterval(() => {
    const left = Math.max(0, 1 - (performance.now() - start) / total);
    bar.style.width = left * 100 + "%";
    if (left <= 0) closeChoice();
  }, 100);
  choiceState = { m, timer };
}
