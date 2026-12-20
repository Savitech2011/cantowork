/* ═══════════════════════════════════════════════════════════════════════
   Business Builder — cards under Canto's screen
     Website · Revenue (7D/30D/90D/12M) · Visitors (Website/Social + globe)
     Inbox (All/Email/Social) · Pipeline · Schedule
   Every card shows real numbers or says how to get them — never invented
   figures. Charts are drawn honestly: no data means a flat line.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const { $, h, esc, icon, money, ago } = Biz;
  const A = BizApps;
  let thumb = null, globe = null, revRange = "30D", visTab = "website", inboxTab = "all";

  function card(title, sub, open, cls = "") {
    const el = h(`<article class="card ${cls}"><div class="card-head"><h3>${esc(title)}</h3>${sub ? `<small>${esc(sub)}</small>` : ""}<span class="flex"></span>${open ? `<button class="ib" title="Open">${icon("arrowUpRight", "sm")}</button>` : ""}</div><div class="card-in"></div></article>`);
    if (open) el.querySelector(".card-head .ib").onclick = open;
    return el;
  }
  const open = (app, view) => () => { Biz.main.tab("home"); Biz.ws.WM.open(app, { by: "owner", view }); $("screen").scrollIntoView({ behavior: "smooth", block: "start" }); };

  /* ── website ── */
  function website(S) {
    const site = S.site || {}, ver = (site.versions || [])[0];
    const el = card("Build", "", () => Biz.main.tab("build"));
    const box = el.querySelector(".card-in");
    if (!ver) {
      box.appendChild(h(`<div class="site-thumb empty-site">${site.building ? '<span class="spin"></span>Canto is building your website…' : `${icon("layout")}<span>No website yet. Canto builds it from your plan, and you publish it to your own Vercel.</span>`}</div>`));
      return el;
    }
    if (!thumb || thumb.dataset.v !== ver.id) {
      thumb = h(`<div class="site-thumb" data-v="${esc(ver.id)}"><iframe title="Website" tabindex="-1" sandbox></iframe><span class="url"></span></div>`);
      const fr = thumb.querySelector("iframe"); if (ver.html) fr.srcdoc = ver.html; else if (ver.url) fr.src = ver.url;
    }
    const live = site.live_url;
    thumb.querySelector(".url").innerHTML = live ? `<span class="dot"></span>${esc(live.replace(/^https?:\/\//, ""))}` : `<span class="dot off"></span>Not published · version ${ver.n}`;
    box.appendChild(thumb);
    return el;
  }

  /* ── revenue ── */
  function revenue(S) {
    const rv = S.revenue || {};
    const el = card("Revenue", { "7D": "Last 7 days", "30D": "Last 30 days", "90D": "Last 90 days", "12M": "Last 12 months" }[revRange], null);
    const head = el.querySelector(".card-head");
    const seg = h(`<div class="seg">${["7D", "30D", "90D", "12M"].map((r) => `<button class="${r === revRange ? "on" : ""}" data-r="${r}">${r}</button>`).join("")}</div>`);
    seg.querySelectorAll("button").forEach((b) => (b.onclick = () => { revRange = b.dataset.r; render(); }));
    head.appendChild(seg);
    const box = el.querySelector(".card-in");
    const series = (rv.series && rv.series[revRange]) || [];
    const total = rv.totals ? rv.totals[revRange] || 0 : rv.total || 0;
    box.appendChild(h(`<div><div class="big-num">${money(total, rv.currency || "USD")}</div><div class="sub-num">${rv.connected ? `${rv.count || 0} payments in your Stripe` : "Payments aren't on yet"}</div></div>`));
    const chart = h(`<div class="chart">${lineChart(series, !series.length)}<div class="c-axis">${axis(revRange).map((t) => `<span>${t}</span>`).join("")}</div></div>`);
    if (!rv.connected || !series.some((v) => v > 0)) {
      const em = h(`<div class="c-empty"><span>Your first sale will show here</span>${rv.connected ? "" : '<button class="btn">Set up payments</button>'}</div>`);
      const b = em.querySelector("button"); if (b) b.onclick = () => Biz.connectApp("stripe");
      chart.appendChild(em);
    }
    box.appendChild(chart);
    return el;
  }
  function axis(r) {
    const now = new Date(), days = { "7D": 7, "30D": 30, "90D": 90, "12M": 365 }[r];
    const f = (d) => d.toLocaleDateString(undefined, r === "12M" ? { month: "short" } : { month: "short", day: "numeric" });
    const a = new Date(now - days * 864e5), m = new Date(now - (days / 2) * 864e5);
    return [f(a), f(m), f(now)];
  }
  function lineChart(series, empty) {
    const n = Math.max(series.length, 2), vals = series.length ? series : [0, 0];
    const max = Math.max(...vals, 1);
    const pts = vals.map((v, i) => [(i / (n - 1)) * 300, 96 - (v / max) * 80]);
    const d = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
    const last = pts[pts.length - 1];
    return `<svg viewBox="0 0 300 100" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id="rvg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5b8cff" stop-opacity="${empty ? 0 : 0.3}"/><stop offset="1" stop-color="#5b8cff" stop-opacity="0"/></linearGradient></defs>
      <path d="${d} L300 100 L0 100 Z" fill="url(#rvg)"/>
      <path d="${d}" fill="none" stroke="${empty ? "var(--hair-2)" : "#5b8cff"}" stroke-width="2.5" vector-effect="non-scaling-stroke" stroke-linecap="round"/>
      <circle cx="${last[0]}" cy="${last[1]}" r="4" fill="var(--t1)" vector-effect="non-scaling-stroke"/></svg>`;
  }

  /* ── visitors ── */
  function visitors(S) {
    const vi = S.visitors || {}, so = S.social_stats || {};
    const el = card("Visitors", "Last 7 days", null);
    const box = el.querySelector(".card-in");
    const tabs = h(`<div class="vis-tabs"><button class="${visTab === "website" ? "on" : ""}" data-t="website">Website</button><button class="${visTab === "social" ? "on" : ""}" data-t="social">Social</button></div>`);
    tabs.querySelectorAll("button").forEach((b) => (b.onclick = () => { visTab = b.dataset.t; render(); }));
    box.appendChild(tabs);
    const rows = visTab === "website"
      ? [["Visits", vi.visits], ["Page views", vi.views], ["Visiting now", vi.now], ["Top country", vi.top_country]]
      : [["Followers", so.followers], ["Post views", so.views], ["Engagement", so.engagement], ["Top network", so.top]];
    const wrap = h(`<div class="vis-wrap"><div class="kv">${rows.map(([k, v]) => `<span>${k}</span><b>${v == null || v === "" ? "—" : esc(v)}</b>`).join("")}</div><canvas class="globe" aria-hidden="true"></canvas></div>`);
    box.appendChild(wrap);
    const connected = visTab === "website" ? vi.connected : so.connected;
    if (!connected) box.appendChild(h(`<div class="vis-note">${visTab === "website" ? "Numbers appear once your site is live on your Vercel with Web Analytics turned on." : "Numbers appear once a social account is connected."}</div>`));
    const cv = wrap.querySelector("canvas");
    if (globe) globe.stop();
    globe = spinGlobe(cv, vi.points || []);
    return el;
  }

  /* a dotted globe that turns slowly — points on a Fibonacci sphere, shaded by depth */
  function spinGlobe(canvas, hits) {
    const ctx = canvas.getContext("2d");
    const N = 1300, pts = [];
    for (let i = 0; i < N; i++) {
      const y = 1 - (i / (N - 1)) * 2, r = Math.sqrt(1 - y * y), th = i * 2.399963;
      pts.push([Math.cos(th) * r, y, Math.sin(th) * r]);
    }
    let raf = 0, alive = true, rot = 0, W = 0;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    function size() { const b = canvas.getBoundingClientRect(); W = Math.max(60, b.width); const d = Math.min(devicePixelRatio || 1, 2); canvas.width = W * d; canvas.height = W * d; ctx.setTransform(d, 0, 0, d, 0, 0); }
    function draw() {
      const dark = document.documentElement.getAttribute("data-theme") === "dark";
      const c = W / 2, R = W * 0.44;
      ctx.clearRect(0, 0, W, W);
      const g = ctx.createRadialGradient(c - R * 0.3, c - R * 0.35, R * 0.1, c, c, R * 1.05);
      g.addColorStop(0, dark ? "rgba(120,150,230,0.22)" : "rgba(90,120,220,0.12)"); g.addColorStop(1, dark ? "rgba(40,60,120,0.05)" : "rgba(90,120,220,0.02)");
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(c, c, R, 0, 6.283); ctx.fill();
      ctx.strokeStyle = dark ? "rgba(140,170,255,0.25)" : "rgba(60,90,200,0.18)"; ctx.lineWidth = 1; ctx.stroke();
      const cs = Math.cos(rot), sn = Math.sin(rot), tilt = 0.35, ct = Math.cos(tilt), st = Math.sin(tilt);
      for (const [x, y, z] of pts) {
        const x1 = x * cs + z * sn, z1 = -x * sn + z * cs;
        const y2 = y * ct - z1 * st, z2 = y * st + z1 * ct;
        if (z2 < -0.15) continue;
        const a = Math.max(0, z2) * 0.85 + 0.08;
        ctx.fillStyle = dark ? `rgba(150,180,255,${a})` : `rgba(50,80,190,${a * 0.75})`;
        ctx.fillRect(c + x1 * R - 0.8, c + y2 * R - 0.8, 1.7, 1.7);
      }
      if (!reduce) rot += 0.0035;
      if (alive && !reduce && !document.hidden) raf = requestAnimationFrame(draw);
    }
    const ro = new ResizeObserver(() => { size(); if (!raf) draw(); }); ro.observe(canvas);
    size(); draw();
    const vis = () => { if (!document.hidden && alive && !raf) draw(); };
    document.addEventListener("visibilitychange", vis);
    return { stop() { alive = false; cancelAnimationFrame(raf); raf = 0; ro.disconnect(); document.removeEventListener("visibilitychange", vis); } };
  }

  /* ── inbox ── */
  function inbox(S) {
    const waiting = (S.approvals || []).filter((a) => a.status === "pending").length;
    const el = card("Inbox", waiting ? `${waiting} waiting for your OK` : "", open("mail", "replies"), "");
    const box = el.querySelector(".card-in");
    const seg = h(`<div class="seg" style="align-self:flex-start;margin-bottom:12px">${[["all", "All"], ["email", "Email"], ["social", "Social"]].map(([k, n]) => `<button class="${k === inboxTab ? "on" : ""}" data-t="${k}">${n}</button>`).join("")}</div>`);
    seg.querySelectorAll("button").forEach((b) => (b.onclick = () => { inboxTab = b.dataset.t; render(); }));
    box.appendChild(seg);
    const mail = (S.mail || []).filter((m) => m.folder === "replies").map((m) => ({ kind: "email", who: m.from_name || m.from, subj: m.subject, text: m.body, ts: m.ts, unread: !m.read, open: open("mail", "replies") }));
    const soc = (S.conversations || []).filter((c) => c.network !== "email").map((c) => { const l = (c.messages || []).slice(-1)[0] || {}; return { kind: "social", who: c.who, subj: (A.NET[c.network] || {}).n || c.network, text: l.text, ts: l.ts, unread: c.unread, open: open("messages") }; });
    const items = [...(inboxTab !== "social" ? mail : []), ...(inboxTab !== "email" ? soc : [])].sort((a, b) => (b.ts || 0) - (a.ts || 0)).slice(0, 4);
    if (!items.length) {
      box.appendChild(h(`<div class="empty" style="padding:10px">${icon("inbox")}<p>${S.connections && S.connections.gmail ? "Replies to Canto's emails and messages from your accounts land here." : "Connect Gmail and replies to Canto's emails land here."}</p></div>`));
      return el;
    }
    for (const it of items) {
      const r = h(`<div class="inbox-row">${it.unread ? '<span class="unread"></span>' : '<span style="width:8px;flex:none"></span>'}${Biz.letter(it.who)}<div style="min-width:0;flex:1"><div style="display:flex;justify-content:space-between;gap:8px"><span class="who">${esc(it.who)}</span><span class="faint" style="font-size:13px">${ago(it.ts)}</span></div><div class="subj">${esc(it.subj || "")}</div><p>${esc((it.text || "").replace(/\s+/g, " "))}</p></div></div>`);
      r.onclick = it.open;
      box.appendChild(r);
    }
    return el;
  }

  /* ── pipeline ── */
  function pipeline(S) {
    const leads = S.leads || [];
    const el = card("Pipeline", leads.length ? `${leads.length} leads` : "", open("leads"));
    const box = el.querySelector(".card-in");
    const C = { new: "#a8a4c8", researched: "#9a8fff", drafted: "#f5a524", contacted: "#45c4fa", replied: "#5b8cff", interested: "#20c997", won: "#0b8a62", lost: "#e5484d" };
    if (!leads.length) { box.appendChild(h(`<div class="empty" style="padding:10px">${icon("target")}<p>No leads yet. Canto finds people who could genuinely buy and keeps track of each one.</p></div>`)); return el; }
    const counts = A.STAGES.map(([k, n]) => [k, n, leads.filter((l) => l.stage === k).length]).filter((c) => c[2]);
    const talking = leads.filter((l) => ["replied", "interested", "won"].includes(l.stage)).length;
    box.appendChild(h(`<div><div class="big-num">${talking}</div><div class="sub-num">talking with you</div></div>`));
    box.appendChild(h(`<div class="pipe">${counts.map(([k, , n], i) => `<span style="width:${(n / leads.length) * 100}%;background:${C[k]};animation-delay:${i * 80}ms" title="${k}: ${n}"></span>`).join("")}</div>`));
    box.appendChild(h(`<div class="legend">${counts.map(([k, n, c]) => `<span><i style="background:${C[k]}"></i>${c} ${esc(n.toLowerCase())}</span>`).join("")}</div>`));
    return el;
  }

  /* ── schedule ── */
  function schedule(S) {
    const t = new Date();
    const el = card("Schedule", t.toLocaleDateString(undefined, { month: "long", year: "numeric" }), open("schedule"));
    const items = S.schedule || [];
    const y = t.getFullYear(), m = t.getMonth();
    const startDow = (new Date(y, m, 1).getDay() + 6) % 7, days = new Date(y, m + 1, 0).getDate(), prevDays = new Date(y, m, 0).getDate();
    const has = new Set(items.map((i) => { const d = new Date(i.at * 1000); return d.getMonth() === m ? d.getDate() : -1; }));
    let html = `<div class="mini-cal">${["M", "T", "W", "T", "F", "S", "S"].map((d) => `<span class="h">${d}</span>`).join("")}`;
    for (let i = startDow; i > 0; i--) html += `<span class="d out">${prevDays - i + 1}</span>`;
    for (let d = 1; d <= days; d++) html += `<span class="d ${d === t.getDate() ? "today" : ""} ${has.has(d) ? "has" : ""}">${d}</span>`;
    const tail = (7 - ((startDow + days) % 7)) % 7;
    for (let d = 1; d <= tail; d++) html += `<span class="d out">${d}</span>`;
    el.querySelector(".card-in").innerHTML = html + "</div>";
    return el;
  }

  function render() {
    const S = Biz.state;
    const box = $("cards");
    if (!S || !S.business) { box.innerHTML = ""; if (globe) { globe.stop(); globe = null; } return; }
    const first = !box.children.length;
    box.innerHTML = "";
    for (const f of [website, revenue, visitors, inbox, pipeline, schedule]) {
      const c = f(S);
      if (!first) c.style.animation = "none";
      box.appendChild(c);
    }
    box.querySelectorAll("[data-c]").forEach((b) => (b.onclick = () => Biz.connectApp(b.dataset.c)));
    Biz.hydrate(box);
  }

  let tm = null;
  Biz.on("state", render);
  Biz.on("patch", () => { clearTimeout(tm); tm = setTimeout(render, 300); });
  Biz.cards = { render };
})();
