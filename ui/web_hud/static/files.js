/* ═══════════════════════════════════════════════════════════════════════
   Files the agent made (core/outputs.py) — chat cards + side panel.

   A reply that produced a PDF / Word / Excel / slides file carries
   meta.files. Each file shows as a card under the answer; clicking it opens
   the side panel with a live preview, Save as…, Open, and Save to Google
   Drive (asks to connect Drive first when it isn't connected).
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";

  const KIND_LABEL = { pdf: "Document", doc: "Document", sheet: "Spreadsheet", slides: "Presentation", text: "Text", web: "Web page", image: "Image", video: "Video", audio: "Audio", archive: "Archive", file: "File" };
  const KIND_ICON = { sheet: "list", slides: "layers", web: "globe", image: "image", video: "video", audio: "music", archive: "box" };
  const DRIVE_SVG = `<svg viewBox="0 0 87.3 78" class="drive-logo" aria-hidden="true"><path d="m6.6 66.85 3.85 6.65c.8 1.4 1.95 2.5 3.3 3.3l13.75-23.8h-27.5c0 1.55.4 3.1 1.2 4.5z" fill="#0066da"/><path d="m43.65 25-13.75-23.8c-1.35.8-2.5 1.9-3.3 3.3l-25.4 44a9.06 9.06 0 0 0-1.2 4.5h27.5z" fill="#00ac47"/><path d="m73.55 76.8c1.35-.8 2.5-1.9 3.3-3.3l1.6-2.75 7.65-13.25c.8-1.4 1.2-2.95 1.2-4.5h-27.502l5.852 11.5z" fill="#ea4335"/><path d="m43.65 25 13.75-23.8c-1.35-.8-2.9-1.2-4.5-1.2h-18.5c-1.6 0-3.15.45-4.5 1.2z" fill="#00832d"/><path d="m59.8 53h-32.3l-13.75 23.8c1.35.8 2.9 1.2 4.5 1.2h50.8c1.6 0 3.15-.45 4.5-1.2z" fill="#2684fc"/><path d="m73.4 26.5-12.7-22c-.8-1.4-1.95-2.5-3.3-3.3l-13.75 23.8 16.15 28h27.45c0-1.55-.4-3.1-1.2-4.5z" fill="#ffba00"/></svg>`;
  const EXPAND = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';
  const SHRINK = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7"/></svg>';
  const DOWNLOAD = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12M7 10l5 5 5-5M5 21h14"/></svg>';

  const url = (f, dl) => `${API}/api/outputs/${f.id}${dl ? "?download=1" : ""}`;
  const extUp = (f) => (f.ext || "").toUpperCase();
  const typeLine = (f) => `${KIND_LABEL[f.kind] || "File"} · ${extUp(f)}`;

  function tile(f) {
    const ico = KIND_ICON[f.kind] || "file";
    return `<span class="fc-tile k-${esc(f.kind || "file")}">${icon(ico)}<i>${esc(extUp(f).slice(0, 4))}</i></span>`;
  }

  /* ── actions ────────────────────────────────────────────────────────── */
  async function saveAs(f) {
    const py = window.pywebview?.api;
    if (py?.save_output) {
      try {
        const r = await py.save_output(f.id);
        if (r?.ok) toast(`Saved a copy of ${f.name}`, false, () => openExternal(f, true));
        else if (r && !r.cancelled) toast(r.error || "Couldn't save the file.", true);
      } catch { toast("Couldn't save the file.", true); }
      return;
    }
    // plain browser (dev harness): let the browser download it
    const a = document.createElement("a");
    a.href = url(f, true); a.download = f.name;
    document.body.appendChild(a); a.click(); a.remove();
  }
  async function openExternal(f, reveal) {
    try {
      const r = await fetch(`${API}/api/outputs/${f.id}/open${reveal ? "?reveal=1" : ""}`, { method: "POST" });
      if (!r.ok) throw new Error();
    } catch { toast(reveal ? "Couldn't open the folder." : "Couldn't open the file.", true); }
  }

  /* Google Drive: upload; if Drive isn't connected, ask, sign in, retry */
  let driveWait = null;   // { file, btn } while the browser sign-in is open
  async function toDrive(f, btn) {
    setDriveBusy(btn, "Saving to Drive…");
    let r;
    try {
      const res = await fetch(`${API}/api/outputs/${f.id}/drive`, { method: "POST", signal: AbortSignal.timeout(200000) });
      r = await res.json();
      if (!res.ok) throw new Error(r.error || "");
    } catch (e) {
      setDriveBusy(btn, null);
      toast(e.message || "Couldn't save to Google Drive.", true);
      return;
    }
    if (r.status === "needs_connect") { setDriveBusy(btn, null); askConnect(f, btn); return; }
    setDriveBusy(btn, null, true);
    toast(`Saved ${f.name} to Google Drive — open it`, false, () => openLink(r.link));
  }
  function askConnect(f, btn) {
    const m = modal(`
      <div class="fp-connect">
        <span class="fp-connect-logo">${DRIVE_SVG}</span>
        <h4>Connect Google Drive</h4>
        <p>To save <b>${esc(f.name)}</b> to your Drive, connect your Google account once. You'll sign in with Google in your browser, then the file is saved automatically.</p>
        <div class="actions"><button class="btn btn-secondary" data-x>Not now</button><button class="btn btn-primary" data-go>Connect Google Drive</button></div>
      </div>`);
    m.el.querySelector("[data-go]").onclick = async () => {
      m.close();
      setDriveBusy(btn, "Waiting for Google sign-in…");
      try {
        const res = await fetch(`${API}/api/outputs/${f.id}/drive?connect=1`, { method: "POST" });
        const r = await res.json();
        if (!res.ok) throw new Error(r.error || "");
        if (r.status === "connected") { toDrive(f, btn); return; }
        driveWait = { file: f, btn };
      } catch (e) {
        setDriveBusy(btn, null);
        toast(e.message || "Couldn't start the Google sign-in.", true);
      }
    };
  }
  function setDriveBusy(btn, label, done) {
    if (!btn) return;
    btn.classList.toggle("busy", !!label);
    btn.disabled = !!label;
    btn.title = label || (done ? "Saved to Google Drive" : "Save to Google Drive");
    btn.classList.toggle("done", !!done);
  }
  function openLink(href) {
    const a = document.createElement("a");
    a.href = href; a.target = "_blank"; a.rel = "noopener";
    document.body.appendChild(a); a.click(); a.remove();
  }

  /* Connected Business: copy into the active business's Library */
  async function toBusiness(f, biz) {
    try {
      const res = await fetch(`${API}/api/outputs/${f.id}/business`, { method: "POST" });
      const r = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(r.error || "Couldn't save it to the business.");
      toast(r.message || `Saved to ${biz.name}`);
    } catch (e) { toast(e.message, true); }
  }

  function moreMenu(anchor, f) {
    const biz = window.cwActiveBusiness?.();
    openMenu(anchor, [
      { icon: "file", label: "Save as…", run: () => saveAs(f) },
      { icon: "external", label: "Open in default app", run: () => openExternal(f) },
      { icon: "app", label: "Show in folder", run: () => openExternal(f, true) },
      { sep: true },
      ...(biz ? [{ icon: "briefcase", label: `Save to ${biz.name}`, sub: "Business Builder › Library", run: () => toBusiness(f, biz) }] : []),
      { label: "Save to Google Drive", run: () => toDrive(f, Panel.file?.id === f.id ? Panel.el?.querySelector(".fp-drive") : null) },
    ], null, "down");
    // the menu has no Drive icon in ICONS: drop the logo in
    const items = document.querySelectorAll(".menu .menu-item");
    const last = items[items.length - 1];
    if (last) last.insertAdjacentHTML("afterbegin", `<span class="menu-drive">${DRIVE_SVG}</span>`);
  }

  /* ── chat cards ─────────────────────────────────────────────────────── */
  function cards(files) {
    const wrap = document.createElement("div");
    wrap.className = "file-cards";
    for (const f of files || []) {
      const c = document.createElement("div");
      c.className = "file-card";
      c.tabIndex = 0;
      c.setAttribute("role", "button");
      c.dataset.fid = f.id;
      c.title = `Open ${f.name}`;
      c.innerHTML = `${tile(f)}
        <div class="fc-meta"><b>${esc(f.name.replace(/\.[^.]+$/, ""))}</b><small>${esc(typeLine(f))}${f.size ? " · " + fmtSize(f.size) : ""}</small></div>
        <div class="fc-split">
          <button class="fc-dl" data-act="save">Download</button>
          <button class="fc-more" data-act="more" title="More options">${icon("chevDown", "sm")}</button>
        </div>`;
      c.onclick = (e) => {
        const act = e.target.closest("[data-act]")?.dataset.act;
        e.stopPropagation();
        if (act === "save") saveAs(f);
        else if (act === "more") moreMenu(e.target.closest("[data-act]"), f);
        else Panel.open(f);
      };
      c.onkeydown = (e) => { if (e.key === "Enter" && e.target === c) Panel.open(f); };
      wrap.appendChild(c);
    }
    return wrap;
  }

  /* Old replies listed raw paths ("Location: C:\…"). With a card right
     below, drop those lines from the rendered answer. */
  const PATH_LINE = /^\s*(?:[-*]\s*)?(?:\*\*)?(?:file(?:\s*path)?|location|path|saved (?:to|at|in)|output)(?:\*\*)?\s*:?\s*(?:\*\*)?\s*`?(?:[A-Za-z]:[\\/]|\\\\|\/)[^\n]*$/i;
  function stripPaths(md) {
    return String(md || "").split("\n").filter((l) => !PATH_LINE.test(l)).join("\n").replace(/\n{3,}/g, "\n\n");
  }

  /* ── side panel ─────────────────────────────────────────────────────── */
  const Panel = {
    el: null, file: null, chatId: null,

    mount() {
      if (this.el) return;
      const view = $("view-chat");
      this.el = document.createElement("aside");
      this.el.className = "file-panel";
      this.el.setAttribute("aria-label", "File preview");
      this.el.innerHTML = `
        <div class="fp-grip" title="Drag to resize"></div>
        <div class="fp-head">
          <div class="fp-title"><b></b><small></small></div>
          <button class="icon-btn fp-drive" data-act="drive" title="Save to Google Drive">${DRIVE_SVG}<span class="fp-spin"></span></button>
          <button class="icon-btn" data-act="save" title="Save as…">${DOWNLOAD}</button>
          <button class="icon-btn" data-act="more" title="More">${icon("more")}</button>
          <button class="icon-btn" data-act="expand" title="Expand">${EXPAND}</button>
          <button class="icon-btn" data-act="close" title="Close">${icon("x")}</button>
        </div>
        <div class="fp-body"></div>`;
      view.appendChild(this.el);
      this.el.querySelector(".fp-head").onclick = (e) => {
        const b = e.target.closest("[data-act]");
        if (!b || !this.file) return;
        const act = b.dataset.act;
        if (act === "close") this.close();
        else if (act === "expand") this.toggleWide();
        else if (act === "save") saveAs(this.file);
        else if (act === "drive") toDrive(this.file, b);
        else if (act === "more") moreMenu(b, this.file);
      };
      // drag the left edge to resize
      const grip = this.el.querySelector(".fp-grip");
      grip.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        grip.setPointerCapture(e.pointerId);
        const right = view.getBoundingClientRect().right;
        document.body.classList.add("fp-resizing");
        const move = (ev) => {
          const w = Math.max(360, Math.min(right - ev.clientX, view.clientWidth - 380));
          this.el.style.setProperty("--fp-w", w + "px");
        };
        const up = () => {
          grip.removeEventListener("pointermove", move);
          document.body.classList.remove("fp-resizing");
          prefs.set("filePanelW", parseInt(this.el.style.getPropertyValue("--fp-w")) || null);
        };
        grip.addEventListener("pointermove", move);
        grip.addEventListener("pointerup", up, { once: true });
      });
      const w = prefs.get("filePanelW", null);
      if (w) this.el.style.setProperty("--fp-w", w + "px");
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && this.file && !document.querySelector(".scrim, .menu")) this.close();
      });
    },

    open(f) {
      this.mount();
      this.file = f;
      this.chatId = S.chatId;
      this.el.querySelector(".fp-title b").textContent = f.name.replace(/\.[^.]+$/, "");
      this.el.querySelector(".fp-title small").textContent = extUp(f);
      this.el.querySelector(".fp-title").title = f.name;
      const drive = this.el.querySelector(".fp-drive");
      setDriveBusy(drive, driveWait && driveWait.file.id === f.id ? "Waiting for Google sign-in…" : null);
      $("view-chat").classList.add("fp-open");
      document.querySelectorAll(".file-card").forEach((c) => c.classList.toggle("on", c.dataset.fid === f.id));
      this.render(f);
    },

    close() {
      if (!this.el) return;
      this.file = null;
      $("view-chat").classList.remove("fp-open", "fp-wide");
      this.el.querySelector(".fp-body").innerHTML = "";
      document.querySelectorAll(".file-card.on").forEach((c) => c.classList.remove("on"));
    },

    toggleWide() {
      const wide = $("view-chat").classList.toggle("fp-wide");
      const b = this.el.querySelector('[data-act="expand"]');
      b.innerHTML = wide ? SHRINK : EXPAND;
      b.title = wide ? "Back to chat" : "Expand";
    },

    /* the open chat changed: a panel from another chat shouldn't linger */
    onThread(chatId) { if (this.file && chatId !== this.chatId) this.close(); },

    async render(f) {
      const body = this.el.querySelector(".fp-body");
      body.className = "fp-body";
      body.innerHTML = `<div class="fp-loading"><span class="fp-spin on"></span>Opening ${esc(f.name)}…</div>`;
      let p;
      try {
        const r = await fetch(`${API}/api/outputs/${f.id}/preview`, { signal: AbortSignal.timeout(30000) });
        if (r.status === 404) { this.missing(body, f); return; }
        p = await r.json();
      } catch { p = { type: "none", error: "Couldn't load the preview." }; }
      if (this.file !== f) return;     // another file was opened meanwhile
      body.innerHTML = "";
      const t = p.type;
      if (t === "pdf") {
        this.pdf(body, f);
      } else if (t === "web") {
        body.classList.add("is-frame");
        body.innerHTML = `<iframe title="${esc(f.name)}" sandbox="allow-scripts" src="${url(f)}"></iframe>`;
      } else if (t === "image") {
        body.innerHTML = `<div class="fp-image"><img alt="${esc(f.name)}" src="${url(f)}"></div>`;
      } else if (t === "video") {
        body.innerHTML = `<div class="fp-image fp-media"><video controls preload="metadata" playsinline src="${url(f)}"></video></div>`;
      } else if (t === "audio") {
        body.innerHTML = `<div class="fp-image fp-media"><audio controls preload="metadata" src="${url(f)}"></audio></div>`;
      } else if (t === "html") {
        body.classList.add("is-paper");
        const page = document.createElement("article");
        page.className = "fp-page";
        page.innerHTML = p.html || "<p class='fp-empty-doc'>This document is empty.</p>";
        body.appendChild(page);
      } else if (t === "sheets") {
        this.sheets(body, p.sheets || []);
      } else if (t === "slides") {
        body.classList.add("is-paper");
        const deck = document.createElement("div");
        deck.className = "fp-deck";
        (p.slides || []).forEach((s, i) => {
          const d = document.createElement("div");
          d.className = "fp-slide";
          d.innerHTML = `<span class="fp-slide-n">${i + 1}</span><h3></h3><ul></ul>`;
          d.querySelector("h3").textContent = s.title || `Slide ${i + 1}`;
          const ul = d.querySelector("ul");
          for (const l of s.lines || []) { const li = document.createElement("li"); li.textContent = l; ul.appendChild(li); }
          deck.appendChild(d);
        });
        if (!(p.slides || []).length) deck.innerHTML = `<p class="fp-empty-doc">No slides found.</p>`;
        body.appendChild(deck);
      } else if (t === "markdown") {
        body.classList.add("is-paper");
        body.innerHTML = `<article class="fp-page md">${renderMarkdown(p.text || "")}</article>`;
      } else if (t === "text") {
        const pre = document.createElement("pre");
        pre.className = "fp-text";
        pre.textContent = p.text || "";
        body.appendChild(pre);
      } else {
        body.innerHTML = `<div class="fp-none">${tile(f)}<b>${esc(f.name)}</b>
          <span>${esc(p.error || `There's no preview for ${extUp(f)} files yet.`)}</span>
          <div class="fp-none-actions"><button class="btn btn-primary btn-sm" data-o>${icon("external", "sm")}Open in default app</button><button class="btn btn-secondary btn-sm" data-s>Save as…</button></div></div>`;
        body.querySelector("[data-o]").onclick = () => openExternal(f);
        body.querySelector("[data-s]").onclick = () => saveAs(f);
      }
    },

    /* PDF pages drawn with the bundled pdf.js (vendor/pdfjs) as white
       pages on grey; the browser's own viewer is the fallback. */
    async pdf(body, f) {
      body.classList.add("is-paper", "is-pdf");
      const deck = document.createElement("div");
      deck.className = "fp-pdf";
      body.appendChild(deck);
      try {
        const lib = await import("./vendor/pdfjs/pdf.min.mjs");
        lib.GlobalWorkerOptions.workerSrc = new URL("./vendor/pdfjs/pdf.worker.min.mjs", location.href).href;
        const doc = await lib.getDocument({ url: url(f), isEvalSupported: false }).promise;
        // fixed render size; CSS scales the page to the panel (which may still be sliding open)
        const width = 860;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        for (let n = 1; n <= Math.min(doc.numPages, 200); n++) {
          if (this.file !== f) return;
          const page = await doc.getPage(n);
          const base = page.getViewport({ scale: 1 });
          const vp = page.getViewport({ scale: (width / base.width) * dpr });
          const cv = document.createElement("canvas");
          cv.className = "fp-pdf-page";
          cv.width = vp.width; cv.height = vp.height;
          deck.appendChild(cv);
          await page.render({ canvasContext: cv.getContext("2d"), viewport: vp }).promise;
        }
      } catch (e) {
        if (this.file !== f) return;
        body.className = "fp-body is-frame";
        body.innerHTML = `<iframe title="${esc(f.name)}" src="${url(f)}#view=FitH"></iframe>`;
      }
    },

    missing(body, f) {
      body.innerHTML = `<div class="fp-none">${tile(f)}<b>${esc(f.name)}</b><span>This file was moved or deleted from your computer, so it can't be shown.</span></div>`;
    },

    sheets(body, sheets) {
      body.classList.add("is-sheet");
      if (!sheets.length) { body.innerHTML = `<div class="fp-none"><span>This workbook is empty.</span></div>`; return; }
      const tabs = document.createElement("div");
      tabs.className = "fp-tabs";
      const grid = document.createElement("div");
      grid.className = "fp-grid";
      const col = (i) => { let s = ""; i++; while (i) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); } return s; };
      const show = (k) => {
        tabs.querySelectorAll("button").forEach((b, i) => b.classList.toggle("on", i === k));
        const rows = sheets[k].rows || [];
        const w = rows.reduce((m, r) => Math.max(m, r.length), 0);
        let h = `<table><thead><tr><th class="rn"></th>${Array.from({ length: w }, (_, i) => `<th>${col(i)}</th>`).join("")}</tr></thead><tbody>`;
        rows.forEach((r, ri) => {
          h += `<tr><th class="rn">${ri + 1}</th>`;
          for (let i = 0; i < w; i++) {
            const v = r[i] ?? "";
            const num = /^-?[\d,]+(\.\d+)?%?$/.test(v);
            h += `<td${num ? ' class="num"' : ""}>${esc(v)}</td>`;
          }
          h += "</tr>";
        });
        if (!rows.length) h += `<tr><td class="fp-empty-cell">This sheet is empty.</td></tr>`;
        grid.innerHTML = h + "</tbody></table>";
        grid.scrollTop = 0;
      };
      sheets.forEach((s, i) => {
        const b = document.createElement("button");
        b.textContent = s.name;
        b.onclick = () => show(i);
        tabs.appendChild(b);
      });
      body.append(grid, tabs);
      if (sheets.length < 2) tabs.classList.add("single");
      show(0);
    },
  };

  /* Drive sign-in finished (from app.js "plugins" events): carry on */
  function onPluginEvent(msg) {
    if (!driveWait || msg.slug !== "googledrive") return false;
    const w = driveWait;
    if (msg.event === "connected") { driveWait = null; toDrive(w.file, w.btn); return true; }
    if (msg.event === "failed" || msg.event === "cancelled") { driveWait = null; setDriveBusy(w.btn, null); }
    return false;
  }

  window.FilePanel = {
    cards, stripPaths, onPluginEvent,
    open: (f) => Panel.open(f),
    close: () => Panel.close(),
    onThread: (id) => Panel.onThread(id),
    /* a fresh reply with files: show the newest one when there's room */
    onFreshReply(files) {
      if (!files?.length || innerWidth < 1100 || Panel.file) return;
      Panel.open(files[files.length - 1]);
    },
  };
})();
