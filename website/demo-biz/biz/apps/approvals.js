/* Approvals — everything waiting for the owner's OK, one place. Each item
   shows exactly what goes out and to whom; the owner can edit, decide now or
   later. Also exposes Biz.approvals.decide() used by Mail, Social, Ads and
   Messages. */
(function () {
  const { h, esc, icon, ago, money } = Biz;
  const A = BizApps;
  const KIND = {
    email: ["Email", "mail"], reply: ["Reply", "reply"], followup: ["Follow-up", "clock"], post: ["Social post", "heart"],
    site_publish: ["Website change", "layout"], ad_launch: ["Ad budget", "megaphone"], spend: ["Spending", "dollar"], other: ["Request", "inbox"],
  };

  function pending(S) { return (S.approvals || []).filter((a) => a.status === "pending"); }

  A.register("approvals", {
    badge(S) { return pending(S).length; },
    title(S) { const n = pending(S).length; return `Approvals ${n ? `<i class="badge-n">${n}</i>` : ""}`; },
    render(w, S) {
      const list = (S.approvals || []).filter((a) => a.status === "pending" || a.status === "saved");
      if (!list.length) { w.body.innerHTML = A.empty("check", "You're all caught up", "When Canto wants to send, post, publish or spend something, it waits here for your OK."); return; }
      const cur = list.find((a) => a.id === w.data.sel) || list[0];
      w.body.innerHTML = "";
      const el = h(`<div class="split"><div class="list-pane" style="width:270px"></div><div class="reader" data-r></div></div>`);
      const lp = el.querySelector(".list-pane");
      for (const a of list) {
        const [kn, ki] = KIND[a.kind] || KIND.other;
        const row = h(`<div class="appr-item ${a === cur ? "sel" : ""}"><span class="tile sm" style="--tile:${Biz.APPS[appFor(a)].tile}">${icon(ki)}</span><div class="t"><b>${esc(a.title)}</b><small>${kn} · ${ago(a.created)}${a.status === "saved" ? " · saved for later" : ""}</small></div></div>`);
        row.onclick = () => { w.data.sel = a.id; Biz.ws.WM.render(w); };
        lp.appendChild(row);
      }
      detail(w, el.querySelector("[data-r]"), cur);
      w.body.appendChild(el);
    },
    apply(ev, w) { if (ev.payload && ev.payload.approval) w.data.sel = ev.payload.approval; Biz.ws.WM.render(w); },
  });

  function appFor(a) { return { email: "mail", reply: "mail", followup: "mail", post: "social", site_publish: "build", ad_launch: "ads", spend: "ads" }[a.kind] || "approvals"; }

  function detail(w, box, a) {
    const p = a.payload || {}, c = a.context || {};
    const owner = a.kind === "ad_launch" || a.kind === "spend";
    let body = "";
    if (a.kind === "email" || a.kind === "reply" || a.kind === "followup") {
      body = `<div class="mail-head">${Biz.letter(p.to_name || p.to)}<div class="t"><b>${esc(p.to_name || p.to)}</b><small>To ${esc(p.to)} · from your Gmail</small></div></div><h2>${esc(p.subject || "")}</h2><div class="mail-body" data-body>${esc(p.body || "")}</div>`;
    } else if (a.kind === "post") {
      body = `<div class="mail-head">${A.netBadge(p.network)}<div class="t"><b>${esc((A.NET[p.network] || {}).n || p.network)}</b><small>${p.best_time ? "Best time: " + esc(p.best_time) : ""}</small></div></div>${p.image ? `<img src="${esc(p.image)}" style="width:220px;border-radius:12px;margin-bottom:12px" alt="">` : ""}<div class="mail-body" data-body>${esc(p.caption || "")}</div>`;
    } else if (owner) {
      body = `<div class="why-box" style="background:var(--amber-soft)">${icon("dollar", "sm")}<div><b>This spends your money</b><div>${esc(p.platform_name || "Your ad account")} bills you directly. Canto can never raise this amount without asking again.</div></div></div>
        <div class="kv" style="font-size:14px"><span>Campaign</span><b>${esc(p.name || a.title)}</b><span>Daily budget</span><b>${p.daily ? money(p.daily, p.currency) : "—"}</b><span>Never more than</span><b>${p.total ? money(p.total, p.currency) : "—"}</b><span>Runs</span><b>${esc(p.dates || "Until you stop it")}</b></div>`;
    } else if (a.kind === "site_publish") {
      body = `<p class="mail-body">${esc(p.note || "Publish the latest version of your website to your Vercel account.")}</p>`;
    } else body = `<p class="mail-body">${esc(p.text || "")}</p>`;
    box.innerHTML = `<div class="r-in">
      ${c.why ? `<div class="why-box">${icon("bulb", "sm")}<div><b>${esc(c.why)}</b>${c.checks ? `<div class="checks">${c.checks.map((x) => `<span>${esc(x)}</span>`).join("")}</div>` : ""}</div></div>` : ""}
      ${body}</div>`;
    const editable = box.querySelector("[data-body]");
    const bar = h(`<div class="act-bar"><div>
      <button class="btn btn-ghost" data-v="decline">${icon("x", "sm")}Decline</button>
      ${editable ? `<button class="btn btn-ghost" data-edit>${icon("edit", "sm")}Edit</button>` : ""}
      ${!owner ? `<button class="btn btn-ghost" data-v="save">${icon("bookmark", "sm")}Later</button>` : ""}
      <button class="btn btn-primary" data-v="approve" data-act="approvals.approve">${icon(owner ? "lock" : "check", "sm")}${owner ? `Approve ${p.total ? money(p.total, p.currency) : ""}` : a.kind === "post" ? "Post" : a.kind === "site_publish" ? "Publish" : "Send"}</button></div></div>`);
    box.appendChild(bar);
    bar.querySelectorAll("[data-v]").forEach((b) => (b.onclick = () => {
      const edits = {};
      if (editable) edits[a.kind === "post" ? "caption" : "body"] = editable.innerText;
      decide(a.id, b.dataset.v, edits);
    }));
    const eb = bar.querySelector("[data-edit]");
    if (eb) eb.onclick = () => { const on = editable.getAttribute("contenteditable") !== "true"; editable.setAttribute("contenteditable", on); w.busy = on; if (on) editable.focus(); eb.lastChild.textContent = on ? "Done" : "Edit"; };
  }

  async function decide(id, verdict, edits = {}) {
    for (const w of Biz.ws.WM.wins.values()) w.busy = false;
    if (Biz.demo) return Biz.demo.decide(id, verdict, edits);
    const r = await A.action(`/approvals/${id}/${verdict}`, { edits });
    if (r && !(r.scheduled || r.note)) Biz.toast(verdict === "approve" ? "Approved" : verdict === "decline" ? "Declined — Canto will try something else" : "Saved for later");
    return r;
  }

  Biz.approvals = { decide, pending };
})();
