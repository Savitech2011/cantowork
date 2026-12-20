/* Messages — one inbox: replies to Canto's emails, plus direct messages and
   comments from connected social accounts (where the network lets apps read
   them). Each new message gets a reply Canto drafted; edit it, send it, or
   write your own. Read and archived state is saved. */
(function () {
  const { h, esc, icon, letter, ago, api, toast } = Biz;
  const A = BizApps;
  const req = (path, body) => api(`/api/biz/${Biz.bizId}${path}`, { body: body || {}, timeout: 60000 });
  const SOCIAL = ["facebook", "instagram", "linkedin", "twitter"];
  const chanName = (n) => (n === "email" ? "Email" : (A.NET[n] || {}).n || n);
  const last = (c) => (c.messages || []).slice(-1)[0] || {};

  A.register("messages", {
    badge(S) { return (S.conversations || []).filter((c) => c.unread && !c.archived).length; },
    render(w, S) {
      const all = (S.conversations || []).slice().sort((a, b) => (last(b).ts || 0) - (last(a).ts || 0));
      const conn = S.connections || {};
      const f = w.data.f || "all";
      const q = (w.data.q || "").toLowerCase();
      const list = all.filter((c) => (f === "archived" ? c.archived : !c.archived) && (f === "all" || f === "archived" || (f === "unread" ? c.unread : c.network === f))
        && (!q || `${c.who} ${(c.messages || []).map((m) => m.text).join(" ")}`.toLowerCase().includes(q)));
      const cur = all.find((c) => c.id === w.data.sel) || list[0];
      const chans = ["email", ...SOCIAL.filter((n) => conn[n] || all.some((c) => c.network === n))];
      const sync = ((S.business || {}).profile || {}).inbox_sync || {};
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side" style="width:200px">
          ${[["all", "All", "messages"], ["unread", "Unread", "inbox"]].map(([k, n, ic]) => `<button class="nav-i ${f === k ? "on" : ""}" data-f="${k}">${icon(ic, "sm")}${n}<span class="n">${(k === "all" ? all.filter((c) => !c.archived) : all.filter((c) => c.unread && !c.archived)).length || ""}</span></button>`).join("")}
          <div class="nav-h">Channels</div>
          ${chans.map((n) => `<button class="nav-i ${f === n ? "on" : ""}" data-f="${n}">${n === "email" ? icon("mail", "sm") : A.netBadge(n, 18)}${esc(chanName(n))}<span class="n">${all.filter((c) => c.network === n && !c.archived).length || ""}</span></button>`).join("")}
          <button class="nav-i ${f === "archived" ? "on" : ""}" data-f="archived">${icon("folder", "sm")}Archived</button>
          <div class="ms-status">${SOCIAL.filter((n) => conn[n]).map((n) => `<div title="${esc(sync[n + "_error"] || "")}">${A.netBadge(n, 14)}${sync[n + "_error"] ? '<span class="ms-err">can\'t read messages</span>' : sync[n] ? `checked ${esc(ago(sync[n]))} ago` : "not checked yet"}</div>`).join("")}
            ${SOCIAL.some((n) => conn[n]) ? `<button class="btn sm btn-ghost" data-sync>${icon("refresh", "sm")}Check now</button>` : `<p>Connect Instagram, Facebook, LinkedIn or X in Plugins to bring their messages and comments here.</p>`}</div>
        </div>
        <div class="list-pane ms-list"><label class="ap-search" style="margin:8px">${icon("search", "sm")}<input placeholder="Search messages" value="${esc(w.data.q || "")}"></label><div data-l></div></div>
        <div class="reader ms-reader"></div></div>`);
      el.querySelectorAll("[data-f]").forEach((b) => (b.onclick = () => { w.data.f = b.dataset.f; w.data.sel = null; Biz.ws.WM.render(w); }));
      const sb = el.querySelector("[data-sync]");
      if (sb) sb.onclick = async () => { sb.disabled = true; sb.innerHTML = '<span class="spin"></span>Checking…'; try { await req("/inbox/sync"); toast("Checked your accounts"); } catch (e) { toast(e.message, true); } sb.disabled = false; sb.innerHTML = `${icon("refresh", "sm")}Check now`; };
      const inp = el.querySelector(".ap-search input");
      inp.oninput = () => { w.data.q = inp.value; const p = inp.selectionStart; Biz.ws.WM.render(w); const i2 = w.body.querySelector(".ms-list input"); i2.focus(); i2.setSelectionRange(p, p); };
      const lp = el.querySelector("[data-l]");
      if (!list.length) lp.innerHTML = `<p class="faint" style="padding:12px 16px;font-size:13px">${all.length ? "Nothing here." : "No conversations yet."}</p>`;
      for (const c of list) {
        const l = last(c);
        const row = h(`<div class="li ${c === cur ? "sel" : ""} ${c.unread ? "unread" : ""}"><span class="ms-av">${letter(c.who)}<span class="ms-ch">${c.network === "email" ? `<span class="net-badge" style="background:#0284c7">@</span>` : A.netBadge(c.network, 16)}</span></span>
          <div class="t"><b><span>${esc(c.who)}</span><time>${ago(l.ts)}</time></b><div class="s">${c.kind === "comment" ? "Comment · " : ""}${l.from === "us" ? "You: " : ""}${esc((l.text || "").slice(0, 80))}</div>${c.draft ? `<p class="ms-hasdraft">${icon("sparkle", "sm")}Reply drafted</p>` : ""}</div></div>`);
        row.onclick = async () => { w.data.sel = c.id; if (c.unread) { c.unread = false; req(`/conversations/${c.id}/read`).catch(() => {}); } Biz.ws.WM.render(w); };
        lp.appendChild(row);
      }
      const rd = el.querySelector(".ms-reader");
      if (cur) thread(w, rd, cur, conn);
      else rd.innerHTML = A.empty("messages", "No conversations yet", "Replies to Canto's emails, and comments and direct messages from your connected accounts, land here — each with a reply Canto drafted for you.");
      w.body.appendChild(el);
      if (cur && cur.unread && w.data.sel === cur.id) req(`/conversations/${cur.id}/read`).catch(() => {});
    },
    apply(ev, w) { if (w.busy) return; if (ev.payload && ev.payload.conversation) w.data.sel = ev.payload.conversation; Biz.ws.WM.render(w); },
  });

  function thread(w, box, c, conn) {
    const canSend = c.network === "email" ? conn.gmail : conn[c.network];
    box.innerHTML = "";
    const el = h(`<div class="ms-th">
      <div class="ms-head">${c.network === "email" ? icon("mail") : A.netBadge(c.network, 22)}<div style="flex:1;min-width:0"><b>${esc(c.who)}</b><small>${esc(chanName(c.network))}${c.kind === "comment" ? " · comment on your post" : c.email ? " · " + esc(c.email) : ""}</small></div>
        ${c.lead ? `<button class="btn sm btn-ghost" data-lead>${icon("users", "sm")}Lead</button>` : ""}
        <button class="btn sm btn-ghost" data-arch>${icon("folder", "sm")}${c.archived ? "Move to inbox" : "Archive"}</button></div>
      <div class="ms-msgs">${(c.messages || []).map((m) => `<div class="ms-m ${m.from === "us" ? "us" : "them"}"><div class="ms-b">${esc(m.text)}</div><time>${ago(m.ts)} ago</time></div>`).join("")}</div>
      ${c.draft ? `<div class="ms-draft"><div class="ms-dh">${icon("sparkle", "sm")}<b>Canto's reply</b><span class="flex"></span><span class="faint" style="font-size:12px">edit it before sending</span></div>
        <textarea class="ml-body" rows="4" data-draft>${esc(c.draft)}</textarea>
        <div class="bd-row"><button class="btn btn-ghost btn-sm" data-dismiss>${icon("x", "sm")}Dismiss</button><button class="btn btn-primary btn-sm" data-send ${canSend ? "" : "disabled"}>${icon("send", "sm")}Send</button></div></div>` : ""}
      <div class="ms-compose"><textarea rows="2" placeholder="${canSend ? "Write a reply…" : `Connect ${esc(chanName(c.network === "email" ? "gmail" : c.network))} to reply from here`}" ${canSend ? "" : "disabled"}></textarea>
        <button class="send" data-own ${canSend ? "" : "disabled"} title="Send">${icon("up")}</button></div>
    </div>`);
    box.appendChild(el);
    const msgs = el.querySelector(".ms-msgs"); msgs.scrollTop = msgs.scrollHeight;
    el.querySelectorAll("textarea").forEach((t) => { t.onfocus = () => (w.busy = true); t.onblur = () => (w.busy = false); });
    el.querySelector("[data-arch]").onclick = async () => { try { await req(`/conversations/${c.id}/${c.archived ? "unarchive" : "archive"}`); toast(c.archived ? "Back in the inbox" : "Archived"); w.data.sel = null; } catch (e) { toast(e.message, true); } };
    const lb = el.querySelector("[data-lead]");
    if (lb) lb.onclick = () => { const lw = Biz.ws.WM.open("leads", { by: "owner" }); if (lw) { lw.data.open = c.lead; Biz.ws.WM.render(lw); } };
    const dm = el.querySelector("[data-dismiss]");
    if (dm) dm.onclick = () => c.approval && Biz.approvals.decide(c.approval, "decline");
    const sd = el.querySelector("[data-send]");
    if (sd) sd.onclick = async () => { const body = el.querySelector("[data-draft]").value.trim(); if (!body) return; w.busy = false; await Biz.approvals.decide(c.approval, "approve", { body }); };
    const own = el.querySelector("[data-own]"), ta = el.querySelector(".ms-compose textarea");
    const sendOwn = async () => {
      const t = ta.value.trim(); if (!t) return;
      own.disabled = true;
      try { await req(`/conversations/${c.id}/reply`, { text: t }); ta.value = ""; w.busy = false; toast("Sent"); }
      catch (e) { toast(e.message, true); }
      own.disabled = false;
    };
    own.onclick = sendOwn;
    ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendOwn(); } };
  }
})();
