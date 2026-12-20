/* Leads — the CRM, as a sheet. Every lead keeps where it was found, why it
   fits and how sure we are of the address: only addresses printed on their own
   site (published), verified, or from the owner's own list can be emailed.
   Canto checks each lead against its own website (emails, phone, socials,
   people — each with the page it came from). Stages: new → researched →
   drafted → contacted → replied → interested → won / lost. */
(function () {
  const { h, esc, icon, letter, favicon, ago, api, toast } = Biz;
  const A = BizApps;
  const STAGES = [
    ["new", "New"], ["researched", "Researched"], ["drafted", "Drafted"], ["contacted", "Contacted"],
    ["replied", "Replied"], ["interested", "Interested"], ["won", "Won"], ["lost", "Lost"],
  ];
  const STAGE_CHIP = { interested: "mint", won: "mint", replied: "iris", contacted: "", drafted: "amber", lost: "red" };
  const CONF = {
    published: ["On their site", "mint", "Printed on their own website — safe to email"],
    verified: ["Verified", "mint", "A verification service confirmed the mailbox"],
    provided: ["From your list", "mint", "You added this address"],
    accept_all: ["Unconfirmed", "amber", "The domain accepts everything, so it can't be confirmed"],
    pattern: ["Guess", "red", "Built from a pattern — Canto won't email a guess"],
    no_mx: ["Can't receive mail", "red", "This domain has no mail server"],
    unknown: ["No address", "", "No address found yet"],
  };
  const SENDABLE = new Set(["published", "verified", "provided"]);
  const SOC = { LinkedIn: "linkedin", Facebook: "facebook", Instagram: "instagram", X: "twitter", TikTok: "tiktok", YouTube: "youtube" };
  A.STAGES = STAGES;

  const post = (path, body) => (Biz.demo ? Promise.resolve({ ok: true }) : api(`/api/biz/${Biz.bizId}${path}`, { body: body || {}, timeout: 60000 }));
  const del = (path) => (Biz.demo ? Promise.resolve({ ok: true }) : api(`/api/biz/${Biz.bizId}${path}`, { method: "DELETE" }));
  const stageName = (k) => (STAGES.find(([x]) => x === k) || [0, k || "New"])[1];
  const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return u || ""; } };
  const SEARCHY = /(tavily|duckduckgo|bing\.com|google\.|serper|exa\.ai|brave\.com)/i;
  const srcLabel = (l) => (SEARCHY.test(l.source_url || "") || SEARCHY.test(l.source || "") ? "Web search" : l.source || host(l.source_url));

  function visible(S, w) {
    let rows = (S.leads || []).slice();
    const f = w.data.stage || "all";
    if (f === "sendable") rows = rows.filter((l) => SENDABLE.has(l.email_conf));
    else if (f === "noaddr") rows = rows.filter((l) => !SENDABLE.has(l.email_conf));
    else if (f !== "all") rows = rows.filter((l) => (l.stage || "new") === f);
    const q = (w.data.q || "").toLowerCase();
    if (q) rows = rows.filter((l) => `${l.name} ${l.company} ${l.role} ${l.location} ${l.email}`.toLowerCase().includes(q));
    const sort = w.data.sort || "fit";
    rows.sort((a, b) => sort === "name" ? (a.name || "").localeCompare(b.name || "") : sort === "recent" ? (b.updated || b.created || 0) - (a.updated || a.created || 0) : (b.fit || 0) - (a.fit || 0));
    return rows;
  }

  A.register("leads", {
    title(S) { const n = (S.leads || []).length; return `Leads${n ? ` <span class="sub">· ${n}</span>` : ""}`; },
    render(w, S) {
      const all = S.leads || [];
      w.data.selIds = w.data.selIds || new Set();
      const counts = Object.fromEntries(STAGES.map(([k]) => [k, all.filter((l) => (l.stage || "new") === k).length]));
      const sendable = all.filter((l) => SENDABLE.has(l.email_conf)).length;
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side">
          <button class="nav-i ${(w.data.stage || "all") === "all" ? "on" : ""}" data-stage="all">${icon("users", "sm")}All leads<span class="n">${all.length}</span></button>
          <button class="nav-i ${w.data.stage === "sendable" ? "on" : ""}" data-stage="sendable">${icon("mail", "sm")}Can email<span class="n">${sendable}</span></button>
          <button class="nav-i ${w.data.stage === "noaddr" ? "on" : ""}" data-stage="noaddr">${icon("search", "sm")}Needs an address<span class="n">${all.length - sendable || ""}</span></button>
          <button class="nav-i ${w.data.stage === "calls" ? "on" : ""}" data-stage="calls" title="Leads with no email: phone, visit, log what happened">${icon("phone", "sm")}Call & visit</button>
          <div class="nav-h">Stages</div>
          ${STAGES.map(([k, n]) => `<button class="nav-i ${w.data.stage === k ? "on" : ""}" data-stage="${k}">${esc(n)}<span class="n">${counts[k] || ""}</span></button>`).join("")}
        </div>
        <div class="ap-main">
          <div class="ap-bar">
            <label class="ap-search">${icon("search", "sm")}<input placeholder="Search leads" value="${esc(w.data.q || "")}"></label>
            <select class="field ld-sort" title="Sort">${[["fit", "Best fit"], ["recent", "Newest"], ["name", "Name"]].map(([k, n]) => `<option value="${k}" ${k === (w.data.sort || "fit") ? "selected" : ""}>${n}</option>`).join("")}</select>
            <span class="flex"></span>
            ${all.length ? `<button class="btn sm btn-ghost" data-act="leads.checkall" title="Check every lead against its own website">${icon("check", "sm")}Check all</button>
            <button class="btn sm btn-ghost" data-act="leads.export" title="Download as CSV">${icon("download", "sm")}Export</button>` : ""}
            <button class="btn sm btn-ghost" data-act="leads.import">${icon("upload", "sm")}Import</button>
            <button class="btn sm btn-primary" data-act="leads.find">${icon("target", "sm")}Find leads</button>
          </div>
          <div class="ld-bulk-slot"></div>
          <div class="ld-wrap"><div class="ap-scroll lead-scroll"></div><div class="ld-drawer-slot"></div></div>
        </div>
      </div>`);
      el.querySelectorAll("[data-stage]").forEach((b) => (b.onclick = () => { w.data.stage = b.dataset.stage; Biz.ws.WM.render(w); }));
      const inp = el.querySelector(".ap-search input");
      inp.oninput = () => { w.data.q = inp.value; drawTable(w, Biz.state || S, el); };
      el.querySelector(".ld-sort").onchange = (e) => { w.data.sort = e.target.value; drawTable(w, Biz.state || S, el); };
      el.querySelector('[data-act="leads.find"]').onclick = (e) => { e.stopPropagation(); findBox(e.currentTarget); };
      el.querySelector('[data-act="leads.import"]').onclick = () => importCsv();
      const ex = el.querySelector('[data-act="leads.export"]');
      if (ex) ex.onclick = () => { const a = document.createElement("a"); a.href = `${Biz.API || ""}/api/biz/${Biz.bizId}/leads/export.csv`; a.click(); };
      const ca = el.querySelector('[data-act="leads.checkall"]');
      if (ca) ca.onclick = async () => { try { await post("/leads/bulk", { action: "check", ids: all.map((l) => l.id) }); toast(`Checking ${all.length} leads against their own websites…`); } catch (er) { toast(er.message, true); } };
      w.body.appendChild(el);
      if (w.data.stage === "calls") {           // the owner's call & visit sheet replaces the table
        el.querySelector(".ap-bar").style.display = "none";
        A.callsView(w, el.querySelector(".ld-wrap"));
        return;
      }
      drawTable(w, S, el);
      if (w.data.open) { const l = all.find((x) => x.id === w.data.open); if (l) drawer(w, l, el); else w.data.open = null; }
    },
    apply(ev, w) {
      if (w.el.contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;
      if (w.data.stage === "calls") return;      // the sheet refreshes itself (and on Refresh)
      const before = new Set([...w.body.querySelectorAll("tr[data-id]")].map((r) => r.dataset.id));
      Biz.ws.WM.render(w);
      if (ev.payload && ev.payload.loading && ev.phase !== "done") {
        const tb = w.body.querySelector("tbody");
        if (tb) tb.insertAdjacentHTML("afterbegin", A.skelRows(3, 6));
      }
      w.body.querySelectorAll("tr[data-id]").forEach((r) => { if (before.size && !before.has(r.dataset.id)) r.classList.add("row-in"); });
      const sel = ev.payload && ev.payload.lead;
      if (sel) { const r = w.body.querySelector(`tr[data-id="${sel}"]`); if (r) { r.classList.add("flash"); r.scrollIntoView({ block: "nearest" }); } }
    },
    view() { return null; },
  });

  function bulkBar(w, el) {
    const slot = el.querySelector(".ld-bulk-slot");
    const ids = [...w.data.selIds];
    if (!ids.length) { slot.innerHTML = ""; return; }
    slot.innerHTML = "";
    const bar = h(`<div class="ld-bulk"><b>${ids.length} selected</b>
      <select class="field"><option value="">Move to…</option>${STAGES.map(([k, n]) => `<option value="${k}">${n}</option>`).join("")}</select>
      <button class="btn sm" data-b="check">${icon("check", "sm")}Check websites</button>
      <button class="btn sm" data-b="draft">${icon("mail", "sm")}Draft emails</button>
      <button class="btn sm btn-ghost" data-b="delete">${icon("trash", "sm")}Delete</button>
      <span class="flex"></span><button class="ib" data-b="clear" title="Clear selection">${icon("x", "sm")}</button></div>`);
    const run = async (action, extra = {}) => {
      try {
        await post("/leads/bulk", { action, ids, ...extra });
        toast({ check: `Checking ${ids.length} leads…`, draft: "Canto will draft the emails next — each waits for your OK", delete: `Deleted ${ids.length} leads`, stage: "Moved" }[action]);
        if (action === "delete") Biz.state.leads = (Biz.state.leads || []).filter((l) => !w.data.selIds.has(l.id));
        if (action === "stage") (Biz.state.leads || []).forEach((l) => { if (w.data.selIds.has(l.id)) l.stage = extra.stage; });
        w.data.selIds.clear();
        Biz.ws.WM.render(w);
      } catch (e) { toast(e.message, true); }
    };
    bar.querySelector("select").onchange = (e) => e.target.value && run("stage", { stage: e.target.value });
    bar.querySelector('[data-b="check"]').onclick = () => run("check", { score: true });
    bar.querySelector('[data-b="draft"]').onclick = () => {
      const ok = ids.filter((i) => SENDABLE.has(((Biz.state.leads || []).find((l) => l.id === i) || {}).email_conf));
      if (!ok.length) return toast("None of these has an address Canto can email yet — check their websites first", true);
      run("draft");
    };
    bar.querySelector('[data-b="delete"]').onclick = () => confirm(`Delete ${ids.length} leads? This can't be undone.`) && run("delete");
    bar.querySelector('[data-b="clear"]').onclick = () => { w.data.selIds.clear(); Biz.ws.WM.render(w); };
    slot.appendChild(bar);
  }

  function drawTable(w, S, el) {
    const box = el.querySelector(".lead-scroll");
    const rows = visible(S, w);
    bulkBar(w, el);
    if (!(S.leads || []).length) {
      box.innerHTML = A.empty("target", "No leads yet", "Canto finds people and businesses who could genuinely buy, checks each one against their own website, and explains why each one fits.",
        `<button class="btn btn-primary sm" id="lf">${icon("target", "sm")}Find leads</button><button class="btn sm" id="li">${icon("upload", "sm")}Import a list</button>`);
      box.querySelector("#lf").onclick = (e) => { e.stopPropagation(); findBox(e.currentTarget); };
      box.querySelector("#li").onclick = () => importCsv();
      return;
    }
    if (!rows.length) { box.innerHTML = A.empty("filter", "Nothing here", "No leads match this filter."); return; }
    const allOn = rows.every((l) => w.data.selIds.has(l.id));
    box.innerHTML = `<table class="tbl ld-tbl"><thead><tr><th class="ck"><input type="checkbox" ${allOn ? "checked" : ""} title="Select all"></th><th>Name</th><th>Email</th><th>Fit</th><th>Stage</th><th>Found</th><th>Last activity</th></tr></thead><tbody></tbody></table>`;
    box.querySelector("thead input").onchange = (e) => { rows.forEach((l) => e.target.checked ? w.data.selIds.add(l.id) : w.data.selIds.delete(l.id)); drawTable(w, S, el); };
    const tb = box.querySelector("tbody");
    for (const l of rows) {
      const [cl, cc, ct] = CONF[l.email_conf || "unknown"] || CONF.unknown;
      const last = (l.timeline || []).slice(-1)[0];
      const tr = h(`<table><tr data-id="${esc(l.id)}" class="${w.data.open === l.id ? "on" : ""}">
        <td class="ck"><input type="checkbox" ${w.data.selIds.has(l.id) ? "checked" : ""}></td>
        <td><div class="who">${letter(l.name || l.company)}<div><b>${esc(l.name || l.company)}</b><small>${esc([l.role, l.company !== l.name ? l.company : "", l.location].filter(Boolean).join(" · "))}</small></div></div></td>
        <td><div class="ld-email"><span class="t">${esc(l.email || "—")}</span><span class="chip ${cc}" title="${esc(ct)}">${cl}</span></div></td>
        <td><span class="fit" title="${esc(l.fit_why || "")}"><span class="bar"><i style="width:${l.fit || 0}%"></i></span>${l.fit || 0}</span></td>
        <td><span class="chip ${STAGE_CHIP[l.stage] || ""}">${esc(stageName(l.stage))}</span></td>
        <td>${l.source_url ? `<span class="ld-src">${SEARCHY.test(l.source_url) ? icon("search", "sm") : `<img src="${favicon(l.source_url)}" alt="">`}${esc(srcLabel(l))}</span>` : `<span class="ld-src">${esc(l.source || "")}</span>`}</td>
        <td class="ld-last">${last ? `${esc(last.text.slice(0, 48))}<small>${ago(last.ts)} ago</small>` : `<small>${ago(l.created || l.updated)} ago</small>`}</td>
      </tr></table>`).querySelector("tr");
      const ck = tr.querySelector(".ck input");
      ck.onclick = (e) => e.stopPropagation();
      ck.onchange = () => { ck.checked ? w.data.selIds.add(l.id) : w.data.selIds.delete(l.id); bulkBar(w, el); };
      tr.onclick = () => { w.data.open = l.id; el.querySelectorAll("tr.on").forEach((r) => r.classList.remove("on")); tr.classList.add("on"); drawer(w, l, el); };
      tb.appendChild(tr);
    }
  }

  function drawer(w, l, el) {
    const slot = el.querySelector(".ld-drawer-slot");
    const [cl, cc, ct] = CONF[l.email_conf || "unknown"] || CONF.unknown;
    const facts = l.facts || [];
    const socials = facts.filter((f) => SOC[f.k]);
    const people = facts.filter((f) => f.k === "Person");
    const phone = facts.find((f) => f.k === "Phone");
    const about = facts.find((f) => f.k === "About");
    const otherEmails = facts.filter((f) => f.k === "Email" && f.v !== l.email);
    const mails = ((Biz.state && Biz.state.mail) || []).filter((m) => m.lead === l.id).sort((a, b) => (a.ts || a.created || 0) - (b.ts || b.created || 0));
    const tl = (l.timeline || []).slice().reverse();
    const site = l.website || "";
    slot.innerHTML = "";
    const d = h(`<aside class="ld-drawer">
      <div class="ld-dh">${letter(l.name || l.company).replace("av-letter", `av-letter" style="width:42px;height:42px;font-size:16px;--al:${Biz.colorFor(l.name || l.company)}`)}
        <div style="flex:1;min-width:0"><b>${esc(l.name || l.company)}</b><small>${esc([l.role, l.company !== l.name ? l.company : "", l.location].filter(Boolean).join(" · "))}</small></div>
        <button class="ib" data-x title="Close">${icon("x", "sm")}</button></div>
      <div class="ld-acts">
        <select class="field ld-stage">${STAGES.map(([k, n]) => `<option value="${k}" ${k === (l.stage || "new") ? "selected" : ""}>${n}</option>`).join("")}</select>
        <button class="btn sm" data-check>${icon("check", "sm")}Check website</button>
        <button class="btn sm btn-primary" data-draft ${SENDABLE.has(l.email_conf) ? "" : "disabled title=\"Needs an address printed on their site, verified, or from your list\""}>${icon("mail", "sm")}Draft email</button>
        <button class="ib" data-more title="More">${icon("more", "sm")}</button>
      </div>
      <div class="ld-dbody">
        <div class="why-box">${icon("target", "sm")}<div><b>Why Canto thinks they fit · ${l.fit || 0}/100</b><div>${esc(l.fit_why || "Not scored yet.")}</div></div></div>
        <h5>Contact</h5>
        <div class="ld-row">${icon("mail", "sm")}<div><input class="ld-in" data-email value="${esc(l.email || "")}" placeholder="Add an email you know"><small><span class="chip ${cc}" title="${esc(ct)}">${cl}</span>${l.email_src ? ` · <a href="${esc(l.email_src)}" target="_blank" rel="noopener">where it's printed</a>` : ""}</small></div></div>
        ${otherEmails.length ? `<div class="ld-row">${icon("users", "sm")}<div>${otherEmails.slice(0, 4).map((f) => `<button class="ld-alt" data-use="${esc(f.v)}" title="Use this address">${esc(f.v)}</button>`).join("")}<small>Other addresses on their site</small></div></div>` : ""}
        ${phone ? `<div class="ld-row">${icon("chat", "sm")}<div><a href="tel:${esc(phone.v)}">${esc(phone.v)}</a><small>Phone · <a href="${esc(phone.src)}" target="_blank" rel="noopener">source</a></small></div></div>` : ""}
        ${site ? `<div class="ld-row">${icon("globe", "sm")}<div><a href="${esc(site)}" target="_blank" rel="noopener">${esc(host(site))}</a><small>Website</small></div></div>` : ""}
        ${socials.length ? `<div class="ld-soc">${socials.slice(0, 6).map((f) => `<a href="${esc(f.v)}" target="_blank" rel="noopener" title="${esc(f.k)}">${A.netBadge(SOC[f.k], 26)}</a>`).join("")}</div>` : ""}
        ${about ? `<h5>About</h5><p class="ld-about">${esc(about.v)} <a href="${esc(about.src)}" target="_blank" rel="noopener">source</a></p>` : ""}
        ${people.length ? `<h5>People on their site</h5>${people.map((f) => `<div class="ld-person">${letter(f.v)}<span>${esc(f.v)}</span></div>`).join("")}` : ""}
        <h5>Where Canto found them</h5>
        <div class="ld-row">${l.source_url ? `<img src="${favicon(l.source_url)}" alt="" width="16" height="16">` : icon("info", "sm")}<div>${l.source_url ? `<a href="${esc(l.source_url)}" target="_blank" rel="noopener">${esc(l.source || host(l.source_url))}</a>` : esc(l.source || "—")}<small>${l.checked ? `Checked ${ago(l.checked)} ago` : "Not checked against their website yet"}</small></div></div>
        ${mails.length ? `<h5>Emails</h5>${mails.map((m) => `<div class="ld-mail ${m.folder === "replies" ? "in" : ""}"><b>${esc(m.subject || "(no subject)")}</b><small>${esc({ replies: "They replied", sent: "Sent", waiting: "Waiting for your OK", declined: "Declined" }[m.folder] || m.folder)} · ${ago(m.ts || m.created)} ago</small><p>${esc((m.body || "").slice(0, 220))}</p></div>`).join("")}` : ""}
        <h5>Notes</h5>
        <textarea class="field ld-notes" rows="3" placeholder="Anything Canto should know about them">${esc(l.notes || "")}</textarea>
        ${tl.length ? `<h5>Timeline</h5><div class="ld-tl">${tl.map((t) => `<div class="ld-tli ${esc(t.kind || "")}"><i></i><div>${esc(t.text)}<small>${ago(t.ts)} ago</small></div></div>`).join("")}</div>` : ""}
      </div></aside>`);
    d.querySelector("[data-x]").onclick = () => { w.data.open = null; slot.innerHTML = ""; el.querySelectorAll("tr.on").forEach((r) => r.classList.remove("on")); };
    d.querySelector(".ld-stage").onchange = async (e) => { try { await post(`/leads/${l.id}`, { stage: e.target.value }); l.stage = e.target.value; toast(`Moved to ${stageName(l.stage)}`); } catch (er) { toast(er.message, true); } };
    d.querySelector("[data-email]").onchange = async (e) => { try { await post(`/leads/${l.id}`, { email: e.target.value.trim() }); toast("Saved — marked as from your list"); } catch (er) { toast(er.message, true); } };
    d.querySelector(".ld-notes").onchange = async (e) => { try { await post(`/leads/${l.id}`, { notes: e.target.value }); l.notes = e.target.value; } catch (er) { toast(er.message, true); } };
    d.querySelectorAll("[data-use]").forEach((b) => (b.onclick = async () => {
      try { await post(`/leads/${l.id}/check`); } catch { /* the check below says what happened */ }
      try { await post(`/leads/${l.id}`, { email: b.dataset.use }); toast(`Using ${b.dataset.use}`); } catch (er) { toast(er.message, true); }
    }));
    d.querySelector("[data-check]").onclick = async (e) => {
      const b = e.currentTarget; b.disabled = true; b.innerHTML = `<span class="spin"></span>Checking…`;
      try {
        const r = await post(`/leads/${l.id}/check`);
        if (r && r.lead) { const i = (Biz.state.leads || []).findIndex((x) => x.id === l.id); if (i >= 0) Biz.state.leads[i] = r.lead; toast((r.lead.timeline || []).slice(-1)[0]?.text || "Checked"); drawer(w, r.lead, el); }
      } catch (er) { toast(er.message, true); b.disabled = false; b.innerHTML = `${icon("check", "sm")}Check website`; }
    };
    d.querySelector("[data-draft]").onclick = async () => { try { await post("/leads/bulk", { action: "draft", ids: [l.id] }); toast("Canto will draft it next — it waits for your OK in Mail"); } catch (er) { toast(er.message, true); } };
    d.querySelector("[data-more]").onclick = (e) => {
      e.stopPropagation();
      Biz.menu(e.currentTarget, [
        ...(site ? [{ label: "Open their website", icon: "external", run: () => window.open(site, "_blank", "noopener") }] : []),
        { label: "Delete lead", icon: "trash", run: async () => { if (!confirm(`Delete ${l.name}?`)) return; try { await del(`/leads/${l.id}`); Biz.state.leads = (Biz.state.leads || []).filter((x) => x.id !== l.id); w.data.open = null; Biz.ws.WM.render(w); } catch (er) { toast(er.message, true); } } },
      ], { alignRight: true });
    };
    slot.appendChild(d);
    Biz.hydrate(d);
  }

  function findBox(anchor) {
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("bd-pop");
    const plan = ((Biz.state && Biz.state.business) || {}).plan || {};
    m.innerHTML = `<h4>Find leads</h4><p class="bd-hint" style="white-space:normal">Canto searches the web and maps, adds real people and businesses with the page it found each on, then checks every one against their own website.</p>
      <label class="ld-lbl">Who</label><input class="field" data-who placeholder="${esc(plan.audience ? String(plan.audience).slice(0, 60) : "e.g. nursing agencies, gym owners, wedding planners")}">
      <label class="ld-lbl">Where</label><input class="field" data-where placeholder="e.g. Manchester, UK (optional)">
      <label class="ld-lbl">How many</label><select class="field" data-n>${[10, 15, 25, 40].map((n) => `<option ${n === 15 ? "selected" : ""}>${n}</option>`).join("")}</select>
      <div class="bd-row"><span></span><button class="btn btn-primary btn-sm">${icon("target", "sm")}Find them</button></div>`;
    m.onclick = (e) => e.stopPropagation();
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 8)) + "px";
    m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8) + "px";
    const go = async () => {
      const who = m.querySelector("[data-who]").value.trim() || String(plan.audience || "").trim();
      if (who.length < 3) return toast("Say who Canto should look for", true);
      try { await post("/leads/find", { who, where: m.querySelector("[data-where]").value.trim(), count: +m.querySelector("[data-n]").value }); Biz.closeMenu(); toast("Canto will look for them next"); }
      catch (e) { toast(e.message, true); }
    };
    m.querySelector(".btn").onclick = go;
    m.querySelectorAll("input").forEach((i) => (i.onkeydown = (e) => { if (e.key === "Enter") go(); }));
    setTimeout(() => m.querySelector("[data-who]").focus(), 30);
  }

  function importCsv() {
    const inp = document.createElement("input");
    inp.type = "file"; inp.accept = ".csv,text/csv,.txt";
    inp.onchange = async () => {
      const f = inp.files[0]; if (!f) return;
      if (f.size > 3_000_000) return toast("That file is too big (3 MB max)", true);
      const text = await f.text();
      try {
        const r = await post("/leads/import", { csv: text, name: f.name });
        toast(`Imported ${r.added || 0} lead${r.added === 1 ? "" : "s"}${r.skipped ? ` (${r.skipped} already here)` : ""} — Canto is checking and scoring them`);
      } catch (e) { toast(e.message, true); }
    };
    inp.click();
  }
})();
