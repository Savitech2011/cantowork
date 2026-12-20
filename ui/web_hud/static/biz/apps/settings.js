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
    ["shopify_copy", "Rewrite product text", "Titles, descriptions and search text in your Shopify store (undo any time)"],
  ];
  const ALWAYS = ["Spending money (ad budgets, paid tools)", "Store prices and discount codes", "New products, publishing, stock and shipping in your store", "Setting up payments and refunds", "Creating accounts in your name", "Deleting your website or business"];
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
          ${[["approvals", "Approvals", "shield"], ["hours", "Work hours", "clock"], ["helpers", "Helpers & pace", "users"], ["accounts", "Connected accounts", "plug"], ["revenue", "Revenue", "dollar"], ["store", "Shopify store", "box"], ["business", "Business", "briefcase"]]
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
      } else if (tab === "store") {
        storeTab(p, w);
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

  /* Shopify store (core/shopify/): link a store, approve on Shopify's own page,
     then Canto reads products, stock and the last 60 days of orders. Phase 1
     never changes the store. */
  let storePoll = 0;
  async function storeTab(p, w) {
    const mine = ++storePoll;
    const head = `<div class="set-sec"><h4>Shopify store</h4><p>Connect your Shopify store and Canto can see your products, stock and orders, report your sales and spot what needs doing. Real order totals also fill your Revenue log. For now Canto only reads the store; changes come later and will always ask you first.</p>`;
    if (Biz.demo) { p.innerHTML = head + `<p class="faint">Connect Shopify in the real app.</p></div>`; return; }
    p.innerHTML = head + `<p class="faint">Loading…</p></div>`;
    let d;
    try { d = await Biz.api(`/api/biz/${Biz.bizId}/shopify`, { timeout: 30000 }); }
    catch (e) { p.innerHTML = head + `<p>${esc(e.message)}</p></div>`; return; }
    if (mine !== storePoll || w.data.tab !== "store") return;
    const again = () => { if (w.data.tab === "store") storeTab(p, w); };
    if (!d.shop) {
      p.innerHTML = head + `<div class="set-row"><div class="t">Store address<small>Find it in Shopify admin › Settings › Domains. It ends in .myshopify.com.</small></div>
          <input class="field" data-shop placeholder="your-store.myshopify.com" style="width:260px"></div>
        <div style="display:flex;gap:8px;margin-top:12px"><button class="btn sm btn-primary" data-go>${icon("plug", "sm")}Connect Shopify</button></div>
        <p class="faint" style="margin-top:10px;font-size:12.5px">Shopify opens in your browser and shows exactly what CantoWork asks for. You approve it there. CantoWork never sees your Shopify password, and the store's key stays on CantoWork's server, not on this PC.</p></div>`;
      const go = p.querySelector("[data-go]"), inp = p.querySelector("[data-shop]");
      inp.onkeydown = (e) => { if (e.key === "Enter") go.click(); };
      go.onclick = async () => {
        if (!inp.value.trim()) { inp.focus(); return; }
        go.disabled = true; go.innerHTML = `<span class="spin"></span>Opening Shopify…`;
        try {
          const r = await Biz.api(`/api/biz/${Biz.bizId}/shopify/connect`, { body: { shop: inp.value.trim() }, timeout: 30000 });
          if (r.connected) { Biz.toast("Already connected. Syncing…"); await syncNow(); }
          else Biz.toast("Approve CantoWork in the Shopify tab that just opened. This page updates when you're done.");
          again();
        } catch (e) { Biz.toast(e.message, true); go.disabled = false; go.innerHTML = `${icon("plug", "sm")}Connect Shopify`; }
      };
      return;
    }
    if (!d.connected) {
      p.innerHTML = head + `<div class="conn"><div class="t">${esc(d.shop)}<small>${d.error ? esc(d.error) : "Waiting for you to approve CantoWork in Shopify…"}</small></div><span class="chip">${d.error ? "Not connected" : `<span class="spin"></span>Waiting`}</span></div>
        <div style="display:flex;gap:8px;margin-top:12px"><button class="btn sm" data-reopen>${icon("external", "sm")}Open Shopify again</button><button class="btn sm" data-cancel>Use a different store</button></div></div>`;
      p.querySelector("[data-reopen]").onclick = async () => {
        try { await Biz.api(`/api/biz/${Biz.bizId}/shopify/connect`, { body: { shop: d.shop }, timeout: 30000 }); Biz.toast("Shopify opened in your browser"); }
        catch (e) { Biz.toast(e.message, true); }
      };
      p.querySelector("[data-cancel]").onclick = async () => { await Biz.api(`/api/biz/${Biz.bizId}/shopify/disconnect`, { body: {} }).catch(() => {}); again(); };
      // poll until the owner approves (up to ~5 minutes on this tab)
      for (let i = 0; i < 75; i++) {
        await new Promise((r) => setTimeout(r, 4000));
        if (mine !== storePoll || w.data.tab !== "store") return;
        let s; try { s = await Biz.api(`/api/biz/${Biz.bizId}/shopify`, { timeout: 30000 }); } catch { continue; }
        if (s.connected) { Biz.toast("Shopify connected. Syncing your store…"); await syncNow(); again(); return; }
      }
      return;
    }
    const sm = d.summary || {}, cur = sm.currency || "USD", l7 = sm.last_7 || {}, l30 = sm.last_30 || {};
    const list = (rows, fn) => rows && rows.length ? `<div class="sheet"><table>${rows.map(fn).join("")}</table></div>` : `<p class="faint">None.</p>`;
    p.innerHTML = head + `<div class="conn"><div class="t">${esc(d.name || d.shop)}<small>${esc(d.shop)} · ${d.last_sync ? `synced ${Biz.ago(d.last_sync)} ago` : "not synced yet"}${d.syncing ? " · syncing now" : ""}</small></div><span class="chip mint">Connected</span></div>
        ${d.error ? `<p style="color:var(--danger,#c0392b);font-size:13px">${esc(d.error)}</p>` : ""}
        ${sm.products != null ? `<div class="rev-totals"><div><small>Last 7 days</small><b>${money(l7.revenue, cur)}</b><small>${l7.orders || 0} orders</small></div><div><small>Last 30 days</small><b>${money(l30.revenue, cur)}</b><small>${l30.orders || 0} orders</small></div><div><small>Products</small><b>${sm.active}</b><small>${sm.draft} drafts</small></div><div><small>To ship</small><b>${sm.unshipped_count || 0}</b><small>${sm.low_stock_count || 0} low on stock</small></div></div>
          ${sm.test_orders_counted ? `<p class="faint" style="margin-top:8px;font-size:12.5px">Development store: test orders count as sales here.</p>` : ""}` : ""}
        <div style="display:flex;gap:8px;margin-top:12px"><button class="btn sm btn-primary" data-sync>${icon("refresh", "sm")}Sync now</button><button class="btn sm" data-off>Disconnect</button></div></div>
      ${sm.products != null ? `<div class="set-sec"><h4>Best sellers, last 30 days</h4>${list(sm.top_30, (t) => `<tr><td>${esc(t.title)}</td><td>${t.qty} sold</td><td>${money(t.revenue, cur)}</td></tr>`)}</div>
      <div class="set-sec"><h4>Low on stock</h4>${list(sm.low_stock, (x) => `<tr><td>${esc(x.product)}${x.variant ? ` <span class="faint">· ${esc(x.variant)}</span>` : ""}</td><td>${x.stock} left</td></tr>`)}</div>
      <div class="set-sec"><h4>Paid orders waiting to ship</h4>${list(sm.unshipped, (o) => `<tr><td>${esc(o.name)}</td><td>${esc((o.created_at || "").slice(0, 10))}</td><td>${money(o.total, cur)}</td></tr>`)}</div>
      <div class="set-sec"><h4>Shoppers</h4><p>${d.customers_error ? esc(d.customers_error)
        : sm.checkouts ? `${sm.checkouts.count} abandoned checkout${sm.checkouts.count === 1 ? "" : "s"} in the last 7 days; ${sm.checkouts.emailable} can be followed up (they agreed to marketing email).`
        : "Not read yet — Sync now."}</p>
        <p class="faint" style="font-size:12.5px">CantoWork reads shoppers' names and emails only, never addresses or phone numbers. It keeps abandoned checkouts for 30 days, deletes them when you disconnect or when Shopify asks, and every email to a shopper waits for your OK.</p></div>` : ""}
      <div class="set-sec"><h4>Store automations</h4><p>Ready-made automations that watch the store for you. Each one appears on the Automations page, where you can change it, pause it or run it in the cloud with the PC off. They never change the store.${(d.events_refused || []).length ? ` <br><span style="color:var(--danger,#c0392b)">Shopify isn't sending these events yet: ${esc(d.events_refused.join(", "))}.</span>` : ""}</p>
        <div data-presets><p class="faint">Loading…</p></div></div>`;
    (async () => {
      const box = p.querySelector("[data-presets]");
      let r; try { r = await Biz.api(`/api/biz/${Biz.bizId}/shopify/automations`); } catch (e) { box.innerHTML = `<p class="faint">${esc(e.message)}</p>`; return; }
      box.innerHTML = (r.presets || []).map((x) => `<div class="set-row"><div class="t">${esc(x.name)}<small>${esc(x.description)}</small></div>
        ${x.task_id ? `<span class="chip mint">Added</span>` : `<button class="btn sm" data-preset="${esc(x.key)}">${icon("plus", "sm")}Add</button>`}</div>`).join("");
      box.querySelectorAll("[data-preset]").forEach((b) => (b.onclick = async () => {
        b.disabled = true;
        try { await Biz.api(`/api/biz/${Biz.bizId}/shopify/automations`, { body: { preset: b.dataset.preset } }); Biz.toast("Added. You'll find it on the Automations page."); b.outerHTML = `<span class="chip mint">Added</span>`; }
        catch (e) { Biz.toast(e.message, true); b.disabled = false; }
      }));
    })();
    p.querySelector("[data-sync]").onclick = async (e) => {
      const b = e.currentTarget; b.disabled = true; b.innerHTML = `<span class="spin"></span>Syncing…`;
      await syncNow(); again();
    };
    p.querySelector("[data-off]").onclick = async () => {
      if (!confirm("Disconnect this Shopify store? CantoWork forgets its key and removes the synced copy and its Revenue log days. The store itself is not changed.")) return;
      try { await Biz.api(`/api/biz/${Biz.bizId}/shopify/disconnect`, { body: {} }); Biz.toast("Disconnected"); again(); }
      catch (e) { Biz.toast(e.message, true); }
    };
  }
  async function syncNow() {
    try {
      const r = await Biz.api(`/api/biz/${Biz.bizId}/shopify/sync`, { body: {}, timeout: 240000 });
      const s = r.summary || {};
      Biz.toast(`Synced ${s.products} products and ${s.orders_synced} orders`);
    } catch (e) { Biz.toast(e.message, true); }
  }

  async function save(body) {
    if (Biz.demo) { Biz.toast("Saved"); return; }
    try { await Biz.api(`/api/biz/${Biz.bizId}/settings`, { method: "PATCH", body }); Biz.toast("Saved"); }
    catch (e) { Biz.toast(e.message, true); }
  }
})();
