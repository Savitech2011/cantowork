/* ═══════════════════════════════════════════════════════════════════════
   Business Builder — onboarding
     choose:  I have an idea · I have a website · Surprise me
     detail:  the idea / the domain / a few optional constraints
     working: Canto researching (steps stream in as events)
     plan:    review the plan, pick how Canto asks, start working
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const { $, h, esc, icon, tile } = Biz;
  let step = "choose", mode = null, list = [], drawn = "";

  const CHOICES = [
    { id: "idea", title: "I have an idea", text: "Tell Canto what you want to build. It researches the market and the people who'd buy it, then turns the idea into a working business.", ic: "idea", art: "linear-gradient(135deg,rgba(139,127,255,.22),rgba(79,139,255,.14))", t: "linear-gradient(160deg,#9a8fff,#5b4cf0)" },
    { id: "website", title: "I have a website", text: "Give Canto your site. It reads what you sell and who it's for, looks at how the business runs today, and finds ways to grow it.", ic: "globe", art: "linear-gradient(135deg,rgba(34,211,238,.22),rgba(16,185,129,.14))", t: "linear-gradient(160deg,#3fdcf2,#0891b2)" },
    { id: "surprise", title: "Surprise me", text: "Canto looks for real demand — people searching, complaining, paying competitors — and picks an opportunity worth building. Then it builds it.", ic: "dice", art: "linear-gradient(135deg,rgba(245,165,36,.24),rgba(226,61,104,.14))", t: "linear-gradient(160deg,#ffb067,#f2711c)" },
  ];
  const EXAMPLES = [
    "Meal-prep delivery for night-shift nurses in Manchester",
    "Bookkeeping for independent coffee shops",
    "A Chrome extension that summarises long contracts",
    "Weekend pottery classes for corporate teams",
  ];

  function render() {
    const v = $("view-onboard");
    v.innerHTML = "";
    const S = Biz.state;
    if (step === "working" && S && S.business && S.business.plan && S.business.plan.ready) step = "plan";
    const box = h(`<div class="ob ${drawn === step ? "still" : ""}"></div>`);
    drawn = step;
    if (step === "choose") choose(box);
    else if (step === "detail") detail(box);
    else if (step === "working") working(box, S);
    else if (step === "plan") plan(box, S);
    v.appendChild(box);
    Biz.hydrate(v); Biz.paintAvatars(v);
  }

  function choose(box) {
    box.appendChild(h(`<div class="ob-hello"><span class="big-av" data-canto></span>
      <h1>Hi, I'm Canto.<br>Let's build your business.</h1>
      <p>I'm your AI employee. I research, build your website, find customers, write to them, post and run ads — and I check with you before anything goes out.</p></div>`));
    const grid = h(`<div class="ob-choices"></div>`);
    for (const c of CHOICES) {
      const b = h(`<button class="ob-card" data-mode="${c.id}"><div class="art" style="--art:${c.art}"><span class="tile" style="--tile:${c.t}">${icon(c.ic)}</span></div>
        <h3>${esc(c.title)}</h3><p>${esc(c.text)}</p><span class="go">Start ${icon("arrowRight", "sm")}</span></button>`);
      b.onclick = () => { mode = c.id; step = "detail"; render(); };
      grid.appendChild(b);
    }
    box.appendChild(grid);
    if (list.length) {
      const l = h(`<div class="ob-list"><h4>Your businesses</h4></div>`);
      for (const b of list) {
        const r = h(`<button class="ob-biz">${Biz.logoHtml(b)}<div class="t">${esc(b.name || "New business")}<small>${esc(b.tagline || ({ onboarding: "Setting up", active: "Canto is working on it" }[b.stage] || b.stage || ""))}</small></div>${b.pending ? `<span class="chip amber">${b.pending} waiting</span>` : ""}${icon("chevRight", "sm")}</button>`);
        r.onclick = () => Biz.main.open(b.id);
        l.appendChild(r);
      }
      box.appendChild(l);
    }
  }

  const PICKS = {
    where: { label: "Where", opts: ["Anywhere / online", "Near me (local)", "My country"] },
    budget: { label: "Budget", opts: ["Under $100", "$100–$1,000", "$1,000+"] },
    time: { label: "Time", opts: ["A few hours a week", "Part-time", "Full-time"] },
    kind: { label: "Kind", opts: ["Service", "Digital product", "Physical product", "Software"] },
  };
  const picked = {};

  function detail(box) {
    const c = CHOICES.find((x) => x.id === mode);
    const back = h(`<button class="btn btn-ghost sm ob-back">${icon("chevRight", "sm").replace('class="i', 'style="transform:rotate(180deg)" class="i')}Back</button>`);
    back.onclick = () => { step = "choose"; render(); };
    box.appendChild(back);
    const titles = { idea: ["What do you want to build?", "Say it however it comes to you — who it's for, what it does, where."], website: ["What's your website?", "Canto reads your public pages to learn what you sell and who buys it, then finds where it can help first."], surprise: ["Let Canto find an opportunity", "Canto looks for real demand — not random ideas — and explains why it picked one before building anything."] }[mode];
    box.appendChild(h(`<div class="ob-hello"><span class="big-av" data-canto="${mode === "surprise" ? "think" : "idle"}"></span><h1 style="font-size:38px">${esc(titles[0])}</h1><p>${esc(titles[1])}</p></div>`));
    const wrap = h(`<div class="ob-detail"></div>`);
    let form;
    if (mode === "idea") {
      form = h(`<form class="ob-composer"><div class="oc-card">
        <textarea name="text" maxlength="2000" placeholder="e.g. A booking app for dog groomers in Austin…" required></textarea>
        <div class="oc-foot"><span class="oc-hint">${icon("sparkle", "sm")}Canto asks if anything important is missing</span><span class="flex"></span>
        <button class="btn btn-primary" type="submit">Start with this idea ${icon("arrowRight", "sm")}</button></div></div></form>`);
      wrap.appendChild(form);
      const ex = h(`<div class="ob-examples">${EXAMPLES.map((e) => `<button type="button">${esc(e)}</button>`).join("")}</div>`);
      ex.querySelectorAll("button").forEach((b) => (b.onclick = () => { const t = form.querySelector("textarea"); t.value = b.textContent; t.focus(); grow(t); }));
      wrap.appendChild(ex);
    } else if (mode === "website") {
      form = h(`<form class="ob-composer"><div class="oc-card"><div class="oc-line">${icon("globe")}
        <input name="text" placeholder="yourbusiness.com" autocomplete="url" required spellcheck="false">
        <button class="btn btn-primary" type="submit">Read my website ${icon("arrowRight", "sm")}</button></div></div></form>`);
      wrap.appendChild(form);
      wrap.appendChild(h(`<p class="muted" style="text-align:center;font-size:13.5px">${icon("lock", "sm")} Canto only reads public pages. Nothing on your site is changed.</p>`));
    } else {
      form = h(`<form class="ob-composer"><div class="oc-card">
        <div class="pick-row"></div>
        <textarea name="text" maxlength="1000" placeholder="Skills, interests, things to avoid… (optional)" style="min-height:64px;padding-top:12px"></textarea>
        <div class="oc-foot"><span class="oc-hint">${icon("info", "sm")}Everything here is optional</span><span class="flex"></span>
        <button class="btn btn-primary" type="submit">Find me an opportunity ${icon("arrowRight", "sm")}</button></div></div></form>`);
      const row = form.querySelector(".pick-row");
      const paint = () => {
        row.innerHTML = "";
        for (const [k, p] of Object.entries(PICKS)) {
          const b = h(`<button type="button" class="pick ${picked[k] ? "set" : ""}"><small>${p.label}</small>${esc(picked[k] || "Any")}${icon("chevDown", "sm")}</button>`);
          b.onclick = (e) => { e.stopPropagation(); Biz.menu(b, [{ head: p.label }, { label: "Any", on: !picked[k], run: () => { delete picked[k]; paint(); } }, ...p.opts.map((o) => ({ label: o, on: picked[k] === o, run: () => { picked[k] = o; paint(); } }))]); };
          row.appendChild(b);
        }
        Biz.hydrate(row);
      };
      paint();
      wrap.appendChild(form);
    }
    const ta = form.querySelector("textarea");
    if (ta) { ta.addEventListener("input", () => grow(ta)); ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) form.requestSubmit(); }); }
    form.onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      const text = String(fd.get("text") || "").trim();
      const constraints = mode === "surprise" ? { ...picked } : {};
      const btn = form.querySelector("[type=submit]");
      btn.disabled = true;
      try {
        const r = await Biz.api("/api/biz", { body: { mode, text, constraints } });
        step = "working";
        Biz.main.adopt(r.state);
        Biz.send({ type: "onboard" });
      } catch (err) { Biz.toast(err.message, true); btn.disabled = false; }
    };
    box.appendChild(wrap);
    setTimeout(() => { const f = form.querySelector("textarea,input"); f && f.focus(); }, 80);
  }
  function grow(t) { t.style.height = "auto"; t.style.height = Math.min(260, t.scrollHeight) + "px"; }

  function working(box, S) {
    const b = (S && S.business) || {};
    const steps = (b.plan && b.plan.steps) || defaultSteps(b.mode);
    box.appendChild(h(`<div class="ob-hello"><span class="big-av" data-canto="think"></span><h1 style="font-size:30px">${esc({ idea: "Getting to know your idea", website: "Reading your website", surprise: "Looking for a real opportunity" }[b.mode] || "Getting started")}</h1>
      <p>This takes a few minutes. You can leave — Canto keeps going and the plan will be waiting.</p></div>`));
    const list = h(`<div class="ob-steps"></div>`);
    for (const s of steps) {
      list.appendChild(h(`<div class="ob-step ${s.state || ""}"><span class="st">${s.state === "done" ? icon("check", "sm") : s.state === "on" ? '<span class="spin"></span>' : icon("clock", "sm")}</span><span>${esc(s.label)}</span>${s.note ? `<small>${esc(s.note)}</small>` : ""}</div>`));
    }
    box.appendChild(list);
    if (b.plan && b.plan.error) {
      box.appendChild(h(`<div class="ob-note">${icon("info")}<div style="flex:1"><b>Canto got stuck.</b> ${esc(b.plan.error)}</div><button class="btn sm" data-retry>Retry</button></div>`));
      box.querySelector("[data-retry]").onclick = () => BizApps.action("/plan/retry", {});
    } else {
      box.appendChild(h(`<div class="ob-note">${icon("clock")}<div style="flex:1">Canto is doing real research on the web — this usually takes a few minutes. You can close this page; the plan will be waiting.</div><button class="btn sm" data-home>Watch Canto work</button></div>`));
      box.querySelector("[data-home]").onclick = () => Biz.main.show("home");
    }
  }
  function defaultSteps(m) {
    const first = { idea: "Understanding your idea", website: "Reading your website", surprise: "Scanning for unmet demand" }[m] || "Understanding the business";
    return [{ label: first, state: "on" }, { label: "Researching the market and competitors" }, { label: "Finding who would buy it" }, { label: "Checking it can make money" }, { label: "Writing your plan" }];
  }

  function plan(box, S) {
    const b = S.business, p = b.plan || {};
    let chosen = (b.policy && b.policy.mode) || "ask_first";
    box.appendChild(h(`<div class="ob-hello"><span class="big-av" data-canto></span><h1 style="font-size:30px">Here's the plan</h1><p>Change anything you like — click any text to edit it. Canto starts as soon as you say go.</p></div>`));
    const el = h(`<div class="plan">
      <div class="p-card full"><h4>Business</h4><div class="p-name" contenteditable="true" data-k="name">${esc(p.name || b.name || "")}</div><div class="p-tag" contenteditable="true" data-k="tagline">${esc(p.tagline || "")}</div></div>
      <div class="p-card"><h4>What it sells</h4><div class="p-body" contenteditable="true" data-k="offer">${esc(p.offer || "")}</div>
        <h4 style="margin-top:14px">Who buys it</h4><div class="p-body" contenteditable="true" data-k="audience">${esc(p.audience || "")}</div>
        <h4 style="margin-top:14px">Pricing</h4><div class="p-body" contenteditable="true" data-k="pricing">${esc(p.pricing || "")}</div>
        ${p.why ? `<h4 style="margin-top:14px">Why this can work</h4><div class="muted" style="line-height:1.55">${esc(p.why)}</div>` : ""}</div>
      <div class="p-card"><h4>First 30 days</h4><ul class="goals">${(p.goals || []).map((g, i) => `<li><span class="n">${i + 1}</span><span contenteditable="true" data-goal="${i}">${esc(g)}</span></li>`).join("")}</ul>
        ${p.channels && p.channels.length ? `<h4 style="margin-top:14px">Where customers come from</h4><div style="display:flex;gap:6px;flex-wrap:wrap">${p.channels.map((c) => `<span class="chip iris">${esc(c)}</span>`).join("")}</div>` : ""}</div>
      <div class="p-card full"><h4>How should Canto work?</h4><div class="mode-pick">
        <button data-m="ask_first"><b>Ask me first</b>Canto drafts emails, posts and site changes, and waits for your OK. Recommended to start.</button>
        <button data-m="on_his_own"><b>Work on its own</b>Canto sends, posts and publishes by itself and tells you after. Money is always your call.</button></div></div>
    </div>`);
    const paintMode = () => el.querySelectorAll("[data-m]").forEach((x) => x.classList.toggle("on", x.dataset.m === chosen));
    el.querySelectorAll("[data-m]").forEach((x) => (x.onclick = () => { chosen = x.dataset.m; paintMode(); }));
    paintMode();
    box.appendChild(el);
    const foot = h(`<div class="ob-foot"><button class="btn btn-ghost lg" data-chat>${icon("chat", "sm")}Talk it through</button><button class="btn btn-primary lg" data-go data-act="plan.approve">${icon("play", "sm")}Start working</button></div>`);
    foot.querySelector("[data-chat]").onclick = () => Biz.chat.open("About the plan: ");
    foot.querySelector("[data-go]").onclick = async (e) => {
      const edits = {};
      el.querySelectorAll("[data-k]").forEach((n) => (edits[n.dataset.k] = n.innerText.trim()));
      edits.goals = [...el.querySelectorAll("[data-goal]")].map((n) => n.innerText.trim()).filter(Boolean);
      e.currentTarget.disabled = true;
      const r = await BizApps.action("/plan/approve", { plan: edits, mode: chosen });
      if (r) { step = "choose"; Biz.main.show("home"); }
      else e.currentTarget.disabled = false;
    };
    box.appendChild(foot);
  }

  Biz.on("state", () => { if ($("view-onboard").classList.contains("on") && step !== "choose" && step !== "detail") render(); });
  Biz.on("patch", () => { if ($("view-onboard").classList.contains("on") && step === "working") render(); });
  Biz.onboard = {
    show(s = "choose", businesses) { step = s; if (businesses) list = businesses; render(); },
    get step() { return step; },
  };
})();
