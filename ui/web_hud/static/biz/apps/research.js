/* Research — ask Canto to research something; reports (with numbered citations)
   and search trails on the left, the selected one on the right. While Canto is
   researching, the right side shows its searches and reads live. */
(function () {
  const { h, esc, icon, ago, favicon, api, toast } = Biz;
  const A = BizApps;

  const isReport = (r) => r.kind !== "trail";
  function pick(S, w) {
    const list = S.research || [];
    return list.find((r) => r.id === w.data.sel) || list.find((r) => r.status === "running") || list.find(isReport) || list[0];
  }
  const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return ""; } };

  /* [1] → superscript link to source 1 (only for numbers we have a source for) */
  function cite(html, sources) {
    return html.replace(/\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]/g, (m, nums) => {
      const parts = nums.split(/\s*,\s*/).map(Number);
      if (!parts.every((n) => n >= 1 && n <= sources.length)) return m;
      return parts.map((n) => `<a class="cite" href="${esc(sources[n - 1].url || "#")}" target="_blank" rel="noopener" title="${esc(sources[n - 1].title || "")}">${n}</a>`).join("");
    });
  }

  function askBox(w) {
    const f = h(`<form class="rs-ask"><textarea rows="2" placeholder="What should Canto research?" maxlength="300"></textarea>
      <button class="btn btn-primary btn-sm" type="submit">${icon("search", "sm")}Research</button></form>`);
    const ta = f.querySelector("textarea");
    ta.value = w.data.draft || "";
    ta.oninput = () => (w.data.draft = ta.value);
    ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); f.requestSubmit(); } };
    f.onsubmit = async (e) => {
      e.preventDefault();
      const q = ta.value.trim();
      if (q.length < 4) return toast("Say a little more about what to research", true);
      const b = f.querySelector("button");
      b.disabled = true;
      try {
        if (!Biz.demo) await api(`/api/biz/${Biz.bizId}/research`, { body: { question: q } });
        w.data.draft = "";
        ta.value = "";
        ta.blur();
        toast("Canto will research that next");
      } catch (err) { toast(err.message, true); }
      b.disabled = false;
    };
    return f;
  }

  function sideItem(x, on, w) {
    const ic = x.status === "running" ? '<span class="spin"></span>' : icon(isReport(x) ? "docText" : "search", "sm");
    const n = (x.sources || []).length;
    const meta = x.status === "running" ? "Researching…" : isReport(x) ? `${n ? `${n} source${n === 1 ? "" : "s"} · ` : ""}${ago(x.ts || x.updated || x.created)}` : `Search trail · ${ago(x.ts || x.updated || x.created)}`;
    const b = h(`<button class="nav-i rs-item ${on ? "on" : ""}">${ic}<span class="rs-t"><span>${esc(x.title)}</span><small>${esc(meta)}</small></span></button>`);
    b.onclick = () => { w.data.sel = x.id; Biz.ws.WM.render(w); };
    return b;
  }

  function stepRow(s) {
    if (s.kind === "source") return h(`<a class="src" href="${esc(s.url)}" target="_blank" rel="noopener"><img src="${favicon(s.url)}" alt=""><span class="t" title="${esc(s.url)}">${esc(s.text || s.url)}</span><time>${ago(s.ts)}</time></a>`);
    return h(`<div class="src q">${icon("search", "sm")}<span class="t">${esc(s.text)}</span><time>${ago(s.ts)}</time></div>`);
  }

  function header(r) {
    const n = (r.sources || []).length;
    const el = h(`<div class="rs-head">
      <div style="flex:1;min-width:0"><h2>${esc(r.title)}</h2>
        <div class="rs-meta">${r.status === "running" ? '<span class="chip iris"><span class="spin"></span>Researching</span>' : isReport(r) ? `<span class="chip">${n} source${n === 1 ? "" : "s"}</span>` : '<span class="chip">Search trail</span>'}
        <span>${esc(ago(r.ts || r.updated || r.created))} ago</span>
        ${n ? `<span class="rs-favs">${(r.sources || []).filter((s) => s.url).slice(0, 6).map((s) => `<img src="${favicon(s.url)}" alt="" title="${esc(host(s.url))}">`).join("")}</span>` : ""}</div></div>
      <div class="rs-acts"></div></div>`);
    const acts = el.querySelector(".rs-acts");
    if (r.md && isReport(r)) {
      const copy = h(`<button class="ib" title="Copy as text">${icon("copy", "sm")}</button>`);
      copy.onclick = async () => { try { await navigator.clipboard.writeText(r.md); toast("Copied"); } catch { toast("Couldn't copy", true); } };
      const dl = h(`<button class="ib" title="Download as Markdown">${icon("download", "sm")}</button>`);
      dl.onclick = () => {
        const src = (r.sources || []).map((s, i) => `${i + 1}. ${s.title || s.url}${s.url ? ` — ${s.url}` : ""}`).join("\n");
        const blob = new Blob([`# ${r.title}\n\n${r.md}${src ? `\n\n## Sources\n${src}\n` : ""}`], { type: "text/markdown" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${(r.title || "report").replace(/[^\w\- ]+/g, "").trim().slice(0, 60) || "report"}.md`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      };
      acts.append(copy, dl);
    }
    if (r.status !== "running") {
      const del = h(`<button class="ib" title="Delete">${icon("trash", "sm")}</button>`);
      del.onclick = async () => {
        if (!confirm(`Delete “${r.title}”? This can't be undone.`)) return;
        try {
          if (!Biz.demo) await api(`/api/biz/${Biz.bizId}/research/${r.id}`, { method: "DELETE" });
          Biz.state.research = (Biz.state.research || []).filter((x) => x.id !== r.id);
          toast("Deleted");
          Biz.fire("state", Biz.state);
        } catch (e) { toast(e.message, true); }
      };
      acts.append(del);
    }
    return el;
  }

  function mainPane(r, w) {
    const box = h(`<div class="ap-pad rs-main"></div>`);
    box.appendChild(header(r));
    const steps = (r.steps || []).slice();
    if (r.md && isReport(r)) {
      const sources = r.sources || [];
      const md = r.md.replace(/^\s*#\s+[^\n]*\n+/, "");   // the header already shows the title
      const body = window.CantoMd ? CantoMd.render(md) : `<pre>${esc(md)}</pre>`;
      box.appendChild(h(`<div class="report">${cite(body, sources)}</div>`));
      if (sources.length) {
        const s = h(`<div class="rs-sources"><h3>Sources</h3></div>`);
        sources.forEach((x, i) => s.appendChild(h(x.url
          ? `<a class="src" href="${esc(x.url)}" target="_blank" rel="noopener"><span class="rs-n">${i + 1}</span><img src="${favicon(x.url)}" alt=""><span class="t">${esc(x.title || x.url)}</span><time>${esc(host(x.url))}</time></a>`
          : `<div class="src"><span class="rs-n">${i + 1}</span><span class="t">${esc(x.title)}</span></div>`)));
        box.appendChild(s);
      }
      if (steps.length) {
        const d = h(`<details class="rs-trail"><summary>How Canto researched this · ${steps.length} step${steps.length === 1 ? "" : "s"}</summary><div></div></details>`);
        steps.forEach((x) => d.lastElementChild.appendChild(stepRow(x)));
        box.appendChild(d);
      }
      return box;
    }
    // running, or a trail with no write-up: the steps are the content
    const live = r.status === "running";
    const list = h(`<div class="rs-live"><p class="rs-note">${live ? "Canto is searching and reading pages. The report appears here when it's written." : "Canto used these searches and pages for a task but didn't write a report."}</p></div>`);
    steps.slice().reverse().forEach((x, i) => { const row = stepRow(x); if (live && i === 0) row.classList.add("row-in"); list.appendChild(row); });
    if (live) list.appendChild(h(`<div style="display:flex;flex-direction:column;gap:10px;margin-top:16px">${[80, 95, 70, 88].map((p) => `<div class="skel" style="height:11px;width:${p}%"></div>`).join("")}</div>`));
    else {
      const b = h(`<button class="btn btn-sm" style="margin-top:14px">${icon("docText", "sm")}Write a report from this</button>`);
      b.onclick = async () => {
        b.disabled = true;
        try {
          if (!Biz.demo) await api(`/api/biz/${Biz.bizId}/research`, { body: { question: `${r.title} (write up what you found; start from these pages: ${steps.filter((x) => x.url).map((x) => x.url).slice(0, 6).join(", ")})` } });
          toast("Canto will write it up next");
        } catch (e) { toast(e.message, true); b.disabled = false; }
      };
      list.appendChild(b);
    }
    box.appendChild(list);
    return box;
  }

  A.register("research", {
    title(S, w) {
      const r = pick(S, w);
      return r ? `Research <span class="sub">· ${esc(r.title)}</span>` : "Research";
    },
    badge(S) { return (S.research || []).some((r) => r.status === "running") ? "•" : ""; },
    render(w, S) {
      const list = S.research || [];
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side rs-side" style="width:270px"><div class="rs-ask-wrap"></div><div class="rs-lists"></div></div>
        <div class="ap-main"><div class="ap-scroll rs-scroll"></div></div>
      </div>`);
      el.querySelector(".rs-ask-wrap").appendChild(askBox(w));
      const r = pick(S, w);
      const lists = el.querySelector(".rs-lists");
      const reports = list.filter((x) => isReport(x) || x.status === "running"), trails = list.filter((x) => !isReport(x) && x.status !== "running");
      if (reports.length) { lists.appendChild(h(`<div class="nav-h">Reports</div>`)); reports.forEach((x) => lists.appendChild(sideItem(x, x === r, w))); }
      if (trails.length) { lists.appendChild(h(`<div class="nav-h">Search trails</div>`)); trails.forEach((x) => lists.appendChild(sideItem(x, x === r, w))); }
      const main = el.querySelector(".rs-scroll");
      if (r) main.appendChild(mainPane(r, w));
      else main.innerHTML = A.empty("search", "No research yet", "Ask Canto to research your market, competitors or customers. Each report keeps its sources, numbered, so you can check every claim.");
      w.body.appendChild(el);
    },
    apply(ev, w) {
      if (ev.payload && ev.payload.report) w.data.sel = ev.payload.report;
      const ta = w.body.querySelector(".rs-ask textarea");
      if (ta && document.activeElement === ta) return; // don't steal the owner's typing; state refresh repaints later
      Biz.ws.WM.render(w);
    },
  });
})();
