/* ═══════════════════════════════════════════════════════════════════════
   Business Builder — core: API, live socket, state, small UI helpers,
   Canto's avatar and the app catalogue. Everything else hangs off window.Biz.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const { icon, hydrate } = window.BizIcons;
  const API = location.protocol.startsWith("http") && location.port !== "8090" ? "" : "http://127.0.0.1:5000";
  const params = new URLSearchParams(location.search);

  /* ── the apps on Canto's computer (dock order; "|" = separator) ── */
  const APPS = {
    research:  { name: "Research",  icon: "search",    tile: "linear-gradient(160deg,#5b9bff,#2f5bea)", size: [760, 480], desc: "Market, competitor and customer research with sources" },
    browser:   { name: "Browser",   icon: "globe",     tile: "linear-gradient(160deg,#9aa1b5,#5d6478)", size: [780, 500], desc: "The pages Canto reads" },
    leads:     { name: "Leads",     icon: "users",     tile: "linear-gradient(160deg,#2fd0b0,#0e8f7a)", size: [860, 520], desc: "Potential customers and where each one stands" },
    mail:      { name: "Mail",      icon: "mail",      tile: "linear-gradient(160deg,#45c4fa,#0284c7)", size: [880, 540], desc: "Outreach and replies from your own Gmail" },
    social:    { name: "Social",    icon: "heart",     tile: "linear-gradient(160deg,#ff7c98,#e23d68)", size: [860, 540], desc: "Posts for your connected accounts" },
    build:     { name: "Build",     icon: "layout",    tile: "linear-gradient(160deg,#9a8fff,#5b4cf0)", size: [900, 560], desc: "Your website: versions, preview and publishing" },
    ads:       { name: "Ads",       icon: "megaphone", tile: "linear-gradient(160deg,#ffb067,#f2711c)", size: [820, 540], desc: "Ad campaigns on your own ad accounts" },
    messages:  { name: "Messages",  icon: "messages",  tile: "linear-gradient(160deg,#5ee28a,#16a34a)", size: [800, 500], desc: "Every conversation in one place" },
    docs:      { name: "Documents", icon: "docText",   tile: "linear-gradient(160deg,#fdd662,#f59e0b)", size: [800, 500], desc: "Plans, sheets and decks" },
    image:     { name: "Image",     icon: "image",     tile: "linear-gradient(160deg,#3fdcf2,#0891b2)", size: [780, 500], desc: "Pictures and graphics" },
    videos:    { name: "Videos",    icon: "video",     tile: "linear-gradient(160deg,#ff8a9b,#e11d48)", size: [780, 500], desc: "Short videos and ad clips" },
    schedule:  { name: "Schedule",  icon: "calendar",  tile: "linear-gradient(160deg,#7c8494,#3b4252)", size: [820, 520], desc: "Work hours, posts and follow-ups" },
    library:   { name: "Library",   icon: "folder",    tile: "linear-gradient(160deg,#74b0ff,#2563eb)", size: [820, 520], desc: "Everything Canto made" },
    settings:  { name: "Settings",  icon: "settings",  tile: "linear-gradient(160deg,#b4b4bd,#71717a)", size: [720, 540], desc: "How Canto works for you" },
    approvals: { name: "Approvals", icon: "inbox",     tile: "linear-gradient(160deg,#b39dff,#7c3aed)", size: [820, 540], desc: "Things waiting for your OK" },
  };
  const DOCK = ["research", "browser", "|", "leads", "mail", "social", "build", "ads", "messages", "|",
    "docs", "image", "videos", "schedule", "|", "library", "|", "settings", "|", "approvals"];

  /* ── helpers ── */
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function h(html) { const t = document.createElement("template"); t.innerHTML = html.trim(); const n = t.content.firstElementChild; hydrate(n); return n; }
  function tile(app, cls = "") { const a = APPS[app] || {}; return `<span class="tile ${cls}" style="--tile:${a.tile}">${icon(a.icon || "app")}</span>`; }
  function ago(ts) {
    if (!ts) return "";
    const s = Math.max(0, Date.now() / 1000 - ts);
    if (s < 50) return "now";
    if (s < 3600) return `${Math.round(s / 60)}m`;
    if (s < 86400) return `${Math.round(s / 3600)}h`;
    return new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }
  function clock(ts) { return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); }
  function dayLabel(ts) {
    const d = new Date(ts * 1000), t = new Date();
    const y = new Date(); y.setDate(t.getDate() - 1);
    if (d.toDateString() === t.toDateString()) return "Today";
    if (d.toDateString() === y.toDateString()) return "Yesterday";
    return d.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });
  }
  const COLORS = ["#8b7fff", "#22b8d6", "#f08a24", "#10b981", "#e2557a", "#4f8bff", "#c25cff", "#d98a0b"];
  function colorFor(s) { let n = 0; for (const c of String(s || "")) n = (n * 31 + c.charCodeAt(0)) >>> 0; return COLORS[n % COLORS.length]; }
  function letter(name) { return `<span class="av-letter" style="--al:${colorFor(name)}">${esc(String(name || "?").trim()[0] || "?").toUpperCase()}</span>`; }
  function favicon(url) { try { return `https://www.google.com/s2/favicons?domain=${new URL(url).hostname}&sz=32`; } catch { return ""; } }
  function money(n, cur = "USD") { try { return new Intl.NumberFormat(undefined, { style: "currency", currency: cur, maximumFractionDigits: n % 1 ? 2 : 0 }).format(n || 0); } catch { return `$${n}`; } }

  function toast(msg, err = false) {
    const t = h(`<div class="toast ${err ? "err" : ""}">${esc(msg)}</div>`);
    $("toasts").appendChild(t);
    setTimeout(() => { t.style.transition = "opacity .3s"; t.style.opacity = "0"; setTimeout(() => t.remove(), 320); }, 3200);
  }

  let openMenu = null;
  function closeMenu() { if (openMenu) { openMenu.remove(); openMenu = null; } }
  function menu(anchor, items, opts = {}) {
    closeMenu();
    const m = h(`<div class="menu" role="menu"></div>`);
    for (const it of items) {
      if (it === "-") { m.appendChild(h(`<div class="m-sep"></div>`)); continue; }
      if (it.head) { m.appendChild(h(`<div class="m-head">${esc(it.head)}</div>`)); continue; }
      const b = h(`<button class="m-item ${it.on ? "on" : ""}" role="menuitem">${it.html || ((it.icon ? icon(it.icon) : "") + `<span>${esc(it.label)}${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</span>`)}</button>`);
      b.onclick = (e) => { e.stopPropagation(); closeMenu(); it.run && it.run(); };
      m.appendChild(b);
    }
    document.body.appendChild(m);
    const r = anchor.getBoundingClientRect(), mw = m.offsetWidth;
    let left = opts.alignRight ? r.right - mw : r.left;
    left = Math.max(8, Math.min(left, innerWidth - mw - 8));
    m.style.left = left + "px";
    m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8) + "px";
    openMenu = m;
    setTimeout(() => document.addEventListener("click", closeMenu, { once: true }), 0);
    return m;
  }
  addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });

  /* ── Canto's face: an original round helper with a visor and an amber antenna ── */
  let avN = 0;
  function cantoSvg(mood = "idle") {
    const id = "cv" + (++avN);
    const eyes = mood === "think"
      ? `<path d="M36 47q4-4 8 0M56 47q4-4 8 0" stroke="#fff" stroke-width="3.2" fill="none" stroke-linecap="round"/>`
      : `<g class="cv-eyes"><rect x="35" y="41" width="9" height="12" rx="4.5" fill="#fff"/><rect x="56" y="41" width="9" height="12" rx="4.5" fill="#fff"/></g>`;
    return `<svg viewBox="0 0 100 100" aria-hidden="true">
      <defs>
        <linearGradient id="${id}h" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#e9e7f5"/></linearGradient>
        <linearGradient id="${id}v" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#7d6dff"/><stop offset="1" stop-color="#22c4e6"/></linearGradient>
        <radialGradient id="${id}a" cx=".4" cy=".35" r=".7"><stop offset="0" stop-color="#ffd27a"/><stop offset="1" stop-color="#f08a24"/></radialGradient>
      </defs>
      <line x1="50" y1="14" x2="50" y2="22" stroke="#b9b5d6" stroke-width="3" stroke-linecap="round"/>
      <circle class="cv-ant" cx="50" cy="11" r="5.5" fill="url(#${id}a)"/>
      <rect x="14" y="21" width="72" height="66" rx="30" fill="url(#${id}h)" stroke="#d9d6ea" stroke-width="1.5"/>
      <rect x="22" y="31" width="56" height="34" rx="17" fill="url(#${id}v)"/>
      <rect x="26" y="33" width="30" height="7" rx="3.5" fill="#fff" opacity=".22"/>
      ${eyes}
      <path d="M41 74q9 6 18 0" stroke="#b9b5d6" stroke-width="3" fill="none" stroke-linecap="round"/>
      <circle cx="12" cy="56" r="5" fill="#e9e7f5" stroke="#d9d6ea" stroke-width="1.5"/>
      <circle cx="88" cy="56" r="5" fill="#e9e7f5" stroke="#d9d6ea" stroke-width="1.5"/>
    </svg>`;
  }
  const avCss = document.createElement("style");
  avCss.textContent = `.cv-ant{animation:cv-glow 2.4s ease-in-out infinite;transform-box:fill-box;transform-origin:center}
    .cv-eyes{animation:cv-blink 5s infinite;transform-box:fill-box;transform-origin:center}
    @keyframes cv-glow{50%{opacity:.6;transform:scale(.85)}}@keyframes cv-blink{0%,93%,100%{transform:scaleY(1)}96%{transform:scaleY(.12)}}`;
  document.head.appendChild(avCss);
  // Canto's face is Echo, the purple crew mascot (crew.js); the SVG head is only a fallback
  const POSE = { idle: "idle", think: "think", work: "type", type: "type", wave: "wave" };
  function paintAvatars(root = document) {
    root.querySelectorAll("[data-canto]").forEach((n) => {
      const pose = POSE[n.dataset.canto] || "idle";
      if (n.dataset.cDone === pose) return;
      n.dataset.cDone = pose;
      if (window.CantoCrew) {
        n.innerHTML = `<div class="mascot" data-mascot="echo" data-pose="${pose}"></div>`;
        window.CantoCrew.render(n.firstChild);
      } else n.innerHTML = cantoSvg(pose === "think" ? "think" : "idle");
    });
  }

  /* ── pub/sub ── */
  const subs = {};
  function on(kind, fn) { (subs[kind] = subs[kind] || []).push(fn); }
  function fire(kind, data) { (subs[kind] || []).forEach((fn) => { try { fn(data); } catch (e) { console.error(e); } }); }

  /* ── server ── */
  async function api(path, opts = {}) {
    if (Biz.demo && Biz.demo.api) { const r = await Biz.demo.api(path, opts); if (r !== undefined) return r; }
    const r = await fetch(API + path, {
      method: opts.method || (opts.body ? "POST" : "GET"),
      headers: opts.body ? { "Content-Type": "application/json" } : undefined,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
      signal: AbortSignal.timeout(opts.timeout || 15000),
    });
    let data = {};
    try { data = await r.json(); } catch { /* empty */ }
    if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
    return data;
  }

  let ws = null, wsBiz = null, wsRetry = 0;
  function connect(bizId) {
    if (Biz.demo) return;
    if (ws) { try { ws.onclose = null; ws.close(); } catch { /* ignore */ } }
    wsBiz = bizId;
    const base = API ? API.replace(/^http/, "ws") : `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`;
    ws = new WebSocket(`${base}/ws/biz/${encodeURIComponent(bizId)}`);
    ws.onopen = () => { wsRetry = 0; };
    ws.onmessage = (m) => {
      let msg; try { msg = JSON.parse(m.data); } catch { return; }
      if (msg.kind === "state") setState(msg.state);
      else if (msg.kind === "event") pushEvent(msg.event);
      else if (msg.kind === "error") toast(msg.error, true);
      else fire(msg.kind, msg);
    };
    ws.onclose = () => { if (wsBiz === bizId) setTimeout(() => connect(bizId), Math.min(8000, 800 * 2 ** wsRetry++)); };
  }
  function send(msg) {
    if (Biz.demo) return Biz.demo.send(msg);
    if (ws && ws.readyState === 1) { ws.send(JSON.stringify(msg)); return true; }
    return false;
  }

  /* ── state ── */
  function setState(state) {
    Biz.state = state;
    fire("state", state);
  }
  function pushEvent(ev) {
    if (!Biz.state) return;
    const evs = Biz.state.events || (Biz.state.events = []);
    evs.push(ev);
    if (evs.length > 300) evs.splice(0, evs.length - 300);
    if (ev.patch) applyPatch(ev.patch);
    fire("event", ev);
  }
  // a small, explicit patch format the backend (and demo) can send with events:
  // {set: {"business.name": "x"}, add: {"assets": {...}}, upd: {"approvals": {id, ...}}, del: {"suggestions": id}}
  function applyPatch(p) {
    const S = Biz.state;
    for (const [path, v] of Object.entries(p.set || {})) {
      const keys = path.split("."); let o = S;
      while (keys.length > 1) { const k = keys.shift(); o = o[k] = o[k] || {}; }
      o[keys[0]] = v;
    }
    for (const [coll, item] of Object.entries(p.add || {})) {
      const arr = S[coll] = S[coll] || [];
      for (const it of [].concat(item)) { const i = arr.findIndex((x) => x.id === it.id); if (i >= 0) arr[i] = { ...arr[i], ...it }; else arr.unshift(it); }
    }
    for (const [coll, item] of Object.entries(p.upd || {})) {
      const arr = S[coll] || [];
      for (const it of [].concat(item)) { const x = arr.find((y) => y.id === it.id); if (x) Object.assign(x, it); }
    }
    for (const [coll, id] of Object.entries(p.del || {})) {
      if (S[coll]) S[coll] = S[coll].filter((x) => ![].concat(id).includes(x.id));
    }
    fire("patch", p);
  }

  /* ── connecting apps (Plugins) ── */
  const CONNECT_INFO = {
    gmail: { name: "Gmail", why: "Canto sends outreach and reads replies from your own Gmail. Nothing goes out without your OK." },
    outlook: { name: "Outlook", why: "Send and read mail from your own Outlook." },
    vercel: { name: "Vercel", why: "Canto publishes your website to your own Vercel account. Vercel's free plan is enough to start." },
    instagram: { name: "Instagram", why: "Needs an Instagram Business or Creator account linked to a Facebook Page." },
    facebook: { name: "Facebook", why: "Post to your Facebook Page." },
    linkedin: { name: "LinkedIn", why: "Post to your LinkedIn profile or page." },
    twitter: { name: "X", why: "Post to X. Posting through X's API may need a paid API plan." },
    tiktok: { name: "TikTok", why: "Post to TikTok where its API allows." },
    youtube: { name: "YouTube", why: "Upload videos and Shorts." },
    metaads: { name: "Meta Ads", why: "Run Facebook and Instagram ads from your own ad account. Meta bills you directly." },
    googleads: { name: "Google Ads", why: "Run search ads from your own Google Ads account. Google bills you directly." },
    stripe: { name: "Stripe", why: "See sales and create payment links in your own Stripe account." },
  };
  async function refreshConnections() {
    try { const r = await api(`/api/biz/${Biz.bizId}/connections/refresh`, { body: {}, timeout: 30000 }); if (Biz.state && r.connections) Biz.state.connections = r.connections; return r.connections || {}; }
    catch { return (Biz.state && Biz.state.connections) || {}; }
  }

  async function connectApp(slug) {
    const info = CONNECT_INFO[slug] || { name: slug };
    if (Biz.demo) { toast(`${info.name} connect opens in your browser in the real app.`); return; }
    let r;
    try { r = await api(`/api/plugins/${slug}/connect`, { body: {}, timeout: 30000 }); }
    catch (e) { toast(`Couldn't start connecting ${info.name}: ${e.message}`, true); return; }
    if (r && r.status === "connected") {
      await refreshConnections();
      toast(`${info.name} is already connected`);
      return;
    }
    if (!r || !r.url) { toast(`${info.name} didn't return a sign-in page. Try again from Plugins.`, true); return; }
    toast(`Finish connecting ${info.name} in your browser — this page updates when you're done.`);
    for (let i = 0; i < 60; i++) {                       // up to ~4 minutes
      await new Promise((res) => setTimeout(res, 4000));
      const c = await refreshConnections();
      if (c[slug]) { toast(`${info.name} connected`); return; }
    }
    toast(`Still waiting for ${info.name}. If the sign-in page didn't open, connect it in Plugins.`, true);
  }

  /* the business's logo (real or designed), or its initial while there's none */
  function logoHtml(b, style = "") {
    const logo = b && ((b.profile && b.profile.logo) || b.logo);
    const letter = esc(((b && b.name) || "B")[0].toUpperCase());
    return logo ? `<span class="biz-logo has-img" style="${style}"><img src="${esc(logo)}" alt="" onerror="this.parentNode.classList.remove('has-img');this.replaceWith('${letter}')"></span>`
      : `<span class="biz-logo" style="${style}">${letter}</span>`;
  }

  window.Biz = {
    API, params, APPS, DOCK, $, esc, h, icon, hydrate, tile, ago, clock, dayLabel, colorFor, letter, favicon, money,
    toast, menu, closeMenu, cantoSvg, paintAvatars, on, fire, api, connect, send, setState, pushEvent, applyPatch,
    CONNECT_INFO, connectApp, refreshConnections, logoHtml,
    state: null, bizId: null, demo: null, employee: "Canto",
  };
})();
