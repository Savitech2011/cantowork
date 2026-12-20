/* Library — everything Canto made, in one place: search, filter by kind, and a
   preview with Open (in the app it belongs to), Download and Delete. */
(function () {
  const { h, esc, icon, ago, api, toast } = Biz;
  const A = BizApps;
  const FILTERS = [["all", "Everything"], ["doc", "Documents"], ["sheet", "Sheets"], ["deck", "Decks"], ["report", "Research"], ["image", "Pictures"], ["video", "Videos"],
    ["site", "Website"], ["product", "Products"], ["post", "Posts"], ["ad", "Ads"]];
  const APP = { doc: "docs", sheet: "docs", deck: "docs", report: "research", image: "image", video: "videos", site: "build", product: "build", post: "social", ad: "ads" };
  const NAME = { doc: "Document", sheet: "Spreadsheet", deck: "Slide deck", report: "Research", image: "Picture", video: "Video", site: "Website version", product: "Product", post: "Post", ad: "Ad" };
  const TEXT = new Set(["doc", "sheet", "deck", "report"]);
  const EXP = { doc: "docx", report: "pdf", sheet: "xlsx", deck: "pptx" };

  function openIn(a) {
    const app = APP[a.kind];
    if (!app) return;
    if (app === "build") { const t = document.querySelector('#bz-tabs [data-tab="build"]'); if (t) return t.click(); }
    const w = Biz.ws.WM.open(app, { by: "owner" });
    if (w) {
      if (app === "docs") w.data.sel = a.id;
      if (app === "research" && a.meta && a.meta.research) w.data.sel = a.meta.research;
      Biz.ws.WM.render(w);
    }
  }

  A.register("library", {
    badge(S) { return (S.assets || []).filter((a) => a.fresh).length; },
    render(w, S) {
      const all = (S.assets || []).filter((a) => !(a.meta || {}).loading);
      const f = w.data.f || "all";
      const q = (w.data.q || "").toLowerCase();
      const items = all.filter((a) => (f === "all" || a.kind === f) && (!q || (a.title || "").toLowerCase().includes(q)));
      const sel = all.find((a) => a.id === w.data.sel);
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side" style="width:180px">${FILTERS.filter(([k]) => k === "all" || all.some((a) => a.kind === k)).map(([k, n]) =>
          `<button class="nav-i ${k === f ? "on" : ""}" data-f="${k}">${icon(k === "all" ? "folder" : A.KIND_ICON[k] || "file", "sm")}${n}<span class="n">${(k === "all" ? all : all.filter((a) => a.kind === k)).length || ""}</span></button>`).join("")}</div>
        <div class="ap-main">
          <div class="ap-bar"><label class="ap-search">${icon("search", "sm")}<input placeholder="Search everything Canto made" value="${esc(w.data.q || "")}"></label><span class="flex"></span><span class="faint" style="font-size:12.5px">${items.length} item${items.length === 1 ? "" : "s"}</span></div>
          <div class="lb-wrap"><div class="ap-scroll" data-g></div><div class="lb-prev-slot"></div></div>
        </div></div>`);
      el.querySelectorAll("[data-f]").forEach((b) => (b.onclick = () => { w.data.f = b.dataset.f; Biz.ws.WM.render(w); }));
      const inp = el.querySelector(".ap-search input");
      inp.oninput = () => { w.data.q = inp.value; const p = inp.selectionStart; Biz.ws.WM.render(w); const i2 = w.body.querySelector(".ap-search input"); i2.focus(); i2.setSelectionRange(p, p); };
      const g = el.querySelector("[data-g]");
      if (!items.length) g.innerHTML = A.empty("folder", all.length ? "Nothing matches" : "Nothing here yet", "Everything Canto makes — research, pages, pictures, videos, documents, posts and ads — is saved here.");
      else {
        const grid = h(`<div class="grid-media"></div>`);
        for (const a of items) {
          a.fresh = false;
          const m = a.meta || {};
          const img = a.kind === "image" ? m.url : m.thumb;
          const snippet = TEXT.has(a.kind) && m.md ? esc(m.md.replace(/[#*|>`_-]/g, " ").replace(/\s+/g, " ").slice(0, 160)) : "";
          const it = h(`<button class="g-item lb-item ${a === sel ? "on" : ""}" data-id="${esc(a.id)}"><div class="g-th ${snippet ? "txt" : ""}" style="${img ? `background-image:url('${esc(img)}')` : ""}">
              ${img ? "" : snippet ? `<p>${snippet}</p>` : a.kind === "video" && m.url ? `<video src="${esc(m.url)}" muted preload="metadata"></video>` : icon(A.KIND_ICON[a.kind] || "file")}
              <span class="lb-kind">${icon(A.KIND_ICON[a.kind] || "file", "sm")}${esc(NAME[a.kind] || a.kind)}</span></div>
            <div class="g-t">${esc(a.title)}<small>${ago(m.edited || a.created)} ago${m.result ? " · " + esc(m.result) : ""}</small></div></button>`);
          it.onclick = () => { w.data.sel = a.id; Biz.ws.WM.render(w); };
          it.ondblclick = () => openIn(a);
          grid.appendChild(it);
        }
        g.appendChild(grid);
      }
      if (sel) preview(w, el.querySelector(".lb-prev-slot"), sel);
      w.body.appendChild(el);
      Biz.ws.dockBadges();
    },
  });

  function preview(w, slot, a) {
    const m = a.meta || {};
    const body = a.kind === "image" && m.url ? `<img class="lb-img" src="${esc(m.url)}" alt="">`
      : a.kind === "video" && m.url ? `<video class="lb-img" src="${esc(m.url)}" controls></video>`
      : a.kind === "sheet" && m.rows ? `<div class="sheet lb-sheet"><table>${m.rows.slice(0, 12).map((r, i) => `<tr>${r.slice(0, 5).map((c) => `<${i ? "td" : "th"}>${esc(c)}</${i ? "td" : "th"}>`).join("")}</tr>`).join("")}</table></div>`
      : m.md ? `<div class="lb-md report">${window.CantoMd ? CantoMd.render(m.md.slice(0, 2500)) : esc(m.md.slice(0, 2500))}</div>`
      : a.kind === "product" ? `<p class="lb-note">${esc(m.kind || "")} built by CantoCode.</p>` : "";
    const canDl = EXP[a.kind] || m.url;
    const d = h(`<aside class="lb-prev"><div class="lb-ph"><b>${esc(a.title)}</b><button class="ib" data-x>${icon("x", "sm")}</button></div>
      <small class="lb-meta">${esc(NAME[a.kind] || a.kind)} · ${ago(m.edited || a.created)} ago${m.size ? ` · ${esc(m.size)}` : ""}</small>
      <div class="lb-body">${body}</div>
      <div class="lb-acts">${APP[a.kind] ? `<button class="btn sm btn-primary" data-open>${icon("external", "sm")}Open</button>` : ""}
        ${canDl ? `<button class="btn sm" data-dl>${icon("download", "sm")}Download</button>` : ""}
        ${!["site", "product"].includes(a.kind) ? `<button class="btn sm btn-ghost" data-del>${icon("trash", "sm")}Delete</button>` : ""}</div></aside>`);
    d.querySelector("[data-x]").onclick = () => { w.data.sel = null; Biz.ws.WM.render(w); };
    const o = d.querySelector("[data-open]"); if (o) o.onclick = () => openIn(a);
    const dl = d.querySelector("[data-dl]");
    if (dl) dl.onclick = () => { const x = document.createElement("a"); x.href = EXP[a.kind] ? `${Biz.API || ""}/api/biz/${Biz.bizId}/assets/${a.id}/export?fmt=${EXP[a.kind]}` : m.url; x.download = ""; x.click(); };
    const del = d.querySelector("[data-del]");
    if (del) del.onclick = async () => {
      if (!confirm(`Delete “${a.title}”? This can't be undone.`)) return;
      try { await api(`/api/biz/${Biz.bizId}/assets/${a.id}`, { method: "DELETE" }); Biz.state.assets = (Biz.state.assets || []).filter((x) => x.id !== a.id); w.data.sel = null; Biz.ws.WM.render(w); toast("Deleted"); }
      catch (e) { toast(e.message, true); }
    };
    slot.appendChild(d);
  }
})();
