/* Schedule — one calendar for everything time-bound: things Canto will do at a
   set time, reminders for the owner, scheduled posts and emails, follow-ups.
   Week / Month / Agenda views, work hours shaded, add / move / delete, and a
   calendar file for Google Calendar, Outlook or Apple Calendar. */
(function () {
  const { h, esc, icon, api, toast } = Biz;
  const A = BizApps;
  const KC = { task: "#0e8f7a", reminder: "#f2711c", check: "#f59e0b", post: "#e23d68", email: "#3a74ff", followup: "#0284c7" };
  const KN = { task: "Canto does this", reminder: "Reminder", check: "Check-in", post: "Post", email: "Email", followup: "Follow-up" };
  const req = (path, opts) => api(`/api/biz/${Biz.bizId}${path}`, { timeout: 30000, ...opts });
  const hm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const dayKey = (d) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;

  /* everything that has a time, as one list */
  function events(S) {
    const out = [];
    for (const it of S.schedule || []) {
      if (it.status === "skipped") continue;
      out.push({ id: it.id, src: "item", kind: it.kind === "followup" ? "followup" : it.kind, at: it.at, title: it.title, detail: it.detail || "", done: it.status === "done", note: it.note, by: it.by, ref: it.ref });
    }
    for (const p of S.posts || []) {
      const at = p.status === "posted" ? p.posted_at : p.status === "scheduled" ? p.post_at : null;
      if (at) out.push({ id: p.id, src: "post", kind: "post", at, title: `${(A.NET[p.network] || {}).n || p.network} post`, detail: p.caption || "", done: p.status === "posted", net: p.network });
    }
    for (const m of S.mail || []) if (m.folder === "scheduled" && m.send_at) out.push({ id: m.id, src: "mail", kind: "email", at: m.send_at, title: `Email to ${m.to_name || m.to}`, detail: m.subject || "" });
    return out.sort((a, b) => a.at - b.at);
  }

  A.register("schedule", {
    title(S, w) { return `Schedule <span class="sub">· ${{ week: "Week", month: "Month", agenda: "Agenda" }[w.data.view || "week"]}</span>`; },
    render(w, S) {
      const view = w.data.view || "week";
      const wh = ((S.business || {}).settings || {}).work_hours || {};
      const evs = events(S);
      w.body.innerHTML = "";
      const el = h(`<div class="ap-col sc-wrap">
        <div class="ap-bar">
          <div class="seg">${[["week", "Week"], ["month", "Month"], ["agenda", "Agenda"]].map(([k, n]) => `<button class="${view === k ? "on" : ""}" data-v="${k}">${n}</button>`).join("")}</div>
          ${view !== "agenda" ? `<button class="ib" data-nav="-1" title="Back">${icon("chevRight", "sm")}</button><button class="btn sm btn-ghost" data-nav="0">Today</button><button class="ib" data-nav="1" title="Next">${icon("chevRight", "sm")}</button>` : ""}
          <b class="sc-range"></b>
          <span class="flex"></span>
          <span class="chip ${wh.on ? "iris" : ""}" title="Canto starts new work only inside work hours">${icon("clock", "sm")}${wh.on ? `Works ${esc(wh.start || "09:00")}–${esc(wh.end || "18:00")}` : "Works any time"}</span>
          <button class="btn sm btn-ghost" data-hours>Work hours</button>
          <button class="btn sm btn-ghost" data-ics title="Add these to Google Calendar, Outlook or Apple Calendar">${icon("download", "sm")}Calendar file</button>
          <button class="btn sm btn-primary" data-add>${icon("plus", "sm")}Add</button>
        </div>
        <div class="sc-legend">${["task", "reminder", "post", "email", "followup"].map((k) => `<span><i style="background:${KC[k]}"></i>${KN[k]}</span>`).join("")}</div>
        <div class="ap-scroll sc-body"></div></div>`);
      el.querySelectorAll("[data-v]").forEach((b) => (b.onclick = () => { w.data.view = b.dataset.v; w.data.off = 0; Biz.ws.WM.render(w); }));
      el.querySelectorAll("[data-nav]").forEach((b) => (b.onclick = () => { w.data.off = b.dataset.nav === "0" ? 0 : (w.data.off || 0) + Number(b.dataset.nav); Biz.ws.WM.render(w); }));
      el.querySelector("[data-hours]").onclick = () => { const s = Biz.ws.WM.open("settings", { by: "owner" }); if (s) { s.data.tab = "hours"; Biz.ws.WM.render(s); } };
      el.querySelector("[data-ics]").onclick = () => { const a = document.createElement("a"); a.href = `${Biz.API || ""}/api/biz/${Biz.bizId}/schedule.ics`; a.click(); toast("Open the file to add everything to your calendar"); };
      el.querySelector("[data-add]").onclick = (e) => { e.stopPropagation(); editBox(e.currentTarget, null); };
      const body = el.querySelector(".sc-body"), range = el.querySelector(".sc-range");
      if (view === "week") week(w, body, range, evs, wh);
      else if (view === "month") month(w, body, range, evs);
      else agenda(w, body, range, evs);
      w.body.appendChild(el);
      if (view === "week" && !w.data.scrolled) { const first = body.querySelector(".sc-row[data-h='8']"); if (first) body.scrollTop = first.offsetTop - 40; w.data.scrolled = true; }
    },
    apply(ev, w) { if (!document.querySelector(".bd-pop")) Biz.ws.WM.render(w); },
  });

  function chip(e) {
    return `<button class="sc-ev ${e.done ? "done" : ""}" style="--c:${KC[e.kind] || "#6b5cff"}" data-e="${esc(e.src)}:${esc(e.id)}" title="${esc(e.title)} · ${hm(e.at)}${e.detail ? "\n" + esc(e.detail.slice(0, 120)) : ""}">
      ${e.net ? A.netBadge(e.net, 13) : ""}<span class="t">${hm(e.at)}</span><span class="n">${esc(e.title)}</span></button>`;
  }
  function wire(w, root, evs) {
    root.querySelectorAll("[data-e]").forEach((b) => (b.onclick = (ev) => {
      ev.stopPropagation();
      const [src, id] = b.dataset.e.split(":");
      const e = evs.find((x) => x.src === src && x.id === id);
      if (e) detail(w, b, e);
    }));
  }

  function week(w, body, range, evs, wh) {
    const start = new Date(); start.setHours(0, 0, 0, 0);
    start.setDate(start.getDate() - ((start.getDay() + 6) % 7) + (w.data.off || 0) * 7);
    const days = Array.from({ length: 7 }, (_, i) => new Date(start.getTime() + i * 864e5));
    range.textContent = `${days[0].toLocaleDateString([], { day: "numeric", month: "short" })} – ${days[6].toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" })}`;
    const today = dayKey(new Date());
    const whS = parseInt((wh.start || "09:00").slice(0, 2), 10), whE = parseInt((wh.end || "18:00").slice(0, 2), 10), whD = wh.days || [0, 1, 2, 3, 4];
    let html = `<div class="sc-week"><div class="sc-hd"><span></span>${days.map((d) => `<span class="${dayKey(d) === today ? "today" : ""}">${d.toLocaleDateString([], { weekday: "short" })} <b>${d.getDate()}</b></span>`).join("")}</div>`;
    for (let hr = 0; hr < 24; hr++) {
      html += `<div class="sc-row" data-h="${hr}"><span class="sc-tm">${String(hr).padStart(2, "0")}:00</span>`;
      for (const d of days) {
        const work = wh.on && whD.includes((d.getDay() + 6) % 7) && hr >= whS && hr < whE;
        const t0 = new Date(d); t0.setHours(hr, 0, 0, 0);
        const a = t0 / 1000, b = a + 3600;
        const here = evs.filter((e) => e.at >= a && e.at < b);
        const now = Date.now() / 1000 >= a && Date.now() / 1000 < b;
        html += `<div class="sc-slot ${work ? "work" : ""} ${now ? "now" : ""}" data-at="${a}">${here.map(chip).join("")}</div>`;
      }
      html += `</div>`;
    }
    body.innerHTML = html + `</div>`;
    wire(w, body, evs);
    body.querySelectorAll(".sc-slot").forEach((s) => (s.ondblclick = (e) => { e.stopPropagation(); editBox(s, null, Number(s.dataset.at) + 9 * 60 * 0); }));
  }

  function month(w, body, range, evs) {
    const base = new Date(); base.setDate(1); base.setHours(0, 0, 0, 0); base.setMonth(base.getMonth() + (w.data.off || 0));
    range.textContent = base.toLocaleDateString([], { month: "long", year: "numeric" });
    const start = new Date(base); start.setDate(1 - ((base.getDay() + 6) % 7));
    const today = dayKey(new Date());
    let html = `<div class="sc-month">${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => `<span class="sc-mh">${d}</span>`).join("")}`;
    for (let i = 0; i < 42; i++) {
      const d = new Date(start.getTime() + i * 864e5);
      const a = d / 1000, b = a + 86400;
      const here = evs.filter((e) => e.at >= a && e.at < b);
      html += `<div class="sc-mday ${d.getMonth() !== base.getMonth() ? "out" : ""} ${dayKey(d) === today ? "today" : ""}" data-at="${a + 9 * 3600}"><b>${d.getDate()}</b>${here.slice(0, 4).map(chip).join("")}${here.length > 4 ? `<small>+${here.length - 4} more</small>` : ""}</div>`;
    }
    body.innerHTML = html + `</div>`;
    wire(w, body, evs);
    body.querySelectorAll(".sc-mday").forEach((s) => (s.ondblclick = (e) => { e.stopPropagation(); editBox(s, null, Number(s.dataset.at)); }));
  }

  function agenda(w, body, range, evs) {
    const now = Date.now() / 1000;
    const up = evs.filter((e) => e.at >= now - 3600 && !e.done);
    const past = evs.filter((e) => e.at < now - 3600 || e.done).slice(-15).reverse();
    range.textContent = `${up.length} coming up`;
    const group = (list) => {
      let html = "", last = "";
      for (const e of list) {
        const d = new Date(e.at * 1000), k = d.toDateString();
        if (k !== last) { html += `<div class="sc-ad">${d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" })}</div>`; last = k; }
        html += `<div class="sc-ai">${chip(e)}<span class="sc-ak">${esc(KN[e.kind] || e.kind)}${e.by === "canto" ? " · booked by Canto" : e.by === "owner" ? " · added by you" : ""}${e.done && e.note ? " · " + esc(e.note) : ""}</span></div>`;
      }
      return html;
    };
    body.innerHTML = `<div class="sc-agenda">${up.length ? group(up) : `<p class="faint" style="padding:20px 4px">Nothing coming up. Press Add to put something on the calendar.</p>`}
      ${past.length ? `<div class="sc-ad sc-past">Done and past</div>${group(past)}` : ""}</div>`;
    wire(w, body, evs);
  }

  function popBox(anchor, html) {
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("bd-pop");
    m.innerHTML = html;
    m.onclick = (e) => e.stopPropagation();
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8)) + "px";
    m.style.top = Math.max(8, Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8)) + "px";
    return m;
  }
  const localInput = (ts) => { const d = new Date(ts * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };

  function editBox(anchor, e, at) {
    const def = e ? e.at : at || (() => { const d = new Date(); d.setHours(d.getHours() + 1, 0, 0, 0); return d / 1000; })();
    const m = popBox(anchor, `<h4>${e ? "Change it" : "Add to the calendar"}</h4>
      <input class="field" data-t placeholder="What?" value="${esc(e ? e.title : "")}">
      ${!e || ["task", "reminder"].includes(e.kind) ? `<div class="seg" style="margin:10px 0 0">${[["task", "Canto does this"], ["reminder", "Remind me"]].map(([k, n]) => `<button class="${(e ? e.kind : "reminder") === k ? "on" : ""}" data-k="${k}">${n}</button>`).join("")}</div>` : ""}
      <label class="ld-lbl">When</label><input class="field" type="datetime-local" data-at value="${localInput(def)}">
      <label class="ld-lbl">Notes</label><textarea class="field" rows="2" data-d placeholder="Optional">${esc(e ? e.detail : "")}</textarea>
      <p class="bd-hint" style="white-space:normal;margin-top:8px">“Canto does this” becomes a task for Canto at that time. “Remind me” pings you.</p>
      <div class="bd-row"><span></span><button class="btn btn-primary btn-sm" data-save>${icon("check", "sm")}${e ? "Save" : "Add"}</button></div>`);
    let kind = e ? e.kind : "reminder";
    m.querySelectorAll("[data-k]").forEach((b) => (b.onclick = () => { kind = b.dataset.k; m.querySelectorAll("[data-k]").forEach((x) => x.classList.toggle("on", x === b)); }));
    m.querySelector("[data-save]").onclick = async () => {
      const title = m.querySelector("[data-t]").value.trim();
      const when = new Date(m.querySelector("[data-at]").value).getTime() / 1000;
      if (!title || !when) return toast("Add what and when", true);
      if (when < Date.now() / 1000 - 60 && !e) return toast("Pick a time in the future", true);
      const body = { title, at: when, kind, detail: m.querySelector("[data-d]").value.trim() };
      try { await req(e ? `/schedule/${e.id}` : "/schedule", { method: e ? "PATCH" : "POST", body }); Biz.closeMenu(); toast(e ? "Saved" : "Added"); }
      catch (er) { toast(er.message, true); }
    };
    setTimeout(() => m.querySelector("[data-t]").focus(), 30);
  }

  function detail(w, anchor, e) {
    const editable = e.src === "item" && ["task", "reminder", "check"].includes(e.kind) && !e.done;
    const open = { post: "social", mail: "mail" }[e.src] || (e.kind === "followup" ? "mail" : null);
    const m = popBox(anchor, `<h4 style="display:flex;align-items:center;gap:8px"><i class="sc-dot" style="background:${KC[e.kind]}"></i>${esc(e.title)}</h4>
      <p class="bd-hint" style="white-space:normal">${esc(KN[e.kind] || e.kind)} · ${new Date(e.at * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}${e.done ? ` · ${esc(e.note || "done")}` : ""}</p>
      ${e.detail ? `<p class="sc-detail">${esc(e.detail.slice(0, 400))}</p>` : ""}
      <div class="bd-row">${editable ? `<button class="btn btn-sm btn-ghost" data-del>${icon("trash", "sm")}Delete</button><button class="btn btn-sm" data-edit>${icon("edit", "sm")}Change</button>` : "<span></span>"}
        ${open ? `<button class="btn btn-sm btn-primary" data-open>Open in ${open === "social" ? "Social" : "Mail"}</button>` : ""}</div>`);
    const d = m.querySelector("[data-del]");
    if (d) d.onclick = async () => { try { await req(`/schedule/${e.id}`, { method: "DELETE" }); Biz.closeMenu(); toast("Deleted"); } catch (er) { toast(er.message, true); } };
    const ed = m.querySelector("[data-edit]");
    if (ed) ed.onclick = () => { Biz.closeMenu(); editBox(anchor, e); };
    const o = m.querySelector("[data-open]");
    if (o) o.onclick = () => {
      Biz.closeMenu();
      const win = Biz.ws.WM.open(open, { by: "owner" });
      if (!win) return;
      if (open === "social") { win.data.sel = e.id; win.data.view = "list"; win.data.f = "all"; }
      if (open === "mail") { win.data.folder = e.src === "mail" ? "scheduled" : "followups"; win.data.sel = e.id; }
      Biz.ws.WM.render(win);
    };
  }
})();
