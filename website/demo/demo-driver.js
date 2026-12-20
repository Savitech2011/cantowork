/* ═══════════════════════════════════════════════════════════════════════
   CantoWork live demo driver (website only).

   The page around this script is the real CantoWork app front-end, copied
   from ui/web_hud/static by build_demo.py. This file stands in for the
   CantoWork core: it answers the app's /api calls and plays the /ws/chat
   events a real task produces (turn start, activity steps, an approval card,
   streamed text, the reply with a file). The app renders all of it with its
   own code, so what visitors see is the actual interface.

   The parent page controls it with postMessage:
     { type: "cw-demo", play: true|false }   start / pause
     { type: "cw-demo", dark: true|false }   follow the site's theme
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  var qs = new URLSearchParams(location.search);

  /* ── theme + quiet defaults, before the app's own pre-paint script ── */
  try {
    localStorage.setItem("cw:theme", qs.get("theme") === "dark" ? "dark" : "light");
    localStorage.setItem("cw:sbCollapsed", "false");
    localStorage.setItem("cw:closedGroups", "[]");
    localStorage.setItem("cw:filePanelW", "null");
  } catch (e) { /* storage blocked: the app falls back to light */ }

  var NOW = Date.now() / 1000;
  var LOGO = function (slug) { return "../assets/apps/" + slug + ".svg"; };

  /* ═══ fake core: REST ═══════════════════════════════════════════════ */
  var chats = {
    "c-q4": { id: "c-q4", title: "Q4 launch brief", created: NOW - 3 * 3600, updated: NOW - 3 * 3600, pinned: false, count: 6, preview: "Here's the one-page brief with three positioning ideas.", messages: [] },
    "c-sales": { id: "c-sales", title: "Weekly sales report", created: NOW - 26 * 3600, updated: NOW - 26 * 3600, pinned: false, count: 4, preview: "Revenue is up 12% on last week.", messages: [] },
    "c-inv": { id: "c-inv", title: "Invoice reminders", created: NOW - 3 * 86400, updated: NOW - 3 * 86400, pinned: false, count: 2, preview: "Three reminders are scheduled for Friday.", messages: [] },
  };
  var nextChatId = "demo-a";

  var PREVIEWS = {
    "f-bakery": { type: "sheets", sheets: [{ name: "Leads", rows: [
      ["Bakery", "Rating", "Area", "Email", "Status"],
      ["Crumb & Co.", "4.9", "Kollupitiya", "hello@crumbandco.lk", "Sent"],
      ["Rise Bakehouse", "4.8", "Bambalapitiya", "orders@risebake.lk", "Sent"],
      ["Golden Loaf", "4.8", "Havelock Town", "hi@goldenloaf.lk", "Sent"],
      ["Flour Room", "4.7", "Wellawatte", "team@flourroom.lk", "Sent"],
      ["Little Oven", "4.7", "Kollupitiya", "hello@littleoven.lk", "Sent"],
      ["Daily Knead", "4.7", "Borella", "bake@dailyknead.lk", "Sent"],
      ["Sourdough Lab", "4.6", "Nugegoda", "lab@sourdough.lk", "Sent"],
      ["Butter & Bloom", "4.6", "Rajagiriya", "hello@butterbloom.lk", "Sent"],
      ["The Bread Hub", "4.6", "Dehiwala", "info@breadhub.lk", "Sent"],
      ["Oven Street", "4.6", "Kotte", "hi@ovenstreet.lk", "Sent"],
    ] }] },
    "f-brief": { type: "html", html:
      "<h1>Project tools for a 5-person team</h1><p><b>Recommendation:</b> start with <b>ClickUp</b> if you want one place for tasks, docs and time tracking; pick <b>Notion</b> if your team mostly writes and plans.</p>" +
      "<h2>At a glance</h2><table><thead><tr><th></th><th>Notion</th><th>ClickUp</th><th>Asana</th></tr></thead><tbody>" +
      "<tr><td>Best for</td><td>Docs and wikis</td><td>All-in-one work</td><td>Structured projects</td></tr>" +
      "<tr><td>Learning curve</td><td>Gentle</td><td>Steeper</td><td>Gentle</td></tr>" +
      "<tr><td>Free plan</td><td>Yes</td><td>Yes</td><td>Yes</td></tr></tbody></table>" +
      "<h2>Next steps</h2><ul><li>Run a two-week trial with your next launch</li><li>Move recurring checklists in first</li><li>Review what stuck at the end of the trial</li></ul>" },
  };

  function listChats() {
    return Object.values(chats).sort(function (a, b) { return b.updated - a.updated; }).map(function (c) {
      return { id: c.id, title: c.title, created: c.created, updated: c.updated, pinned: false, count: c.count, preview: c.preview };
    });
  }

  function route(method, path, body) {
    var m;
    if (path === "/api/app/info") return { user: "alex", version: "1.5.0", account: { name: "Alex" } };
    if (path === "/api/providers") return { providers: [{ id: "google", has_key: true, is_default: true }] };
    if (path === "/api/models") return { chat: ["claude-sonnet-5-5"], active: "claude-sonnet-5-5",
      chatMetadata: { "claude-sonnet-5-5": { label: "Claude Sonnet 5.5", short: "Claude Sonnet 5.5", provider: "Anthropic" } } };
    if (path === "/api/voice/status") return { enabled: true, muted: true };
    if (path === "/api/permissions") return { full_access: false };
    if (path === "/api/plugins") return { plugins: [], connected: {} };
    if (path === "/api/chats" && method === "POST") {
      var id = nextChatId;
      chats[id] = { id: id, title: "", created: Date.now() / 1000, updated: Date.now() / 1000, pinned: false, count: 0, preview: "", messages: [] };
      return chats[id];
    }
    if (path === "/api/chats") return { chats: listChats() };
    if ((m = path.match(/^\/api\/chats\/([^/]+)\/messages$/))) return { ok: true };
    if ((m = path.match(/^\/api\/chats\/([^/]+)$/))) {
      var c = chats[m[1]];
      if (!c) return null;
      return { id: c.id, title: c.title, created: c.created, messages: c.messages.slice() };
    }
    if ((m = path.match(/^\/api\/outputs\/([^/]+)\/preview$/))) return PREVIEWS[m[1]] || { type: "none" };
    return {};
  }

  var realFetch = window.fetch ? window.fetch.bind(window) : null;
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || "";
    var i = url.indexOf("/api/");
    if (i < 0) return realFetch ? realFetch(input, init) : Promise.reject(new Error("offline"));
    var u = new URL(url.slice(i), "http://demo");
    var method = ((init && init.method) || "GET").toUpperCase();
    var data = route(method, u.pathname, init && init.body);
    var status = data === null ? 404 : 200;
    return new Promise(function (res) {
      setTimeout(function () {
        res(new Response(JSON.stringify(data || {}), { status: status, headers: { "Content-Type": "application/json" } }));
      }, 60 + Math.random() * 90);
    });
  };

  /* ═══ fake core: the live socket ════════════════════════════════════ */
  var socket = null;
  function FakeSocket() {
    var self = this;
    this.readyState = 0;
    socket = this;
    setTimeout(function () { self.readyState = 1; self.onopen && self.onopen({}); }, 120);
  }
  FakeSocket.CONNECTING = 0; FakeSocket.OPEN = 1; FakeSocket.CLOSING = 2; FakeSocket.CLOSED = 3;
  FakeSocket.prototype.close = function () {};
  FakeSocket.prototype.send = function (raw) {
    var msg; try { msg = JSON.parse(raw); } catch (e) { return; }
    if (msg.type === "sync") emit({ type: "turns", turns: [] });
    else if (msg.type === "user") onUser(msg);
    else if (msg.type === "step_response") onStepResponse(msg);
  };
  window.WebSocket = FakeSocket;

  function emit(obj) {
    if (!socket || !socket.onmessage) return;
    socket.onmessage({ data: JSON.stringify(obj) });
  }

  /* ═══ play / pause from the parent page ═════════════════════════════ */
  var playing = qs.get("autoplay") === "1";
  var waiters = [];
  addEventListener("message", function (e) {
    var d = e.data || {};
    if (d.type !== "cw-demo") return;
    if (typeof d.dark === "boolean") {
      try { localStorage.setItem("cw:theme", d.dark ? "dark" : "light"); } catch (x) { /* ignore */ }
      document.documentElement.setAttribute("data-theme", d.dark ? "dark" : "light");
    }
    if (typeof d.play === "boolean") {
      playing = d.play;
      if (playing) { var w = waiters; waiters = []; w.forEach(function (f) { f(); }); }
    }
  });
  function gate() { return playing ? Promise.resolve() : new Promise(function (r) { waiters.push(r); }); }
  // a sleep that stops counting while the demo is paused (scrolled away)
  async function wait(ms) {
    var left = ms;
    while (left > 0) {
      await gate();
      var step = Math.min(left, 100);
      await new Promise(function (r) { setTimeout(r, step); });
      left -= step;
    }
  }

  /* ═══ ghost cursor ══════════════════════════════════════════════════ */
  var cursor = null;
  function ensureCursor() {
    if (cursor) return cursor;
    cursor = document.createElement("div");
    cursor.setAttribute("aria-hidden", "true");
    cursor.style.cssText = "position:fixed;left:0;top:0;z-index:99999;pointer-events:none;width:22px;height:22px;" +
      "transform:translate(-40px,-40px);transition:transform .9s cubic-bezier(.45,.05,.2,1),opacity .3s;opacity:0;filter:drop-shadow(0 3px 6px rgba(0,0,0,.28))";
    cursor.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M4 2.5 17.5 10l-6 1.6L8.6 18z" fill="#16161b" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/></svg>' +
      '<span style="position:absolute;left:-9px;top:-9px;width:22px;height:22px;border-radius:50%;background:rgba(107,92,255,.35);transform:scale(0);transition:transform .35s,opacity .35s;opacity:0"></span>';
    document.body.appendChild(cursor);
    return cursor;
  }
  async function pointAt(el) {
    var c = ensureCursor();
    var r = el.getBoundingClientRect();
    c.style.opacity = "1";
    c.style.transform = "translate(" + (r.left + r.width * 0.55) + "px," + (r.top + r.height * 0.55) + "px)";
    await wait(950);
  }
  async function clickEl(el) {
    await pointAt(el);
    var ring = cursor.querySelector("span");
    ring.style.transform = "scale(1.6)"; ring.style.opacity = "1";
    setTimeout(function () { ring.style.transform = "scale(0)"; ring.style.opacity = "0"; }, 260);
    await wait(180);
    el.click();
  }
  function hideCursor() { if (cursor) cursor.style.opacity = "0"; }

  /* ═══ scripted tasks ════════════════════════════════════════════════ */
  var SCENES = [
    {
      chat: "demo-a",
      title: "Bakery outreach",
      prompt: "Find 10 well-reviewed bakeries near me, save them to a spreadsheet and email each one a short intro.",
      steps: [
        { id: "a1", icon: "globe", run: "Searching the web", done: "Searched the web", detail: "best rated bakeries near Colombo 3", ms: 2200,
          sources: [{ url: "https://www.tripadvisor.com", title: "Tripadvisor", domain: "tripadvisor.com" }, { url: "https://maps.google.com", title: "Google Maps", domain: "maps.google.com" }, { url: "https://www.yelp.com", title: "Yelp", domain: "yelp.com" }] },
        { id: "a2", icon: "cursor", run: "Reading 23 bakery pages", done: "Read 23 bakery pages", detail: "Ratings, opening hours and contact details", ms: 2600 },
        { id: "a3", icon: "file", run: "Creating Bakery leads.xlsx", done: "Created Bakery leads.xlsx", detail: "10 rows · name, rating, area, email", ms: 1800 },
        { id: "a4", app: { name: "Gmail", logo: LOGO("gmail") }, run: "Drafting 10 intro emails", done: "Drafted 10 intro emails", detail: "Subject: Wholesale bread for your café?", ms: 2000 },
        { id: "a5", approval: true, app: { name: "Gmail", logo: LOGO("gmail") }, label: "Send 10 emails from Gmail",
          reason: "CantoWork wants to send the 10 intro emails it drafted from your Gmail account.",
          detail: "To hello@crumbandco.lk and 9 more · Subject: Wholesale bread for your café?" },
        { id: "a6", app: { name: "Gmail", logo: LOGO("gmail") }, run: "Sending 10 emails", done: "Sent 10 emails", detail: "All 10 delivered", ms: 1700 },
      ],
      reply: "Done — I found **10 bakeries** rated 4.6 or higher within 3 km, saved them to a spreadsheet and emailed each one a short intro from your Gmail.\n\n" +
        "| Bakery | Rating | Area |\n|---|---|---|\n| Crumb & Co. | 4.9 | Kollupitiya |\n| Rise Bakehouse | 4.8 | Bambalapitiya |\n| Golden Loaf | 4.8 | Havelock Town |\n| Flour Room | 4.7 | Wellawatte |\n\n" +
        "The full list with emails is in **Bakery leads.xlsx**. I'll tell you as soon as anyone replies.",
      files: [{ id: "f-bakery", name: "Bakery leads.xlsx", ext: "xlsx", kind: "sheet", size: 18944 }],
      duration: 134,
      preview: "Found 10 bakeries and emailed each one.",
    },
    {
      chat: "demo-b",
      title: "Project tools brief",
      prompt: "Compare Notion, ClickUp and Asana for a 5-person team and write me a one-page brief.",
      steps: [
        { id: "b1", icon: "globe", run: "Searching the web", done: "Searched the web", detail: "Notion vs ClickUp vs Asana for small teams", ms: 2200,
          sources: [{ url: "https://www.notion.so", title: "Notion", domain: "notion.so" }, { url: "https://clickup.com", title: "ClickUp", domain: "clickup.com" }, { url: "https://asana.com", title: "Asana", domain: "asana.com" }] },
        { id: "b2", icon: "cursor", run: "Reading 9 product and review pages", done: "Read 9 product and review pages", detail: "Features, plans and what small teams say", ms: 2600 },
        { id: "b3", icon: "bulb", run: "Comparing them for a 5-person team", done: "Compared them for a 5-person team", detail: "Docs, tasks, learning curve, free plans", ms: 1800 },
        { id: "b4", icon: "file", run: "Writing Project tools brief.docx", done: "Wrote Project tools brief.docx", detail: "One page · recommendation and next steps", ms: 2000 },
      ],
      reply: "Here's your brief. Short version: **ClickUp** if you want tasks, docs and time tracking in one place; **Notion** if your team mostly writes and plans.\n\n" +
        "| | Notion | ClickUp | Asana |\n|---|---|---|---|\n| Best for | Docs and wikis | All-in-one work | Structured projects |\n| Learning curve | Gentle | Steeper | Gentle |\n\n" +
        "I'd run a two-week trial with your next launch before deciding.",
      files: [{ id: "f-brief", name: "Project tools brief.docx", ext: "docx", kind: "doc", size: 24576 }],
      duration: 96,
      preview: "ClickUp for all-in-one work, Notion for docs.",
    },
  ];

  var turn = null;          // the running scripted turn
  var approvalWaiter = null;

  function stepObj(s, status) {
    if (s.approval) {
      return { id: s.id, kind: "approval", status: status === "running" ? "waiting" : "done", outcome: status === "running" ? undefined : "allowed",
        label: s.label, reason: s.reason, detail: s.detail, app: s.app };
    }
    var o = { id: s.id, kind: "tool", status: status, label: status === "running" ? s.run : s.done, detail: s.detail };
    if (s.icon) o.icon = s.icon;
    if (s.app) o.app = s.app;
    if (s.sources && status === "done") o.sources = s.sources;
    return o;
  }

  async function onUser(msg) {
    var scene = SCENES.filter(function (s) { return s.chat === msg.chat_id; })[0];
    if (!scene) return;
    var chatId = msg.chat_id, turnId = "t-" + Date.now();
    var c = chats[chatId];
    c.title = scene.title; c.count = 1; c.updated = Date.now() / 1000; c.preview = msg.content;
    c.messages = [{ role: "user", kind: "text", content: msg.content, ts: Date.now() / 1000 }];
    turn = { chatId: chatId, id: turnId, steps: [] };
    var base = { chat_id: chatId, turn_id: turnId };
    emit({ type: "turn", op: "start", chat_id: chatId, turn: { id: turnId, started: Date.now() / 1000, steps: [], draft: "" } });
    await wait(1300);   // "Thinking"
    var done = [];
    for (var i = 0; i < scene.steps.length; i++) {
      var s = scene.steps[i];
      emit(Object.assign({ type: "activity", step: stepObj(s, "running") }, base));
      if (s.approval) {
        await new Promise(function (r) { approvalWaiter = r; });
        approvalWaiter = null;
        emit(Object.assign({ type: "activity", step: stepObj(s, "done") }, base));
      } else {
        await wait(s.ms);
        emit(Object.assign({ type: "activity", step: stepObj(s, "done") }, base));
      }
      done.push(stepObj(s, "done"));
      await wait(350);
    }
    // stream the answer the way the core does
    var words = scene.reply.split(/(\s+)/);
    var chunk = "";
    for (var w = 0; w < words.length; w++) {
      chunk += words[w];
      if (chunk.length > 14 || w === words.length - 1) {
        emit(Object.assign({ type: "draft", delta: chunk }, base));
        chunk = "";
        await wait(45);
      }
    }
    await wait(400);
    var activity = { steps: done, duration: scene.duration };
    c.messages.push({ role: "assistant", kind: "text", content: scene.reply, ts: Date.now() / 1000, meta: { activity: activity, files: scene.files } });
    c.count = 2; c.preview = scene.preview; c.updated = Date.now() / 1000;
    emit({ type: "reply", chat_id: chatId, turn_id: turnId, content: scene.reply, activity: activity, files: scene.files });
    emit({ type: "turn", op: "end", chat_id: chatId, id: turnId });
    turn = null;
  }

  function onStepResponse(msg) {
    if (approvalWaiter) approvalWaiter();
  }

  /* ═══ the loop: type a task, watch it run, approve, read the result ══ */
  function q(sel) { return document.querySelector(sel); }
  async function until(fn, ms) {
    var t = 0;
    while (!fn()) { await new Promise(function (r) { setTimeout(r, 60); }); t += 60; if (ms && t > ms) return false; }
    return true;
  }

  async function typeInto(ta, text) {
    ta.focus();
    for (var i = 0; i < text.length; i++) {
      await gate();
      ta.value += text[i];
      ta.dispatchEvent(new Event("input", { bubbles: true }));
      await new Promise(function (r) { setTimeout(r, 22 + Math.random() * 38); });
    }
  }

  async function runScene(scene) {
    nextChatId = scene.chat;
    if (location.hash && location.hash !== "#/" && location.hash !== "#/home") location.hash = "#/home";
    await until(function () { return q("#view-home.on #home-composer textarea"); }, 8000);
    await wait(1400);
    var ta = q("#home-composer textarea");
    await pointAt(ta);
    await typeInto(ta, scene.prompt);
    await wait(500);
    await clickEl(q('#home-composer [data-act="send"]'));
    hideCursor();
    // approval card, if this task has one
    if (scene.steps.some(function (s) { return s.approval; })) {
      await until(function () { return q('.req-card:not(.resolved) [data-act="allow"]'); });
      await wait(1700);
      await clickEl(q('.req-card:not(.resolved) [data-act="allow"]'));
      hideCursor();
    }
    await until(function () { return !turn; });
    await wait(9000);   // let people read the answer and the file preview
    if (window.FilePanel) window.FilePanel.close();
  }

  async function loop() {
    // S is app.js's top-level state (a global lexical binding, not on window)
    await until(function () { return typeof S !== "undefined" && S.online && document.querySelector("#home-composer textarea"); });
    for (var n = 0; ; n++) {
      await gate();
      await runScene(SCENES[n % SCENES.length]);
    }
  }
  addEventListener("DOMContentLoaded", function () {
    document.documentElement.classList.add("cw-demo");
    var st = document.createElement("style");
    // the demo is watched, not used: no focus rings or text selection
    st.textContent = ".cw-demo textarea:focus{outline:none}.cw-demo body{user-select:none}";
    document.head.appendChild(st);
    loop();
  });
})();
