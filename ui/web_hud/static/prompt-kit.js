/* ═══════════════════════════════════════════════════════════════════════
   PromptKit — smarter prompt boxes for CantoWork and CantoCode
   Shared by app.js and cantocode.js (load prompt-kit.css with it).

     lists     "1. " / "- " lines continue on Shift+Enter (2., 3. …), Tab and
               Shift+Tab nest and un-nest, an empty item ends the list
     mentions  "@" opens a picker (apps, and project files in CantoCode); a
               picked mention shows highlighted, with the app's logo
     commands  "/" at the start opens the command list (CantoCode)
     askCard   the card the agent shows when it asks a question: options to
               click (single or multi), a field for your own answer, Skip

   The textarea stays a plain textarea. Highlights are drawn by a mirror
   layer behind it (text made transparent only while there is something to
   highlight), so typing, undo and IME behave exactly as before.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
(function () {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const SVG = {
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
    folder: '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/>',
    app: '<path d="M12 22v-5M9 8V2M15 8V2M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/>',
    slash: '<path d="M16 3 8 21"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
  };
  const svg = (n, cls = "") => `<svg class="pk-i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${SVG[n] || ""}</svg>`;

  /* ── lists ─────────────────────────────────────────────────────────── */
  const NUM = /^(\s*)(\d+)([.)])(\s+)(.*)$/;
  const BUL = /^(\s*)([-*•])(\s+)(.*)$/;
  const INDENT = "   ";

  function lineAt(v, pos) {
    const start = v.lastIndexOf("\n", pos - 1) + 1;
    let end = v.indexOf("\n", pos);
    if (end < 0) end = v.length;
    return { start, end, text: v.slice(start, end) };
  }
  function insert(ta, text, from, to) {
    ta.focus();
    if (from !== undefined) ta.setSelectionRange(from, to);
    // execCommand keeps the native undo stack; setRangeText is the fallback
    if (!document.execCommand || !document.execCommand("insertText", false, text)) {
      const s = ta.selectionStart;
      ta.setRangeText(text, ta.selectionStart, ta.selectionEnd, "end");
      ta.dispatchEvent(new Event("input", { bubbles: true }));
      ta.setSelectionRange(s + text.length, s + text.length);
    }
  }
  /* renumber the numbered list around `pos`: consecutive items at one indent */
  function renumber(ta, pos) {
    const v = ta.value;
    const lines = v.split("\n");
    let idx = v.slice(0, pos).split("\n").length - 1;
    const here = lines[idx].match(NUM);
    if (!here) return;
    const indent = here[1].length;
    let top = idx;
    for (let i = idx - 1; i >= 0; i--) {
      const m = lines[i].match(NUM);
      if (!lines[i].trim()) break;
      if (m && m[1].length === indent) { top = i; continue; }
      if ((m || lines[i].match(BUL)) && (m ? m[1] : lines[i].match(BUL)[1]).length > indent) continue;
      break;
    }
    let n = +(lines[top].match(NUM)[2]) || 1, changed = false;
    for (let i = top; i < lines.length; i++) {
      const m = lines[i].match(NUM);
      if (!lines[i].trim()) break;
      if (m && m[1].length === indent) {
        if (+m[2] !== n) { lines[i] = `${m[1]}${n}${m[3]}${m[4]}${m[5]}`; changed = true; }
        n++; continue;
      }
      const b = lines[i].match(BUL);
      if ((m && m[1].length > indent) || (b && b[1].length > indent)) continue;
      break;
    }
    if (!changed) return;
    const caret = ta.selectionStart;
    const next = lines.join("\n");
    const delta = next.length - v.length;
    ta.value = next;
    ta.setSelectionRange(caret + (delta > 0 ? 0 : 0), caret);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function continueList(ta) {
    const v = ta.value, pos = ta.selectionStart;
    if (pos !== ta.selectionEnd) return false;
    const ln = lineAt(v, pos);
    const head = v.slice(ln.start, pos);
    let m = head.match(NUM), b = !m && head.match(BUL);
    if (!m && !b) return false;
    const body = m ? m[5] : b[4];
    if (!body.trim() && pos === ln.end) {               // empty item: end the list
      insert(ta, m ? m[1] : b[1], ln.start, pos);
      return true;
    }
    const marker = m ? `${m[1]}${+m[2] + 1}${m[3]} ` : `${b[1]}${b[2]} `;
    insert(ta, "\n" + marker);
    if (m) renumber(ta, ta.selectionStart);
    return true;
  }
  function nestList(ta, out) {
    const v = ta.value, pos = ta.selectionStart;
    const ln = lineAt(v, pos);
    const m = ln.text.match(NUM), b = !m && ln.text.match(BUL);
    if (!m && !b) return false;
    const indent = (m ? m[1] : b[1]);
    if (out && !indent) return true;                    // already at the left edge
    const newIndent = out ? indent.slice(0, Math.max(0, indent.length - INDENT.length)) : indent + INDENT;
    let marker;
    if (m) {
      let n = 1;
      if (out) {      // continue the parent list's numbering
        const before = v.slice(0, ln.start).split("\n").reverse();
        for (const l of before) {
          const p = l.match(NUM);
          if (p && p[1].length === newIndent.length) { n = +p[2] + 1; break; }
          if (p && p[1].length < newIndent.length) break;
          if (!l.trim()) break;
        }
      }
      marker = `${newIndent}${n}${m[3]}${m[4]}`;
    } else marker = `${newIndent}${b[2]}${b[3]}`;
    const oldMarkerLen = m ? (m[1] + m[2] + m[3] + m[4]).length : (b[1] + b[2] + b[3]).length;
    const caretOffset = pos - ln.start - oldMarkerLen;
    insert(ta, marker, ln.start, ln.start + oldMarkerLen);
    const caret = ln.start + marker.length + Math.max(0, caretOffset);
    ta.setSelectionRange(caret, caret);
    if (m) renumber(ta, caret);
    return true;
  }
  function backspaceMarker(ta) {
    const v = ta.value, pos = ta.selectionStart;
    if (pos !== ta.selectionEnd) return false;
    const ln = lineAt(v, pos);
    const head = v.slice(ln.start, pos);
    const m = head.match(/^(\s*)(\d+[.)]|[-*•])\s+$/);
    if (!m || ln.end !== pos) return false;
    insert(ta, m[1], ln.start, pos);
    return true;
  }

  /* ── caret position (for the picker) ──────────────────────────────── */
  const MIRROR_PROPS = ["boxSizing", "width", "textAlign", "fontFamily", "fontSize", "fontWeight", "fontStyle", "letterSpacing",
    "lineHeight", "textTransform", "wordSpacing", "textIndent", "paddingTop", "paddingRight", "paddingBottom",
    "paddingLeft", "borderTopWidth", "borderRightWidth", "borderBottomWidth", "borderLeftWidth", "tabSize"];
  function caretRect(ta, pos) {
    const d = document.createElement("div");
    const cs = getComputedStyle(ta);
    for (const p of MIRROR_PROPS) d.style[p] = cs[p];
    Object.assign(d.style, { position: "fixed", visibility: "hidden", whiteSpace: "pre-wrap", overflowWrap: "break-word", top: "0", left: "-9999px" });
    d.textContent = ta.value.slice(0, pos);
    const s = document.createElement("span"); s.textContent = "​"; d.appendChild(s);
    document.body.appendChild(d);
    const r = ta.getBoundingClientRect();
    const out = { left: r.left + s.offsetLeft - ta.scrollLeft, top: r.top + s.offsetTop - ta.scrollTop, height: parseFloat(cs.lineHeight) || 20 };
    d.remove();
    return out;
  }

  /* ── the picker menu ──────────────────────────────────────────────── */
  function Menu() {
    const el = document.createElement("div");
    el.className = "pk-menu hidden";
    el.setAttribute("role", "listbox");
    document.body.appendChild(el);
    let items = [], sel = 0, onPick = null;
    const api = {
      el,
      get open() { return !el.classList.contains("hidden"); },
      show(list, at, pick, title) {
        items = list; sel = 0; onPick = pick;
        if (!list.length) { api.hide(); return; }
        let html = "", lastGroup = null;
        list.forEach((it, i) => {
          if (it.group && it.group !== lastGroup) { html += `<div class="pk-group">${esc(it.group)}</div>`; lastGroup = it.group; }
          html += `<button class="pk-item" data-i="${i}" role="option" type="button">${it.iconHtml || ""}<span class="pk-txt"><b>${esc(it.label)}${it.hintText ? ` <i>${esc(it.hintText)}</i>` : ""}</b>${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</span>${it.badge ? `<span class="pk-badge">${esc(it.badge)}</span>` : ""}</button>`;
        });
        el.innerHTML = (title ? `<div class="pk-head">${esc(title)}</div>` : "") + html;
        el.querySelectorAll(".pk-item").forEach((b) => {
          b.onmousedown = (e) => { e.preventDefault(); pickAt(+b.dataset.i); };
          b.onmousemove = () => { if (sel !== +b.dataset.i) { sel = +b.dataset.i; paint(); } };
        });
        el.classList.remove("hidden");
        paint();
        // place above the caret line, inside the window
        const w = Math.min(460, innerWidth - 16);
        el.style.width = w + "px";
        const h = el.offsetHeight;
        let left = Math.min(Math.max(8, at.left - 14), innerWidth - w - 8);
        let top = at.top - h - 8;
        if (top < 8) top = at.top + at.height + 8;
        el.style.left = left + "px"; el.style.top = top + "px";
      },
      hide() { el.classList.add("hidden"); items = []; onPick = null; },
      key(e) {
        if (!api.open) return false;
        if (e.key === "ArrowDown" || (e.key === "Tab" && !e.shiftKey && false)) { sel = (sel + 1) % items.length; paint(); return true; }
        if (e.key === "ArrowUp") { sel = (sel - 1 + items.length) % items.length; paint(); return true; }
        if (e.key === "Enter" || e.key === "Tab") { pickAt(sel); return true; }
        if (e.key === "Escape") { api.hide(); return true; }
        return false;
      },
    };
    function paint() {
      el.querySelectorAll(".pk-item").forEach((b) => b.classList.toggle("on", +b.dataset.i === sel));
      el.querySelector(".pk-item.on")?.scrollIntoView({ block: "nearest" });
    }
    function pickAt(i) { const it = items[i], fn = onPick; api.hide(); if (it && fn) fn(it); }
    return api;
  }

  /* ── highlights: a mirror layer behind the textarea ───────────────── */
  function Highlighter(ta) {
    const field = document.createElement("div");
    field.className = "pk-field";
    ta.parentNode.insertBefore(field, ta);
    const hl = document.createElement("div");
    hl.className = "pk-hl"; hl.setAttribute("aria-hidden", "true");
    field.appendChild(hl);
    field.appendChild(ta);
    const sync = () => {
      const cs = getComputedStyle(ta);
      for (const p of MIRROR_PROPS) if (p !== "width" && p !== "boxSizing") hl.style[p] = cs[p];
      hl.style.borderStyle = "solid"; hl.style.borderColor = "transparent";
      hl.style.boxSizing = "border-box";
      hl.style.width = ta.offsetWidth - (ta.offsetWidth - ta.clientWidth - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth)) + "px";
      hl.style.height = ta.offsetHeight + "px";
      hl.style.left = ta.offsetLeft + "px"; hl.style.top = ta.offsetTop + "px";
      hl.scrollTop = ta.scrollTop;
    };
    ta.addEventListener("scroll", () => { hl.scrollTop = ta.scrollTop; });
    return {
      paint(html) {
        const on = !!html;
        ta.classList.toggle("pk-on", on);
        hl.classList.toggle("hidden", !on);
        if (!on) return;
        hl.innerHTML = html;
        sync();
      },
      sync,
    };
  }

  /* ── attach to a textarea ──────────────────────────────────────────── */
  function attach(ta, opts = {}) {
    const menu = Menu();
    const hl = Highlighter(ta);
    const known = new Map();       // lowercased token -> mention item (picked or from the catalog)
    let catalog = [];              // app mentions [{token, label, logo, sub}]
    let seq = 0;
    const cmdNames = () => new Set((opts.commands?.() || []).map((c) => c.name));

    function mentionHtml(it, raw) {
      const logo = it.logo ? `<img src="${esc(it.logo)}" alt="" onerror="this.remove()">` : svg(it.kind === "file" ? (it.dir ? "folder" : "file") : "app", "pk-mi");
      return `<span class="pk-m ${it.kind === "file" ? "pk-file" : "pk-app"}"><span class="pk-at">@${logo}</span>${esc(raw.slice(1))}</span>`;
    }
    function resolve(token) {
      const k = token.toLowerCase();
      return known.get(k) || catalog.find((c) => c.keys.includes(k)) || null;
    }
    function paint() {
      const v = ta.value;
      if (!v || (!v.includes("@") && !(opts.commands && v.startsWith("/")))) { hl.paint(""); return; }
      let any = false, out = "", last = 0;
      const cm = opts.commands && v.match(/^\/([\w-]+)/);
      if (cm && cmdNames().has(cm[1].toLowerCase())) {
        out += `<span class="pk-cmd">${esc(cm[0])}</span>`; last = cm[0].length; any = true;
      }
      const rx = /(^|[\s(])(@[\w.\-/\\]*[\w/])/g;
      let m;
      while ((m = rx.exec(v))) {
        const start = m.index + m[1].length;
        if (start < last) continue;
        const it = resolve(m[2].slice(1));
        if (!it) continue;
        out += esc(v.slice(last, start)) + mentionHtml(it, m[2]);
        last = start + m[2].length; any = true;
      }
      if (!any) { hl.paint(""); return; }
      out += esc(v.slice(last));
      if (v.endsWith("\n")) out += "​";
      hl.paint(out);
    }

    async function loadApps() {
      if (!opts.apps) return;
      try {
        const list = await opts.apps();
        catalog = list.map((a) => ({ ...a, kind: "app", keys: [a.token.toLowerCase(), String(a.slug || "").toLowerCase()].filter(Boolean) }));
        paint();
      } catch { /* offline: mentions still work as plain text */ }
    }

    /* what is being typed right before the caret? */
    function trigger() {
      const v = ta.value, pos = ta.selectionStart;
      if (pos !== ta.selectionEnd) return null;
      const before = v.slice(0, pos);
      if (opts.commands && /^\/[\w-]*$/.test(before)) return { kind: "cmd", from: 0, query: before.slice(1) };
      const m = before.match(/(^|[\s(])@([\w.\-/\\]*)$/);
      if (m && (opts.apps || opts.files)) return { kind: "at", from: pos - m[2].length - 1, query: m[2] };
      return null;
    }

    async function refreshMenu() {
      const t = trigger();
      if (!t) { menu.hide(); return; }
      const at = caretRect(ta, t.from);
      const my = ++seq;
      if (t.kind === "cmd") {
        const q = t.query.toLowerCase();
        const all = opts.commands() || [];
        const list = all.filter((c) => !q || c.name.startsWith(q))
          .concat(q.length > 1 ? all.filter((c) => !c.name.startsWith(q) && (c.name.includes(q) || c.description.toLowerCase().includes(q))) : [])
          .slice(0, 30).map((c) => ({ ...c, label: "/" + c.name, hintText: c.hint, sub: c.description, iconHtml: svg("slash", "pk-li") }));
        menu.show(list, at, pickCommand, q ? "" : "Commands");
        return;
      }
      const q = t.query.toLowerCase();
      const groups = [];
      if (opts.files) {
        let files = [];
        try { files = await opts.files(t.query); } catch { files = []; }
        if (my !== seq) return;
        groups.push(...files.slice(0, 8).map((f) => ({ kind: "file", token: f.path.replace(/\/$/, ""), dir: f.dir, label: f.path,
          sub: f.dir ? "Folder" : "", iconHtml: svg(f.dir ? "folder" : "file", "pk-li"), group: "Files" })));
      }
      const apps = catalog.filter((a) => !q || a.keys.some((k) => k.startsWith(q)) || a.label.toLowerCase().includes(q))
        .sort((a, b) => (b.connected ? 1 : 0) - (a.connected ? 1 : 0)).slice(0, opts.files ? 6 : 9);
      groups.push(...apps.map((a) => ({ ...a, iconHtml: a.logo ? `<img class="pk-logo" src="${esc(a.logo)}" alt="" onerror="this.style.visibility='hidden'">` : svg("app", "pk-li"),
        badge: a.connected ? "Connected" : "", group: "Apps" })));
      if (my !== seq) return;
      menu.show(groups, at, (it) => pickMention(it, t));
    }

    function pickMention(it, t) {
      const token = it.token.replace(/\s+/g, "");
      known.set(token.toLowerCase(), it);
      const end = ta.selectionStart;
      insert(ta, "@" + token + " ", t.from, end);
      paint();
    }
    function pickCommand(c) {
      if (c.hint || c.kind === "agent" && c.needsArgs) {
        insert(ta, "/" + c.name + " ", 0, ta.selectionStart);
        paint();
        return;
      }
      insert(ta, "", 0, ta.value.length);
      opts.runCommand?.(c.name, "");
    }

    ta.addEventListener("keydown", (e) => {
      if (e.isComposing) return;
      if (menu.open && menu.key(e)) { e.preventDefault(); e.stopImmediatePropagation(); return; }
      if (opts.lists !== false) {
        if (e.key === "Enter" && e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey && continueList(ta)) { e.preventDefault(); e.stopImmediatePropagation(); return; }
        if (e.key === "Tab" && !e.ctrlKey && !e.altKey && nestList(ta, e.shiftKey)) { e.preventDefault(); e.stopImmediatePropagation(); return; }
        if (e.key === "Backspace" && backspaceMarker(ta)) { e.preventDefault(); e.stopImmediatePropagation(); return; }
      }
    }, true);
    ta.addEventListener("input", () => { paint(); refreshMenu(); });
    ta.addEventListener("click", refreshMenu);
    ta.addEventListener("blur", () => setTimeout(() => menu.hide(), 120));
    new ResizeObserver(() => hl.sync()).observe(ta);
    window.addEventListener("resize", () => menu.hide());
    loadApps();

    return {
      refresh: () => { paint(); },
      reloadApps: loadApps,
      close: () => menu.hide(),
      get menuOpen() { return menu.open; },
      /** the mentioned apps in the current text, e.g. for a hint to the agent */
      mentions() {
        const out = [];
        for (const m of ta.value.matchAll(/(^|[\s(])@([\w.\-/\\]*[\w/])/g)) { const it = resolve(m[2]); if (it) out.push(it); }
        return out;
      },
    };
  }

  /* ── the agent's question card ─────────────────────────────────────── */
  /* req: {title, plan?, questions:[{id, question, header, options:[{label, description}], multi_select,
     allow_other, placeholder}]}  ·  opts: {onSubmit(answer), onSkip(), md(text)->html, who} */
  function askCard(req, opts = {}) {
    const el = document.createElement("div");
    el.className = "pk-ask";
    const qs = req.questions || [];
    const state = qs.map(() => ({ selected: new Set(), text: "" }));
    const single = qs.length === 1;
    el.innerHTML = `<div class="pk-ask-head">${svg("help", "pk-ask-ico")}<b></b><span class="pk-ask-sp"></span>${qs.length > 1 ? `<small>${qs.length} questions</small>` : ""}</div>
      ${req.plan ? `<div class="pk-plan"></div>` : ""}
      <div class="pk-qs"></div>
      <div class="pk-ask-foot"><span class="pk-hint">${single && !qs[0]?.multi_select && qs[0]?.options?.length ? "Click an answer, or press its number" : ""}</span><span class="pk-ask-sp"></span><button type="button" class="pk-btn ghost" data-skip>Skip</button><button type="button" class="pk-btn primary" data-go disabled>Submit</button></div>`;
    el.querySelector(".pk-ask-head b").textContent = req.title || (opts.who ? `${opts.who} has a question` : "A quick question");
    if (req.plan) el.querySelector(".pk-plan").innerHTML = opts.md ? opts.md(req.plan) : esc(req.plan).replace(/\n/g, "<br>");
    const box = el.querySelector(".pk-qs");
    const go = el.querySelector("[data-go]");
    const ready = () => state.every((s, i) => s.selected.size || s.text.trim() || (!qs[i].options.length && !qs[i].allow_other));
    const sync = () => { go.disabled = !ready(); };
    const answer = () => ({ answers: Object.fromEntries(qs.map((q, i) => [q.id, { selected: [...state[i].selected], text: state[i].text.trim() }])) });
    let done = false;
    const submit = () => { if (done || !ready()) return; done = true; el.classList.add("sent"); opts.onSubmit?.(answer()); };

    qs.forEach((q, qi) => {
      const sec = document.createElement("div");
      sec.className = "pk-q";
      sec.innerHTML = `${q.header ? `<span class="pk-chip">${esc(q.header)}</span>` : ""}<div class="pk-qt"></div>
        <div class="pk-opts" role="${q.multi_select ? "group" : "radiogroup"}"></div>
        ${q.allow_other !== false ? `<div class="pk-other"><input type="${q.secret ? "password" : "text"}" maxlength="4000"${q.secret ? ' autocomplete="off" spellcheck="false"' : ""}></div>` : ""}
        ${q.secret ? `<div class="pk-secret-note">${svg("lock")}<span>Stored encrypted on this computer. The agent never sees it.</span>${q.link ? `<a target="_blank" rel="noopener">Get a key</a>` : ""}</div>` : ""}`;
      sec.querySelector(".pk-qt").textContent = q.question;
      if (q.secret && q.link && /^https?:\/\//.test(q.link)) sec.querySelector(".pk-secret-note a").href = q.link;
      if (q.multi_select) sec.querySelector(".pk-qt").insertAdjacentHTML("beforeend", ` <small>Pick any</small>`);
      const optsBox = sec.querySelector(".pk-opts");
      (q.options || []).forEach((o, oi) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "pk-opt" + (q.multi_select ? " multi" : "");
        b.setAttribute("role", q.multi_select ? "checkbox" : "radio");
        b.innerHTML = `<span class="pk-key">${oi + 1}</span><span class="pk-ot"><b></b>${o.description ? "<small></small>" : ""}</span><span class="pk-tick">${svg("check")}</span>`;
        b.querySelector("b").textContent = o.label;
        if (o.description) b.querySelector("small").textContent = o.description;
        b.onclick = () => {
          const s = state[qi];
          if (q.multi_select) { s.selected.has(o.label) ? s.selected.delete(o.label) : s.selected.add(o.label); }
          else { s.selected = new Set([o.label]); }
          optsBox.querySelectorAll(".pk-opt").forEach((x, xi) => { const on = s.selected.has(q.options[xi].label); x.classList.toggle("on", on); x.setAttribute("aria-checked", on); });
          sync();
          if (single && !q.multi_select) submit();       // one question, one click
        };
        optsBox.appendChild(b);
      });
      const inp = sec.querySelector(".pk-other input");
      if (inp) {
        inp.placeholder = q.placeholder || (q.options?.length ? "Or type your own answer…" : "Type your answer…");
        inp.oninput = () => { state[qi].text = inp.value; sync(); };
        inp.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } e.stopPropagation(); };
      }
      box.appendChild(sec);
    });
    el.querySelector("[data-skip]").onclick = () => { if (done) return; done = true; el.classList.add("sent"); opts.onSkip?.(); };
    go.onclick = submit;
    // number keys pick options of the first unanswered question
    el.tabIndex = -1;
    el.addEventListener("keydown", (e) => {
      if (e.target.tagName === "INPUT") return;
      const n = parseInt(e.key, 10);
      if (n >= 1 && n <= 9) {
        const qi = Math.max(0, state.findIndex((s) => !s.selected.size));
        el.querySelectorAll(".pk-q")[qi]?.querySelectorAll(".pk-opt")[n - 1]?.click();
      } else if (e.key === "Enter") submit();
    });
    sync();
    setTimeout(() => { if (!el.contains(document.activeElement)) (document.activeElement?.tagName === "TEXTAREA" ? null : el.focus({ preventScroll: true })); }, 30);
    return el;
  }

  /* a short, readable line for an answered card (activity trails) */
  function answerSummary(req, answer) {
    if (!answer || answer.skipped) return "Skipped";
    const qs = req?.questions || [];
    return qs.map((q) => {
      if (q.secret) return answer.answers?.[q.id] ? "Key saved securely" : "—";
      const a = answer.answers?.[q.id] || {};
      return [...(a.selected || []), a.text ? `“${a.text}”` : ""].filter(Boolean).join(", ") || "—";
    }).join(" · ");
  }

  window.PromptKit = { attach, askCard, answerSummary, continueList, nestList };
})();
