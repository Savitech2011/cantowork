/* ═══════════════════════════════════════════════════════════════════════
   Business Builder — page wiring: which business, which view, top bar.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const { $, h, esc, icon, api } = Biz;
  let businesses = [];
  let view = null;

  const LAST = "cw:biz:last";
  const getLast = () => { try { return localStorage.getItem(LAST) || ""; } catch { return ""; } };
  const setLast = (id) => { if (Biz.demo) return; try { id ? localStorage.setItem(LAST, id) : localStorage.removeItem(LAST); } catch { /* storage blocked */ } };

  function show(v) {
    view = v;
    document.querySelectorAll(".view").forEach((n) => n.classList.toggle("on", n.id === "view-" + (v === "build" ? "build" : v)));
    const inBiz = v !== "onboard";
    $("bz-tabs").classList.toggle("hidden", !inBiz);
    $("biz-actions").classList.toggle("hidden", !inBiz);
    $("btn-model").classList.toggle("hidden", !inBiz);
    $("btn-chat").classList.toggle("hidden", !inBiz);
    document.querySelectorAll("#bz-tabs [data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === v));
    if (v === "build") BizApps.get("build").renderFull($("view-build"), Biz.state || {});
    if (v === "home") { Biz.rail.render(); Biz.cards.render(); }
  }
  function tab(t) { show(t); }

  function paintTop() {
    const S = Biz.state, b = (S && S.business) || {};
    $("biz-name").textContent = b.name || (S ? "New business" : "Business Builder");
    $("biz-logo").outerHTML = Biz.logoHtml(b).replace('class="biz-logo', 'id="biz-logo" class="biz-logo');
    document.title = `${b.name ? b.name + " — " : ""}Business Builder`;
    const live = S && S.site && S.site.live_url;
    $("site-pill").classList.toggle("hidden", !live);
    if (live) { $("site-pill").href = live; $("site-pill-txt").textContent = live.replace(/^https?:\/\//, ""); }
    const n = S ? (S.approvals || []).filter((a) => a.status === "pending").length : 0;
    $("appr-count").classList.toggle("hidden", !n); $("appr-count").textContent = n;
    $("bell-badge").classList.toggle("hidden", !n && !(S && (S.mail || []).some((m) => m.folder === "replies" && !m.read)));
    const note = $("sb-note");
    note.classList.toggle("hidden", !(S && Biz.demo));
    if (S) {
      note.innerHTML = Biz.demo ? `${icon("info", "sm")}Demo — nothing is sent` : `${icon("info", "sm")}Preview build`;
      note.title = Biz.demo ? "Demo mode: a scripted example business for testing the interface. Nothing is sent, posted, published or spent."
        : "Preview build: Canto's work engine is the next part being built, so Canto won't start work yet.";
    }
    Biz.hydrate(note);
  }

  async function loadList() {
    try { businesses = (await api("/api/biz")).businesses || []; } catch (e) { businesses = []; Biz.toast("Couldn't reach CantoWork: " + e.message, true); }
    return businesses;
  }

  async function open(id) {
    try {
      const r = await api(`/api/biz/${encodeURIComponent(id)}`);
      adopt(r.state);
    } catch (e) {
      setLast("");
      Biz.toast(e.message, true);
      start();
    }
  }

  function adopt(state) {
    Biz.ws.reset();
    Biz.bizId = state.business.id;
    setLast(Biz.bizId);
    Biz.setState(state);
    Biz.connect(Biz.bizId);
    const b = state.business;
    if (b.stage === "onboarding") { show("onboard"); if (!["working", "plan"].includes(Biz.onboard.step)) Biz.onboard.show(b.plan && b.plan.ready ? "plan" : "working"); }
    else show(view === "build" ? "build" : "home");
    paintTop();
  }

  async function start() {
    await loadList();
    const want = Biz.params.get("biz") || (Biz.demo && Biz.params.get("skip") === "1" ? "b_demo" : getLast());
    if (want && businesses.some((b) => b.id === want)) return open(want);
    Biz.state = null; Biz.bizId = null;
    paintTop();
    show("onboard");
    Biz.onboard.show("choose", businesses);
  }

  function newBusiness() {
    Biz.ws.reset();
    Biz.state = null; Biz.bizId = null;
    paintTop();
    show("onboard");
    Biz.onboard.show("choose", businesses);
  }

  async function deleteBiz() {
    const b = Biz.state && Biz.state.business;
    if (!b) return;
    if (!confirm(`Delete “${b.name || "this business"}”? Canto stops working on it and it moves to the trash folder on this PC. Your Vercel site and connected accounts are not touched.`)) return;
    try { await api(`/api/biz/${b.id}`, { method: "DELETE" }); setLast(""); Biz.toast("Business deleted"); await loadList(); newBusiness(); }
    catch (e) { Biz.toast(e.message, true); }
  }

  function wireTop() {
    $("biz-switch").onclick = async (e) => {
      const anchor = e.currentTarget;
      await loadList();
      Biz.menu(anchor, [
        { head: "Your businesses" },
        ...businesses.map((b) => ({ html: `${Biz.logoHtml(b, "width:24px;height:24px;font-size:11px")}<span>${esc(b.name || "New business")}<small>${esc(b.pending ? `${b.pending} waiting for you` : b.stage === "onboarding" ? "Setting up" : b.shift === "working" ? "Canto is working" : "")}</small></span>`, on: b.id === Biz.bizId, run: () => open(b.id) })),
        "-",
        { icon: "plus", label: "New business", run: newBusiness },
      ]);
    };
    document.querySelectorAll("#bz-tabs [data-tab]").forEach((b) => (b.onclick = () => show(b.dataset.tab)));
    $("btn-approvals").onclick = () => { show("home"); Biz.ws.WM.open("approvals", { by: "owner" }); };
    $("btn-chat").onclick = () => Biz.chat.open();
    $("btn-bell").onclick = (e) => {
      const S = Biz.state || {};
      const items = [
        ...(S.approvals || []).filter((a) => a.status === "pending").map((a) => ({ icon: "inbox", label: a.title, sub: "Waiting for your OK", run: () => { show("home"); Biz.ws.WM.open("approvals", { by: "owner" }); } })),
        ...(S.mail || []).filter((m) => m.folder === "replies" && !m.read).map((m) => ({ icon: "reply", label: `${m.from_name || m.from} replied`, sub: m.subject, run: () => { show("home"); Biz.ws.WM.open("mail", { by: "owner", view: "replies" }); } })),
      ];
      Biz.menu(e.currentTarget, items.length ? [{ head: "Notifications" }, ...items] : [{ head: "Nothing new" }], { alignRight: true });
    };
  }

  /* ── model picker: which AI model Canto uses for this business ── */
  let models = null;
  async function loadModels() {
    if (Biz.demo) return (models = [{ id: "@cf/google/gemma-4-26b-a4b-it", label: "Gemma 4 26B", provider: "Cloudflare", free: true, recommended: true },
      { id: "glm-4.5-flash", label: "GLM 4.5 Flash", provider: "Z.ai", free: true, recommended: true }]);
    try { models = (await api("/api/biz/models")).models || []; } catch { models = models || []; }
    return models;
  }
  function currentModel() { return ((Biz.state && Biz.state.business && Biz.state.business.settings) || {}).model || ""; }
  function paintModel() {
    const id = currentModel();
    const m = (models || []).find((x) => x.id === id);
    $("model-name").textContent = id ? (m ? m.label : id.split("/").pop()) : "Auto";
  }
  async function modelPicker(anchor) {
    await loadModels();
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("model-pop");
    m.innerHTML = `<h4>AI model</h4><p>The model Canto thinks with for this business. A paid model is used on its own; free models fall back to each other when one is busy.</p>
      <label class="mp-search">${icon("search", "sm")}<input placeholder="Search models" autocomplete="off"></label><div class="mp-list"></div>`;
    m.onclick = (e) => e.stopPropagation();
    const list = m.querySelector(".mp-list"), inp = m.querySelector("input");
    const pick = async (id) => {
      try {
        if (!Biz.demo) await api(`/api/biz/${Biz.bizId}/settings`, { method: "PATCH", body: { settings: { model: id } } });
        Biz.state.business.settings = { ...(Biz.state.business.settings || {}), model: id };
        paintModel();
        Biz.closeMenu();
        Biz.toast(id ? `Canto will use ${$("model-name").textContent} from its next step` : "Canto will use CantoWork's default model");
      } catch (e) { Biz.toast(e.message, true); }
    };
    const draw = () => {
      const q = inp.value.trim().toLowerCase(), cur = currentModel();
      const rows = (models || []).filter((x) => !q || `${x.label} ${x.id} ${x.provider}`.toLowerCase().includes(q));
      const row = (x) => `<button class="m-item ${x.id === cur ? "on" : ""}" data-id="${esc(x.id)}"><span class="mp-ico">${icon("cpu", "sm")}</span><span style="flex:1;min-width:0">${esc(x.label)}<small>${esc(x.provider || "")}${x.free ? " · free" : ""}</small></span>${x.id === cur ? `<span class="ck">${icon("check", "sm")}</span>` : ""}</button>`;
      const rec = rows.filter((x) => x.recommended), rest = rows.filter((x) => !x.recommended);
      list.innerHTML = (!q ? `<button class="m-item ${!cur ? "on" : ""}" data-id=""><span class="mp-ico">${icon("sparkle", "sm")}</span><span style="flex:1">Auto<small>CantoWork's default model, then backups</small></span>${!cur ? `<span class="ck">${icon("check", "sm")}</span>` : ""}</button>` : "")
        + (rec.length ? `<div class="m-head">Recommended for Canto · free</div>${rec.map(row).join("")}` : "")
        + (rest.length ? `<div class="m-head">All models</div>${rest.map(row).join("")}` : "")
        + (!rows.length ? `<div class="m-head">No models match “${esc(q)}”</div>` : "");
      list.querySelectorAll("[data-id]").forEach((b) => (b.onclick = () => pick(b.dataset.id)));
    };
    inp.oninput = draw;
    draw();
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, r.right - m.offsetWidth) + "px";
    setTimeout(() => inp.focus(), 30);
  }

  function themePicker(anchor) {
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("theme-pop");
    m.innerHTML = `<h4>Workspace theme</h4><p>The scene behind Canto's workspace.</p><div class="theme-grid"></div>`;
    const g = m.querySelector(".theme-grid");
    for (const t of BizThemes.list) {
      const b = h(`<button class="theme-opt ${t.id === BizThemes.current ? "on" : ""}"><canvas></canvas>${esc(t.name)}</button>`);
      g.appendChild(b);
      BizThemes.run(b.querySelector("canvas"), t.id, { thumb: true, still: true });
      b.onclick = (e) => { e.stopPropagation(); BizThemes.apply(t.id); g.querySelectorAll(".theme-opt").forEach((x) => x.classList.toggle("on", x === b)); };
    }
    m.onclick = (e) => e.stopPropagation();
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, r.right - m.offsetWidth) + "px";
  }

  async function init() {
    BizThemes.apply(BizThemes.saved());
    $("btn-theme").onclick = (e) => { e.stopPropagation(); themePicker(e.currentTarget); };
    $("btn-model").onclick = (e) => { e.stopPropagation(); modelPicker(e.currentTarget); };
    Biz.on("state", () => { if (models) paintModel(); else loadModels().then(paintModel); });
    Biz.hydrate(); Biz.paintAvatars();
    wireTop();
    Biz.ws.init();
    Biz.on("state", paintTop);
    Biz.on("patch", paintTop);
    Biz.on("state", () => { if (view === "build") BizApps.get("build").renderFull($("view-build"), Biz.state || {}); });
    if (Biz.params.get("demo") === "1") {
      await new Promise((res) => { const s = document.createElement("script"); s.src = "biz/demo.js?v=2"; s.onload = res; s.onerror = res; document.body.appendChild(s); });
    }
    await start();
  }

  Biz.main = { show, tab, open, adopt, newBusiness, deleteBiz, start };
  init();
})();

/* reopen here on the next launch (app.js reads it) */
try { localStorage.setItem("cw:lastPage", JSON.stringify("business.html")); sessionStorage.setItem("cw:booted", "1"); } catch { /* storage blocked */ }
