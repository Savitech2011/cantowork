/* Ads — campaigns on the owner's own ad accounts (Meta, Google Ads), billed
   by those networks to the owner. Canto drafts; the owner edits words,
   picture, audience and budget, sees a live preview, and approves the exact
   total before anything is spent (the total is sent as a hard lifetime cap).
   Without a connected account: export a pack and run it yourself. */
(function () {
  const { h, esc, icon, money, api, toast, ago } = Biz;
  const A = BizApps;
  const ST = { draft: ["Draft", ""], waiting: ["Needs your OK", "amber"], running: ["Running", "mint"], paused: ["Paused", ""], ended: ["Ended", ""] };
  const PN = { metaads: "Meta (Facebook & Instagram)", googleads: "Google Ads" };
  const LIM = { metaads: { headline: 40, text: 125 }, googleads: { headline: 30, text: 90 } };
  const CTA = [["LEARN_MORE", "Learn more"], ["SIGN_UP", "Sign up"], ["ORDER_NOW", "Order now"], ["CONTACT_US", "Contact us"], ["BOOK_NOW", "Book now"], ["GET_QUOTE", "Get quote"]];
  const ctaName = (k) => (CTA.find((c) => c[0] === k) || CTA[0])[1];
  const req = (path, opts) => api(`/api/biz/${Biz.bizId}${path}`, { timeout: 60000, ...opts });

  A.register("ads", {
    badge(S) { return (S.campaigns || []).filter((c) => c.status === "waiting").length; },
    render(w, S) {
      const cs = S.campaigns || [];
      const conn = S.connections || {};
      const cur = cs.find((c) => c.id === w.data.sel) || cs[0];
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side ad-side" style="width:250px">
          <button class="btn btn-primary sm so-new" data-new>${icon("plus", "sm")}New campaign</button>
          <div class="ad-list">${cs.length ? cs.map((c) => { const [sn, sc] = ST[c.status] || ST.draft; return `<button class="so-item ${c === cur ? "on" : ""}" data-c="${esc(c.id)}">
            <span class="so-th" style="${(c.creative || {}).image ? `background-image:url('${esc(c.creative.image)}')` : ""}">${(c.creative || {}).image ? "" : icon("megaphone", "sm")}</span>
            <span class="so-it"><span class="so-it1">${A.netBadge(c.platform, 16)}<b>${esc(c.name)}</b></span><span class="chip ${sc}">${sn}${c.status === "running" && (c.stats || {}).spent != null ? " · " + money(c.stats.spent, c.currency) + " spent" : ""}</span></span></button>`; }).join("")
            : `<p class="faint" style="padding:8px 10px;font-size:12.5px">No campaigns yet.</p>`}</div>
          <div class="nav-h">Ad accounts</div>
          ${["metaads", "googleads"].map((n) => `<div class="nav-i so-acc">${A.netBadge(n, 22)}<span>${n === "metaads" ? "Meta" : "Google Ads"}</span><span class="n">${conn[n] ? '<span class="dot-live" title="Connected"></span>' : `<button class="btn sm btn-ghost so-conn" data-connect="${n}">Connect</button>`}</span></div>`).join("")}
          <p class="so-fine">Ads are billed by Meta or Google to your own account. Nothing is spent until you approve the total, and the total is set as a hard limit.</p>
        </div>
        <div class="ap-main ad-main"></div></div>`);
      el.querySelector("[data-new]").onclick = async () => { try { const r = await req("/campaigns", { body: { platform: conn.googleads && !conn.metaads ? "googleads" : "metaads" } }); w.data.sel = r.id; } catch (e) { toast(e.message, true); } };
      el.querySelectorAll("[data-c]").forEach((b) => (b.onclick = () => { w.data.sel = b.dataset.c; Biz.ws.WM.render(w); }));
      el.querySelectorAll("[data-connect]").forEach((b) => (b.onclick = () => Biz.connectApp(b.dataset.connect)));
      const main = el.querySelector(".ad-main");
      if (cur) editor(w, main, cur, conn);
      else main.appendChild(h(A.empty("megaphone", "No campaigns yet", conn.metaads || conn.googleads
        ? "Canto drafts ads with the picture, the words and who should see them. You approve the total budget before anything is spent."
        : "Canto can draft ads now. To run them, connect your own Meta or Google Ads account — or export a pack and set it up yourself.")));
      w.body.appendChild(el);
    },
    apply(ev, w) { if (w.busy) return; if (ev.payload && ev.payload.campaign) w.data.sel = ev.payload.campaign; Biz.ws.WM.render(w); },
  });

  function preview(c) {
    const b = Biz.state.business || {};
    const cr = c.creative || {};
    const name = b.name || "Your business";
    const host = (() => { try { return new URL(cr.url).host; } catch { return (cr.url || "yourwebsite.com").replace(/^https?:\/\//, ""); } })();
    if (c.platform === "googleads") return `<div class="ad-pv ad-g"><div class="ad-gtop"><b>Sponsored</b></div>
      <div class="ad-gurl">${Biz.logoHtml(b, "width:18px;height:18px;font-size:9px;border-radius:50%")}<span>${esc(name)}<small>${esc(host)}</small></span></div>
      <div class="ad-gh" data-pv-h>${esc(cr.headline || "Your headline")}</div><div class="ad-gt" data-pv-t>${esc(cr.text || "Your ad text appears here.")}</div></div>`;
    const media = cr.image ? (cr.kind === "video" ? `<video src="${esc(cr.image)}" muted loop autoplay playsinline></video>` : `<img src="${esc(cr.image)}" alt="">`) : `<span class="pv-mut">${icon("image")}</span>`;
    return `<div class="ad-pv ad-fb"><div class="pv-row">${Biz.logoHtml(b, "width:32px;height:32px;font-size:12px;border-radius:50%")}<div><b>${esc(name)}</b><div class="pv-mut">Sponsored</div></div></div>
      <div class="pv-text" data-pv-t>${esc(cr.text || "Your ad text appears here.")}</div><div class="ad-fbmedia">${media}</div>
      <div class="ad-fbfoot"><div><small>${esc(host.toUpperCase())}</small><b data-pv-h>${esc(cr.headline || "Your headline")}</b></div><span class="ad-cta">${esc(ctaName(cr.cta))}</span></div></div>`;
  }

  function budgetLine(c) {
    const d = Number(c.daily_budget) || 0, t = Number(c.total_cap) || 0;
    if (!d || !t) return "Set a daily budget and a total cap.";
    if (d > t) return `<span class="ad-bad">The daily budget is more than the total cap.</span>`;
    const days = Math.max(1, Math.round(t / d));
    return `At most <b>${money(t, c.currency)}</b> in total — about ${days} day${days === 1 ? "" : "s"} at ${money(d, c.currency)} a day. It stops at the total.`;
  }

  function editor(w, box, c, conn) {
    const cr = c.creative || {}, au = c.audience || {}, s = c.stats || {};
    const [sn, sc] = ST[c.status] || ST.draft;
    const editable = ["draft", "waiting", "paused"].includes(c.status);
    const lim = LIM[c.platform] || LIM.metaads;
    const ro = editable ? "" : "disabled";
    box.innerHTML = "";
    const el = h(`<div class="so-ed ad-ed">
      <div class="so-card ad-form">
        <div class="so-card-h">${A.netBadge(c.platform, 22)}<input class="ad-name" data-k="name" value="${esc(c.name)}" ${ro}><span class="chip ${sc}">${sn}</span></div>
        ${c.error ? `<div class="why-box so-err">${icon("zap", "sm")}<div><b>Your ad account said</b><div>${esc(c.error)}</div></div></div>` : ""}
        ${c.status === "waiting" ? `<div class="why-box">${icon("shield", "sm")}<div><b>Waiting for your OK on the total</b><div>Changing the budget asks again with the new total.</div></div></div>` : ""}
        ${["running", "paused", "ended"].includes(c.status) ? `<div class="c-stats ad-stats"><div><b>${s.spent != null ? money(s.spent, c.currency) : "—"}</b>Spent of ${money(c.total_cap, c.currency)}</div><div><b>${s.impressions ?? "—"}</b>Seen</div><div><b>${s.clicks ?? "—"}</b>Clicks</div><div><b>${s.cpc != null ? money(s.cpc, c.currency) : "—"}</b>Per click</div></div>
          ${s.spent != null && c.total_cap ? `<div class="ad-meter"><i style="width:${Math.min(100, (100 * s.spent) / c.total_cap)}%"></i></div>` : ""}<p class="ad-sync">${c.synced ? `Updated ${esc(ago(c.synced))} ago` : "Not updated yet"} · <button class="md-dismiss" data-sync>update now</button></p>` : ""}
        <div class="ad-grid">
          <label class="ld-lbl">Where</label>
          <div class="seg">${["metaads", "googleads"].map((p) => `<button class="${c.platform === p ? "on" : ""}" data-plat="${p}" ${ro}>${PN[p]}</button>`).join("")}</div>
          <label class="ld-lbl">Goal</label>
          <select class="field" data-k="objective" ${ro}>${["Leads", "Traffic", "Sales", "Awareness"].map((o) => `<option ${c.objective === o ? "selected" : ""}>${o}</option>`).join("")}</select>
          ${c.platform === "metaads" ? `<label class="ld-lbl">Picture or video</label>
          <div class="ad-pic">${cr.image ? `<span class="so-th" style="${cr.kind === "video" ? "" : `background-image:url('${esc(cr.image)}')`}">${cr.kind === "video" ? icon("video", "sm") : ""}</span>` : ""}${editable ? `<button class="btn sm btn-ghost" data-pick>${icon("image", "sm")}${cr.image ? "Change" : "Pick from Library"}</button>` : ""}</div>` : ""}
          <label class="ld-lbl">Headline <span class="ad-cnt" data-cnt="headline">${(cr.headline || "").length}/${lim.headline}</span></label>
          <input class="field" data-k="headline" value="${esc(cr.headline || "")}" ${ro}>
          <label class="ld-lbl">Ad text <span class="ad-cnt" data-cnt="text">${(cr.text || "").length}/${lim.text}</span></label>
          <textarea class="field" rows="3" data-k="text" ${ro}>${esc(cr.text || "")}</textarea>
          <label class="ld-lbl">Link</label>
          <input class="field" data-k="url" placeholder="https://your-website" value="${esc(cr.url || "")}" ${ro}>
          ${c.platform === "metaads" ? `<label class="ld-lbl">Button</label><select class="field" data-k="cta" ${ro}>${CTA.map(([k, n]) => `<option value="${k}" ${cr.cta === k ? "selected" : ""}>${n}</option>`).join("")}</select>` : ""}
          <label class="ld-lbl">Who sees it</label>
          <div class="ad-aud"><input class="field" data-a="location" placeholder="Location, e.g. Manchester + 15 km" value="${esc(au.location || "")}" ${ro}>
            <input class="field" data-a="age" placeholder="Age, e.g. 22–55" value="${esc(au.age || "")}" ${ro}>
            <input class="field" data-a="interests" placeholder="Interests, e.g. nursing, NHS, meal prep" value="${esc(au.interests || "")}" ${ro}></div>
          <label class="ld-lbl">Budget</label>
          <div class="ad-bud"><span>Daily</span><input class="field" type="number" min="1" step="1" data-k="daily_budget" value="${esc(c.daily_budget ?? "")}" ${ro}>
            <span>Total cap</span><input class="field" type="number" min="1" step="1" data-k="total_cap" value="${esc(c.total_cap ?? "")}" ${ro}>
            <select class="field" data-k="currency" ${ro}>${["USD", "GBP", "EUR", "AUD", "CAD", "INR", "LKR"].map((x) => `<option ${c.currency === x ? "selected" : ""}>${x}</option>`).join("")}</select></div>
          <p class="ad-bline" data-bline>${budgetLine(c)}</p>
        </div>
      </div>
      <div class="ad-pvwrap"><div class="ad-pvh">Preview · ${esc(PN[c.platform] || "")}</div>${preview(c)}</div>
    </div>`);
    box.appendChild(el);
    let dirty = {}, timer = null;
    const save = () => { clearTimeout(timer); if (!Object.keys(dirty).length) return; const body = dirty; dirty = {}; req(`/campaigns/${c.id}`, { method: "PATCH", body }).catch((e) => toast(e.message, true)); };
    const queue = (k, v) => { dirty[k] = v; clearTimeout(timer); timer = setTimeout(save, 900); };
    el.querySelectorAll("[data-k]").forEach((f) => {
      f.onfocus = () => (w.busy = true);
      f.onblur = () => { w.busy = false; save(); };
      const on = () => {
        const k = f.dataset.k, v = f.type === "number" ? Number(f.value) : f.value;
        queue(k, v);
        if (k === "headline" || k === "text") { (c.creative = c.creative || {})[k] = v; el.querySelector(`[data-cnt="${k}"]`).textContent = `${v.length}/${lim[k]}`; el.querySelector(`[data-cnt="${k}"]`).classList.toggle("over", v.length > lim[k]); const p = el.querySelector(`[data-pv-${k[0]}]`); if (p) p.textContent = v; }
        if (k === "daily_budget" || k === "total_cap" || k === "currency") { c[k] = v; el.querySelector("[data-bline]").innerHTML = budgetLine(c); }
      };
      f.oninput = on; if (f.tagName === "SELECT") f.onchange = () => { on(); save(); };
    });
    el.querySelectorAll("[data-a]").forEach((f) => { f.onfocus = () => (w.busy = true); f.onblur = () => { w.busy = false; save(); }; f.oninput = () => { const a = {}; el.querySelectorAll("[data-a]").forEach((x) => (a[x.dataset.a] = x.value)); queue("audience", a); }; });
    el.querySelectorAll("[data-plat]").forEach((b) => (b.onclick = async () => { try { await req(`/campaigns/${c.id}`, { method: "PATCH", body: { platform: b.dataset.plat } }); } catch (e) { toast(e.message, true); } }));
    const pk = el.querySelector("[data-pick]");
    if (pk) pk.onclick = (e) => { e.stopPropagation(); pickMedia(e.currentTarget, async (aid) => { try { await req(`/campaigns/${c.id}`, { method: "PATCH", body: { asset: aid } }); } catch (er) { toast(er.message, true); } }); };
    const sy = el.querySelector("[data-sync]");
    if (sy) sy.onclick = async () => { try { await req(`/campaigns/${c.id}/sync`, { body: {} }); toast("Updated"); } catch (e) { toast(e.message, true); } };

    const can = !!conn[c.platform];
    const acts = [];
    const act = async (a, msg) => { save(); try { const r = await req(`/campaigns/${c.id}/${a}`, { body: {} }); if (msg) toast(msg); return r; } catch (e) { toast(e.message, true); } };
    if (c.status === "draft") {
      acts.push(`<button class="ib" data-x="delete" title="Delete">${icon("trash", "sm")}</button>`, `<button class="btn btn-ghost" data-x="export">${icon("download", "sm")}Export pack</button>`,
        `<button class="btn btn-primary" data-x="submit">${icon("shield", "sm")}Ask me to approve ${c.total_cap ? money(c.total_cap, c.currency) : ""}</button>`);
    } else if (c.status === "waiting") {
      acts.push(`<button class="btn btn-ghost" data-x="export">${icon("download", "sm")}Export pack</button>`, `<button class="btn btn-ghost" data-dec>${icon("x", "sm")}Not now</button>`,
        can ? `<button class="btn btn-primary" data-ok>${icon("rocket", "sm")}Approve ${money(c.total_cap, c.currency)} and run</button>`
          : `<button class="btn btn-primary" data-connect="${c.platform}">${A.netBadge(c.platform, 16)}Connect to run it</button>`);
    } else if (c.status === "running") {
      acts.push(`<button class="btn btn-ghost" data-x="end">${icon("stop", "sm")}End</button>`, `<button class="btn btn-primary" data-x="pause">${icon("pause", "sm")}Pause</button>`);
    } else if (c.status === "paused") {
      acts.push(`<button class="btn btn-ghost" data-x="end">${icon("stop", "sm")}End</button>`, `<button class="btn btn-primary" data-x="resume">${icon("play", "sm")}Resume (asks for OK)</button>`);
    } else acts.push(`<button class="ib" data-x="delete" title="Delete">${icon("trash", "sm")}</button>`, `<button class="btn btn-ghost" data-x="export">${icon("download", "sm")}Export pack</button>`);
    const bar = h(`<div class="act-bar so-bar"><div>${acts.join("")}</div></div>`);
    box.appendChild(bar);
    bar.querySelectorAll("[data-x]").forEach((b) => (b.onclick = async () => {
      const a = b.dataset.x;
      if (a === "delete" && !confirm(`Delete “${c.name}”?`)) return;
      if (a === "end" && !confirm(`End “${c.name}”? It stops for good.`)) return;
      const r = await act(a, { submit: "Waiting for your OK — approve it here or in Approvals", pause: "Paused", end: "Ended", resume: "Approve the resume to restart it", export: "Saved the pack to your Library" }[a]);
      if (a === "export" && r && r.url) window.open(r.url, "_blank", "noopener");
      if (a === "delete" && r) { w.data.sel = null; }
    }));
    const ok = bar.querySelector("[data-ok]"); if (ok) ok.onclick = () => { save(); Biz.approvals.decide(c.approval, "approve"); };
    const dec = bar.querySelector("[data-dec]"); if (dec) dec.onclick = () => Biz.approvals.decide(c.approval, "decline");
    const cn = bar.querySelector("[data-connect]"); if (cn) cn.onclick = () => Biz.connectApp(cn.dataset.connect);
  }

  function pickMedia(anchor, pick) {
    const items = (Biz.state.assets || []).filter((a) => (a.kind === "image" || a.kind === "video") && a.path && !(a.meta || {}).loading).slice(0, 30);
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("bd-pop", "so-pick");
    m.innerHTML = `<h4>Pick a picture or video</h4>${items.length ? `<div class="so-pick-grid">${items.map((a) => `<button data-a="${esc(a.id)}" title="${esc(a.title)}" style="${a.kind === "image" ? `background-image:url('${esc((a.meta || {}).url)}')` : ""}">${a.kind === "video" ? icon("video") : ""}</button>`).join("")}</div>` : `<p class="bd-hint" style="white-space:normal">Nothing yet — make a designed graphic in Image first.</p>`}
      <div class="bd-row"><span></span><button class="btn btn-sm btn-ghost" data-img>${icon("image", "sm")}Open Image</button></div>`;
    m.onclick = (e) => e.stopPropagation();
    m.querySelectorAll("[data-a]").forEach((b) => (b.onclick = () => { Biz.closeMenu(); pick(b.dataset.a); }));
    m.querySelector("[data-img]").onclick = () => { Biz.closeMenu(); Biz.ws.WM.open("image", { by: "owner" }); };
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8)) + "px";
    m.style.top = Math.max(8, Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8)) + "px";
  }
})();
