/* Documents — docs, sheets and slide decks Canto writes (and research reports).
   Read them, edit them yourself (text editor / editable grid), ask Canto to
   change them, go back to an earlier version, and export to Word, PDF, Excel,
   CSV or PowerPoint. Decks show as real 16:9 slides. */
(function () {
  const { h, esc, icon, ago, api, toast } = Biz;
  const A = BizApps;
  const KINDS = ["doc", "sheet", "deck", "report"];
  const LABEL = { doc: "Document", sheet: "Spreadsheet", deck: "Slide deck", report: "Research report" };
  const TILE = { sheet: "linear-gradient(160deg,#34d399,#059669)", deck: "linear-gradient(160deg,#ffb067,#f2711c)", report: "linear-gradient(160deg,#8fb3ff,#3a74ff)", doc: "linear-gradient(160deg,#fdd662,#f59e0b)" };
  const EXPORTS = { doc: [["docx", "Word (.docx)"], ["pdf", "PDF"], ["md", "Markdown"], ["txt", "Plain text"]], report: [["docx", "Word (.docx)"], ["pdf", "PDF"], ["md", "Markdown"]],
    sheet: [["xlsx", "Excel (.xlsx)"], ["csv", "CSV"]], deck: [["pptx", "PowerPoint (.pptx)"], ["pdf", "PDF (one slide per page)"], ["md", "Markdown"]] };
  const KI = { doc: "docText", sheet: "table", deck: "layers", report: "docText" };
  const req = (path, opts) => api(`/api/biz/${Biz.bizId}${path}`, { timeout: 60000, ...opts });

  const docs = (S) => (S.assets || []).filter((a) => KINDS.includes(a.kind));

  /* deck markdown → slides (same rules as the server) */
  function slides(md) {
    return ("\n" + (md || "") + "\n").split(/\n\s*-{3,}\s*\n/).map((p) => p.trim()).filter(Boolean).map((p) => {
      const m = p.match(/^#{1,6}\s+(.+)$/m);
      const title = m && p.trimStart().startsWith("#") ? m[1] : "";
      return { title, body: title ? p.replace(/^\s*#{1,6}\s+.+\n?/, "") : p };
    });
  }
  const md = (t) => (window.CantoMd ? CantoMd.render(t || "") : `<pre>${esc(t || "")}</pre>`);

  A.register("docs", {
    title(S, w) { const d = docs(S).find((x) => x.id === w.data.sel); return `Documents${d ? ` <span class="sub">· ${esc(d.title)}</span>` : ""}`; },
    render(w, S) {
      const all = docs(S);
      const q = (w.data.q || "").toLowerCase();
      const list = all.filter((d) => (!w.data.k || d.kind === w.data.k) && (!q || `${d.title}`.toLowerCase().includes(q)));
      const cur = all.find((d) => d.id === w.data.sel) || list[0];
      if (cur) w.data.sel = cur.id;
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side dc-side" style="width:260px">
          <button class="btn btn-primary sm dc-new" data-act="docs.new">${icon("plus", "sm")}New</button>
          <label class="ap-search" style="margin:0 4px 8px">${icon("search", "sm")}<input placeholder="Search documents" value="${esc(w.data.q || "")}"></label>
          <div class="seg dc-kinds">${[["", "All"], ["doc", "Docs"], ["sheet", "Sheets"], ["deck", "Decks"]].map(([k, n]) => `<button class="${(w.data.k || "") === k ? "on" : ""}" data-k="${k}">${n}</button>`).join("")}</div>
          <div class="dc-list"></div>
        </div>
        <div class="ap-main dc-main"></div>
      </div>`);
      const lp = el.querySelector(".dc-list");
      if (!list.length) lp.innerHTML = `<p class="faint" style="font-size:13px;padding:14px 10px">${all.length ? "No documents match." : "Nothing yet."}</p>`;
      for (const d of list) {
        const m = d.meta || {};
        const row = h(`<button class="dc-item ${d === cur ? "on" : ""}"><span class="tile sm" style="--tile:${TILE[d.kind]}">${icon(KI[d.kind])}</span>
          <span class="dc-t"><b>${esc(d.title)}</b><small>${LABEL[d.kind]} · ${m.revising ? "Canto is changing it…" : ago(m.edited || d.created) + " ago"}${m.by === "owner" ? " · edited by you" : ""}</small></span></button>`);
        row.onclick = () => { w.data.sel = d.id; w.data.editing = false; w.data.slide = 0; Biz.ws.WM.render(w); };
        lp.appendChild(row);
      }
      const inp = el.querySelector(".ap-search input");
      inp.oninput = () => { w.data.q = inp.value; const pos = inp.selectionStart; Biz.ws.WM.render(w); const i2 = w.body.querySelector(".ap-search input"); i2.focus(); i2.setSelectionRange(pos, pos); };
      el.querySelectorAll("[data-k]").forEach((b) => (b.onclick = () => { w.data.k = b.dataset.k; Biz.ws.WM.render(w); }));
      el.querySelector('[data-act="docs.new"]').onclick = (e) => { e.stopPropagation(); newDoc(e.currentTarget); };
      const main = el.querySelector(".dc-main");
      if (cur) viewer(w, main, cur); else main.innerHTML = A.empty("docText", "No documents yet", "Plans, price lists, content calendars and pitch decks Canto writes are kept here. Press New and say what you need.");
      w.body.appendChild(el);
    },
    apply(ev, w) {
      if (w.data.editing) return;               // don't throw away the owner's unsaved edits
      if (ev.payload && ev.payload.asset) w.data.sel = ev.payload.asset;
      Biz.ws.WM.render(w);
    },
  });

  function viewer(w, box, d) {
    const m = d.meta || {};
    const hist = m.history || [];
    box.innerHTML = "";
    const bar = h(`<div class="ap-bar dc-bar">
      <input class="dc-title" value="${esc(d.title)}" title="Rename">
      <span class="flex"></span>
      ${m.revising ? '<span class="chip iris"><span class="spin"></span>Canto is changing it</span>' : ""}
      ${hist.length ? `<button class="btn sm btn-ghost" data-hist title="Earlier versions">${icon("history", "sm")}${hist.length}</button>` : ""}
      ${d.kind !== "report" ? `<button class="btn sm btn-ghost" data-ask>${icon("sparkle", "sm")}Ask Canto to change</button>
      <button class="btn sm ${w.data.editing ? "btn-primary" : "btn-ghost"}" data-edit>${icon(w.data.editing ? "check" : "edit", "sm")}${w.data.editing ? "Save" : "Edit"}</button>` : ""}
      <button class="btn sm" data-export>${icon("download", "sm")}Export</button>
      <button class="ib" data-more title="More">${icon("more", "sm")}</button></div>`);
    const view = h(`<div class="ap-scroll dc-view"></div>`);
    box.append(bar, view);
    if (d.kind === "sheet") sheet(w, view, d);
    else if (d.kind === "deck") deck(w, view, d);
    else if (w.data.editing) {
      view.innerHTML = `<div class="dc-edit"><textarea class="dc-md" spellcheck="true">${esc(m.md || "")}</textarea><p class="faint" style="font-size:12px;margin:8px 2px 0">Markdown: # Heading, - bullet, **bold**, | tables |.</p></div>`;
      setTimeout(() => view.querySelector("textarea").focus(), 30);
    } else view.innerHTML = `<article class="dc-page report">${m.md ? md(m.md) : '<p class="faint">This document is empty.</p>'}</article>`;

    const title = bar.querySelector(".dc-title");
    title.onfocus = () => (w.busy = true);
    title.onblur = () => (w.busy = false);
    title.onchange = async () => { const t = title.value.trim(); if (!t) return; try { await req(`/assets/${d.id}`, { method: "PATCH", body: { title: t } }); d.title = t; toast("Renamed"); } catch (e) { toast(e.message, true); } };
    const eb = bar.querySelector("[data-edit]");
    if (eb) eb.onclick = async () => {
      if (!w.data.editing) { w.data.editing = true; w.busy = true; return Biz.ws.WM.render(w); }
      const body = d.kind === "sheet" ? { rows: readGrid(view) } : d.kind === "deck" ? { md: view.querySelector(".dc-md").value } : { md: view.querySelector(".dc-md").value };
      try {
        await req(`/assets/${d.id}`, { method: "PATCH", body });
        Object.assign(m, body, { by: "owner" }); toast("Saved — the old version is kept");
        w.data.editing = false; w.busy = false; Biz.ws.WM.render(w);
      } catch (e) { toast(e.message, true); }
    };
    const ab = bar.querySelector("[data-ask]");
    if (ab) ab.onclick = (e) => { e.stopPropagation(); askChange(e.currentTarget, d); };
    bar.querySelector("[data-export]").onclick = (e) => {
      e.stopPropagation();
      Biz.menu(e.currentTarget, [{ head: "Download as" }, ...EXPORTS[d.kind].map(([f, n]) => ({ label: n, run: () => download(d, f) }))], { alignRight: true });
    };
    const hb = bar.querySelector("[data-hist]");
    if (hb) hb.onclick = (e) => {
      e.stopPropagation();
      Biz.menu(e.currentTarget, [{ head: "Go back to" }, ...hist.slice().reverse().map((x, i) => ({
        label: `${ago(x.ts)} ago`, sub: `by ${x.by === "owner" ? "you" : "Canto"}${x.title && x.title !== d.title ? ` · “${x.title.slice(0, 30)}”` : ""}`, icon: "undo",
        run: async () => { try { await req(`/assets/${d.id}/restore`, { body: { index: hist.length - 1 - i } }); toast("Restored — the current version is kept too"); } catch (er) { toast(er.message, true); } },
      }))], { alignRight: true });
    };
    bar.querySelector("[data-more]").onclick = (e) => {
      e.stopPropagation();
      Biz.menu(e.currentTarget, [
        ...(d.kind !== "sheet" ? [{ label: "Copy text", icon: "copy", run: async () => { try { await navigator.clipboard.writeText(m.md || ""); toast("Copied"); } catch { toast("Couldn't copy", true); } } }] : []),
        ...(d.kind === "report" ? [{ label: "Open in Research", icon: "search", run: () => Biz.ws.WM.open("research", { by: "owner" }) }] : []),
        { label: "Delete", icon: "trash", run: async () => { if (!confirm(`Delete “${d.title}”? This can't be undone.`)) return; try { await req(`/assets/${d.id}`, { method: "DELETE" }); Biz.state.assets = (Biz.state.assets || []).filter((x) => x.id !== d.id); w.data.sel = null; Biz.ws.WM.render(w); toast("Deleted"); } catch (er) { toast(er.message, true); } } },
      ], { alignRight: true });
    };
  }

  function sheet(w, view, d) {
    const rows = ((d.meta || {}).rows || [[""]]).map((r) => r.slice());
    const cols = Math.max(1, ...rows.map((r) => r.length));
    const ed = w.data.editing;
    view.innerHTML = `<div class="sheet dc-sheet ${ed ? "editing" : ""}"><div style="overflow:auto"><table><tr><th></th>${Array.from({ length: cols }, (_, i) => `<th>${String.fromCharCode(65 + (i % 26))}</th>`).join("")}</tr>
      ${rows.map((r, i) => `<tr><td class="rn">${i + 1}</td>${Array.from({ length: cols }, (_, j) => `<td ${ed ? 'contenteditable="true"' : ""} ${i === 0 ? 'class="hd"' : ""}>${esc(r[j] ?? "")}</td>`).join("")}</tr>`).join("")}</table></div>
      ${ed ? `<div class="dc-sheet-acts"><button class="btn sm btn-ghost" data-row>${icon("plus", "sm")}Row</button><button class="btn sm btn-ghost" data-col>${icon("plus", "sm")}Column</button></div>` : ""}</div>`;
    if (ed) {
      view.querySelector("[data-row]").onclick = () => { const t = view.querySelector("table"); const n = t.rows.length; const tr = t.insertRow(); tr.innerHTML = `<td class="rn">${n}</td>` + Array.from({ length: t.rows[0].cells.length - 1 }, () => '<td contenteditable="true"></td>').join(""); tr.cells[1].focus(); };
      view.querySelector("[data-col]").onclick = () => { const t = view.querySelector("table"); [...t.rows].forEach((tr, i) => { const c = tr.insertCell(); if (i === 0) { c.outerHTML = `<th>${String.fromCharCode(64 + tr.cells.length)}</th>`; } else c.setAttribute("contenteditable", "true"); }); };
      view.querySelectorAll("td[contenteditable]").forEach((c) => (c.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); const tr = c.parentElement, idx = [...tr.cells].indexOf(c); const next = tr.nextElementSibling; if (next) next.cells[idx].focus(); } }));
    }
  }
  function readGrid(view) {
    const t = view.querySelector("table");
    const rows = [...t.rows].slice(1).map((tr) => [...tr.cells].slice(1).map((c) => c.innerText.replace(/\n+$/, "")));
    while (rows.length && rows[rows.length - 1].every((c) => !c.trim())) rows.pop();
    return rows;
  }

  function deck(w, view, d) {
    const m = d.meta || {};
    if (w.data.editing) {
      view.innerHTML = `<div class="dc-edit"><textarea class="dc-md">${esc(m.md || "")}</textarea><p class="faint" style="font-size:12px;margin:8px 2px 0">One slide per section: start each with “# Title”, separate slides with a line containing only ---.</p></div>`;
      return;
    }
    const sl = slides(m.md);
    if (!sl.length) { view.innerHTML = '<p class="faint" style="padding:30px">This deck is empty.</p>'; return; }
    const i = Math.max(0, Math.min(sl.length - 1, w.data.slide || 0));
    const brand = (Biz.state.business || {}).name || "";
    const slideHtml = (s, n, big) => `<div class="dc-slide ${n === 0 ? "cover" : ""} ${big ? "big" : ""}"><div class="dc-sin">${s.title ? `<h1>${esc(s.title)}</h1>` : ""}<div class="dc-sb">${md(s.body)}</div></div><span class="dc-sfoot">${esc(brand)}<b>${n + 1}</b></span></div>`;
    view.innerHTML = `<div class="dc-deck"><div class="dc-stage">${slideHtml(sl[i], i, true)}
        <div class="dc-nav"><button class="ib" data-prev ${i === 0 ? "disabled" : ""}>${icon("chevRight", "sm")}</button><span>${i + 1} / ${sl.length}</span><button class="ib" data-next ${i === sl.length - 1 ? "disabled" : ""}>${icon("chevRight", "sm")}</button></div></div>
      <div class="dc-thumbs">${sl.map((s, n) => `<button class="dc-th ${n === i ? "on" : ""}" data-s="${n}">${slideHtml(s, n, false)}</button>`).join("")}</div></div>`;
    const go = (n) => { w.data.slide = n; Biz.ws.WM.render(w); };
    view.querySelector("[data-prev]").onclick = () => go(i - 1);
    view.querySelector("[data-next]").onclick = () => go(i + 1);
    view.querySelectorAll("[data-s]").forEach((b) => (b.onclick = () => go(+b.dataset.s)));
  }

  function download(d, fmt) {
    const a = document.createElement("a");
    a.href = `${Biz.API || ""}/api/biz/${Biz.bizId}/assets/${d.id}/export?fmt=${fmt}`;
    a.click();
    toast(fmt === "pdf" ? "Making the PDF…" : "Downloading");
  }

  function popBox(anchor, html) {
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("bd-pop");
    m.innerHTML = html;
    m.onclick = (e) => e.stopPropagation();
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 8)) + "px";
    m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8) + "px";
    return m;
  }
  function askChange(anchor, d) {
    const m = popBox(anchor, `<h4>Ask Canto to change it</h4><p class="bd-hint" style="white-space:normal">Canto rewrites it and saves a new version. You can always go back.</p>
      <textarea rows="3" placeholder="${d.kind === "sheet" ? "e.g. Add a column for cost per meal" : d.kind === "deck" ? "e.g. Add a slide about pricing after the problem slide" : "e.g. Make it shorter and friendlier"}"></textarea>
      <div class="bd-row"><span></span><button class="btn btn-primary btn-sm">${icon("sparkle", "sm")}Change it</button></div>`);
    const ta = m.querySelector("textarea");
    const go = async () => { const t = ta.value.trim(); if (t.length < 3) return toast("Say what should change", true); try { await req(`/assets/${d.id}/revise`, { body: { instruction: t } }); Biz.closeMenu(); toast("Canto is changing it…"); } catch (e) { toast(e.message, true); } };
    m.querySelector(".btn").onclick = go;
    ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); go(); } };
    setTimeout(() => ta.focus(), 30);
  }
  function newDoc(anchor) {
    const m = popBox(anchor, `<h4>New document</h4><p class="bd-hint" style="white-space:normal">Say what you need. Canto writes it from what it knows about the business.</p>
      <div class="seg" style="margin:4px 0 10px">${[["doc", "Document"], ["sheet", "Spreadsheet"], ["deck", "Slide deck"]].map(([k, n], i) => `<button class="${i === 0 ? "on" : ""}" data-nk="${k}">${n}</button>`).join("")}</div>
      <textarea rows="3" placeholder="e.g. A one-page price list for hospitals, with weekly and monthly plans"></textarea>
      <div class="bd-row"><span></span><button class="btn btn-primary btn-sm">${icon("sparkle", "sm")}Write it</button></div>`);
    let kind = "doc";
    m.querySelectorAll("[data-nk]").forEach((b) => (b.onclick = () => { kind = b.dataset.nk; m.querySelectorAll("[data-nk]").forEach((x) => x.classList.toggle("on", x === b)); }));
    const ta = m.querySelector("textarea");
    m.querySelector(".bd-row .btn").onclick = async () => { const t = ta.value.trim(); if (t.length < 5) return toast("Say what it should be", true); try { await req("/docs/new", { body: { kind, brief: t } }); Biz.closeMenu(); toast("Canto will write it next"); } catch (e) { toast(e.message, true); } };
    setTimeout(() => ta.focus(), 30);
  }
})();
