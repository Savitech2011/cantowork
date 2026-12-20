/* Mail — outreach and replies through the owner's own Gmail (connected in
   Plugins). Three panes: folders, list, reader. Drafts wait under "Needs your
   OK" (edit them right there), "Send at…" really schedules, new cold emails
   respect the daily limit, follow-ups come due only for leads who didn't reply,
   and every send has a few seconds of Undo. */
(function () {
  const { h, esc, icon, letter, ago, api, toast } = Biz;
  const A = BizApps;
  const FOLDERS = [
    ["waiting", "Needs your OK", "inbox"], ["scheduled", "Scheduled", "calendar"], ["replies", "Replies", "reply"],
    ["followups", "Follow-ups due", "clock"], ["sent", "Sent", "send"], ["declined", "Declined", "x"],
  ];
  const CAT = { interested: ["Interested", "mint"], question: ["Question", "iris"], not_interested: ["Not interested", ""], opt_out: ["Unsubscribe", "red"],
    hostile: ["Unhappy", "red"], bounce: ["Bounced", "red"], away: ["Out of office", "amber"], wrong_person: ["Wrong person", "amber"] };
  const post = (path, body) => (Biz.demo ? Promise.resolve({ ok: true }) : api(`/api/biz/${Biz.bizId}${path}`, { body: body || {}, timeout: 60000 }));
  const when = (ts) => { try { const d = new Date(ts * 1000), t = new Date(); const day = d.toDateString() === t.toDateString() ? "today" : d.toDateString() === new Date(t.getTime() + 864e5).toDateString() ? "tomorrow" : d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }); return `${day} at ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`; } catch { return ""; } };

  function followups(S) {
    return (S.schedule || []).filter((x) => x.kind === "followup" && !["done", "skipped"].includes(x.status || "")).map((x) => {
      const lead = (S.leads || []).find((l) => l.id === x.ref) || {};
      const first = (S.mail || []).filter((m) => m.lead === x.ref && m.folder === "sent").sort((a, b) => (a.ts || 0) - (b.ts || 0))[0] || {};
      return { id: x.id, fu: x, folder: "followups", to: first.to || lead.email, to_name: lead.name, subject: first.subject ? `Re: ${first.subject}` : `Follow up with ${lead.name || ""}`, body: first.body || "", ts: x.at, lead: x.ref };
    }).sort((a, b) => a.ts - b.ts);
  }
  function items(S, folder) {
    if (folder === "followups") return followups(S);
    return (S.mail || []).filter((m) => m.folder === folder).sort((a, b) => folder === "scheduled" ? (a.send_at || 0) - (b.send_at || 0) : (b.ts || 0) - (a.ts || 0));
  }

  /* a few seconds to change your mind before anything leaves */
  function undoable(w, label, fn) {
    const bar = h(`<div class="ml-undo"><span class="spin"></span><span>${esc(label)}</span><button class="btn btn-sm">Undo</button></div>`);
    w.body.appendChild(bar);
    let cancelled = false;
    const t = setTimeout(async () => { bar.remove(); if (!cancelled) { try { await fn(); } catch (e) { toast(e.message, true); } } }, 5000);
    bar.querySelector("button").onclick = () => { cancelled = true; clearTimeout(t); bar.remove(); toast("Not sent"); };
  }

  A.register("mail", {
    badge(S) { return items(S, "waiting").length + items(S, "replies").filter((m) => !m.read).length; },
    title(S, w) { const m = (S.mail || []).find((x) => x.id === w.data.sel); return `Mail${m ? ` <span class="sub">· ${esc(m.subject || "")}</span>` : ""}`; },
    view(ev) { return ev.payload && ev.payload.folder; },
    setView(w, v) { w.data.folder = v; },
    render(w, S) {
      const gmail = S.connections && (S.connections.gmail || S.connections.outlook);
      const all = S.mail || [];
      if (!gmail && !all.length && !w.data.compose) {
        w.body.innerHTML = "";
        w.body.appendChild(A.connectPanel(["gmail", "outlook"], "Connect your email",
          "Canto writes to potential customers and answers replies from your own Gmail or Outlook. It never gets its own account, and nothing is sent without your OK unless you allow it.",
          { icon: "mail", fine: "Canto starts at 20 new emails a day to protect your account's reputation. You can change this in Settings." }));
        return;
      }
      const folder = w.data.folder || (items(S, "waiting").length ? "waiting" : items(S, "replies").length ? "replies" : "sent");
      w.data.folder = folder;
      const list = items(S, folder);
      const sel = w.data.compose ? null : list.find((m) => m.id === w.data.sel) || list[0];
      const cfg = S.mail_cfg || { daily_new: 20, sent_today: 0 };
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side" style="width:196px">
          <button class="btn btn-primary sm ml-compose" data-act="mail.compose">${icon("edit", "sm")}New email</button>
          ${FOLDERS.map(([k, n, ic]) => { const c = k === "followups" ? items(S, k).filter((x) => x.ts <= Date.now() / 1000).length : items(S, k).length; return `<button class="nav-i ${k === folder && !w.data.compose ? "on" : ""}" data-f="${k}">${icon(ic, "sm")}${esc(n)}<span class="n">${c || ""}</span></button>`; }).join("")}
          <div class="ml-meter" title="New cold emails sent today. Change the limit in Settings.">
            <div class="ml-meter-t"><span>Sent today</span><b>${cfg.sent_today} / ${cfg.daily_new}</b></div>
            <div class="ml-bar"><i style="width:${Math.min(100, (cfg.sent_today / cfg.daily_new) * 100)}%"></i></div>
          </div>
          ${!gmail ? `<div class="why-box" style="margin:12px 2px 0;font-size:12px">${icon("plug", "sm")}<div>Connect Gmail to send these.<br><button class="btn sm" style="margin-top:6px" data-connect="gmail">Connect</button></div></div>` : ""}
        </div>
        <div class="list-pane"></div>
        <div class="reader"></div>
      </div>`);
      el.querySelectorAll("[data-f]").forEach((b) => (b.onclick = () => { w.data.folder = b.dataset.f; w.data.sel = null; w.data.compose = null; Biz.ws.WM.render(w); }));
      el.querySelectorAll("[data-connect]").forEach((b) => (b.onclick = () => Biz.connectApp(b.dataset.connect)));
      el.querySelector('[data-act="mail.compose"]').onclick = () => { w.data.compose = { to: "", subject: "", body: "" }; Biz.ws.WM.render(w); };
      const lp = el.querySelector(".list-pane");
      if (!list.length) lp.innerHTML = `<div class="empty" style="height:auto;padding-top:40px"><p>Nothing in ${esc(FOLDERS.find((f) => f[0] === folder)[1])}.</p></div>`;
      for (const m of list) {
        const who = m.folder === "replies" ? (m.from_name || m.from) : (m.to_name || m.to);
        const cat = m.folder === "replies" && CAT[m.category];
        const meta = m.folder === "scheduled" ? when(m.send_at) : m.folder === "followups" ? (m.ts <= Date.now() / 1000 ? "due now" : `due ${when(m.ts)}`) : ago(m.ts);
        const row = h(`<div class="li ${m === sel ? "sel" : ""} ${m.folder === "replies" && !m.read ? "unread" : ""}" data-id="${esc(m.id)}">${letter(who || "?")}<div class="t">
          <b><span style="overflow:hidden;text-overflow:ellipsis">${esc(who || "")}</span><time>${esc(meta)}</time></b>
          <div class="s">${cat ? `<span class="chip ${cat[1]}" style="height:17px;font-size:10.5px;padding:0 7px;margin-right:6px">${cat[0]}</span>` : ""}${esc(m.subject || "")}</div><p>${esc((m.body || "").replace(/\s+/g, " ").slice(0, 120))}</p></div></div>`);
        row.onclick = () => { w.data.sel = m.id; w.data.compose = null; m.read = true; Biz.ws.WM.render(w); };
        lp.appendChild(row);
      }
      const rd = el.querySelector(".reader");
      if (w.data.compose) compose(w, rd, S, gmail); else reader(w, rd, sel, gmail, S);
      w.body.appendChild(el);
    },
    apply(ev, w) {
      if (w.busy || (w.el.contains(document.activeElement) && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName))) return;
      if (ev.payload && ev.payload.mail) w.data.sel = ev.payload.mail;
      Biz.ws.WM.render(w);
      const r = w.body.querySelector(".li.sel"); if (r && ev.phase !== "progress") r.classList.add("row-in");
    },
  });

  function head(m, mine) {
    return `<div class="mail-head">${letter(mine ? "You" : (m.from_name || m.from || "?"))}<div class="t">
      <b>${mine ? "From your Gmail" : esc(m.from_name || m.from)}</b>
      <small>${mine ? `To ${esc(m.to_name ? `${m.to_name} <${m.to}>` : m.to || "")}` : esc(m.from || "")}</small></div>
      ${m.lead ? `<button class="btn sm btn-ghost" data-lead>${icon("users", "sm")}Lead</button>` : ""}</div>`;
  }

  function reader(w, box, m, gmail, S) {
    if (!m) { box.innerHTML = A.empty("mail", "No message selected", "Pick a message on the left."); return; }
    box.innerHTML = "";
    const inner = h(`<div class="r-in"></div>`);
    box.appendChild(inner);
    const f = m.folder;
    if (f === "waiting") {
      inner.innerHTML = `${m.why ? `<div class="why-box">${icon("bulb", "sm")}<div><b>${esc(m.why)}</b>${m.checks && m.checks.length ? `<div class="checks">${m.checks.map((c) => `<span>${esc(c)}</span>`).join("")}</div>` : ""}</div></div>` : ""}
        ${head(m, true)}
        <input class="ml-subj" value="${esc(m.subject || "")}" placeholder="Subject">
        <textarea class="ml-body" rows="12">${esc(m.body || "")}</textarea>
        <p class="ml-fine">You can edit it here. What you see is exactly what's sent.</p>`;
      const bar = h(`<div class="act-bar"><div>
        <button class="btn btn-ghost" data-act="mail.decline">${icon("x", "sm")}Decline</button>
        <button class="btn btn-ghost" data-act="mail.later">${icon("clock", "sm")}Send at…</button>
        <button class="btn btn-primary" data-act="mail.send" ${gmail ? "" : 'disabled title="Connect Gmail first"'}>${icon("send", "sm")}Send</button></div></div>`);
      box.appendChild(bar);
      const subj = inner.querySelector(".ml-subj"), body = inner.querySelector(".ml-body");
      const edits = () => ({ subject: subj.value.trim(), body: body.value.trim() });
      subj.onfocus = body.onfocus = () => (w.busy = true);
      subj.onblur = body.onblur = () => (w.busy = false);
      bar.querySelector('[data-act="mail.decline"]').onclick = () => decide(m, "decline");
      bar.querySelector('[data-act="mail.send"]').onclick = () => { const e = edits(); undoable(w, `Sending to ${m.to_name || m.to}…`, () => decide(m, "approve", e)); };
      bar.querySelector('[data-act="mail.later"]').onclick = (ev) => laterMenu(ev.currentTarget, (ts) => decide(m, "approve", { ...edits(), send_at: ts }));
    } else if (f === "scheduled") {
      inner.innerHTML = `<div class="why-box">${icon("calendar", "sm")}<div><b>Goes out ${esc(when(m.send_at))}</b><div>From your Gmail. You can still send it now or take it back.</div></div></div>
        <h2>${esc(m.subject || "")}</h2>${head(m, true)}<div class="mail-body">${esc(m.body || "")}</div>`;
      const bar = h(`<div class="act-bar"><div><button class="btn btn-ghost" data-unsched>${icon("undo", "sm")}Don't send yet</button>
        <button class="btn btn-primary" data-now ${gmail ? "" : "disabled"}>${icon("send", "sm")}Send now</button></div></div>`);
      box.appendChild(bar);
      bar.querySelector("[data-unsched]").onclick = async () => { try { await post(`/mail/unschedule/${m.approval}`); toast("Moved back to Needs your OK"); } catch (e) { toast(e.message, true); } };
      bar.querySelector("[data-now]").onclick = () => undoable(w, `Sending to ${m.to_name || m.to}…`, () => decide(m, "approve", { send_at: 0 }));
    } else if (f === "followups") {
      inner.innerHTML = `<div class="why-box">${icon("clock", "sm")}<div><b>Follow-up due ${esc(when(m.ts))}</b><div>${esc(m.to_name || m.to || "")} hasn't replied to your first email. Canto writes a short, polite nudge in the same thread — it waits for your OK.</div></div></div>
        <h5 class="ml-h5">Your first email</h5><h2 style="font-size:17px">${esc((m.subject || "").replace(/^Re: /, ""))}</h2><div class="mail-body">${esc(m.body || "")}</div>`;
      const bar = h(`<div class="act-bar"><div><button class="btn btn-ghost" data-skip>${icon("x", "sm")}Skip</button><button class="btn btn-primary" data-draft>${icon("sparkle", "sm")}Draft it now</button></div></div>`);
      box.appendChild(bar);
      bar.querySelector("[data-skip]").onclick = async () => { try { await post(`/followups/${m.id}/skip`); toast("Skipped"); } catch (e) { toast(e.message, true); } };
      bar.querySelector("[data-draft]").onclick = async (ev) => {
        const b = ev.currentTarget; b.disabled = true; b.innerHTML = `<span class="spin"></span>Writing…`;
        try { const r = await post(`/followups/${m.id}/draft`); toast(r.note === "drafted" ? "Drafted — it's in Needs your OK" : `Not drafted: ${r.note}`); if (r.note === "drafted") { w.data.folder = "waiting"; w.data.sel = null; } }
        catch (e) { toast(e.message, true); b.disabled = false; b.innerHTML = `${icon("sparkle", "sm")}Draft it now`; }
      };
    } else if (f === "replies") {
      const cat = CAT[m.category];
      const pending = (S.mail || []).find((x) => x.folder === "waiting" && x.kind === "reply" && x.thread_id && x.thread_id === m.thread_id);
      inner.innerHTML = `${cat ? `<span class="chip ${cat[1]}" style="margin-bottom:10px">${cat[0]}</span>` : ""}
        <h2>${esc(m.subject || "(no subject)")}</h2>${head(m, false)}<div class="mail-body">${esc(m.body || "")}</div>
        ${pending ? `<button class="why-box ml-jump" data-jump>${icon("reply", "sm")}<div><b>Canto drafted a reply</b><div>${esc((pending.body || "").slice(0, 160))}…</div><small>Open it in Needs your OK →</small></div></button>` : ""}
        <h5 class="ml-h5">Your reply</h5><textarea class="ml-body" rows="6" placeholder="Write a reply…"></textarea>`;
      const bar = h(`<div class="act-bar"><div><button class="btn btn-primary" data-reply ${gmail ? "" : "disabled"}>${icon("send", "sm")}Send reply</button></div></div>`);
      box.appendChild(bar);
      const ta = inner.querySelector("textarea");
      ta.onfocus = () => (w.busy = true); ta.onblur = () => (w.busy = false);
      const j = inner.querySelector("[data-jump]");
      if (j) j.onclick = () => { w.data.folder = "waiting"; w.data.sel = pending.id; Biz.ws.WM.render(w); };
      bar.querySelector("[data-reply]").onclick = () => {
        const t = ta.value.trim(); if (!t) return toast("Write your reply first", true);
        undoable(w, `Replying to ${m.from_name || m.from}…`, async () => { await post(`/mail/${m.id}/reply`, { body: t }); toast("Reply sent from your Gmail"); });
      };
    } else {
      inner.innerHTML = `${f === "declined" ? `<span class="chip" style="margin-bottom:10px">Declined — not sent</span>` : ""}
        <h2>${esc(m.subject || "(no subject)")}</h2>${head(m, true)}<div class="mail-body">${esc(m.body || "")}</div>
        ${f === "sent" ? `<p class="ml-fine">Sent ${esc(ago(m.ts))} ago from your Gmail.${m.kind === "followup" ? " (follow-up)" : ""}</p>` : ""}`;
    }
    const lb = inner.querySelector("[data-lead]");
    if (lb) lb.onclick = () => { const lw = Biz.ws.WM.open("leads", { by: "owner" }); if (lw) { lw.data.open = m.lead; Biz.ws.WM.render(lw); } };
  }

  function compose(w, box, S, gmail) {
    const c = w.data.compose;
    const sendable = (S.leads || []).filter((l) => l.email && ["published", "verified", "provided"].includes(l.email_conf));
    box.innerHTML = "";
    const inner = h(`<div class="r-in">
      <h2>New email</h2>
      <label class="ld-lbl">To</label><input class="ml-subj" data-to list="ml-leads" value="${esc(c.to)}" placeholder="name@company.com">
      <datalist id="ml-leads">${sendable.map((l) => `<option value="${esc(l.email)}">${esc(l.name)}</option>`).join("")}</datalist>
      <label class="ld-lbl">Subject</label><input class="ml-subj" data-subj value="${esc(c.subject)}">
      <textarea class="ml-body" rows="12" placeholder="Write your message…">${esc(c.body)}</textarea>
      <p class="ml-fine">Goes from your Gmail with your name and postal address added (anti-spam law). People who opted out are never emailed.</p></div>`);
    box.appendChild(inner);
    const to = inner.querySelector("[data-to]"), subj = inner.querySelector("[data-subj]"), body = inner.querySelector(".ml-body");
    [to, subj, body].forEach((x) => { x.oninput = () => { c.to = to.value; c.subject = subj.value; c.body = body.value; }; x.onfocus = () => (w.busy = true); x.onblur = () => (w.busy = false); });
    const bar = h(`<div class="act-bar"><div><button class="btn btn-ghost" data-cancel>Discard</button><button class="btn btn-ghost" data-later>${icon("clock", "sm")}Send at…</button>
      <button class="btn btn-primary" data-send ${gmail ? "" : 'disabled title="Connect Gmail first"'}>${icon("send", "sm")}Send</button></div></div>`);
    box.appendChild(bar);
    const go = (send_at) => {
      const d = { to: to.value.trim(), subject: subj.value.trim(), body: body.value.trim(), send_at };
      if (!d.to || !d.subject || !d.body) return toast("Fill in To, Subject and the message", true);
      const run = async () => { await post("/mail/compose", d); toast(send_at ? "Scheduled" : "Sent from your Gmail"); w.data.compose = null; w.data.folder = send_at ? "scheduled" : "sent"; Biz.ws.WM.render(w); };
      if (send_at) run().catch((e) => toast(e.message, true)); else undoable(w, `Sending to ${d.to}…`, run);
    };
    bar.querySelector("[data-cancel]").onclick = () => { w.data.compose = null; w.busy = false; Biz.ws.WM.render(w); };
    bar.querySelector("[data-send]").onclick = () => go(0);
    bar.querySelector("[data-later]").onclick = (e) => laterMenu(e.currentTarget, (ts) => go(ts));
    setTimeout(() => (c.to ? body : to).focus(), 30);
  }

  function laterMenu(anchor, pick) {
    const at = (fn) => { const d = new Date(); fn(d); return d / 1000; };
    Biz.menu(anchor, [
      { head: "Send at" },
      { label: "In 1 hour", run: () => pick(Date.now() / 1000 + 3600) },
      { label: "Tomorrow 9:00", run: () => pick(at((d) => { d.setDate(d.getDate() + 1); d.setHours(9, 0, 0, 0); })) },
      { label: "Monday 9:00", run: () => pick(at((d) => { d.setDate(d.getDate() + ((8 - d.getDay()) % 7 || 7)); d.setHours(9, 0, 0, 0); })) },
    ]);
  }

  async function decide(m, verdict, extra = {}) {
    if (!m.approval) return;
    const r = await Biz.approvals.decide(m.approval, verdict, { body: m.body, subject: m.subject, ...extra });
    if (r && r.note) toast(r.note);
    else if (r && r.scheduled) toast(`Scheduled for ${when(r.scheduled)}`);
    return r;
  }
})();
