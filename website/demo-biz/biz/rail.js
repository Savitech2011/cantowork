/* ═══════════════════════════════════════════════════════════════════════
   Business Builder — the rail next to Canto's screen
     who + shift controls · suggested tasks (Explore this / Not now) ·
     Activity · Made · Shifts · Helpers
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const { $, h, esc, icon, tile, ago, clock, dayLabel, APPS } = Biz;
  const A = BizApps;
  let tab = "activity";
  let adding = false;

  const STATUS = {
    idle: ["Ready when you are", "muted"], working: ["Working", "live"], waiting: ["Waiting for you", "wait"],
    paused: ["Paused", "muted"], stopped: ["Stopped", "muted"], resting: ["Checking back later", "muted"],
  };

  function render() {
    const S = Biz.state;
    const rail = $("rail");
    if (!S || !S.business) { rail.innerHTML = ""; return; }
    const sh = S.business.shift || { status: "idle" };
    const [stText, stKind] = STATUS[sh.status] || STATUS.idle;
    const pol = S.business.policy || {};
    const scroll = rail.querySelector(".r-body") ? rail.querySelector(".r-body").scrollTop : 0;
    rail.innerHTML = "";
    const head = h(`<div class="r-head">
      <div class="r-who"><span class="av" data-canto="${sh.status === "working" ? "work" : sh.status === "waiting" ? "think" : "idle"}"></span>
        <div class="meta"><small>${stKind === "live" ? '<span class="dot-live"></span>' : stKind === "wait" ? icon("clock", "sm") : ""}${esc(stText)}${sh.started && sh.status === "working" ? ` · since ${clock(sh.started)}` : ""}</small>
        <h4>${esc(sh.current || sh.goal || (S.business.stage === "onboarding" ? "Getting to know your business" : "Pick what Canto works on next"))}</h4></div></div>
      <div class="r-ctl"></div>
      <div class="r-mode"><span>${icon("shield", "sm")} ${pol.mode === "on_his_own" ? "Works on its own — tells you after" : "Asks before anything goes out"}</span><button class="btn sm btn-ghost" data-mode>Change</button></div>
    </div>`);
    const ctl = head.querySelector(".r-ctl");
    if (sh.status === "working" || sh.status === "waiting" || sh.status === "resting") {
      ctl.appendChild(btn("pause", "Pause", () => A.action("/shift/pause")));
      ctl.appendChild(btn("stop", "Stop", () => A.action("/shift/stop"), "btn-ghost"));
    } else {
      ctl.appendChild(btn("play", sh.status === "paused" ? "Resume" : "Start working", () => A.action("/shift/start"), "btn-primary", "shift.start"));
    }
    head.querySelector("[data-mode]").onclick = () => Biz.ws.WM.open("settings", { by: "owner", view: "approvals" });
    rail.appendChild(head);
    rail.appendChild(suggestions(S, sh));
    rail.appendChild(tabs(S));
    const body = h(`<div class="r-body"></div>`);
    rail.appendChild(body);
    drawTab(body, S);
    body.scrollTop = tab === "activity" ? 0 : scroll;
    Biz.hydrate(rail);
    Biz.paintAvatars(rail);
  }

  function btn(ic, label, run, cls = "", act = "") {
    const b = h(`<button class="btn ${cls}" ${act ? `data-act="${act}"` : ""}>${icon(ic, "sm")}${esc(label)}</button>`);
    b.onclick = run;
    return b;
  }

  /* ── suggested tasks ── */
  function suggestions(S, sh) {
    const list = (S.suggestions || []).slice().sort((a, b) => (b.state === "shown") - (a.state === "shown") || b.rank - a.rank);
    const sec = h(`<div class="r-sec"><div class="r-sec-head">Suggested tasks<span class="flex"></span>
      <button class="ib" title="Show other ideas" data-shuffle>${icon("shuffle", "sm")}</button>
      <button class="ib" title="Ask Canto to do something" data-add>${icon("plus", "sm")}</button></div></div>`);
    const rows = list.slice(0, 4);
    const box = h(`<div class="sugg-list"></div>`);
    if (!rows.length) {
      if (sh.status === "working" || S.business.stage === "onboarding") {
        for (let i = 0; i < 2; i++) box.appendChild(h(`<div class="sugg-skel"><div class="skel" style="width:34px;height:34px;border-radius:10px;flex:none"></div><div style="flex:1;display:flex;flex-direction:column;gap:8px"><div class="skel" style="height:11px;width:${70 - i * 12}%"></div><div class="skel" style="height:9px;width:${88 - i * 10}%"></div></div></div>`));
      } else box.appendChild(h(`<p class="muted" style="font-size:13.5px;padding:2px 0 8px;line-height:1.5">No suggestions right now. Press Start working and Canto will find the next useful thing.</p>`));
    }
    rows.forEach((s, i) => {
      const r = h(`<div class="sugg-row in" style="animation-delay:${i * 60}ms">${tile(s.app && APPS[s.app] ? s.app : "research", "sm")}
        <div class="t" title="${esc(s.why || "")}">${esc(s.title)}${s.why ? `<small>${esc(s.why)}</small>` : ""}</div>
        <div class="acts"><button class="ib" title="Not now — show something else" data-no>${icon("shuffle", "sm")}</button>
        <button class="ib go" title="Explore this" data-yes ${i === 0 ? 'data-act="suggest.explore"' : ""}>${icon("plus", "sm")}</button></div></div>`);
      r.querySelector("[data-yes]").onclick = () => decide(s, "explore");
      r.querySelector(".t").onclick = () => decide(s, "explore");
      r.querySelector("[data-no]").onclick = (e) => Biz.menu(e.currentTarget, [
        { label: "Not now", sub: "Show me something else", run: () => decide(s, "dismiss", "not_now") },
        { label: "Not useful", sub: "Canto won't suggest this again", run: () => decide(s, "dismiss", "not_useful") },
        { label: "Already done", run: () => decide(s, "dismiss", "done") },
      ], { alignRight: true });
      box.appendChild(r);
    });
    sec.appendChild(box);
    if (adding) {
      const f = h(`<form class="add-task"><input class="field" placeholder="What should Canto do?" maxlength="300"><button class="btn sm btn-primary">Add</button></form>`);
      f.onsubmit = async (e) => { e.preventDefault(); const v = f.querySelector("input").value.trim(); if (!v) return; adding = false; await A.action("/tasks", { title: v }); render(); };
      sec.appendChild(f);
      setTimeout(() => f.querySelector("input").focus(), 0);
    }
    sec.querySelector("[data-add]").onclick = () => { adding = !adding; render(); };
    sec.querySelector("[data-shuffle]").onclick = () => A.action("/suggestions/shuffle");
    return sec;
  }
  async function decide(s, verdict, reason = "") {
    await A.action(`/suggestions/${s.id}/${verdict}`, { reason });
  }

  /* ── tabs ── */
  function tabs(S) {
    const nWork = (S.workers || []).filter((w) => w.status === "working").length;
    const el = h(`<div class="r-tabs" role="tablist">${[["activity", "Activity"], ["made", "Made"], ["shifts", "Shifts"], ["workers", "Helpers"]]
      .map(([k, n]) => `<button class="${k === tab ? "on" : ""}" data-tab="${k}" role="tab">${n}${k === "workers" && nWork ? `<i>${nWork}</i>` : ""}</button>`).join("")}</div>`);
    el.querySelectorAll("button").forEach((b) => (b.onclick = () => { tab = b.dataset.tab; render(); }));
    return el;
  }
  function drawTab(body, S) {
    if (tab === "activity") return activity(body, S);
    if (tab === "made") return made(body, S);
    if (tab === "shifts") return shifts(body, S);
    return workers(body, S);
  }

  function activity(body, S) {
    const evs = (S.events || []).filter((e) => e.label && e.app !== "system" || e.app === "chat");
    // show finished steps plus anything still running; newest first
    const started = new Map();
    const rows = [];
    for (const e of evs) {
      const key = `${e.actor}|${e.target}|${e.task || ""}`;
      if (e.phase === "start") { started.set(key, e); rows.push(e); continue; }
      if (e.phase === "progress") continue;
      if (started.has(key)) { const s = started.get(key); rows.splice(rows.indexOf(s), 1); started.delete(key); }
      rows.push(e);
    }
    if (!rows.length) { body.innerHTML = `<div class="empty" style="height:auto;padding-top:40px"><p>Everything Canto does shows up here as it happens.</p></div>`; return; }
    let day = "";
    for (const e of rows.slice(-120).reverse()) {
      const d = dayLabel(e.ts);
      if (d !== day) { day = d; body.appendChild(h(`<div class="day-sep">${esc(d)}</div>`)); }
      const live = e.phase === "start";
      const say = e.app === "chat";
      const actor = e.actor && e.actor.startsWith("worker:") ? ((S.workers || []).find((w) => w.id === e.actor.slice(7)) || {}).name : "";
      const ico = live ? '<span class="spin"></span>' : say ? icon("chat", "sm") : APPS[e.app] ? tile(e.app, "xs") : icon("check", "sm");
      body.appendChild(h(`<div class="act ${live ? "live" : ""} ${say ? "say" : ""}"><span class="a-ico">${ico}</span>
        <div class="a-txt">${esc(e.label)}${actor ? `<small>${esc(actor)}</small>` : e.payload && e.payload.detail ? `<small>${esc(e.payload.detail)}</small>` : ""}</div>
        <span class="a-time">${clock(e.ts)}</span></div>`));
    }
  }

  function made(body, S) {
    const as = S.assets || [];
    if (!as.length) { body.innerHTML = `<div class="empty" style="height:auto;padding-top:40px"><p>Things Canto makes — pages, pictures, research, posts — collect here.</p></div>`; return; }
    for (const a of as.slice(0, 60)) {
      const m = a.meta || {};
      const bg = (m.thumb || (a.kind === "image" && m.url)) ? `style="background-image:url('${esc(m.thumb || m.url)}')"` : "";
      const r = h(`<div class="made"><span class="thumb" ${bg}>${bg ? "" : icon(A.KIND_ICON[a.kind] || "file", "sm")}</span><div class="m-t">${esc(a.title)}<small>${esc(a.kind)} · ${ago(a.created)}</small></div></div>`);
      r.onclick = () => Biz.ws.WM.open({ image: "image", video: "videos", site: "build", post: "social", ad: "ads" }[a.kind] || (["doc", "sheet", "deck", "report"].includes(a.kind) ? "docs" : "library"), { by: "owner" });
      body.appendChild(r);
    }
  }

  function shifts(body, S) {
    const list = S.shifts || [];
    if (!list.length) { body.innerHTML = `<div class="empty" style="height:auto;padding-top:40px"><p>After each shift Canto writes a short summary of what it did and what's next.</p></div>`; return; }
    for (const s of list) {
      body.appendChild(h(`<div class="shift"><header><span>${esc(dayLabel(s.started))}, ${clock(s.started)}${s.ended ? ` – ${clock(s.ended)}` : ""}</span>${s.ended ? "" : '<span class="chip mint">Now</span>'}</header>
        <div class="muted">${esc(s.summary || "")}</div>${s.done && s.done.length ? `<ul>${s.done.map((d) => `<li>${esc(d)}</li>`).join("")}</ul>` : ""}
        ${s.next ? `<div style="margin-top:8px"><b>Next:</b> ${esc(s.next)}</div>` : ""}</div>`));
    }
  }

  function workers(body, S) {
    const list = S.workers || [];
    body.appendChild(h(`<p class="muted" style="font-size:12.5px;padding:4px 6px 10px;line-height:1.5">For big jobs Canto brings in short-term helpers that work in parallel. Helpers draft; only Canto (with your OK) sends or posts.</p>`));
    if (!list.length) { body.appendChild(h(`<div class="empty" style="height:auto;padding-top:20px"><p>No helpers yet.</p></div>`)); return; }
    for (const w of list) {
      const el = h(`<div class="worker ${w.status !== "working" ? "done" : ""}"><span class="w-av" style="--wc:${w.color || Biz.colorFor(w.id)}">${esc((w.name || "?")[0])}</span>
        <div class="w-t"><b>${esc(w.name)}</b> <span class="muted">· ${esc(w.role || "")}</span><small>${w.status === "working" ? `<span class="spin" style="width:10px;height:10px;display:inline-block;vertical-align:-1px;margin-right:5px"></span>${esc(w.progress || "Working…")}` : esc(w.result || (w.status === "done" ? "Finished" : w.status))}</small></div>
        ${w.status === "working" ? `<button class="ib" title="Stop this helper">${icon("x", "sm")}</button>` : ""}</div>`);
      const x = el.querySelector(".ib"); if (x) x.onclick = () => A.action(`/workers/${w.id}/stop`);
      body.appendChild(el);
    }
  }

  let t = null;
  function soon() { clearTimeout(t); t = setTimeout(render, 60); }
  Biz.on("state", render);
  Biz.on("patch", soon);
  Biz.on("event", soon);
  Biz.rail = { render };
})();
