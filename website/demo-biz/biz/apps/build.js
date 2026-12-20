/* Build — the website: live preview on desktop/tablet/phone, change it by
   describing the change or by clicking a section, every saved version (preview,
   restore, open, download), a plain-code site check with "Fix these", and
   publishing to the owner's own Vercel account (connected in Plugins).
   Also drives the full-size Build tab. */
(function () {
  const { h, esc, icon, ago, api, toast } = Biz;
  const A = BizApps;
  const SKIP = new Set(["SCRIPT", "STYLE", "TEMPLATE", "NOSCRIPT"]);
  const BLOCKS = new Set(["SECTION", "HEADER", "FOOTER", "NAV", "ARTICLE", "ASIDE", "FORM"]);

  /* ── device simulators: real-size phone/tablet scaled to fit ── */
  const DEV = { phone: { w: 393, h: 852 }, tablet: { w: 820, h: 1180 } };
  const SB_ICONS = `<svg viewBox="0 0 18 12" width="17" height="11"><rect x="0" y="8" width="3" height="4" rx="1"/><rect x="5" y="5.5" width="3" height="6.5" rx="1"/><rect x="10" y="3" width="3" height="9" rx="1"/><rect x="15" y="0" width="3" height="12" rx="1"/></svg>
    <svg viewBox="0 0 16 12" width="15" height="11"><path d="M8 11.5 5.6 9a3.4 3.4 0 0 1 4.8 0zM3.4 6.8a6.6 6.6 0 0 1 9.2 0l-1.4 1.4a4.6 4.6 0 0 0-6.4 0zM1.2 4.6a9.7 9.7 0 0 1 13.6 0l-1.4 1.4a7.7 7.7 0 0 0-10.8 0z"/></svg>
    <svg viewBox="0 0 27 12" width="25" height="11"><rect x=".5" y=".5" width="22" height="11" rx="3" fill="none" stroke="currentColor" opacity=".45"/><rect x="2" y="2" width="19" height="8" rx="1.8"/><rect x="24" y="4" width="2" height="4" rx="1" opacity=".45"/></svg>`;
  const FRAME = `<iframe title="Website preview" sandbox="allow-scripts allow-same-origin allow-popups" loading="lazy"></iframe>`;
  function deviceHtml(dev) {
    if (dev === "desktop") return `<div class="df desktop">${FRAME}</div>`;
    const d = DEV[dev];
    const clock = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }).replace(/\s?[AP]M$/i, "");
    return `<div class="dv-stage"><div class="dv-scale"><div class="dv dv-${dev}" style="--w:${d.w}px;--h:${d.h}px">
      <i class="dv-btn b1"></i><i class="dv-btn b2"></i><i class="dv-btn b3"></i><i class="dv-btn b4"></i>
      <div class="dv-screen"><div class="dv-status"><span class="t">${clock}</span><span class="ic">${SB_ICONS}</span></div>
        <div class="dv-app">${FRAME}</div><div class="dv-home"><i></i></div></div>
      ${dev === "phone" ? `<div class="dv-island"></div>` : `<div class="dv-cam"></div>`}
    </div></div></div>`;
  }
  function fitDevice(box, dev, fr) {
    const d = DEV[dev], stage = box.querySelector(".dv-stage"), sc = box.querySelector(".dv-scale"), bz = dev === "phone" ? 14 : 18;
    const fit = () => {
      const W = box.clientWidth - 48, H = box.clientHeight - 48;
      if (W <= 0 || H <= 0) return;
      const s = Math.min(W / (d.w + bz * 2), H / (d.h + bz * 2), 1);
      sc.style.transform = `scale(${s})`;
      stage.style.width = (d.w + bz * 2) * s + "px";
      stage.style.height = (d.h + bz * 2) * s + "px";
    };
    fit();
    new ResizeObserver(fit).observe(box);
    // status bar and home indicator take the site's own background, like a real phone
    fr.addEventListener("load", () => {
      try {
        const doc = fr.contentDocument;
        let bg = getComputedStyle(doc.body).backgroundColor;
        if (!bg || bg === "rgba(0, 0, 0, 0)" || bg === "transparent") bg = getComputedStyle(doc.documentElement).backgroundColor;
        if (!bg || bg === "rgba(0, 0, 0, 0)" || bg === "transparent") bg = "rgb(255, 255, 255)";
        const [r, g, b] = (bg.match(/\d+/g) || [255, 255, 255]).map(Number);
        const scr = box.querySelector(".dv");
        scr.style.setProperty("--appbg", bg);
        scr.classList.toggle("dark", r * 0.299 + g * 0.587 + b * 0.114 < 140);
      } catch { /* cross-origin preview: keep defaults */ }
    });
  }

  function site(S) { return S.site || { versions: [] }; }
  const PKIND = { desktop: ["monitor", "Desktop app"], mobile: ["smartphone", "Mobile app"], web: ["globe", "Web app"], extension: ["puzzle", "Browser extension"], tool: ["code", "Tool"] };
  function productsHtml(S) {
    const list = S.products || [];
    if (!list.length) return "";
    return `<div class="nav-h">Products · built by CantoCode</div>${list.map((p) => {
      const [ic, label] = PKIND[p.kind] || ["box", "Product"];
      const st = p.status === "building" ? '<span class="chip iris"><span class="spin"></span>Building</span>' : p.status === "done" ? '<span class="chip mint">Ready</span>'
        : p.status === "slow" ? '<span class="chip amber">Still going</span>' : '<span class="chip red">Stopped</span>';
      return `<details class="bd-prod"><summary><span class="bd-prod-ico">${icon(ic, "sm")}</span><span class="bd-prod-t"><b>${esc(p.name)}</b><small>${label}</small></span>${st}</summary>
        ${p.report ? `<div class="bd-prod-rep">${window.CantoMd ? CantoMd.render(p.report) : esc(p.report)}</div>` : `<p class="bd-prod-rep faint">CantoCode is writing the code, running it and testing it. You can watch every step.</p>`}
        <a class="btn btn-sm" href="cantocode.html#/t/${encodeURIComponent(p.thread)}" target="_blank" rel="noopener">${icon("code", "sm")}Open in CantoCode</a></details>`;
    }).join("")}`;
  }
  function sigOf(S, w) {
    const s = site(S);
    return JSON.stringify([(s.versions || []).map((v) => [v.id, v.published]), s.building, s.live_url, !!(S.connections && S.connections.vercel), w.data.sel, w.data.dev, w.data.check && w.data.check.version, (S.products || []).map((p) => [p.id, p.status])]);
  }
  async function post(path, body) {
    if (Biz.demo) return { ok: true, issues: [] };
    return api(`/api/biz/${Biz.bizId}${path}`, { body, timeout: 60000 });
  }

  /* element path from <body>, counting element children the way the server does */
  function pathOf(el) {
    const p = [];
    while (el && el.parentElement && el.tagName !== "BODY") {
      const kids = [...el.parentElement.children].filter((k) => !SKIP.has(k.tagName));
      p.unshift(kids.indexOf(el));
      el = el.parentElement;
    }
    return p;
  }
  /* the block a click means: the nearest section-like ancestor, else the biggest box under <main>/<body> */
  function blockOf(el) {
    let x = el;
    while (x && x.tagName !== "BODY") {
      if (BLOCKS.has(x.tagName)) return x;
      const par = x.parentElement;
      if (par && (par.tagName === "MAIN" || par.tagName === "BODY") && x.offsetHeight > 60) return x;
      x = par;
    }
    return null;
  }

  function changeBox(anchor, opts) {
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("bd-pop");
    m.innerHTML = `<h4>${esc(opts.title)}</h4>${opts.hint ? `<p class="bd-hint">${esc(opts.hint)}</p>` : ""}
      <textarea rows="3" maxlength="1000" placeholder="${esc(opts.placeholder)}"></textarea>
      <div class="bd-row"><span class="faint" style="font-size:12px">Saved as a new version. Nothing goes live until you publish.</span><button class="btn btn-primary btn-sm">${icon("sparkle", "sm")}Change it</button></div>`;
    m.onclick = (e) => e.stopPropagation();
    { const r = anchor.getBoundingClientRect(); m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 8)) + "px"; m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8) + "px"; }
    if (opts.x != null) { m.style.left = Math.max(8, Math.min(innerWidth - m.offsetWidth - 8, opts.x)) + "px"; m.style.top = Math.max(8, Math.min(innerHeight - m.offsetHeight - 8, opts.y)) + "px"; }
    const ta = m.querySelector("textarea"), b = m.querySelector("button");
    const go = async () => {
      const t = ta.value.trim();
      if (t.length < 3) return toast("Say what should change", true);
      b.disabled = true;
      try {
        await post("/site/edit", { instruction: t, section: opts.section || null });
        Biz.closeMenu();
        toast(opts.section ? "Canto is changing that section…" : "Canto is changing the website…");
        if (Biz.state && Biz.state.site) { Biz.state.site.building = true; Biz.fire("state", Biz.state); }
      } catch (e) { toast(e.message, true); b.disabled = false; }
    };
    b.onclick = go;
    ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); go(); } };
    setTimeout(() => ta.focus(), 30);
  }

  /* click-a-section mode inside the preview iframe */
  function armPicker(fr, w, done) {
    let doc;
    try { doc = fr.contentDocument; } catch { doc = null; }
    if (!doc || !doc.body) return toast("The preview isn't ready yet", true);
    const st = doc.createElement("style");
    st.id = "__canto_pick";
    st.textContent = `.__canto_hover{outline:3px solid #5b8cff !important;outline-offset:-3px;cursor:pointer !important;box-shadow:inset 0 0 0 9999px rgba(91,140,255,.08) !important}`;
    doc.head.appendChild(st);
    let cur = null;
    const over = (e) => { const b = blockOf(e.target); if (b === cur) return; if (cur) cur.classList.remove("__canto_hover"); cur = b; if (b) b.classList.add("__canto_hover"); };
    const stop = () => {
      doc.removeEventListener("mouseover", over, true); doc.removeEventListener("click", click, true);
      if (cur) cur.classList.remove("__canto_hover");
      st.remove(); w.data.picking = false; done();
    };
    const click = (e) => {
      e.preventDefault(); e.stopPropagation();
      const b = blockOf(e.target);
      if (!b) return;
      const fr_r = fr.getBoundingClientRect(), k = fr_r.width / (fr.offsetWidth || fr_r.width), b0 = b.getBoundingClientRect(), br = { left: b0.left * k, top: b0.top * k };
      const sec = { path: pathOf(b), tag: b.tagName.toLowerCase(), text: (b.innerText || "").replace(/\s+/g, " ").slice(0, 200) };
      const label = (b.querySelector("h1,h2,h3") || {}).innerText || sec.text.slice(0, 50);
      stop();
      changeBox(fr, { title: "Change this section", hint: `“${label.trim().slice(0, 70)}”`, placeholder: "e.g. Make the headline shorter and add a line about free delivery", section: sec,
        x: fr_r.left + Math.max(0, Math.min(br.left, fr_r.width - 380)) + 12, y: fr_r.top + Math.max(10, Math.min(br.top + 12, fr_r.height - 240)) });
    };
    doc.addEventListener("mouseover", over, true);
    doc.addEventListener("click", click, true);
    w.data.picking = stop;
  }

  function versionMenu(anchor, v, latest) {
    const items = [];
    if (!latest) items.push({ label: "Make this the current version", icon: "undo", run: async () => {
      try { await post("/site/restore", { version: v.id }); toast(`Version ${v.n} is back as the newest version`); } catch (e) { toast(e.message, true); }
    } });
    if (v.url) {
      items.push({ label: "Open in a new tab", icon: "external", run: () => window.open(v.url, "_blank", "noopener") });
      items.push({ label: "Download HTML", icon: "download", run: () => { const a = document.createElement("a"); a.href = v.url; a.download = `website-v${v.n}.html`; a.click(); } });
    }
    Biz.menu(anchor, items, { alignRight: true });
  }

  function checkPanel(box, res, cur, w, redraw) {
    const probs = res.issues.filter((i) => i.level === "problem"), tips = res.issues.filter((i) => i.level !== "problem");
    const el = h(`<div class="bd-check">
      <div class="bd-check-h"><b>${probs.length ? `${probs.length} problem${probs.length === 1 ? "" : "s"}` : "No problems found"}${tips.length ? ` · ${tips.length} tip${tips.length === 1 ? "" : "s"}` : ""}</b><small>Version ${res.n}</small><button class="ib" title="Close">${icon("x", "sm")}</button></div>
      <div class="bd-issues">${res.issues.map((i) => `<div class="bd-issue ${i.level}">${icon(i.level === "problem" ? "zap" : "bulb", "sm")}<span>${esc(i.text)}</span></div>`).join("") || `<p class="faint" style="font-size:13px;margin:4px 0">Links, buttons, forms, phone layout and search basics all look fine.</p>`}</div>
      ${res.issues.length ? `<button class="btn btn-primary btn-sm" style="width:100%">${icon("sparkle", "sm")}Fix ${probs.length ? "these" : "the tips"}</button>` : ""}
    </div>`);
    el.querySelector(".ib").onclick = () => { w.data.check = null; redraw(); };
    const fix = el.querySelector(".btn");
    if (fix) fix.onclick = async () => {
      fix.disabled = true;
      const list = (probs.length ? probs : tips).map((i, n) => `${n + 1}. ${i.fix}`).join("\n");
      try {
        const n = (probs.length ? probs : tips).length;
        await post("/site/edit", { instruction: `Fix these problems on the website, changing nothing else:\n${list}`, note: `Fixed ${n} issue${n === 1 ? "" : "s"} from the site check` });
        w.data.check = null; toast("Canto is fixing the website…");
        if (Biz.state && Biz.state.site) { Biz.state.site.building = true; Biz.fire("state", Biz.state); }
      } catch (e) { toast(e.message, true); fix.disabled = false; }
    };
    box.appendChild(el);
  }

  function draw(box, S, w, full) {
    const s = site(S);
    const vers = s.versions || [];
    const cur = vers.find((v) => v.id === w.data.sel) || vers[0];
    const vercel = S.connections && S.connections.vercel;
    if (typeof w.data.picking === "function") { try { w.data.picking(); } catch { /* frame gone */ } }
    w.data.picking = false;
    box.innerHTML = "";
    if (!vers.length) {
      box.innerHTML = s.building
        ? `<div class="ap-col" style="height:100%"><div class="device-frame"><div class="df" style="padding:30px;display:flex;flex-direction:column;gap:14px">${[40, 70, 90, 55, 80, 65].map((p) => `<div class="skel" style="height:${p > 80 ? 120 : 14}px;width:${p}%"></div>`).join("")}</div></div></div>`
        : A.empty("layout", "No website yet", "Canto builds your website from the plan: real pages that work on phones, with every version saved so you can go back.",
          `<button class="btn btn-primary sm" id="mk-site">${icon("sparkle", "sm")}Build it now</button>`);
      const b = box.querySelector("#mk-site");
      if (b) b.onclick = async () => { b.disabled = true; try { await post("/site/edit", { instruction: "Build the first version of our website from the plan" }); toast("Canto is building your website…"); } catch (e) { toast(e.message, true); b.disabled = false; } };
      return;
    }
    const dev = w.data.dev || "desktop";
    const redraw = () => { w.data.sig = sigOf(Biz.state || S, w); draw(box, Biz.state || S, w, full); Biz.hydrate(box); };
    const el = h(`<div class="ap" style="flex-direction:row">
      <div class="ap-main">
        <div class="ap-bar">
          <div class="seg" data-dev>${[["desktop", "monitor"], ["tablet", "tablet"], ["phone", "smartphone"]].map(([k, ic]) => `<button class="${k === dev ? "on" : ""}" data-d="${k}" title="${k}">${icon(ic, "sm")}</button>`).join("")}</div>
          <div class="addr" style="max-width:340px">${s.live_url ? `<span class="dot-live"></span><a href="${esc(s.live_url)}" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">${esc(s.live_url.replace(/^https?:\/\//, ""))}</a>` : `${icon("eye", "sm")}Preview · version ${cur.n}${cur === vers[0] ? "" : " (older)"}`}</div>
          <span class="flex"></span>
          <button class="btn sm btn-ghost" data-act="build.check" title="Check links, buttons, forms and phone layout">${icon("check", "sm")}Check site</button>
          <button class="btn sm btn-ghost" data-act="build.pick" title="Click a part of the page to change it">${icon("target", "sm")}Select a section</button>
          <button class="btn sm btn-ghost" data-act="build.edit">${icon("edit", "sm")}Change something</button>
          <button class="btn sm btn-primary" data-act="build.publish">${icon("rocket", "sm")}${s.live_url ? "Publish changes" : "Publish"}</button>
        </div>
        <div class="device-frame ${dev}">${deviceHtml(dev)}
          ${s.building ? `<div class="bd-busy"><span class="spin"></span>Canto is changing the website…</div>` : ""}
        </div>
      </div>
      <div class="versions">
        <div class="bd-check-slot"></div>
        ${productsHtml(S)}
        <div class="nav-h">Versions</div>
        ${vers.map((v, i) => `<div class="ver ${v === cur ? "on" : ""}" data-v="${esc(v.id)}"><span class="n">${v.n}</span><div style="flex:1;min-width:0"><b style="font-weight:500">${esc(v.note || "Saved version")}</b><small>${ago(v.created)}${i === 0 ? " · newest" : ""}${v.published ? " · live" : ""}</small></div><button class="ib vmore" data-vm="${esc(v.id)}" title="More">${icon("more", "sm")}</button></div>`).join("")}
      </div>
    </div>`);
    const fr = el.querySelector("iframe");
    // no scrollbar inside the preview (it still scrolls by wheel, trackpad and touch)
    fr.addEventListener("load", () => {
      try {
        const st = fr.contentDocument.createElement("style");
        st.textContent = "html,body{scrollbar-width:none;-ms-overflow-style:none}html::-webkit-scrollbar,body::-webkit-scrollbar,*::-webkit-scrollbar{width:0;height:0;display:none}";
        fr.contentDocument.head.appendChild(st);
      } catch { /* cross-origin preview */ }
    });
    if (cur.html) fr.srcdoc = cur.html; else if (cur.url) fr.src = cur.url;
    if (dev !== "desktop") fitDevice(el.querySelector(".device-frame"), dev, fr);
    el.querySelectorAll("[data-d]").forEach((b) => (b.onclick = () => { w.data.dev = b.dataset.d; redraw(); }));
    el.querySelectorAll("[data-v]").forEach((b) => (b.onclick = (e) => { if (e.target.closest("[data-vm]")) return; w.data.sel = b.dataset.v; redraw(); }));
    el.querySelectorAll("[data-vm]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); const v = vers.find((x) => x.id === b.dataset.vm); versionMenu(b, v, v === vers[0]); }));
    const busy = (btn) => { if (s.building) { toast("Canto is already changing the website — one moment", true); return true; } return false; };
    el.querySelector('[data-act="build.edit"]').onclick = (e) => { e.stopPropagation(); if (!busy()) changeBox(e.currentTarget, { title: "Change the website", placeholder: "e.g. Add a FAQ section about delivery times and allergens" }); };
    el.querySelector('[data-act="build.pick"]').onclick = () => {
      if (busy()) return;
      if (w.data.pickingOn) return;
      if (cur !== vers[0]) { w.data.sel = vers[0].id; toast("Changes start from the newest version"); redraw(); }
      w.data.pickingOn = true;
      const f2 = box.querySelector("iframe");
      // banner added in place: rebuilding the layout would reload the preview
      const bar = h(`<div class="bd-pickbar">Click the part of the page you want to change <button class="btn btn-sm">Cancel</button></div>`);
      f2.closest(".device-frame").appendChild(bar);
      const end = () => { w.data.pickingOn = false; bar.remove(); };
      bar.querySelector("button").onclick = () => { if (typeof w.data.picking === "function") w.data.picking(); else end(); };
      const arm = () => armPicker(f2, w, end);
      if (f2.contentDocument && f2.contentDocument.readyState === "complete" && f2.contentDocument.body && f2.contentDocument.body.children.length) arm(); else f2.addEventListener("load", arm, { once: true });
    };
    el.querySelector('[data-act="build.check"]').onclick = async (e) => {
      const b = e.currentTarget; b.disabled = true; b.innerHTML = `<span class="spin"></span>Checking…`;
      try { w.data.check = await post("/site/check", { version: cur.id }); } catch (err) { toast(err.message, true); }
      redraw();
    };
    if (w.data.check && w.data.check.version === cur.id) checkPanel(el.querySelector(".bd-check-slot"), w.data.check, cur, w, redraw);
    el.querySelector('[data-act="build.publish"]').onclick = () => publish(vercel, cur);
    box.appendChild(el);
  }

  async function publish(vercel, v) {
    if (!vercel) vercel = !!(await Biz.refreshConnections()).vercel;   // the list may be out of date
    if (!vercel) {
      Biz.menu(document.querySelector('[data-act="build.publish"]'), [
        { html: `<span style="display:flex;gap:10px;align-items:flex-start;white-space:normal;max-width:300px">${A.netBadge("vercel")}<span><b style="font-weight:600">Publish to your own Vercel</b><small>Connect Vercel in Plugins and Canto deploys your site there. Vercel's free plan works. You can add your own domain in Vercel.</small></span></span>`, run: () => Biz.connectApp("vercel") },
        { label: "Download this version instead", icon: "download", run: () => { if (!v.url) return; const a = document.createElement("a"); a.href = v.url; a.download = `website-v${v.n}.html`; a.click(); } },
      ], { alignRight: true });
      return;
    }
    if (!confirm(`Publish version ${v.n} to your Vercel? It will replace what's live now.`)) return;
    A.action("/site/publish", { version: v.id }).then((r) => r && toast(r.url ? `Live at ${r.url}` : "Published to your Vercel"));
  }

  A.register("build", {
    render(w, S) {
      if (w.data.pickingOn) return;              // the owner is choosing a section: keep the preview as it is
      const sig = sigOf(S, w);
      if (w.data.sig === sig && w.body.querySelector(".ap")) return;   // nothing about the site changed: don't reload the preview
      w.data.sig = sig;
      draw(w.body, S, w, false);
    },
    apply(ev, w) { if (ev.payload && ev.payload.version) w.data.sel = ev.payload.version; if (!w.data.pickingOn) Biz.ws.WM.render(w); },
    renderFull(box, S) {
      const w = (this._full = this._full || { data: {} });
      if (w.data.pickingOn) return;              // don't wipe the preview while the owner is choosing a section
      const sig = sigOf(S, w);
      if (w.data.sig === sig && box.querySelector(".ap, .empty")) return;
      w.data.sig = sig;
      if (!box.firstChild || !box.firstChild.classList || !box.firstChild.classList.contains("win-body")) box.innerHTML = `<div class="win-body"></div>`;
      draw(box.firstChild, S, w, true);
      Biz.hydrate(box);
    },
  });
})();
