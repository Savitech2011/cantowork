/* Business Builder — app registry and shared pieces for app windows.

   An app is { render(win, state), apply?(ev, win, state), badge?(state),
               title?(state, win), view?(ev), setView?(win, view), target?(ev, win) }.
   render() draws from state. apply() lets an app animate one event
   (e.g. add a row) instead of redrawing. Buttons that belong to an action
   carry data-act="<app>.<action>" so the director can move Canto's cursor to them. */
(function () {
  const { h, esc, icon, toast, api, CONNECT_INFO } = Biz;
  const registry = {};

  const NET = {
    instagram: { n: "Instagram", c: "linear-gradient(135deg,#f9a14a,#e1306c 55%,#833ab4)", g: "IG" },
    facebook: { n: "Facebook", c: "#1877f2", g: "f" },
    linkedin: { n: "LinkedIn", c: "#0a66c2", g: "in" },
    twitter: { n: "X", c: "#111", g: "X" },
    tiktok: { n: "TikTok", c: "#111", g: "♪" },
    youtube: { n: "YouTube", c: "#ff0033", g: "▶" },
    gmail: { n: "Gmail", c: "#ea4335", g: "M" },
    google: { n: "Google", c: "#4285f4", g: "G" },
    metaads: { n: "Meta Ads", c: "#0866ff", g: "∞" },
    googleads: { n: "Google Ads", c: "#34a853", g: "A" },
    vercel: { n: "Vercel", c: "#111", g: "▲" },
    stripe: { n: "Stripe", c: "#635bff", g: "S" },
    whatsapp: { n: "WhatsApp", c: "#25d366", g: "W" },
    email: { n: "Email", c: "#0284c7", g: "@" },
  };
  /* official brand marks, bundled in /logos/brands so they work offline */
  const LOGO = { instagram: "instagram", facebook: "facebook", linkedin: "linkedin", twitter: "twitter", x: "twitter", tiktok: "tiktok", youtube: "youtube",
    gmail: "gmail", google: "google", metaads: "metaads", googleads: "googleads", vercel: "vercel", stripe: "stripe", whatsapp: "whatsapp",
    threads: "threads", pinterest: "pinterest" };
  function netBadge(net, size) {
    const x = NET[net] || { c: "#888", g: "•" }, file = LOGO[net];
    const st = size ? ` style="width:${size}px;height:${size}px;border-radius:${Math.round(size / 3.4)}px"` : "";
    if (file) return `<span class="net-badge logo"${st} title="${esc(x.n || net)}"><img src="/logos/brands/${file}.svg" alt="${esc(x.n || net)}" onerror="this.parentNode.classList.remove('logo');this.parentNode.style.background='${x.c}';this.replaceWith('${x.g}')"></span>`;
    return `<span class="net-badge"${st ? st.replace('style="', `style="background:${x.c};`) : ` style="background:${x.c}"`} title="${esc(x.n || net)}">${x.g}</span>`;
  }

  function connectPanel(slugs, title, text, opts = {}) {
    slugs = [].concat(slugs);
    const btns = slugs.map((s) => `<button class="btn ${slugs.length === 1 ? "btn-primary" : ""}" data-connect="${s}" data-act="connect.${s}">${netBadge(s)}Connect ${esc((CONNECT_INFO[s] || {}).name || s)}</button>`).join("");
    const el = h(`<div class="connect">
      <div class="e-ico" style="width:52px;height:52px;border-radius:16px;display:grid;place-items:center;background:var(--hover)">${icon(opts.icon || "plug")}</div>
      <b>${esc(title)}</b><p>${esc(text)}</p>
      <div class="row" style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center">${btns}</div>
      ${opts.fine ? `<p class="fine">${esc(opts.fine)}</p>` : ""}
    </div>`);
    el.querySelectorAll("[data-connect]").forEach((b) => (b.onclick = () => Biz.connectApp(b.dataset.connect)));
    return el;
  }

  function empty(ic, title, text, actions = "") {
    return `<div class="empty"><span class="e-ico">${icon(ic)}</span><b>${esc(title)}</b><p>${esc(text)}</p>${actions ? `<div style="display:flex;gap:8px;margin-top:4px">${actions}</div>` : ""}</div>`;
  }

  /* owner actions on the business — Phase 2 wires these to Canto */
  async function action(path, body = {}) {
    if (!Biz.bizId) return null;
    try {
      return await api(`/api/biz/${Biz.bizId}${path}`, { body });
    } catch (e) {
      toast(e.message, true);
      return null;
    }
  }

  function skelRows(n = 6, cols = 4) {
    let r = "";
    for (let i = 0; i < n; i++) r += `<tr>${Array.from({ length: cols }, (_, j) => `<td><div class="skel" style="height:10px;width:${40 + ((i * 7 + j * 13) % 50)}%"></div></td>`).join("")}</tr>`;
    return r;
  }

  window.BizApps = {
    register(id, def) { registry[id] = def; },
    get(id) { return registry[id]; },
    all: registry,
    NET, netBadge, connectPanel, empty, action, skelRows,
  };
})();
