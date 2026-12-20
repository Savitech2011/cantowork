/* CantoWork — "Bring your chats": import conversations from ChatGPT, Claude
   and chat files, so people can continue where they left off.
   Backend: core/importers/ (routes.py). Uses app.js globals: modal, icon, esc,
   toast, go, refreshChats, API. */
(function () {
  "use strict";

  const SOURCES = {
    chatgpt: {
      name: "ChatGPT", logo: "logos/providers/openai.svg",
      steps: [
        "In ChatGPT, open <b>Settings → Data controls</b>.",
        "Click <b>Export data</b>, then <b>Confirm export</b>.",
        "ChatGPT emails you a download link. It can take a few minutes or longer for big accounts.",
        "Download the <b>.zip</b> and drop it below. No need to unzip it.",
      ],
    },
    claude: {
      name: "Claude", logo: "logos/providers/anthropic.svg",
      steps: [
        "In Claude, open <b>Settings → Privacy</b>.",
        "Click <b>Export data</b>.",
        "Claude emails you a download link when the export is ready.",
        "Download the <b>.zip</b> and drop it below. No need to unzip it.",
      ],
    },
    gemini: {
      name: "Gemini", logo: "logos/providers/gemini.svg", sub: "Google Takeout export",
      steps: [
        "Go to <b>takeout.google.com</b> and click <b>Deselect all</b>.",
        "Tick <b>My Activity</b>, click <b>All activity data included</b> and leave only <b>Gemini Apps</b> ticked.",
        "Click <b>Next step → Create export</b>. Google emails you a download link.",
        "Download the <b>.zip</b> and drop it below. Gemini keeps your prompts as a list, so CantoWork puts them back into chats by time — a long break starts a new chat.",
      ],
    },
    other: {
      name: "Another app", icon: "file", sub: "Markdown, text or JSON",
      steps: [
        "Save your chat as a <b>Markdown</b>, <b>text</b> or <b>JSON</b> file, or put several in a <b>.zip</b>.",
        "Lines like <b>You:</b> and <b>Assistant:</b> become separate turns. JSON with role and content works too.",
        "A ChatGPT or Claude <b>conversations.json</b> works here as well.",
      ],
    },
  };
  const CODING = {
    codex: { name: "Codex", logo: "logos/providers/openai.svg" },
    claude_code: { name: "Claude Code", logo: "logos/providers/anthropic.svg" },
    gemini_cli: { name: "Gemini CLI", logo: "logos/providers/gemini.svg" },
    cursor: { name: "Cursor", icon: "code" },
  };
  const codingLogo = (s) => (s.logo ? `<img src="${s.logo}" alt="">` : icon(s.icon || "code"));
  const MEM_APPS = [
    { id: "chatgpt", name: "ChatGPT", logo: "logos/providers/openai.svg" },
    { id: "claude", name: "Claude", logo: "logos/providers/anthropic.svg" },
    { id: "gemini", name: "Gemini", logo: "logos/providers/gemini.svg" },
    { id: "other", name: "your other AI app", label: "Other app" },
  ];
  const PRIVACY ="Your export stays on this computer. Only the chats you open and continue are sent to your AI model, like any other chat.";
  const DAY = 86400;

  const baseName = (p) => String(p || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || String(p || "");
  const fmtDate = (ts) => ts ? new Date(ts * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "";
  const logoHtml = (s) => s.logo ? `<img src="${s.logo}" alt="">` : icon(s.icon || "file");

  async function call(path, opts = {}) {
    const r = await fetch(API + path, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined });
    let data = {};
    try { data = await r.json(); } catch { /* empty */ }
    if (!r.ok) throw new Error(data.error || `Something went wrong (${r.status}).`);
    return data;
  }

  function open(source) {
    let jobId = null, poll = null, xhr = null;
    const m = modal(`<div class="imp"></div>`, { wide: true, onClose: () => {
      clearInterval(poll); xhr?.abort();
      if (jobId && state !== "importing") fetch(`${API}/api/import/jobs/${jobId}`, { method: "DELETE" }).catch(() => {});
    } });
    const root = m.el.querySelector(".imp");
    let state = "pick";

    function pick() {
      state = "pick";
      root.innerHTML = `<h4>Bring your chats and memories to CantoWork</h4>
        <p class="imp-sub">Move over from another AI app and pick up right where you left off.</p>
        <div class="imp-sec">Chats</div>
        <div class="imp-tiles">${Object.entries(SOURCES).map(([id, s]) => `
          <button class="imp-tile" data-src="${id}"><span class="imp-logo">${logoHtml(s)}</span><b>${esc(s.name)}</b>
          <small>${s.sub || "Upload your data export"}</small></button>`).join("")}</div>
        <div class="imp-sec">Coding sessions on this computer <span class="imp-sec-note">· continue them in CantoCode</span></div>
        <div class="imp-tiles four">${Object.entries(CODING).map(([id, s]) => `
          <button class="imp-tile" data-code="${id}" disabled><span class="imp-logo">${codingLogo(s)}<i class="imp-badge">${icon("terminal", "sm")}</i></span><b>${esc(s.name)}</b>
          <small class="imp-found">Looking…</small></button>`).join("")}</div>
        <div class="imp-sec">Memories</div>
        <button class="imp-tile wide" data-mem><span class="imp-logos-row">${MEM_APPS.filter((a) => a.logo).map((a) => `<span class="imp-logo sm"><img src="${a.logo}" alt=""></span>`).join("")}</span>
          <span><b>What your AI knows about you</b><small>Your name, work, projects and how you like answers — from ChatGPT, Claude, Gemini or any AI app.</small></span>${icon("chevRight", "sm")}</button>
        <div class="imp-note">${icon("shield", "sm")}<span>${PRIVACY}</span></div>
        <div class="actions"><button class="btn btn-ghost" data-close>Cancel</button></div>`;
      root.querySelectorAll(".imp-tile[data-src]").forEach((b) => b.onclick = () => how(b.dataset.src));
      root.querySelectorAll(".imp-tile[data-code]").forEach((b) => b.onclick = () => scanLocal(b.dataset.code));
      root.querySelector("[data-mem]").onclick = () => { if (CODING[memApp]) memApp = "chatgpt"; memPaste(); };
      root.querySelector("[data-close]").onclick = m.close;
      // count (not read) what's on this computer
      call("/api/import/local").then((d) => {
        for (const [id, info] of Object.entries(d || {})) {
          const b = root.querySelector(`[data-code="${id}"]`);
          if (!b) continue;
          const n = info.readable || 0;
          b.disabled = !n;
          b.querySelector(".imp-found").textContent = n ? `${n.toLocaleString()} session${n === 1 ? "" : "s"} found` : info.found ? "Can't read these yet" : "None found";
          if (info.note) b.title = info.note;
        }
      }).catch(() => root.querySelectorAll(".imp-found").forEach((s) => s.textContent = "Couldn't check"));
    }

    /* ── coding sessions on this computer → CantoCode threads ── */
    async function scanLocal(src) {
      state = "how";
      const s = CODING[src];
      root.innerHTML = `<button class="imp-back">${icon("chevRight", "sm")}Back</button>
        <h4><span class="imp-logo sm">${codingLogo(s)}</span>Import from ${esc(s.name)}</h4>
        <p class="imp-sub">Reading the ${esc(s.name)} sessions saved on this computer. They're only read, never changed.</p>
        <div class="imp-status"></div>`;
      root.querySelector(".imp-back").onclick = pick;
      try { jobId = (await call(`/api/import/local/${src}`, { method: "POST" })).id; }
      catch (e) { return status(esc(e.message), true); }
      watchReading();
    }

    /* ── memories: copy a prompt → paste the answer → review → save ── */
    let memApp = "chatgpt", memText = "";
    async function memPaste() {
      state = "memory";
      if (CODING[memApp]) return memInstructions();
      let prompt = "";
      try { prompt = (await call("/api/import/memory/prompt")).prompt; } catch (e) { prompt = ""; }
      root.innerHTML = `<button class="imp-back">${icon("chevRight", "sm")}Back</button>
        <h4>Import your memories</h4>
        <p class="imp-sub">Your old assistant learned things about you. Ask it to write them down, then paste its answer here.</p>
        <div class="imp-apps">${MEM_APPS.map((a) => `<button data-app="${a.id}" class="${a.id === memApp ? "on" : ""}">${a.logo ? `<img src="${a.logo}" alt="">` : icon("chat", "sm")}${esc(a.label || a.name)}</button>`).join("")}</div>
        <ol class="imp-steps">
          <li>Copy this prompt and send it in a <b>new chat</b> in <b class="imp-appname"></b>.</li>
        </ol>
        <div class="imp-prompt"><pre></pre><button class="btn btn-secondary btn-sm" data-copy>${icon("copy", "sm")}Copy prompt</button></div>
        <ol class="imp-steps" start="2"><li>Paste its whole answer below.</li></ol>
        <textarea class="imp-paste" placeholder="Paste the answer here…"></textarea>
        <div class="imp-status"></div>
        <div class="imp-note">${icon("shield", "sm")}<span>You'll see every fact before anything is saved. Leave out anything you don't want CantoWork to remember.</span></div>
        <div class="actions"><button class="btn btn-ghost" data-close>Cancel</button><button class="btn btn-primary" data-next disabled>Review memories</button></div>`;
      root.querySelector(".imp-back").onclick = pick;
      root.querySelector("[data-close]").onclick = m.close;
      root.querySelector(".imp-prompt pre").textContent = prompt;
      const appName = () => (MEM_APPS.find((a) => a.id === memApp) || MEM_APPS[3]).name;
      root.querySelector(".imp-appname").textContent = appName();
      root.querySelectorAll(".imp-apps button").forEach((b) => b.onclick = () => {
        memApp = b.dataset.app;
        root.querySelectorAll(".imp-apps button").forEach((x) => x.classList.toggle("on", x === b));
        root.querySelector(".imp-appname").textContent = appName();
      });
      root.querySelector("[data-copy]").onclick = async (e) => {
        try { await navigator.clipboard.writeText(prompt); e.currentTarget.innerHTML = `${icon("check", "sm")}Copied`; }
        catch { toast("Couldn't copy — select the text and copy it yourself.", true); }
      };
      const ta = root.querySelector(".imp-paste"), next = root.querySelector("[data-next]");
      ta.value = memText;
      const sync = () => { memText = ta.value; next.disabled = ta.value.trim().length < 10; };
      ta.oninput = sync; sync();
      next.onclick = async () => {
        next.disabled = true; ta.disabled = true;
        next.innerHTML = `<span class="imp-spin"></span>Reading…`;
        try { memReview((await call("/api/import/memory/split", { method: "POST", body: JSON.stringify({ text: ta.value, app: memApp }) })).facts || []); }
        catch (e) { status(esc(e.message), true); next.disabled = false; ta.disabled = false; next.textContent = "Review memories"; }
      };
    }

    /* Codex / Claude Code: the instructions file the user wrote is the memory source */
    async function memInstructions() {
      const app = CODING[memApp];
      root.innerHTML = `<button class="imp-back">${icon("chevRight", "sm")}Back</button><h4>Import your ${esc(app.name)} instructions</h4><div class="imp-status"></div>`;
      root.querySelector(".imp-back").onclick = () => { memApp = "chatgpt"; pick(); };
      let files = [];
      try { files = (await call("/api/import/memory/instructions")).files || []; } catch (e) { return status(esc(e.message), true); }
      const f = files.find((x) => x.app === app.name);
      root.innerHTML = `<button class="imp-back">${icon("chevRight", "sm")}Back</button>
        <h4><span class="imp-logo sm">${codingLogo(app)}</span>Import your ${esc(app.name)} instructions</h4>
        <p class="imp-sub">${f ? `Found the instructions you wrote for ${esc(app.name)} in <code></code>. CantoWork picks out your standing preferences and rules, and you check each one before it's saved.`
          : `There's no global instructions file for ${esc(app.name)} on this computer. Paste any instructions you'd like CantoWork to remember.`}</p>
        <textarea class="imp-paste" placeholder="Your instructions…"></textarea>
        <div class="imp-status"></div>
        <div class="actions"><button class="btn btn-ghost" data-close>Cancel</button><button class="btn btn-primary" data-next>Review memories</button></div>`;
      root.querySelector(".imp-back").onclick = () => { memApp = "chatgpt"; pick(); };
      root.querySelector("[data-close]").onclick = m.close;
      if (f) root.querySelector(".imp-sub code").textContent = f.path;
      const ta = root.querySelector(".imp-paste"), next = root.querySelector("[data-next]");
      ta.value = f?.text || "";
      const sync = () => { next.disabled = ta.value.trim().length < 10; };
      ta.oninput = sync; sync();
      next.onclick = async () => {
        next.disabled = true; ta.disabled = true;
        next.innerHTML = `<span class="imp-spin"></span>Reading…`;
        try { memReview((await call("/api/import/memory/split", { method: "POST", body: JSON.stringify({ text: ta.value, app: memApp }) })).facts || []); }
        catch (e) { status(esc(e.message), true); next.disabled = false; ta.disabled = false; next.textContent = "Review memories"; }
      };
    }

    function memReview(facts) {
      state = "memory";
      const name = CODING[memApp]?.name || (MEM_APPS.find((a) => a.id === memApp) || MEM_APPS[3]).name;
      const keep = new Set(facts.map((_, i) => i));
      root.innerHTML = `<button class="imp-back">${icon("chevRight", "sm")}Back</button>
        <h4>Check what CantoWork will remember</h4>
        <p class="imp-sub">${facts.length ? `Found ${facts.length} thing${facts.length === 1 ? "" : "s"} ${esc(name)} knew about you. Untick anything you don't want kept, or click a fact to fix it.` : "We couldn't find any facts in that answer. Go back and paste the full reply."}</p>
        ${facts.length ? `<label class="imp-all"><input type="checkbox" checked> <span>Select all</span><em></em></label><div class="imp-list imp-facts"></div>` : ""}
        <div class="imp-status"></div>
        <div class="actions"><button class="btn btn-ghost" data-close>Cancel</button>${facts.length ? '<button class="btn btn-primary" data-save></button>' : ""}</div>`;
      root.querySelector(".imp-back").onclick = memPaste;
      root.querySelector("[data-close]").onclick = m.close;
      if (!facts.length) return;
      const list = root.querySelector(".imp-facts"), all = root.querySelector(".imp-all input"), save = root.querySelector("[data-save]");
      const sync = () => {
        all.checked = keep.size === facts.length;
        root.querySelector(".imp-all em").textContent = `${keep.size} selected`;
        save.textContent = `Save ${keep.size} memor${keep.size === 1 ? "y" : "ies"}`;
        save.disabled = !keep.size;
      };
      facts.forEach((f, i) => {
        const row = document.createElement("label");
        row.className = "imp-row imp-fact";
        row.innerHTML = `<input type="checkbox" checked><span class="t" contenteditable="plaintext-only" spellcheck="false"></span>${f.core ? '<span class="imp-tag">About you</span>' : ""}`;
        const t = row.querySelector(".t");
        t.textContent = f.text;
        t.oninput = () => { f.text = t.textContent.trim(); };
        t.onclick = (e) => e.preventDefault();          // editing the text shouldn't toggle the box
        row.querySelector("input").onchange = (e) => { e.target.checked ? keep.add(i) : keep.delete(i); sync(); };
        list.appendChild(row);
      });
      all.onchange = () => {
        list.querySelectorAll("input").forEach((x, i) => { x.checked = all.checked; all.checked ? keep.add(i) : keep.delete(i); });
        sync();
      };
      save.onclick = async () => {
        save.disabled = true;
        save.innerHTML = `<span class="imp-spin"></span>Saving…`;
        try {
          const r = await call("/api/import/memory/save", { method: "POST", body: JSON.stringify({ app: memApp, facts: facts.filter((f, i) => keep.has(i) && f.text) }) });
          memText = "";
          root.innerHTML = `<div class="imp-done">${icon("check")}</div><h4>CantoWork now knows what ${esc(name)} knew</h4>
            <p class="imp-sub">${r.added ? `Saved ${r.added} memor${r.added === 1 ? "y" : "ies"}.` : "These were all already in CantoWork's memory."}${r.skipped ? ` ${r.skipped} ${r.skipped === 1 ? "was" : "were"} already there.` : ""} You can remove this import any time in Settings → General.</p>
            <div class="actions"><button class="btn btn-ghost" data-more>Import chats too</button><button class="btn btn-primary" data-close>Done</button></div>`;
          root.querySelector("[data-close]").onclick = m.close;
          root.querySelector("[data-more]").onclick = pick;
        } catch (e) { status(esc(e.message), true); save.disabled = false; sync(); }
      };
      sync();
    }

    function how(src) {
      state = "how";
      const s = SOURCES[src];
      root.innerHTML = `<button class="imp-back">${icon("chevRight", "sm")}Back</button>
        <h4><span class="imp-logo sm">${logoHtml(s)}</span>Import from ${esc(s.name)}</h4>
        <ol class="imp-steps">${s.steps.map((t) => `<li>${t}</li>`).join("")}</ol>
        <label class="imp-drop" tabindex="0">
          <input type="file" accept=".zip,.json,.md,.markdown,.txt" hidden>
          ${icon("inbox")}<b>Drop the file here</b><small>or click to choose it · .zip, .json, .md or .txt · up to 5 GB</small>
        </label>
        <div class="imp-status"></div>
        <div class="imp-note">${icon("shield", "sm")}<span>${PRIVACY}</span></div>`;
      root.querySelector(".imp-back").onclick = pick;
      const drop = root.querySelector(".imp-drop"), input = drop.querySelector("input");
      input.onchange = () => input.files[0] && upload(input.files[0]);
      drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
      drop.addEventListener("dragleave", () => drop.classList.remove("over"));
      drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); const f = e.dataTransfer.files[0]; if (f) upload(f); });
    }

    function status(html, bad = false) {
      const el = root.querySelector(".imp-status");
      if (el) { el.className = "imp-status" + (bad ? " bad" : ""); el.innerHTML = html; }
    }
    const bar = (pct, label) => `<div class="imp-bar"><i style="width:${Math.max(3, Math.min(100, pct))}%"></i></div><small>${esc(label)}</small>`;

    function upload(file) {
      if (file.size > 5 * 1024 ** 3) return status("That file is bigger than 5 GB.", true);
      root.querySelector(".imp-drop").classList.add("busy");
      status(bar(0, `Uploading ${file.name}…`));
      xhr = new XMLHttpRequest();
      xhr.open("POST", `${API}/api/import/upload?name=${encodeURIComponent(file.name)}`);
      xhr.upload.onprogress = (e) => e.lengthComputable && status(bar(e.loaded / e.total * 100, `Uploading ${file.name}… ${Math.round(e.loaded / e.total * 100)}%`));
      xhr.onload = () => {
        let data = {};
        try { data = JSON.parse(xhr.responseText); } catch { /* empty */ }
        if (xhr.status >= 300) { root.querySelector(".imp-drop")?.classList.remove("busy"); return status(esc(data.error || "The upload failed."), true); }
        jobId = data.id;
        watchReading();
      };
      xhr.onerror = () => { root.querySelector(".imp-drop")?.classList.remove("busy"); status("The upload failed. Is CantoWork still running?", true); };
      xhr.send(file);
    }

    function watchReading() {
      status(bar(100, "Reading your chats…"));
      poll = setInterval(async () => {
        let job;
        try { job = await call(`/api/import/jobs/${jobId}?full=0`); } catch (e) { clearInterval(poll); return status(esc(e.message), true); }
        if (job.state === "reading") status(bar(100, `Reading your chats… ${job.total ? job.total.toLocaleString() + " found" : ""}`));
        if (job.state === "error") { clearInterval(poll); root.querySelector(".imp-drop")?.classList.remove("busy"); status(esc(job.error), true); }
        if (job.state === "ready") { clearInterval(poll); choose(await call(`/api/import/jobs/${jobId}`)); }
      }, 600);
    }

    function choose(job) {
      state = "choose";
      const convs = job.conversations || [];
      const code = !!job.local, noun = code ? "session" : "chat";
      // coding sessions: start with the last 30 days ticked, like Codex's own importer —
      // unless nothing is that recent, so the list never opens empty
      const anyRecent = convs.some((c) => c.updated >= Date.now() / 1000 - 30 * DAY);
      let range = code && anyRecent ? "30" : "all", q = "";
      const recent = (c) => range === "all" || c.updated >= Date.now() / 1000 - (+range) * DAY;
      const picked = new Set(convs.filter((c) => !c.already && recent(c)).map((c) => c.key));
      const already = convs.filter((c) => c.already).length;
      const head = code ? codingLogo(CODING[job.source]) : logoHtml(SOURCES[job.source] || SOURCES.other);
      root.innerHTML = `<h4><span class="imp-logo sm">${head}</span>Choose ${noun}s to import</h4>
        <p class="imp-sub">Found ${convs.length.toLocaleString()} ${noun}${convs.length === 1 ? "" : "s"}${code ? ` from ${esc(job.source_name)} on this computer. Each one becomes a CantoCode thread in its project folder` : ` in ${esc(job.filename)}`}.${already ? ` ${already.toLocaleString()} ${already === 1 ? "is" : "are"} already in CantoWork and unticked.` : ""}</p>
        <div class="imp-tools">
          <input class="text imp-q" placeholder="Search ${noun}s">
          <div class="seg imp-range"><button data-r="30" class="${range === "30" ? "on" : ""}">30 days</button><button data-r="182">6 months</button><button data-r="all" class="${range === "all" ? "on" : ""}">All</button></div>
        </div>
        <label class="imp-all"><input type="checkbox"> <span>Select all shown</span><em></em></label>
        <div class="imp-list"></div>
        <div class="imp-note">${icon("info", "sm")}<span>${code ? "When you send a message in an imported session, CantoCode first reads the whole session and checks the project files, so it knows what was done and what comes next." : "When you open an imported chat and continue it, CantoWork first reads the whole conversation so it knows the goal, what was decided and what comes next."}</span></div>
        <div class="actions"><button class="btn btn-ghost" data-close>Cancel</button><button class="btn btn-primary" data-go></button></div>`;
      const list = root.querySelector(".imp-list"), all = root.querySelector(".imp-all input"), goBtn = root.querySelector("[data-go]");
      root.querySelector("[data-close]").onclick = m.close;
      const shown = () => {
        const now = Date.now() / 1000, ql = q.toLowerCase();
        return convs.filter((c) => (range === "all" || c.updated >= now - (+range) * DAY) && (!ql || c.title.toLowerCase().includes(ql)));
      };
      const sync = () => {
        const s = shown();
        all.checked = s.length > 0 && s.every((c) => picked.has(c.key));
        root.querySelector(".imp-all em").textContent = `${picked.size.toLocaleString()} selected`;
        goBtn.textContent = picked.size ? `Import ${picked.size.toLocaleString()} ${noun}${picked.size === 1 ? "" : "s"}` : "Import";
        goBtn.disabled = !picked.size;
      };
      const draw = () => {
        const s = shown();
        list.innerHTML = s.length ? "" : `<div class="imp-empty">No ${noun}s match.</div>`;
        const frag = document.createDocumentFragment();
        for (const c of s.slice(0, 3000)) {
          const row = document.createElement("label");
          row.className = "imp-row";
          row.innerHTML = `<input type="checkbox" ${picked.has(c.key) ? "checked" : ""}><span class="t"></span>
            ${c.already ? '<span class="imp-tag">Already imported</span>' : ""}<small>${code && c.folder ? `${esc(baseName(c.folder))}${c.branch ? ` · ${esc(c.branch)}` : ""} · ` : ""}${fmtDate(c.updated)} · ${c.count.toLocaleString()} message${c.count === 1 ? "" : "s"}${code && c.files ? ` · ${c.files} file${c.files === 1 ? "" : "s"} changed` : ""}</small>`;
          row.querySelector(".t").textContent = c.title;
          row.querySelector("input").onchange = (e) => { e.target.checked ? picked.add(c.key) : picked.delete(c.key); sync(); };
          frag.appendChild(row);
        }
        list.appendChild(frag);
        if (s.length > 3000) list.insertAdjacentHTML("beforeend", `<div class="imp-empty">Showing the 3,000 most recent. Search to find older ones — “Select all shown” still covers every match.</div>`);
        sync();
      };
      all.onchange = () => { for (const c of shown()) all.checked ? picked.add(c.key) : picked.delete(c.key); draw(); };
      root.querySelector(".imp-q").oninput = (e) => { q = e.target.value.trim(); draw(); };
      root.querySelectorAll(".imp-range button").forEach((b) => b.onclick = () => {
        range = b.dataset.r;
        root.querySelectorAll(".imp-range button").forEach((x) => x.classList.toggle("on", x === b));
        draw();
      });
      goBtn.onclick = () => commit([...picked], job);
      draw();
    }

    async function commit(keys, job) {
      state = "importing";
      const name = job.local ? CODING[job.source].name : (SOURCES[job.source] || SOURCES.other).name;
      root.innerHTML = `<h4>Importing from ${esc(name)}…</h4><p class="imp-sub">You can keep using CantoWork while this runs.</p><div class="imp-status"></div>`;
      try { await call(`/api/import/jobs/${jobId}/commit`, { method: "POST", body: JSON.stringify({ keys }) }); }
      catch (e) { return status(esc(e.message), true); }
      status(bar(0, `0 of ${keys.length.toLocaleString()}`));
      poll = setInterval(async () => {
        let j;
        try { j = await call(`/api/import/jobs/${jobId}?full=0`); } catch { return; }   // job dropped after success: next tick ends
        if (j.state === "importing") status(bar(j.done / Math.max(1, j.total) * 100, `${j.done.toLocaleString()} of ${j.total.toLocaleString()}`));
        if (j.state === "error") { clearInterval(poll); status(esc(j.error), true); refreshChats(); }
        if (j.state === "done") { clearInterval(poll); done(j.result, name, job.source); }
      }, 500);
    }

    function done(r, name, job_source) {
      state = "done";
      jobId = null;
      refreshChats();
      const parts = [], noun = r.code ? "session" : "chat";
      if (r.imported) parts.push(`${r.imported.toLocaleString()} new ${noun}${r.imported === 1 ? "" : "s"}`);
      if (r.updated) parts.push(`${r.updated.toLocaleString()} updated with newer messages`);
      if (r.skipped) parts.push(`${r.skipped.toLocaleString()} already here`);
      if (r.kept) parts.push(`${r.kept.toLocaleString()} you've continued in CantoWork (left as they are)`);
      root.innerHTML = `<div class="imp-done">${icon("check")}</div><h4>Your ${esc(name)} chats are here</h4>
        <p class="imp-sub">${esc(parts.join(" · ") || "Nothing new to import.")}. They're in your chat list, marked “Imported from ${esc(name)}”.</p>
        <div class="actions"><button class="btn btn-ghost" data-close>Done</button><button class="btn btn-secondary" data-mem>Import memories too</button>${r.latest ? '<button class="btn btn-primary" data-open>Open the most recent</button>' : ""}</div>`;
      if (r.code) {
        root.innerHTML = `<div class="imp-done">${icon("check")}</div><h4>Your ${esc(name)} sessions are in CantoCode</h4>
          <p class="imp-sub">${esc(parts.join(" · ") || "Nothing new to import")}. Each one is a CantoCode thread in its project folder, marked “Imported from ${esc(name)}”. Send a message in one to carry on — CantoCode reads the whole session and checks the files first.</p>
          <div class="actions"><button class="btn btn-ghost" data-close>Done</button><button class="btn btn-secondary" data-mem>Import your ${esc(name)} instructions</button>${r.latest ? '<button class="btn btn-primary" data-open>Open in CantoCode</button>' : ""}</div>`;
        root.querySelector("[data-close]").onclick = m.close;
        root.querySelector("[data-mem]").onclick = () => { memApp = job_source; memPaste(); };
        const oc = root.querySelector("[data-open]");
        if (oc) oc.onclick = () => { location.href = `cantocode.html#/t/${r.latest}`; };
        return;
      }
      root.querySelector("[data-close]").onclick = m.close;
      root.querySelector("[data-mem]").onclick = () => { memApp = MEM_APPS.some((a) => a.id === job_source) ? job_source : "other"; memPaste(); };
      const o = root.querySelector("[data-open]");
      if (o) o.onclick = () => { m.close(); go("#/chat/" + r.latest); };
    }

    if (source === "memory") memPaste(); else if (CODING[source]) scanLocal(source); else if (source && SOURCES[source]) how(source); else pick();
  }

  /* Settings → General: past imports with "Remove" */
  async function renderHistory(el) {
    if (!el) return;
    let items = [];
    try { items = (await call("/api/import/history")).imports || []; } catch { /* offline */ }
    const logoFor = (h) => {
      const a = MEM_APPS.find((x) => x.id === h.source) || CODING[h.source];
      if (CODING[h.source]) return codingLogo(CODING[h.source]);
      return h.kind === "memory" && a ? (a.logo ? `<img src="${a.logo}" alt="">` : icon("chat")) : logoHtml(SOURCES[h.source] || SOURCES.other);
    };
    const unit = (h) => (h.kind === "code" ? "session" : "chat");
    el.innerHTML = items.map((h) => `<div class="imp-hist" data-id="${esc(h.id)}" data-kind="${esc(h.kind || "chats")}"><span class="imp-logo sm">${logoFor(h)}</span>
      <div><b>${h.kind === "memory" ? `Memories from ${esc(h.name)} · ${h.count} fact${h.count === 1 ? "" : "s"}` : `${esc(h.name)} · ${h.count.toLocaleString()} ${unit(h)}${h.count === 1 ? "" : "s"}`}</b>
      <small>${h.kind === "memory" ? "" : h.kind === "code" ? "In CantoCode · " : esc(h.file || "") + " · "}${fmtDate(h.at)}</small></div>
      <button class="btn btn-secondary btn-sm">Remove</button></div>`).join("");
    el.querySelectorAll(".imp-hist button").forEach((b) => b.onclick = () => {
      const row = b.closest(".imp-hist"), mem = row.dataset.kind === "memory", code = row.dataset.kind === "code";
      const mm = modal(`<h4>Remove this import?</h4><p>${mem ? "CantoWork forgets the facts this import added. Things it learned from you since are kept."
        : code ? "The CantoCode threads it brought in are deleted. Threads you've continued are kept, and the original sessions in the other app aren't touched."
        : "The chats it brought in are deleted from this computer. Chats you've continued in CantoWork are kept."}</p>
        <div class="actions"><button class="btn btn-ghost" data-x>Cancel</button><button class="btn btn-danger" data-ok>Remove</button></div>`);
      mm.el.querySelector("[data-ok]").onclick = async () => {
        mm.close();
        try {
          const r = await call(`/api/import/history/${row.dataset.id}`, { method: "DELETE" });
          toast(mem ? `Forgot ${r.removed} memor${r.removed === 1 ? "y" : "ies"}`
            : `Removed ${r.removed} ${code ? "thread" : "chat"}${r.removed === 1 ? "" : "s"}${r.kept ? ` · kept ${r.kept} you continued` : ""}`);
        } catch (e) { toast(e.message, true); }
        refreshChats();
        renderHistory(el);
      };
    });
  }

  /* Continue an imported chat: build the handoff brief, then prefill the prompt */
  async function continueChat(chatId, btn) {
    if (btn) { btn.disabled = true; btn.innerHTML = `<span class="imp-spin"></span>Getting up to speed…`; }
    try {
      await call(`/api/chats/${chatId}/handoff`, { method: "POST", body: "{}" });
    } catch (e) {
      toast("Couldn't read the whole chat first — CantoWork will continue from the recent messages.", true);
    }
    if (btn) { btn.disabled = false; btn.innerHTML = `${icon("check", "sm")}Ready to continue`; }
    const c = composers[1];
    if (c && !c.ta.value.trim()) { c.ta.value = "Let's pick up where we left off. Where were we, and what's the next step?"; c.fit(); }
    c?.focus();
  }

  /* Settings → Export your data: build the zip, then Save As (desktop) or download (browser) */
  async function exportAll(btn) {
    const label = btn?.textContent;
    if (btn) { btn.disabled = true; btn.innerHTML = `<span class="imp-spin"></span>Preparing…`; }
    try {
      const r = await call("/api/export", { method: "POST" });
      const what = `${r.chats} chat${r.chats === 1 ? "" : "s"}, ${r.threads} CantoCode thread${r.threads === 1 ? "" : "s"} and ${r.memories} memor${r.memories === 1 ? "y" : "ies"}`;
      const py = window.pywebview?.api;
      if (py?.save_export) {
        const s = await py.save_export(r.name);
        if (s?.ok) toast(`Exported ${what}`);
        else if (s && !s.cancelled) toast(s.error || "Couldn't save the export.", true);
      } else {
        const a = document.createElement("a");
        a.href = `${API}/api/export/${encodeURIComponent(r.name)}`; a.download = r.name;
        document.body.appendChild(a); a.click(); a.remove();
        toast(`Exported ${what}`);
      }
    } catch (e) { toast(e.message, true); }
    if (btn) { btn.disabled = false; btn.textContent = label || "Export"; }
  }

  window.ChatImport = { open, renderHistory, continueChat, exportAll, SOURCES };
})();
