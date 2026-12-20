/* Browser — looks and behaves like a normal browser: tabs, back/forward/reload,
   the address bar, and the real page (a screenshot Canto took when it read it,
   or live frames while Canto is clicking and typing with web control).
   Canto's own cursor flies to the address bar, the "+" tab button and the
   exact spot it clicks inside the page. */
(function () {
  const { h, esc, icon, favicon, ago } = Biz;
  const A = BizApps;
  let live = null;                       // { image, url, title } — latest streamed frame
  Biz.on("browser_frame", (m) => {
    live = m;
    const w = Biz.ws && Biz.ws.WM.get("browser");
    const img = w && w.body.querySelector(".bw-live-img");
    if (img && m.image) img.src = "data:image/jpeg;base64," + m.image;
  });

  const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return u || ""; } };
  function urlParts(u) {
    try { const x = new URL(u); return `<span class="bw-host">${esc(x.hostname.replace(/^www\./, ""))}</span><span class="bw-path">${esc((x.pathname === "/" ? "" : x.pathname) + x.search)}</span>`; }
    catch { return `<span class="bw-host">${esc(u || "")}</span>`; }
  }
  const pagesOf = (S) => (S.pages || []).slice(0, 10);

  function pageView(p, w) {
    if (p.live && live && live.image && w.data.sel === p.id)
      return `<div class="bw-shot live"><img class="bw-live-img" src="data:image/jpeg;base64,${live.image}" alt=""></div>`;
    if (p.shot) return `<div class="bw-shot"><img src="${esc(p.shot)}" alt="${esc(p.title || "")}" loading="lazy"></div>`;
    const waiting = Date.now() / 1000 - (p.ts || 0) < 25;
    if (waiting || p.loading)
      return `<div class="bw-loading"><div class="bw-bar"></div>${[40, 88, 72, 95, 60, 84].map((x, i) => `<div class="skel" style="height:${i === 0 ? 28 : 12}px;width:${x}%;margin:${i === 0 ? "10px 0 22px" : "0 0 12px"}"></div>`).join("")}</div>`;
    // the site refused screenshots: show the text Canto read, laid out like a page
    return `<article class="bw-reader"><div class="bw-reader-note">${icon("info", "sm")}This site didn't allow a screenshot, so here's the text Canto read.</div>
      <h1>${esc(p.title && p.title !== p.url && !/^https?:/.test(p.title) ? p.title : host(p.url))}</h1>${esc(p.excerpt || "").split(/\n{2,}/).slice(0, 14).map((x) => `<p>${x.replace(/\n/g, "<br>")}</p>`).join("")}</article>`;
  }

  A.register("browser", {
    title(S, w) { const p = pagesOf(S).find((x) => x.id === w.data.sel) || pagesOf(S)[0]; return p ? `Browser <span class="sub">· ${esc(host(p.url))}</span>` : "Browser"; },
    render(w, S) {
      const pages = pagesOf(S);
      w.body.innerHTML = "";
      if (!pages.length) {
        w.body.appendChild(h(`<div class="bw"><div class="bw-tabs"><div class="bw-tab on"><span class="bw-fav">${icon("globe", "sm")}</span><span class="t">New tab</span></div><button class="bw-new" data-act="browser.new" title="New tab">${icon("plus", "sm")}</button></div>
          <div class="bw-bar-row">${navBtns()}<div class="bw-url" data-act="browser.url">${icon("search", "sm")}<span class="bw-path">Pages Canto visits open here</span></div></div>
          <div class="bw-view">${A.empty("globe", "No pages yet", "When Canto reads a website you'll see the real page here, just like your own browser. When it needs to click or fill something in, you'll watch it do that live.")}</div></div>`));
        return;
      }
      const cur = pages.find((p) => p.id === w.data.sel) || pages[0];
      w.data.sel = cur.id;
      const busy = cur.live && (Biz.state.shift || {}).status !== "idle" && Date.now() / 1000 - (cur.ts || 0) < 60;
      const el = h(`<div class="bw">
        <div class="bw-tabs">${pages.map((p) => `<button class="bw-tab ${p === cur ? "on" : ""}" data-p="${esc(p.id)}" title="${esc(p.url)}">
            <img class="bw-fav" src="${favicon(p.url)}" alt="">${!p.shot && !p.live && Date.now() / 1000 - (p.ts || 0) < 25 ? '<span class="spin bw-tabspin"></span>' : ""}
            <span class="t">${esc(p.title && p.title !== p.url ? p.title : host(p.url))}</span><span class="x">${icon("x", "sm")}</span></button>`).join("")}
          <button class="bw-new" data-act="browser.new" title="New tab">${icon("plus", "sm")}</button></div>
        <div class="bw-bar-row">${navBtns()}
          <div class="bw-url" data-act="browser.url">${icon("lock", "sm")}${urlParts(cur.url)}</div>
          ${cur.live ? `<span class="bw-ctl ${busy ? "on" : ""}" title="Canto is controlling this page">${busy ? '<i class="pulse"></i>Canto is using this page' : "Used by Canto"}</span>` : ""}
          <a class="ib" href="${esc(cur.url)}" target="_blank" rel="noopener" title="Open in your browser">${icon("external", "sm")}</a></div>
        <div class="bw-view"><div class="bw-page">${pageView(cur, w)}<span class="bw-pt"></span></div></div>
        <div class="bw-foot">${cur.live ? "Live page in Canto's browser" : "Snapshot"} · ${esc(ago(cur.ts))} ago</div>
      </div>`);
      el.querySelectorAll("[data-p]").forEach((b) => (b.onclick = () => { w.data.sel = b.dataset.p; Biz.ws.WM.render(w); }));
      w.body.appendChild(el);
    },
    /* where Canto's cursor goes for this event */
    target(ev, w) {
      if (ev.action === "open" || ev.action === "read") {
        if (ev.phase === "start") return w.el.querySelector('[data-act="browser.new"]');
        return null;
      }
      const p = ev.payload || {};
      if ((ev.action === "click" || ev.action === "type") && ev.phase === "start" && p.x != null) {
        const pt = w.body.querySelector(".bw-pt"), img = w.body.querySelector(".bw-shot img");
        if (!pt || !img) return null;
        pt.style.left = p.x * img.clientWidth + "px";
        pt.style.top = p.y * (img.clientWidth * (img.naturalHeight / img.naturalWidth || 0.625)) + "px";
        const view = w.body.querySelector(".bw-view"), top = parseFloat(pt.style.top);
        if (view && (top < view.scrollTop || top > view.scrollTop + view.clientHeight - 30)) view.scrollTop = Math.max(0, top - view.clientHeight / 2);
        return pt;
      }
      return null;
    },
    apply(ev, w) {
      const p = ev.payload || {};
      if (p.page) w.data.sel = p.page;
      if ((ev.action === "open" || ev.action === "read") && ev.phase === "start") {
        // a new tab opens and the address bar fills in, like a person typing a URL
        Biz.ws.WM.render(w);
        const tabs = w.body.querySelector(".bw-tabs"), url = w.body.querySelector(".bw-url");
        if (tabs) tabs.querySelectorAll(".bw-tab").forEach((t) => t.classList.remove("on"));
        if (tabs) tabs.insertBefore(h(`<div class="bw-tab on row-in"><span class="spin bw-tabspin"></span><span class="t">${esc(host(p.url))}</span></div>`), tabs.querySelector(".bw-new"));
        if (url) { url.innerHTML = `${icon("lock", "sm")}<span class="bw-host bw-typing"></span>`; typeInto(url.querySelector(".bw-typing"), p.url || ""); }
        const view = w.body.querySelector(".bw-page");
        if (view) view.innerHTML = `<div class="bw-loading"><div class="bw-bar"></div></div>`;
        return;
      }
      if (ev.action === "type" && ev.phase === "start" && p.x != null) return;   // keep the frame under the cursor
      Biz.ws.WM.render(w);
    },
  });

  function navBtns() {
    return `<div class="bw-nav"><button class="ib" title="Back" disabled>${icon("chevRight", "sm")}</button><button class="ib" title="Forward" disabled>${icon("chevRight", "sm")}</button><button class="ib" title="Reload">${icon("refresh", "sm")}</button></div>`;
  }
  function typeInto(el, text) {
    let i = 0;
    const step = () => { if (!el.isConnected) return; el.textContent = text.slice(0, i); i += Math.max(1, Math.ceil(text.length / 18)); if (i <= text.length + 1) setTimeout(step, 22); };
    step();
  }
})();
