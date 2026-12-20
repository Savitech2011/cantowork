/* Call & visit — inside Leads. Good-fit leads with no email address (most
   walk-in shops and cafés): phone, address, map link, walking routes that stay
   in one neighbourhood, a short honest script per kind of business, and a
   quick way to log what happened (call-backs go on the Schedule). Canto can't
   phone or walk in; this is the owner's sheet. */
(function () {
  const { h, esc, icon, ago, api, toast } = Biz;
  const A = BizApps;
  const OUT = [["interested", "Interested", "mint"], ["call_back", "Call back…", "iris"], ["no_answer", "No answer", ""],
               ["left_info", "Left our details", ""], ["not_interested", "Not interested", "red"], ["wrong_fit", "Not a fit", "red"]];
  const req = (path, opts) => api(`/api/biz/${Biz.bizId}${path}`, { timeout: 90000, ...opts });

  async function load(w, force) {
    if (w.data.calls && !force) return w.data.calls;
    if (Biz.demo) return (w.data.calls = { items: [], walks: [], counts: { total: 0, phone: 0, mapped: 0 } });
    w.data.calls = await req("/calls");
    return w.data.calls;
  }

  A.callsView = async function (w, box) {
    box.innerHTML = `<div class="cv-load"><span class="spin"></span>Putting the list together…</div>`;
    let d;
    try { d = await load(w); } catch (e) { box.innerHTML = `<p class="faint" style="padding:20px">${esc(e.message)}</p>`; return; }
    const walkOf = {};
    (d.walks || []).forEach((wk, i) => wk.ids.forEach((id) => (walkOf[id] = i)));
    const f = w.data.cvf || "all";
    const items = (d.items || []).filter((x) => f === "all" || (f === "phone" ? x.phone : f === "walk" ? walkOf[x.id] !== undefined : x.callback));
    box.innerHTML = "";
    const el = h(`<div class="cv">
      <div class="cv-head">
        <div><b>${d.counts.total} good-fit leads have no email</b><small>Most small shops and cafés only list a phone or social page. Call, message or drop in — then log what happened.</small></div>
        <span class="flex"></span><button class="btn sm btn-ghost" data-refresh>${icon("refresh", "sm")}Refresh</button>
      </div>
      <div class="why-box cv-law">${icon("shield", "sm")}<div>UK rule: don't make unsolicited sales calls to business numbers registered with the Corporate TPS — check first, or visit in person instead. Be clear who you are, and stop if they say no.</div></div>
      ${(d.walks || []).length ? `<div class="cv-walks"><div class="nav-h" style="padding:0 2px">Walking routes</div><div class="cv-wl">${d.walks.slice(0, 6).map((wk, i) => `
        <a class="cv-walk" href="${esc(wk.url)}" target="_blank" rel="noopener" title="Open walking directions in Google Maps">${icon("map", "sm")}<span><b>${esc(wk.where || "Route " + (i + 1))}</b><small>${wk.stops} stops · ${wk.km} km · ${esc(wk.from)} → ${esc(wk.to)}</small></span>${icon("external", "sm")}</a>`).join("")}</div></div>` : ""}
      <div class="cv-bar"><div class="seg">${[["all", "All"], ["walk", "On a route"], ["phone", "Has a phone"], ["cb", "Call backs"]].map(([k, n]) => `<button class="${f === k ? "on" : ""}" data-f="${k}">${n}</button>`).join("")}</div>
        <span class="flex"></span><button class="btn sm" data-script>${icon("docText", "sm")}Call & visit script</button></div>
      <div class="cv-list">${items.length ? items.map((x) => row(x, walkOf)).join("") : `<p class="faint" style="padding:16px">Nothing here.</p>`}</div>
    </div>`);
    el.querySelector("[data-refresh]").onclick = async () => { await load(w, true); A.callsView(w, box); };
    el.querySelectorAll("[data-f]").forEach((b) => (b.onclick = () => { w.data.cvf = b.dataset.f; A.callsView(w, box); }));
    el.querySelector("[data-script]").onclick = (e) => { e.stopPropagation(); scriptBox(e.currentTarget, items); };
    el.querySelectorAll("[data-out]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); outcomeBox(w, box, e.currentTarget, b.dataset.out); }));
    el.querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => { w.data.stage = "all"; w.data.open = b.dataset.open; Biz.ws.WM.render(w); }));
    box.appendChild(el);
  };

  function row(x, walkOf) {
    const last = x.last;
    return `<div class="cv-row">
      <div class="cv-main"><div class="cv-n"><b>${esc(x.name)}</b>${x.category ? `<span class="cv-cat">${esc(x.category)}</span>` : ""}${walkOf[x.id] !== undefined ? `<span class="chip iris" title="On a walking route">${icon("map", "sm")}Route ${walkOf[x.id] + 1}</span>` : ""}</div>
        <small>${esc([x.address, x.location].filter(Boolean).join(", "))}${x.why ? ` · ${esc(x.why.slice(0, 90))}` : ""}</small>
        ${last ? `<small class="cv-last">${esc(last.text)} · ${esc(ago(last.ts))} ago</small>` : ""}
        ${x.callback ? `<small class="cv-cb">${icon("clock", "sm")}Call back ${esc(new Date(x.callback * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }))}</small>` : ""}</div>
      <div class="cv-acts">
        ${x.phone ? `<a class="btn sm" href="tel:${esc(x.phone.replace(/[^+\d]/g, ""))}">${icon("phone", "sm")}${esc(x.phone)}</a>` : ""}
        <a class="btn sm btn-ghost" href="${esc(x.maps)}" target="_blank" rel="noopener" title="Google Maps shows their phone, hours and photos">${icon("map", "sm")}Maps</a>
        ${x.website ? `<a class="btn sm btn-ghost" href="${esc(x.website)}" target="_blank" rel="noopener">${icon("globe", "sm")}Site</a>` : ""}
        <button class="btn sm btn-primary" data-out="${esc(x.id)}">${icon("check", "sm")}Log</button>
        <button class="ib" data-open="${esc(x.id)}" title="Open the lead">${icon("chevRight", "sm")}</button>
      </div></div>`;
  }

  function pop(anchor, html) {
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("bd-pop", "cv-pop");
    m.innerHTML = html;
    m.onclick = (e) => e.stopPropagation();
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 8)) + "px";
    m.style.top = Math.max(8, Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8)) + "px";
    return m;
  }

  function outcomeBox(w, box, anchor, lid) {
    const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(10, 0, 0, 0); d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
    const m = pop(anchor, `<h4>What happened?</h4>
      <div class="seg" style="margin-bottom:10px"><button class="on" data-how="call">${icon("phone", "sm")}Called</button><button data-how="visit">${icon("map", "sm")}Visited</button><button data-how="message">${icon("chat", "sm")}Messaged</button></div>
      <div class="cv-outs">${OUT.map(([k, n, c]) => `<button class="chip ${c}" data-r="${k}">${n}</button>`).join("")}</div>
      <div data-when style="display:none"><label class="ld-lbl">Call back on</label><input class="field" type="datetime-local" value="${d.toISOString().slice(0, 16)}"></div>
      <label class="ld-lbl">Note</label><input class="field" data-note placeholder="e.g. Manager is in on Thursdays">
      <div class="bd-row"><span></span><button class="btn btn-primary btn-sm" data-save disabled>${icon("check", "sm")}Save</button></div>`);
    let how = "call", result = "";
    m.querySelectorAll("[data-how]").forEach((b) => (b.onclick = () => { how = b.dataset.how; m.querySelectorAll("[data-how]").forEach((x) => x.classList.toggle("on", x === b)); }));
    m.querySelectorAll("[data-r]").forEach((b) => (b.onclick = () => {
      result = b.dataset.r; m.querySelectorAll("[data-r]").forEach((x) => x.classList.toggle("sel", x === b));
      m.querySelector("[data-when]").style.display = result === "call_back" ? "" : "none"; m.querySelector("[data-save]").disabled = false;
    }));
    m.querySelector("[data-save]").onclick = async () => {
      const body = { how: how === "message" ? "call" : how, result, note: (how === "message" ? "(messaged) " : "") + m.querySelector("[data-note]").value.trim() };
      if (result === "call_back") body.when = new Date(m.querySelector("[data-when] input").value).getTime() / 1000;
      try { await req(`/leads/${lid}/outcome`, { body }); Biz.closeMenu(); toast(result === "call_back" ? "Saved — the call-back is on your Schedule" : "Saved"); await load(w, true); A.callsView(w, box); }
      catch (e) { toast(e.message, true); }
    };
  }

  async function scriptBox(anchor, items) {
    const kinds = [...new Set(items.map((x) => x.category).filter(Boolean))].slice(0, 12);
    const m = pop(anchor, `<h4>Call & visit script</h4><select class="field" data-k>${(kinds.length ? kinds : ["business"]).map((k) => `<option>${esc(k)}</option>`).join("")}</select>
      <div class="cv-script"><span class="spin"></span>Writing it…</div>`);
    const show = async () => {
      const box = m.querySelector(".cv-script");
      box.innerHTML = `<span class="spin"></span>Writing it…`;
      try {
        const s = await req("/calls/script", { body: { kind: m.querySelector("[data-k]").value } });
        box.innerHTML = `<label class="ld-lbl">On the phone</label><p>${esc(s.call)}</p><label class="ld-lbl">Walking in</label><p>${esc(s.visit)}</p>
          ${(s.objections || []).length ? `<label class="ld-lbl">If they say…</label>${s.objections.map((o) => `<p><b>“${esc(o.q)}”</b> ${esc(o.a)}</p>`).join("")}` : ""}`;
      } catch (e) { box.innerHTML = `<p class="faint">${esc(e.message)}</p>`; }
    };
    m.querySelector("[data-k]").onchange = show;
    show();
  }
})();
