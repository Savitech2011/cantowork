/* Settings — how Canto works: approvals, work hours, helpers, email pace,
   connected accounts and the business profile. Money, payments, creating
   accounts and deleting things are always the owner's call. */
(function () {
  const { h, esc, icon } = Biz;
  const A = BizApps;
  const POLICY = [
    ["email_new", "Email new people", "First emails to potential customers"],
    ["followup", "Follow-ups", "Only to people who haven't replied"],
    ["reply", "Reply to customers", "Answers to emails and messages"],
    ["social_post", "Publish social posts", "On your connected accounts"],
    ["site_publish", "Publish website changes", "To your own Vercel"],
  ];
  const ALWAYS = ["Spending money (ad budgets, paid tools)", "Setting up payments and refunds", "Creating accounts in your name", "Deleting your website or business"];
  const CONN = [
    ["Email", ["gmail", "outlook"]], ["Website", ["vercel"]],
    ["Social", ["instagram", "facebook", "linkedin", "twitter", "tiktok", "youtube"]],
    ["Ads", ["metaads", "googleads"]], ["Payments", ["stripe"]],
  ];

  A.register("settings", {
    setView(w, v) { w.data.tab = v; },
    render(w, S) {
      const b = S.business || {};
      const pol = b.policy || {}, set = b.settings || {}, wh = set.work_hours || {};
      const conn = S.connections || {};
      const tab = w.data.tab || "approvals";
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side" style="width:170px">
          ${[["approvals", "Approvals", "shield"], ["hours", "Work hours", "clock"], ["helpers", "Helpers & pace", "users"], ["accounts", "Connected accounts", "plug"], ["revenue", "Revenue", "dollar"], ["business", "Business", "briefcase"]]
            .map(([k, n, ic]) => `<button class="nav-i ${k === tab ? "on" : ""}" data-t="${k}">${icon(ic, "sm")}${n}</button>`).join("")}
        </div>
        <div class="ap-main"><div class="ap-scroll" data-p></div></div></div>`);
      el.querySelectorAll("[data-t]").forEach((x) => (x.onclick = () => { w.data.tab = x.dataset.t; Biz.ws.WM.render(w); }));
      const p = el.querySelector("[data-p]");
      if (tab === "approvals") {
        p.innerHTML = `<div class="set-sec"><h4>What Canto may do without asking</h4><p>Off means Canto drafts it and waits for your OK under Approvals. On means Canto does it on its own and tells you.</p>
          ${POLICY.map(([k, n, s]) => `<div class="set-row"><div class="t">${n}<small>${s}</small></div><button class="switch ${pol[k] === "on_his_own" ? "on" : ""}" data-pol="${k}" role="switch" aria-checked="${pol[k] === "on_his_own"}" aria-label="${n}"></button></div>`).join("")}</div>
          <div class="set-sec"><h4>Email pace</h4><p>Slow and steady protects your Gmail from being marked as spam.</p>
          <div class="set-row"><div class="t">New emails a day<small>Cold emails to new people. Over the limit they're scheduled for the next morning.</small></div><input class="field" type="number" min="1" max="200" data-mail="daily_new" value="${esc(set.daily_new || 20)}" style="width:84px"></div>
          <div class="set-row"><div class="t">Follow up after<small>Days with no reply before Canto drafts a follow-up (an out-of-office doesn't count as a reply).</small></div><input class="field" type="number" min="1" max="30" data-mail="followup_days" value="${esc(set.followup_days || 4)}" style="width:84px"></div>
          <div class="set-row"><div class="t">Follow-ups per person<small>0 turns follow-ups off.</small></div><input class="field" type="number" min="0" max="3" data-mail="followups_max" value="${esc(set.followups_max ?? 1)}" style="width:84px"></div></div>
          <div class="set-sec"><h4>Always asks you</h4><p>These never happen without your OK, whatever the switches say.</p>
          ${ALWAYS.map((x) => `<div class="set-row"><div class="t">${x}</div><span class="chip">${icon("lock", "sm")}Always yours</span></div>`).join("")}</div>`;
        p.querySelectorAll("[data-mail]").forEach((inp) => (inp.onchange = () => save({ settings: { [inp.dataset.mail]: Math.max(+inp.min, Math.min(+inp.max, parseInt(inp.value, 10) || 0)) } })));
        p.querySelectorAll("[data-pol]").forEach((sw) => (sw.onclick = () => {
          const on = !sw.classList.contains("on");
          sw.classList.toggle("on", on);
          pol[sw.dataset.pol] = on ? "on_his_own" : "ask_first";
          save({ policy: { [sw.dataset.pol]: pol[sw.dataset.pol] } });
        }));
      } else if (tab === "hours") {
        const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], on = wh.days || [0, 1, 2, 3, 4];
        p.innerHTML = `<div class="set-sec"><h4>Work hours</h4><p>Canto only starts new work inside these hours. Replies and scheduled posts still go out on time.</p>
          <div class="set-row"><div class="t">Keep to work hours<small>Off means Canto works whenever there's something useful to do.</small></div><button class="switch ${wh.on ? "on" : ""}" data-wh></button></div>
          <div class="set-row"><div class="t">Hours</div><input class="field" type="time" value="${esc(wh.start || "09:00")}" data-s> <span class="muted">to</span> <input class="field" type="time" value="${esc(wh.end || "18:00")}" data-e></div>
          <div class="set-row"><div class="t">Days</div><div class="seg">${days.map((d, i) => `<button class="${on.includes(i) ? "on" : ""}" data-d="${i}">${d}</button>`).join("")}</div></div></div>
          <div class="set-sec"><h4>When CantoWork is closed</h4><p>Canto keeps working while CantoWork runs in the background. If you quit CantoWork, Windows wakes it during work hours to carry on. Canto can't work while your PC is switched off.</p></div>`;
        const commit = () => { wh.days = [...p.querySelectorAll("[data-d].on")].map((x) => +x.dataset.d); wh.start = p.querySelector("[data-s]").value; wh.end = p.querySelector("[data-e]").value; save({ settings: { work_hours: wh } }); };
        p.querySelector("[data-wh]").onclick = (e) => { wh.on = !wh.on; e.currentTarget.classList.toggle("on", wh.on); commit(); };
        p.querySelectorAll("[data-d]").forEach((x) => (x.onclick = () => { x.classList.toggle("on"); commit(); }));
        p.querySelector("[data-s]").onchange = commit; p.querySelector("[data-e]").onchange = commit;
      } else if (tab === "helpers") {
        p.innerHTML = `<div class="set-sec"><h4>Helpers</h4><p>For big jobs Canto can bring in short-term helpers (for example, one researching leads while Canto writes the website). Helpers can draft but never send, post or spend.</p>
          <div class="set-row"><div class="t">Helpers at once<small>More helpers finish faster but use more of your AI provider quota.</small></div>
          <select class="field" data-mw>${[0, 1, 2, 3, 4, 5].map((n) => `<option ${n === (set.max_workers ?? 3) ? "selected" : ""} value="${n}">${n === 0 ? "None" : n}</option>`).join("")}</select></div></div>
          <div class="set-sec"><h4>Email pace</h4><p>New cold emails per day from your account. Starting low protects your Gmail's reputation; raise it slowly.</p>
          <div class="set-row"><div class="t">New emails a day</div><select class="field" data-de>${[5, 10, 20, 30, 40, 50].map((n) => `<option ${n === (set.daily_new_emails ?? 20) ? "selected" : ""}>${n}</option>`).join("")}</select></div></div>`;
        p.querySelector("[data-mw]").onchange = (e) => save({ settings: { max_workers: +e.target.value } });
        p.querySelector("[data-de]").onchange = (e) => save({ settings: { daily_new_emails: +e.target.value } });
      } else if (tab === "accounts") {
        p.innerHTML = `<div class="set-sec"><h4>Connected accounts</h4><p>Canto uses your own accounts through CantoWork Plugins. Every cost — ads, hosting, paid tools — is billed by that service to you.</p>
          ${CONN.map(([g, slugs]) => `<div class="nav-h" style="padding-left:0">${g}</div>${slugs.map((s) => `<div class="conn">${A.netBadge(s)}<div class="t">${esc((Biz.CONNECT_INFO[s] || {}).name || s)}<small>${esc((Biz.CONNECT_INFO[s] || {}).why || "")}</small></div>${conn[s] ? '<span class="chip mint">Connected</span>' : `<button class="btn sm" data-c="${s}">Connect</button>`}</div>`).join("")}`).join("")}</div>`;
        p.querySelectorAll("[data-c]").forEach((x) => (x.onclick = () => Biz.connectApp(x.dataset.c)));
      } else if (tab === "revenue") {
        revenueTab(p, w);
      } else {
        const pr = b.profile || {};
        p.innerHTML = `<div class="set-sec"><h4>Business</h4><p>What Canto knows about the business. Canto keeps this up to date as it learns.</p>
          <div class="set-row"><div style="display:flex;gap:12px;align-items:center;flex:1;min-width:0">${Biz.logoHtml(b, "width:44px;height:44px;border-radius:13px;font-size:18px")}<div class="t">Logo<small>${pr.logo ? (pr.logo_source === "website" ? "Taken from your website" : "Designed by Canto") : "No logo yet"}</small></div></div>
            <div style="display:flex;gap:6px">${b.source || pr.website ? `<button class="btn sm" data-logo="fetch">Get from website</button>` : ""}<button class="btn sm" data-logo="generate">${icon("sparkle", "sm")}Design a new one</button></div></div>
          <div class="set-row"><div class="t">Name<small>${esc(b.name || "Not named yet")}</small></div></div>
          <div class="set-row"><div class="t">What it does<small>${esc(b.tagline || pr.offer || "—")}</small></div></div>
          <div class="set-row"><div class="t">Who it's for<small>${esc(pr.audience || "—")}</small></div></div>
          <div class="set-row"><div class="t">Your name on emails<small>Cold emails must say who they're from.</small></div><input class="field" data-sn value="${esc((set.sender || {}).name || "")}" placeholder="Jane Doe" style="width:220px"></div>
          <div class="set-row"><div class="t">Business postal address<small>Required by anti-spam law (CAN-SPAM / GDPR) at the bottom of cold emails.</small></div><input class="field" data-sa value="${esc((set.sender || {}).address || "")}" placeholder="Street, city, country" style="width:260px"></div>
          <div class="set-row"><div class="t">Business phone<small>Shown on your website. Canto never makes one up.</small></div><input class="field" data-cp value="${esc((set.contact || {}).phone || "")}" placeholder="0117 000 0000" style="width:220px"></div>
          <div class="set-row"><div class="t">Business email<small>Shown on your website; the contact form sends to it.</small></div><input class="field" data-ce value="${esc((set.contact || {}).email || "")}" placeholder="hello@yourbusiness.com" style="width:260px"></div>
          <div class="set-row"><div class="t">Started from<small>${esc({ idea: "An idea", website: "A website", surprise: "Surprise me" }[b.mode] || "—")}${b.source ? ` · ${esc(b.source)}` : ""}</small></div></div></div>
          <div class="set-sec"><h4>Delete this business</h4><p>Canto stops, and the business moves to the trash folder on this PC. Your website on Vercel and your connected accounts are not touched.</p>
          <button class="btn btn-danger sm" data-del>${icon("trash", "sm")}Delete business</button></div>`;
        p.querySelector("[data-del]").onclick = () => Biz.main && Biz.main.deleteBiz();
        p.querySelectorAll("[data-logo]").forEach((btn) => (btn.onclick = async () => {
          const label = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin"></span>${btn.dataset.logo === "fetch" ? "Looking…" : "Designing…"}`;
          try { await Biz.api(`/api/biz/${Biz.bizId}/logo`, { body: { how: btn.dataset.logo }, timeout: 180000 }); Biz.toast("Logo updated"); }
          catch (e) { Biz.toast(e.message, true); btn.disabled = false; btn.innerHTML = label; }
        }));
        const saveSender = () => save({ settings: { sender: { name: p.querySelector("[data-sn]").value.trim(), address: p.querySelector("[data-sa]").value.trim() } } });
        p.querySelector("[data-sn]").onchange = saveSender; p.querySelector("[data-sa]").onchange = saveSender;
        const saveContact = () => save({ settings: { contact: { phone: p.querySelector("[data-cp]").value.trim(), email: p.querySelector("[data-ce]").value.trim() } } });
        p.querySelector("[data-cp]").onchange = saveContact; p.querySelector("[data-ce]").onchange = saveContact;
      }
      w.body.appendChild(el);
    },
  });

  /* Revenue log (core/biz/metrics.py): real sales numbers the owner records.
     Notebook and CantoWork read them; nothing here is ever estimated. */
  const money = (n, cur) => `${cur ? cur + " " : ""}${Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  async function revenueTab(p, w) {
    p.innerHTML = `<div class="set-sec"><h4>Revenue</h4><p>Loading…</p></div>`;
    let d;
    try { d = await Biz.api(`/api/biz/${Biz.bizId}/metrics`); }
    catch (e) { p.innerHTML = `<div class="set-sec"><h4>Revenue</h4><p>${esc(e.message)}</p></div>`; return; }
    const sm = d.summary || {}, cur = sm.currency || "GBP", t = sm.total || {};
    const today = new Date().toISOString().slice(0, 10);
    p.innerHTML = `<div class="set-sec"><h4>Revenue</h4><p>Record real sales so Canto, CantoWork chat and Notebook can work with your actual numbers. Nothing here is ever guessed. You can also tell CantoWork “log £420 of sales today”.</p>
        ${sm.entries ? `<div class="rev-totals"><div><small>Revenue</small><b>${money(t.revenue, cur)}</b></div><div><small>Orders</small><b>${Number(t.orders || 0).toLocaleString()}</b></div><div><small>New customers</small><b>${Number(t.customers || 0).toLocaleString()}</b></div><div><small>Costs</small><b>${money(t.costs, cur)}</b></div></div>
          <p class="faint" style="margin-top:8px">${sm.entries} entr${sm.entries === 1 ? "y" : "ies"} from ${esc(sm.first)} to ${esc(sm.last)}</p>` : `<p class="faint">No revenue recorded yet.</p>`}</div>
      <div class="set-sec"><h4>Add an entry</h4>
        <div class="rev-form">
          <label>Date<input class="field" type="date" data-m="date" value="${today}" max="${today}"></label>
          <label>Revenue<input class="field" inputmode="decimal" data-m="revenue" placeholder="0.00"></label>
          <label>Orders<input class="field" inputmode="numeric" data-m="orders" placeholder="0"></label>
          <label>New customers<input class="field" inputmode="numeric" data-m="customers" placeholder="0"></label>
          <label>Costs<input class="field" inputmode="decimal" data-m="costs" placeholder="0.00"></label>
          <label>Currency<select class="field" data-m="currency">${(d.currencies || ["GBP"]).map((c) => `<option ${c === cur ? "selected" : ""}>${c}</option>`).join("")}</select></label>
          <label class="wide">Note<input class="field" data-m="note" placeholder="Optional, e.g. market stall, first contract"></label>
        </div>
        <div style="display:flex;gap:8px;margin-top:12px"><button class="btn sm btn-primary" data-add>${icon("plus", "sm")}Add entry</button>
          <button class="btn sm" data-csv>${icon("upload", "sm")}Import CSV</button><input type="file" accept=".csv,text/csv" data-csvf hidden></div>
        <p class="faint" style="margin-top:8px;font-size:12.5px">CSV columns: date, revenue, orders, customers, costs, note (any order; “sales”, “expenses” work too).</p></div>
      ${(d.entries || []).length ? `<div class="set-sec"><h4>Entries</h4><div class="sheet"><table><tr><th>Date</th><th>Revenue</th><th>Orders</th><th>Customers</th><th>Costs</th><th>Note</th><th></th></tr>
        ${d.entries.slice(0, 200).map((r) => `<tr><td>${esc(r.date)}</td><td>${r.revenue != null ? money(r.revenue, r.currency) : "—"}</td><td>${r.orders ?? "—"}</td><td>${r.customers ?? "—"}</td><td>${r.costs != null ? money(r.costs, r.currency) : "—"}</td><td>${esc(r.note || "")}${r.source && r.source !== "owner" ? ` <span class="faint">· ${esc({ csv: "CSV", cantowork: "CantoWork" }[r.source] || r.source)}</span>` : ""}</td>
          <td><button class="ib" data-mdel="${r.id}" title="Delete">${icon("trash", "sm")}</button></td></tr>`).join("")}</table></div></div>` : ""}`;
    const again = () => { if (w.data.tab === "revenue") revenueTab(p, w); };
    p.querySelector("[data-add]").onclick = async () => {
      const body = {};
      p.querySelectorAll("[data-m]").forEach((f) => { if (f.value.trim()) body[f.dataset.m] = f.value.trim(); });
      try { await Biz.api(`/api/biz/${Biz.bizId}/metrics`, { body }); Biz.toast("Entry added"); again(); }
      catch (e) { Biz.toast(e.message, true); }
    };
    const fi = p.querySelector("[data-csvf]");
    p.querySelector("[data-csv]").onclick = () => fi.click();
    fi.onchange = async () => {
      const f = fi.files[0]; if (!f) return;
      try {
        const r = await Biz.api(`/api/biz/${Biz.bizId}/metrics/import`, { body: { csv: await f.text() } });
        Biz.toast(`Imported ${r.added} entr${r.added === 1 ? "y" : "ies"}${r.errors.length ? ` · ${r.errors.length} rows skipped` : ""}`, !!r.errors.length && !r.added);
        if (r.errors.length) console.warn("CSV rows skipped", r.errors);
        again();
      } catch (e) { Biz.toast(e.message, true); }
    };
    p.querySelectorAll("[data-mdel]").forEach((x) => (x.onclick = async () => {
      if (!confirm("Delete this entry?")) return;
      try { await Biz.api(`/api/biz/${Biz.bizId}/metrics/${x.dataset.mdel}`, { method: "DELETE" }); again(); }
      catch (e) { Biz.toast(e.message, true); }
    }));
  }

  async function save(body) {
    if (Biz.demo) { Biz.toast("Saved"); return; }
    try { await Biz.api(`/api/biz/${Biz.bizId}/settings`, { method: "PATCH", body }); Biz.toast("Saved"); }
    catch (e) { Biz.toast(e.message, true); }
  }
})();
